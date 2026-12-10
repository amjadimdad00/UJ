import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands

from services.prefix_commands import (
    PREFIX_TO_SLASH_COMMAND,
    PrefixArgumentError,
    _dispatch_prefix_command,
    _integer,
    _parse_arguments,
    _PrefixInteraction,
    is_question_prefix_command,
    register_prefix_commands,
)


class PrefixCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_registered_question_prefix_commands_skip_chat_processing(self):
        self.assertTrue(is_question_prefix_command("?ping"))
        self.assertTrue(is_question_prefix_command("?KICK @member"))
        self.assertFalse(is_question_prefix_command("?"))
        self.assertFalse(is_question_prefix_command("?ordinary question"))
        self.assertFalse(is_question_prefix_command("!ping"))

    async def test_registration_adds_every_command_to_the_question_prefix_bot(self):
        bot = commands.Bot(
            command_prefix=("!", "?"),
            intents=discord.Intents.none(),
        )
        try:
            register_prefix_commands(bot)
            self.assertEqual(
                {name for name in PREFIX_TO_SLASH_COMMAND if bot.get_command(name)},
                set(PREFIX_TO_SLASH_COMMAND),
            )
            self.assertEqual(bot.command_prefix, ("!", "?"))
            await bot.get_command("ping").callback(SimpleNamespace(prefix="!"))
        finally:
            await bot.close()

    async def test_each_prefix_name_dispatches_to_its_slash_callback(self):
        test_arguments = {
            "ping": "",
            "about": "",
            "forgetme": "",
            "kick": "member reason",
            "ban": "user reason",
            "unban": "123",
            "timeout": "member 5 reason",
            "cleartimeout": "member",
            "mute": "member reason",
            "unmute": "member",
            "warn": "member reason",
            "violations": "member",
            "clearviolations": "member",
            "requestfurtherreview": "member 123 reason",
            "purge": "5",
            "slowmode": "2",
            "lock": "",
            "unlock": "",
            "nuke": "",
            "clearmembersdm": "",
            "clearspecialdm": "",
            "avatar": "",
            "birthday": "12 3",
            "birthdayview": "",
            "birthdayremove": "",
            "birthdayset": "member 12 3 2000",
            "birthdaytest": "",
            "birthdaydisable": "",
            "role": "give member role",
            "embed": "",
            "embedpreview": "key",
            "embedsend": "key",
            "embedlist": "",
            "embeddelete": "key",
        }
        self.assertEqual(set(test_arguments), set(PREFIX_TO_SLASH_COMMAND))

        for prefix_name, arguments in test_arguments.items():
            with self.subTest(command=prefix_name):
                binding = object()
                callback = AsyncMock()
                requested_commands = []
                app_command = SimpleNamespace(
                    binding=binding,
                    callback=callback,
                )

                def get_command(name):
                    requested_commands.append(name)
                    return app_command

                tree = SimpleNamespace(get_command=get_command)
                permissions = discord.Permissions.all()
                channel = SimpleNamespace(
                    permissions_for=lambda member: permissions,
                    send=AsyncMock(),
                )
                guild = SimpleNamespace(id=456, me=object())
                author = SimpleNamespace(id=123, send=AsyncMock())
                bot = SimpleNamespace(tree=tree)
                ctx = SimpleNamespace(
                    bot=bot,
                    guild=guild,
                    channel=channel,
                    author=author,
                    message=SimpleNamespace(attachments=[]),
                )

                with patch(
                    "services.prefix_commands._member",
                    new=AsyncMock(return_value=object()),
                ), patch(
                    "services.prefix_commands._user",
                    new=AsyncMock(return_value=object()),
                ), patch(
                    "services.prefix_commands._role",
                    new=AsyncMock(return_value=object()),
                ):
                    await _dispatch_prefix_command(ctx, prefix_name, arguments)

                self.assertEqual(callback.await_count, 1)
                self.assertIs(callback.await_args.args[0], binding)
                self.assertEqual(requested_commands, [PREFIX_TO_SLASH_COMMAND[prefix_name]])

    async def test_ban_parses_optional_delete_days_without_losing_reason(self):
        user = object()
        with patch("services.prefix_commands._user", new=AsyncMock(return_value=user)):
            args = await _parse_arguments(
                SimpleNamespace(),
                "ban",
                "user \"Repeated spam\" --delete-days 7",
            )
        self.assertEqual(args, [user, "Repeated spam", 7])

    async def test_ban_accepts_zero_delete_days_and_rejects_duplicate_option(self):
        user = object()
        with patch("services.prefix_commands._user", new=AsyncMock(return_value=user)):
            args = await _parse_arguments(
                SimpleNamespace(),
                "ban",
                "user reason --delete-days=0",
            )
            with self.assertRaises(PrefixArgumentError):
                await _parse_arguments(
                    SimpleNamespace(),
                    "ban",
                    "user reason --delete-days 0 --delete-days 1",
                )
        self.assertEqual(args, [user, "reason", 0])

    async def test_birthday_prefix_arguments_match_slash_command_signatures(self):
        member = object()
        with patch("services.prefix_commands._member", new=AsyncMock(return_value=member)):
            self.assertEqual(
                await _parse_arguments(SimpleNamespace(), "birthday", "12 3"),
                [12, 3, None],
            )
            self.assertEqual(
                await _parse_arguments(SimpleNamespace(), "birthday", "12 3 2000"),
                [12, 3, 2000],
            )
            self.assertEqual(
                await _parse_arguments(SimpleNamespace(), "birthdayset", "member 12 3"),
                [member, 12, 3, None],
            )
            self.assertEqual(
                await _parse_arguments(SimpleNamespace(), "birthdayset", "member 12 3 2000"),
                [member, 12, 3, 2000],
            )

        for name, arguments in (
            ("birthday", "12"),
            ("birthdayview", "extra"),
            ("birthdayset", "member 12"),
        ):
            with self.subTest(command=name, arguments=arguments):
                with self.assertRaises(PrefixArgumentError):
                    await _parse_arguments(SimpleNamespace(), name, arguments)

    async def test_member_duration_ranges_match_slash_constraints(self):
        self.assertEqual(_integer("40320", "minutes", 1, 40320), 40320)
        with self.assertRaises(PrefixArgumentError):
            _integer("0", "minutes", 1, 40320)
        with self.assertRaises(PrefixArgumentError):
            _integer("21601", "seconds", 0, 21600)

    async def test_permission_denial_is_forwarded_to_existing_cog_error_handler(self):
        callback = AsyncMock()
        handle_error = AsyncMock()
        app_command = SimpleNamespace(
            binding=SimpleNamespace(cog_app_command_error=handle_error),
            callback=callback,
        )
        author = SimpleNamespace(id=123, send=AsyncMock())
        bot_member = object()
        bot_permissions = discord.Permissions.all()
        channel = SimpleNamespace(
            permissions_for=lambda member: (
                discord.Permissions.none() if member is author else bot_permissions
            ),
            send=AsyncMock(),
        )
        ctx = SimpleNamespace(
            bot=SimpleNamespace(tree=SimpleNamespace(get_command=lambda name: app_command)),
            guild=SimpleNamespace(id=456, me=bot_member),
            channel=channel,
            author=author,
        )

        await _dispatch_prefix_command(ctx, "kick", "member")

        callback.assert_not_awaited()
        handle_error.assert_awaited_once()
        self.assertIsInstance(handle_error.await_args.args[1], discord.app_commands.MissingPermissions)

    async def test_private_prefix_responses_are_sent_to_the_invoking_user(self):
        author = SimpleNamespace(id=123, send=AsyncMock())
        channel = SimpleNamespace(send=AsyncMock(), permissions_for=lambda _: discord.Permissions.none())
        ctx = SimpleNamespace(
            author=author,
            guild=None,
            channel=channel,
            bot=SimpleNamespace(),
            command=SimpleNamespace(name="violations"),
        )
        interaction = _PrefixInteraction(ctx)

        await interaction.response.send_message("private", ephemeral=True)

        author.send.assert_awaited_once_with("private", delete_after=300)
        channel.send.assert_not_awaited()

    async def test_routine_ephemeral_prefix_responses_auto_delete_in_channel(self):
        author = SimpleNamespace(id=123, send=AsyncMock())
        channel = SimpleNamespace(send=AsyncMock(), permissions_for=lambda _: discord.Permissions.none())
        ctx = SimpleNamespace(
            author=author,
            guild=None,
            channel=channel,
            bot=SimpleNamespace(),
            command=SimpleNamespace(name="about"),
        )
        interaction = _PrefixInteraction(ctx)

        await interaction.response.send_message("routine", ephemeral=True)

        channel.send.assert_awaited_once_with("routine", delete_after=15)
        author.send.assert_not_awaited()

    async def test_purge_output_auto_deletes_after_eight_seconds(self):
        author = SimpleNamespace(id=123, send=AsyncMock())
        channel = SimpleNamespace(send=AsyncMock(), permissions_for=lambda _: discord.Permissions.none())
        ctx = SimpleNamespace(
            author=author,
            guild=None,
            channel=channel,
            bot=SimpleNamespace(),
            command=SimpleNamespace(name="purge"),
        )
        interaction = _PrefixInteraction(ctx)

        await interaction.response.send_message("purge result", ephemeral=True)

        channel.send.assert_awaited_once_with("purge result", delete_after=8)
        author.send.assert_not_awaited()

    async def test_blocked_private_response_posts_only_a_generic_notice(self):
        author = SimpleNamespace(
            id=123,
            send=AsyncMock(
                side_effect=discord.Forbidden(
                    SimpleNamespace(status=403, reason="Forbidden"),
                    "DMs are blocked",
                )
            ),
        )
        channel = SimpleNamespace(send=AsyncMock(), permissions_for=lambda _: discord.Permissions.none())
        ctx = SimpleNamespace(
            author=author,
            guild=None,
            channel=channel,
            bot=SimpleNamespace(),
            command=SimpleNamespace(name="violations"),
            reply=AsyncMock(),
        )
        interaction = _PrefixInteraction(ctx)

        await interaction.response.send_message("sensitive content", ephemeral=True)

        ctx.reply.assert_awaited_once_with(
            "I couldn't send you a private response. Please enable DMs from this server."
        )
        channel.send.assert_not_awaited()

    async def test_nuke_confirmation_is_private_and_does_not_expire_early(self):
        author = SimpleNamespace(id=123, send=AsyncMock())
        channel = SimpleNamespace(send=AsyncMock(), permissions_for=lambda _: discord.Permissions.none())
        ctx = SimpleNamespace(
            author=author,
            guild=None,
            channel=channel,
            bot=SimpleNamespace(),
            command=SimpleNamespace(name="nuke"),
        )
        interaction = _PrefixInteraction(ctx)

        await interaction.response.send_message(
            "confirm",
            ephemeral=True,
            view=object(),
        )

        author.send.assert_awaited_once()
        self.assertNotIn("delete_after", author.send.await_args.kwargs)
        channel.send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
