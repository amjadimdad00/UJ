import asyncio
import logging
import os
from pathlib import Path

import discord
from discord.ext import commands
from dotenv import load_dotenv

from configs.personality import MEMORY_SETTINGS, MODERATION_SETTINGS
from services.ai_responses import AIResponseService
from services.memory import MemoryStore
from services.prefix_commands import register_prefix_commands
from services.progressive_moderation import ProgressiveModerationStore
from services.guild_settings import GuildSettingsStore
from services.saved_embeds import SavedEmbedStore

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")
log = logging.getLogger("bot")


def _configured_guild_id(value: str | None) -> int | None:
    if not value or not value.strip():
        return None
    try:
        guild_id = int(value.strip())
    except ValueError:
        guild_id = 0
    if guild_id <= 0:
        log.error("GUILD_ID must be a positive numeric Discord server ID; syncing globally")
        return None
    return guild_id


class Bot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True  # must also be enabled in the Developer Portal
        intents.members = True  # enable Server Members Intent in the Portal
        super().__init__(command_prefix=("!", "?"), intents=intents)
        self.data_path = Path(__file__).resolve().parent / "data"
        self.data_path.mkdir(parents=True, exist_ok=True)
        self.ai_responses = AIResponseService()
        self.guild_settings = GuildSettingsStore(self.data_path / "guild_settings.json")
        self.saved_embeds = SavedEmbedStore(self.data_path / "saved_embeds.json")
        self.memory = MemoryStore(self.data_path / "memory.json", **MEMORY_SETTINGS)
        violations_path = os.getenv("MODERATION_VIOLATIONS_FILE") or "data/moderation_violations.json"
        if not os.path.isabs(violations_path):
            violations_path = str(Path(__file__).parent / violations_path)
        self.moderation_store = ProgressiveModerationStore(
            violations_path,
            minor_decay_days=MODERATION_SETTINGS["minor_violation_decay_days"],
            serious_decay_days=MODERATION_SETTINGS["serious_violation_decay_days"],
            processed_message_limit=MODERATION_SETTINGS["processed_message_limit"],
        )

    async def close(self) -> None:
        """Unload cogs first so their background tasks stop before shared clients close."""
        try:
            for cog_name in tuple(self.cogs):
                try:
                    await self.remove_cog(cog_name)
                except Exception:
                    log.exception("Failed to unload cog %s during shutdown", cog_name)
            self.memory.flush(force=True)
            await self.ai_responses.close()
        finally:
            await super().close()

    def log_error(self, error: Exception) -> None:
        log.error("Command error", exc_info=error)

    async def setup_hook(self) -> None:
        birthday_channel = os.getenv("BIRTHDAY_CHANNEL_ID", "").strip()
        if birthday_channel and (not birthday_channel.isdecimal() or int(birthday_channel) <= 0):
            log.warning("BIRTHDAY_CHANNEL_ID is invalid; automatic birthday announcements will be skipped")
        if not birthday_channel:
            log.warning("BIRTHDAY_CHANNEL_ID is not configured; automatic birthday announcements are unavailable")

        # Load every file in cogs/ as an extension
        for file in (Path(__file__).parent / "cogs").glob("*.py"):
            if not file.name.startswith("_"):
                await self.load_extension(f"cogs.{file.stem}")
                log.info("Loaded cog: %s", file.stem)

        register_prefix_commands(self)

        # Syncing to one server updates slash commands instantly
        guild_id = _configured_guild_id(GUILD_ID)
        if guild_id is not None:
            stale_global_commands = await self.tree.fetch_commands()
            for command in stale_global_commands:
                if command.name == "warnings":
                    await command.delete()
                    log.info("Removed stale global /warnings command")
            guild = discord.Object(id=guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
        else:
            synced = await self.tree.sync()
        log.info("Synced %d slash command(s)", len(synced))

    async def on_ready(self) -> None:
        log.info("Logged in as %s (ID: %s)", self.user, self.user.id)


async def main() -> None:
    if not TOKEN:
        raise SystemExit("DISCORD_TOKEN is missing. Copy .env.example to .env and add it.")
    discord.utils.setup_logging()
    async with Bot() as bot:
        await bot.start(TOKEN)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
