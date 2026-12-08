"""Birthday management commands for UJ."""

import asyncio
import logging
import os
from datetime import datetime
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from configs.personality import NAME, is_special_user
from services.birthday import BirthdayStore, get_birthday_embed

log = logging.getLogger("bot.birthday")


def _valid_date(day: int, month: int) -> bool:
    """Validate that a day/month combination is valid."""
    if month < 1 or month > 12:
        return False
    if day < 1:
        return False

    # Days in each month (non-leap year)
    days_in_month = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

    # February has 29 days in leap years
    if month == 2 and _is_leap_year(datetime.now().year):
        days_in_month[1] = 29

    return day <= days_in_month[month - 1]


def _is_leap_year(year: int) -> bool:
    """Check if a year is a leap year."""
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _authorized_moderator(user: discord.User | discord.Member) -> bool:
    """Check if user has moderation permissions."""
    permissions = getattr(user, "guild_permissions", None)
    return bool(
        getattr(user, "id", None) == getattr(getattr(user, "guild", None), "owner_id", None)
        if getattr(user, "guild", None)
        else False
        or getattr(user, "id", None) == 1418251198867181628  # Special user
        or permissions is not None
        and (
            getattr(permissions, "administrator", False)
            or getattr(permissions, "moderate_members", False)
            or getattr(permissions, "manage_guild", False)
        )
    )


