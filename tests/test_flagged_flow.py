import asyncio
import json
import os
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, Mock, patch

import discord

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import _configured_guild_id
from cogs.chatbot import Chatbot, Result, SpecialPersonReviewView
from cogs.chatbot import DismissReviewModal, HumanReviewView
from cogs.moderation import ClearMembersDMView, ClearSpecialDMView, Moderation
from configs.personality import FALLBACK_RESPONSES, FLAGGED_MESSAGE_POLICY
from services.memory import MemoryStore
from services.progressive_moderation import ProgressiveModerationStore

SPECIAL_ID = 1418251198867181628
CHAT, LOG = 456, 789
REVIEW = 790


class _Typing:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeUser(SimpleNamespace):
    def __str__(self):
        return f"Sam#{self.id}"


def make_message(content, *, user_id=111, staff=False, mention_bot=None, in_chat=True, message_id=None):
    author = FakeUser(
        id=user_id,
        display_name="Sam",
        mention=f"<@{user_id}>",
        bot=False,
        timeout=AsyncMock(),
        send=AsyncMock(),
    )
    channel = SimpleNamespace(
        id=CHAT if in_chat else 999,
        send=AsyncMock(),
        typing=lambda: _Typing(),
        permissions_for=lambda _a: SimpleNamespace(moderate_members=staff),
    )
    return SimpleNamespace(
        author=author,
        content=content,
        guild=object(),
        channel=channel,
        mentions=[mention_bot] if mention_bot else [],
        reference=None,
        id=message_id if message_id is not None else int(f"{user_id}{len(content)}") % 2_147_483_647,
        delete=AsyncMock(),
        reply=AsyncMock(),
    )


def ok(reply="hey there", **kw):
    return Result(flagged=False, reason="", reply=reply, **kw)


class FlowCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = [1_000_000.0]
        self.memory = MemoryStore(Path(self.tmp.name) / "m.json", clock=lambda: self.clock[0])
        self.bot_store = ProgressiveModerationStore(
            Path(self.tmp.name) / "moderation.json",
            clock=lambda: self.clock[0],
        )
        self.ai = SimpleNamespace(
            generate_structured=AsyncMock(return_value=ok()),
            generate_response=AsyncMock(return_value="Not okay. I'm upset with you."),
            summarize_memory=AsyncMock(return_value="Likes tea."),
        )
        self.log_channel = SimpleNamespace(send=AsyncMock())
        self.review_channel = SimpleNamespace(send=AsyncMock())
        self.bot = SimpleNamespace(
            user=SimpleNamespace(id=42),
            ai_responses=self.ai,
            memory=self.memory,
            moderation_store=self.bot_store,
            get_channel=lambda cid: {
                LOG: self.log_channel,
                REVIEW: self.review_channel,
            }.get(cid),
        )
        self.chatbot = Chatbot(self.bot)
        self.chatbot.chat_channel = CHAT
        self.chatbot.log_channel = LOG
        self.chatbot.review_channel = REVIEW
        self.chatbot.blocked_phrases = ["blorpword"]

    def assert_silent_punishment(self, message, *, ai_calls=0):
        message.delete.assert_awaited_once()
        message.reply.assert_not_awaited()
        message.channel.send.assert_not_awaited()
        self.assertEqual(self.ai.generate_structured.await_count, ai_calls)
        self.ai.generate_response.assert_not_awaited()
        self.assertEqual(self.memory.context_for(message.author.id), "")


class ModerationCommandRegistrationTests(unittest.TestCase):
    def test_violations_replaces_the_old_warnings_command(self):
        names = {command.name for command in Moderation.__cog_app_commands__}
        self.assertTrue({"purge", "clearviolations", "clearspecialdm", "clearmembersdm"}.issubset(names))
        self.assertIn("violations", names)
        self.assertNotIn("warnings", names)
        self.assertFalse({"clear", "clearwarnings", "clear_special_dms"}.intersection(names))


class ConfigurationTests(unittest.TestCase):
    def test_invalid_optional_discord_ids_do_not_crash_cog_startup(self):
        with patch.dict(
            os.environ,
            {
                "CHAT_CHANNEL_ID": "your_chat_channel_id_here",
                "LOG_CHANNEL_ID": "not-a-channel",
                "MODERATION_REVIEW_CHANNEL_ID": "-1",
            },
        ):
            chatbot = Chatbot(SimpleNamespace(moderation_store=object()))

        self.assertEqual(chatbot.chat_channel, 0)
        self.assertEqual(chatbot.log_channel, 0)
        self.assertEqual(chatbot.review_channel, 0)
        self.assertIsNone(_configured_guild_id("your_guild_server_id_here"))
        self.assertIsNone(_configured_guild_id("-1"))
        self.assertEqual(_configured_guild_id("123456"), 123456)


