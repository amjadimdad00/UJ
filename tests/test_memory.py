import json
import sys
import tempfile
import unittest
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.memory import MemoryStore


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "memory.json"
        self.clock = Clock()

    def make(self, **kwargs):
        return MemoryStore(self.path, clock=self.clock, **kwargs)

    def test_unknown_user_has_empty_context(self):
        self.assertEqual(self.make().context_for(1), "")

    def test_summary_is_due_after_threshold_and_keeps_recent_turns_raw(self):
        memory = self.make(recent_turns=3, summarize_after_turns=5)
        due = [memory.add_turn(1, f"msg{i}", f"reply{i}") for i in range(5)]
        self.assertEqual(due, [False, False, False, False, True])

        summary, old = memory.turns_to_summarize(1)
        self.assertEqual(summary, "")
        self.assertEqual(len(old), 2)
        self.assertIn("msg0", old[0])
        memory.apply_summary(1, "Likes tea.", consumed=len(old))

        context = memory.context_for(1)
        self.assertIn("Likes tea.", context)
        self.assertNotIn("msg1", context)
        for i in (2, 3, 4):
            self.assertIn(f"msg{i}", context)

    def test_summary_and_turns_are_truncated(self):
        memory = self.make(summary_max_chars=50, turn_max_chars=20)
        memory.add_turn(1, "x" * 500, "y" * 500)
        memory.apply_summary(1, "z" * 500, consumed=0)
        record = json.loads(self._flushed(memory))["users"]["1"]
        self.assertLessEqual(len(record["summary"]), 50)
        self.assertLessEqual(len(record["buffer"][0]["u"]), 20)
        self.assertLessEqual(len(record["buffer"][0]["b"]), 20)

    def _flushed(self, memory):
        memory.flush(force=True)
        return self.path.read_text(encoding="utf-8")

    def test_storage_stays_small_even_if_summarising_never_succeeds(self):
        memory = self.make(max_buffered_turns=16, turn_max_chars=200, summary_max_chars=500)
        for i in range(1000):
            memory.add_turn(1, "a" * 5000, "b" * 5000)
        memory.flush(force=True)
        self.assertLess(self.path.stat().st_size, 9000)
        self.assertLessEqual(len(json.loads(self.path.read_text())["users"]["1"]["buffer"]), 16)

    def test_persistence_roundtrip_and_no_temp_file_left(self):
        memory = self.make()
        memory.add_turn(7, "hello", "hey")
        memory.apply_summary(7, "Name is Sam.", consumed=0)
        memory.set_upset(7, 30)
        memory.flush(force=True)

        again = self.make()
        self.assertIn("Name is Sam.", again.context_for(7))
        self.assertIn("hello", again.context_for(7))
        self.assertTrue(again.is_upset(7))
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["memory.json"])

    def test_corrupt_file_does_not_crash_and_is_kept_aside(self):
        self.path.write_text("{not json", encoding="utf-8")
        memory = self.make()
        self.assertEqual(memory.context_for(1), "")
        self.assertTrue(self.path.with_suffix(".corrupt").exists())
        memory.add_turn(1, "hi", "hey")
        memory.flush(force=True)
        self.assertIn("hi", self.make().context_for(1))

    def test_invalid_upset_activation_timestamp_does_not_break_startup_or_clear_upset(self):
        self.path.write_text(
            json.dumps(
                {
                    "users": {
                        "1": {
                            "summary": "",
                            "buffer": [],
                            "upset_until": self.clock.now + 1800,
                            "upset_activated_at": "invalid",
                            "updated": self.clock.now,
                        }
                    }
                }
            ),
            encoding="utf-8",
        )

        memory = self.make()

        self.assertTrue(memory.is_upset(1))
        self.assertEqual(memory._record(1)["upset_activated_at"], 0.0)

    def test_writes_are_debounced(self):
        memory = self.make(flush_interval_seconds=30)
        memory.add_turn(1, "one", "r")
        self.assertEqual(len(json.loads(self.path.read_text())["users"]["1"]["buffer"]), 1)
        memory.add_turn(1, "two", "r")
        self.assertEqual(len(json.loads(self.path.read_text())["users"]["1"]["buffer"]), 1)
        self.clock.advance(31)
        memory.add_turn(1, "three", "r")
        self.assertEqual(len(json.loads(self.path.read_text())["users"]["1"]["buffer"]), 3)

    def test_upset_expires_and_can_be_cleared(self):
        memory = self.make()
        self.assertTrue(memory.set_upset(1, 30))
        self.assertFalse(memory.set_upset(1, 30))  # already upset
        self.assertTrue(memory.is_upset(1))
        self.clock.advance(29 * 60)
        self.assertTrue(memory.is_upset(1))
        self.clock.advance(2 * 60)
        self.assertFalse(memory.is_upset(1))
        memory.set_upset(1, 30)
        memory.clear_upset(1)
        self.assertFalse(memory.is_upset(1))

    def test_forget_erases_memory_but_cannot_be_used_to_escape_upset(self):
        memory = self.make()
        memory.add_turn(1, "secret", "ok")
        memory.apply_summary(1, "Knows a secret.", consumed=0)
        self.assertTrue(memory.forget(1))
        self.assertEqual(memory.context_for(1), "")
        self.assertFalse(memory.forget(1))

        memory.add_turn(2, "secret", "ok")
        memory.set_upset(2, 30)
        self.assertTrue(memory.forget(2))
        self.assertEqual(memory.context_for(2), "")
        self.assertTrue(memory.is_upset(2))

    def test_inactive_users_are_pruned_and_user_count_is_capped(self):
        memory = self.make(inactive_days=10, max_users=3)
        memory.add_turn(1, "old", "r")
        self.clock.advance(11 * 86400)
        for user_id in (2, 3, 4, 5):
            self.clock.advance(1)
            memory.add_turn(user_id, "new", "r")
        memory.flush(force=True)
        users = json.loads(self.path.read_text())["users"]
        self.assertNotIn("1", users)
        self.assertEqual(len(users), 3)
        self.assertNotIn("2", users)  # oldest of the rest dropped


if __name__ == "__main__":
    unittest.main()