class BirthdayCog(commands.Cog):
    """Birthday management commands."""

    def __init__(self, bot: commands.Bot, birthday_store: BirthdayStore) -> None:
        self.bot = bot
        self.birthday_store = birthday_store
        self._birthday_task: asyncio.Task | None = None

    async def cog_load(self) -> None:
        """Start the birthday scheduler when cog loads."""
        await self._start_scheduler()

    async def cog_unload(self) -> None:
        """Cancel the birthday scheduler when cog unloads."""
        await self._stop_scheduler()

    async def _start_scheduler(self) -> None:
        """Start the birthday announcement scheduler."""
        if self._birthday_task is not None:
            return  # Already running

        timezone_str = os.getenv("BIRTHDAY_TIMEZONE", "Asia/Karachi")

        async def run_scheduler():
            from services.birthday import BirthdayScheduler
            await BirthdayScheduler(self.bot, self.birthday_store, timezone_str)

        self._birthday_task = asyncio.create_task(run_scheduler())
        log.info("Birthday scheduler started")

    async def _stop_scheduler(self) -> None:
        """Stop the birthday announcement scheduler."""
        if self._birthday_task is not None:
            self._birthday_task.cancel()
            try:
                await self._birthday_task
            except asyncio.CancelledError:
                pass
            self._birthday_task = None
            log.info("Birthday scheduler stopped")

    async def _send_response(
        self,
        interaction: discord.Interaction,
        content: str,
        ephemeral: bool = True,
    ) -> None:
        """Send a response using the AI service or direct message."""
        try:
            if not interaction.response.is_done():
                await interaction.response.defer(ephemeral=ephemeral, thinking=True)
            await interaction.followup.send(content, ephemeral=ephemeral)
        except Exception:
            # Fallback to direct send
            await interaction.followup.send(content, ephemeral=ephemeral)

    # ========== Member Commands ==========

    @app_commands.command(name="birthday", description="Manage your birthday")
    @app_commands.describe(
        day="The day of your birthday (1-31)",
        month="The month of your birthday (1-12)",
        year="The year you were born (optional)",
    )
    async def birthday(
        self,
        interaction: discord.Interaction,
        day: Optional[app_commands.Range[int, 1, 31]] = None,
        month: Optional[app_commands.Range[int, 1, 12]] = None,
        year: Optional[int] = None,
    ) -> None:
        """Register or view your birthday. Use subcommands for more control."""
        await self._handle_birthday_command(interaction, day, month, year)

    async def _handle_birthday_command(
        self,
        interaction: discord.Interaction,
        day: Optional[int] = None,
        month: Optional[int] = None,
        year: Optional[int] = None,
    ) -> None:
        """Handle the /birthday command with or without arguments."""
        # If arguments provided, register/update birthday
        if day is not None and month is not None:
            # Validate date
            if not _valid_date(day, month):
                await self._send_response(
                    interaction,
                    "That's not a valid date. Please check your day and month.",
                    ephemeral=True,
                )
                return

            # Validate year if provided
            current_year = datetime.now().year
            if year is not None:
                if year < 1900 or year > current_year:
                    await self._send_response(
                        interaction,
                        f"Please enter a valid birth year between 1900 and {current_year}.",
                        ephemeral=True,
                    )
                    return

            # Register/update birthday
            record = self.birthday_store.set_birthday(
                user_id=interaction.user.id,
                day=day,
                month=month,
                year=year,
                added_by=None,  # Member self-registered
            )

            # Build response
            year_str = str(year) if year else ""
            action = "updated" if record.get("updated_at") != record.get("registered_at") else "registered"
            year_text = f" ({year_str})" if year_str else ""

            await self._send_response(
                interaction,
                f"Your birthday has been **{action}**! 🎂\n"
                f"Day: {day}/{month}{year_text}",
                ephemeral=True,
            )
            return

        # No arguments - show current birthday
        await self._handle_birthday_view(interaction, interaction.user)

    @app_commands.command(name="birthdayview", description="View your saved birthday")
    async def birthday_view(self, interaction: discord.Interaction) -> None:
        """View your saved birthday."""
        await self._handle_birthday_view(interaction, interaction.user)

    async def _handle_birthday_view(
        self,
        interaction: discord.Interaction,
        target_member: discord.Member | discord.User,
    ) -> None:
        """Display a member's saved birthday."""
        record = self.birthday_store.get_birthday(target_member.id)

        if record is None:
            if target_member.id == interaction.user.id:
                await self._send_response(
                    interaction,
                    "You haven't registered your birthday yet. 🎂\n"
                    "Use `/birthday` with your day and month to register it!",
                    ephemeral=True,
                )
            else:
                await self._send_response(
                    interaction,
                    f"{target_member.display_name} hasn't registered their birthday yet.",
                    ephemeral=True,
                )
            return

        # Build response
        day = record.get("day")
        month = record.get("month")
        year = record.get("year")
        registered_at = record.get("registered_at", "Unknown")
        added_by_admin = record.get("added_by_admin", False)

        year_text = f" ({year})" if year else " (private)"
        added_by_text = "by an administrator" if added_by_admin else "by you"

        embed = discord.Embed(
            title=f"{target_member.display_name}'s Birthday",
            description="Birthday successfully stored!",
            color=0xff69b4,
        )
        embed.add_field(name="Date", value=f"{day}/{month}{year_text}", inline=True)
        embed.add_field(name="Registered", value=registered_at[:10] if len(registered_at) > 10 else registered_at, inline=True)
        embed.add_field(name="Added By", value=added_by_text, inline=False)
        embed.set_footer(text=f"{NAME} - Birthday System")

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="birthdayremove", description="Remove your registered birthday")
    async def birthday_remove(self, interaction: discord.Interaction) -> None:
        """Remove your registered birthday."""
        record = self.birthday_store.get_birthday(interaction.user.id)

        if record is None:
            await self._send_response(
                interaction,
                "You don't have a birthday registered to remove. 🎂",
                ephemeral=True,
            )
            return

        # Confirm removal
        view = BirthdayConfirmView(interaction.user.id, self.birthday_store)

        embed = discord.Embed(
            title="Remove Birthday",
            description=f"Are you sure you want to remove your birthday ({record.get('day')}/{record.get('month')}{f' ({record.get('year')})' if record.get('year') else ''})? This cannot be undone.",
            color=0xff4444,
        )

        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    # ========== Administrator Commands ==========

    @app_commands.command(name="birthdayset", description="Set/update another member's birthday (admin only)")
    @app_commands.describe(
        member="The member whose birthday you want to set",
        day="The day of their birthday (1-31)",
        month="The month of their birthday (1-12)",
        year="The year they were born (optional)",
    )
    async def birthday_set(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        day: app_commands.Range[int, 1, 31],
        month: app_commands.Range[int, 1, 12],
        year: Optional[int] = None,
    ) -> None:
        """Set or update another member's birthday (requires moderation permissions)."""
        # Check authorization
        if not _authorized_moderator(interaction.user):
            await self._send_response(
                interaction,
                "You don't have permission to set other members' birthdays. 🎂",
                ephemeral=True,
            )
            return

        # Validate date
        if not _valid_date(day, month):
            await self._send_response(
                interaction,
                "That's not a valid date.",
                ephemeral=True,
            )
            return

        # Validate year if provided
        current_year = datetime.now().year
        if year is not None:
            if year < 1900 or year > current_year:
                await self._send_response(
                    interaction,
                    f"Please enter a valid birth year between 1900 and {current_year}.",
                    ephemeral=True,
                )
                return

        # Set birthday
        record = self.birthday_store.set_birthday(
            user_id=member.id,
            day=day,
            month=month,
            year=year,
            added_by=interaction.user.id,
        )

        year_text = f" ({year})" if year else ""
        action = "updated" if record.get("updated_at") != record.get("registered_at") else "registered"

        await self._send_response(
            interaction,
            f"{member.display_name}'s birthday has been **{action}**! 🎂\n"
            f"Day: {day}/{month}{year_text}\n"
            f"Set by: {interaction.user.display_name}",
            ephemeral=True,
        )

    @app_commands.command(name="birthdaytest", description="Send a test birthday announcement (admin only)")
    async def birthday_test(self, interaction: discord.Interaction) -> None:
        """Send a test birthday announcement in the current channel."""
        # Check authorization
        if not _authorized_moderator(interaction.user):
            await self._send_response(
                interaction,
                "You don't have permission to test birthday announcements. 🎂",
                ephemeral=True,
            )
            return

        # Get channel
        channel = interaction.channel

        if channel is None:
            await self._send_response(
                interaction,
                "Could not determine the current channel.",
                ephemeral=True,
            )
            return

        # Check permissions
        if isinstance(channel, discord.TextChannel):
            bot_member = channel.guild.me
            if bot_member:
                perms = channel.permissions_for(bot_member)
                if not (perms.send_messages and perms.embed_links):
                    await self._send_response(
                        interaction,
                        "I need **Send Messages** and **Embed Links** permissions in this channel to send test announcements.",
                        ephemeral=True,
                    )
                    return

        # Create a fake member for the test
        test_member = interaction.user

        # Generate test announcement using the actual service template
        embed, aesthetic = get_birthday_embed(
            "random",
            test_member.mention,
            test_member.display_name
        )

        # Add test indicator
        embed.title = f"TEST | {embed.title}"
        embed.description = (
            "**TEST ANNOUNCEMENT · NOT RECORDED**\n\n"
            + embed.description
        )

        embed.add_field(
            name="Status",
            value="TEST - Not recorded",
            inline=True
        )

        embed.set_footer(
            text=f"{NAME} - Birthday Announcements (TEST MODE)"
        )

        try:
            message = await channel.send(embed=embed)
            await interaction.response.send_message(
                f"Test announcement sent in {channel.mention}!",
                ephemeral=True,
            )
        except discord.Forbidden:
            await self._send_response(
                interaction,
                "I don't have permission to send messages in this channel.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            await self._send_response(
                interaction,
                f"Could not send test announcement: HTTP {error.status}",
                ephemeral=True,
            )

    @app_commands.command(name="birthdaydisable", description="Toggle automatic birthday announcements (admin only)")
    async def birthday_disable(self, interaction: discord.Interaction) -> None:
        """Enable or disable automatic birthday announcements."""
        # Check authorization
        if not _authorized_moderator(interaction.user):
            await self._send_response(
                interaction,
                "You don't have permission to toggle birthday announcements. 🎂",
                ephemeral=True,
            )
            return

        current_state = self.birthday_store.is_enabled()
        new_state = not current_state
        self.birthday_store.set_enabled(new_state)

        state_text = "disabled" if new_state else "enabled"

        await self._send_response(
            interaction,
            f"Automatic birthday announcements are now **{state_text}**. 🎂\n"
            f"{'Disabled' if new_state else 'Enabled'} by: {interaction.user.display_name}",
            ephemeral=True,
        )

    # ========== Error Handling ==========

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        """Handle errors for birthday commands."""
        self.bot.log_error(error)

        # Check for specific error types
        if isinstance(error, app_commands.CommandInvokeError):
            original = error.original
            if isinstance(original, ValueError):
                await self._send_response(
                    interaction,
                    "Invalid date provided. Please check your day and month.",
                    ephemeral=True,
                )
                return
            if isinstance(original, discord.Forbidden):
                await self._send_response(
                    interaction,
                    "I don't have permission to perform this action.",
                    ephemeral=True,
                )
                return

        # Generic error handling
        await self._send_response(
            interaction,
            "The birthday command could not be completed. Please try again.",
            ephemeral=True,
        )