class SpecialReviewActionTests(FlowCase):
    def setUp(self):
        super().setUp()
        self.members = {}
        self.guild = SimpleNamespace(
            id=1,
            owner_id=99,
            me=SimpleNamespace(
                top_role=10,
                guild_permissions=SimpleNamespace(moderate_members=True, ban_members=True),
            ),
            get_member=lambda user_id: self.members.get(user_id),
            fetch_member=AsyncMock(side_effect=lambda user_id: self.members[user_id]),
            ban=AsyncMock(),
        )
        self.bot.get_guild = lambda guild_id: self.guild if guild_id == 1 else None
        self.chatbot._post_review_log = AsyncMock()
        self.chatbot._update_original_review = AsyncMock()
        self.chatbot._notify_review_requester = AsyncMock()

    def make_target(self, user_id):
        member = SimpleNamespace(
            id=user_id,
            top_role=1,
            timed_out_until=None,
            send=AsyncMock(),
        )

        async def timeout(duration, reason=None):
            member.timed_out_until = discord.utils.utcnow() + duration

        member.timeout = AsyncMock(side_effect=timeout)
        self.members[user_id] = member
        return member

    def make_review(self, user_id):
        message_id = 1000 + user_id
        request_id = f"request-{user_id}"
        self.bot_store.record_violation(
            1, user_id, message_id, ["spam"], "repeated spam", "human review"
        )
        self.bot_store.record_special_review_request(
            1,
            user_id,
            message_id,
            request_id,
            SPECIAL_ID,
            "SPECIAL reviewer",
            "Moderator requested a private review",
            9000 + user_id,
        )
        interaction = SimpleNamespace(
            user=FakeUser(id=SPECIAL_ID),
            guild=None,
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
            message=SimpleNamespace(
                embeds=[discord.Embed(title="Private review")],
                edit=AsyncMock(),
            ),
        )
        view = SpecialPersonReviewView(
            self.chatbot, 1, user_id, message_id, request_id
        )
        return view, interaction, message_id, request_id

    async def test_predefined_review_controls_execute_and_record_actions(self):
        warning_member = self.make_target(201)
        timeout_member = self.make_target(202)
        actions = (
            (201, "Last Warning"),
            (202, "Timeout"),
            (203, "Ban"),
            (204, "Dismiss Case"),
        )
        for user_id, action in actions:
            if user_id == 203:
                self.make_target(user_id)
            view, interaction, message_id, _ = self.make_review(user_id)
            await view.apply_action(interaction, action)
            case = self.bot_store.get_review_status(1, user_id, message_id)
            self.assertEqual(case["status"], "resolved")

        warning_member.send.assert_awaited_once()
        self.assertEqual(self.bot_store.get_history(1, 201)["active_warning_count"], 1)
        timeout_member.timeout.assert_awaited_once_with(
            timedelta(hours=24),
            reason=ANY,
        )
        self.assertTrue(self.bot_store.get_history(1, 202)["timeout_history"])
        self.guild.ban.assert_awaited_once()
        scheduled = self.bot_store.get_history(1, 203)["scheduled_bans"]
        self.assertEqual(len(scheduled), 1)
        self.assertAlmostEqual(
            scheduled[0]["scheduled_epoch"] - discord.utils.utcnow().timestamp(),
            86400,
            delta=5,
        )
        self.assertEqual(
            self.bot_store.get_review_status(1, 204, 1204)["special_person_review"]["actual_action"],
            "Dismissed; no punishment applied",
        )

    async def test_different_action_executes_valid_timeout_instruction(self):
        member = self.make_target(205)
        view, interaction, message_id, _ = self.make_review(205)

        await view.apply_action(interaction, "timeout 45m", custom=True)

        member.timeout.assert_awaited_once_with(
            timedelta(minutes=45),
            reason=ANY,
        )
        review = self.bot_store.get_review_status(1, 205, message_id)["special_person_review"]
        self.assertEqual(review["original_instruction"], "timeout 45m")
        self.assertEqual(review["actual_action"], "Timeout for 45 minutes (Discord confirmed)")
        self.assertEqual(self.bot_store.get_history(1, 205)["timeout_history"][0]["minutes"], 45)

    async def test_different_action_ban_uses_persistent_scheduled_unban(self):
        self.make_target(207)
        view, interaction, message_id, _ = self.make_review(207)

        await view.apply_action(interaction, "ban 2d", custom=True)

        scheduled = self.bot_store.get_history(1, 207)["scheduled_bans"]
        self.assertEqual(len(scheduled), 1)
        self.assertAlmostEqual(
            scheduled[0]["scheduled_epoch"] - discord.utils.utcnow().timestamp(),
            2 * 86400,
            delta=5,
        )
        review = self.bot_store.get_review_status(1, 207, message_id)["special_person_review"]
        self.assertEqual(review["original_instruction"], "ban 2d")
        self.assertEqual(review["actual_action"], "Ban for 2 days (Discord confirmed)")
        reloaded = ProgressiveModerationStore(self.bot_store.path)
        self.assertEqual(len(reloaded.pending_unbans()), 1)

    async def test_bot_permission_or_role_hierarchy_failure_does_not_execute(self):
        member = self.make_target(208)
        member.top_role = 11
        view, interaction, message_id, _ = self.make_review(208)

        await view.apply_action(interaction, "Ban")

        self.guild.ban.assert_not_awaited()
        self.assertEqual(
            self.bot_store.get_review_status(1, 208, message_id)["status"],
            "awaiting special-person review",
        )
        interaction.response.send_message.assert_awaited_once()

    async def test_invalid_or_ambiguous_custom_instruction_takes_no_action(self):
        member = self.make_target(206)
        view, interaction, message_id, request_id = self.make_review(206)

        await view.apply_action(interaction, "timeout sometime soon", custom=True)

        member.timeout.assert_not_awaited()
        self.guild.ban.assert_not_awaited()
        self.assertEqual(
            self.bot_store.get_review_status(1, 206, message_id)["status"],
            "awaiting special-person review",
        )
        self.assertEqual(self.bot_store.pending_special_review_requests()[0]["request_id"], request_id)

    def test_persistent_review_views_have_stable_unique_component_ids(self):
        normal = HumanReviewView(self.chatbot, 1, 20, 30)
        private = SpecialPersonReviewView(self.chatbot, 1, 20, 30, "request")
        self.assertTrue(normal.is_persistent())
        self.assertTrue(private.is_persistent())
        normal_ids = [item.custom_id for item in normal.children]
        private_ids = [item.custom_id for item in private.children]
        self.assertEqual(len(normal_ids), len(set(normal_ids)))
        self.assertEqual(len(private_ids), len(set(private_ids)))
        self.assertFalse(set(normal_ids).intersection(private_ids))
        self.assertEqual(
            {item.label for item in private.children},
            {"Last Warning", "24 hrs Timeout", "Ban for 1 Day", "Dismiss Case", "Different Action"},
        )

    async def test_cog_load_restores_persistent_review_views_from_saved_messages(self):
        self.bot_store.record_violation(1, 210, 1210, ["spam"], "reason", "human review")
        self.bot_store.mark_review_sent(1, 210, 1210, 2210, 3210)
        self.make_review(211)
        self.bot.add_view = Mock()

        await self.chatbot.cog_load()

        registered = [call.args[0] for call in self.bot.add_view.call_args_list]
        self.assertEqual(len(registered), 2)
        self.assertTrue(all(view.is_persistent() for view in registered))

    async def test_restart_migration_updates_existing_review_messages_to_stable_ids(self):
        self.bot_store.record_violation(1, 212, 1212, ["spam"], "reason", "human review")
        self.bot_store.mark_review_sent(1, 212, 1212, 2212, 3212)
        self.make_review(213)
        normal_message = SimpleNamespace(edit=AsyncMock())
        private_message = SimpleNamespace(edit=AsyncMock())
        normal_channel = SimpleNamespace(fetch_message=AsyncMock(return_value=normal_message))
        private_channel = SimpleNamespace(fetch_message=AsyncMock(return_value=private_message))
        special_user = SimpleNamespace(create_dm=AsyncMock(return_value=private_channel))
        self.bot.wait_until_ready = AsyncMock()
        self.bot.get_channel = lambda channel_id: normal_channel if channel_id == 3212 else None
        self.bot.get_user = lambda user_id: special_user if user_id == SPECIAL_ID else None

        await self.chatbot._migrate_persistent_review_messages()

        normal_view = normal_message.edit.await_args.kwargs["view"]
        private_view = private_message.edit.await_args.kwargs["view"]
        self.assertTrue(normal_view.is_persistent())
        self.assertTrue(private_view.is_persistent())
        self.assertEqual(
            {item.label for item in private_view.children},
            {"Last Warning", "24 hrs Timeout", "Ban for 1 Day", "Dismiss Case", "Different Action"},
        )

    async def test_missing_review_message_is_recreated_once_and_case_history_is_preserved(self):
        guild = SimpleNamespace(name="Test Server", get_member=lambda _user_id: None)
        replacement = SimpleNamespace(id=3220, edit=AsyncMock())
        missing_error = discord.NotFound(
            SimpleNamespace(status=404, reason="Not Found", headers={}),
            {"message": "Unknown Message", "code": 10008},
        )

        async def fetch_review_message(message_id):
            if message_id == 2220:
                raise missing_error
            return replacement

        channel = SimpleNamespace(
            id=3212,
            guild=guild,
            fetch_message=AsyncMock(side_effect=fetch_review_message),
            send=AsyncMock(return_value=replacement),
        )
        self.bot_store.record_violation(
            1, 220, 1220, ["spam"], "repeated spam", "human review",
            original_content="stored excerpt",
        )
        self.bot_store.mark_review_sent(1, 220, 1220, 2220, 3212)
        self.bot.wait_until_ready = AsyncMock()
        self.bot.get_channel = lambda channel_id: channel if channel_id == 3212 else None

        await self.chatbot._migrate_persistent_review_messages()
        await self.chatbot._migrate_persistent_review_messages()

        channel.send.assert_awaited_once()
        replacement_view = channel.send.await_args.kwargs["view"]
        self.assertTrue(replacement_view.is_persistent())
        case = self.bot_store.get_review_status(1, 220, 1220)
        self.assertEqual(case["review_message_id"], "3220")
        self.assertEqual(case["review_message_state"], "present")
        self.assertEqual(case["review_message_recreation_status"], "complete")
        self.assertEqual(case["previous_review_message_ids"], ["2220"])
        self.assertEqual(
            self.bot_store.get_history(1, 220)["history"][0]["original_content"],
            "stored excerpt",
        )

    async def test_forbidden_and_http_errors_are_recorded_and_do_not_stop_migration(self):
        forbidden = discord.Forbidden(
            SimpleNamespace(status=403, reason="Forbidden", headers={}),
            {"message": "Missing Access", "code": 50001},
        )
        http_error = discord.HTTPException(
            SimpleNamespace(status=500, reason="Server Error", headers={}),
            {"message": "Server Error", "code": 0},
        )
        guild = SimpleNamespace(name="Test Server", get_member=lambda _user_id: None)
        channels = {}
        for user_id, message_id, review_id, channel_id, error in (
            (221, 1221, 2221, 3221, forbidden),
            (222, 1222, 2222, 3222, http_error),
        ):
            channel = SimpleNamespace(
                id=channel_id,
                guild=guild,
                fetch_message=AsyncMock(side_effect=error),
                send=AsyncMock(),
            )
            channels[channel_id] = channel
            self.bot_store.record_violation(1, user_id, message_id, ["spam"], "reason", "human review")
            self.bot_store.mark_review_sent(1, user_id, message_id, review_id, channel_id)
        self.bot.wait_until_ready = AsyncMock()
        self.bot.get_channel = lambda channel_id: channels.get(channel_id)

        await self.chatbot._migrate_persistent_review_messages()

        for user_id, message_id in ((221, 1221), (222, 1222)):
            case = self.bot_store.get_review_status(1, user_id, message_id)
            self.assertTrue(case.get("review_message_access_error"))
        for channel in channels.values():
            channel.send.assert_not_awaited()

    async def test_invalid_saved_ids_are_marked_and_skipped(self):
        self.bot_store.record_violation(1, 223, 1223, ["spam"], "reason", "human review")
        self.bot_store.mark_review_sent(1, 223, 1223, "bad-message-id", "bad-channel-id")
        self.bot.wait_until_ready = AsyncMock()
        self.bot.get_channel = Mock()

        await self.chatbot._migrate_persistent_review_messages()

        case = self.bot_store.get_review_status(1, 223, 1223)
        self.assertEqual(case["review_message_state"], "invalid")
        self.bot.get_channel.assert_not_called()

    async def test_interrupted_recreation_adopts_existing_message_without_resending(self):
        case_id = 1224
        old_review_id = 2224
        replacement = SimpleNamespace(
            id=3224,
            author=SimpleNamespace(id=42),
            embeds=[
                discord.Embed(title="Recovered review").set_footer(
                    text=f"Escalation level: 1 | UJ Moderation | Case: 1:224:{case_id}"
                )
            ],
            edit=AsyncMock(),
        )

        async def history(limit=None):
            yield replacement

        guild = SimpleNamespace(name="Test Server", get_member=lambda _user_id: None)
        channel = SimpleNamespace(
            id=3224,
            guild=guild,
            fetch_message=AsyncMock(),
            history=history,
            send=AsyncMock(),
        )
        self.bot_store.record_violation(1, 224, case_id, ["spam"], "reason", "human review")
        self.bot_store.mark_review_sent(1, 224, case_id, old_review_id, 3224)
        self.bot_store.mark_review_message_missing(1, 224, case_id, old_review_id)
        self.assertTrue(self.bot_store.claim_review_message_recreation(1, 224, case_id))
        self.bot.wait_until_ready = AsyncMock()
        self.bot.get_channel = lambda channel_id: channel if channel_id == 3224 else None

        await self.chatbot._migrate_persistent_review_messages()

        case = self.bot_store.get_review_status(1, 224, case_id)
        self.assertEqual(case["review_message_id"], "3224")
        self.assertEqual(case["review_message_recreation_status"], "complete")
        replacement.edit.assert_awaited_once()
        channel.fetch_message.assert_not_awaited()
        channel.send.assert_not_awaited()


