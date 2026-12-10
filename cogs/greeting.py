"""Welcome and goodbye messages.

Welcome posts to GREETING_CHANNEL_ID, goodbye posts to GOODBYE_CHANNEL_ID (both in .env).
If a channel ID is missing, that message is simply not sent.

Each message is one embed:
  - top left: small server icon with the server name (author line)
  - top right: the member's avatar
  - footer: small server icon with the footer text
"""

import logging
import os

import discord
from discord.ext import commands

from services.guild_settings import format_greeting

log = logging.getLogger("bot.greeting")

NO_MENTIONS = discord.AllowedMentions(everyone=False, roles=False, users=True)

# ----- Design: edit these to change the messages -------------------------------------
# Placeholders: {user} (mention), {server} (server name), {count} (member number).

CHANNELS = {
    "rules": 1580504925429964880,
    "about": 1580504925429964880,
    "chat": 1580504925429964880,
    "mc_info": 1580504925429964880,
    "mc_intro": 1580504925429964880,
    "mc_ingame": 1580504925429964880,
}

DIVIDER = "===================================="

# Welcome
MAIN_COLOR = 0x00FF84
MAIN_TITLE = "🌿 The Journey Begins Here"
MAIN_GREETING = ":wave::skin-tone-1: Hey {user}, welcome to **{server}**!"
MAIN_BODY = (
    "🎀 We're so glad to have you here! 💚\n\n"
    "A growing community from Pakistan where we talk, play games, share ideas, "
    "and create amazing memories together. 🎀💚"
)
MILESTONE = "💙 You're our **#{count}** member. Happy to have you on this journey!"
JOURNEY_HEADING = "**🌿 START YOUR JOURNEY HERE**"
JOURNEY_LINKS = [
    ("🎯 First, read the rules", CHANNELS["rules"]),
    ("💚 Get to know Sensei", CHANNELS["about"]),
    ("💬 Meet the community", CHANNELS["chat"]),
]
MC_HEADING = "⛏️ MINECRAFT SERVER"
MC_BODY = (
    "Wanna join us in Minecraft? 🎮\n\n"
    "📌 Check the server info channel for the IP, version, and how to join!\n\n"
    "🙌 Once you're in, introduce yourself in the introductions channel so everyone can get to know you!"
)
MC_LINKS = [
    ("🌐 Server Information", CHANNELS["mc_info"]),
    ("🌷 Introduce Yourself", CHANNELS["mc_intro"]),
    ("🎀 In-Game Chat", CHANNELS["mc_ingame"]),
]
MC_CLOSING = "😉 *Every game has a story. This one's ours.* 💙"
WELCOME_FOOTER = "Follow me on IG: drayzosensei"

# Goodbye
GOODBYE_COLOR = 0x9B8BCB
GOODBYE_TITLE = "🌿 The Journey Begins Here"
GOODBYE_GREETING = ":wave::skin-tone-1: {user}, has left **{server}**"
GOODBYE_BODY = (
    "🎀 We hope you had a good time with the **{server}**\n"
    ":raised_hands::skin-tone-1: You will always be welcome back anytime."
)
GOODBYE_MESSAGE = "💙 Take care of yourself\n🙄 Stay safe, stay positive\n"
GOODBYE_FOOTER = "Goodbye for now; We’ll miss you"


def _env_channel_id(name: str) -> int | None:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw.isdigit() else None


def _fill(text: str, member: discord.Member) -> str:
    return format_greeting(
        text,
        user_mention=member.mention,
        server=member.guild.name,
        count=member.guild.member_count or 0,
    )


class Greeting(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ----- building the embeds ---------------------------------------------------------

    def _build_welcome(self, member: discord.Member) -> discord.Embed:
        guild = member.guild
        server_icon = guild.icon.url if guild.icon else None
        banner = guild.banner.url if guild.banner else None

        embed = discord.Embed(
            title=MAIN_TITLE,
            description="\n\n".join(
                [_fill(MAIN_GREETING, member), MAIN_BODY, DIVIDER, _fill(MILESTONE, member), JOURNEY_HEADING]
            ),
            color=MAIN_COLOR,
        )
        embed.set_author(name=guild.name, icon_url=server_icon)  # small server icon + name, top left
        for label, channel_id in JOURNEY_LINKS:
            embed.add_field(name=label, value=f"<#{channel_id}>", inline=True)
        embed.add_field(name="\u200b", value=f"{DIVIDER}\n\u200b", inline=False)
        embed.add_field(name=MC_HEADING, value=MC_BODY, inline=False)
        for label, channel_id in MC_LINKS:
            embed.add_field(name=label, value=f"<#{channel_id}>", inline=True)
        embed.add_field(name="\u200b", value=_fill(MC_CLOSING, member), inline=False)

        embed.set_thumbnail(url=member.display_avatar.url)  # member's avatar, top right
        if banner:
            embed.set_image(url=banner)
        embed.set_footer(text=WELCOME_FOOTER, icon_url=server_icon)
        embed.timestamp = discord.utils.utcnow()
        return embed

    def _build_goodbye(self, member: discord.Member) -> discord.Embed:
        guild = member.guild
        server_icon = guild.icon.url if guild.icon else None
        banner = guild.banner.url if guild.banner else None

        embed = discord.Embed(
            title=GOODBYE_TITLE,
            description="\n\n".join(
                [
                    _fill(GOODBYE_GREETING, member),
                    _fill(GOODBYE_BODY, member),
                    DIVIDER,
                    GOODBYE_MESSAGE,
                ]
            ),
            color=GOODBYE_COLOR,
        )
        embed.set_author(name=guild.name, icon_url=server_icon)  # small server icon + name, top left
        embed.set_thumbnail(url=member.display_avatar.url)  # member's avatar, top right
        if banner:
            embed.set_image(url=banner)
        embed.set_footer(text=GOODBYE_FOOTER, icon_url=server_icon)
        embed.timestamp = discord.utils.utcnow()
        return embed

    # ----- sending ---------------------------------------------------------------------

    async def _send_card(self, member: discord.Member, env_name: str, embed: discord.Embed) -> None:
        channel_id = _env_channel_id(env_name)
        channel = member.guild.get_channel(channel_id) if channel_id else None
        if not isinstance(channel, discord.TextChannel):
            if channel_id:
                log.warning("%s %s is not a text channel in guild %s", env_name, channel_id, member.guild.id)
            return
        try:
            await channel.send(embed=embed, allowed_mentions=NO_MENTIONS)
        except discord.HTTPException as error:
            log.warning("Could not send %s message in %s: %s", env_name, channel.id, error)

    # ----- automatic messages ----------------------------------------------------------

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if member.bot:
            return
        await self._send_card(member, "GREETING_CHANNEL_ID", self._build_welcome(member))

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        if member.bot:
            return
        await self._send_card(member, "GOODBYE_CHANNEL_ID", self._build_goodbye(member))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Greeting(bot))