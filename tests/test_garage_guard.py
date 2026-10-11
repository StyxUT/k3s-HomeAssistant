"""Non-operational policy tests. Import engine only, never connect to HA."""
import copy
import importlib.util
from pathlib import Path
import sys
import unittest

spec = importlib.util.spec_from_file_location("garage_engine", Path(__file__).parents[1] / "config/custom_components/garage_guard/engine.py")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
Engine, Signals, Timing = module.Engine, module.Signals, module.Timing
action_spec = importlib.util.spec_from_file_location("garage_actions", Path(__file__).parents[1] / "config/custom_components/garage_guard/actions.py")
actions = importlib.util.module_from_spec(action_spec)
action_spec.loader.exec_module(actions)


class GaragePolicyTests(unittest.TestCase):
    def setUp(self):
        self.e = Engine(["south", "north"])
        self.s = Signals(cover="closed", motor="off", obstruction="off", person="home",
                         phone="home", phone_valid=True, vehicle=True, auto_open=True,
                         auto_close=True, notifications=True, commands=True,
                         unattended=True, dry_run=False)

    def arrive(self, vehicle=True):
        self.s.vehicle = vehicle
        self.e.phone_event("south", "home", "not_home", True, 0, self.s)
        self.e.phone_event("south", "not_home", "home", True, 301, self.s)
        return self.e.tick("south", self.s, 301)

    def cycle(self, door="south"):
        self.e.cover_event(door, "opening", "open", 1000)
        self.s.cover = "open"
        self.e.tick(door, self.s, 1000)
        return self.e.state[door]["cycle"]

    def warning(self):
        c = self.cycle()
        self.e.tick("south", self.s, 7300)
        return c

    def test_matching_arrival_opens_once(self):
        self.assertEqual([x["kind"] for x in self.arrive()], ["open"])
        self.assertEqual(self.e.tick("south", self.s, 302), [])

    def test_wifi_alone_and_startup_never_open(self):
        self.assertEqual(self.e.tick("south", self.s, 301), [])
        self.e.phone_event("south", "unknown", "home", True, 400, self.s)
        self.assertEqual(self.e.tick("south", self.s, 401), [])

    def test_vehicle_later_within_window(self):
        self.assertEqual(self.arrive(False), [])
        self.s.vehicle = True
        self.assertEqual(self.e.tick("south", self.s, 450)[0]["kind"], "open")

    def test_person_phone_event_order(self):
        self.s.person = "not_home"
        self.assertEqual(self.arrive(), [])
        self.s.person = "home"
        self.assertEqual(self.e.tick("south", self.s, 302)[0]["kind"], "open")

    def test_no_vehicle_and_expired_window(self):
        self.arrive(False)
        self.s.vehicle = True
        self.assertEqual(self.e.tick("south", self.s, 482), [])

    def test_leaving_or_disabling_during_wait(self):
        for key, value in [("person", "not_home"), ("auto_open", False), ("phone_valid", False)]:
            self.setUp()
            self.arrive(False)
            setattr(self.s, key, value)
            self.e.tick("south", self.s, 350)
            setattr(self.s, key, "home" if key == "person" else True)
            self.s.vehicle = True
            self.assertEqual(self.e.tick("south", self.s, 400), [])

    def test_open_moving_unavailable_no_open(self):
        for state in ["open", "opening", "closing", "unknown", "unavailable"]:
            self.setUp()
            self.s.cover = state
            self.assertEqual(self.arrive(), [])

    def test_auto_open_disabled(self):
        self.s.auto_open = False
        self.assertEqual(self.arrive(), [])

    def test_jitter_and_lockout(self):
        self.arrive()
        self.e.phone_event("south", "home", "not_home", True, 302, self.s)
        self.e.phone_event("south", "not_home", "home", True, 610, self.s)
        self.assertEqual(self.e.tick("south", self.s, 610), [])

    def test_unqualified_away_and_tracker_recovery(self):
        self.e.phone_event("south", "home", "not_home", True, 0, self.s)
        self.e.phone_event("south", "not_home", "home", True, 299, self.s)
        self.assertEqual(self.e.tick("south", self.s, 300), [])
        self.e.phone_event("south", "home", "not_home", True, 500, self.s)
        self.e.phone_event("south", "not_home", "unavailable", False, 700, self.s)
        self.e.phone_event("south", "unavailable", "home", True, 1000, self.s)
        self.assertEqual(self.e.tick("south", self.s, 1000), [])

    def test_restart_discards_arrival(self):
        self.arrive(False)
        self.e = Engine(["south", "north"], copy.deepcopy(self.e.durable()))
        self.s.vehicle = True
        self.assertEqual(self.e.tick("south", self.s, 400), [])

    def test_alert_once_even_auto_close_disabled(self):
        c = self.cycle()
        self.s.auto_close = False
        self.assertEqual([x["kind"] for x in self.e.tick("south", self.s, 2800)].count("alert"), 1)
        self.assertTrue(c["alerted"])
        self.assertEqual(self.e.tick("south", self.s, 2801), [])

    def test_warning_close_and_no_retry(self):
        c = self.warning()
        self.assertEqual(c["deadline"], 8200)
        self.assertEqual([x["kind"] for x in self.e.tick("south", self.s, 8200)], ["close"])
        self.assertEqual([x["kind"] for x in self.e.tick("south", self.s, 8290)], ["failure"])
        self.assertEqual(self.e.tick("south", self.s, 8300), [])

    def test_obstruction_unknown_motor_no_blind_close(self):
        for key, value in [("obstruction", "on"), ("obstruction", "unknown"),
                           ("obstruction", "unavailable"), ("motor", "on")]:
            self.setUp()
            self.warning()
            setattr(self.s, key, value)
            self.assertEqual(self.e.tick("south", self.s, 8200)[0]["kind"], "failure")
            setattr(self.s, key, "off")
            self.assertEqual(self.e.tick("south", self.s, 8300), [])

    def test_cancel_persists_and_closed_resets(self):
        c = self.warning()
        self.e.action("south", c["id"], c["action_nonce"], "cancel", self.s, 7400)
        self.e = Engine(["south", "north"], copy.deepcopy(self.e.durable()))
        c = self.e.state["south"]["cycle"]
        self.assertTrue(c["cancelled"])
        self.assertFalse(any(x["kind"] == "close" for x in self.e.tick("south", self.s, 10000)))
        self.e.cover_event("south", "closing", "closed", 10001)
        self.e.cover_event("south", "opening", "open", 10002)
        self.assertFalse(self.e.state["south"]["cycle"]["cancelled"])

    def test_current_manual_close_overrides_cancel_not_safety(self):
        c = self.warning()
        nonce = c["action_nonce"]
        self.e.action("south", c["id"], nonce, "cancel", self.s, 7400)
        self.s.obstruction = "on"
        self.assertEqual(self.e.action("south", c["id"], nonce, "close", self.s, 7401)[0]["kind"], "ack")
        self.s.obstruction = "off"
        self.assertEqual(self.e.action("south", c["id"], nonce, "close", self.s, 7402)[0]["kind"], "close")

    def test_stale_action_and_wrong_door(self):
        c = copy.deepcopy(self.warning())
        self.assertEqual(self.e.action("north", c["id"], c["action_nonce"], "close", self.s, 7400), [])
        self.e.cover_event("south", "closing", "closed", 7400)
        self.e.cover_event("south", "opening", "open", 7500)
        self.assertEqual(self.e.action("south", c["id"], c["action_nonce"], "close", self.s, 7501), [])
        self.assertEqual(self.e.action("south", c["id"], c["action_nonce"], "cancel", self.s, 7501), [])

    def test_reversal_keeps_original_cycle(self):
        c = self.cycle()
        self.e.cover_event("south", "open", "closing", 1500)
        self.e.cover_event("south", "closing", "open", 1510)
        self.assertEqual(self.e.state["south"]["cycle"]["id"], c["id"])
        self.assertEqual(c["start"], 1000)

    def test_restart_and_unknown_continuity_hold(self):
        c = self.warning()
        self.e = Engine(["south", "north"], copy.deepcopy(self.e.durable()))
        self.assertFalse(any(x["kind"] == "close" for x in self.e.tick("south", self.s, 10000)))
        self.assertEqual(self.e.state["south"]["cycle"]["start"], c["start"])
        self.e.cover_event("south", "open", "unavailable", 10001)
        self.e.cover_event("south", "unavailable", "open", 10002)
        self.assertTrue(self.e.state["south"]["cycle"]["hold"])

    def test_untrusted_open_has_no_timer(self):
        self.e.cover_event("south", "unavailable", "open", 1000)
        self.s.cover = "open"
        self.assertFalse(any(x["kind"] == "close" for x in self.e.tick("south", self.s, 100000)))
        self.assertIsNone(self.e.state["south"]["cycle"]["start"])

    def test_late_warning_and_reenable_full_grace(self):
        self.cycle()
        self.e.tick("south", self.s, 9000)
        c = self.e.state["south"]["cycle"]
        self.assertEqual(c["deadline"], 9900)
        self.s.auto_close = False
        self.e.tick("south", self.s, 9500)
        self.s.auto_close = True
        effects = self.e.tick("south", self.s, 10000)
        self.assertFalse(any(x["kind"] == "close" for x in effects))
        self.assertEqual(c["deadline"], 10900)

    def test_two_doors_independent(self):
        south = self.cycle()
        north = self.cycle("north")
        self.e.cancel_current("south")
        self.assertTrue(south["cancelled"])
        self.assertFalse(north["cancelled"])
        self.assertNotEqual(south["id"], north["id"])

    def test_dry_run_and_unaccepted_no_schedule(self):
        self.cycle()
        self.s.dry_run = True
        self.assertFalse(any(x["kind"] in ["close", "warning", "alert"] for x in self.e.tick("south", self.s, 10000)))
        self.s.dry_run = False
        self.s.unattended = False
        self.assertFalse(any(x["kind"] in ["close", "warning"] for x in self.e.tick("south", self.s, 11000)))

    def test_signed_recipient_action_without_device_payload(self):
        c = self.warning()
        residents = {"iphone": "notify.iphone", "ipad": "notify.ipad"}
        token = actions.action_id("south", c["id"], c["action_nonce"], "cancel", "iphone")
        resolved = actions.resolve_action(token, self.e.state, residents)
        self.assertEqual(resolved[-1], "iphone")
        self.assertEqual(resolved[3], "cancel")
        for altered in [token.replace("iphone", "ipad"), token.replace("cancel", "close"),
                        token.replace("south", "north"), token[:-1] + ("0" if token[-1] != "0" else "1")]:
            self.assertIsNone(actions.resolve_action(altered, self.e.state, residents))
        self.e.cover_event("south", "closing", "closed", 8000)
        self.e.cover_event("south", "opening", "open", 8001)
        self.assertIsNone(actions.resolve_action(token, self.e.state, residents))

    def test_short_supervised_profile_uses_real_cycle_and_grace(self):
        self.e = Engine(["south", "north"], timing=Timing(alert=30, warning=60, close=120, grace=60))
        c = self.cycle()
        self.assertEqual([x["kind"] for x in self.e.tick("south", self.s, 1030)], ["alert"])
        self.assertEqual([x["kind"] for x in self.e.tick("south", self.s, 1060)], ["warning"])
        self.assertEqual(c["deadline"], 1120)
        self.assertEqual(self.e.tick("south", self.s, 1119), [])
        self.assertEqual([x["kind"] for x in self.e.tick("south", self.s, 1120)], ["close"])

    def test_short_supervised_profile_cancellation_blocks_deadline(self):
        self.e = Engine(["south", "north"], timing=Timing(alert=30, warning=60, close=120, grace=60))
        c = self.cycle()
        self.e.tick("south", self.s, 1060)
        residents = {"iphone": "notify.iphone"}
        token = actions.action_id("south", c["id"], c["action_nonce"], "cancel", "iphone")
        door, cycle, nonce, verb, device = actions.resolve_action(token, self.e.state, residents)
        self.assertEqual(self.e.action(door, cycle, nonce, verb, self.s, 1061)[0]["kind"], "ack")
        self.assertTrue(c["cancelled"])
        self.assertEqual(self.e.tick("south", self.s, 1120), [])


if __name__ == "__main__":
    unittest.main()
