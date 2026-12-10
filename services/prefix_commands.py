import logging
import shlex
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger("bot.prefix_commands")

PREFIX_TO_SLASH_COMMAND = {
    "ping": "ping",
    "about": "about",
    "forgetme": "forgetme",
    "kick": "kick",
    "ban": "ban",
    "unban": "unban",
    "timeout": "timeout",
    "cleartimeout": "cleartimeout",
    "mute": "mute",
    "unmute": "unmute",
    "warn": "warn",
    "violations": "violations",
    "clearviolations": "clearviolations",
    "requestfurtherreview": "requestfurtherreview",
    "purge": "purge",
    "slowmode": "slowmode",
    "lock": "lock",
    "unlock": "unlock",
    "nuke": "nuke",
    "clearmembersdm": "clearmembersdm",
    "clearspecialdm": "clearspecialdm",
    "avatar": "avatar",
    "birthday": "birthday",
    "birthdayview": "birthdayview",
    "birthdayremove": "birthdayremove",
    "birthdayset": "birthdayset",
    "birthdaytest": "birthdaytest",
    "birthdaydisable": "birthdaydisable",
    "role": "role",
    "embed": "embed",
    "embedpreview": "embedpreview",
    "embedsend": "embedsend",
    "embedlist": "embedlist",
    "embeddelete": "embeddelete"
}

_PRIVATE_PREFIX_COMMANDS = {
    "violations",
    "clearviolations",
    "requestfurtherreview",
    "clearmembersdm",
    "clearspecialdm",
    "nuke",
    "birthday",
    "birthdayview",
    "birthdayremove",
    "birthdayset",
    "birthdaytest",
    "birthdaydisable",
    "role",
    "embed",
    "embedpreview",
    "embedsave",
    "embedsend",
    "embedlist",
    "embeddelete"
}


def is_question_prefix_command(content: str) -> bool:
    if not content.startswith("?"):
        return False
    command_name = content[1:].split(maxsplit=1)
    return bool(command_name and command_name[0].lower() in PREFIX_TO_SLASH_COMMAND)


_REQUIRED_PERMISSIONS = {
    "kick": "kick_members",
    "ban": "ban_members",
    "unban": "ban_members",
    "timeout": "moderate_members",
    "cleartimeout": "moderate_members",
    "mute": "mute_members",
    "unmute": "mute_members",
    "warn": "moderate_members",
    "purge": "manage_messages",
    "clearviolations": "moderate_members",
    "slowmode": "manage_channels",
    "nuke": "manage_channels",
    "lock": "manage_roles",
    "unlock": "manage_roles",
}


class PrefixArgumentError(ValueError):
    pass


class _PrefixResponse:
    def __init__(self, interaction: "_PrefixInteraction") -> None:
        self.interaction = interaction
        self._done = False

    def is_done(self) -> bool:
        return self._done

    async def defer(self, *, ephemeral: bool = False, thinking: bool = False) -> None:
        self._done = True
        self.interaction._ephemeral = ephemeral

    async def send_message(self, content=None, *, ephemeral: bool = False, **kwargs):
        self._done = True
        self.interaction._ephemeral = ephemeral
        return await self.interaction._send(content, ephemeral=ephemeral, **kwargs)


class _PrefixFollowup:
    def __init__(self, interaction: "_PrefixInteraction") -> None:
        self.interaction = interaction

    async def send(self, content=None, *, ephemeral: bool = False, **kwargs):
        return await self.interaction._send(content, ephemeral=ephemeral, **kwargs)


