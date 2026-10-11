# Home Assistant on k3s

Canonical source: `arch.home:/var/Projects/k3s-HomeAssistant`.
HA 2026.8.3 runs host-networked on `k3s-worker-04` (`192.168.60.224`),
mounting PVC `synology-k8s-pv01` subPath `homeassistant/config` as `/config`.
The deployment uses its existing immutable private-registry image; this task
does not change firmware, opener protocol, wiring, or container image.

## Garage Guard — staged rollout

Source files:

- `config/packages/garage_guard.yaml`: central South/North mapping, independent
  controls and acceptance gates, cancellation scripts, production durations.
- `config/custom_components/garage_guard/`: reusable deterministic policy and
  HA adapter using supported HA services, event listeners and atomic HA Store.
- `config/dashboards/garage.yaml`: focused YAML dashboard (no direct door button).
- `tests/test_garage_guard.py`: non-operational policy tests.
- `docs/garage-operations.md`: discovery, operating guide, acceptance and rollback.

The runtime already has `homeassistant.packages: !include_dir_named packages`.
Copy the package to `/config/packages/garage_guard.yaml`, the custom component
to `/config/custom_components/garage_guard/`, and the dashboard to
`/config/dashboards/garage.yaml`. Preserve a mode-0700 directory of mode-0600
pre-change backups before replacing any existing files. Never copy the runtime
`configuration.yaml`, `.storage`, credentials, or `secrets.yaml` into Git.

Use HA's configuration check and normal restart for initial custom-component
loading. Do not edit `.storage` directly. Core configuration/integration changes
must use supported config flows; dashboards use YAML or Lovelace WebSocket API.
Existing `automations.yaml`, `scripts.yaml`, and secret-bearing core configuration
are deliberately not imported or rewritten.

**All new automatic functions, physical commands, and resident notifications
start OFF at every HA boot. Dry run starts ON.** This is a fail-safe rollout,
not an accepted unattended-door installation. Re-enable only after reviewing
cycle visibility and the acceptance checklist. Cancellation and trusted cycle
timestamps persist independently of the boot-off controls.

Run decision tests without HA or door/network access:

```sh
python -m unittest discover -s tests -v
```

Full-site check currently encounters pre-existing TP-Link YAML (unsupported)
and Landroid `pyworxcloud==6.4.2` download failures. These are not repaired by
the garage task. New package/custom/helper/script schema validation is separate
from full-site validity and physical/notification acceptance.
