from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Annotated, Any

from apscheduler.triggers.cron import CronTrigger
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from src.config.env_file import ENV_SECTIONS, update_env_file
from src.config.group_config import GroupConfigStore
from src.config.settings import get_secret_settings
from src.core.models import (
    Category,
    DailyReport,
    DialogInfo,
    GroupConfig,
    ReportItem,
    RunStatus,
    Usage,
)
from src.core.runtime import (
    build_orchestrator,
    build_source,
    config_with_overrides,
    real_pipeline_ready,
)
from src.ingest.login import complete_login, request_code
from src.llm.usage import estimate_cost

router = APIRouter()
templates = Jinja2Templates(directory=str(Path("src/web/ui/templates")))
GROUP_PREVIEW_LIMIT = 8
GROUP_SEARCH_LIMIT = 25


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        _context(request),
    )


@router.get("/groups", response_class=HTMLResponse)
async def groups_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "groups_page.html", _context(request))


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "settings_page.html", _context(request))


@router.get("/costs", response_class=HTMLResponse)
async def costs_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "costs_page.html", _context(request))


@router.get("/history", response_class=HTMLResponse)
async def history_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "history_page.html", _context(request))


@router.get("/ui/groups", response_class=HTMLResponse)
async def groups_partial(request: Request, q: str = "") -> HTMLResponse:
    context = _context(request, group_query=q)
    return templates.TemplateResponse(request, "partials/groups.html", context)


@router.post("/ui/dialogs/sync", response_class=HTMLResponse)
async def sync_dialogs(request: Request) -> HTMLResponse:
    repo = request.app.state.repo
    config = request.app.state.config
    secrets = request.app.state.secrets
    source = getattr(request.app.state, "source", None)
    if source is None and secrets.is_configured("tg_api_id", "tg_api_hash", "tg_phone"):
        source = build_source(config, secrets)
        request.app.state.source = source
    if source is not None:
        try:
            dialogs = await source.list_dialogs()
            if getattr(source, "identity", None):
                repo.set_setting("telegram_identity", source.identity)
        except Exception:
            dialogs = _demo_dialogs()
    else:
        dialogs = _demo_dialogs()
    store = GroupConfigStore(
        repo,
        default_max_messages=config.limits.default_max_messages,
        default_max_tokens=config.limits.default_max_tokens,
    )
    store.sync_dialogs(dialogs)
    context = _context(request)
    response = templates.TemplateResponse(request, "partials/groups.html", context)
    response.headers["HX-Trigger"] = "tg-toast"
    return response


@router.post("/ui/groups/{group_id}", response_class=HTMLResponse)
async def update_group(
    request: Request,
    group_id: int,
    enabled: Annotated[str | None, Form()] = None,
    category: Annotated[Category, Form()] = Category.GENERIC,
    max_messages: Annotated[int, Form()] = 200,
    max_tokens: Annotated[int, Form()] = 8000,
    custom_prompt: Annotated[str, Form()] = "",
    q: Annotated[str, Form()] = "",
) -> HTMLResponse:
    repo = request.app.state.repo
    group = next(group for group in repo.list_groups() if group.id == group_id)
    repo.upsert_group(
        GroupConfig(
            id=group.id,
            tg_chat_id=group.tg_chat_id,
            title=group.title,
            dialog_type=group.dialog_type,
            unread_count=group.unread_count,
            enabled=enabled == "on",
            category=category,
            max_messages=max_messages,
            max_tokens=max_tokens,
            custom_prompt=custom_prompt.strip() or None,
        )
    )
    context = _context(request, group_query=q)
    response = templates.TemplateResponse(request, "partials/groups.html", context)
    response.headers["HX-Trigger"] = "tg-toast"
    return response


@router.get("/ui/settings", response_class=HTMLResponse)
async def settings_partial(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "partials/settings.html", _context(request))


