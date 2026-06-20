from __future__ import annotations

from src.core.models import DailyReport, ReportItem


class MarkdownReportRenderer:
    name = "markdown"

    def render(self, report: DailyReport) -> str:
        lines = [
            f"# {report.title}",
            "",
            f"Generated: {report.generated_at.isoformat()}",
            "",
        ]
        if report.personal_items:
            lines.extend(["## 与我相关", ""])
            for index, item in enumerate(report.personal_items, start=1):
                lines.extend(_item_lines(item, prefix=f"{index}. "))
            lines.append("")
        lines.extend(["## 今日必读", ""])
        if report.top_items:
            for index, item in enumerate(report.top_items, start=1):
                lines.extend(_item_lines(item, prefix=f"{index}. "))
        else:
            lines.append("暂无今日必读。")
        lines.append("")
        for category, items in report.sections.items():
            lines.extend([f"## {category}", ""])
            if not items:
                lines.append("暂无内容。")
            for item in items:
                lines.extend(_item_lines(item, prefix="- "))
            lines.append("")
        return "\n".join(lines).strip() + "\n"


def _item_lines(item: ReportItem, *, prefix: str) -> list[str]:
    mention = " [@me]" if item.mentions_me else ""
    lines = [f"{prefix}**{item.title}**{mention}"]
    if item.summary:
        lines.append(f"   {item.summary}")
    for media in item.media:
        src = media.url or media.path
        if media.kind == "image" and src:
            lines.append(f"   ![{item.title}]({src})")
    if item.links:
        links = " ".join(f"[source]({link})" for link in item.links)
        lines.append(f"   {links}")
    return lines