class _PrefixInteraction:
    def __init__(self, ctx: commands.Context) -> None:
        self._ctx = ctx
        self.is_prefix_command = True
        self.command = getattr(ctx, "command", None)
        self._ephemeral = False
        self.user = ctx.author
        self.guild = ctx.guild
        self.guild_id = ctx.guild.id if ctx.guild else None
        self.channel = ctx.channel
        self.client = ctx.bot
        self.response = _PrefixResponse(self)
        self.followup = _PrefixFollowup(self)
        self.permissions = (
            ctx.channel.permissions_for(ctx.author)
            if ctx.guild is not None
            else discord.Permissions.none()
        )
        self.app_permissions = (
            ctx.channel.permissions_for(ctx.guild.me)
            if ctx.guild is not None and ctx.guild.me is not None
            else discord.Permissions.none()
        )

    async def _send(self, content=None, *, ephemeral: bool = False, **kwargs):
        command_name = getattr(self._ctx.command, "name", None)
        private = ephemeral and command_name in _PRIVATE_PREFIX_COMMANDS
        destination = self.user if private else self.channel
        if ephemeral and not private:
            kwargs.setdefault("delete_after", 8 if command_name == "purge" else 15)
        elif private and command_name == "violations":
            kwargs.setdefault("delete_after", 300)
        try:
            return await destination.send(content, **kwargs)
        except discord.Forbidden:
            if not private:
                raise
            return await self._ctx.reply(
                "I couldn't send you a private response. Please enable DMs from this server."
            )

    async def original_response(self):
        return self._ctx.message

    async def edit_original_response(self, content=None, **kwargs):
        return await self._send(content, ephemeral=self._ephemeral, **kwargs)


def _tokens(arguments: str) -> list[str]:
    try:
        return shlex.split(arguments)
    except ValueError as error:
        raise PrefixArgumentError(f"Could not parse arguments: {error}") from error


def _integer(value: str, name: str, minimum: int, maximum: int) -> int:
    try:
        result = int(value)
    except ValueError as error:
        raise PrefixArgumentError(f"{name} must be a whole number.") from error
    if not minimum <= result <= maximum:
        raise PrefixArgumentError(f"{name} must be between {minimum} and {maximum}.")
    return result


async def _member(ctx: commands.Context, value: str) -> discord.Member:
    return await commands.MemberConverter().convert(ctx, value)


async def _user(ctx: commands.Context, value: str) -> discord.User:
    return await commands.UserConverter().convert(ctx, value)

async def _role(ctx: commands.Context, value: str) -> discord.Role:
    return await commands.RoleConverter().convert(ctx, value)

async def _text_channel(ctx: commands.Context, value: str) -> discord.TextChannel:
    return await commands.TextChannelConverter().convert(ctx, value)