class BirthdayConfirmView(discord.ui.View):
    """Confirm birthday removal."""

    def __init__(
        self,
        user_id: int,
        birthday_store: BirthdayStore,
    ) -> None:
        super().__init__(timeout=60)
        self.user_id = user_id
        self.birthday_store = birthday_store

    @discord.ui.button(label="Yes, Remove It", style=discord.ButtonStyle.danger)
    async def confirm_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "You can only remove your own birthday.",
                ephemeral=True,
            )
            return

        self.birthday_store.remove_birthday(self.user_id)

        await interaction.response.edit_message(
            embed=discord.Embed(
                title="Birthday Removed",
                description="Your birthday has been successfully removed. 🎂",
                color=0xff69b4,
            ),
            view=None,
        )

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "You can only cancel your own birthday removal.",
                ephemeral=True,
            )
            return

        await interaction.response.edit_message(
            embed=discord.Embed(
                title="Removal Cancelled",
                description="Your birthday registration was kept. 🎂",
                color=0x4444ff,
            ),
            view=None,
        )


async def setup(bot: commands.Bot) -> None:
    """Load the birthday cog."""
    # Create birthday store
    birthday_path = bot.data_path / "birthdays.json" if hasattr(bot, "data_path") else None
    if birthday_path is None:
        from pathlib import Path
        birthday_path = Path(__file__).parent.parent / "data" / "birthdays.json"

    birthday_store = BirthdayStore(birthday_path)

    # Add data_path to bot if not present
    if not hasattr(bot, "data_path"):
        bot.data_path = birthday_path.parent

    # Add birthday_store to bot for access
    bot.birthday_store = birthday_store

    # Load the cog
    await bot.add_cog(BirthdayCog(bot, birthday_store))