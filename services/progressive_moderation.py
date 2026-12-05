import json
import logging
import os
import time
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger("bot.progressive_moderation")


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProgressiveModerationStore:
    """Persistent, per-guild/per-user violation history stored as JSON."""

    def __init__(
        self,
        path: Path | str,
        *,
        minor_decay_days: int = 30,
        serious_decay_days: int = 0,
        processed_message_limit: int = 500,
        clock=time.time,
    ) -> None:
        self.path = Path(path)
        self.minor_decay_days = max(minor_decay_days, 0)
        self.serious_decay_days = max(serious_decay_days, 0)
        self.processed_message_limit = max(processed_message_limit, 1)
        self.clock = clock
        self._records: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            records = data.get("users", data)
            if not isinstance(records, dict):
                raise ValueError("users is not an object")
            self._records = {str(key): value for key, value in records.items() if isinstance(value, dict)}
        except (OSError, ValueError, json.JSONDecodeError) as error:
            backup = self.path.with_suffix(".corrupt")
            log.warning("Violation file unreadable (%s); starting empty, old file kept as %s", error, backup)
            try:
                os.replace(self.path, backup)
            except OSError:
                pass
            self._records = {}

    def flush(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({"version": 1, "users": self._records}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temporary, self.path)
        except OSError:
            log.exception("Could not save violation history")
            return False
        return True

    @staticmethod
    def key(guild_id: int | str, user_id: int | str) -> str:
        return f"{guild_id}:{user_id}"

    def _record(self, guild_id: int | str, user_id: int | str) -> dict[str, Any]:
        key = self.key(guild_id, user_id)
        record = self._records.get(key)
        if record is None:
            record = {
                "discord_user_id": str(user_id),
                "guild_id": str(guild_id),
                "is_special_user": False,
                "active_violation_count": 0,
                "active_warning_count": 0,
                "active_history_start": 0,
                "active_warning_history_start": 0,
                "categories": {},
                "history": [],
                "warning_history": [],
                "warning_reset_history": [],
                "timeout_history": [],
                "ban_history": [],
                "dm_notification_history": [],
                "reconciliation_events": [],
                "review_requests": [],
                "review_decisions": [],
                "review_cases": {},
                "special_review_requests": [],
                "scheduled_bans": [],
                "last_moderation_action": None,
                "last_violation_timestamp": None,
                "escalation_level": 0,
                "processed_message_ids": [],
            }
            self._records[key] = record
        record.setdefault("categories", {})
        record.setdefault("history", [])
        record.setdefault("warning_history", [])
        record.setdefault("warning_reset_history", [])
        record.setdefault("active_warning_history_start", 0)
        if "active_warning_count" not in record:
            start = max(int(record.get("active_history_start", 0)), 0)
            record["active_warning_count"] = sum(
                1
                for event in record["history"][start:]
                if str(event.get("action", "")).startswith("warning")
            )
        record.setdefault("timeout_history", [])
        record.setdefault("ban_history", [])
        record.setdefault("dm_notification_history", [])
        record.setdefault("reconciliation_events", [])
        record.setdefault("review_requests", [])
        record.setdefault("review_decisions", [])
        record.setdefault("review_cases", {})
        record.setdefault("special_review_requests", [])
        record.setdefault("scheduled_bans", [])
        record.setdefault("processed_message_ids", [])
        return record

    def was_processed(self, guild_id: int | str, user_id: int | str, message_id: int | str) -> bool:
        record = self._record(guild_id, user_id)
        return str(message_id) in {str(item) for item in record["processed_message_ids"]}

    def active_count(self, record: dict[str, Any]) -> int:
        now = self.clock()
        active = 0
        start = max(int(record.get("active_history_start", 0)), 0)
        for event in record["history"][start:]:
            timestamp = event.get("timestamp_epoch")
            if timestamp is None:
                try:
                    timestamp = datetime.fromisoformat(event["timestamp"]).timestamp()
                except (KeyError, TypeError, ValueError):
                    continue
            try:
                timestamp = float(timestamp)
            except (TypeError, ValueError):
                continue
            serious = bool(event.get("serious", False))
            decay_days = self.serious_decay_days if serious else self.minor_decay_days
            if decay_days == 0 and serious:
                active += 1
            elif decay_days > 0 and now - timestamp < decay_days * 86400:
                active += 1
        return active

    def record_violation(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        categories: Iterable[str],
        reason: str,
        action: str,
        *,
        serious: bool = False,
        timeout_minutes: int = 0,
        original_content: str = "",
        channel_id: int | str = 0,
        channel_name: str = "",
        is_special_user: bool = False,
        message_deleted: bool | None = None,
    ) -> dict[str, Any]:
        record = self._record(guild_id, user_id)
        record["is_special_user"] = bool(is_special_user)
        processed = str(message_id)
        if processed not in record["processed_message_ids"]:
            record["processed_message_ids"].append(processed)
            record["processed_message_ids"] = record["processed_message_ids"][-self.processed_message_limit :]

            category_list = sorted(set(str(category) for category in categories if category))
            timestamp = utc_timestamp()
            event = {
                "timestamp": timestamp,
                "timestamp_epoch": self.clock(),
                "categories": category_list,
                "reason": reason[:500],
                "action": action,
                "serious": serious,
                "message_id": processed,
                "original_content": original_content[:1000],
                "message_deleted": message_deleted,
                "channel_id": str(channel_id),
                "channel_name": channel_name[:100],
            }
            record["history"].append(event)
            for category in category_list:
                record["categories"][category] = record["categories"].get(category, 0) + 1
            record["last_violation_timestamp"] = timestamp
            if action.startswith("warning"):
                record["warning_history"].append({"timestamp": timestamp, "reason": reason[:500], "action": action})
                record["active_warning_count"] = int(record.get("active_warning_count", 0)) + 1
            if timeout_minutes > 0:
                record["timeout_history"].append(
                    {
                        "timestamp": timestamp,
                        "minutes": timeout_minutes,
                        "reason": reason[:500],
                        "moderator_id": "automod",
                        "moderator_name": "AutoMod",
                        "source": "AutoMod",
                    }
                )
            record["active_violation_count"] = self.active_count(record)
            record["last_moderation_action"] = action
            record["escalation_level"] = record["active_violation_count"]
            self.flush()
        return record

    def record_manual_warning(
        self,
        guild_id: int | str,
        user_id: int | str,
        moderator_id: int | str,
        reason: str,
        moderator_name: str = "",
    ) -> dict[str, Any]:
        record = self._record(guild_id, user_id)
        event = {
            "timestamp": utc_timestamp(),
            "reason": reason[:500],
            "action": "manual warning",
            "moderator_id": str(moderator_id),
            "moderator_name": moderator_name[:100],
        }
        record["warning_history"].append(event)
        record["active_warning_count"] = int(record.get("active_warning_count", 0)) + 1
        record["last_moderation_action"] = "manual warning"
        self.flush()
        return event

    def reset_active_moderation(
        self,
        guild_id: int | str,
        user_id: int | str,
        moderator_id: int | str,
        warning_records: Iterable[Any] = (),
        moderator_name: str = "",
    ) -> dict[str, Any]:
        record = self._record(guild_id, user_id)
        key = self.key(guild_id, user_id)
        previous_record = deepcopy(record)
        cleared_warning_records = [str(item)[:500] for item in warning_records]
        warning_start = max(int(record.get("active_warning_history_start", 0)), 0)
        tracked_warning_reasons = Counter(
            str(event.get("reason", ""))[:500]
            for event in record["warning_history"][warning_start:]
            if event.get("action") == "manual warning"
        )
        legacy_warning_records = []
        for warning_reason in cleared_warning_records:
            if tracked_warning_reasons[warning_reason]:
                tracked_warning_reasons[warning_reason] -= 1
            else:
                legacy_warning_records.append(warning_reason)
        untracked_manual_warnings = len(legacy_warning_records)
        for warning_reason in legacy_warning_records:
            record["warning_history"].append(
                {
                    "timestamp": None,
                    "reason": warning_reason,
                    "action": "legacy warning",
                    "moderator_id": None,
                    "moderator_name": "",
                }
            )
        reset = {
            "timestamp": utc_timestamp(),
            "timestamp_epoch": self.clock(),
            "moderator_id": str(moderator_id),
            "moderator_name": moderator_name[:100],
            "active_violations_cleared": self.active_count(record),
            "active_warnings_cleared": (
                int(record.get("active_warning_count", 0)) + untracked_manual_warnings
            ),
            "warnings_cleared": cleared_warning_records,
            "violation_history_start": max(int(record.get("active_history_start", 0)), 0),
            "violation_history_end": len(record["history"]),
            "warning_history_start": warning_start,
            "warning_history_end": len(record["warning_history"]),
        }
        record["warning_reset_history"].append(reset)
        record["warning_reset_history"] = record["warning_reset_history"][-self.processed_message_limit :]
        record["active_history_start"] = len(record["history"])
        record["active_warning_history_start"] = len(record["warning_history"])
        record["active_violation_count"] = 0
        record["active_warning_count"] = 0
        record["escalation_level"] = 0
        record["last_moderation_action"] = "active warnings and violations cleared"
        if not self.flush():
            self._records[key] = previous_record
            reset["persisted"] = False
            return reset
        reset["persisted"] = True
        return reset

    def record_timeout_action(
        self,
        guild_id: int | str,
        user_id: int | str,
        moderator_id: int | str,
        reason: str,
        minutes: int,
        *,
        source: str = "moderator",
        moderator_name: str = "",
    ) -> dict[str, Any]:
        record = self._record(guild_id, user_id)
        event = {
            "timestamp": utc_timestamp(),
            "minutes": int(minutes),
            "reason": reason[:500],
            "moderator_id": str(moderator_id),
            "moderator_name": moderator_name[:100],
            "source": source[:100],
        }
        record["timeout_history"].append(event)
        self.flush()
        return event

    def record_timeout_end(
        self,
        guild_id: int | str,
        user_id: int | str,
        moderator_id: int | str,
        moderator_name: str = "",
    ) -> dict[str, Any] | None:
        record = self._record(guild_id, user_id)
        event = next(
            (item for item in reversed(record["timeout_history"]) if not item.get("ended_timestamp")),
            None,
        )
        if event is None:
            return None
        event["ended_timestamp"] = utc_timestamp()
        event["ended_by"] = str(moderator_id)
        event["ended_by_name"] = moderator_name[:100]
        self.flush()
        return event

    def record_ban_action(
        self,
        guild_id: int | str,
        user_id: int | str,
        moderator_id: int | str,
        reason: str,
        *,
        duration_seconds: int | None = None,
        scheduled_unban: str | None = None,
        source: str = "moderator",
        message_id: int | str = 0,
        moderator_name: str = "",
    ) -> dict[str, Any]:
        record = self._record(guild_id, user_id)
        event = {
            "timestamp": utc_timestamp(),
            "moderator_id": str(moderator_id),
            "moderator_name": moderator_name[:100],
            "reason": reason[:500],
            "duration_seconds": duration_seconds,
            "scheduled_unban": scheduled_unban,
            "source": source[:100],
            "message_id": str(message_id) if message_id else "",
            "unbanned_timestamp": None,
            "unbanned_by": None,
        }
        record["ban_history"].append(event)
        self.flush()
        return event

    def record_unban_action(
        self,
        guild_id: int | str,
        user_id: int | str,
        moderator_id: int | str,
        moderator_name: str = "",
    ) -> dict[str, Any]:
        record = self._record(guild_id, user_id)
        event = next(
            (item for item in reversed(record["ban_history"]) if not item.get("unbanned_timestamp")),
            None,
        )
        timestamp = utc_timestamp()
        if event is not None:
            event["unbanned_timestamp"] = timestamp
            event["unbanned_by"] = str(moderator_id)
            event["unbanned_by_name"] = moderator_name[:100]
            if event.get("duration_seconds") is None:
                try:
                    started = datetime.fromisoformat(event["timestamp"]).timestamp()
                    event["duration_seconds"] = max(
                        int(datetime.fromisoformat(timestamp).timestamp() - started), 0
                    )
                except (KeyError, TypeError, ValueError):
                    pass
        else:
            event = {
                "timestamp": timestamp,
                "moderator_id": str(moderator_id),
                "reason": "Ban record was not available",
                "duration_seconds": None,
                "scheduled_unban": None,
                "source": "unban",
                "message_id": "",
                "unbanned_timestamp": timestamp,
                "unbanned_by": str(moderator_id),
                "unbanned_by_name": moderator_name[:100],
            }
            record["ban_history"].append(event)
        self.flush()
        return event

    def record_dm_notification(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        notification_type: str,
        delivered: bool,
    ) -> None:
        record = self._record(guild_id, user_id)
        record["dm_notification_history"].append(
            {
                "timestamp": utc_timestamp(),
                "message_id": str(message_id),
                "type": notification_type,
                "delivered": bool(delivered),
            }
        )
        record["dm_notification_history"] = record["dm_notification_history"][-self.processed_message_limit :]
        self.flush()

    def record_reconciliation(
        self,
        guild_id: int | str,
        user_id: int | str,
        session_id: str = "",
    ) -> None:
        record = self._record(guild_id, user_id)
        record["reconciliation_events"].append(
            {
                "timestamp": utc_timestamp(),
                "session_id": session_id,
            }
        )
        record["reconciliation_events"] = record["reconciliation_events"][-20:]
        record["last_moderation_action"] = "UPSET_MODE reconciled"
        self.flush()

    def get_history(self, guild_id: int | str, user_id: int | str) -> dict[str, Any]:
        record = self._record(guild_id, user_id)
        record["active_violation_count"] = self.active_count(record)
        return record

    def mark_review_sent(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        review_message_id: int | str = 0,
        review_channel_id: int | str = 0,
    ) -> bool:
        record = self._record(guild_id, user_id)
        sent = record.setdefault("review_requests", [])
        marker = str(message_id)
        if marker in sent:
            return False
        sent.append(marker)
        record["review_requests"] = sent[-self.processed_message_limit :]
        if review_message_id:
            record.setdefault("review_cases", {}).setdefault(marker, {}).update(
                {
                    "review_message_id": str(review_message_id),
                    "review_channel_id": str(review_channel_id),
                    "review_message_state": "present",
                }
            )
        self.flush()
        return True

    def claim_review_action(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        decision: str,
        reviewer_id: int | str,
        reviewer_name: str,
    ) -> bool:
        record = self._records.get(self.key(guild_id, user_id))
        case = record.get("review_cases", {}).get(str(message_id)) if record else None
        terminal = {"Last Warning", "24 hrs Timeout", "Ban for 1 Day", "Dismiss Case"}
        if (
            case is None
            or case.get("status") in {"resolved", "processing", "awaiting special-person review"}
            or case.get("decision") in terminal
        ):
            return False
        previous_case = deepcopy(case)
        case["status"] = "processing"
        case["action_attempt"] = {
            "decision": decision[:200],
            "reviewer_id": str(reviewer_id),
            "reviewer_name": reviewer_name[:100],
            "started_timestamp": utc_timestamp(),
            "previous_status": previous_case.get("status"),
        }
        if not self.flush():
            case.clear()
            case.update(previous_case)
            return False
        return True

    def release_review_action(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        error: str,
    ) -> bool:
        record = self._records.get(self.key(guild_id, user_id))
        case = record.get("review_cases", {}).get(str(message_id)) if record else None
        if case is None or case.get("status") != "processing":
            return False
        previous_case = deepcopy(case)
        previous_status = case.get("action_attempt", {}).get("previous_status")
        if previous_status is None:
            case.pop("status", None)
        else:
            case["status"] = previous_status
        case.pop("action_attempt", None)
        case["last_action_error"] = error[:500]
        if not self.flush():
            case.clear()
            case.update(previous_case)
            return False
        return True

    def mark_review_message_missing(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        review_message_id: int | str,
    ) -> bool:
        record = self._records.get(self.key(guild_id, user_id))
        case = record.get("review_cases", {}).get(str(message_id)) if record else None
        if case is None or str(case.get("review_message_id", "")) != str(review_message_id):
            return False
        case["review_message_state"] = "missing"
        case["review_message_missing_id"] = str(review_message_id)
        case["review_message_missing_at"] = utc_timestamp()
        case.setdefault("review_message_recreation_status", "not_started")
        return self.flush()

    def mark_review_message_invalid(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        error: str,
    ) -> bool:
        record = self._records.get(self.key(guild_id, user_id))
        case = record.get("review_cases", {}).get(str(message_id)) if record else None
        if case is None:
            return False
        case["review_message_state"] = "invalid"
        case["review_message_error"] = error[:500]
        case["review_message_error_at"] = utc_timestamp()
        return self.flush()

    def record_review_message_access_error(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        error: str,
    ) -> bool:
        record = self._records.get(self.key(guild_id, user_id))
        case = record.get("review_cases", {}).get(str(message_id)) if record else None
        if case is None:
            return False
        case["review_message_access_error"] = error[:500]
        case["review_message_access_error_at"] = utc_timestamp()
        return self.flush()

    def claim_review_message_recreation(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
    ) -> bool:
        record = self._records.get(self.key(guild_id, user_id))
        case = record.get("review_cases", {}).get(str(message_id)) if record else None
        if (
            case is None
            or case.get("status") == "resolved"
            or case.get("decision") in {"Last Warning", "24 hrs Timeout", "Ban for 1 Day", "Dismiss Case"}
            or case.get("review_message_state") != "missing"
            or case.get("review_message_recreation_status", "not_started") != "not_started"
        ):
            return False
        case["review_message_recreation_status"] = "creating"
        case["review_message_recreation_started_at"] = utc_timestamp()
        if not self.flush():
            case["review_message_recreation_status"] = "not_started"
            case.pop("review_message_recreation_started_at", None)
            return False
        return True

    def record_review_message_recreated(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        old_review_message_id: int | str,
        new_review_message_id: int | str,
        review_channel_id: int | str,
    ) -> bool:
        record = self._records.get(self.key(guild_id, user_id))
        case = record.get("review_cases", {}).get(str(message_id)) if record else None
        if (
            case is None
            or case.get("review_message_recreation_status") != "creating"
            or str(case.get("review_message_id", "")) != str(old_review_message_id)
        ):
            return False
        previous_ids = case.setdefault("previous_review_message_ids", [])
        if str(old_review_message_id) not in previous_ids:
            previous_ids.append(str(old_review_message_id))
        case.update(
            {
                "review_message_id": str(new_review_message_id),
                "review_channel_id": str(review_channel_id),
                "review_message_state": "present",
                "review_message_recreation_status": "complete",
                "review_message_recreated_at": utc_timestamp(),
            }
        )
        return self.flush()

    def fail_review_message_recreation(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        error: str,
    ) -> bool:
        record = self._records.get(self.key(guild_id, user_id))
        case = record.get("review_cases", {}).get(str(message_id)) if record else None
        if case is None or case.get("review_message_recreation_status") != "creating":
            return False
        case["review_message_recreation_status"] = "failed"
        case["review_message_recreation_error"] = error[:500]
        case["review_message_recreation_failed_at"] = utc_timestamp()
        return self.flush()

    def record_review_decision(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        decision: str,
        reviewer_id: int | str,
        reviewer_name: str,
        details: str = "",
    ) -> bool:
        record = self._record(guild_id, user_id)
        cases = record.setdefault("review_cases", {})
        marker = str(message_id)
        case = cases.setdefault(marker, {})
        previous_case = deepcopy(case)
        decisions = record.setdefault("review_decisions", [])
        previous_decision_count = len(decisions)
        decision_record = {
            "timestamp": utc_timestamp(),
            "message_id": str(message_id),
            "decision": decision,
            "reviewer_id": str(reviewer_id),
            "reviewer_name": reviewer_name[:100],
            "details": details[:500],
        }
        if decision in {"Last Warning", "24 hrs Timeout", "Ban for 1 Day", "Dismiss Case"}:
            decision_record["status"] = "resolved"
        decisions.append(decision_record)
        case.update(decision_record)
        case.pop("action_attempt", None)
        if not self.flush():
            del decisions[previous_decision_count:]
            case.clear()
            case.update(previous_case)
            if not previous_case:
                cases.pop(marker, None)
            return False
        return True

    def get_review_status(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
    ) -> dict[str, Any] | None:
        record = self._record(guild_id, user_id)
        return record.setdefault("review_cases", {}).get(str(message_id))

    def record_special_review_request(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        request_id: str,
        requester_id: int | str,
        requester_name: str,
        reason: str,
        dm_message_id: int | str,
    ) -> dict[str, Any] | None:
        record = self._record(guild_id, user_id)
        previous_requests = list(record.setdefault("special_review_requests", []))
        cases = record.setdefault("review_cases", {})
        case = cases.setdefault(str(message_id), {})
        previous_case = dict(case)
        request = {
            "guild_id": str(guild_id),
            "user_id": str(user_id),
            "request_id": request_id,
            "message_id": str(message_id),
            "requester_id": str(requester_id),
            "requester_name": requester_name[:100],
            "reason": reason[:500],
            "requested_timestamp": utc_timestamp(),
            "dm_message_id": str(dm_message_id),
            "status": "pending",
        }
        requests = record.setdefault("special_review_requests", [])
        requests.append(request)
        record["special_review_requests"] = requests[-self.processed_message_limit :]
        case.update(
            {
                "decision": "Further Review",
                "status": "awaiting special-person review",
                "special_review_request_id": request_id,
                "requested_timestamp": request["requested_timestamp"],
            }
        )
        if not self.flush():
            record["special_review_requests"] = previous_requests
            case.clear()
            case.update(previous_case)
            return None
        return request

    def mark_special_review_message_state(
        self,
        request_id: str,
        state: str,
        error: str = "",
    ) -> bool:
        for record in self._records.values():
            request = next(
                (
                    item for item in record.setdefault("special_review_requests", [])
                    if item.get("request_id") == request_id
                ),
                None,
            )
            if request is None:
                continue
            request["dm_message_state"] = state
            request["dm_message_state_at"] = utc_timestamp()
            if error:
                request["dm_message_error"] = error[:500]
            return self.flush()
        return False

    def pending_special_review_requests(self) -> list[dict[str, Any]]:
        pending = []
        for record in self._records.values():
            pending.extend(
                request
                for request in record.setdefault("special_review_requests", [])
                if request.get("status") == "pending"
            )
        return pending

    def active_special_review_requests(self) -> list[dict[str, Any]]:
        active = []
        for record in self._records.values():
            active.extend(
                request
                for request in record.setdefault("special_review_requests", [])
                if request.get("status") in {"pending", "processing"}
            )
        return active

    def claim_special_review_action(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        request_id: str,
        decision: str,
        original_instruction: str = "",
    ) -> dict[str, Any] | None:
        record = self._record(guild_id, user_id)
        request = next(
            (
                item for item in record.setdefault("special_review_requests", [])
                if item.get("request_id") == request_id
                and item.get("message_id") == str(message_id)
            ),
            None,
        )
        if request is None or request.get("status") != "pending":
            return None
        request["status"] = "processing"
        request["action_attempt"] = {
            "decision": decision[:200],
            "original_instruction": original_instruction[:200],
            "started_timestamp": utc_timestamp(),
        }
        if not self.flush():
            request["status"] = "pending"
            request.pop("action_attempt", None)
            return None
        return request

    def release_special_review_action(
        self,
        guild_id: int | str,
        user_id: int | str,
        request_id: str,
        error: str,
    ) -> bool:
        record = self._record(guild_id, user_id)
        request = next(
            (
                item for item in record.setdefault("special_review_requests", [])
                if item.get("request_id") == request_id
            ),
            None,
        )
        if request is None or request.get("status") != "processing":
            return False
        request["status"] = "pending"
        request["last_action_error"] = error[:500]
        if not self.flush():
            request["status"] = "processing"
            return False
        return True

    def review_case_messages(self) -> list[tuple[str, str, dict[str, Any]]]:
        cases = []
        for key, record in self._records.items():
            for message_id, case in record.setdefault("review_cases", {}).items():
                cases.append((key, message_id, case))
        return cases

    def record_special_review_decision(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        request_id: str,
        decision: str,
        reviewer_id: int | str,
        reviewer_name: str,
        notes: str = "",
        *,
        actual_action: str = "",
        original_instruction: str = "",
    ) -> dict[str, Any] | None:
        record = self._record(guild_id, user_id)
        request = next(
            (
                item for item in record.setdefault("special_review_requests", [])
                if item.get("request_id") == request_id
                and item.get("message_id") == str(message_id)
            ),
            None,
        )
        if request is None or request.get("status") not in {"pending", "processing"}:
            return None
        combined_notes = "\n".join(
            part for part in (request.get("notes", ""), notes.strip()) if part
        )
        review = {
            "decision": decision,
            "reviewer_id": str(reviewer_id),
            "reviewer_name": reviewer_name[:100],
            "notes": combined_notes[:1000],
            "timestamp": utc_timestamp(),
            "actual_action": actual_action[:300],
            "original_instruction": original_instruction[:200],
        }
        request["status"] = "review submitted"
        request["review"] = review
        case = record.setdefault("review_cases", {}).setdefault(str(message_id), {})
        case.update(
            {
                "decision": decision[:200],
                "status": "resolved",
                "special_person_review": review,
            }
        )
        record.setdefault("review_decisions", []).append(
            {
                "timestamp": review["timestamp"],
                "message_id": str(message_id),
                "decision": f"Special Person Review: {decision}",
                "reviewer_id": str(reviewer_id),
                "reviewer_name": reviewer_name[:100],
                "details": (actual_action or combined_notes)[:500],
                "request_id": request_id,
                "original_instruction": original_instruction[:200],
            }
        )
        if not self.flush():
            return None
        return request

    def add_special_review_notes(
        self,
        guild_id: int | str,
        user_id: int | str,
        message_id: int | str,
        request_id: str,
        reviewer_id: int | str,
        reviewer_name: str,
        notes: str,
    ) -> dict[str, Any] | None:
        record = self._record(guild_id, user_id)
        request = next(
            (
                item for item in record.setdefault("special_review_requests", [])
                if item.get("request_id") == request_id
            ),
            None,
        )
        if request is None or request.get("status") != "pending":
            return None
        note_entry = {
            "reviewer_id": str(reviewer_id),
            "reviewer_name": reviewer_name[:100],
            "notes": notes[:1000],
            "timestamp": utc_timestamp(),
        }
        request.setdefault("notes_history", []).append(note_entry)
        existing = request.get("notes", "")
        request["notes"] = "\n".join(part for part in (existing, notes.strip()) if part)[:1000]
        case = record.setdefault("review_cases", {}).setdefault(str(message_id), {})
        case["special_review_notes"] = request["notes"]
        record.setdefault("review_decisions", []).append(
            {
                "timestamp": note_entry["timestamp"],
                "message_id": str(message_id),
                "decision": "Special Person Review Notes",
                "reviewer_id": str(reviewer_id),
                "reviewer_name": reviewer_name[:100],
                "details": notes[:500],
                "request_id": request_id,
            }
        )
        self.flush()
        return request

    def schedule_unban(
        self,
        guild_id: int | str,
        user_id: int | str,
        moderator_id: int | str,
        reason: str,
        scheduled_epoch: float,
        message_id: int | str = 0,
    ) -> dict[str, Any] | None:
        record = self._record(guild_id, user_id)
        scheduled = {
            "guild_id": str(guild_id),
            "user_id": str(user_id),
            "moderator_id": str(moderator_id),
            "reason": reason[:500],
            "scheduled_epoch": float(scheduled_epoch),
            "message_id": str(message_id),
            "scheduled_timestamp": datetime.fromtimestamp(
                scheduled_epoch, tz=timezone.utc
            ).isoformat(),
            "status": "pending",
            "created_timestamp": utc_timestamp(),
        }
        previous_scheduled = list(record.setdefault("scheduled_bans", []))
        record["scheduled_bans"].append(scheduled)
        record["scheduled_bans"] = record["scheduled_bans"][-100:]
        if not self.flush():
            record["scheduled_bans"] = previous_scheduled
            return None
        return scheduled

    def pending_unbans(self) -> list[dict[str, Any]]:
        pending = []
        now = self.clock()
        for record in self._records.values():
            for scheduled in record.setdefault("scheduled_bans", []):
                if scheduled.get("status") == "pending":
                    pending.append(scheduled)
                    if float(scheduled.get("scheduled_epoch", 0)) <= now:
                        scheduled["_due"] = True
        return pending

    def mark_unban_complete(
        self,
        guild_id: int | str,
        user_id: int | str,
        scheduled_epoch: float,
        success: bool,
        error: str = "",
    ) -> None:
        record = self._record(guild_id, user_id)
        for scheduled in record.setdefault("scheduled_bans", []):
            if (
                scheduled.get("status") == "pending"
                and float(scheduled.get("scheduled_epoch", 0)) == float(scheduled_epoch)
            ):
                scheduled["status"] = "completed" if success else "failed"
                scheduled["unban_timestamp"] = utc_timestamp()
                scheduled["error"] = error[:500]
                break
        self.flush()