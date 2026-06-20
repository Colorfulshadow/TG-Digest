from __future__ import annotations

from pathlib import Path

from src.core.models import Category, CleanMessage, GroupConfig


class SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


class PromptRegistry:
    def __init__(self, prompt_dir: Path | str = "config/prompts") -> None:
        self.prompt_dir = Path(prompt_dir)

    def build(
        self,
        group: GroupConfig,
        messages: list[CleanMessage],
        *,
        username: str = "",
        time_window: str = "24h",
    ) -> list[dict[str, str]]:
        base = self._template("base")
        category_template = group.custom_prompt or self._template(group.category.value)
        variables = SafeDict(
            group_title=group.title,
            category=group.category.value,
            time_window=time_window,
            username=username,
            messages=self._format_messages(messages, group.max_tokens),
        )
        system = "\n\n".join([base, category_template.format_map(variables)])
        user = (
            "Group: {group_title}\n"
            "Category: {category}\n"
            "Window: {time_window}\n"
            "Username for mentions: {username}\n\n"
            "Messages:\n{messages}"
        ).format_map(variables)
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def reduce_prompt(self, summaries_json: str, *, top_n: int) -> list[dict[str, str]]:
        system = (
            "You create the final TG-Digest daily report from group summaries. "
            "Default to concise Simplified Chinese for the title, section labels, and all summaries. "
            "Return valid JSON only with keys: title, top_items, sections. "
            "top_items is an array of important items. sections is an object keyed by category."
        )
        user = f"Pick the top {top_n} must-read items and group all items by category.\n\n{summaries_json}"
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def _template(self, name: str) -> str:
        path = self.prompt_dir / f"{name}.txt"
        if not path.exists():
            if name not in {category.value for category in Category}:
                raise FileNotFoundError(path)
            path = self.prompt_dir / "generic.txt"
        return path.read_text(encoding="utf-8")

    @staticmethod
    def _format_messages(messages: list[CleanMessage], max_tokens: int) -> str:
        max_chars = max_tokens * 4
        lines: list[str] = []
        total = 0
        for message in messages:
            line = (
                f"- id={message.tg_msg_id} ts={message.ts.isoformat()} "
                f"sender={message.sender or 'unknown'} link={message.link or ''}\n"
                f"  {message.text}"
            )
            if total + len(line) > max_chars:
                break
            lines.append(line)
            total += len(line)
        return "\n".join(lines)