@router.post("/ui/settings", response_class=HTMLResponse)
async def update_settings(
    request: Request,
    map_model: Annotated[str, Form()],
    reduce_model: Annotated[str, Form()],
    vision_model: Annotated[str, Form()],
    max_concurrency: Annotated[int, Form()],
    daily_budget_usd: Annotated[float, Form()],
    warn_ratio: Annotated[float, Form()],
    schedule_cron: Annotated[str, Form()],
    time_window_hours: Annotated[int, Form()],
    timezone: Annotated[str, Form()],
    deliver_enabled: Annotated[list[str] | None, Form()] = None,
) -> HTMLResponse:
    repo = request.app.state.repo
    cron = schedule_cron.strip()
    CronTrigger.from_crontab(cron, timezone=timezone.strip() or "Asia/Shanghai")
    repo.set_setting(
        "llm",
        {
            "map_model": map_model.strip(),
            "reduce_model": reduce_model.strip(),
            "max_concurrency": max_concurrency,
        },
    )
    repo.set_setting(
        "cost",
        {
            "daily_budget_usd": daily_budget_usd,
            "warn_ratio": warn_ratio,
        },
    )
    repo.set_setting("media", {"vision_model": vision_model.strip()})
    repo.set_setting(
        "schedule",
        {
            "cron": cron,
            "time_window_hours": time_window_hours,
            "timezone": timezone.strip() or "Asia/Shanghai",
        },
    )
    enabled = ["web", *(item for item in (deliver_enabled or []) if item != "web")]
    repo.set_setting("deliver", {"enabled": enabled})
    runtime_config = config_with_overrides(request.app.state.config, repo)
    request.app.state.orchestrator = None
    request.app.state.source = None
    scheduler = getattr(request.app.state, "scheduler_controller", None)
    if scheduler is not None and real_pipeline_ready(request.app.state.secrets):
        orchestrator = build_orchestrator(runtime_config, request.app.state.secrets, repo)
        request.app.state.orchestrator = orchestrator
        request.app.state.source = orchestrator.source
        scheduler.replace(orchestrator, runtime_config)
    response = templates.TemplateResponse(request, "partials/settings.html", _context(request))
    response.headers["HX-Trigger"] = "tg-toast"
    return response


@router.get("/ui/credentials", response_class=HTMLResponse)
async def credentials_partial(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "partials/credentials.html", _context(request))


@router.post("/ui/credentials", response_class=HTMLResponse)
async def update_credentials(request: Request) -> HTMLResponse:
    form = await request.form()
    changed = update_env_file({key: str(value) for key, value in form.items()})
    get_secret_settings.cache_clear()
    request.app.state.secrets = get_secret_settings()
    request.app.state.source = None
    request.app.state.orchestrator = None
    message = f"已更新 {len(changed)} 项凭据" if changed else "没有变更; 空输入会保留现有值"
    response = templates.TemplateResponse(
        request,
        "partials/credentials.html",
        _context(request, credential_notice=message),
    )
    response.headers["HX-Trigger"] = "tg-toast"
    return response


@router.post("/ui/telegram-login/request-code", response_class=HTMLResponse)
async def request_telegram_code(request: Request) -> HTMLResponse:
    try:
        await request_code(request.app.state.secrets)
        message = "验证码已发送, 请在下方输入 Telegram 收到的验证码"
    except Exception as exc:
        message = f"请求验证码失败: {exc}"
    return templates.TemplateResponse(
        request,
        "partials/credentials.html",
        _context(request, credential_notice=message),
    )


@router.post("/ui/telegram-login/complete", response_class=HTMLResponse)
async def complete_telegram_login(
    request: Request,
    code: Annotated[str, Form()],
    password: Annotated[str, Form()] = "",
) -> HTMLResponse:
    try:
        await complete_login(
            code=code,
            password=password or None,
            secrets=request.app.state.secrets,
        )
        request.app.state.source = None
        message = "Telegram 登录完成"
    except Exception as exc:
        message = f"Telegram 登录失败: {exc}"
    response = templates.TemplateResponse(
        request,
        "partials/credentials.html",
        _context(request, credential_notice=message),
    )
    response.headers["HX-Trigger"] = "tg-toast"
    return response


@router.get("/ui/costs", response_class=HTMLResponse)
async def costs_partial(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "partials/costs.html", _context(request))


@router.get("/ui/reports", response_class=HTMLResponse)
async def reports_partial(request: Request, q: str = "") -> HTMLResponse:
    context = _context(request)
    context["reports"] = request.app.state.repo.list_reports(query=q or None)
    context["report_query"] = q
    return templates.TemplateResponse(request, "partials/reports.html", context)