async def _parse_arguments(
    ctx: commands.Context,
    name: str,
    arguments: str,
) -> list[object]:
    values = _tokens(arguments)

    async def member_at(index: int = 0) -> discord.Member:
        if len(values) <= index:
            raise PrefixArgumentError("A server member is required.")
        return await _member(ctx, values[index])

    async def user_at(index: int = 0) -> discord.User:
        if len(values) <= index:
            raise PrefixArgumentError("A user is required.")
        return await _user(ctx, values[index])

    if name in {
        "ping", "about", "forgetme", "clearmembersdm", "clearspecialdm",
        "lock", "unlock", "nuke",
    }:
        if values:
            raise PrefixArgumentError(f"?{name} does not accept arguments.")
        return []
    if name == "birthday":
        if not values:
            return []
        if len(values) not in (2, 3):
            raise PrefixArgumentError("?birthday requires a day and month, plus an optional year.")
        day = _integer(values[0], "day", 1, 31)
        month = _integer(values[1], "month", 1, 12)
        year = _integer(values[2], "year", 1900, datetime.now().year) if len(values) == 3 else None
        return [day, month, year]
    if name in {"birthdayview", "birthdayremove", "birthdaytest", "birthdaydisable"}:
        if values:
            raise PrefixArgumentError(f"?{name} does not accept arguments.")
        return []
    if name == "birthdayset":
        if len(values) not in (3, 4):
            raise PrefixArgumentError("?birthdayset requires a member, day, and month, plus an optional year.")
        member = await member_at()
        day = _integer(values[1], "day", 1, 31)
        month = _integer(values[2], "month", 1, 12)
        year = _integer(values[3], "year", 1900, datetime.now().year) if len(values) == 4 else None
        return [member, day, month, year]
    if name in {"kick", "mute", "warn"}:
        target = await member_at()
        reason = " ".join(values[1:])
        return [target, reason] if reason else [target]
    if name in {"cleartimeout", "unmute", "violations", "clearviolations"}:
        if len(values) != 1:
            raise PrefixArgumentError(f"?{name} requires exactly one member.")
        return [await member_at()]
    if name == "ban":
        target = await user_at()
        trailing = values[1:]
        delete_days = 0
        delete_days_seen = False
        reason_tokens = []
        index = 0
        while index < len(trailing):
            token = trailing[index]
            if token == "--delete-days":
                if delete_days_seen or index + 1 >= len(trailing):
                    raise PrefixArgumentError("Use --delete-days followed by a number from 0 to 7.")
                delete_days = _integer(trailing[index + 1], "delete-days", 0, 7)
                delete_days_seen = True
                index += 2
                continue
            if token.startswith("--delete-days="):
                if delete_days_seen:
                    raise PrefixArgumentError("Specify --delete-days only once.")
                delete_days = _integer(token.split("=", 1)[1], "delete-days", 0, 7)
                delete_days_seen = True
                index += 1
                continue
            reason_tokens.append(token)
            index += 1
        reason = " ".join(reason_tokens)
        if delete_days_seen:
            return [target, reason or "No reason given", delete_days]
        return [target, reason] if reason else [target]
    if name == "avatar":
        if len(values) > 1:
            raise PrefixArgumentError(
                "?avatar accepts only one user."
            )
        if not values:
            return [None]
        try:
            return [await _user(ctx, values[0])]
        except commands.UserNotFound:
            return [await _member(ctx, values[0])]
    if name == "unban":
        if len(values) != 1:
            raise PrefixArgumentError("?unban requires one Discord user ID.")
        return [values[0]]
    if name == "timeout":
        if len(values) < 2:
            raise PrefixArgumentError("?timeout requires a member and duration in minutes.")
        target = await member_at()
        minutes = _integer(values[1], "minutes", 1, 40320)
        reason = " ".join(values[2:])
        return [target, minutes, reason] if reason else [target, minutes]
    if name == "requestfurtherreview":
        if len(values) < 2:
            raise PrefixArgumentError(
                "?requestfurtherreview requires a member and violation message ID."
            )
        target = await member_at()
        reason = " ".join(values[2:])
        return [target, values[1], reason] if reason else [target, values[1]]
    if name == "purge":
        if len(values) != 1:
            raise PrefixArgumentError("?purge requires one message count.")
        return [_integer(values[0], "amount", 1, 1000)]
    if name == "slowmode":
        if len(values) != 1:
            raise PrefixArgumentError("?slowmode requires one duration in seconds.")
        return [_integer(values[0], "seconds", 0, 21600)]
    if name == "role":
        if len(values) != 3 or values[0].lower() not in ("give", "remove"):
            raise PrefixArgumentError("Use ?role give @member @role or ?role remove @member @role.")
        return [values[0].lower(), await _member(ctx, values[1]), await _role(ctx, values[2])]
    if name == "embed":
        if values:
            raise PrefixArgumentError(
                "Use ?embed and optionally attach a .json file."
            )
        attachments = ctx.message.attachments
        if len(attachments) > 1:
            raise PrefixArgumentError(
                "Please attach only one JSON file."
            )
        attachment = attachments[0] if attachments else None
        return [attachment]
    if name == "embedpreview":
        if len(values) != 1:
            raise PrefixArgumentError("Use ?embedpreview <key>.")
        return [values[0]]
    if name == "embedsend":
        if len(values) not in (1, 2):
            raise PrefixArgumentError("Use ?embedsend <key> [#channel].")
        channel = await _text_channel(ctx, values[1]) if len(values) == 2 else None
        return [values[0], channel]
    if name == "embedlist":
        if values:
            raise PrefixArgumentError("?embedlist does not accept arguments.")
        return []
    if name == "embeddelete":
        if len(values) != 1:
            raise PrefixArgumentError("Use ?embeddelete <key>.")
        return [values[0]]
    raise PrefixArgumentError(f"?{name} is not configured.")


