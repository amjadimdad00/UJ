import json
import logging
import os
import asyncio
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from configs.personality import MODERATION_SETTINGS, RELATIONSHIP, SPECIAL_USERS, is_special_user

WARN_FILE = Path(__file__).parent.parent / "data" / "warnings.json"
NO_REASON = "No reason given"
log = logging.getLogger("bot.moderation")


def load_warns() -> dict:
    return json.loads(WARN_FILE.read_text(encoding="utf-8")) if WARN_FILE.exists() else {}


def save_warns(data: dict) -> None:
    WARN_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary_file = WARN_FILE.with_suffix(".tmp")
    temporary_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary_file.replace(WARN_FILE)


def hierarchy_error(
    i: discord.Interaction,
    target: discord.Member,
    *,
    check_role_hierarchy: bool = True,
) -> str | None:
    if target.id in (i.user.id, i.client.user.id, i.guild.owner_id):
        return "Is member par yeh action nahi ho sakta."
    if not check_role_hierarchy:
        return None
    if i.user.id != i.guild.owner_id and target.top_role >= i.user.top_role:
        return "Is member ka role aap ke barabar ya upar hai."
    if target.top_role >= i.guild.me.top_role:
        return "Mera role is member se neeche hai. Server Settings > Roles mein bot ka role upar karein."
    return None


async def send_ai_response(
    i: discord.Interaction,
    situation: str,
    fallback: str,
    *,
    ephemeral: bool = False,
    facts: str | None = None,
) -> None:
    await i.client.ai_responses.respond(
        i,
        situation,
        fallback,
        ephemeral=ephemeral,
        facts=facts,
        special_user=is_special_user(i.user.id),
    )


async def deny(
    i: discord.Interaction,
    target,
    *,
    check_role_hierarchy: bool = True,
) -> bool:
    if isinstance(target, discord.Member) and (
        error := hierarchy_error(i, target, check_role_hierarchy=check_role_hierarchy)
    ):
        await send_ai_response(
            i,
            "A moderation request was blocked by the Discord role hierarchy. Explain briefly "
            "that the action cannot be performed.",
            error,
            ephemeral=True,
        )
        return True
    return False


def perms(**needed):
    """Require the permission from both the user and the bot, and hide the command from others."""
    def wrap(func):
        func = app_commands.checks.has_permissions(**needed)(func)
        func = app_commands.checks.bot_has_permissions(**needed)(func)
        func = app_commands.default_permissions(**needed)(func)
        return app_commands.guild_only()(func)
    return wrap


def _format_timestamp(value) -> str:
    if not value:
        return "Not recorded"
    try:
        if isinstance(value, (int, float)):
            timestamp = datetime.fromtimestamp(value, tz=timezone.utc)
        else:
            timestamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            timestamp = timestamp.astimezone(timezone.utc)
        return timestamp.strftime("%Y-%m-%d %H:%M UTC")
    except (OverflowError, OSError, TypeError, ValueError):
        return str(value)[:80]


def _duration_text(seconds: int | None) -> str:
    if seconds is None:
        return "Until manually unbanned"
    try:
        seconds = max(int(seconds), 0)
    except (TypeError, ValueError, OverflowError):
        return "Not recorded"
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes = seconds // 60
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes or not parts:
        parts.append(f"{minutes}m")
    return " ".join(parts)


def _authorized_moderator(user, guild) -> bool:
    permissions = getattr(user, "guild_permissions", None)
    return bool(
        guild is not None
        and (
            user.id == guild.owner_id
            or getattr(permissions, "administrator", False)
            or getattr(permissions, "moderate_members", False)
        )
    )


def _violations_permission_check(interaction: discord.Interaction) -> bool:
    return is_special_user(interaction.user.id) or _authorized_moderator(
        interaction.user,
        interaction.guild,
    )


def _nuke_command_type(interaction: discord.Interaction) -> str:
    return "?nuke" if getattr(interaction, "is_prefix_command", False) else "/nuke"


def _is_supported_nuke_channel(channel) -> bool:
    return (
        isinstance(channel, discord.TextChannel)
        and channel.type == discord.ChannelType.text
    )


def _nuke_permission_error(channel, moderator, bot_member) -> str | None:
    moderator_permissions = channel.permissions_for(moderator)
    if not moderator_permissions.manage_channels:
        return "You need the **Manage Channels** permission in this channel."
    if bot_member is None:
        return "I couldn't verify my server member and permissions."
    bot_permissions = channel.permissions_for(bot_member)
    missing = [
        permission
        for permission in ("manage_channels", "view_channel", "send_messages", "embed_links")
        if not getattr(bot_permissions, permission, False)
    ]
    if missing:
        names = ", ".join(permission.replace("_", " ").title() for permission in missing)
        return f"I need these channel permissions to replace and announce the channel: **{names}**."
    return None


class NukeConfirmationView(discord.ui.View):
    def __init__(
        self,
        cog: "Moderation",
        requester_id: int,
        guild: discord.Guild,
        channel: discord.TextChannel,
        command_type: str,
    ) -> None:
        super().__init__(timeout=60)
        self.cog = cog
        self.requester_id = requester_id
        self.guild = guild
        self.channel = channel
        self.command_type = command_type
        self._finished = False
        self._running = False
        self.message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.requester_id:
            await interaction.response.send_message(
                "Only the moderator who requested this channel replacement can use these buttons.",
                ephemeral=True,
            )
            return False
        return True

    async def on_timeout(self) -> None:
        if self._finished or self._running:
            return
        self._finished = True
        await self.cog._log_nuke(
            "cancelled",
            self.command_type,
            self.requester_id,
            self.guild,
            self.channel,
            details="Confirmation expired; no channel was changed.",
        )
        if self.message is not None:
            try:
                await self.message.edit(
                    embed=discord.Embed(
                        title="Nuke cancelled",
                        description="Confirmation expired. The channel was not changed.",
                        color=discord.Color.light_grey(),
                    ),
                    view=None,
                )
            except discord.HTTPException:
                log.exception("Could not update expired nuke confirmation for channel %s", self.channel.id)

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        if self._finished or self._running:
            await interaction.response.send_message(
                "This nuke confirmation has already been handled.",
                ephemeral=True,
            )
            return
        self._running = True
        await interaction.response.defer()
        embed = await self.cog._execute_nuke(self)
        self._finished = True
        self.stop()
        await interaction.edit_original_response(embed=embed, view=None)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        if self._finished or self._running:
            await interaction.response.send_message(
                "This nuke confirmation has already been handled.",
                ephemeral=True,
            )
            return
        self._finished = True
        self.stop()
        await self.cog._log_nuke(
            "cancelled",
            self.command_type,
            self.requester_id,
            self.guild,
            self.channel,
            details="The moderator cancelled; no channel was changed.",
        )
        await interaction.response.edit_message(
            embed=discord.Embed(
                title="Nuke cancelled",
                description="The channel was not changed.",
                color=discord.Color.light_grey(),
            ),
            view=None,
        )


