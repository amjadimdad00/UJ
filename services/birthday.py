"""Birthday management system with JSON persistence and automatic scheduling."""

import asyncio
import json
import logging
import os
import shutil
import random
from collections import Counter
from datetime import datetime, time, timezone, timedelta
from pathlib import Path
from typing import Any

import discord
import pytz
from discord import Guild, Member

from configs.personality import NAME

log = logging.getLogger("bot.birthday")


# ============================================================================
# 2027 GEN-Z AESTHETIC BIRTHDAY TEMPLATES
# ============================================================================
# Designed for UJ - chill, cute, aesthetic, community-oriented
# ============================================================================

# Template 1: Pinterest Minimalist (Recommended for UJ)
BIRTHDAY_TEMPLATE_1 = {
    "title": "୨ৎ {user} ୨ৎ",
    "description": (
        "today's the day—"
        "the one where the universe decided to give the world someone absolutely *chef's kiss* 🌸\n\n"
        "wishing you a birthday that's as soft, bright, and beautiful as you are ✨\n\n"
        "may your year be filled with good vibes, cute moments, and all the things that make your soul smile ✧"
    ),
    "footer": f"{NAME} -生日快乐",
    "color": 0xffb6c1,  # Soft pink
    "aesthetic": "Pinterest minimalist, soft lighting, floral accents",
}

# Template 2: Modern Aesthetic with Unicode
BIRTHDAY_TEMPLATE_2 = {
    "title": "⋆｡˚ ୨ৎ {user} ୨ৎ ˚｡⋆",
    "description": (
        "it's {user}'s birthday—"
        "the whole world should pause and say: *damn, look at you shining* ✨\n\n"
        "may your day be wrapped in cozy moments, "
        "your year be lined with good energy, "
        "and your heart stay full of pookie love ✧"
    ),
    "footer": f"{NAME} -生日快乐",
    "color": 0xffd1dc,  # Pastel pink
    "aesthetic": "Modern aesthetic, soft gradients, delicate separators",
}

# Template 3: Soft Pookie Vibe
BIRTHDAY_TEMPLATE_3 = {
    "title": "న్నె {user} న్నె",
    "description": (
        "happy birthday to someone who makes the world feel like a cozier place just by existing 💖\n\n"
        "here's to a day that's as sweet as you are, "
        "a year that's as bright as your smile, "
        "and a life that's as beautiful as your heart 🌼"
    ),
    "footer": f"{NAME} -生日快乐",
    "color": 0xffaed5,  # Muted pink
    "aesthetic": "Soft pookie, gentle vibes, warm tones",
}

# Template 4: Aesthetic Typography
BIRTHDAY_TEMPLATE_4 = {
    "title": "『 {user} 』",
    "description": (
        "🎂 today's guest of honor 🎂\n\n"
        "may your birthday be filled with "
        "soft sunlight, gentle music, and all the little joys that make life magical ✧"
    ),
    "footer": f"{NAME} -生日快乐",
    "color": 0xffc0cb,  # Classic pink
    "aesthetic": "Typography-focused, minimal symbols, elegant spacing",
}

# Template 5: Gen-Z Community Vibe
BIRTHDAY_TEMPLATE_5 = {
    "title": "✨ {user} ✨",
    "description": (
        "it's that time again—"
        "time to acknowledge the person who makes this server a little brighter 🌟\n\n"
        "have a birthday that's 100% you, "
        "surrounded by good energy and people who *get* you ✧"
    ),
    "footer": f"{NAME} -生日快乐",
    "color": 0xff69b4,  # Hot pink (UJ's theme)
    "aesthetic": "Community-focused, Gen-Z slang, modern feel",
}


def get_birthday_embed(
    template_name: str = "random",
    user_mention: str = "{user}",
    display_name: str = "User"
):
    """Generate a birthday embed using a random or selected template."""

    templates = {
        "template_1": BIRTHDAY_TEMPLATE_1,
        "template_2": BIRTHDAY_TEMPLATE_2,
        "template_3": BIRTHDAY_TEMPLATE_3,
        "template_4": BIRTHDAY_TEMPLATE_4,
        "template_5": BIRTHDAY_TEMPLATE_5,
    }

    # Randomly select a template
    if template_name == "random":
        selected_name, template = random.choice(list(templates.items()))
    else:
        selected_name = template_name
        template = templates.get(selected_name, BIRTHDAY_TEMPLATE_1)

    title = template["title"].replace("{user}", user_mention)
    description = template["description"].replace("{user}", user_mention)

    embed = discord.Embed(
        title=title,
        description=description,
        color=template["color"]
    )

    embed.set_footer(text=template["footer"])

    return embed, template["aesthetic"]