def _check_permissions(ctx: commands.Context, name: str) -> None:
    permission = _REQUIRED_PERMISSIONS.get(name)
    if permission is None:
        return
    user_permissions = ctx.channel.permissions_for(ctx.author)
    missing = [permission] if not getattr(user_permissions, permission, False) else []
    if missing:
        raise app_commands.MissingPermissions(missing)
    bot_member = ctx.guild.me
    bot_permissions = (
        ctx.channel.permissions_for(bot_member)
        if bot_member is not None
        else discord.Permissions.none()
    )
    missing = [permission] if not getattr(bot_permissions, permission, False) else []
    if missing:
        raise app_commands.BotMissingPermissions(missing)


async def _dispatch_prefix_command(
    ctx: commands.Context,
    name: str,
    arguments: str,
) -> None:
    interaction = _PrefixInteraction(ctx)
    if name not in {"ping", "about", "forgetme"} and ctx.guild is None:
        await interaction._send("This command can only be used in a server.", ephemeral=True)
        return
    try:
        _check_permissions(ctx, name)
        parameters = await _parse_arguments(ctx, name, arguments)
        slash_name = PREFIX_TO_SLASH_COMMAND[name]
        slash_command = ctx.bot.tree.get_command(slash_name)
        if slash_command is None or slash_command.binding is None:
            raise RuntimeError(f"Slash command {slash_name!r} is not registered.")
        await slash_command.callback(slash_command.binding, interaction, *parameters)
    except app_commands.AppCommandError as error:
        slash_name = PREFIX_TO_SLASH_COMMAND[name]
        slash_command = ctx.bot.tree.get_command(slash_name)
        if slash_command is None or slash_command.binding is None:
            raise RuntimeError(f"Slash command {slash_name!r} is not registered.") from error
        handler = getattr(slash_command.binding, "cog_app_command_error", None)
        if handler is None:
            await interaction._send(str(error), ephemeral=True)
        else:
            await handler(interaction, error)
    except (PrefixArgumentError, commands.CommandError) as error:
        await interaction._send(str(error), ephemeral=True)


async def _prefix_command_error(
    ctx: commands.Context,
    error: commands.CommandError,
) -> None:
    cause = error.original if isinstance(error, commands.CommandInvokeError) else error
    log.error(
        "Prefix command ?%s failed",
        ctx.command.qualified_name if ctx.command else "unknown",
        exc_info=(type(cause), cause, cause.__traceback__),
    )
    if ctx.command is not None:
        slash_name = PREFIX_TO_SLASH_COMMAND.get(ctx.command.name)
        slash_command = ctx.bot.tree.get_command(slash_name) if slash_name else None
        handler = getattr(
            getattr(slash_command, "binding", None),
            "cog_app_command_error",
            None,
        )
        if handler is not None:
            app_error = (
                cause
                if isinstance(cause, app_commands.AppCommandError)
                else app_commands.CommandInvokeError(slash_command, cause)
            )
            await handler(_PrefixInteraction(ctx), app_error)
            return
    try:
        await ctx.author.send("That command couldn't be completed. Please try again.")
    except discord.Forbidden:
        await ctx.reply("That command couldn't be completed. Please check the bot's permissions.")


def register_prefix_commands(bot: commands.Bot) -> None:
    for name in PREFIX_TO_SLASH_COMMAND:
        if bot.get_command(name) is not None:
            raise RuntimeError(f"Cannot register ?{name}: a prefix command already uses that name.")

        def make_callback(command_name: str):
            async def callback(ctx: commands.Context, *, arguments: str = ""):
                if ctx.prefix != "?":
                    return
                await _dispatch_prefix_command(ctx, command_name, arguments)

            return callback

        command = commands.Command(make_callback(name), name=name)
        command.on_error = _prefix_command_error
        bot.add_command(command)