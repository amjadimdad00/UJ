import sys
import unittest
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogs.chatbot import build_system_prompt
from configs.personality import (
    EXAMPLE_REPLIES,
    GENERAL_USER_EXAMPLE_REPLIES,
    RESPONSE_SETTINGS,
    SPECIAL_EXAMPLE_REPLIES,
    UPSET_EXAMPLE_REPLIES,
)
from services.ai_responses import build_personality_prompt


class PersonalityPromptTests(unittest.TestCase):
    def test_no_raw_python_booleans_leak_into_the_persona(self):
        for kwargs in ({}, {"special_user": True}, {"special_user": True, "upset": True}):
            with self.subTest(kwargs=kwargs):
                prompt = build_personality_prompt(**kwargs)
                self.assertNotIn(": True", prompt)
                self.assertNotIn(": False", prompt)

    def test_persona_contains_example_replies(self):
        regular = build_personality_prompt()
        for user_text, reply in EXAMPLE_REPLIES + GENERAL_USER_EXAMPLE_REPLIES:
            self.assertIn(reply, regular)
        special = build_personality_prompt(special_user=True)
        for _, reply in GENERAL_USER_EXAMPLE_REPLIES:
            self.assertNotIn(reply, special)
        for _, reply in SPECIAL_EXAMPLE_REPLIES:
            self.assertIn(reply, special)
        for _, reply in SPECIAL_EXAMPLE_REPLIES:
            self.assertNotIn(reply, regular)
        upset = build_personality_prompt(special_user=True, upset=True)
        for _, reply in UPSET_EXAMPLE_REPLIES:
            self.assertIn(reply, upset)

    def test_every_configured_emoji_is_offered(self):
        prompt = build_personality_prompt()
        for emoji in RESPONSE_SETTINGS["emoji_list"]:
            self.assertIn(emoji, prompt)

    def test_upset_mode_replaces_the_crush_dynamic(self):
        upset = build_personality_prompt(special_user=True, upset=True)
        self.assertIn("UPSET", upset)
        self.assertNotIn("SPECIAL USER RELATIONSHIP DYNAMIC", upset)
        self.assertNotIn("you know they have a crush", upset)

    def test_special_prompt_uses_private_mutual_crush_without_forcing_a_quota(self):
        special = build_personality_prompt(special_user=True)
        self.assertIn("never force them or follow a quota", special)
        self.assertIn("indirect hints and compliments", special)
        self.assertIn("user-scoped conversation memory", special)
        self.assertIn("privately have a small crush on him too", special)
        self.assertIn("do not reveal or deny", special)

    def test_regular_users_never_see_the_crush_dynamic(self):
        regular = build_system_prompt()
        self.assertNotIn("you know he has a crush", regular)
        self.assertNotIn("private crush", regular)
        self.assertNotIn("SPECIAL USER RELATIONSHIP DYNAMIC", regular)
        self.assertNotIn("1418251198867181628", regular)
        self.assertIn("playful_teasing", regular)

    def test_special_user_configuration_is_only_in_special_prompts(self):
        special = build_system_prompt(special_user=True)
        self.assertIn("1418251198867181628", special)
        self.assertIn("SPECIAL USER RELATIONSHIP DYNAMIC", special)

    def test_special_examples_cover_teasing_and_prior_context(self):
        special = build_personality_prompt(special_user=True)
        for expected in (
            "someone's being extra nice today",
            "interesting announcement to make",
            "I'll behave... for now",
            "why, are you hoping I do?",
            "making me nervous",
            "you told me about it before",
        ):
            self.assertIn(expected, special)

    def test_flagged_messages_are_told_to_have_no_reply(self):
        self.assertIn("leave reply empty", build_system_prompt())


class LiveCheckScriptTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_check_runs_every_sample_through_the_real_prompt(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock

        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import live_check
        from cogs.chatbot import Result

        service = SimpleNamespace(
            generate_structured=AsyncMock(
                return_value=Result(flagged=False, reason="", reply="hey")
            ),
            paused_seconds_remaining=lambda: 0,
        )
        results = await live_check.run(service, ["a", "b"], special=True)
        self.assertEqual(len(results), 2)
        self.assertIn("SPECIAL USER RELATIONSHIP DYNAMIC", service.generate_structured.await_args.args[2])


if __name__ == "__main__":
    unittest.main()
