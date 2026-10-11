"""HA adapter: serialized decisions, durable-before-command state, strict I/O gates."""
import asyncio
from datetime import timedelta
import logging

import aiohttp
import voluptuous as vol

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv, discovery
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .engine import Engine, Signals, Timing
from .actions import action_id, resolve_action

DOMAIN = "garage_guard"
_LOGGER = logging.getLogger(__name__)
DOOR_SCHEMA = vol.Schema({
    vol.Required("label"): cv.string,
    vol.Required("installed"): cv.boolean,
    vol.Optional("cover"): cv.entity_id,
    vol.Optional("obstruction"): cv.entity_id,
    vol.Optional("motor"): cv.entity_id,
    vol.Required("person"): cv.entity_id,
    vol.Required("phone"): cv.entity_id,
    vol.Required("vehicle"): cv.entity_id,
    vol.Required("vehicle_mac"): cv.string,
    vol.Required("vehicle_ssid"): cv.string,
    vol.Required("auto_open"): cv.entity_id,
    vol.Required("auto_close"): cv.entity_id,
})
CONFIG_SCHEMA = vol.Schema({
    DOMAIN: vol.Schema({
        vol.Required("controller_entry"): cv.string,
        vol.Required("controller_url"): vol.All(cv.url, vol.Match(r"^https://")),
        vol.Required("controller_site"): cv.string,
        vol.Optional("vehicle_max_age", default=60): vol.All(vol.Coerce(int), vol.Range(min=1, max=60)),
        vol.Optional("phone_max_age", default=900): cv.positive_int,
        vol.Optional("phone_max_accuracy", default=100): cv.positive_int,
        vol.Optional("supervised_test", default=False): cv.boolean,
        vol.Required("timing"): vol.Schema({vol.Required(k): cv.positive_int for k in Timing.__dataclass_fields__}),
        vol.Required("residents"): {cv.string: vol.All(cv.string, vol.Match(r"^notify\.mobile_app_"))},
        vol.Required("doors"): {vol.In(["south", "north"]): DOOR_SCHEMA},
    })
}, extra=vol.ALLOW_EXTRA)