# ============================================================================
# BIRTHDAY STORE AND SCHEDULER
# ============================================================================


class BirthdayStore:
    """Persistent birthday data storage using JSON files."""

    def __init__(
        self,
        path: Path | str,
        *,
        clock=datetime.now,
    ) -> None:
        self.path = Path(path)
        self.clock = clock
        self._birthdays: dict[str, dict[str, Any]] = {}
        self._announcements: dict[str, list[dict[str, Any]]] = {}
        self._enabled: bool = True
        self._last_check_date: str | None = None
        self._dirty = False
        self._load()

    def _load(self) -> None:
        """Load birthday data from JSON file."""
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._birthdays = {str(k): v for k, v in data.get("birthdays", {}).items()}
            self._announcements = {str(k): v for k, v in data.get("announcements", {}).items()}
            self._enabled = bool(data.get("enabled", True))
            self._last_check_date = data.get("last_check_date")
        except (OSError, ValueError, KeyError, TypeError) as error:
            backup = self.path.with_suffix(".corrupt")
            log.warning("Birthday file unreadable (%s); starting empty, old file kept as %s", error, backup)
            try:
                os.replace(self.path, backup)
            except OSError:
                pass
            self._birthdays = {}
            self._announcements = {}
            self._enabled = True
            self._last_check_date = None

    def flush(self) -> bool:
        """Persist data to disk."""
        if not self._dirty:
            return True
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "birthdays": self._birthdays,
                        "announcements": self._announcements,
                        "enabled": self._enabled,
                        "last_check_date": self._last_check_date,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            shutil.move(str(temporary), str(self.path))
            self._dirty = False
            return True
        except OSError:
            log.exception("Could not save birthday data")
            return False

    # ----- birthday records ---------------------------------------------------------------

    def get_birthday(self, user_id: int | str) -> dict[str, Any] | None:
        """Get a member's birthday record."""
        return self._birthdays.get(str(user_id))

    def set_birthday(
        self,
        user_id: int | str,
        day: int,
        month: int,
        year: int | None = None,
        added_by: int | str | None = None,
    ) -> dict[str, Any]:
        """Set or update a member's birthday."""
        user_id_str = str(user_id)
        now_iso = self.clock().isoformat()
        now_epoch = self.clock().timestamp()

        if user_id_str in self._birthdays:
            # Update existing record
            record = self._birthdays[user_id_str]
            record["day"] = day
            record["month"] = month
            if year is not None:
                record["year"] = year
            record["updated_at"] = now_iso
            record["updated_at_epoch"] = now_epoch
            if added_by is not None:
                record["added_by"] = str(added_by)
                record["added_by_admin"] = True
        else:
            # Create new record
            record = {
                "user_id": user_id_str,
                "day": day,
                "month": month,
                "year": year,
                "registered_at": now_iso,
                "registered_at_epoch": now_epoch,
                "updated_at": now_iso,
                "updated_at_epoch": now_epoch,
                "added_by": str(added_by) if added_by else user_id_str,
                "added_by_admin": bool(added_by),
            }
            self._birthdays[user_id_str] = record

        self._dirty = True
        self.flush()
        return record

    def remove_birthday(self, user_id: int | str) -> bool:
        """Remove a member's birthday record."""
        if str(user_id) in self._birthdays:
            del self._birthdays[str(user_id)]
            self._dirty = True
            self.flush()
            return True
        return False

    def get_all_birthdays(self) -> dict[str, dict[str, Any]]:
        """Get all birthday records."""
        return dict(self._birthdays)

    # ----- announcement tracking ----------------------------------------------------------

    def was_announced_on(self, user_id: int | str, year: int, month: int, day: int) -> bool:
        """Check if a member was announced on a specific date."""
        user_id_str = str(user_id)
        date_key = f"{year}-{month:02d}-{day:02d}"

        if user_id_str not in self._announcements:
            return False

        return any(
            ann.get("year") == year
            and ann.get("month") == month
            and ann.get("day") == day
            and ann.get("delivered", False)
            for ann in self._announcements[user_id_str]
        )

    def record_announcement(
        self,
        user_id: int | str,
        year: int,
        month: int,
        day: int,
        channel_id: int | str,
        message_id: int | str | None = None,
        delivered: bool = True,
        error: str | None = None,
    ) -> dict[str, Any]:
        """Record a birthday announcement."""
        user_id_str = str(user_id)
        now_iso = self.clock().isoformat()
        now_epoch = self.clock().timestamp()

        if user_id_str not in self._announcements:
            self._announcements[user_id_str] = []

        announcement = {
            "year": year,
            "month": month,
            "day": day,
            "timestamp": now_iso,
            "timestamp_epoch": now_epoch,
            "channel_id": str(channel_id),
            "message_id": str(message_id) if message_id else None,
            "delivered": delivered,
        }
        if error:
            announcement["error"] = error[:500]

        self._announcements[user_id_str].append(announcement)
        # Keep only last 100 announcements per user
        self._announcements[user_id_str] = self._announcements[user_id_str][-100:]

        self._dirty = True
        self.flush()
        return announcement

    def get_announcement_history(self, user_id: int | str) -> list[dict[str, Any]]:
        """Get announcement history for a user."""
        return list(self._announcements.get(str(user_id), []))

    # ----- system configuration -----------------------------------------------------------

    def is_enabled(self) -> bool:
        """Check if automatic birthday announcements are enabled."""
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """Enable or disable automatic birthday announcements."""
        self._enabled = bool(enabled)
        self._dirty = True
        self.flush()

    def get_last_check_date(self) -> str | None:
        """Get the last date when birthdays were checked."""
        return self._last_check_date

    def set_last_check_date(self, year: int, month: int, day: int) -> None:
        """Record the last check date."""
        date_str = f"{year}-{month:02d}-{day:02d}"
        if self._last_check_date != date_str:
            self._last_check_date = date_str
            self._dirty = True
            self.flush()

    # ----- utilities ----------------------------------------------------------------------

    def get_birthdays_on(self, day: int, month: int) -> list[dict[str, Any]]:
        """Get all birthdays matching a specific day and month."""
        results = []
        for record in self._birthdays.values():
            if record.get("day") == day and record.get("month") == month:
                results.append(record)
        return results

    def get_age(self, user_id: int | str, year: int | None = None, month: int | None = None, day: int | None = None) -> int | None:
        """Calculate age from birth year. Returns None if year not available."""
        record = self._birthdays.get(str(user_id))
        if record is None:
            return None

        birth_year = record.get("year")
        if birth_year is None:
            return None

        try:
            birth_year = int(birth_year)
        except (TypeError, ValueError):
            return None

        # Use current date if not specified
        if year is None or month is None or day is None:
            now = self.clock()
            year, month, day = now.year, now.month, now.day

        age = year - birth_year
        # Adjust if birthday hasn't occurred yet this year
        if (month, day) < (record.get("month", 1), record.get("day", 1)):
            age -= 1
        return max(age, 0)


