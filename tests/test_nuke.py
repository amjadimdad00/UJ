import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

import cogs.moderation as moderation_module
from cogs.moderation import (
    Moderation,
    NukeConfirmationView,
    _is_supported_nuke_channel,
    _nuke_permission_error,
)


class FakeTextChannel:
    def __init__(
        self,
        channel_id=100,
        name="general",
        *,
        position=3,
        nsfw=False,
        topic="A topic",
        overwrites=None,
    ):
        self.id = channel_id
        self.name = name
        self.type = discord.ChannelType.text
        self.mention = f"<#{channel_id}>"
        self.position = position
        self.category = SimpleNamespace(id=50)
        self.category_id = 50
        self.topic = topic
        self.slowmode_delay = 7
        self.nsfw = nsfw
        self.overwrites = overwrites or {}
        self.default_auto_archive_duration = 1440
        self.default_thread_slowmode_delay = 0
        self.permissions_for = lambda member: member.permissions
        self.delete = AsyncMock()
        self.edit = AsyncMock()
        self.send = AsyncMock()


def _member(member_id, permissions):
    return SimpleNamespace(
        id=member_id,
        permissions=permissions,
        top_role=SimpleNamespace(position=member_id),
        __str__=lambda self: f"member-{self.id}",
    )


def _interaction(*, user_id=123):
    return SimpleNamespace(
        user=SimpleNamespace(id=user_id),
        response=SimpleNamespace(
            defer=AsyncMock(),
            edit_message=AsyncMock(),
            send_message=AsyncMock(),
        ),
        edit_original_response=AsyncMock(),
        message=SimpleNamespace(edit=AsyncMock()),
    )


def _http_error():
    return discord.HTTPException(
        SimpleNamespace(status=500, reason="test failure"),
        "test failure",
    )


def _not_found_error():
    return discord.NotFound(
        SimpleNamespace(status=404, reason="not found"),
        "channel not found",
    )


class NukeCommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.moderator = _member(
            123,
            discord.Permissions(manage_channels=True),
        )
        self.bot_member = _member(
            999,
            discord.Permissions(
                manage_channels=True,
                view_channel=True,
                send_messages=True,
                embed_links=True,
            ),
        )
        self.guild = SimpleNamespace(
            id=456,
            me=self.bot_member,
            get_member=lambda member_id: self.moderator if member_id == 123 else None,
            fetch_member=AsyncMock(return_value=self.moderator),
        )
        self.original = FakeTextChannel(
            nsfw=True,
            overwrites={"role": discord.PermissionOverwrite(view_channel=True)},
        )
        self.replacement = FakeTextChannel(
            channel_id=101,
            nsfw=True,
            overwrites={"role": discord.PermissionOverwrite(view_channel=True)},
        )
        self.guild.create_text_channel = AsyncMock(return_value=self.replacement)
        self.cog = Moderation(
            SimpleNamespace(fetch_channel=AsyncMock(return_value=self.original))
        )
        self.cog._post_moderation_log = AsyncMock()

    def _view(self, command_type="/nuke", cog=None, channel=None):
        return NukeConfirmationView(
            cog or self.cog,
            self.moderator.id,
            self.guild,
            channel or self.original,
            command_type,
        )

    async def test_confirmation_executes_once_and_preserves_channel_settings(self):
        view = self._view()
        confirm = next(item for item in view.children if item.label == "Confirm")
        interaction = _interaction()

        with patch.object(moderation_module.discord, "TextChannel", FakeTextChannel):
            await confirm.callback(interaction)
            await confirm.callback(_interaction())

        self.guild.create_text_channel.assert_awaited_once()
        kwargs = self.guild.create_text_channel.await_args.kwargs
        self.assertEqual(kwargs["overwrites"], self.original.overwrites)
        self.assertEqual(kwargs["category"], self.original.category)
        self.assertEqual(kwargs["position"], self.original.position)
        self.assertEqual(kwargs["topic"], self.original.topic)
        self.assertEqual(kwargs["slowmode_delay"], self.original.slowmode_delay)
        self.assertTrue(kwargs["nsfw"])
        self.original.delete.assert_awaited_once()
        self.replacement.send.assert_awaited_once()
        self.assertEqual(interaction.edit_original_response.await_count, 1)
        self.assertIn("SUCCEEDED", self.cog._post_moderation_log.await_args.args[0])

    async def test_cancel_and_timeout_log_cancelled_without_changing_channel(self):
        cancel_view = self._view()
        cancel = next(item for item in cancel_view.children if item.label == "Cancel")
        await cancel.callback(_interaction())
        self.original.delete.assert_not_awaited()
        self.assertIn("CANCELLED", self.cog._post_moderation_log.await_args.args[0])

        self.cog._post_moderation_log.reset_mock()
        timeout_view = self._view()
        timeout_view.message = SimpleNamespace(edit=AsyncMock())
        await timeout_view.on_timeout()
        timeout_view.message.edit.assert_awaited_once()
        self.assertIn("CANCELLED", self.cog._post_moderation_log.await_args.args[0])
        self.guild.create_text_channel.assert_not_awaited()

    async def test_other_user_cannot_confirm_or_cancel(self):
        view = self._view()
        interaction = _interaction(user_id=456)

        self.assertFalse(await view.interaction_check(interaction))

        interaction.response.send_message.assert_awaited_once()
        self.assertFalse(view._finished)
        self.guild.create_text_channel.assert_not_awaited()

    async def test_missing_permissions_are_reported_for_moderator_and_bot(self):
        no_manage = _member(123, discord.Permissions.none())
        self.assertIn(
            "Manage Channels",
            _nuke_permission_error(self.original, no_manage, self.bot_member),
        )
        no_bot_permissions = _member(999, discord.Permissions.none())
        error = _nuke_permission_error(self.original, self.moderator, no_bot_permissions)
        self.assertIn("manage channels", error.lower())
        self.assertIn("send messages", error.lower())

    async def test_announcement_channel_is_not_treated_as_an_ordinary_text_channel(self):
        channel = FakeTextChannel()
        channel.type = discord.ChannelType.news

        with patch.object(moderation_module.discord, "TextChannel", FakeTextChannel):
            self.assertFalse(_is_supported_nuke_channel(channel))

    async def test_command_rejects_unsupported_channel_types_with_a_clear_response(self):
        channel = SimpleNamespace(id=456, name="thread")
        interaction = SimpleNamespace(
            guild=self.guild,
            channel=channel,
            user=SimpleNamespace(id=self.moderator.id),
            response=SimpleNamespace(send_message=AsyncMock()),
        )
        self.cog._log_nuke = AsyncMock()

        await Moderation.nuke.callback(self.cog, interaction)

        interaction.response.send_message.assert_awaited_once()
        self.assertIn("ordinary server text channels", interaction.response.send_message.await_args.args[0])
        self.cog._log_nuke.assert_awaited_once()

    async def test_creation_failure_keeps_original_channel(self):
        self.guild.create_text_channel.side_effect = _http_error()
        view = self._view()

        with patch.object(moderation_module.discord, "TextChannel", FakeTextChannel):
            result = await self.cog._execute_nuke(view)

        self.original.delete.assert_not_awaited()
        self.assertIn("not completed", result.title.lower())
        self.assertIn("FAILED", self.cog._post_moderation_log.await_args.args[0])

    async def test_unverified_overwrites_roll_back_replacement(self):
        self.replacement.overwrites = {}
        view = self._view()

        with patch.object(moderation_module.discord, "TextChannel", FakeTextChannel):
            result = await self.cog._execute_nuke(view)

        self.original.delete.assert_not_awaited()
        self.replacement.delete.assert_awaited_once()
        self.assertIn("not completed", result.title.lower())

    async def test_source_delete_failure_rolls_back_replacement(self):
        self.original.delete.side_effect = _http_error()
        view = self._view()

        with patch.object(moderation_module.discord, "TextChannel", FakeTextChannel):
            result = await self.cog._execute_nuke(view)

        self.replacement.delete.assert_awaited_once()
        self.assertIn("not completed", result.title.lower())
        self.assertIn("FAILED", self.cog._post_moderation_log.await_args.args[0])

    async def test_uncertain_source_deletion_keeps_replacement_for_safety(self):
        self.original.delete.side_effect = _http_error()
        self.cog.bot.fetch_channel.side_effect = _http_error()
        view = self._view()

        with patch.object(moderation_module.discord, "TextChannel", FakeTextChannel):
            result = await self.cog._execute_nuke(view)

        self.replacement.delete.assert_not_awaited()
        self.assertIn("uncertain", result.title.lower())
        self.assertIn("FAILED", self.cog._post_moderation_log.await_args.args[0])

    async def test_missing_original_after_delete_error_counts_as_completed(self):
        self.original.delete.side_effect = _http_error()
        self.cog.bot.fetch_channel.side_effect = _not_found_error()
        view = self._view()

        with patch.object(moderation_module.discord, "TextChannel", FakeTextChannel):
            result = await self.cog._execute_nuke(view)

        self.replacement.delete.assert_not_awaited()
        self.assertIn("replaced", result.title.lower())
        self.assertIn("SUCCEEDED", self.cog._post_moderation_log.await_args.args[0])

    async def test_permission_overwrites_and_role_member_entries_are_kept(self):
        role = object()
        member = object()
        overwrites = {
            role: discord.PermissionOverwrite(send_messages=False),
            member: discord.PermissionOverwrite(view_channel=False),
        }
        self.original.overwrites = overwrites
        self.replacement.overwrites = overwrites.copy()

        with patch.object(moderation_module.discord, "TextChannel", FakeTextChannel):
            await self.cog._execute_nuke(self._view())

        self.assertEqual(
            self.guild.create_text_channel.await_args.kwargs["overwrites"],
            overwrites,
        )

    async def test_prefix_and_slash_use_same_confirmation_execution(self):
        for command_type in ("/nuke", "?nuke"):
            with self.subTest(command_type=command_type):
                cog = SimpleNamespace(
                    _execute_nuke=AsyncMock(return_value=discord.Embed(title="done")),
                    _log_nuke=AsyncMock(),
                )
                view = self._view(command_type=command_type, cog=cog)
                confirm = next(item for item in view.children if item.label == "Confirm")
                interaction = _interaction()

                await confirm.callback(interaction)

                cog._execute_nuke.assert_awaited_once_with(view)
                interaction.edit_original_response.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
