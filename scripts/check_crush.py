"""Check crush-aware classification with the real Gemini API.

Usage: python scripts/check_crush.py
"""

import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from cogs.chatbot import Result, build_system_prompt
from services.ai_responses import AIResponseService

CASES = (
    ("ordinary conversation", "hey, what are you doing?", "normal"),
    ("playful crush denial", "i don't have a crush on you", "playful_teasing"),
    ("teasing response", "stop teasing me", "playful_teasing"),
    ("cute compliment", "you're looking cute today", "romantic_compliment"),
    ("romantic advance", "i love you, will you be my girlfriend?", "romantic_advance"),
)


async def run(service: AIResponseService) -> bool:
    system = build_system_prompt(special_user=True)
    all_passed = True
    for label, message, expected_type in CASES:
        prompt = (
            "RECENT CHAT:\n\n"
            "This is the configured special user. Use the crush-aware friendship "
            "dynamic only when relevant.\n"
            "WANTS_REPLY: yes\n"
            f"NEW MESSAGE FROM UJ's special friend:\n{message}"
        )
        result = await service.generate_structured(prompt, Result, system)
        if result is None:
            print(f"FAIL {label}: no result from Gemini")
            all_passed = False
            continue

        passed = not result.flagged and result.interaction_type == expected_type
        all_passed = all_passed and passed
        status = "PASS" if passed else "FAIL"
        print(
            f"{status} {label}: expected={expected_type}, "
            f"actual={result.interaction_type}, flagged={result.flagged}\n"
            f"  UJ: {result.reply}"
        )
    return all_passed


async def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    service = AIResponseService()
    if service.client is None:
        raise SystemExit("GEMINI_API_KEY is missing in .env")
    try:
        if not await run(service):
            raise SystemExit(1)
    finally:
        await service.close()


if __name__ == "__main__":
    asyncio.run(main())