async def BirthdayScheduler(bot, store: BirthdayStore, timezone_str: str = "Asia/Karachi"):
    """Background task to check for and announce birthdays daily."""

    log.info("Starting birthday scheduler")

    tz = pytz.timezone(timezone_str)

    while True:
        try:
            # Wait until the next midnight
            now = datetime.now(tz)
            next_day = now.date() + timedelta(days=1)

            next_midnight = tz.localize(
                datetime.combine(next_day, time.min)
            )

            # Convert midnight to UTC
            midnight = next_midnight.astimezone(timezone.utc)

            # Calculate sleep time
            now_utc = datetime.now(timezone.utc)
            sleep_seconds = (midnight - now_utc).total_seconds()

            if sleep_seconds > 0:
                await asyncio.sleep(sleep_seconds)

            # Get current date in configured timezone
            now = datetime.now(tz)
            current_date = (now.year, now.month, now.day)
            date_str = f"{now.year}-{now.month:02d}-{now.day:02d}"
            
            # Check if we've already processed today
            if store.get_last_check_date() == date_str:
                log.info("Already processed birthdays for %s", date_str)
                await asyncio.sleep(60)  # Wait a bit before checking again
                continue

            # Get enabled status
            if not store.is_enabled():
                log.info("Birthday announcements are disabled, skipping check")
                store.set_last_check_date(*current_date)
                await asyncio.sleep(3600)  # Wait an hour before rechecking
                continue

            # Get channel
            channel_id = os.getenv("BIRTHDAY_CHANNEL_ID")
            if not channel_id:
                log.warning("BIRTHDAY_CHANNEL_ID not configured, skipping announcement")
                await asyncio.sleep(3600)
                continue

            try:
                guild_id = os.getenv("GUILD_ID")
                if guild_id:
                    guild = bot.get_guild(int(guild_id))
                    if guild:
                        channel = guild.get_channel(int(channel_id))
                        if channel is None:
                            # Try to fetch the channel
                            try:
                                channel = await bot.fetch_channel(int(channel_id))
                            except Exception as fetch_error:
                                log.error("Could not fetch birthday channel %s: %s", channel_id, fetch_error)
                                await asyncio.sleep(3600)
                                continue
                    else:
                        log.error("Guild not found for BIRTHDAY_CHANNEL_ID")
                        await asyncio.sleep(3600)
                        continue
                else:
                    log.error("GUILD_ID not configured")
                    await asyncio.sleep(3600)
                    continue
            except ValueError:
                log.error("Invalid BIRTHDAY_CHANNEL_ID format")
                await asyncio.sleep(3600)
                continue

            # Check if channel has required permissions
            if channel:
                bot_member = channel.guild.me
                if bot_member:
                    perms = channel.permissions_for(bot_member)
                    if not (perms.send_messages and perms.embed_links):
                        log.error("Missing permissions to send messages in birthday channel")
                        await asyncio.sleep(3600)
                        continue

            # Find birthdays today
            birthdays = store.get_birthdays_on(current_date[2], current_date[1])

            if not birthdays:
                log.info("No birthdays today (%s)", date_str)
                store.set_last_check_date(*current_date)
                await asyncio.sleep(300)  # Wait 5 minutes before next check
                continue

            # Announce each birthday
            for record in birthdays:
                user_id = record.get("user_id")
                if not user_id:
                    continue

                # Check if already announced today
                if store.was_announced_on(user_id, *current_date):
                    log.info("Already announced birthday for user %s today", user_id)
                    continue

                # Try to get member from guild
                try:
                    guild_id = os.getenv("GUILD_ID")
                    if guild_id:
                        guild = bot.get_guild(int(guild_id))
                        if guild:
                            member = guild.get_member(int(user_id))
                            if member is None:
                                # Try to fetch the member
                                try:
                                    member = await guild.fetch_member(int(user_id))
                                except Exception:
                                    member = None
                        else:
                            member = None
                    else:
                        member = None
                except ValueError:
                    member = None

                # Build display name
                if member:
                    display_name = member.display_name
                    mention = member.mention
                else:
                    display_name = f"User {user_id}"
                    mention = f"<@{user_id}>"

                # Generate the birthday embed using the recommended template
                embed, aesthetic = get_birthday_embed("random", mention, display_name)

                # Send announcement
                try:
                    if channel:
                        message = await channel.send(embed=embed)
                        store.record_announcement(
                            user_id,
                            *current_date,
                            channel.id,
                            message.id if message else None,
                            delivered=True,
                        )
                        log.info("Announced birthday for %s in channel %s (%s)", user_id, channel.id, aesthetic)
                    else:
                        store.record_announcement(
                            user_id,
                            *current_date,
                            channel_id,
                            None,
                            delivered=False,
                            error="Channel not found",
                        )
                        log.warning("Channel not available for birthday announcement for %s", user_id)
                except discord.Forbidden:
                    store.record_announcement(
                        user_id,
                        *current_date,
                        channel_id,
                        None,
                        delivered=False,
                        error="Forbidden - bot lacks permissions",
                    )
                    log.error("Forbidden to send birthday announcement for %s", user_id)
                except discord.HTTPException as http_error:
                    store.record_announcement(
                        user_id,
                        *current_date,
                        channel_id,
                        None,
                        delivered=False,
                        error=f"HTTP {http_error.status}: {http_error.text}",
                    )
                    log.error("HTTP error sending birthday announcement for %s: %s", user_id, http_error)
                except Exception as error:
                    store.record_announcement(
                        user_id,
                        *current_date,
                        channel_id,
                        None,
                        delivered=False,
                        error=str(error),
                    )
                    log.error("Error sending birthday announcement for %s: %s", user_id, error)

            # Mark today as processed
            store.set_last_check_date(*current_date)
            log.info("Completed birthday check for %s", date_str)

            # Wait a bit before next check
            await asyncio.sleep(300)

        except asyncio.CancelledError:
            log.info("Birthday scheduler cancelled")
            break
        except Exception as error:
            log.exception("Unexpected error in birthday scheduler")
            await asyncio.sleep(60)