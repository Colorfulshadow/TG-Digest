from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from src.core.models import DailyReport
from src.report.html_renderer import HtmlReportRenderer

router = APIRouter()


@router.get("/reports/latest", response_class=HTMLResponse)
async def latest_report(request: Request) -> HTMLResponse:
    record = request.app.state.repo.latest_report()
    if record is None:
        return HTMLResponse(_empty_report_html(), status_code=200)
    return _record_response(record)


@router.get("/reports/{report_id}", response_class=HTMLResponse)
async def report_by_id(report_id: int, request: Request) -> HTMLResponse:
    record = request.app.state.repo.get_report(report_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return _record_response(record)


def _record_response(record) -> HTMLResponse:
    if record.html_path and Path(record.html_path).exists():
        return HTMLResponse(Path(record.html_path).read_text(encoding="utf-8"))
    report = DailyReport.model_validate(record.json_blob)
    return HTMLResponse(HtmlReportRenderer().render(report))


def _empty_report_html() -> str:
    return (
        "<!doctype html><html><body style='font-family: system-ui; padding: 2rem'>"
        "<h1>TG-Digest</h1><p>No reports yet.</p></body></html>"
    )