async def async_setup(hass, config):
    cfg = config[DOMAIN]
    group = next((n for n in config.get("notify", [])
                  if n.get("name") == "home_resident_devices" and n.get("platform") == "group"), None)
    if (not group or sorted("notify." + s.get("action", s.get("service", "")) for s in group.get("services", []))
            != sorted(cfg["residents"].values())):
        _LOGGER.error("Garage recipient mapping must exactly match home_resident_devices")
        return False
    for d in cfg["doors"].values():
        if d["installed"] and not all(d.get(k) for k in ["cover", "motor", "obstruction"]):
            _LOGGER.error("Installed door requires verified cover, motor and obstruction entities")
            return False
    timing = Timing(**cfg["timing"])
    if not cfg["supervised_test"] and timing != Timing():
        _LOGGER.error("Non-production garage timings require explicit supervised_test profile")
        return False
    if not (timing.warning < timing.close and timing.grace >= timing.close - timing.warning):
        _LOGGER.error("Warning/close timings must provide the full warning grace")
        return False
    store = Store(hass, 1, DOMAIN + ".cycles", private=True, atomic_writes=True)
    engine = Engine(cfg["doors"], await store.async_load(), timing)
    guard = Guard(hass, cfg, store, engine)
    hass.data[DOMAIN] = guard
    await discovery.async_load_platform(hass, "sensor", DOMAIN, {}, config)

    async def cancel(call):
        door = call.data["door"]
        async with guard.lock:
            engine.cancel_current(door)
            await guard.save()
    hass.services.async_register(DOMAIN, "cancel_cycle", cancel,
                                 schema=vol.Schema({vol.Required("door"): vol.In(list(cfg["doors"]))}))
    entities = set()
    for d in cfg["doors"].values():
        entities.update(d[k] for k in ["phone", "person", "vehicle", "auto_open", "auto_close", "cover", "motor", "obstruction"] if k in d)
    entities.update("input_boolean.garage_guard_" + k for k in ["commands_enabled", "notifications_enabled", "unattended_accepted", "dry_run"])

    async def changed(event):
        if not guard.started:
            return
        async with guard.lock:
            now = guard.now()
            eid = event.data["entity_id"]
            old = event.data.get("old_state")
            new = event.data.get("new_state")
            if new is None:
                return
            old_state = old.state if old else "unknown"
            effects = []
            for door, d in cfg["doors"].items():
                if not d["installed"]:
                    continue
                if eid == d["phone"]:
                    s = guard.signals(door)
                    engine.phone_event(door, old_state, new.state, s.phone_valid, now, s)
                if eid == d["cover"]:
                    old_cover = guard.cover_state(old)
                    new_cover = guard.cover_state(new)
                    if old_cover != new_cover:
                        effects += engine.cover_event(door, old_cover, new_cover, now)
                effects += engine.tick(door, guard.signals(door), now)
            await guard.save()
            await guard.effects(effects)

    async def action(event):
        if not guard.started:
            return
        # iOS verified payload contains only action, not a device_id. Derive
        # identity from a signed token sent uniquely to that group recipient.
        if not event.context.user_id:
            return
        async with guard.lock:
            resolved = resolve_action(str(event.data.get("action", "")), engine.state, cfg["residents"])
            if resolved is None:
                return
            door, cycle, nonce, verb, device = resolved
            if door not in cfg["doors"] or not cfg["doors"][door]["installed"]:
                return
            effects = engine.action(door, cycle, nonce, verb, guard.signals(door), guard.now())
            for effect in effects:
                if effect["kind"] == "ack":
                    effect["recipient"] = cfg["residents"][device]
            await guard.save()
            await guard.effects(effects)

    async def started(_event):
        async with guard.lock:
            # Initialization never arms phone arrivals or opens doors.
            for door, d in cfg["doors"].items():
                if d["installed"]:
                    engine.cover_event(door, "unknown", guard.cover_state(hass.states.get(d["cover"])), guard.now())
            await guard.save()
            guard.started = True
        await guard.reconcile()

    async def stopped(_event):
        guard.started = False
        async with guard.lock:
            await guard.save()

    async_track_state_change_event(hass, list(entities), changed)
    hass.bus.async_listen("mobile_app_notification_action", action)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, started)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stopped)
    async_track_time_interval(hass, guard.reconcile, timedelta(seconds=15))
    return True