@router.get("/ui/status", response_class=HTMLResponse)
async def status_partial(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "partials/status.html", _context(request))


@router.post("/ui/run-now", response_class=HTMLResponse)
async def run_now(request: Request) -> HTMLResponse:
    return await _run_digest(request, use_cursors=True, advance_cursors=True)


@router.post("/ui/run-window", response_class=HTMLResponse)
async def run_window(request: Request) -> HTMLResponse:
    return await _run_digest(request, use_cursors=False, advance_cursors=False)


async def _run_digest(
    request: Request, *, use_cursors: bool, advance_cursors: bool
) -> HTMLResponse:
    repo = request.app.state.repo
    orchestrator = getattr(request.app.state, "orchestrator", None)
    secrets = request.app.state.secrets
    if orchestrator is None and real_pipeline_ready(secrets):
        runtime_config = config_with_overrides(request.app.state.config, repo)
        orchestrator = build_orchestrator(runtime_config, secrets, repo)
        request.app.state.orchestrator = orchestrator
        request.app.state.source = orchestrator.source
    if orchestrator is not None:
        await orchestrator.run(use_cursors=use_cursors, advance_cursors=advance_cursors)
    else:
        run = repo.create_run()
        report = _demo_report(run.id)
        repo.save_usage(
            run.id, "demo", "mock", Usage(prompt_tokens=120, completion_tokens=80, cost_usd=0.0)
        )
        record = repo.save_report(report)
        repo.finish_run(run.id, RunStatus.SUCCESS, report_id=record.id)
    response = templates.TemplateResponse(request, "partials/status.html", _context(request))
    response.headers["HX-Trigger"] = "tg-toast"
    return response


def _context(
    request: Request, group_query: str = "", credential_notice: str = ""
) -> dict[str, Any]:
    repo = request.app.state.repo
    config = request.app.state.config
    secrets = request.app.state.secrets
    runtime_config = config_with_overrides(config, repo)
    runs = _run_summaries(repo, runtime_config.cost)
    daily_budget = runtime_config.cost.daily_budget_usd
    daily_cost = _daily_cost_from_runs(runs)
    group_view = _group_view(repo.list_groups(), group_query)
    return {
        "request": request,
        "config": config,
        "runtime_config": runtime_config,
        "secrets": secrets,
        "groups": group_view["groups"],
        "group_query": group_view["query"],
        "group_total": group_view["total"],
        "group_match_count": group_view["match_count"],
        "group_visible_count": group_view["visible_count"],
        "group_limit": group_view["limit"],
        "group_has_more": group_view["has_more"],
        "categories": list(Category),
        "llm_settings": {
            "map_model": runtime_config.llm.map_model,
            "reduce_model": runtime_config.llm.reduce_model,
            "max_concurrency": runtime_config.llm.max_concurrency,
            "vision_model": runtime_config.media.vision_model,
        },
        "cost_settings": {
            "daily_budget_usd": daily_budget,
            "warn_ratio": runtime_config.cost.warn_ratio,
        },
        "schedule_settings": {
            "cron": runtime_config.schedule.cron,
            "time_window_hours": runtime_config.schedule.time_window_hours,
            "timezone": runtime_config.schedule.timezone,
        },
        "deliver_settings": {
            "enabled": runtime_config.deliver.enabled,
            "channels": ["telegram", "ntfy", "bark", "email"],
        },
        "telegram_identity": repo.get_setting("telegram_identity"),
        "credential_sections": _credential_sections(secrets),
        "credential_notice": credential_notice,
        "telegram_session_ready": Path("data/session/tg_digest.session").exists(),
        "real_pipeline_ready": real_pipeline_ready(secrets),
        "real_pipeline_mode": getattr(request.app.state, "orchestrator", None) is not None
        or real_pipeline_ready(secrets),
        "daily_cost": daily_cost,
        "daily_budget": daily_budget,
        "budget_percent": min(100, int((daily_cost / daily_budget) * 100)) if daily_budget else 0,
        "runs": runs,
        "latest_run": runs[0] if runs else None,
        "reports": repo.list_reports(),
        "secret_status": {
            "telegram_user": secrets.is_configured("tg_api_id", "tg_api_hash", "tg_phone"),
            "telegram_bot": secrets.is_configured("tg_bot_token", "tg_target_chat_id"),
            "llm": secrets.is_configured("llm_api_key", "llm_base_url"),
            "web_auth": secrets.is_configured("web_auth_user", "web_auth_pass"),
            "bark": secrets.is_configured("bark_url"),
        },
    }


