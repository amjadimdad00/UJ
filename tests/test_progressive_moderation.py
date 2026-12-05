import json
import sys
import tempfile
import unittest
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.progressive_moderation import ProgressiveModerationStore


class ProgressiveModerationStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = [1_000_000.0]
        self.store = ProgressiveModerationStore(
            Path(self.tmp.name) / "violations.json",
            minor_decay_days=30,
            serious_decay_days=0,
            clock=lambda: self.clock[0],
        )

    def test_record_is_persistent_and_duplicate_message_is_not_recorded_twice(self):
        record = self.store.record_violation(
            10, 20, 300, ["harassment"], "harassment", "warning #1"
        )
        self.assertEqual(record["active_violation_count"], 1)
        self.assertFalse(self.store.was_processed(10, 20, 299))
        self.assertTrue(self.store.was_processed(10, 20, 300))

        reloaded = ProgressiveModerationStore(
            Path(self.tmp.name) / "violations.json",
            minor_decay_days=30,
            serious_decay_days=0,
            clock=lambda: self.clock[0],
        )
        record = reloaded.record_violation(
            10, 20, 300, ["harassment"], "harassment", "warning #1"
        )
        self.assertEqual(len(record["history"]), 1)
        self.assertEqual(reloaded.get_history(10, 20)["categories"]["harassment"], 1)

    def test_minor_violation_decays_but_serious_violation_does_not(self):
        self.store.record_violation(10, 20, 301, ["harassment"], "rude", "warning #1")
        self.store.record_violation(
            10, 20, 302, ["threats"], "threat", "30 min protective timeout",
            serious=True,
            timeout_minutes=30,
        )
        self.clock[0] += 31 * 86400
        record = self.store.get_history(10, 20)
        self.assertEqual(record["active_violation_count"], 1)
        self.assertEqual(record["categories"]["harassment"], 1)
        self.assertEqual(record["timeout_history"][0]["minutes"], 30)

    def test_corrupt_store_is_not_crashed_and_is_backed_up(self):
        path = Path(self.tmp.name) / "violations.json"
        path.write_text("{bad json", encoding="utf-8")
        store = ProgressiveModerationStore(path)
        self.assertEqual(store.get_history(10, 20)["history"], [])
        self.assertTrue(path.with_suffix(".corrupt").exists())

    def test_review_report_is_sent_only_once_and_decision_is_persisted(self):
        self.store.record_violation(10, 20, 400, ["harassment"], "rude", "human review")
        self.assertTrue(self.store.mark_review_sent(10, 20, 400))
        self.assertFalse(self.store.mark_review_sent(10, 20, 400))
        self.store.record_review_decision(10, 20, 400, "Approve Warning", 99, "Moderator")
        record = self.store.get_history(10, 20)
        self.assertEqual(record["review_decisions"][0]["decision"], "Approve Warning")

    def test_moderator_review_action_claim_prevents_duplicate_actions_after_restart(self):
        self.store.record_violation(10, 20, 401, ["harassment"], "rude", "human review")
        self.store.mark_review_sent(10, 20, 401, 9001, 9002)

        self.assertTrue(
            self.store.claim_review_action(10, 20, 401, "Ban for 1 Day", 99, "Moderator")
        )
        self.assertFalse(
            self.store.claim_review_action(10, 20, 401, "Ban for 1 Day", 100, "Second Moderator")
        )

        reloaded = ProgressiveModerationStore(
            Path(self.tmp.name) / "violations.json",
            minor_decay_days=30,
            serious_decay_days=0,
            clock=lambda: self.clock[0],
        )
        case = reloaded.get_review_status(10, 20, 401)
        self.assertEqual(case["status"], "processing")
        self.assertFalse(
            reloaded.claim_review_action(10, 20, 401, "Ban for 1 Day", 100, "Second Moderator")
        )
        self.assertTrue(reloaded.release_review_action(10, 20, 401, "Discord rejected the ban"))
        self.assertTrue(
            reloaded.claim_review_action(10, 20, 401, "Ban for 1 Day", 100, "Second Moderator")
        )
        self.assertTrue(
            reloaded.record_review_decision(10, 20, 401, "Ban for 1 Day", 100, "Second Moderator")
        )
        self.assertEqual(reloaded.get_review_status(10, 20, 401)["status"], "resolved")

    def test_warning_reset_clears_active_escalation_but_keeps_audit_history(self):
        self.store.record_violation(10, 20, 501, ["abusive_language"], "rude", "warning #1")
        self.store.record_violation(
            10,
            20,
            502,
            ["abusive_language"],
            "rude",
            "5 min timeout",
            timeout_minutes=5,
        )

        reset = self.store.reset_active_moderation(10, 20, 99, ["manual warning"])
        self.assertEqual(reset["active_violations_cleared"], 2)
        self.assertEqual(reset["active_warnings_cleared"], 2)

        after_reset = self.store.get_history(10, 20)
        self.assertEqual(after_reset["active_violation_count"], 0)
        self.assertEqual(after_reset["active_warning_count"], 0)
        self.assertEqual(len(after_reset["history"]), 2)
        self.assertEqual(len(after_reset["warning_history"]), 2)
        self.assertEqual(after_reset["warning_history"][1]["action"], "legacy warning")
        self.assertEqual(len(after_reset["timeout_history"]), 1)
        self.assertEqual(after_reset["warning_reset_history"][0]["moderator_id"], "99")
        self.assertEqual(after_reset["warning_reset_history"][0]["warnings_cleared"], ["manual warning"])

        next_violation = self.store.record_violation(
            10, 20, 503, ["abusive_language"], "rude", "warning #1"
        )
        self.assertEqual(next_violation["active_violation_count"], 1)
        self.assertEqual(len(next_violation["history"]), 3)

    def test_manual_warning_count_is_tracked_and_reset_without_erasing_its_audit(self):
        self.store.record_manual_warning(10, 20, 99, "Manual warning reason")
        before = self.store.get_history(10, 20)
        self.assertEqual(before["active_warning_count"], 1)

        self.store.reset_active_moderation(10, 20, 99)
        after = self.store.get_history(10, 20)
        self.assertEqual(after["active_warning_count"], 0)
        self.assertEqual(after["warning_history"][0]["reason"], "Manual warning reason")

    def test_reset_preserves_unmatched_legacy_warning_even_if_counts_match(self):
        self.store.record_manual_warning(10, 20, 99, "Tracked warning")

        reset = self.store.reset_active_moderation(
            10,
            20,
            99,
            ["Different legacy warning"],
        )

        record = self.store.get_history(10, 20)
        self.assertEqual(reset["active_warnings_cleared"], 2)
        self.assertEqual(record["active_warning_count"], 0)
        self.assertEqual(
            [warning["reason"] for warning in record["warning_history"]],
            ["Tracked warning", "Different legacy warning"],
        )

    def test_untracked_legacy_warnings_remain_in_historical_warning_records_after_reset(self):
        reset = self.store.reset_active_moderation(
            10,
            20,
            99,
            ["Old warning one", "Old warning two"],
        )

        record = self.store.get_history(10, 20)
        self.assertEqual(reset["active_warnings_cleared"], 2)
        self.assertEqual(record["active_warning_count"], 0)
        self.assertEqual(len(record["warning_history"]), 2)
        self.assertEqual(
            [warning["reason"] for warning in record["warning_history"]],
            ["Old warning one", "Old warning two"],
        )
        self.assertEqual(
            [warning["action"] for warning in record["warning_history"]],
            ["legacy warning", "legacy warning"],
        )

    def test_review_status_and_persistent_scheduled_unban_are_recorded(self):
        scheduled = self.store.schedule_unban(
            10,
            20,
            99,
            "Human review ban",
            self.clock[0] + 86400,
            400,
        )
        self.store.record_review_decision(
            10, 20, 400, "Ban for 1 Day", 99, "Moderator", "Ban confirmed"
        )
        self.assertEqual(
            self.store.get_review_status(10, 20, 400)["decision"],
            "Ban for 1 Day",
        )
        self.assertEqual(len(self.store.pending_unbans()), 1)
        self.store.mark_unban_complete(10, 20, scheduled["scheduled_epoch"], True)

        reloaded = ProgressiveModerationStore(
            Path(self.tmp.name) / "violations.json",
            minor_decay_days=30,
            serious_decay_days=0,
            clock=lambda: self.clock[0],
        )
        record = reloaded.get_history(10, 20)
        self.assertEqual(record["scheduled_bans"][0]["status"], "completed")

    def test_unban_schedule_is_not_reported_when_persistence_fails(self):
        self.store.flush = lambda: False

        scheduled = self.store.schedule_unban(10, 20, 99, "Temporary ban", 1_086_400, 400)

        self.assertIsNone(scheduled)
        self.assertEqual(self.store.pending_unbans(), [])

    def test_special_person_review_request_records_a_completed_moderation_action(self):
        self.store.record_violation(
            10, 20, 401, ["harassment"], "case reason", "human review",
            original_content="relevant excerpt",
        )
        self.store.record_special_review_request(
            10, 20, 401, "request-1", 99, "Moderator", "Please review", 987
        )
        pending = self.store.pending_special_review_requests()
        self.assertEqual(pending[0]["request_id"], "request-1")
        self.store.add_special_review_notes(
            10, 20, 401, "request-1", 30, "Special reviewer", "Initial private note"
        )

        result = self.store.record_special_review_decision(
            10,
            20,
            401,
            "request-1",
            "Request Different Action",
            30,
            "Special reviewer",
            "Suggest a warning",
        )
        self.assertEqual(result["status"], "review submitted")
        self.assertEqual(
            result["review"]["notes"],
            "Initial private note\nSuggest a warning",
        )
        self.assertEqual(
            self.store.get_review_status(10, 20, 401)["status"],
            "resolved",
        )
        self.assertEqual(self.store.pending_special_review_requests(), [])
        self.assertEqual(self.store.get_history(10, 20)["last_moderation_action"], "human review")

    def test_special_review_action_claim_prevents_duplicates_and_persists_instruction(self):
        self.store.record_violation(10, 20, 402, ["spam"], "repeated spam", "human review")
        self.store.record_special_review_request(
            10, 20, 402, "request-2", 99, "Moderator", "Please review", 988
        )
        claimed = self.store.claim_special_review_action(
            10, 20, 402, "request-2", "Different Action: Timeout", "timeout 45m"
        )
        self.assertIsNotNone(claimed)
        self.assertIsNone(
            self.store.claim_special_review_action(
                10, 20, 402, "request-2", "Different Action: Timeout", "timeout 45m"
            )
        )
        self.assertEqual(len(self.store.active_special_review_requests()), 1)

        result = self.store.record_special_review_decision(
            10,
            20,
            402,
            "request-2",
            "Different Action: Timeout",
            30,
            "Special reviewer",
            actual_action="Timeout for 45 minutes (Discord confirmed)",
            original_instruction="timeout 45m",
        )
        self.assertEqual(result["review"]["original_instruction"], "timeout 45m")
        self.assertEqual(result["review"]["actual_action"], "Timeout for 45 minutes (Discord confirmed)")
        self.assertEqual(self.store.get_review_status(10, 20, 402)["status"], "resolved")
        self.assertEqual(self.store.active_special_review_requests(), [])


if __name__ == "__main__":
    unittest.main()