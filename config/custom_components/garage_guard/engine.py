"""Deterministic garage policy. No HA, network, notifications, or door I/O.

All effects are returned to the adapter; mutated durable state must be saved
before effects execute. Arrival rearming is deliberately NOT durable.
"""
from dataclasses import dataclass
from uuid import uuid4


@dataclass
class Timing:
    arrival: int = 180
    away: int = 300
    lockout: int = 600
    alert: int = 1800
    warning: int = 6300
    close: int = 7200
    grace: int = 900
    close_result: int = 90


@dataclass
class Signals:
    cover: str = "unavailable"
    obstruction: str = "unavailable"
    motor: str = "unavailable"
    person: str = "unavailable"
    phone: str = "unavailable"
    phone_valid: bool = False
    vehicle: bool = False
    auto_open: bool = False
    auto_close: bool = False
    notifications: bool = False
    commands: bool = False
    unattended: bool = False
    dry_run: bool = True


def away(state):
    return state not in ("home", "unknown", "unavailable", "", None)


@dataclass
class Arrival:
    away_since: float | None = None
    pending_until: float | None = None
    person_confirmed: bool = False


class Engine:
    def __init__(self, doors, saved=None, timing=None):
        self.doors = doors
        self.timing = timing or Timing()
        self.state = (saved or {}).get("doors", {})
        self.arrivals = {d: Arrival() for d in doors}
        self.last_auto_close = {d: False for d in doors}
        self.last_notifications = {d: False for d in doors}
        self.last_permission = {d: False for d in doors}
        for d in doors:
            self.state.setdefault(d, {"cycle": None, "lockout_until": 0})
            cycle = self.state[d].get("cycle")
            if cycle:
                # Retain timer/cancellation, but never infer continuity offline.
                cycle["hold"] = "HA restarted during open cycle"
                cycle["action_nonce"] = None
                cycle["warning_at"] = None
                cycle["deadline"] = None

    def durable(self):
        return {"doors": self.state}

    def phone_event(self, door, old, new, valid, now, signals):
        attempt = self.arrivals[door]
        if not valid or new in ("unknown", "unavailable"):
            attempt.away_since = None
            attempt.pending_until = None
            return
        if away(new):
            attempt.pending_until = None
            if not away(old) or attempt.away_since is None:
                attempt.away_since = now
            return
        if new != "home" or old == "home":
            return
        qualified = (
            away(old) and attempt.away_since is not None
            and now - attempt.away_since >= self.timing.away
            and now >= self.state[door].get("lockout_until", 0)
        )
        # A home arrival consumes qualification even if disabled/no vehicle.
        attempt.away_since = None
        if qualified:
            self.state[door]["lockout_until"] = now + self.timing.lockout
            if signals.auto_open:
                attempt.pending_until = now + self.timing.arrival
                attempt.person_confirmed = signals.person == "home"

    def cover_event(self, door, old, new, now):
        record = self.state[door]
        cycle = record.get("cycle")
        if new == "closed":
            record["cycle"] = None
            return [{"kind": "clear", "door": door}] if cycle else []
        if new in ("unknown", "unavailable"):
            if cycle:
                cycle["hold"] = "Cover state lost; continuity unverified"
                cycle["action_nonce"] = None
                cycle["deadline"] = None
            return []
        if new == "open" and not cycle:
            # A fully-open transition must follow observed motion/closed state.
            trusted = old in ("opening", "closing", "closed", "partial")
            record["cycle"] = {
                "id": uuid4().hex, "start": now if trusted else None,
                "cancelled": False, "alerted": False, "warning_at": None,
                "deadline": None, "action_nonce": None, "attempted": False,
                "attempt_at": None, "result_notified": False,
                "hold": None if trusted else "No trustworthy open timestamp",
            }
        return []

    @staticmethod
    def safe_close(s):
        return s.cover == "open" and s.obstruction == "off" and s.motor == "off"

    def tick(self, door, s, now):
        effects = []
        arrival = self.arrivals[door]
        if not s.phone_valid:
            arrival.away_since = None
        if arrival.pending_until is not None:
            # person is derived from phone and may update one event later.
            # Permit at most 15s initial propagation, never a person departure.
            if s.person == "home":
                arrival.person_confirmed = True
            person_lost = (s.person != "home" and (arrival.person_confirmed
                           or s.person in ("unknown", "unavailable")
                           or now > arrival.pending_until - self.timing.arrival + 15))
            if (not s.auto_open or person_lost or s.phone != "home"
                    or not s.phone_valid or now > arrival.pending_until):
                arrival.pending_until = None
            elif s.vehicle and s.person == "home":
                # Consume BEFORE the effect, even if door/helper prevents it.
                arrival.pending_until = None
                if s.cover == "closed" and s.motor == "off":
                    effects.append({"kind": "open", "door": door})
        cycle = self.state[door].get("cycle")
        enabled_changed = s.auto_close != self.last_auto_close[door]
        notify_changed = s.notifications != self.last_notifications[door]
        self.last_auto_close[door] = s.auto_close
        self.last_notifications[door] = s.notifications
        if not cycle:
            return effects
        permission = s.commands and s.unattended and not s.dry_run
        permission_changed = permission != self.last_permission[door]
        self.last_permission[door] = permission
        if enabled_changed or notify_changed or permission_changed:
            cycle["warning_at"] = cycle["deadline"] = cycle["action_nonce"] = None
            effects.append({"kind": "clear", "door": door})
        if cycle["attempted"]:
            if (not cycle["result_notified"] and cycle["attempt_at"] is not None
                    and now - cycle["attempt_at"] >= self.timing.close_result):
                cycle["result_notified"] = True
                effects.append({"kind": "failure", "door": door,
                                "message": "Closing did not reach confirmed closed. Manual intervention required; no retry."})
            return effects
        start = cycle["start"]
        if start is None:
            return effects
        age = now - start
        if s.cover != "open":
            return effects
        if age >= self.timing.alert and not cycle["alerted"] and s.notifications and not s.dry_run:
            cycle["alerted"] = True
            effects.append({"kind": "alert", "door": door, "cycle": cycle["id"]})
        can_schedule = (s.auto_close and not cycle["cancelled"] and not cycle["hold"]
                        and s.notifications and permission)
        if not can_schedule:
            return effects
        if age >= self.timing.warning and cycle["warning_at"] is None:
            cycle["warning_at"] = now
            cycle["action_nonce"] = uuid4().hex
            # Late warnings and re-enabling always get a full grace period.
            cycle["deadline"] = max(start + self.timing.close, now + self.timing.grace)
            effects.append({"kind": "warning", "door": door, "cycle": cycle["id"],
                            "nonce": cycle["action_nonce"]})
        if cycle["deadline"] is not None and now >= cycle["deadline"]:
            # Only one deadline attempt, including an unsafe blocked attempt.
            cycle["attempted"] = True
            cycle["attempt_at"] = now
            cycle["action_nonce"] = None
            if self.safe_close(s):
                effects.append({"kind": "close", "door": door, "cycle": cycle["id"], "manual": False})
            else:
                cycle["result_notified"] = True
                effects.append({"kind": "failure", "door": door,
                                "message": "Automatic close blocked by safety/state checks. Manual intervention required; no retry."})
        return effects

    def action(self, door, cycle_id, nonce, action, s, now):
        if door not in self.doors:
            return []
        cycle = self.state[door].get("cycle")
        if (not cycle or cycle["id"] != cycle_id or not nonce
                or nonce != cycle["action_nonce"]):
            return []
        if action == "cancel":
            cycle["cancelled"] = True
            cycle["deadline"] = None
            # Keep nonce: the same current-cycle Close now may override cancel.
            return [{"kind": "ack", "door": door,
                     "message": "Automatic closing cancelled for this open cycle only."}]
        if action == "close" and not cycle["attempted"]:
            if not self.safe_close(s):
                return [{"kind": "ack", "door": door,
                         "message": "Close now blocked: door must be fully open, obstruction clear, motor stopped."}]
            cycle["attempted"] = True
            cycle["attempt_at"] = now
            cycle["action_nonce"] = None
            return [{"kind": "close", "door": door, "cycle": cycle_id, "manual": True}]
        return []

    def cancel_current(self, door):
        cycle = self.state[door].get("cycle")
        if cycle:
            cycle["cancelled"] = True
            cycle["deadline"] = None
        self.arrivals[door].pending_until = None
