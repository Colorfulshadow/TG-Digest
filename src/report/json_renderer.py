from __future__ import annotations

import json

from src.core.models import DailyReport


class JsonReportRenderer:
    name = "json"

    def render(self, report: DailyReport) -> str:
        return json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2)
