from __future__ import annotations

from pathlib import Path

from src.core.models import DailyReport
from src.report.html_renderer import HtmlReportRenderer
from src.report.json_renderer import JsonReportRenderer
from src.report.markdown_renderer import MarkdownReportRenderer


class WebDeliverer:
    name = "web"

    def __init__(
        self,
        output_dir: Path | str = "data/reports",
        *,
        markdown_renderer: MarkdownReportRenderer | None = None,
        html_renderer: HtmlReportRenderer | None = None,
        json_renderer: JsonReportRenderer | None = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.markdown_renderer = markdown_renderer or MarkdownReportRenderer()
        self.html_renderer = html_renderer or HtmlReportRenderer()
        self.json_renderer = json_renderer or JsonReportRenderer()

    async def deliver(self, report: DailyReport) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        stem = f"{report.report_date.isoformat()}-{report.generated_at.strftime('%H%M%S')}"
        (self.output_dir / f"{stem}.md").write_text(
            self.markdown_renderer.render(report),
            encoding="utf-8",
        )
        (self.output_dir / f"{stem}.html").write_text(
            self.html_renderer.render(report),
            encoding="utf-8",
        )
        (self.output_dir / f"{stem}.json").write_text(
            self.json_renderer.render(report),
            encoding="utf-8",
        )
