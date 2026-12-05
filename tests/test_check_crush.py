import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogs.chatbot import Result
from scripts.check_crush import CASES, run


class CrushCheckScriptTests(unittest.IsolatedAsyncioTestCase):
    async def test_check_runs_special_prompt_and_checks_each_expected_category(self):
        service = SimpleNamespace(
            generate_structured=AsyncMock(
                side_effect=[
                    Result(flagged=False, reason="", reply="hey", interaction_type=kind)
                    for _, _, kind in CASES
                ]
            )
        )

        self.assertTrue(await run(service))
        self.assertEqual(service.generate_structured.await_count, len(CASES))
        self.assertIn(
            "SPECIAL USER RELATIONSHIP DYNAMIC",
            service.generate_structured.await_args.args[2],
        )

    async def test_normal_classification_for_crush_teasing_fails_check(self):
        service = SimpleNamespace(
            generate_structured=AsyncMock(
                side_effect=[
                    Result(
                        flagged=False,
                        reason="",
                        reply="hey",
                        interaction_type="normal" if label == "playful crush denial" else kind,
                    )
                    for label, _, kind in CASES
                ]
            )
        )

        self.assertFalse(await run(service))


if __name__ == "__main__":
    unittest.main()
