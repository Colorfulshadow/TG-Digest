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
        preferences: str = "",
        media_context: str = "",
    ) -> list[dict[str, str]]:
        base = self._template("base")
        category_template = group.custom_prompt or self._template(group.category.value)
        variables = SafeDict(
            group_title=group.title,
            category=group.category.value,
            time_window=time_window,
            username=username,
            preferences=preferences or "暂无显式偏好反馈。",
            media_context=media_context or "暂无额外媒体分析。",
            messages=self._format_messages(messages, group.max_tokens),
        )
        system = "\n\n".join([base, category_template.format_map(variables)])
        user = (
            "Group: {group_title}\n"
            "Category: {category}\n"
            "Window: {time_window}\n"
            "Username for mentions: {username}\n\n"
            "Preference memory:\n{preferences}\n\n"
            "Media and link context:\n{media_context}\n\n"
            "Messages:\n{messages}"
        ).format_map(variables)
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def reduce_prompt(
        self, summaries_json: str, *, top_n: int, preferences: str = ""
    ) -> list[dict[str, str]]:
        system = (
            "You create the final TG-Digest daily report from group summaries. "
            "Default to concise Simplified Chinese for the title, section labels, and all summaries. "
            "Prioritize items marked mentions_me=true and apply the user's preference memory. "
            "Keep direct-to-user items marked mentions_me=true out of top_items; they will be placed in a separate 与我相关 section. "
            "Preserve links, message_ids, and media fields from group bullets whenever an item is image-derived. "
            "Do not suppress urgent, medical, safety, deadline, or direct-to-user items solely because of dislikes. "
            "Return valid JSON only with keys: title, top_items, sections. "
            "top_items is an array of important items. sections is an object keyed by category."
        )
        user = (
            f"Preference memory:\n{preferences or '暂无显式偏好反馈。'}\n\n"
            f"Pick the top {top_n} must-read items and group all items by category.\n\n"
            f"{summaries_json}"
        )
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
            flags = []
            if message.meta.get("mentions_me"):
                flags.append("SELF_RELATED")
            if message.meta.get("is_from_self"):
                flags.append("FROM_ME")
            if message.meta.get("media_kind"):
                flags.append(f"MEDIA_{str(message.meta['media_kind']).upper()}")
            flag_text = f" flags={','.join(flags)}" if flags else ""
            extra = []
            if message.meta.get("webpage"):
                webpage = message.meta["webpage"]
                extra.append(
                    f"  webpage_title={webpage.get('title', '')} webpage_url={webpage.get('url', '')}"
                )
                if webpage.get("description"):
                    extra.append(f"  webpage_description={webpage.get('description', '')}")
            for context in message.meta.get("url_contexts", []):
                extra.append(f"  link_context={context}")
            if message.meta.get("media_kind") == "video":
                extra.append(f"  video_play_link={message.link or ''}")
            line = (
                f"- id={message.tg_msg_id} ts={message.ts.isoformat()} "
                f"sender={message.sender or 'unknown'} link={message.link or ''}{flag_text}\n"
                f"  {message.text or '[无文字媒体消息]'}"
            )
            if extra:
                line = "\n".join([line, *extra])
            if total + len(line) > max_chars:
                break
            lines.append(line)
            total += len(line)
        return "\n".join(lines)
