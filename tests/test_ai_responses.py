import sys
import unittest
from time import monotonic
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from google.genai import errors

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogs.chatbot import Chatbot, Result, build_system_prompt, is_reply_to_bot
from configs.personality import FALLBACK_RESPONSES, ROMANTIC_BOUNDARIES, is_special_user
from services.ai_responses import (
    AIResponseService,
    GeneratedResponse,
    MemorySummary,
    build_personality_prompt,
)


class FakeModels:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        response = next(self.responses)
        if isinstance(response, BaseException):
            raise response
        return SimpleNamespace(parsed=response)


class AIResponseServiceTests(unittest.IsolatedAsyncioTestCase):
    def make_service(self, responses):
        with patch.dict("os.environ", {"GEMINI_API_KEY": ""}):
            service = AIResponseService()
        models = FakeModels(responses)
        service.client = SimpleNamespace(
            aio=SimpleNamespace(models=models),
        )
        return service, models

    async def test_generate_response_uses_fallback_without_api_client(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": ""}):
            service = AIResponseService()

        result = await service.generate_response(
            "The bot is online.",
            "I'm online.",
        )

        self.assertEqual(result, "I'm online.")

    async def test_client_config_is_constructible(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}):
            service = AIResponseService()
            self.assertIsNotNone(service.client)
            await service.close()

    async def test_generate_response_falls_back_when_gemini_is_unavailable(self):
        service, models = self.make_service([])
        models.generate_content = AsyncMock(side_effect=RuntimeError("offline"))

        with self.assertLogs("bot.responses", level="ERROR"):
            result = await service.generate_response(
                "A moderation action succeeded.",
                "The action succeeded.",
            )

        self.assertEqual(result, "The action succeeded.")

    async def test_generate_structured_retries_same_model_after_503(self):
        service, models = self.make_service(
            [
                errors.ServerError(503, {"error": {"message": "busy"}}),
                GeneratedResponse(text="I'm here."),
            ]
        )

        with patch("services.ai_responses.SERVER_RETRY_DELAY", 0):
            with self.assertLogs("bot.responses", level="WARNING"):
                result = await service.generate_structured(
                    "The bot is online.", GeneratedResponse, "Be friendly."
                )

        self.assertEqual(result.text, "I'm here.")
        self.assertEqual(
            [call["model"] for call in models.calls],
            ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite"],
        )

    async def test_timeout_tries_the_fallback_model(self):
        service, models = self.make_service(
            [
                TimeoutError("primary timed out"),
                GeneratedResponse(text="Fallback answered."),
            ]
        )

        with self.assertLogs("bot.responses", level="WARNING"):
            result = await service.generate_structured(
                "The bot is online.", GeneratedResponse, "Be friendly."
            )

        self.assertEqual(result.text, "Fallback answered.")
        self.assertEqual(
            [call["model"] for call in models.calls],
            ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        )

    async def test_quota_error_pauses_calls_and_never_uses_another_model(self):
        service, models = self.make_service(
            [
                errors.ClientError(
                    429,
                    {
                        "error": {
                            "code": 429,
                            "status": "RESOURCE_EXHAUSTED",
                            "details": [
                                {
                                    "@type": "type.googleapis.com/google.rpc.RetryInfo",
                                    "retryDelay": "23s",
                                }
                            ],
                        }
                    },
                ),
            ]
        )

        with self.assertLogs("bot.responses", level="WARNING"):
            first = await service.generate_structured("hi", GeneratedResponse, "x")
        second = await service.generate_structured("hi", GeneratedResponse, "x")

        self.assertIsNone(first)
        self.assertIsNone(second)
        self.assertGreater(service.paused_seconds_remaining(), 0)
        self.assertEqual([call["model"] for call in models.calls], ["gemini-3.5-flash-lite"])

    async def test_generate_response_uses_personality_and_avoids_recent_text(self):
        service, models = self.make_service(
            [
                GeneratedResponse(text="All set, handled with care."),
                GeneratedResponse(text="Done, everything is sorted."),
            ]
        )

        first = await service.generate_response(
            "A moderation action succeeded.",
            "The action succeeded.",
        )
        second = await service.generate_response(
            "A moderation action succeeded.",
            "The action succeeded.",
        )

        self.assertEqual(first, "All set, handled with care.")
        self.assertEqual(second, "Done, everything is sorted.")
        first_instruction = models.calls[0]["config"].system_instruction
        self.assertIn("chill, friendly, sweet", first_instruction)
        second_prompt = models.calls[1]["contents"]
        self.assertIn(first, second_prompt)

    async def test_recent_generated_responses_are_isolated_by_user(self):
        service, models = self.make_service(
            [
                GeneratedResponse(text="A special-user-only reply."),
                GeneratedResponse(text="A regular reply."),
            ]
        )
        await service.generate_response(
            "Special user's request.",
            "fallback",
            special_user=True,
            user_id=1418251198867181628,
        )
        await service.generate_response(
            "Regular user's request.",
            "fallback",
            user_id=987654321,
        )

        self.assertNotIn("A special-user-only reply.", models.calls[1]["contents"])

    async def test_special_user_memory_summary_keeps_friendship_context(self):
        service, models = self.make_service([MemorySummary(summary="Likes chess.")])

        summary = await service.summarize_memory(
            "",
            ["User: I like chess | UJ: cool"],
            500,
            special_user=True,
        )

        self.assertIn("UJ knows this user has a crush on her and privately has a crush on him too", summary)
        self.assertIn("Likes chess.", summary)
        self.assertIn("Preserve this durable relationship context", models.calls[0]["config"].system_instruction)

    async def test_crush_aware_dynamic_is_only_in_special_user_prompt(self):
        regular_prompt = build_personality_prompt()
        special_prompt = build_personality_prompt(special_user=True)

        self.assertIn("friendly, sibling-like friendship", regular_prompt)
        self.assertNotIn("you know they have a crush", regular_prompt)
        self.assertIn("you know he has a crush", special_prompt)
        self.assertIn("privately have a small crush on him too", special_prompt)
        self.assertIn("occasionally teases the user about his crush", special_prompt)

    async def test_special_user_detection_uses_only_the_configured_discord_id(self):
        self.assertTrue(is_special_user(1418251198867181628))
        self.assertTrue(is_special_user("1418251198867181628"))
        self.assertFalse(is_special_user("uj_fan"))
        self.assertFalse(is_special_user(123456789))
        self.assertFalse(is_special_user(None))

    async def test_message_personality_rules_cover_relationship_intents(self):
        regular_prompt = build_system_prompt()
        special_prompt = build_system_prompt(special_user=True)

        for intent in (
            "romantic_compliment",
            "romantic_advance",
            "playful_teasing",
            "emotional_support",
        ):
            self.assertIn(intent, regular_prompt)
        self.assertIn("friendship-only boundary", regular_prompt)
        self.assertIn("SPECIAL USER RELATIONSHIP DYNAMIC", special_prompt)
        self.assertIn("Avoid directly confessing her private crush", special_prompt)
        self.assertIn("Do not accept a dating relationship", special_prompt)

    async def test_response_schema_accepts_each_interaction_category(self):
        categories = (
            "normal",
            "compliment",
            "romantic_compliment",
            "romantic_advance",
            "playful_teasing",
            "emotional_support",
            "joke",
            "inappropriate_content",
        )

        for category in categories:
            with self.subTest(category=category):
                result = Result(
                    flagged=False,
                    reason="",
                    reply="A short response.",
                    interaction_type=category,
                )
                self.assertEqual(result.interaction_type, category)

    async def test_prompt_does_not_moderate_short_english_messages_for_length(self):
        prompt = build_system_prompt()

        self.assertIn("Short English messages such as greetings", prompt)
        self.assertIn("when language is uncertain, do not flag", prompt)
        self.assertNotIn("Minimum English words required", prompt)
        self.assertIn("Roman Urdu/Hinglish written in Latin script is allowed as input: True", prompt)
        self.assertIn("Always write replies in English", prompt)

    async def test_empty_model_reply_uses_fallback_instead_of_silence(self):
        chatbot = Chatbot(SimpleNamespace())
        chatbot.ask = AsyncMock(
            return_value=Result(
                flagged=False,
                reason="",
                reply="   ",
            )
        )
        message = SimpleNamespace(
            author=SimpleNamespace(id=123),
            channel=SimpleNamespace(id=456),
            content="hey",
            reply=AsyncMock(),
        )

        await chatbot._handle_message(message, wants_reply=True, staff=False)

        message.reply.assert_awaited_once()
        self.assertIn(message.reply.await_args.args[0], FALLBACK_RESPONSES)

    async def test_special_detection_works_for_replies_to_the_bot(self):
        message = SimpleNamespace(
            reference=SimpleNamespace(
                resolved=SimpleNamespace(author=SimpleNamespace(id=42))
            )
        )

        self.assertTrue(await is_reply_to_bot(message, 42))
        self.assertFalse(await is_reply_to_bot(message, 99))
        self.assertFalse(await is_reply_to_bot(SimpleNamespace(reference=None), 42))

    async def test_reply_detection_fetches_uncached_referenced_messages(self):
        message = SimpleNamespace(
            reference=SimpleNamespace(resolved=None, message_id=100),
            channel=SimpleNamespace(
                fetch_message=AsyncMock(
                    return_value=SimpleNamespace(
                        author=SimpleNamespace(id=42),
                    )
                )
            ),
        )

        self.assertTrue(await is_reply_to_bot(message, 42))
        message.channel.fetch_message.assert_awaited_once_with(100)

    async def test_non_special_romantic_advances_are_counted_per_user_and_expire(self):
        chatbot = Chatbot(SimpleNamespace())
        first_user_id = 123
        second_user_id = 456

        chatbot._record_romantic_advance(first_user_id)
        chatbot._record_romantic_advance(first_user_id)
        chatbot._record_romantic_advance(second_user_id)

        self.assertEqual(chatbot._recent_romantic_attempts(first_user_id), 2)
        self.assertEqual(chatbot._recent_romantic_attempts(second_user_id), 1)

        chatbot.romantic_attempts[first_user_id][0] = (
            monotonic() - ROMANTIC_BOUNDARIES["tracking_window_minutes"] * 60 - 1
        )
        self.assertEqual(chatbot._recent_romantic_attempts(first_user_id), 1)

    async def test_regular_user_boundary_tightens_after_a_previous_advance(self):
        chatbot = Chatbot(SimpleNamespace())
        message = SimpleNamespace(author=SimpleNamespace(id=234))

        first_context = chatbot._build_personality_context(message)
        self.assertIn(ROMANTIC_BOUNDARIES["first_response"], first_context)

        chatbot._record_romantic_advance(message.author.id)
        repeated_context = chatbot._build_personality_context(message)
        self.assertIn(ROMANTIC_BOUNDARIES["repeated_response"], repeated_context)

    async def test_special_user_unrelated_context_does_not_force_crush_dynamic(self):
        chatbot = Chatbot(SimpleNamespace())
        message = SimpleNamespace(
            author=SimpleNamespace(id=1418251198867181628)
        )

        context = chatbot._build_personality_context(message)

        self.assertIn("only when relevant", context)
        self.assertIn("keep unrelated conversation normal", context)

    async def test_respond_defers_then_sends_generated_text_and_local_facts(self):
        service, models = self.make_service(
            [GeneratedResponse(text="I'm here, ready to help.")]
        )
        interaction = SimpleNamespace(
            user=SimpleNamespace(id=123),
            response=SimpleNamespace(
                is_done=Mock(return_value=False),
                defer=AsyncMock(),
            ),
            followup=SimpleNamespace(send=AsyncMock()),
        )

        await service.respond(
            interaction,
            "A user ran /ping.",
            "I'm online.",
            facts="Latency: 42 ms",
        )

        interaction.response.defer.assert_awaited_once_with(
            ephemeral=False,
            thinking=True,
        )
        sent = interaction.followup.send.await_args
        self.assertEqual(sent.args[0], "I'm here, ready to help.\nLatency: 42 ms")
        self.assertFalse(sent.kwargs["ephemeral"])
        self.assertNotIn("Latency: 42 ms", models.calls[0]["contents"])


if __name__ == "__main__":
    unittest.main()
