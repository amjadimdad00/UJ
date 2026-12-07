import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from configs.personality import SPECIAL_USERS
from cogs.moderation import (
    ClearMembersDMView,
    ClearSpecialDMView,
    ViolationsReportView,
    _violations_permission_check,
)


def _component_interaction(user_id: int = 123) -> SimpleNamespace:
    return SimpleNamespace(
        user=SimpleNamespace(id=user_id),
        response=SimpleNamespace(
            defer=AsyncMock(),
            edit_message=AsyncMock(),
            send_message=AsyncMock(),
        ),
        followup=SimpleNamespace(send=AsyncMock()),
        message=SimpleNamespace(delete=AsyncMock()),
        edit_original_response=AsyncMock(),
        delete_original_response=AsyncMock(),
    )


def _cleanup_cog() -> SimpleNamespace:
    return SimpleNamespace(
        bot=SimpleNamespace(user=SimpleNamespace(id=999)),
        _cleanup_authorized=AsyncMock(return_value=True),
        _post_moderation_log=AsyncMock(),
    )


class ModerationViewLifecycleTests(unittest.IsolatedAsyncioTestCase):
    def test_violations_access_allows_moderators_and_configured_special_user_only(self):
        guild = SimpleNamespace(owner_id=999)
        moderator = SimpleNamespace(
            id=123,
            guild_permissions=SimpleNamespace(administrator=False, moderate_members=True),
        )
        regular_user = SimpleNamespace(
            id=456,
            guild_permissions=SimpleNamespace(administrator=False, moderate_members=False),
        )
        special_user = SimpleNamespace(
            id=int(next(iter(SPECIAL_USERS))),
            guild_permissions=SimpleNamespace(administrator=False, moderate_members=False),
        )

        self.assertTrue(_violations_permission_check(SimpleNamespace(user=moderator, guild=guild)))
        self.assertTrue(_violations_permission_check(SimpleNamespace(user=special_user, guild=guild)))
        self.assertFalse(_violations_permission_check(SimpleNamespace(user=regular_user, guild=guild)))

    async def test_report_buttons_work_in_dm_but_reject_other_users(self):
        view = ViolationsReportView(123, [discord.Embed(title="report")])
        requester_interaction = _component_interaction(123)
        unauthorized_interaction = _component_interaction(456)

        self.assertTrue(await view.interaction_check(requester_interaction))
        self.assertFalse(await view.interaction_check(unauthorized_interaction))
        unauthorized_interaction.response.send_message.assert_awaited_once_with(
            "Only the person who requested this private report can use these controls.",
            ephemeral=True,
        )

    async def test_prefix_cleanup_cancel_deletes_confirmation(self):
        cases = (
            ClearMembersDMView(
                _cleanup_cog(),
                123,
                SimpleNamespace(members=[]),
                delete_on_finish=True,
            ),
            ClearSpecialDMView(
                _cleanup_cog(),
                123,
                456,
                [],
                delete_on_finish=True,
            ),
        )
        for view in cases:
            with self.subTest(view=type(view).__name__):
                interaction = _component_interaction()
                cancel = next(item for item in view.children if item.label == "Cancel")

                await cancel.callback(interaction)

                interaction.response.defer.assert_awaited_once()
                interaction.message.delete.assert_awaited_once()
                interaction.response.edit_message.assert_not_awaited()

    async def test_prefix_cleanup_confirm_deletes_prompt_and_expires_result(self):
        members_view = ClearMembersDMView(
            _cleanup_cog(),
            123,
            SimpleNamespace(members=[]),
            delete_on_finish=True,
        )
        special_view = ClearSpecialDMView(
            _cleanup_cog(),
            123,
            456,
            [],
            delete_on_finish=True,
        )

        for view in (members_view, special_view):
            with self.subTest(view=type(view).__name__):
                interaction = _component_interaction()
                result_message = SimpleNamespace(delete=AsyncMock())
                interaction.followup.send.return_value = result_message
                confirm = next(
                    item
                    for item in view.children
                    if item.label in {"Start DM cleanup", "Confirm deletion"}
                )

                await confirm.callback(interaction)

                interaction.message.delete.assert_awaited_once()
                interaction.delete_original_response.assert_awaited_once()
                interaction.followup.send.assert_awaited_once()
                self.assertEqual(
                    interaction.followup.send.await_args.kwargs,
                    {"ephemeral": True, "wait": True},
                )
                result_message.delete.assert_awaited_once_with(delay=15)

    async def test_prefix_violations_close_and_timeout_delete_report(self):
        view = ViolationsReportView(
            123,
            [discord.Embed(title="report")],
            delete_on_close=True,
        )
        interaction = _component_interaction()
        close = next(item for item in view.children if item.label == "Close")

        await close.callback(interaction)

        interaction.response.defer.assert_awaited_once()
        interaction.message.delete.assert_awaited_once()

        timed_out_message = SimpleNamespace(delete=AsyncMock())
        view.message = timed_out_message
        await view.on_timeout()
        timed_out_message.delete.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
