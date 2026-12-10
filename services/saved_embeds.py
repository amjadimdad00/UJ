
"""Saved embeds: store reusable embeds separately for each Discord server."""

import json
import logging
import os
import re
import secrets
from pathlib import Path
from typing import Any

log = logging.getLogger("bot.saved_embeds")

_KEY_PATTERN = re.compile(r"[a-z0-9_-]{1,32}")


def normalize_key(text: str) -> str | None:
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
                raise ValueError("Top level must be an object.")

            self._data = data

        except (OSError, ValueError) as error:
            log.warning("Saved embeds unreadable: %s", error)
            self._data = {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(self._data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        os.replace(tmp, self.path)

    def generate_key(self, guild_id: int) -> str:
        """Generate a unique, collision-checked embed key."""

        saved = self._data.setdefault(str(guild_id), {})

        while True:
            key = f"embed-{secrets.token_hex(3)}"

            if key not in saved:
                return key

    def create(self, guild_id: int, embed: dict[str, Any]) -> str:
        """Create an embed with an automatically generated unique key."""

        key = self.generate_key(guild_id)
        self.save(guild_id, key, embed)

        return key

    def save(
        self,
        guild_id: int,
        key: str,
        embed: dict[str, Any],
    ) -> bool:
        """Save an embed. Returns True if an existing key was replaced."""

        saved = self._data.setdefault(str(guild_id), {})

        replaced = key in saved
        saved[key] = embed

        self._save()

        return replaced

    def get(
        self,
        guild_id: int,
        key: str,
    ) -> dict[str, Any] | None:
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

    def count(self, guild_id: int) -> int:
        return len(self._data.get(str(guild_id), {}))