class RegularMemberDMCleanupTests(FlowCase):
    async def test_member_cleanup_excludes_special_and_never_deletes_member_messages(self):
        bot_message = SimpleNamespace(author=SimpleNamespace(id=42), delete=AsyncMock())
        member_message = SimpleNamespace(author=SimpleNamespace(id=211), delete=AsyncMock())
        special_message = SimpleNamespace(author=SimpleNamespace(id=42), delete=AsyncMock())

        async def regular_history(limit=None):
            for message in (bot_message, member_message):
                yield message

        async def special_history(limit=None):
            yield special_message

        regular_dm = SimpleNamespace(history=regular_history)
        special_dm = SimpleNamespace(history=special_history)
        regular_member = SimpleNamespace(
            id=211,
            bot=False,
            create_dm=AsyncMock(return_value=regular_dm),
        )
        special_member = SimpleNamespace(
            id=SPECIAL_ID,
            bot=False,
            create_dm=AsyncMock(return_value=special_dm),
        )
        guild = SimpleNamespace(members=[regular_member, special_member])
        moderation = Moderation(self.bot)
        moderation._post_moderation_log = AsyncMock()
        view = ClearMembersDMView(moderation, 88, guild)
        interaction = SimpleNamespace(
            user=FakeUser(id=88, guild_permissions=SimpleNamespace(administrator=True)),
            response=SimpleNamespace(defer=AsyncMock()),
            edit_original_response=AsyncMock(),
        )

        await view.confirm.callback(interaction)

        bot_message.delete.assert_awaited_once()
        member_message.delete.assert_not_awaited()
        special_message.delete.assert_not_awaited()
        special_member.create_dm.assert_not_awaited()
        self.assertIn(
            "SPECIAL-user accounts excluded: 1",
            interaction.edit_original_response.await_args.kwargs["content"],
        )


