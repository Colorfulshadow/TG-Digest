from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.core.models import DailyReport


class HtmlReportRenderer:
    name = "html"

    def __init__(self, template_dir: Path | str = "src/web/ui/templates") -> None:
        self.env = Environment(
            loader=FileSystemLoader(str(template_dir)),
            autoescape=select_autoescape(["html", "xml"]),
        )

    def render(self, report: DailyReport) -> str:
        template = self.env.get_template("report.html")
        return template.render(report=report)
