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
            "## Today Must Read",
            "",
        ]
        if report.top_items:
            for index, item in enumerate(report.top_items, start=1):
                lines.extend(_item_lines(item, prefix=f"{index}. "))
        else:
            lines.append("No must-read items.")
        lines.append("")
        for category, items in report.sections.items():
            lines.extend([f"## {category.title()}", ""])
            if not items:
                lines.append("No items.")
            for item in items:
                lines.extend(_item_lines(item, prefix="- "))
            lines.append("")
        return "\n".join(lines).strip() + "\n"


def _item_lines(item: ReportItem, *, prefix: str) -> list[str]:
    mention = " [@me]" if item.mentions_me else ""
    lines = [f"{prefix}**{item.title}**{mention}"]
    if item.summary:
        lines.append(f"   {item.summary}")
    if item.links:
        links = " ".join(f"[source]({link})" for link in item.links)
        lines.append(f"   {links}")
    return lines