class Guard:
    def __init__(self, hass, cfg, store, engine):
        self.hass, self.cfg, self.store, self.engine = hass, cfg, store, engine
        self.lock = asyncio.Lock()
        self.started = False
        self.vehicle_clients = {}
        self.vehicle_sample = 0
        self.controller_cookies = None
        self.listeners = []

    @staticmethod
    def now():
        return dt_util.utcnow().timestamp()

    def state(self, eid):
        s = self.hass.states.get(eid) if eid else None
        return s.state if s else "unavailable"

    def on(self, eid):
        return self.state(eid) == "on"

    @staticmethod
    def cover_state(state):
        if state is None:
            return "unavailable"
        # HA 'open' can also describe a stopped, partially-open cover.
        # This RatGDO exposes position: require 100%, never infer fully open.
        if state.state == "open" and state.attributes.get("current_position") != 100:
            return "partial"
        return state.state

    def signals(self, door):
        d = self.cfg["doors"][door]
        phone = self.hass.states.get(d["phone"])
        valid = False
        if phone:
            accuracy = phone.attributes.get("gps_accuracy")
            valid = (phone.attributes.get("source_type") == "gps"
                     and isinstance(accuracy, (int, float)) and 0 <= accuracy <= self.cfg["phone_max_accuracy"]
                     and 0 <= self.now() - phone.last_updated.timestamp() <= self.cfg["phone_max_age"]
                     and phone.state not in ("unknown", "unavailable"))
        c = self.vehicle_clients.get(d["vehicle_mac"], {})
        # Built-in tracker is a 300s cache. Corroborate with the controller's
        # current wireless station list, AP/SSID and a fresh last_seen value.
        vehicle = (self.state(d["vehicle"]) == "home"
                   and 0 <= self.now() - self.vehicle_sample <= 30
                   and c.get("is_wired") is False and bool(c.get("ap_mac"))
                   and c.get("essid") == d["vehicle_ssid"]
                   and 0 <= self.now() - c.get("last_seen", 0) <= self.cfg["vehicle_max_age"])
        return Signals(
            cover=self.cover_state(self.hass.states.get(d.get("cover"))) if d.get("cover") else "unavailable", obstruction=self.state(d.get("obstruction")),
            motor=self.state(d.get("motor")), person=self.state(d["person"]),
            phone=self.state(d["phone"]), phone_valid=valid, vehicle=vehicle,
            auto_open=self.on(d["auto_open"]), auto_close=self.on(d["auto_close"]),
            notifications=self.on("input_boolean.garage_guard_notifications_enabled"),
            commands=self.on("input_boolean.garage_guard_commands_enabled"),
            unattended=self.on("input_boolean.garage_guard_unattended_accepted"),
            dry_run=not self.hass.states.is_state("input_boolean.garage_guard_dry_run", "off"),
        )

    async def sample_controller(self):
        self.vehicle_clients = {}
        entry = self.hass.config_entries.async_get_entry(self.cfg["controller_entry"])
        if not entry or entry.domain != "unifi" or entry.state.name != "LOADED":
            return
        # Existing integration credentials stay in process memory, never files
        # or output. TLS validation is mandatory even if legacy entry disables it.
        session = async_get_clientsession(self.hass)
        url = self.cfg["controller_url"].rstrip("/")
        timeout = aiohttp.ClientTimeout(total=8)
        try:
            if self.controller_cookies is None:
                async with session.post(url + "/api/login", json={
                    "username": entry.data["username"], "password": entry.data["password"]
                }, timeout=timeout) as response:
                    if response.status != 200:
                        return
                    result = await response.json()
                    if result.get("meta", {}).get("rc") != "ok":
                        return
                    self.controller_cookies = response.cookies
            async with session.get(url + "/api/s/" + self.cfg["controller_site"] + "/stat/sta",
                                   cookies=self.controller_cookies, timeout=timeout) as response:
                if response.status != 200:
                    if response.status in (401, 403):
                        self.controller_cookies = None
                    return
                result = await response.json()
                if result.get("meta", {}).get("rc") != "ok":
                    return
                wanted = {d["vehicle_mac"] for d in self.cfg["doors"].values()}
                self.vehicle_clients = {c["mac"]: {k: c.get(k) for k in
                    ["is_wired", "ap_mac", "essid", "last_seen"]}
                    for c in result.get("data", []) if c.get("mac") in wanted}
                self.vehicle_sample = self.now()
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError):
            # No secret-bearing exceptions or response bodies in logs.
            self.vehicle_clients = {}

    async def save(self):
        await self.store.async_save(self.engine.durable())
        for listener in self.listeners:
            listener()

    async def reconcile(self, _now=None):
        if not self.started or self.lock.locked():
            return
        async with self.lock:
            await self.sample_controller()
            effects = []
            for door, d in self.cfg["doors"].items():
                if not d["installed"]:
                    continue
                if self.state(d["cover"]) == "closed":
                    effects += self.engine.cover_event(door, "unknown", "closed", self.now())
                effects += self.engine.tick(door, self.signals(door), self.now())
            await self.save()
            await self.effects(effects)

    async def notify(self, door, message, data=None, recipient=None):
        s = self.signals(door)
        if s.dry_run or not s.notifications:
            return
        service = recipient or "notify.home_resident_devices"
        if recipient and recipient not in self.cfg["residents"].values():
            return
        title = self.cfg["doors"][door]["label"] + " garage door"
        if self.cfg.get("supervised_test"):
            title = "SUPERVISED TEST — " + title
        await self.hass.services.async_call("notify", service.split(".", 1)[1], {
            "title": title,
            "message": message, "data": {
                "url": "/garage-safety/garage",
                "clickAction": "/garage-safety/garage",
                **(data or {}),
            },
        }, blocking=True)

    async def effects(self, effects):
        for effect in effects:
            door, kind = effect["door"], effect["kind"]
            d = self.cfg["doors"][door]
            s = self.signals(door)
            if s.dry_run:
                self.hass.bus.async_fire("garage_guard_dry_run", {"door": door, "decision": kind})
                continue
            try:
                if kind in ["open", "close"]:
                    cycle = self.engine.state[door].get("cycle")
                    if not d["installed"] or not s.commands:
                        continue
                    if kind == "open":
                        if not (s.auto_open and s.phone_valid and s.phone == "home" and s.person == "home"
                                and s.vehicle and s.cover == "closed" and s.motor == "off"):
                            continue
                    else:
                        if (not cycle or cycle["id"] != effect["cycle"]
                                or not Engine.safe_close(s)):
                            continue
                        if not effect["manual"] and not (
                                s.auto_close and not cycle["cancelled"] and not cycle["hold"]
                                and s.unattended and s.notifications):
                            continue
                    # No await between the final safety checks and dispatch.
                    await self.hass.services.async_call("cover", kind + "_cover",
                        {"entity_id": d["cover"]}, blocking=True)
                elif kind == "alert":
                    message = f"{d['label']} garage door has been open for more than 30 minutes."
                    if self.cfg.get("supervised_test"):
                        message = f"SUPERVISED TEST: {d['label']} garage door has been open for {self.engine.timing.alert} seconds."
                    await self.notify(door, message,
                                      {"tag": "garage-" + door + "-alert"})
                elif kind == "warning":
                    # Exact pre-existing group members, unique signed actions
                    # per device. Do not include the underlying nonce itself.
                    message = f"{d['label']} garage door will be closed by Home Assistant in 15 minutes."
                    if self.cfg.get("supervised_test"):
                        message = (f"SUPERVISED TEST: {d['label']} garage door is scheduled to close "
                                   f"in {self.engine.timing.grace} seconds. Do not close cancels this cycle. "
                                   "Keep the doorway clear; operator must remain present.")
                    for device, recipient in self.cfg["residents"].items():
                        await self.notify(door, message,
                            {"tag": "garage-" + door + "-warning", "actions": [
                                {"action": action_id(door, effect["cycle"], effect["nonce"], "close", device),
                                 "title": "Close now", "authenticationRequired": True},
                                {"action": action_id(door, effect["cycle"], effect["nonce"], "cancel", device),
                                 "title": "Do not close"},
                            ]}, recipient=recipient)
                elif kind == "clear":
                    await self.notify(door, "clear_notification", {"tag": "garage-" + door + "-warning"})
                    await self.notify(door, "clear_notification", {"tag": "garage-" + door + "-alert"})
                elif kind in ["failure", "ack"]:
                    await self.notify(door, effect["message"], recipient=effect.get("recipient"))
            except Exception:
                # A notification failure must not lead to a blind scheduled close.
                cycle = self.engine.state[door].get("cycle")
                if cycle and kind in ["warning", "close"]:
                    cycle["hold"] = "Warning delivery/service or close command failed; manual intervention required"
                    cycle["action_nonce"] = cycle["deadline"] = None
                    await self.save()
                _LOGGER.warning("Garage %s %s service failed; no retry or credential logging", door, kind)
