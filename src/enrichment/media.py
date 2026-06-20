from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageOps

from src.core.interfaces import LLMClient
from src.core.logging import get_logger
from src.core.models import CleanMessage, Usage

log = get_logger("enrichment.media")


def image_messages(messages: list[CleanMessage], limit: int) -> list[CleanMessage]:
    result = []
    for message in messages:
        path = message.meta.get("media_path")
        if message.meta.get("media_kind") == "image" and path and Path(str(path)).exists():
            result.append(message)
        if len(result) >= limit:
            break
    return result


def build_contact_sheet(messages: list[CleanMessage], output_dir: Path | str) -> Path | None:
    image_items = image_messages(messages, limit=12)
    if not image_items:
        return None
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    thumbs = []
    for message in image_items:
        try:
            image = Image.open(str(message.meta["media_path"])).convert("RGB")
            image.thumbnail((420, 420))
            thumb = ImageOps.expand(image, border=8, fill="white")
            _label_thumb(thumb, f"msg_id={message.tg_msg_id}")
            thumbs.append((message.tg_msg_id, thumb.copy()))
        except Exception as exc:
            log.warning(
                "Could not open media image path={} error={}", message.meta.get("media_path"), exc
            )
    if not thumbs:
        return None
    width = 900
    cell = 450
    rows = (len(thumbs) + 1) // 2
    sheet = Image.new("RGB", (width, max(1, rows) * cell), "white")
    for index, (_msg_id, thumb) in enumerate(thumbs):
        x = (index % 2) * cell + max(0, (cell - thumb.width) // 2)
        y = (index // 2) * cell + max(0, (cell - thumb.height) // 2)
        sheet.paste(thumb, (x, y))
    path = (
        output
        / f"contact-sheet-{image_items[0].group_id or image_items[0].tg_chat_id}-{image_items[0].tg_msg_id}-{image_items[-1].tg_msg_id}.jpg"
    )
    sheet.save(path, format="JPEG", quality=88)
    return path


async def analyze_contact_sheet(
    *,
    llm_client: LLMClient,
    model: str,
    sheet_path: Path,
    messages: list[CleanMessage],
) -> tuple[str, Usage]:
    data_url = _image_data_url(sheet_path)
    links = "\n".join(
        f"- msg_id={message.tg_msg_id} link={message.link or ''} text={message.text[:120]}"
        for message in image_messages(messages, limit=12)
    )
    prompt: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": (
                        "Analyze this Telegram image contact sheet. "
                        "Answer in Simplified Chinese with 3-6 concise points. "
                        "Focus on medical knowledge, military/security relevance, news value, "
                        "visible objects, visible text, risks, and conclusions. "
                        "Reference msg_id when a point depends on a specific image. "
                        "If image content and message text differ, trust the image content.\n\n"
                        f"Messages:\n{links}"
                    ),
                },
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        }
    ]
    result = await llm_client.complete(prompt, model, stage="media")
    return result.text, result.usage


def fallback_media_context(messages: list[CleanMessage]) -> str:
    items = []
    for message in messages:
        kind = message.meta.get("media_kind")
        if not kind:
            continue
        if kind == "video":
            items.append(
                f"- msg_id={message.tg_msg_id}: video, playable via source link {message.link or ''}"
            )
        elif kind == "image":
            items.append(f"- msg_id={message.tg_msg_id}: image, source link {message.link or ''}")
        elif kind == "webpage":
            webpage = message.meta.get("webpage") or {}
            items.append(
                f"- msg_id={message.tg_msg_id}: webpage preview "
                f"{webpage.get('title') or ''} {webpage.get('url') or message.link or ''}"
            )
    return "\n".join(items)


def _label_thumb(image: Image.Image, label: str) -> None:
    draw = ImageDraw.Draw(image)
    x0, y0, x1, y1 = 10, 10, min(image.width - 10, 180), 42
    draw.rectangle((x0, y0, x1, y1), fill="white", outline="black")
    draw.text((x0 + 8, y0 + 7), label, fill="black")


def _image_data_url(path: Path) -> str:
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"