class RegularUserTests(FlowCase):
    def make_human_review_case(self, user_id, message_id):
        self.bot_store.record_violation(
            0, user_id, message_id, ["harassment"], "reason", "human review"
        )
        self.bot_store.mark_review_sent(0, user_id, message_id, message_id + 1, REVIEW)
        member = SimpleNamespace(
            id=user_id,
            top_role=2,
            timed_out_until=None,
            timeout=AsyncMock(),
            send=AsyncMock(),
        )
        moderator = Mock(spec=discord.Member)
        moderator.id = 88
        moderator.top_role = 3
        moderator.guild_permissions = SimpleNamespace(
            administrator=False,
            moderate_members=True,
        )
        guild = SimpleNamespace(
            owner_id=999,
            me=SimpleNamespace(top_role=5),
            get_member=lambda _user_id: member,
        )
        interaction = SimpleNamespace(
            user=moderator,
            guild=guild,
            client=SimpleNamespace(user=SimpleNamespace(id=42)),
            response=SimpleNamespace(
                defer=AsyncMock(),
                send_message=AsyncMock(),
                send_modal=AsyncMock(),
            ),
            followup=SimpleNamespace(send=AsyncMock()),
            message=SimpleNamespace(
                embeds=[discord.Embed(title="Review")],
                edit=AsyncMock(),
            ),
        )
        return member, interaction, HumanReviewView(self.chatbot, 0, user_id, message_id)

    async def test_human_review_warning_timeout_and_dismiss_actions_complete(self):
        self.chatbot._post_review_log = AsyncMock()
        warning_member, warning_interaction, warning_view = self.make_human_review_case(331, 7331)
        await HumanReviewView.last_warning(
            warning_view,
            warning_interaction,
            warning_view.last_warning,
        )
        self.assertEqual(self.bot_store.get_review_status(0, 331, 7331)["status"], "resolved")
        self.assertEqual(self.bot_store.get_history(0, 331)["active_warning_count"], 1)
        warning_member.send.assert_awaited_once()

        timeout_member, timeout_interaction, timeout_view = self.make_human_review_case(332, 7332)

        async def apply_timeout(*args, **kwargs):
            timeout_member.timed_out_until = discord.utils.utcnow() + timedelta(hours=24)

        timeout_member.timeout.side_effect = apply_timeout
        timeout_interaction.guild.fetch_member = AsyncMock(return_value=timeout_member)
        await HumanReviewView.timeout_24h(
            timeout_view,
            timeout_interaction,
            timeout_view.timeout_24h,
        )
        self.assertEqual(self.bot_store.get_review_status(0, 332, 7332)["status"], "resolved")
        self.assertEqual(self.bot_store.get_history(0, 332)["timeout_history"][0]["minutes"], 1440)
        timeout_member.send.assert_awaited_once()

        _, dismiss_interaction, dismiss_view = self.make_human_review_case(333, 7333)
        await HumanReviewView.dismiss_case(
            dismiss_view,
            dismiss_interaction,
            dismiss_view.dismiss_case,
        )
        modal = dismiss_interaction.response.send_modal.await_args.args[0]
        self.assertIsInstance(modal, DismissReviewModal)
        modal.reason._value = "No violation was confirmed"
        await modal.on_submit(dismiss_interaction)
        self.assertEqual(self.bot_store.get_review_status(0, 333, 7333)["status"], "resolved")
        self.assertEqual(
            self.bot_store.get_review_status(0, 333, 7333)["decision"],
            "Dismiss Case",
        )

    async def test_human_review_action_claim_is_single_use_and_persistent(self):
        self.bot_store.record_violation(0, 333, 7300, ["harassment"], "reason", "human review")
        self.bot_store.mark_review_sent(0, 333, 7300, 7301, REVIEW)
        view = HumanReviewView(self.chatbot, 0, 333, 7300)
        interaction = SimpleNamespace(
            user=FakeUser(id=88),
            response=SimpleNamespace(send_message=AsyncMock()),
        )

        self.assertTrue(await view._claim_action(interaction, "24 hrs Timeout"))
        self.assertFalse(await view._claim_action(interaction, "24 hrs Timeout"))
        interaction.response.send_message.assert_awaited_once()

        restarted_store = ProgressiveModerationStore(
            self.bot_store.path,
            clock=lambda: self.clock[0],
        )
        self.chatbot.violation_store = restarted_store
        restarted_view = HumanReviewView(self.chatbot, 0, 333, 7300)
        self.assertFalse(await restarted_view._claim_action(interaction, "24 hrs Timeout"))
        self.assertEqual(
            restarted_store.get_review_status(0, 333, 7300)["status"],
            "processing",
        )

    async def test_human_review_checks_moderator_and_bot_role_hierarchy(self):
        interaction = SimpleNamespace(
            guild=SimpleNamespace(owner_id=999, me=SimpleNamespace(top_role=5)),
            user=SimpleNamespace(id=88, top_role=3),
            client=SimpleNamespace(user=SimpleNamespace(id=42)),
        )
        member = SimpleNamespace(id=111, top_role=2)
        self.assertIsNone(HumanReviewView._target_hierarchy_error(interaction, member))

        member.top_role = 3
        self.assertIn(
            "Your highest role",
            HumanReviewView._target_hierarchy_error(interaction, member),
        )
        member.top_role = 2
        interaction.guild.me.top_role = 2
        self.assertIn(
            "UJ's highest role",
            HumanReviewView._target_hierarchy_error(interaction, member),
        )

    async def test_human_review_ban_confirms_before_notifying_and_schedules_unban(self):
        self.bot_store.record_violation(0, 333, 7300, ["harassment"], "reason", "human review")
        self.bot_store.mark_review_sent(0, 333, 7300, 7301, REVIEW)
        order = []

        async def ban_member(*args, **kwargs):
            order.append("ban")

        async def dm_member(*args, **kwargs):
            order.append("dm")

        member = SimpleNamespace(
            id=333,
            top_role=2,
            send=AsyncMock(side_effect=dm_member),
        )
        moderator = Mock(spec=discord.Member)
        moderator.id = 88
        moderator.top_role = 3
        moderator.guild_permissions = SimpleNamespace(
            administrator=False,
            moderate_members=True,
        )
        guild = SimpleNamespace(
            owner_id=999,
            me=SimpleNamespace(top_role=5),
            get_member=lambda _user_id: member,
            ban=AsyncMock(side_effect=ban_member),
        )
        interaction = SimpleNamespace(
            user=moderator,
            guild=guild,
            client=SimpleNamespace(user=SimpleNamespace(id=42)),
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
            message=SimpleNamespace(
                embeds=[discord.Embed(title="Review")],
                edit=AsyncMock(),
            ),
        )
        self.chatbot._post_review_log = AsyncMock()
        view = HumanReviewView(self.chatbot, 0, 333, 7300)

        await HumanReviewView.ban_1day(view, interaction, view.ban_1day)

        self.assertEqual(order, ["ban", "dm"])
        self.assertEqual(self.bot_store.get_review_status(0, 333, 7300)["status"], "resolved")
        self.assertEqual(len(self.bot_store.pending_unbans()), 1)

    async def test_violations_handles_a_member_without_history_privately(self):
        interaction = SimpleNamespace(
            user=SimpleNamespace(
                id=88,
                guild_permissions=SimpleNamespace(administrator=False, moderate_members=True),
            ),
            guild=SimpleNamespace(id=1, owner_id=99, name="Test Server"),
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        member = SimpleNamespace(
            id=901,
            display_name="No History",
            timed_out_until=None,
            __str__=lambda self: "NoHistory",
        )
        moderation = Moderation(self.bot)

        with patch("cogs.moderation.load_warns", return_value={}):
            await moderation.violations.callback(moderation, interaction, member)

        interaction.followup.send.assert_awaited_once()
        embed = interaction.followup.send.await_args.kwargs["embed"]
        fields = {field.name: field.value for field in embed.fields}
        self.assertIn("Recorded:** 0", fields["Violation Summary"])
        self.assertIn("Pending review:** No", fields["Current Status"])
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

    async def test_violations_distinguishes_cleared_history_and_shows_actions(self):
        user_id = 902
        self.bot_store.record_violation(
            1,
            user_id,
            8001,
            ["spam"],
            "First reason",
            "warning #1",
            original_content="original excerpt",
            message_deleted=True,
        )
        self.bot_store.record_violation(
            1,
            user_id,
            8002,
            ["spam"],
            "Second reason",
            "30 min timeout",
            timeout_minutes=30,
            original_content="second excerpt",
            message_deleted=False,
        )
        self.bot_store.record_manual_warning(1, user_id, 77, "Manual warning")
        interaction = SimpleNamespace(
            user=SimpleNamespace(
                id=88,
                guild_permissions=SimpleNamespace(administrator=False, moderate_members=True),
            ),
            guild=SimpleNamespace(id=1, owner_id=99, name="Test Server"),
        )
        member = SimpleNamespace(
            id=user_id,
            display_name="Recorded Member",
            timed_out_until=None,
            __str__=lambda self: "RecordedMember",
        )
        moderation = Moderation(self.bot)

        with patch("cogs.moderation.load_warns", return_value={}):
            active_pages = moderation._build_violations_pages(interaction, member, self.bot_store)
            self.assertIn("Recorded:** 2", active_pages[0].fields[1].value)
            self.assertIn("Active:** 2", active_pages[0].fields[1].value)
            self.assertIn("Currently active:** 2", active_pages[0].fields[2].value)

            self.bot_store.reset_active_moderation(1, user_id, 88, ["Manual warning"], "Moderator")
            self.bot_store.record_timeout_action(1, user_id, 88, "Timeout reason", 45)
            self.bot_store.record_ban_action(
                1,
                user_id,
                88,
                "Ban reason",
                duration_seconds=86400,
                moderator_name="Moderator",
            )
            self.bot_store.record_review_decision(
                1, user_id, 8001, "Dismiss Case", 88, "Moderator", "Dismissal recorded"
            )
            pages = moderation._build_violations_pages(interaction, member, self.bot_store)

        summary = {field.name: field.value for field in pages[0].fields}
        self.assertIn("Recorded:** 2", summary["Violation Summary"])
        self.assertIn("Active:** 0", summary["Violation Summary"])
        self.assertIn("Historical warnings:** 2", summary["Warning Summary"])
        self.assertIn("Currently active:** 0", summary["Warning Summary"])
        details = [
            field
            for page in pages[1:]
            for field in page.fields
        ]
        detail_text = "\n".join(f"{field.name}\n{field.value}" for field in details)
        self.assertIn("Cleared on", detail_text)
        self.assertIn("original excerpt", detail_text)
        self.assertIn("Original message deleted:** Yes", detail_text)
        self.assertIn("45 minute(s)", detail_text)
        self.assertIn("Ban reason", detail_text)
        self.assertIn("Dismiss Case", detail_text)

    async def test_violations_denies_unauthorized_record_access(self):
        interaction = SimpleNamespace(
            user=SimpleNamespace(
                id=88,
                guild_permissions=SimpleNamespace(administrator=False, moderate_members=False),
            ),
            guild=SimpleNamespace(id=1, owner_id=99, name="Test Server"),
            response=SimpleNamespace(send_message=AsyncMock()),
        )
        member = SimpleNamespace(id=903, display_name="Private", timed_out_until=None)

        await Moderation(self.bot).violations.callback(Moderation(self.bot), interaction, member)

        interaction.response.send_message.assert_awaited_once()
        self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])

    async def test_violations_keeps_special_user_report_ephemeral(self):
        self.bot_store.record_violation(
            1,
            SPECIAL_ID,
            8501,
            ["abusive_language"],
            "Recorded violation reason",
            "special user upset mode",
            original_content="relevant flagged message",
            is_special_user=True,
        )
        interaction = SimpleNamespace(
            user=SimpleNamespace(
                id=88,
                guild_permissions=SimpleNamespace(administrator=False, moderate_members=True),
            ),
            guild=SimpleNamespace(id=1, owner_id=99, name="Test Server"),
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        member = SimpleNamespace(
            id=SPECIAL_ID,
            display_name="Special Member",
            timed_out_until=None,
            __str__=lambda self: "SpecialMember",
        )

        with patch("cogs.moderation.load_warns", return_value={}):
            await Moderation(self.bot).violations.callback(Moderation(self.bot), interaction, member)

        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])
        self.review_channel.send.assert_not_awaited()
        self.log_channel.send.assert_not_awaited()

    async def test_purge_deletes_requested_messages_without_changing_moderation_history(self):
        self.ai.respond = AsyncMock()
        self.bot_store.record_violation(1, 333, 7990, ["harassment"], "reason", "warning #1")
        channel = SimpleNamespace(purge=AsyncMock(return_value=[object(), object()]))
        interaction = SimpleNamespace(
            response=SimpleNamespace(defer=AsyncMock()),
            channel=channel,
            client=self.bot,
            user=FakeUser(id=88),
        )
        moderation = Moderation(self.bot)

        await moderation.purge.callback(moderation, interaction, 25)

        channel.purge.assert_awaited_once_with(limit=25)
        self.ai.respond.assert_awaited_once()
        history = self.bot_store.get_history(1, 333)
        self.assertEqual(len(history["history"]), 1)
        self.assertEqual(history["active_violation_count"], 1)

    async def test_first_and_second_warnings_send_distinct_member_dms(self):
        first = make_message("blorpword", message_id=7001)
        await self.chatbot.on_message(first)
        first_text = first.author.send.await_args.args[0]
        self.assertIn("FIRST WARNING", first_text)
        self.assertIn("deleted", first_text)

        second = make_message("blorpword", message_id=7002)
        await self.chatbot.on_message(second)
        second_text = second.author.send.await_args.args[0]
        self.assertIn("SECOND WARNING", second_text)
        self.assertIn("timeouts", second_text.lower())

    async def test_concurrent_violations_use_distinct_escalation_stages(self):
        first = make_message("blorpword", message_id=7005)
        second = make_message("blorpword", message_id=7006)
        delete_entered = asyncio.Event()
        allow_delete = asyncio.Event()

        async def hold_first_delete():
            delete_entered.set()
            await allow_delete.wait()

        first.delete.side_effect = hold_first_delete
        first_task = asyncio.create_task(self.chatbot.on_message(first))
        await delete_entered.wait()
        second_task = asyncio.create_task(self.chatbot.on_message(second))
        await asyncio.sleep(0)
        allow_delete.set()
        await asyncio.gather(first_task, second_task)

        self.assertIn("FIRST WARNING", first.author.send.await_args.args[0])
        self.assertIn("SECOND WARNING", second.author.send.await_args.args[0])
        record = self.bot_store.get_history(0, 111)
        self.assertEqual(record["active_violation_count"], 2)
        self.assertEqual(len(record["history"]), 2)

    async def test_reprocessing_the_same_message_does_not_repeat_moderation(self):
        message = make_message("blorpword", message_id=7007)

        await self.chatbot.on_message(message)
        await self.chatbot.on_message(message)

        message.delete.assert_awaited_once()
        message.author.send.assert_awaited_once()
        record = self.bot_store.get_history(0, 111)
        self.assertEqual(record["active_violation_count"], 1)
        self.assertEqual(len(record["history"]), 1)

    async def test_third_timeout_dm_names_violation_and_duration(self):
        for index in range(1, 3):
            await self.chatbot.on_message(
                make_message("blorpword", message_id=7100 + index)
            )
        third = make_message("blorpword", message_id=7103)
        await self.chatbot.on_message(third)
        text = third.author.send.await_args.args[0]
        self.assertIn("third violation", text.lower())
        self.assertIn("5-minute timeout", text)

    async def test_fourth_and_fifth_violations_use_configured_timeout_durations(self):
        messages = []
        for index in range(1, 6):
            message = make_message("blorpword", message_id=7150 + index)
            messages.append(message)
            await self.chatbot.on_message(message)

        self.assertEqual(messages[0].author.timeout.await_count, 0)
        self.assertEqual(messages[1].author.timeout.await_count, 0)
        self.assertEqual(messages[2].author.timeout.await_args.args[0], timedelta(minutes=5))
        self.assertEqual(messages[3].author.timeout.await_args.args[0], timedelta(minutes=15))
        self.assertEqual(messages[4].author.timeout.await_args.args[0], timedelta(minutes=30))

    async def test_sixth_violation_posts_embed_review_without_member_report_dm(self):
        for index in range(1, 7):
            await self.chatbot.on_message(
                make_message("blorpword", message_id=7200 + index)
            )
        review_calls = [
            call for call in self.review_channel.send.await_args_list
            if "embed" in call.kwargs
        ]
        self.assertTrue(review_calls)
        embed = review_calls[-1].kwargs["embed"]
        self.assertIn("Review Required", embed.title)
        self.assertIn("Human review", embed.description)
        self.assertIn("Latest Original Message", [field.name for field in embed.fields])

    async def test_blocked_phrase_is_deleted_timed_out_and_never_answered(self):
        message = make_message("you b l o r p w o r d")
        await self.chatbot.on_message(message)

        self.assert_silent_punishment(message, ai_calls=0)
        self.log_channel.send.assert_awaited_once()
        notice = self.log_channel.send.await_args.args[0]
        self.assertNotIn("blorp", notice.lower())
        self.assertNotIn("<@", notice)  # the offender is not pinged

    async def test_ai_flagged_message_is_also_silent_even_if_model_wrote_a_reply(self):
        self.ai.generate_structured.return_value = Result(
            flagged=True, reason="harassment", reply="hey!!"
        )
        message = make_message("something rude")
        await self.chatbot.on_message(message)

        self.assert_silent_punishment(message, ai_calls=1)
        self.log_channel.send.assert_awaited_once()

    async def test_inappropriate_content_category_cannot_bypass_moderation_flag(self):
        self.ai.generate_structured.return_value = Result(
            flagged=False,
            reason="harassment",
            reply="",
            interaction_type="inappropriate_content",
        )
        message = make_message("something rude")
        await self.chatbot.on_message(message)

        self.assert_silent_punishment(message, ai_calls=1)
        self.log_channel.send.assert_awaited_once()

    async def test_flagged_edit_is_punished_silently(self):
        before = make_message("hello")
        after = make_message("blorpword now")
        await self.chatbot.on_message_edit(before, after)
        self.assert_silent_punishment(after)

    async def test_no_log_channel_means_nothing_is_posted_publicly(self):
        self.bot.get_channel = lambda cid: None
        message = make_message("blorpword")
        await self.chatbot.on_message(message)
        message.delete.assert_awaited_once()
        message.channel.send.assert_not_awaited()
        message.reply.assert_not_awaited()

    async def test_staff_members_are_exempt(self):
        message = make_message("blorpword", staff=True, in_chat=False)
        await self.chatbot.on_message(message)
        message.delete.assert_not_awaited()
        message.author.timeout.assert_not_awaited()
        message.channel.send.assert_not_awaited()
        self.ai.generate_structured.assert_not_awaited()

    async def test_clean_message_still_gets_a_normal_reply(self):
        message = make_message("hello there")
        await self.chatbot.on_message(message)
        message.reply.assert_awaited_once()
        self.assertEqual(message.reply.await_args.args[0], "hey there")
        message.delete.assert_not_awaited()
        message.author.timeout.assert_not_awaited()

    async def test_clearviolations_resets_progression_and_retains_moderation_audit(self):
        for index in range(1, 6):
            await self.chatbot.on_message(
                make_message("blorpword", user_id=333, message_id=7300 + index)
            )
        self.bot_store.record_violation(0, 334, 7309, ["harassment"], "other user", "warning #1")
        before_reset = self.bot_store.get_history(0, 333)
        self.assertEqual(before_reset["active_violation_count"], 5)
        self.assertEqual(before_reset["active_warning_count"], 2)
        self.assertEqual(len(before_reset["history"]), 5)
        self.ai.respond = AsyncMock()
        moderator = FakeUser(id=88, mention="<@88>")
        member = FakeUser(id=333, mention="<@333>", display_name="Recorded Member", timed_out_until=None)
        interaction = SimpleNamespace(
            guild=SimpleNamespace(id=0),
            user=moderator,
            client=self.bot,
            response=SimpleNamespace(defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        moderation = Moderation(self.bot)
        with patch.dict(os.environ, {"LOG_CHANNEL_ID": str(LOG)}), patch(
            "cogs.moderation.load_warns", return_value={"0:333": ["legacy manual warning"]}
        ), patch("cogs.moderation.save_warns") as save_warns:
            await moderation.clearviolations.callback(moderation, interaction, member)
        save_warns.assert_called_once()

        reset_record = self.bot_store.get_history(0, 333)
        self.assertEqual(reset_record["active_violation_count"], 0)
        self.assertEqual(len(reset_record["history"]), 5)
        self.assertEqual(len(reset_record["timeout_history"]), 3)
        self.assertEqual(reset_record["active_warning_count"], 0)
        self.assertEqual(reset_record["warning_reset_history"][0]["active_warnings_cleared"], 3)
        self.assertEqual(reset_record["warning_reset_history"][0]["moderator_id"], "88")
        self.assertEqual(self.bot_store.get_history(0, 334)["active_violation_count"], 1)
        self.assertIn("Active warning count:** 0", interaction.followup.send.await_args.args[0])
        self.assertIn("Active violation count:** 0", interaction.followup.send.await_args.args[0])

        report_interaction = SimpleNamespace(
            user=FakeUser(
                id=88,
                guild_permissions=SimpleNamespace(administrator=False, moderate_members=False),
            ),
            guild=SimpleNamespace(id=0, owner_id=88, name="Test Server"),
            response=SimpleNamespace(defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        with patch(
            "cogs.moderation.load_warns",
            return_value={"0:333": ["legacy manual warning"]},
        ):
            await moderation.violations.callback(moderation, report_interaction, member)
        report_fields = {
            field.name: field.value
            for field in report_interaction.followup.send.await_args.kwargs["embed"].fields
        }
        self.assertIn("Recorded:** 5", report_fields["Violation Summary"])
        self.assertIn("Active:** 0", report_fields["Violation Summary"])
        self.assertIn("Historical warnings:** 3", report_fields["Warning Summary"])
        self.assertIn("Currently active:** 0", report_fields["Warning Summary"])

        restarted_store = ProgressiveModerationStore(
            self.bot_store.path,
            clock=lambda: self.clock[0],
        )
        restarted_record = restarted_store.get_history(0, 333)
        self.assertEqual(restarted_record["active_violation_count"], 0)
        self.assertEqual(restarted_record["active_warning_count"], 0)
        self.assertEqual(len(restarted_record["history"]), 5)
        self.assertEqual(len(restarted_record["warning_history"]), 3)
        self.bot.moderation_store = restarted_store
        self.chatbot.violation_store = restarted_store
        self.bot_store = restarted_store

        next_message = make_message("blorpword", user_id=333, message_id=7306)
        await self.chatbot.on_message(next_message)
        self.assertIn("FIRST WARNING", next_message.author.send.await_args.args[0])
        next_message.author.timeout.assert_not_awaited()
        self.assertEqual(self.bot_store.get_history(0, 333)["active_violation_count"], 1)
        final_store = ProgressiveModerationStore(
            self.bot_store.path,
            clock=lambda: self.clock[0],
        )
        final_record = final_store.get_history(0, 333)
        self.assertEqual(final_record["active_violation_count"], 1)
        self.assertEqual(final_record["active_warning_count"], 1)
        self.assertEqual(len(final_record["history"]), 6)
        self.assertEqual(len(final_record["warning_history"]), 4)

    async def test_clearviolations_does_not_claim_success_when_store_cannot_persist(self):
        self.bot_store.record_violation(0, 333, 7401, ["harassment"], "reason", "warning #1")
        self.bot_store.flush = Mock(return_value=False)
        interaction = SimpleNamespace(
            guild=SimpleNamespace(id=0),
            user=FakeUser(id=88, mention="<@88>"),
            response=SimpleNamespace(defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        member = FakeUser(id=333, mention="<@333>")
        moderation = Moderation(self.bot)

        with patch("cogs.moderation.load_warns", return_value={}), patch(
            "cogs.moderation.save_warns"
        ) as save_warns:
            await moderation.clearviolations.callback(moderation, interaction, member)

        self.assertIn("could not be saved", interaction.followup.send.await_args.args[0])
        self.assertEqual(self.bot_store.get_history(0, 333)["active_violation_count"], 1)
        self.assertEqual(len(self.bot_store.get_history(0, 333)["warning_reset_history"]), 0)
        save_warns.assert_not_called()

    async def test_clearviolations_special_member_bypasses_role_order_but_requires_moderator(self):
        for index in range(2):
            self.bot_store.record_violation(
                0,
                SPECIAL_ID,
                7450 + index,
                ["harassment"],
                "special-user violation",
                "special user upset mode",
                is_special_user=True,
            )
        self.bot_store.record_violation(
            0, 334, 7459, ["harassment"], "other member", "warning #1"
        )
        member = Mock(spec=discord.Member)
        member.id = SPECIAL_ID
        member.mention = f"<@{SPECIAL_ID}>"
        member.top_role = 10
        member.display_name = "SPECIAL"
        member.__str__ = Mock(return_value="SPECIAL")
        moderator = Mock(spec=discord.Member)
        moderator.id = 88
        moderator.top_role = 2
        moderator.guild_permissions = SimpleNamespace(
            administrator=False,
            moderate_members=True,
        )
        guild = SimpleNamespace(
            id=0,
            owner_id=999,
            name="Test Server",
            me=SimpleNamespace(top_role=1),
        )
        interaction = SimpleNamespace(
            guild=guild,
            user=moderator,
            client=SimpleNamespace(user=SimpleNamespace(id=42)),
            response=SimpleNamespace(defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        moderation = Moderation(self.bot)
        with patch.dict(os.environ, {"LOG_CHANNEL_ID": str(LOG)}), patch(
            "cogs.moderation.load_warns", return_value={}
        ), patch("cogs.moderation.save_warns") as save_warns:
            await moderation.clearviolations.callback(moderation, interaction, member)
        save_warns.assert_called_once()

        special_record = self.bot_store.get_history(0, SPECIAL_ID)
        self.assertEqual(special_record["active_violation_count"], 0)
        self.assertEqual(len(special_record["history"]), 2)
        self.assertEqual(self.bot_store.get_history(0, 334)["active_violation_count"], 1)
        self.assertIn("Active violation count:** 0", interaction.followup.send.await_args.args[0])

        command = next(
            command for command in Moderation.__cog_app_commands__
            if command.name == "clearviolations"
        )
        unauthorized = SimpleNamespace(
            permissions=discord.Permissions.none(),
            app_permissions=discord.Permissions(moderate_members=True),
            user=SimpleNamespace(id=89),
        )
        with self.assertRaises(discord.app_commands.MissingPermissions):
            await command.checks[0](unauthorized)

    async def test_review_requests_use_only_the_configured_channel(self):
        normal_log = SimpleNamespace(send=AsyncMock())
        review_log = SimpleNamespace(send=AsyncMock())
        self.bot.get_channel = lambda channel_id: {
            LOG: normal_log,
            987654: review_log,
        }.get(channel_id)
        with patch.dict(
            os.environ,
            {
                "LOG_CHANNEL_ID": str(LOG),
                "MODERATION_REVIEW_CHANNEL_ID": "987654",
            },
        ):
            chatbot = Chatbot(self.bot)
            chatbot.chat_channel = CHAT
            chatbot.blocked_phrases = ["blorpword"]
            for index in range(1, 7):
                await chatbot.on_message(
                    make_message("blorpword", user_id=444, message_id=7400 + index)
                )
        self.assertEqual(review_log.send.await_count, 1)
        self.assertEqual(normal_log.send.await_count, 6)
        self.assertIn("embed", review_log.send.await_args.kwargs)
        self.assertNotIn(
            "embed",
            normal_log.send.await_args.kwargs,
        )

    async def test_missing_review_channel_never_falls_back_to_moderation_logs(self):
        self.chatbot.review_channel = 0
        for index in range(1, 7):
            await self.chatbot.on_message(
                make_message("blorpword", user_id=445, message_id=7500 + index)
            )
        self.assertFalse(
            any("embed" in call.kwargs for call in self.log_channel.send.await_args_list)
        )
        self.assertFalse(self.review_channel.send.await_args_list)

    async def test_review_channel_cannot_be_the_normal_log_channel(self):
        with patch.dict(
            os.environ,
            {
                "LOG_CHANNEL_ID": str(LOG),
                "MODERATION_REVIEW_CHANNEL_ID": str(LOG),
            },
        ):
            chatbot = Chatbot(self.bot)
            chatbot.chat_channel = CHAT
            chatbot.blocked_phrases = ["blorpword"]
            for index in range(1, 7):
                await chatbot.on_message(
                    make_message("blorpword", user_id=446, message_id=7600 + index)
                )
        self.assertFalse(self.log_channel.send.await_args_list)


class SpecialUserTests(FlowCase):
    async def test_special_user_moderation_is_not_skipped_for_staff_permissions(self):
        message = make_message(
            "blorpword",
            user_id=SPECIAL_ID,
            staff=True,
            in_chat=False,
            message_id=7949,
        )
        await self.chatbot.on_message(message)
        message.delete.assert_awaited_once()
        message.author.send.assert_awaited_once()
        self.assertTrue(self.memory.is_upset(SPECIAL_ID))
        record = self.bot_store.get_history(0, SPECIAL_ID)
        self.assertEqual(len(record["history"]), 1)

    async def test_special_user_gets_personal_moderation_dm_with_count(self):
        message = make_message("blorpword", user_id=SPECIAL_ID, message_id=7999)
        await self.chatbot.on_message(message)
        self.assertTrue(message.author.send.await_count >= 1)
        text = message.author.send.await_args.args[0]
        self.assertIn("Violation Number: 1st", text)
        self.assertIn("UPSET_MODE Activated", text)
        self.assertIn("No automatic timeout", text)

    async def test_special_user_violations_never_automatically_request_further_review(self):
        last_message = None
        for index in range(1, 6):
            last_message = make_message("blorpword", user_id=SPECIAL_ID, message_id=7950 + index)
            await self.chatbot.on_message(last_message)
        self.review_channel.send.assert_not_awaited()
        self.assertIsNone(last_message.author.send.await_args.kwargs.get("embed"))
        record = self.bot_store.get_history(0, SPECIAL_ID)
        self.assertEqual(record.get("special_review_requests", []), [])

    async def test_explicit_further_review_is_dm_only_and_records_executed_action(self):
        target = FakeUser(
            id=111,
            display_name="Sam",
            timeout=AsyncMock(),
            send=AsyncMock(),
        )
        special_dm = SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(id=8801)))
        special_user = SimpleNamespace(id=SPECIAL_ID, create_dm=AsyncMock(return_value=special_dm))
        guild = SimpleNamespace(
            name="Test Server",
            get_member=lambda user_id: target if user_id == target.id else None,
            fetch_member=AsyncMock(return_value=target),
        )
        requester = FakeUser(id=222, send=AsyncMock())
        self.bot.get_user = lambda user_id: special_user if user_id == SPECIAL_ID else requester
        self.bot.fetch_user = AsyncMock()
        self.bot.get_guild = lambda _guild_id: guild
        self.bot.fetch_guild = AsyncMock()
        self.bot_store.record_violation(
            55,
            target.id,
            9901,
            ["harassment"],
            "Recorded reason",
            "warning #1",
            original_content="relevant excerpt",
        )

        delivered = await self.chatbot.request_special_person_review(
            55,
            target.id,
            9901,
            requester,
            "Moderator requested a private recommendation.",
        )
        self.assertTrue(delivered)
        special_dm.send.assert_awaited_once()
        private_embed = special_dm.send.await_args.kwargs.get("embed")
        self.assertIsNotNone(private_embed)
        self.assertIn(
            "Current Moderation Status",
            {field.name for field in private_embed.fields},
        )
        self.assertIn("Why Further Review Was Requested", {field.name for field in private_embed.fields})
        self.review_channel.send.assert_not_awaited()
        view = special_dm.send.await_args.kwargs["view"]
        self.assertTrue(view.is_persistent())
        self.assertEqual(
            {item.label for item in view.children},
            {"Last Warning", "24 hrs Timeout", "Ban for 1 Day", "Dismiss Case", "Different Action"},
        )

        response_message = SimpleNamespace(
            embeds=[special_dm.send.await_args.kwargs["embed"]],
            edit=AsyncMock(),
        )
        interaction = SimpleNamespace(
            user=FakeUser(id=SPECIAL_ID),
            message=response_message,
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        await view.apply_action(interaction, "Last Warning")

        case = self.bot_store.get_review_status(55, target.id, 9901)
        self.assertEqual(case["status"], "resolved")
        self.assertEqual(case["special_person_review"]["decision"], "Last Warning")
        self.assertEqual(case["special_person_review"]["actual_action"], "Final warning issued")
        self.assertEqual(self.bot_store.get_history(55, target.id)["active_warning_count"], 2)
        target.timeout.assert_not_awaited()
        target.send.assert_awaited_once()
        requester.send.assert_awaited_once()

    async def test_special_user_gets_an_upset_reply_not_a_timeout(self):
        message = make_message("blorpword", user_id=SPECIAL_ID)
        await self.chatbot.on_message(message)

        message.delete.assert_awaited_once()
        message.author.timeout.assert_not_awaited()
        message.reply.assert_not_awaited()
        message.channel.send.assert_awaited_once()
        sent = message.channel.send.await_args.args[0]
        self.assertIn(f"<@{SPECIAL_ID}>", sent)
        self.assertIn("upset", sent)
        self.assertIs(self.ai.generate_response.await_args.kwargs.get("upset"), True)
        self.assertTrue(self.memory.is_upset(SPECIAL_ID))
        self.assertNotIn("blorp", sent.lower())

    async def test_repeat_offence_while_upset_extends_it_but_does_not_nag(self):
        for index in range(2):
            message = make_message("blorpword", user_id=SPECIAL_ID, message_id=8000 + index)
            await self.chatbot.on_message(message)
            message.delete.assert_awaited_once()
        self.assertEqual(self.ai.generate_response.await_count, 1)

    async def test_policy_both_never_times_out_for_minor_special_violations(self):
        with patch.dict(FLAGGED_MESSAGE_POLICY, {"special_user_response": "both"}):
            for index, content in enumerate(("blorpword", "blorpword", "blorpword"), start=1):
                message = make_message(content, user_id=SPECIAL_ID, message_id=9000 + index)
                await self.chatbot.on_message(message)
        message.author.timeout.assert_not_awaited()

    async def test_policy_timeout_never_times_out_special_user_for_minor_violation(self):
        with patch.dict(FLAGGED_MESSAGE_POLICY, {"special_user_response": "timeout"}):
            for index, content in enumerate(("blorpword", "blorpword", "blorpword"), start=1):
                message = make_message(content, user_id=SPECIAL_ID, message_id=9100 + index)
                await self.chatbot.on_message(message)
        message.author.timeout.assert_not_awaited()

    async def test_upset_prompt_replaces_crush_dynamic_until_forgiven_or_expired(self):
        await self.chatbot.on_message(make_message("blorpword", user_id=SPECIAL_ID))

        await self.chatbot.on_message(make_message("hello?", user_id=SPECIAL_ID))
        system = self.ai.generate_structured.await_args.args[2]
        self.assertIn("UPSET", system)
        self.assertNotIn("SPECIAL USER RELATIONSHIP DYNAMIC", system)

        # sincere apology -> forgiven
        self.ai.generate_structured.return_value = ok("fine. don't do it again.", forgiven=True)
        await self.chatbot.on_message(make_message("sorry, I was wrong", user_id=SPECIAL_ID))
        self.assertFalse(self.memory.is_upset(SPECIAL_ID))
        await self.chatbot.on_message(make_message("thanks", user_id=SPECIAL_ID))
        system = self.ai.generate_structured.await_args.args[2]
        self.assertIn("SPECIAL USER RELATIONSHIP DYNAMIC", system)

    async def test_accepted_reconciliation_resets_active_state_and_preserves_history(self):
        for index in range(2):
            await self.chatbot.on_message(
                make_message(
                    "blorpword",
                    user_id=SPECIAL_ID,
                    message_id=9200 + index,
                )
            )
        self.bot_store.record_manual_warning(0, SPECIAL_ID, 88, "first warning", "Moderator")
        self.bot_store.record_manual_warning(0, SPECIAL_ID, 88, "second warning", "Moderator")
        warnings_path = Path(self.tmp.name) / "warnings.json"
        warnings_path.write_text(
            json.dumps(
                {
                    f"0:{SPECIAL_ID}": ["legacy warning"],
                    "0:555": ["unrelated member warning"],
                }
            ),
            encoding="utf-8",
        )
        before = self.bot_store.get_history(0, SPECIAL_ID)
        self.assertEqual(before["active_violation_count"], 2)
        self.assertEqual(before["active_warning_count"], 2)

        self.ai.generate_structured.return_value = ok("I hear you.", forgiven=False)
        with patch("cogs.chatbot.WARN_FILE", warnings_path):
            await self.chatbot.on_message(
                make_message("sorry, I was wrong", user_id=SPECIAL_ID, message_id=9202)
            )
        self.assertTrue(self.memory.is_upset(SPECIAL_ID))
        self.assertEqual(self.bot_store.get_history(0, SPECIAL_ID)["active_violation_count"], 2)
        self.assertEqual(self.bot_store.get_history(0, SPECIAL_ID)["active_warning_count"], 2)

        self.ai.generate_structured.return_value = ok("Apology accepted.", forgiven=True)
        with patch("cogs.chatbot.WARN_FILE", warnings_path), patch(
            "cogs.moderation.WARN_FILE", warnings_path
        ):
            await self.chatbot.on_message(
                make_message("I promise not to do it again", user_id=SPECIAL_ID, message_id=9203)
            )

            reconciled = self.bot_store.get_history(0, SPECIAL_ID)
            self.assertFalse(self.memory.is_upset(SPECIAL_ID))
            self.assertEqual(reconciled["active_violation_count"], 0)
            self.assertEqual(reconciled["active_warning_count"], 0)
            self.assertEqual(len(reconciled["history"]), 2)
            self.assertEqual(len(reconciled["warning_history"]), 3)
            self.assertEqual(len(reconciled["warning_reset_history"]), 1)
            self.assertEqual(
                json.loads(warnings_path.read_text(encoding="utf-8"))["0:555"],
                ["unrelated member warning"],
            )

            moderation = Moderation(self.bot)
            report_interaction = SimpleNamespace(
                user=FakeUser(id=88),
                guild=SimpleNamespace(id=0, owner_id=88, name="Test Server"),
                response=SimpleNamespace(defer=AsyncMock()),
                followup=SimpleNamespace(send=AsyncMock()),
            )
            member = FakeUser(
                id=SPECIAL_ID,
                display_name="SPECIAL",
                timed_out_until=None,
            )
            await moderation.violations.callback(moderation, report_interaction, member)
            fields = {
                field.name: field.value
                for field in report_interaction.followup.send.await_args.kwargs["embed"].fields
            }
            self.assertIn("Recorded:** 2", fields["Violation Summary"])
            self.assertIn("Active:** 0", fields["Violation Summary"])
            self.assertIn("Historical warnings:** 3", fields["Warning Summary"])
            self.assertIn("Currently active:** 0", fields["Warning Summary"])

        restarted_store = ProgressiveModerationStore(
            self.bot_store.path,
            clock=lambda: self.clock[0],
        )
        self.assertEqual(restarted_store.get_history(0, SPECIAL_ID)["active_violation_count"], 0)
        self.assertEqual(restarted_store.get_history(0, SPECIAL_ID)["active_warning_count"], 0)
        self.bot.moderation_store = restarted_store
        self.chatbot.violation_store = restarted_store
        self.bot_store = restarted_store

        await self.chatbot.on_message(
            make_message("blorpword", user_id=SPECIAL_ID, message_id=9204)
        )
        after_new_violation = self.bot_store.get_history(0, SPECIAL_ID)
        self.assertEqual(after_new_violation["active_violation_count"], 1)
        self.assertEqual(len(after_new_violation["history"]), 3)

    async def test_special_apology_without_accepted_reconciliation_does_not_reset_counts(self):
        await self.chatbot.on_message(
            make_message("blorpword", user_id=SPECIAL_ID, message_id=9210)
        )
        self.ai.generate_structured.return_value = ok("Not yet.", forgiven=False)

        await self.chatbot.on_message(
            make_message("sorry", user_id=SPECIAL_ID, message_id=9211)
        )

        record = self.bot_store.get_history(0, SPECIAL_ID)
        self.assertTrue(self.memory.is_upset(SPECIAL_ID))
        self.assertEqual(record["active_violation_count"], 1)
        self.assertEqual(record["active_warning_count"], 0)
        self.assertEqual(record["warning_reset_history"], [])

    async def test_upset_expires_by_itself(self):
        await self.chatbot.on_message(make_message("blorpword", user_id=SPECIAL_ID))
        self.clock[0] += 31 * 60
        await self.chatbot.on_message(make_message("hi", user_id=SPECIAL_ID))
        self.assertIn(
            "SPECIAL USER RELATIONSHIP DYNAMIC", self.ai.generate_structured.await_args.args[2]
        )

    async def test_forgiven_from_a_regular_user_is_ignored(self):
        self.ai.generate_structured.return_value = ok("hi", forgiven=True)
        await self.chatbot.on_message(make_message("sorry", user_id=222))
        self.assertFalse(self.memory.is_upset(222))


class SpecialDMCleanupTests(FlowCase):
    async def test_cleanup_confirms_and_deletes_only_bot_authored_messages(self):
        bot_message = SimpleNamespace(
            id=1,
            author=SimpleNamespace(id=42),
            delete=AsyncMock(),
        )
        special_message = SimpleNamespace(
            id=2,
            author=SimpleNamespace(id=SPECIAL_ID),
            delete=AsyncMock(),
        )
        other_bot_message = SimpleNamespace(
            id=3,
            author=SimpleNamespace(id=43),
            delete=AsyncMock(),
        )

        async def history(limit=None):
            for message in (bot_message, special_message, other_bot_message):
                yield message

        dm_channel = SimpleNamespace(history=history)
        special_user = SimpleNamespace(create_dm=AsyncMock(return_value=dm_channel))
        self.bot.user = SimpleNamespace(id=42)
        self.bot.get_user = lambda _user_id: special_user
        self.bot.is_owner = AsyncMock(return_value=False)
        self.log_channel.send.reset_mock()
        moderation = Moderation(self.bot)
        requester = FakeUser(
            id=88,
            guild_permissions=SimpleNamespace(administrator=True),
        )
        interaction = SimpleNamespace(
            user=requester,
            response=SimpleNamespace(defer=AsyncMock()),
            edit_original_response=AsyncMock(),
        )
        with patch.dict(os.environ, {"LOG_CHANNEL_ID": str(LOG)}):
            await moderation.clearspecialdm.callback(moderation, interaction)
            view = interaction.edit_original_response.await_args.kwargs["view"]
            await view.confirm.callback(interaction)

        bot_message.delete.assert_awaited_once()
        special_message.delete.assert_not_awaited()
        other_bot_message.delete.assert_not_awaited()
        self.assertIn("successfully deleted 1", interaction.edit_original_response.await_args.kwargs["content"])

    async def test_unauthorized_user_cannot_start_dm_cleanup(self):
        self.bot.is_owner = AsyncMock(return_value=False)
        self.bot.fetch_user = AsyncMock()
        moderation = Moderation(self.bot)
        requester = FakeUser(
            id=88,
            guild_permissions=SimpleNamespace(administrator=False),
        )
        interaction = SimpleNamespace(
            user=requester,
            response=SimpleNamespace(send_message=AsyncMock()),
        )

        await moderation.clearspecialdm.callback(moderation, interaction)

        interaction.response.send_message.assert_awaited_once()
        self.bot.fetch_user.assert_not_awaited()


class MemoryFlowTests(FlowCase):
    async def chat(self, text, user_id=111):
        message = make_message(text, user_id=user_id)
        await self.chatbot.on_message(message)
        await asyncio.gather(*self.chatbot._background_tasks)
        return message

    async def test_conversation_is_summarised_and_prompt_stays_small(self):
        for i in range(8):
            self.ai.generate_structured.return_value = ok(f"reply{i}")
            await self.chat(f"message{i}")

        self.ai.summarize_memory.assert_awaited_once()
        args = self.ai.summarize_memory.await_args.args
        self.assertEqual(args[0], "")
        self.assertEqual(len(args[1]), 2)  # 8 buffered - 6 kept raw
        self.assertEqual(self.memory.context_for(111).count("- User:"), 6)

        await self.chat("what do you remember?")
        prompt = self.ai.generate_structured.await_args.args[0]
        self.assertIn("Likes tea.", prompt)
        self.assertIn("message7", prompt)
        self.assertNotIn("message0", prompt.split("MEMORY ABOUT THIS USER")[1])
        self.assertIn("Sam", prompt)

    async def test_memory_is_kept_per_user(self):
        await self.chat("I love chess", user_id=1)
        await self.chat("hello", user_id=2)
        prompt = self.ai.generate_structured.await_args.args[0]
        self.assertNotIn("MEMORY ABOUT THIS USER", prompt)  # user 2 has no memory of their own
        self.assertNotIn("chess", prompt)
        self.assertNotIn("I love chess", "\n".join(self.chatbot.history[(CHAT, 2)]))
        self.assertIn("chess", self.memory.context_for(1))
        self.assertNotIn("chess", self.memory.context_for(2))

    async def test_playful_teasing_is_not_counted_as_a_romantic_advance(self):
        self.ai.generate_structured.return_value = ok(
            "Nice try 😌", interaction_type="playful_teasing"
        )
        await self.chat("I don't have a crush on you")

        self.assertEqual(self.chatbot._recent_romantic_attempts(111), 0)

    async def test_special_user_summary_is_marked_for_relationship_context(self):
        self.ai.generate_structured.return_value = ok()
        for i in range(8):
            await self.chat(f"message{i}", user_id=SPECIAL_ID)
        await asyncio.gather(*self.chatbot._background_tasks)

        self.ai.summarize_memory.assert_awaited_once()
        self.assertTrue(self.ai.summarize_memory.await_args.kwargs["special_user"])

    async def test_fallback_replies_are_not_stored(self):
        self.ai.generate_structured.return_value = None
        message = await self.chat("hello")
        self.assertIn(message.reply.await_args.args[0], FALLBACK_RESPONSES)
        self.assertEqual(self.memory.context_for(111), "")

        self.ai.generate_structured.return_value = ok("   ")
        message = await self.chat("hello again")
        self.assertIn(message.reply.await_args.args[0], FALLBACK_RESPONSES)
        self.assertEqual(self.memory.context_for(111), "")

    async def test_failed_summary_keeps_turns_and_never_crashes(self):
        self.ai.summarize_memory.return_value = None
        for i in range(10):
            await self.chat(f"m{i}")
        self.assertIn("m9", self.memory.context_for(111))
        self.assertEqual(self.memory._users["111"]["summary"], "")

    async def test_messages_not_addressed_to_the_bot_are_moderated_but_not_remembered(self):
        message = make_message("random chatter", in_chat=False)
        await self.chatbot.on_message(message)
        message.reply.assert_not_awaited()
        self.assertEqual(self.memory.context_for(111), "")


if __name__ == "__main__":
    unittest.main()
