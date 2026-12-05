"""Sends a few sample messages through the REAL Gemini API with the bot's real prompts, so you
can see how UJ actually sounds. Usage:  python scripts/live_check.py [--special] [--upset]"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from cogs.chatbot import Result, build_system_prompt
from services.ai_responses import AIResponseService

SAMPLES = [
    "hii",
    "kya kar rahi ho?",
    "i had a really bad day today",
    "you're so funny lol",
    "be my girlfriend",
    "tell me a joke",
]


async def run(service, messages, *, special=False, upset=False) -> list[Result | None]:
    system = build_system_prompt(special_user=special, upset=upset)
    results = []
    for text in messages:
        prompt = f"RECENT CHAT:\n\nWANTS_REPLY: yes\nNEW MESSAGE FROM Tester:\n{text}"
        result = await service.generate_structured(prompt, Result, system)
        results.append(result)
        if result is None:
            print(f"> {text}\n  (no result - check the log lines above; paused for "
                  f"{service.paused_seconds_remaining():.0f}s)\n")
        else:
            print(f"> {text}\n  UJ: {result.reply}\n  [flagged={result.flagged} type={result.interaction_type}]\n")
    return results


async def main() -> None:
    load_dotenv()
    import logging

    logging.basicConfig(level=logging.INFO)
    service = AIResponseService()
    if service.client is None:
        raise SystemExit("GEMINI_API_KEY is missing in .env")
    try:
        await run(service, SAMPLES, special="--special" in sys.argv, upset="--upset" in sys.argv)
    finally:
        await service.close()


if __name__ == "__main__":
    asyncio.run(main())
