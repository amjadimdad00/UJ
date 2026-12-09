"""Per-server settings for greetings and reaction roles, saved to one JSON file.

Shape of the file:
{
  "<guild_id>": {
    "greeting": {"enabled": false, "channel_id": null, "message": "..."},
  }
}
"""

import json
import logging
import os
from pathlib import Path
from typing import Any

log = logging.getLogger("bot.guild_settings")

DEFAULT_GREETING_MESSAGE = "Welcome to {server}, {user}! 🌸 You are member #{count}."


def format_greeting(template: str, *, user_mention: str, server: str, count: int) -> str:
    """Fill in the {user}, {server} and {count} placeholders in a greeting."""
    return (
        template.replace("{user}", user_mention)
        .replace("{server}", server)
        .replace("{count}", str(count))
    )


class GuildSettingsStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._data: dict[str, Any] = {}
        self._load()

    # ----- persistence -----------------------------------------------------------------

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("top level is not an object")
            self._data = data
        except (OSError, ValueError) as error:
            log.warning("Guild settings unreadable (%s); starting empty", error)
            self._data = {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)  # swap in the new file in one step

    def _guild(self, guild_id: int) -> dict[str, Any]:
        return self._data.setdefault(str(guild_id), {})

    # ----- greetings -------------------------------------------------------------------

    def get_greeting(self, guild_id: int) -> dict[str, Any]:
        saved = self._data.get(str(guild_id), {}).get("greeting", {})
        return {
            "enabled": bool(saved.get("enabled", False)),
            "channel_id": saved.get("channel_id"),
            "message": saved.get("message") or DEFAULT_GREETING_MESSAGE,
        }

    def update_greeting(self, guild_id: int, **changes: Any) -> dict[str, Any]:
        greeting = self.get_greeting(guild_id)
        greeting.update(changes)
        self._guild(guild_id)["greeting"] = greeting
        self._save()
        return greeting
