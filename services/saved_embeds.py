"""Saved embeds: keep an embed under a short key so it can be posted again to any channel.

File shape:
{
  "<guild_id>": {
    "<key>": {"title": "", "description": "", "color": 16711780, "footer": "", "image_url": ""}
  }
}
"""

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

log = logging.getLogger("bot.saved_embeds")

_KEY_PATTERN = re.compile(r"[a-z0-9_-]{1,32}")


def normalize_key(text: str) -> str | None:
    """Lowercase the key. Return None if it has anything except letters, numbers, '-' or '_'."""
    key = text.strip().lower()
    return key if _KEY_PATTERN.fullmatch(key) else None


class SavedEmbedStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._data: dict[str, dict[str, dict[str, Any]]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("top level is not an object")
            self._data = data
        except (OSError, ValueError) as error:
            log.warning("Saved embeds unreadable (%s); starting empty", error)
            self._data = {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def save(self, guild_id: int, key: str, embed: dict[str, Any]) -> bool:
        """Store an embed. Returns True if it replaced an existing one with the same key."""
        saved = self._data.setdefault(str(guild_id), {})
        replaced = key in saved
        saved[key] = embed
        self._save()
        return replaced

    def get(self, guild_id: int, key: str) -> dict[str, Any] | None:
        return self._data.get(str(guild_id), {}).get(key)

    def delete(self, guild_id: int, key: str) -> bool:
        saved = self._data.get(str(guild_id), {})
        if key not in saved:
            return False
        del saved[key]
        self._save()
        return True

    def list_keys(self, guild_id: int) -> list[str]:
        return sorted(self._data.get(str(guild_id), {}))