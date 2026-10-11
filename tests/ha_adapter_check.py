"""Run inside the installed HA Python environment, never the live HA instance.

Creates an isolated in-memory HA and protected temporary Store. No ESPHome,
mobile_app, or UniFi integration loaded. All commands/notifications are stubs.
"""
import asyncio
import copy
import json
from pathlib import Path
import sys
import tempfile

import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant import loader

sys.path.insert(0, "/config")
from custom_components.garage_guard import CONFIG_SCHEMA, Guard, async_setup
from custom_components.garage_guard.engine import Engine, Signals, Timing


async def main():
    cfg = CONFIG_SCHEMA(yaml.safe_load(Path("/config/packages/garage_guard.yaml").read_text()))["garage_guard"]
    cfg = copy.deepcopy(cfg)
    cfg["controller_entry"] = "nonexistent-isolated-test"
    with tempfile.TemporaryDirectory(prefix="garage-adapter-") as tmp:
        hass = HomeAssistant(tmp)
        loader.async_setup(hass)
        from types import SimpleNamespace
        hass.config_entries = SimpleNamespace(async_get_entry=lambda _id: None)
        store = Store(hass, 1, "garage_guard.test", private=True, atomic_writes=True)
        e = Engine(cfg["doors"], timing=Timing(**cfg["timing"]))
        guard = Guard(hass, cfg, store, e)
        calls = []
        async def record(call):
            calls.append((call.domain, call.service, dict(call.data)))
        hass.services.async_register("cover", "open_cover", record)
        hass.services.async_register("cover", "close_cover", record)
        hass.services.async_register("notify", "home_resident_devices", record)
        for service in cfg["residents"].values():
            hass.services.async_register("notify", service.split(".")[1], record)
        d = cfg["doors"]["south"]
        hass.states.async_set(d["cover"], "closed", {"current_position": 0})
        hass.states.async_set(d["motor"], "off")
        hass.states.async_set(d["obstruction"], "off")
        hass.states.async_set(d["phone"], "home", {"source_type": "gps", "gps_accuracy": 5})
        hass.states.async_set(d["person"], "home")
        hass.states.async_set(d["vehicle"], "home")
        hass.states.async_set(d["auto_open"], "on")
        hass.states.async_set(d["auto_close"], "on")
        # Missing acceptance helpers are unsafe, not interpreted as enabled.
        await guard.effects([{"door": "south", "kind": "open"}])
        assert not calls
        for key in ["commands_enabled", "notifications_enabled", "unattended_accepted"]:
            hass.states.async_set("input_boolean.garage_guard_" + key, "on")
        hass.states.async_set("input_boolean.garage_guard_dry_run", "off")
        now = guard.now()
        guard.vehicle_sample = now
        guard.vehicle_clients[d["vehicle_mac"]] = {"is_wired": False, "ap_mac": "test-ap",
            "essid": d["vehicle_ssid"], "last_seen": now}
        assert guard.signals("south").vehicle
        await guard.effects([{"door": "south", "kind": "open"}])
        assert calls[-1] == ("cover", "open_cover", {"entity_id": d["cover"]})
        calls.clear()
        guard.vehicle_sample = now - 31
        assert not guard.signals("south").vehicle
        await guard.effects([{"door": "south", "kind": "open"}])
        assert not calls
        guard.vehicle_sample = now
        guard.vehicle_clients[d["vehicle_mac"]]["last_seen"] = now - 61
        assert not guard.signals("south").vehicle
        guard.vehicle_clients[d["vehicle_mac"]]["last_seen"] = now
        hass.states.async_set(d["cover"], "open", {"current_position": 75})
        assert guard.signals("south").cover == "partial"
        hass.states.async_set(d["cover"], "open", {"current_position": 100})
        e.cover_event("south", "opening", "open", now)
        c = e.state["south"]["cycle"]
        e.cancel_current("south")
        await guard.save()
        restored = Engine(cfg["doors"], await Store(hass, 1, "garage_guard.test", private=True).async_load())
        assert restored.state["south"]["cycle"]["cancelled"]
        assert restored.state["south"]["cycle"]["start"] == now
        assert restored.state["south"]["cycle"]["hold"]
        assert not restored.arrivals["south"].pending_until
        # Current manual request may override cancellation but not obstruction.
        effect = {"door": "south", "kind": "close", "cycle": c["id"], "manual": True}
        hass.states.async_set(d["obstruction"], "unknown")
        await guard.effects([effect])
        assert not calls
        hass.states.async_set(d["obstruction"], "off")
        await guard.effects([effect])
        assert calls[-1][0:2] == ("cover", "close_cover")
        assert calls[-1][2]["entity_id"] == d["cover"]
        calls.clear()
        await guard.effects([{**effect, "cycle": "old-cycle"}])
        await guard.effects([{**effect, "door": "north"}])
        assert not calls
        # Warning buttons go ONLY to exact existing group members, uniquely.
        await guard.effects([{"door": "south", "kind": "warning", "cycle": c["id"], "nonce": "test"}])
        domain, service, payload = calls[-1]
        assert domain == "notify"
        assert {"notify." + c[1] for c in calls} == set(cfg["residents"].values())
        assert len(calls) == len(cfg["residents"])
        assert len(payload["data"]["actions"]) == 2
        assert payload["data"]["url"] == "/garage-safety/garage"
        assert payload["data"]["clickAction"] == "/garage-safety/garage"
        assert all(a["action"].startswith("GG2:south:" + c["id"]) for a in payload["data"]["actions"])
        calls.clear()
        guard.cfg["supervised_test"] = True
        e.timing = Timing(alert=30, warning=60, close=120, grace=60)
        await guard.effects([{"door": "south", "kind": "warning", "cycle": c["id"], "nonce": "test"}])
        assert all(call[2]["title"].startswith("SUPERVISED TEST") for call in calls)
        assert all("60 seconds" in call[2]["message"] and "15 minutes" not in call[2]["message"] for call in calls)
        guard.cfg["supervised_test"] = False
        e.timing = Timing()
        calls.clear()
        await guard.effects([{"door": "south", "kind": "ack", "message": "test",
                              "recipient": "notify.unapproved_phone"}])
        assert not calls
        await guard.sample_controller()
        assert not guard.vehicle_clients  # no controller entry -> fail closed, no request
        # Exercise the real setup entry point, not only the Guard constructor.
        # HA normalizes group services from legacy 'service' to 'action'.
        from unittest.mock import AsyncMock, patch
        from homeassistant.components.group.notify import PLATFORM_SCHEMA
        raw_group = {"platform": "group", "name": "home_resident_devices", "services": [
            {"service": service.split(".", 1)[1]} for service in cfg["residents"].values()]}
        normalized = PLATFORM_SCHEMA(raw_group)
        assert all("action" in s and "service" not in s for s in normalized["services"])
        setup_cfg = {"garage_guard": cfg, "notify": [normalized]}
        with patch("custom_components.garage_guard.discovery.async_load_platform", new=AsyncMock()):
            assert await async_setup(hass, setup_cfg)
        assert "garage_guard" in hass.data
        assert hass.services.has_service("garage_guard", "cancel_cycle")
        rejected_cfg = copy.deepcopy(setup_cfg)
        rejected_cfg["notify"][0]["services"].pop()
        assert not await async_setup(hass, rejected_cfg)
        short_cfg = copy.deepcopy(setup_cfg)
        short_cfg["garage_guard"]["timing"].update(alert=30, warning=60, close=120, grace=60)
        assert not await async_setup(hass, short_cfg)
        short_cfg["garage_guard"]["supervised_test"] = True
        with patch("custom_components.garage_guard.discovery.async_load_platform", new=AsyncMock()):
            assert await async_setup(hass, short_cfg)
        print("PASS: real component async_setup with installed HA normalized notify-group schema; recipient mismatch rejected")
        print("PASS: isolated installed-HA adapter, stub-only I/O, final safety gates, full-open position, stale presence, group/action payload, North inactivity, atomic Store reload/cancellation/restart hold")
        await hass.async_stop(force=True)


asyncio.run(main())