def _credential_sections(secrets) -> list[dict[str, Any]]:
    sections = []
    for title, fields in ENV_SECTIONS:
        sections.append(
            {
                "title": title,
                "fields": [
                    {
                        "key": field.key,
                        "label": field.label,
                        "secret": field.secret,
                        "configured": bool(secrets.reveal(field.setting_name)),
                    }
                    for field in fields
                ],
            }
        )
    return sections


def _group_view(groups: list[GroupConfig], query: str) -> dict[str, Any]:
    normalized = query.strip().lower()
    sorted_groups = sorted(
        groups,
        key=lambda group: (
            not group.enabled,
            -group.unread_count,
            group.title.lower(),
        ),
    )
    if normalized:
        matched = [
            group
            for group in sorted_groups
            if normalized in group.title.lower()
            or normalized in str(group.tg_chat_id)
            or normalized in group.dialog_type.lower()
        ]
        limit = GROUP_SEARCH_LIMIT
    else:
        matched = sorted_groups
        limit = GROUP_PREVIEW_LIMIT
    visible = matched[:limit]
    return {
        "groups": visible,
        "query": query,
        "total": len(groups),
        "match_count": len(matched),
        "visible_count": len(visible),
        "limit": limit,
        "has_more": len(matched) > len(visible),
    }


def _run_summaries(repo, cost_config) -> list[dict[str, Any]]:
    rows = []
    for run in repo.recent_runs(limit=20):
        usages = repo.usage_for_run(run.id) if run.id is not None else []
        usage_costs = [_usage_cost(item, cost_config) for item in usages]
        rows.append(
            {
                "id": run.id,
                "status": run.status,
                "started_at": run.started_at,
                "finished_at": run.finished_at,
                "error": run.error,
                "prompt_tokens": sum(item.prompt_tokens for item in usages),
                "completion_tokens": sum(item.completion_tokens for item in usages),
                "cost_usd": sum(usage_costs),
                "estimated_cost": any(_uses_estimated_cost(item) for item in usages),
                "elapsed_ms": sum(item.elapsed_ms for item in usages),
            }
        )
    return rows


def _usage_cost(item, cost_config) -> float:
    if item.cost_usd:
        return float(item.cost_usd)
    if not _uses_estimated_cost(item):
        return 0.0
    usage = Usage(
        prompt_tokens=item.prompt_tokens,
        completion_tokens=item.completion_tokens,
        elapsed_ms=item.elapsed_ms,
    )
    return estimate_cost(item.stage, usage, cost_config)


def _uses_estimated_cost(item) -> bool:
    return not item.cost_usd and (item.prompt_tokens > 0 or item.completion_tokens > 0)


def _daily_cost_from_runs(runs: list[dict[str, Any]]) -> float:
    today = date.today()
    return sum(
        float(run["cost_usd"])
        for run in runs
        if run["started_at"] and run["started_at"].date() == today
    )


def _demo_dialogs() -> list[DialogInfo]:
    return [
        DialogInfo(tg_chat_id=-1001001, title="医学前沿", dialog_type="channel", unread_count=12),
        DialogInfo(
            tg_chat_id=-1002002, title="全球新闻速递", dialog_type="channel", unread_count=31
        ),
        DialogInfo(tg_chat_id=-1003003, title="项目群聊", dialog_type="group", unread_count=5),
    ]


def _demo_report(run_id: int | None) -> DailyReport:
    item = ReportItem(
        title="Demo digest generated",
        summary="The local pipeline created a placeholder report without external credentials.",
        importance=1,
        category=Category.GENERIC,
    )
    return DailyReport(
        report_date=date.today(),
        title="TG-Digest Demo Report",
        top_items=[item],
        sections={"generic": [item]},
        run_id=run_id,
    )
