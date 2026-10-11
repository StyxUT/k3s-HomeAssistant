"""Read-only cycle visibility; no editable timing/cancellation internals."""
from homeassistant.components.sensor import SensorEntity
from homeassistant.core import callback

from . import DOMAIN


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    guard = hass.data[DOMAIN]
    async_add_entities([GarageCycle(guard, door) for door in guard.cfg["doors"]])


class GarageCycle(SensorEntity):
    _attr_should_poll = False
    _attr_icon = "mdi:garage-alert"

    def __init__(self, guard, door):
        self.guard, self.door = guard, door
        self._attr_name = f"Garage {door} cycle"
        self._attr_unique_id = f"garage_guard_{door}_cycle"

    @property
    def native_value(self):
        if not self.guard.cfg["doors"][self.door]["installed"]:
            return "not installed"
        cycle = self.guard.engine.state[self.door].get("cycle")
        if not cycle:
            return "no active cycle"
        if cycle["cancelled"]:
            return "cancelled"
        if cycle["attempted"]:
            return "close attempted / manual intervention"
        return "held / manual intervention" if cycle["hold"] else "monitoring"

    @property
    def extra_state_attributes(self):
        record = self.guard.engine.state[self.door]
        cycle = record.get("cycle") or {}
        s = self.guard.signals(self.door)
        # Notification nonces are not exposed in dashboard attributes.
        return {k: cycle.get(k) for k in ["id", "start", "cancelled", "alerted", "warning_at", "deadline", "attempted", "hold"]} | {
            "lockout_until": record.get("lockout_until", 0),
            "arrival_pending": self.guard.engine.arrivals[self.door].pending_until is not None,
            "vehicle_corroborated": s.vehicle,
            "phone_trustworthy": s.phone_valid,
            "supervised_test": self.guard.cfg.get("supervised_test", False),
            "alert_seconds": self.guard.engine.timing.alert,
            "warning_seconds": self.guard.engine.timing.warning,
            "close_seconds": self.guard.engine.timing.close,
            "warning_grace_seconds": self.guard.engine.timing.grace,
        }

    async def async_added_to_hass(self):
        @callback
        def update():
            self.async_write_ha_state()
        self.guard.listeners.append(update)
        self.async_on_remove(lambda: self.guard.listeners.remove(update))