class ViolationsReportView(discord.ui.View):
    def __init__(
        self,
        requester_id: int,
        pages: list[discord.Embed],
        *,
        delete_on_close: bool = False,
    ) -> None:
        super().__init__(timeout=300)
        self.requester_id = requester_id
        self.pages = pages
        self.page_index = 0
        self.delete_on_close = delete_on_close
        self._sync_buttons()

    async def on_timeout(self) -> None:
        if self.delete_on_close and self.message is not None:
            try:
                await self.message.delete()
            except discord.NotFound:
                pass

    def _sync_buttons(self) -> None:
        self.previous.disabled = self.page_index == 0
        self.next.disabled = self.page_index >= len(self.pages) - 1

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.requester_id:
            await interaction.response.send_message(
                "Only the person who requested this private report can use these controls.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Previous", style=discord.ButtonStyle.secondary)
    async def previous(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.page_index = max(self.page_index - 1, 0)
        self._sync_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page_index], view=self)

    @discord.ui.button(label="Next", style=discord.ButtonStyle.primary)
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.page_index = min(self.page_index + 1, len(self.pages) - 1)
        self._sync_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page_index], view=self)

    @discord.ui.button(label="Close", style=discord.ButtonStyle.danger)
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.delete_on_close:
            await interaction.response.defer()
            try:
                await interaction.message.delete()
            except discord.NotFound:
                pass
            return
        await interaction.response.edit_message(
            content="Moderation report closed.",
            embed=None,
            view=None,
        )


class ClearMembersDMView(discord.ui.View):
    def __init__(
        self,
        cog: "Moderation",
        requester_id: int,
        guild: discord.Guild,
        *,
        delete_on_finish: bool = False,
    ) -> None:
        super().__init__(timeout=180)
        self.cog = cog
        self.requester_id = requester_id
        self.guild = guild
        self.delete_on_finish = delete_on_finish
        self.message: discord.Message | None = None

    async def on_timeout(self) -> None:
        if self.delete_on_finish and self.message is not None:
            try:
                await self.message.delete()
            except discord.NotFound:
                pass

    async def _authorized(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.requester_id:
            await interaction.response.send_message(
                "Only the requester can confirm this cleanup.",
                ephemeral=True,
            )
            return False
        return await self.cog._cleanup_authorized(interaction)

    @discord.ui.button(label="Start DM cleanup", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not await self._authorized(interaction):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        used_member_cache = False
        fetch_members = getattr(self.guild, "fetch_members", None)
        try:
            if callable(fetch_members):
                all_members = [member async for member in fetch_members(limit=None)]
            else:
                used_member_cache = True
                all_members = list(self.guild.members)
        except (discord.Forbidden, discord.HTTPException):
            log.warning(
                "Could not fetch the complete member list for DM cleanup; using the guild cache",
                exc_info=True,
            )
            used_member_cache = True
            all_members = list(self.guild.members)
        members = [
            member
            for member in all_members
            if not member.bot and not is_special_user(member.id)
        ]
        special_excluded = sum(1 for member in all_members if is_special_user(member.id))
        processed = 0
        accessed = 0
        found = 0
        deleted = 0
        inaccessible = 0
        deletion_failures = 0
        bot_id = getattr(self.cog.bot.user, "id", None)

        for index, member in enumerate(members, start=1):
            processed += 1
            try:
                dm = await member.create_dm()
                accessible = True
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                accessible = False
            if not accessible:
                inaccessible += 1
                continue
            accessed += 1
            try:
                async for message in dm.history(limit=None):
                    if message.author.id != bot_id:
                        continue
                    found += 1
                    try:
                        await message.delete()
                        deleted += 1
                    except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                        deletion_failures += 1
                    await asyncio.sleep(0.25)
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                inaccessible += 1
            if index % 10 == 0:
                try:
                    await interaction.edit_original_response(
                        content=(
                            f"DM cleanup in progress: {processed}/{len(members)} members processed; "
                            f"{accessed} DMs accessed; {found} bot messages found; "
                            f"{deleted} deleted."
                        )
                    )
                except discord.HTTPException:
                    log.warning(
                        "Could not update /clearmembersdm progress for requester %s",
                        self.requester_id,
                        exc_info=True,
                    )
            await asyncio.sleep(0.5)

        summary = (
            "**DM cleanup complete**\n"
            f"- Members processed: {processed}\n"
            f"- DM conversations successfully accessed: {accessed}\n"
            f"- Bot messages found: {found}\n"
            f"- Messages successfully deleted: {deleted}\n"
            f"- Members whose DMs could not be accessed: {inaccessible}\n"
            f"- Deletion failures: {deletion_failures}\n"
            f"- SPECIAL-user accounts excluded: {special_excluded}"
        )
        if used_member_cache:
            summary += "\n- Note: Discord member enumeration was limited to the currently available server cache."
        if self.delete_on_finish:
            await interaction.delete_original_response()
            result_message = await interaction.followup.send(
                summary,
                ephemeral=True,
                wait=True,
            )
            await result_message.delete(delay=15)
        else:
            await interaction.edit_original_response(content=summary, view=None)
        await self.cog._post_moderation_log(
            f"🧹 /clearmembersdm by {interaction.user} ({interaction.user.id}) | "
            f"members_processed={processed}, dms_accessed={accessed}, bot_messages_found={found}, "
            f"deleted={deleted}, inaccessible={inaccessible}, deletion_failures={deletion_failures}, "
            f"special_excluded={special_excluded}, cache_limited={used_member_cache}"
        )
        if self.delete_on_finish:
            try:
                await interaction.message.delete()
            except discord.NotFound:
                pass

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not await self._authorized(interaction):
            return
        if self.delete_on_finish:
            await interaction.response.defer()
            try:
                await interaction.message.delete()
            except discord.NotFound:
                pass
            return
        await interaction.response.edit_message(
            content="DM cleanup cancelled; no messages were deleted.",
            view=None,
        )


class ClearSpecialDMView(discord.ui.View):
    def __init__(
        self,
        cog: "Moderation",
        requester_id: int,
        special_user_id: int,
        messages: list[discord.Message],
        *,
        delete_on_finish: bool = False,
    ) -> None:
        super().__init__(timeout=120)
        self.cog = cog
        self.requester_id = requester_id
        self.special_user_id = special_user_id
        self.messages = messages
        self.delete_on_finish = delete_on_finish
        self.message: discord.Message | None = None

    async def on_timeout(self) -> None:
        if self.delete_on_finish and self.message is not None:
            try:
                await self.message.delete()
            except discord.NotFound:
                pass

    async def _authorized(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.requester_id:
            await interaction.response.send_message(
                "Only the person who requested this cleanup can confirm it.",
                ephemeral=True,
            )
            return False
        return await self.cog._cleanup_authorized(interaction)

    @discord.ui.button(label="Confirm deletion", style=discord.ButtonStyle.danger)
    async def confirm(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        if not await self._authorized(interaction):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        deleted = 0
        failed = 0
        unavailable = 0
        for message in self.messages:
            if message.author.id != getattr(self.cog.bot.user, "id", None):
                continue
            try:
                await message.delete()
                deleted += 1
            except discord.NotFound:
                unavailable += 1
            except (discord.Forbidden, discord.HTTPException):
                failed += 1
                log.warning(
                    "Could not delete bot-authored SPECIAL-user DM %s",
                    message.id,
                    exc_info=True,
                )
            await asyncio.sleep(0.25)
        report = (
            f"Found {len(self.messages)} bot-authored message(s); successfully deleted {deleted}. "
            f"{unavailable} were already unavailable and {failed} deletion(s) failed."
        )
        if self.delete_on_finish:
            await interaction.delete_original_response()
            result_message = await interaction.followup.send(
                report,
                ephemeral=True,
                wait=True,
            )
            await result_message.delete(delay=15)
        else:
            await interaction.edit_original_response(content=report, view=None)
        await self.cog._post_moderation_log(
            f"🧹 SPECIAL-user DM cleanup by {interaction.user} ({interaction.user.id}) "
            f"for user {self.special_user_id}: found={len(self.messages)}, "
            f"deleted={deleted}, unavailable={unavailable}, failed={failed}."
        )
        if self.delete_on_finish:
            try:
                await interaction.message.delete()
            except discord.NotFound:
                pass

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        if not await self._authorized(interaction):
            return
        if self.delete_on_finish:
            await interaction.response.defer()
            try:
                await interaction.message.delete()
            except discord.NotFound:
                pass
            return
        await interaction.response.edit_message(
            content="SPECIAL-user DM cleanup cancelled; no messages were deleted.",
            view=None,
        )


class Moderation(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def _moderation_store(self):
        store = getattr(self.bot, "moderation_store", None)
        if store is not None:
            return store
        get_cog = getattr(self.bot, "get_cog", None)
        chatbot = get_cog("Chatbot") if callable(get_cog) else None
        return getattr(chatbot, "violation_store", None) if chatbot else None

    async def _post_moderation_log(self, text: str) -> None:
        raw_channel_id = os.getenv("LOG_CHANNEL_ID", "").strip()
        raw_review_channel_id = os.getenv("MODERATION_REVIEW_CHANNEL_ID", "").strip()
        try:
            channel_id = int(raw_channel_id) if raw_channel_id else 0
        except ValueError:
            log.error("LOG_CHANNEL_ID must be a numeric Discord channel ID")
            return
        try:
            review_channel_id = int(raw_review_channel_id) if raw_review_channel_id else 0
        except ValueError:
            log.error("MODERATION_REVIEW_CHANNEL_ID must be a numeric Discord channel ID")
            review_channel_id = 0
        if channel_id and channel_id == review_channel_id:
            log.error(
                "Skipping moderation log post because LOG_CHANNEL_ID and "
                "MODERATION_REVIEW_CHANNEL_ID are identical"
            )
            return
        channel = self.bot.get_channel(channel_id) if channel_id else None
        if channel is None and channel_id and hasattr(self.bot, "fetch_channel"):
            try:
                channel = await self.bot.fetch_channel(channel_id)
            except discord.HTTPException:
                log.exception("Could not access moderation log channel %s", channel_id)
                return
        if channel is None:
            log.error("Cannot post moderation audit: configure a valid LOG_CHANNEL_ID")
            return
        try:
            await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.exception("Could not post moderation audit to channel %s", channel_id)

    async def _log_nuke(
        self,
        status: str,
        command_type: str,
        moderator_id: int,
        guild: discord.Guild,
        original: discord.TextChannel,
        *,
        replacement: discord.TextChannel | None = None,
        details: str,
    ) -> None:
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        moderator = guild.get_member(moderator_id)
        moderator_label = f"{moderator} ({moderator_id})" if moderator else str(moderator_id)
        replacement_info = (
            f"{replacement.name} ({replacement.id})" if replacement else "Not created"
        )
        await self._post_moderation_log(
            f"💥 Nuke {status.upper()} | command={command_type} | moderator={moderator_label} | "
            f"original={original.name} ({original.id}) | replacement={replacement_info} | "
            f"server={guild.id} | timestamp={timestamp} | details={details}"
        )

    async def _remove_unneeded_replacement(
        self,
        replacement: discord.TextChannel,
    ) -> bool:
        try:
            await replacement.delete(reason="Rolling back an incomplete channel nuke")
        except discord.HTTPException:
            log.exception("Could not remove incomplete replacement channel %s", replacement.id)
            return False
        return True

    async def _execute_nuke(self, view: NukeConfirmationView) -> discord.Embed:
        guild = view.guild
        original = view.channel
        replacement = None

        moderator = guild.get_member(view.requester_id)
        if moderator is None:
            try:
                moderator = await guild.fetch_member(view.requester_id)
            except discord.HTTPException:
                log.exception("Could not revalidate nuke moderator %s", view.requester_id)
                await self._log_nuke(
                    "failed", view.command_type, view.requester_id, guild, original,
                    details="Could not revalidate the moderator at confirmation time.",
                )
                return discord.Embed(
                    title="Nuke not completed",
                    description="I couldn't revalidate your server membership. The channel was not changed.",
                    color=discord.Color.red(),
                )

        if not _is_supported_nuke_channel(original):
            await self._log_nuke(
                "failed", view.command_type, view.requester_id, guild, original,
                details="The source is no longer an ordinary text channel.",
            )
            return discord.Embed(
                title="Nuke not completed",
                description="This is no longer a supported text channel. Nothing was changed.",
                color=discord.Color.red(),
            )

        permission_error = _nuke_permission_error(original, moderator, guild.me)
        if permission_error:
            await self._log_nuke(
                "failed", view.command_type, view.requester_id, guild, original,
                details=f"Permission revalidation failed: {permission_error}",
            )
            return discord.Embed(
                title="Nuke not completed",
                description=f"{permission_error}\nThe channel was not changed.",
                color=discord.Color.red(),
            )

        position = original.position
        overwrites = original.overwrites
        channel_settings = {
            "category_id": original.category_id,
            "topic": original.topic,
            "slowmode_delay": original.slowmode_delay,
            "nsfw": original.nsfw,
            "overwrites": overwrites,
            "default_auto_archive_duration": original.default_auto_archive_duration,
            "default_thread_slowmode_delay": original.default_thread_slowmode_delay,
        }

        try:
            replacement = await guild.create_text_channel(
                name=original.name,
                category=original.category,
                topic=channel_settings["topic"],
                slowmode_delay=channel_settings["slowmode_delay"],
                nsfw=channel_settings["nsfw"],
                overwrites=channel_settings["overwrites"],
                position=position,
                default_auto_archive_duration=channel_settings[
                    "default_auto_archive_duration"
                ],
                default_thread_slowmode_delay=channel_settings[
                    "default_thread_slowmode_delay"
                ],
                reason=f"Channel nuke requested by {moderator} ({moderator.id})",
            )
            await replacement.edit(
                position=position,
                reason="Preserving the channel position during a nuke",
            )
        except discord.HTTPException:
            log.exception("Could not create/configure replacement for channel %s", original.id)
            rolled_back = (
                await self._remove_unneeded_replacement(replacement)
                if replacement is not None
                else True
            )
            details = (
                "Replacement creation or initial configuration failed; "
                + ("the incomplete replacement was removed." if rolled_back else
                   f"the incomplete replacement {replacement.name} ({replacement.id}) remains.")
            )
            await self._log_nuke(
                "failed", view.command_type, view.requester_id, guild, original,
                replacement=replacement, details=details,
            )
            return discord.Embed(
                title="Nuke not completed",
                description=(
                    "I couldn't create or configure the replacement. The original channel "
                    + ("is unchanged." if rolled_back else
                       f"is unchanged, but the empty replacement {replacement.mention} remains.")
                ),
                color=discord.Color.red(),
            )

        actual_settings = {
            "category_id": replacement.category_id,
            "topic": replacement.topic,
            "slowmode_delay": replacement.slowmode_delay,
            "nsfw": replacement.nsfw,
            "overwrites": replacement.overwrites,
            "default_auto_archive_duration": replacement.default_auto_archive_duration,
            "default_thread_slowmode_delay": replacement.default_thread_slowmode_delay,
        }
        permission_error = _nuke_permission_error(replacement, moderator, guild.me)
        if (
            actual_settings != channel_settings
            or permission_error is not None
        ):
            rolled_back = await self._remove_unneeded_replacement(replacement)
            details = (
                "Replacement settings/permission verification failed"
                + (f" ({permission_error})" if permission_error else "")
                + "; "
                + ("the incomplete replacement was removed." if rolled_back else
                   f"the incomplete replacement {replacement.name} ({replacement.id}) remains.")
            )
            await self._log_nuke(
                "failed", view.command_type, view.requester_id, guild, original,
                replacement=replacement, details=details,
            )
            description = (
                "The replacement didn't retain all original settings, so I kept the original channel. "
                + (
                    "The incomplete replacement was removed."
                    if rolled_back
                    else f"The empty replacement {replacement.mention} remains and needs manual cleanup."
                )
            )
            return discord.Embed(
                title="Nuke not completed",
                description=description,
                color=discord.Color.red(),
            )

        source_delete_confirmed = False
        try:
            await original.delete(reason=f"Replaced by channel nuke from {moderator} ({moderator.id})")
            source_delete_confirmed = True
        except discord.HTTPException:
            log.exception("Could not delete original channel %s after replacement creation", original.id)
            fetch_channel = getattr(self.bot, "fetch_channel", None)
            original_is_present = None
            if callable(fetch_channel):
                try:
                    await fetch_channel(original.id)
                except discord.NotFound:
                    source_delete_confirmed = True
                except discord.HTTPException:
                    log.exception(
                        "Could not verify whether original channel %s still exists",
                        original.id,
                    )
                else:
                    original_is_present = True
            if not source_delete_confirmed:
                if original_is_present is True:
                    rolled_back = await self._remove_unneeded_replacement(replacement)
                else:
                    rolled_back = False
                if original_is_present is True:
                    details = (
                        "The source still exists; "
                        + (
                            "the replacement was removed."
                            if rolled_back
                            else "rollback failed and the replacement remains."
                        )
                    )
                else:
                    details = (
                        "Source deletion could not be verified; the replacement was retained "
                        "to avoid removing the only remaining channel."
                    )
                await self._log_nuke(
                    "failed", view.command_type, view.requester_id, guild, original,
                    replacement=replacement, details=details,
                )
                if original_is_present is True:
                    description = (
                        "The original channel still exists. "
                        + (
                            "I removed the replacement."
                            if rolled_back
                            else f"I couldn't remove the replacement {replacement.mention}; both channels remain."
                        )
                    )
                else:
                    description = (
                        "I couldn't confirm whether the original channel was deleted. "
                        f"I left {replacement.mention} in place to avoid removing the only remaining channel. "
                        "The original may also still exist; please check the channel list."
                    )
                return discord.Embed(
                    title=(
                        "Nuke not completed"
                        if original_is_present is True
                        else "Nuke status uncertain"
                    ),
                    description=description,
                    color=discord.Color.orange(),
                )

        position_warning = ""
        try:
            await replacement.edit(
                position=position,
                reason="Restoring the original channel position after a nuke",
            )
        except discord.HTTPException:
            position_warning = " I couldn't restore its exact position, so it may appear elsewhere in the category."
            log.exception("Could not restore channel position for replacement %s", replacement.id)

        announcement_sent = True
        try:
            await replacement.send(
                embed=discord.Embed(
                    title="Channel refreshed",
                    description=(
                        f"This channel replaced **#{original.name}**. Its settings and permission "
                        "overwrites were preserved, but its previous message history was not transferred."
                    ),
                    color=discord.Color.blurple(),
                )
            )
        except discord.HTTPException:
            announcement_sent = False
            log.exception("Could not post nuke completion message in channel %s", replacement.id)

        details = (
            f"Original deleted; replacement settings verified; "
            f"completion announcement={'sent' if announcement_sent else 'failed'}; "
            f"position={'restored' if not position_warning else 'not restored'}."
        )
        await self._log_nuke(
            "succeeded", view.command_type, view.requester_id, guild, original,
            replacement=replacement, details=details,
        )
        description = (
            f"{replacement.mention} is ready. The original channel was deleted and its settings "
            "were preserved; message history was not transferred."
        )
        if not announcement_sent:
            description += " I couldn't post the in-channel announcement."
        description += position_warning
        return discord.Embed(
            title="Channel replaced",
            description=description,
            color=discord.Color.green(),
        )

    async def _cleanup_authorized(self, i: discord.Interaction) -> bool:
        if getattr(getattr(i.user, "guild_permissions", None), "administrator", False):
            return True
        try:
            is_owner = await self.bot.is_owner(i.user)
        except discord.HTTPException:
            log.exception("Could not verify bot ownership for DM cleanup")
            is_owner = False
        if not is_owner:
            await i.response.send_message(
                "Only the configured bot owner or a server administrator can use this command.",
                ephemeral=True,
            )
            return False
        return True

    @app_commands.command(description="Kick a member")
    @perms(kick_members=True)
    async def kick(self, i: discord.Interaction, member: discord.Member, reason: str = NO_REASON):
        if await deny(i, member):
            return
        await i.response.defer(thinking=True)
        await member.kick(reason=f"{i.user}: {reason}")
        await send_ai_response(
            i,
            "A moderator successfully kicked a server member. Acknowledge the completed action "
            "without including a member name or reason.",
            "The member was kicked.",
            facts=f"Action: kicked. Target: {member.mention}. Reason: {reason}",
        )

    @app_commands.command(description="Ban a user")
    @perms(ban_members=True)
    async def ban(self, i: discord.Interaction, user: discord.User, reason: str = NO_REASON,
                  delete_days: app_commands.Range[int, 0, 7] = 0):
        target = i.guild.get_member(user.id) or user
        if await deny(i, target):
            return
        await i.response.defer(thinking=True)
        await i.guild.ban(user, reason=f"{i.user}: {reason}", delete_message_seconds=delete_days * 86400)
        store = self._moderation_store()
        if store is not None:
            store.record_ban_action(
                i.guild.id,
                user.id,
                i.user.id,
                reason,
                moderator_name=str(i.user),
            )
        else:
            log.error("Ban succeeded but the moderation store is unavailable")
        await send_ai_response(
            i,
            "A moderator successfully banned a user. Acknowledge the completed action without "
            "including a member name or reason.",
            "The user was banned.",
            facts=f"Action: banned. Target: {user.mention}. Reason: {reason}",
        )

    @app_commands.command(description="Unban by user ID")
    @perms(ban_members=True)
    async def unban(self, i: discord.Interaction, user_id: str):
        if not user_id.isdigit():
            return await send_ai_response(
                i,
                "The supplied value for an unban command was not a valid Discord user ID. "
                "Ask the moderator to check it.",
                "Please provide a valid user ID.",
                ephemeral=True,
            )
        await i.response.defer(thinking=True)
        await i.guild.unban(discord.Object(id=int(user_id)), reason=str(i.user))
        store = self._moderation_store()
        if store is not None:
            store.record_unban_action(i.guild.id, int(user_id), i.user.id, str(i.user))
        else:
            log.error("Unban succeeded but the moderation store is unavailable")
        await send_ai_response(
            i,
            "A moderator successfully unbanned a user. Acknowledge the completed action.",
            "The user was unbanned.",
            facts=f"Action: unbanned. User ID: `{user_id}`",
        )

    @app_commands.command(description="Timeout a member (minutes)")
    @perms(moderate_members=True)
    async def timeout(self, i: discord.Interaction, member: discord.Member,
                      minutes: app_commands.Range[int, 1, 40320], reason: str = NO_REASON):
        if await deny(i, member):
            return
        await i.response.defer(thinking=True)
        await member.timeout(timedelta(minutes=minutes), reason=f"{i.user}: {reason}")
        store = self._moderation_store()
        if store is not None:
            store.record_timeout_action(
                i.guild.id, member.id, i.user.id, reason, minutes, moderator_name=str(i.user)
            )
        else:
            log.error("Timeout succeeded but the moderation store is unavailable")
        await send_ai_response(
            i,
            "A moderator successfully timed out a server member. Acknowledge the completed "
            "action without including a member name or reason.",
            "The member was timed out.",
            facts=f"Action: timed out. Target: {member.mention}. Duration: {minutes} minutes. Reason: {reason}",
        )

    @app_commands.command(description="Remove timeout")
    @perms(moderate_members=True)
    async def cleartimeout(self, i: discord.Interaction, member: discord.Member):
        if await deny(i, member):
            return
        await i.response.defer(thinking=True)
        await member.timeout(None, reason=str(i.user))
        store = self._moderation_store()
        if store is not None:
            store.record_timeout_end(i.guild.id, member.id, i.user.id, str(i.user))
        else:
            log.error("Timeout removal succeeded but the moderation store is unavailable")
        await send_ai_response(
            i,
            "A moderator successfully removed a server member's timeout. Acknowledge the completed action.",
            "The member's timeout was removed.",
            facts=f"Action: timeout removed. Target: {member.mention}",
        )

    @app_commands.command(description="Mute in voice channel")
    @perms(mute_members=True)
    async def mute(self, i: discord.Interaction, member: discord.Member, reason: str = NO_REASON):
        if await deny(i, member):
            return
        if not member.voice:
            return await send_ai_response(
                i,
                "A moderator tried to voice mute a member who is not in a voice channel. "
                "Explain why the action cannot be performed.",
                "That member isn't in a voice channel.",
                ephemeral=True,
            )
        await i.response.defer(thinking=True)
        await member.edit(mute=True, reason=f"{i.user}: {reason}")
        await send_ai_response(
            i,
            "A moderator successfully voice-muted a server member. Acknowledge the completed "
            "action without including a member name or reason.",
            "The member was muted in voice chat.",
            facts=f"Action: voice muted. Target: {member.mention}. Reason: {reason}",
        )

    @app_commands.command(description="Unmute in voice channel")
    @perms(mute_members=True)
    async def unmute(self, i: discord.Interaction, member: discord.Member):
        if await deny(i, member):
            return
        if not member.voice:
            return await send_ai_response(
                i,
                "A moderator tried to voice unmute a member who is not in a voice channel. "
                "Explain why the action cannot be performed.",
                "That member isn't in a voice channel.",
                ephemeral=True,
            )
        await i.response.defer(thinking=True)
        await member.edit(mute=False, reason=str(i.user))
        await send_ai_response(
            i,
            "A moderator successfully voice-unmuted a server member. Acknowledge the completed action.",
            "The member was unmuted in voice chat.",
            facts=f"Action: voice unmuted. Target: {member.mention}",
        )

    @app_commands.command(
        name="purge",
        description="Delete up to 1,000 recent messages from this channel",
    )
    @perms(manage_messages=True)
    async def purge(self, i: discord.Interaction, amount: app_commands.Range[int, 1, 1000]):
        await i.response.defer(ephemeral=True)
        deleted = await i.channel.purge(limit=amount)
        await send_ai_response(
            i,
            "A moderator successfully purged messages from a channel. Acknowledge the completed action.",
            "Messages were deleted.",
            ephemeral=True,
            facts=f"Action: messages purged. Count: {len(deleted)}",
        )

    @app_commands.command(description="Warn a member")
    @perms(moderate_members=True)
    async def warn(self, i: discord.Interaction, member: discord.Member, reason: str = NO_REASON):
        if await deny(i, member):
            return
        await i.response.defer(thinking=True)
        data = load_warns()
        warns = data.setdefault(f"{i.guild.id}:{member.id}", [])
        warns.append(reason)
        save_warns(data)
        store = self._moderation_store()
        if store is not None:
            store.record_manual_warning(i.guild.id, member.id, i.user.id, reason, str(i.user))
        else:
            log.error("Manual warning was issued but the progressive moderation store is unavailable")
        await send_ai_response(
            i,
            "A moderator successfully issued a warning to a server member. Acknowledge the completed action.",
            "The member was warned.",
            facts=f"Action: warning issued. Target: {member.mention}. Warning #{len(warns)}. Reason: {reason}",
        )

    def _violation_state(self, store, record: dict, index: int, event: dict) -> str:
        start = max(int(record.get("active_history_start", 0)), 0)
        if index < start:
            for reset in reversed(record.get("warning_reset_history", [])):
                range_start = reset.get("violation_history_start")
                range_end = reset.get("violation_history_end")
                if range_start is not None and range_end is not None and range_start <= index < range_end:
                    return f"Cleared on {_format_timestamp(reset.get('timestamp'))}"
            return "Cleared by a previous moderation reset"
        timestamp = event.get("timestamp_epoch")
        if timestamp is None:
            try:
                timestamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00")).timestamp()
            except (KeyError, TypeError, ValueError):
                return "Active status unavailable (timestamp missing)"
        try:
            age = store.clock() - float(timestamp)
        except (TypeError, ValueError):
            return "Active status unavailable (invalid timestamp)"
        serious = bool(event.get("serious", False))
        decay_days = store.serious_decay_days if serious else store.minor_decay_days
        if decay_days == 0:
            return "Active" if serious else "Expired by configured decay"
        return "Active" if age < decay_days * 86400 else "Expired by configured decay"

    def _warning_state(self, record: dict, index: int) -> str:
        start = max(int(record.get("active_warning_history_start", 0)), 0)
        if index >= start:
            return "Active"
        for reset in reversed(record.get("warning_reset_history", [])):
            range_start = reset.get("warning_history_start")
            range_end = reset.get("warning_history_end")
            if range_start is not None and range_end is not None and range_start <= index < range_end:
                return f"Cleared on {_format_timestamp(reset.get('timestamp'))}"
        return "Cleared by a previous moderation reset"

    def _build_violations_pages(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        store,
    ) -> list[discord.Embed]:
        record = store.get_history(interaction.guild.id, member.id)
        history = record.get("history", [])
        active_violations = store.active_count(record)
        record["active_violation_count"] = active_violations
        active_warnings = int(record.get("active_warning_count", 0))
        warning_history = record.get("warning_history", [])
        warning_start = max(int(record.get("active_warning_history_start", 0)), 0)
        active_manual_warnings = sum(
            1 for event in warning_history[warning_start:]
            if event.get("action") == "manual warning"
        )

        legacy_warnings = []
        try:
            warning_data = load_warns()
            value = warning_data.get(f"{interaction.guild.id}:{member.id}", [])
            if isinstance(value, list):
                legacy_warnings = value
        except (OSError, ValueError, json.JSONDecodeError):
            log.exception("Could not read legacy warnings for member %s", member.id)
        for reset in record.get("warning_reset_history", []):
            for cleared_warning in reset.get("warnings_cleared", []):
                try:
                    legacy_warnings.remove(str(cleared_warning))
                except ValueError:
                    continue
        legacy_extra = max(len(legacy_warnings) - active_manual_warnings, 0)
        total_warnings = len(warning_history) + legacy_extra
        active_warnings += legacy_extra

        categories = Counter(
            category
            for event in history
            for category in event.get("categories", [])
        )
        category_text = "\n".join(
            f"- {category}: {count}"
            for category, count in categories.most_common()
        ) or "No violation categories recorded."

        review_cases = record.get("review_cases", {})
        terminal_decisions = {"Last Warning", "24 hrs Timeout", "Ban for 1 Day", "Dismiss Case"}
        pending_review_ids = {
            str(message_id)
            for message_id in record.get("review_requests", [])
            if review_cases.get(str(message_id), {}).get("decision") not in terminal_decisions
        }
        pending_review_ids.update(
            str(message_id)
            for message_id, case in review_cases.items()
            if case.get("status") in {
                "awaiting special-person review",
                "special-person recommendation received",
            }
        )
        pending_review_ids.update(
            str(request.get("message_id"))
            for request in record.get("special_review_requests", [])
            if request.get("status") == "pending"
        )

        timed_out_until = getattr(member, "timed_out_until", None)
        if timed_out_until is None:
            timeout_status = "Not currently timed out"
        elif timed_out_until > discord.utils.utcnow():
            timeout_status = f"Timed out until {_format_timestamp(timed_out_until.isoformat())}"
        else:
            timeout_status = "Not currently timed out"
        if not hasattr(member, "timed_out_until"):
            timeout_status = "Current timeout status unavailable"

        active_count = active_violations
        if active_count >= MODERATION_SETTINGS["human_escalation_threshold"]:
            stage = f"Human-review threshold ({active_count} active violations)"
        elif active_count in MODERATION_SETTINGS["timeout_thresholds"]:
            stage = f"Timeout progression ({active_count} active violations)"
        elif active_count in MODERATION_SETTINGS["warning_thresholds"]:
            stage = f"Warning progression ({active_count} active violations)"
        elif active_count:
            stage = f"Progression stage {active_count}"
        else:
            stage = "No active escalation"

        embed = discord.Embed(
            title=f"Moderation Record — {member.display_name}",
            description="Private moderator report. Historical records are retained after active-state resets.",
            color=discord.Color.orange() if active_violations or active_warnings else discord.Color.green(),
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(
            name="Member Information",
            value=(
                f"**Username:** {member}\n"
                f"**Display name:** {member.display_name}\n"
                f"**Member ID:** `{member.id}`\n"
                f"**Server:** {interaction.guild.name}"
            ),
            inline=False,
        )
        embed.add_field(
            name="Violation Summary",
            value=(
                f"**Recorded:** {len(history)}\n"
                f"**Active:** {active_violations}\n"
                f"**Categories:**\n{category_text}"
            ),
            inline=True,
        )
        embed.add_field(
            name="Warning Summary",
            value=(
                f"**Historical warnings:** {total_warnings}\n"
                f"**Currently active:** {active_warnings}\n"
                f"**Cleared records:** {len(record.get('warning_reset_history', []))} reset(s)"
            ),
            inline=True,
        )
        embed.add_field(
            name="Current Status",
            value=(
                f"**Active warnings:** {active_warnings}\n"
                f"**Active violations:** {active_violations}\n"
                f"**Escalation stage:** {stage}\n"
                f"**Timeout:** {timeout_status}\n"
                f"**Pending review:** {'Yes (' + str(len(pending_review_ids)) + ')' if pending_review_ids else 'No'}"
            ),
            inline=False,
        )

        details: list[tuple[str, str, str]] = []
        for index, event in enumerate(history):
            deleted = event.get("message_deleted")
            deletion_text = "Yes" if deleted is True else "No" if deleted is False else "Not recorded"
            excerpt = str(event.get("original_content") or "Not recorded")[:350]
            details.append(
                (
                    event.get("timestamp", ""),
                    f"Violation · {_format_timestamp(event.get('timestamp'))}",
                    (
                        f"**Status:** {self._violation_state(store, record, index, event)}\n"
                        f"**Category:** {', '.join(event.get('categories', [])) or 'Not recorded'}\n"
                        f"**Reason:** {str(event.get('reason') or 'Not recorded')[:250]}\n"
                        f"**Original message deleted:** {deletion_text}\n"
                        f"**Excerpt:** {excerpt}\n"
                        f"**Action:** {event.get('action', 'Not recorded')}"
                    )[:1024],
                )
            )
        for index, event in enumerate(warning_history):
            moderator = event.get("moderator_id")
            if not moderator and str(event.get("action", "")).startswith("warning"):
                moderator = "AutoMod"
            issued_by = event.get("moderator_name") or moderator or "Not recorded"
            if moderator and event.get("moderator_name"):
                issued_by += f" (`{moderator}`)"
            details.append(
                (
                    event.get("timestamp", ""),
                    f"Warning · {_format_timestamp(event.get('timestamp'))}",
                    (
                        f"**Status:** {self._warning_state(record, index)}\n"
                        f"**Reason:** {str(event.get('reason') or 'Not recorded')[:350]}\n"
                        f"**Issued by:** {issued_by}\n"
                        f"**Action:** {event.get('action', 'warning')}"
                    ),
                )
            )
        for event in record.get("timeout_history", []):
            timeout_moderator = event.get("moderator_name") or event.get("source") or "Not recorded"
            if event.get("moderator_id") and event.get("moderator_name"):
                timeout_moderator += f" (`{event['moderator_id']}`)"
            details.append(
                (
                    event.get("timestamp", ""),
                    f"Timeout · {_format_timestamp(event.get('timestamp'))}",
                    (
                        f"**Duration:** {event.get('minutes', 'Not recorded')} minute(s)\n"
                        f"**Reason:** {str(event.get('reason') or 'Not recorded')[:350]}\n"
                        f"**Moderator/source:** {timeout_moderator}\n"
                        f"**Ended:** {_format_timestamp(event.get('ended_timestamp')) if event.get('ended_timestamp') else 'Not recorded'}"
                    ),
                )
            )
        ban_history = list(record.get("ban_history", []))
        known_ban_messages = {str(event.get("message_id")) for event in ban_history if event.get("message_id")}
        for event in record.get("scheduled_bans", []):
            if str(event.get("message_id")) in known_ban_messages:
                continue
            ban_history.append(
                {
                    "timestamp": event.get("created_timestamp"),
                    "moderator_id": event.get("moderator_id"),
                    "moderator_name": event.get("moderator_name"),
                    "reason": event.get("reason"),
                    "duration_seconds": 86400,
                    "scheduled_unban": event.get("scheduled_timestamp"),
                    "unbanned_timestamp": event.get("unban_timestamp"),
                    "source": "Human review",
                    "status": event.get("status"),
                }
            )
        for event in ban_history:
            status = event.get("status", "active" if not event.get("unbanned_timestamp") else "unbanned")
            details.append(
                (
                    event.get("timestamp", ""),
                    f"Ban · {_format_timestamp(event.get('timestamp'))}",
                    (
                        f"**Duration:** {_duration_text(event.get('duration_seconds'))}\n"
                        f"**Status:** {status}\n"
                        f"**Reason:** {str(event.get('reason') or 'Not recorded')[:350]}\n"
                        f"**Moderator:** {event.get('moderator_name') or event.get('moderator_id', 'Not recorded')}\n"
                        f"**Scheduled unban:** {_format_timestamp(event.get('scheduled_unban')) if event.get('scheduled_unban') else 'Not scheduled'}\n"
                        f"**Unbanned:** {_format_timestamp(event.get('unbanned_timestamp')) if event.get('unbanned_timestamp') else 'Not recorded'}"
                    ),
                )
            )
        for event in record.get("review_decisions", []):
            details.append(
                (
                    event.get("timestamp", ""),
                    f"Review decision · {_format_timestamp(event.get('timestamp'))}",
                    (
                        f"**Decision:** {event.get('decision', 'Not recorded')}\n"
                        f"**Moderator/reviewer:** {event.get('reviewer_name') or event.get('reviewer_id') or 'Not recorded'}\n"
                        f"**Details:** {str(event.get('details') or 'Not recorded')[:400]}"
                    ),
                )
            )
        for request in record.get("special_review_requests", []):
            review = request.get("review", {})
            details.append(
                (
                    request.get("requested_timestamp", ""),
                    f"Further Review · {_format_timestamp(request.get('requested_timestamp'))}",
                    (
                        f"**Requested by:** {request.get('requester_name', request.get('requester_id', 'Not recorded'))}\n"
                        f"**Reason:** {str(request.get('reason') or 'Not recorded')[:250]}\n"
                        f"**Status:** {request.get('status', 'Not recorded')}\n"
                        f"**Outcome:** {review.get('decision', 'Pending')}\n"
                        f"**Review notes:** {str(review.get('notes') or 'Not recorded')[:300]}\n"
                        f"**Reviewer:** {review.get('reviewer_name', review.get('reviewer_id', 'Not recorded'))}"
                    ),
                )
            )
        for reset in record.get("warning_reset_history", []):
            details.append(
                (
                    reset.get("timestamp", ""),
                    f"Active records cleared · {_format_timestamp(reset.get('timestamp'))}",
                    (
                        f"**Moderator:** {reset.get('moderator_name') or reset.get('moderator_id', 'Not recorded')}\n"
                        f"**Violations cleared:** {reset.get('active_violations_cleared', 0)}\n"
                        f"**Warnings cleared:** {reset.get('active_warnings_cleared', 0)}\n"
                        f"**Warning reasons:** {', '.join(reset.get('warnings_cleared', [])) or 'Not recorded'}"
                    ),
                )
            )
        for index, reason in enumerate(legacy_warnings[active_manual_warnings:]):
            details.append(
                (
                    "",
                    "Legacy warning · timestamp not recorded",
                    f"**Status:** Active (legacy record)\n**Reason:** {str(reason)[:500]}\n"
                    "**Issued by:** Not recorded",
                )
            )

        details.sort(key=lambda item: str(item[0] or ""), reverse=True)
        page_sets = [details[index:index + 8] for index in range(0, len(details), 8)]
        pages = [embed]
        for page_number, entries in enumerate(page_sets, start=1):
            page = discord.Embed(
                title=f"Moderation History — {member.display_name}",
                description="Historical records, newest first. Missing fields are shown as not recorded.",
                color=discord.Color.blurple(),
                timestamp=discord.utils.utcnow(),
            )
            for name, value in ((entry[1], entry[2]) for entry in entries):
                page.add_field(name=name[:256], value=value[:1024], inline=False)
            pages.append(page)
        page_count = len(pages)
        for index, page in enumerate(pages, start=1):
            page.set_footer(text=f"Page {index}/{page_count} · Private moderation record")
        return pages

    @app_commands.command(
        name="violations",
        description="View a member's complete private moderation record",
    )
    @app_commands.checks.check(_violations_permission_check)
    @app_commands.guild_only()
    async def violations(self, i: discord.Interaction, member: discord.Member) -> None:
        if not (
            is_special_user(i.user.id)
            or _authorized_moderator(i.user, i.guild)
        ):
            await i.response.send_message(
                "Only the SPECIAL person, an authorized moderator, or an administrator can view moderation records.",
                ephemeral=True,
            )
            return
        store = self._moderation_store()
        if store is None:
            log.error("Cannot view violations: shared moderation store is unavailable")
            await i.response.send_message(
                "Moderation history is unavailable because the record store could not be accessed.",
                ephemeral=True,
            )
            return
        await i.response.defer(ephemeral=True, thinking=True)
        pages = self._build_violations_pages(i, member, store)
        view = (
            ViolationsReportView(
                i.user.id,
                pages,
                delete_on_close=getattr(i, "is_prefix_command", False),
            )
            if len(pages) > 1
            else None
        )
        await i.followup.send(embed=pages[0], view=view, ephemeral=True)

    @app_commands.command(
        name="clearviolations",
        description="Reset one member's active warnings, violations, and escalation stage",
    )
    @perms(moderate_members=True)
    async def clearviolations(self, i: discord.Interaction, member: discord.Member):
        if await deny(i, member, check_role_hierarchy=False):
            return
        await i.response.defer(thinking=True)
        store = self._moderation_store()
        if store is None:
            log.error("Cannot clear warnings: shared progressive moderation store is unavailable")
            return await send_ai_response(
                i,
                "A warning reset could not be completed because the moderation store is unavailable.",
                "The warning reset could not be completed. Please check the bot logs.",
                ephemeral=True,
            )
        try:
            data = load_warns()
        except (OSError, ValueError, json.JSONDecodeError):
            log.exception("Cannot load legacy warning data while clearing member %s", member.id)
            await i.followup.send(
                "The reset was not applied because existing warning data could not be read.",
                ephemeral=True,
            )
            return
        if not isinstance(data, dict):
            log.error("Legacy warning data is not an object; refusing to clear member %s", member.id)
            await i.followup.send(
                "The reset was not applied because existing warning data is incomplete.",
                ephemeral=True,
            )
            return
        key = f"{i.guild.id}:{member.id}"
        old_warnings = data.get(key, [])
        reset = store.reset_active_moderation(
            i.guild.id,
            member.id,
            i.user.id,
            old_warnings if isinstance(old_warnings, list) else [],
            str(i.user),
        )
        if not reset.get("persisted", True):
            await i.followup.send(
                "The reset could not be saved, so active moderation counts were left unchanged. "
                "Please check the bot logs and try again.",
                ephemeral=True,
            )
            return
        data.pop(key, None)
        legacy_cleanup_saved = True
        try:
            save_warns(data)
        except OSError:
            legacy_cleanup_saved = False
            log.exception(
                "Active state was reset for member %s, but the legacy warning file could not be updated",
                member.id,
            )
        await self._post_moderation_log(
            f"⚠️ Active warning/violation reset for {member} ({member.id}) by "
            f"{i.user} ({i.user.id}) at {reset['timestamp']}. "
            f"Active warnings cleared: {reset['active_warnings_cleared']}; "
            f"active violations cleared: {reset['active_violations_cleared']}. "
            f"Permanent violation and timeout audit history was retained; "
            f"legacy_warning_cleanup_saved={legacy_cleanup_saved}."
        )
        cleanup_note = (
            "The legacy warning mirror could not be cleaned; the report will exclude cleared entries."
            if not legacy_cleanup_saved
            else "Previous moderation history and audit records were retained."
        )
        await i.followup.send(
            f"Reset active warnings and violations for {member.mention}.\n"
            "**Active warning count:** 0\n"
            "**Active violation count:** 0\n"
            "**Automatic escalation stage:** reset\n"
            f"{cleanup_note}",
            ephemeral=True,
        )

    @app_commands.command(
        name="clearmembersdm",
        description="Clean UJ-authored messages from accessible member DMs",
    )
    @app_commands.guild_only()
    async def clearmembersdm(self, i: discord.Interaction) -> None:
        if not await self._cleanup_authorized(i):
            return
        if i.guild is None:
            await i.response.send_message("This command can only run in a server.", ephemeral=True)
            return
        await i.response.send_message(
            (
                "This will inspect accessible DM conversations for regular server members only. "
                "The configured SPECIAL user is always excluded, even if they are in this server. "
                "UJ will delete "
                "only messages authored by UJ. Member-authored and other-bot messages will not be deleted.\n\n"
                "Confirmation required."
            ),
            ephemeral=True,
            view=ClearMembersDMView(
                self,
                i.user.id,
                i.guild,
                delete_on_finish=getattr(i, "is_prefix_command", False),
            ),
        )

    @app_commands.command(
        name="clearspecialdm",
        description="Clean up UJ's old messages in the SPECIAL user's DM",
    )
    @app_commands.guild_only()
    async def clearspecialdm(self, i: discord.Interaction) -> None:
        if not await self._cleanup_authorized(i):
            return
        await i.response.defer(ephemeral=True, thinking=True)
        special_user_id = next(
            (
                int(user_id)
                for user_id, relationship_type in SPECIAL_USERS.items()
                if relationship_type == RELATIONSHIP.get("type")
                and str(user_id).isascii()
                and str(user_id).isdigit()
            ),
            None,
        )
        if special_user_id is None:
            await i.edit_original_response(
                content=(
                    f"Found {len(bot_messages)} message(s) authored by this bot in the "
                    "SPECIAL user's DM. Confirm to delete only those messages."
                ),
                view=view,
            )
            view.message = await i.original_response()
            return
        if self.bot.user is None:
            await i.edit_original_response(
                content="The bot identity is unavailable; no messages were accessed."
            )
            return
        try:
            special_user = self.bot.get_user(special_user_id)
            if special_user is None:
                special_user = await self.bot.fetch_user(special_user_id)
            dm_channel = await special_user.create_dm()
            bot_messages = [
                message
                async for message in dm_channel.history(limit=None)
                if message.author.id == self.bot.user.id
            ]
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            log.exception(
                "Could not inspect DM history for configured SPECIAL user %s",
                special_user_id,
            )
            await self._post_moderation_log(
                f"🧹 SPECIAL-user DM cleanup attempt by {i.user} ({i.user.id}) for user "
                f"{special_user_id}: history inaccessible; no messages deleted."
            )
            await i.edit_original_response(
                content="Discord did not allow access to the SPECIAL user's DM history. "
                "No messages were deleted."
            )
            return
        if not bot_messages:
            await i.edit_original_response(
                content="Found 0 bot-authored messages in the SPECIAL user's DM history. "
                "No messages were deleted."
            )
            await self._post_moderation_log(
                f"🧹 SPECIAL-user DM cleanup by {i.user} ({i.user.id}) for user "
                f"{special_user_id}: found=0, deleted=0."
            )
            return
        view = ClearSpecialDMView(
            self,
            i.user.id,
            special_user_id,
            bot_messages,
            delete_on_finish=getattr(i, "is_prefix_command", False),
        )
        await i.edit_original_response(
            content=(
                f"Found {len(bot_messages)} message(s) authored by this bot in the "
                "SPECIAL user's DM. Confirm to delete only those messages."
            ),
            view=view,
        )

    @app_commands.command(description="Replace this text channel, preserving its settings")
    @perms(manage_channels=True)
    async def nuke(self, i: discord.Interaction) -> None:
        guild = i.guild
        channel = i.channel
        command_type = _nuke_command_type(i)
        if guild is None or channel is None:
            await i.response.send_message(
                "This command can only be used in a server text channel.",
                ephemeral=True,
            )
            return
        if not _is_supported_nuke_channel(channel):
            await self._log_nuke(
                "failed",
                command_type,
                i.user.id,
                guild,
                channel,
                details=f"Unsupported channel type: {type(channel).__name__}.",
            )
            await i.response.send_message(
                "Nuke only supports ordinary server text channels. Threads, announcement channels, "
                "voice channels, and other channel types are not supported.",
                ephemeral=True,
            )
            return
        permission_error = _nuke_permission_error(channel, i.user, guild.me)
        if permission_error:
            await self._log_nuke(
                "failed",
                command_type,
                i.user.id,
                guild,
                channel,
                details=f"Preflight permission check failed: {permission_error}",
            )
            await i.response.send_message(
                f"{permission_error}\nThe channel was not changed.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="Confirm channel nuke",
            description=(
                f"This will replace {channel.mention} with a fresh text channel using its current "
                "settings and permission overwrites.\n\n"
                "**Existing message history will not be transferred.** The original channel will "
                "be deleted only after the replacement is created and verified.\n\n"
                "Confirm within 60 seconds to continue."
            ),
            color=discord.Color.orange(),
        )
        embed.set_footer(text="Only you can confirm or cancel this request.")
        view = NukeConfirmationView(
            self,
            i.user.id,
            guild,
            channel,
            command_type,
        )
        sent_message = await i.response.send_message(
            embed=embed,
            view=view,
            ephemeral=True,
        )
        if getattr(i, "is_prefix_command", False):
            view.message = sent_message
        else:
            view.message = await i.original_response()

    @app_commands.command(description="Set slowmode (0 = off)")
    @perms(manage_channels=True)
    async def slowmode(self, i: discord.Interaction, seconds: app_commands.Range[int, 0, 21600]):
        await i.response.defer(thinking=True)
        await i.channel.edit(slowmode_delay=seconds)
        await send_ai_response(
            i,
            "A moderator successfully changed a channel's slowmode. Acknowledge the completed action.",
            "The channel slowmode was updated.",
            facts=f"Action: slowmode updated. Duration: {seconds} seconds",
        )

    async def set_lock(self, i: discord.Interaction, locked: bool):
        await i.response.defer(thinking=True)
        overwrite = i.channel.overwrites_for(i.guild.default_role)
        overwrite.send_messages = False if locked else None
        await i.channel.set_permissions(i.guild.default_role, overwrite=overwrite)
        action = "locked" if locked else "unlocked"
        await send_ai_response(
            i,
            f"A moderator successfully {action} a channel. Acknowledge the completed action.",
            f"The channel was {action}.",
            facts=f"Action: channel {action}",
        )

    @app_commands.command(description="Lock channel")
    @perms(manage_roles=True)
    async def lock(self, i: discord.Interaction):
        await self.set_lock(i, True)

    @app_commands.command(description="Unlock channel")
    @perms(manage_roles=True)
    async def unlock(self, i: discord.Interaction):
        await self.set_lock(i, False)

    async def cog_app_command_error(self, i: discord.Interaction, error: app_commands.AppCommandError):
        command = getattr(i, "command", None)
        if (
            getattr(command, "name", None) == "nuke"
            and i.guild is not None
            and i.channel is not None
        ):
            missing = getattr(error, "missing_permissions", ())
            details = (
                f"Command authorization failed: {type(error).__name__}"
                + (f" ({', '.join(missing)})." if missing else ".")
            )
            await self._log_nuke(
                "failed",
                _nuke_command_type(i),
                i.user.id,
                i.guild,
                i.channel,
                details=details,
            )
        if isinstance(error, app_commands.MissingPermissions):
            situation = "A moderator command was denied because the user lacks the required permission. "
            fallback = "You don't have permission to use this command."
            facts = None
        elif isinstance(error, app_commands.BotMissingPermissions):
            situation = "A moderation command could not run because the bot lacks a required permission. "
            fallback = "I don't have the permissions needed to do that."
            facts = f"Missing permissions: {', '.join(error.missing_permissions)}"
        else:
            situation = "A moderation command failed. Explain that briefly without claiming it succeeded."
            fallback = "That command couldn't be completed. Check the bot's permissions and logs."
            facts = None
            self.bot.log_error(error)
        await send_ai_response(
            i,
            situation,
            fallback,
            ephemeral=True,
            facts=facts,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Moderation(bot))
