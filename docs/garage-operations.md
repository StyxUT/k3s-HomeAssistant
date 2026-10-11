# Garage discovery and operations — 2026-10-11

## Verified discovery

| Item | Live evidence |
|---|---|
| HA | 2026.8.3; Ready host-networked worker-04 `.60.224`; `/config` on existing Synology-backed PVC |
| Source/workflow | `arch.home:/var/Projects/k3s-HomeAssistant`; packages already included; supported REST/config-flow/WebSocket workflows, normal YAML files, no live `.storage` editing |
| South cover | `cover.garage_ratgdov2_5i_16308a_garage_south_door`; closed, position 0; supported features 15 |
| South obstruction | `binary_sensor.garage_ratgdov2_5i_16308a_garage_south_obstruction`; `off` observed; device class `problem` |
| South motor | `binary_sensor.garage_ratgdov2_5i_16308a_garage_south_motor`; `off` observed; device class `running` |
| Other RatGDO data | Motion, button, dry-contact open/close/light, light, remote lock, openings, paired devices; firmware 2026.9.1; opening/closing-duration numbers unknown |
| Styx person | `person.styxut`; trackers: `device_tracker.styx_ipad`, `device_tracker.styx_iphone_17`, `device_tracker.apple_watch`; current source iPhone |
| Traci person | `person.traci`; trackers: `device_tracker.fairysaurus17`, `device_tracker.traci_iphone_17_apple_watch`; current source iPhone |
| Arrival phones | `device_tracker.styx_iphone_17`, `device_tracker.fairysaurus17`; mobile_app GPS; observed accuracy about 4m/16m; watches unknown, excluded |
| Model 3 | `device_tracker.tesla_model_3`; UniFi identity `default-4c:fc:aa:62:c9:85`; reservation and tracker `.107.90`; controller wireless station list confirms matching MAC/AP/IoT SSID |
| Model Y | `device_tracker.tesla_model_y`; UniFi identity `default-4c:fc:aa:3f:f4:b9`; controller known-client record confirms MAC/hostname; currently not associated; `.107.91` DNS verified, reservation not found |
| UniFi | Existing entry `be8e113f583818d722e6554e76ac8003`, loaded; `unifi.styxut.net`; existing HAProxy TCP/443 path; no new Tesla-facing firewall pass |
| Notifications | `notify.home_resident_devices`: `mobile_app_styx_iphone_17`, `mobile_app_styx_ipad`, `mobile_app_traci_iphone_17`; preserve exactly this membership |
| Existing garage behavior | Wemo `switch.garage_door`, automation `garage_door_delayed_off`: switch-off after 2h; no RatGDO cover reference. Preserved unchanged. Physical meaning of this switch has not been reverified. Existing Home Area arrival notifications also preserved |
| DNS | South `.104.50`, Model 3 `.107.90`, Model Y `.107.91` resolve from HA runtime; North unresolved/not installed |
| South firewall | Loaded tracker `1791171873`, `.60.224` → `.104.50` TCP/6053, Automation ingress, logged, before deny; packet counters and active state verified |

### Integration preparation completed

South ESPHome host changed to `ratgdo-south.home` using its supported reconfigure
flow, preserving existing identity/key/entity IDs. Readback confirms hostname.
Both pre-existing Tesla tracker entities were enabled through the HA entity
registry WebSocket API and the UniFi entry reloaded; Model 3 then reported home
with MAC/AP/SSID/IP and Model Y not_home. No controller settings changed.

UniFi's built-in tracker is **not an instantaneous association sensor**: installed
code uses wireless connection/roam/disconnection events, `last_seen`, and a
default 300-second heartbeat timeout. Disconnection can remain home for that
timeout; controller data refresh can extend it. Startup recalculates presence
from controller last_seen; integration recovery is not a physical arrival.

Garage Guard therefore additionally queries the controller's current `/stat/sta`
wireless station list every 15s with verified TLS, the existing integration
credential, matching MAC/AP/SSID, last_seen ≤60s, and a sample ≤30s old. It fails
closed on API, authentication, TLS or controller availability failures. The
built-in Tesla tracker must also be home. The API station list can itself lag;
this is bounded controller-reported presence, not a guarantee of radio activity
at the exact instant. No ping, DNS presence, direct Tesla API, mDNS or internet
exception is used. Restart recovery was observed for the enabled integration;
real departure/reconnection latency still needs supervised observation.

TLS-verified login to `https://unifi.styxut.net` succeeds. Explicit
`https://unifi.styxut.net:443` sends a port-qualified Host rejected by the private
proxy's exact hostname ACL (503). Guard deliberately uses the no-port URL.
Legacy UniFi integration still has `verify_ssl: false`; Guard does not inherit
that weakness. Repairing the existing integration TLS option was not needed
for Guard and has not been performed.

No original ESPHome YAML was extracted, and none is required. Adopting a device
in an ESPHome dashboard or rebuilding firmware is a separate operation.

## Policy and limitations

- A real phone transition from an observed valid away state to home is the only
  opening initiator. Unknown/unavailable → home, Wi-Fi reconnect, person-only
  transitions, HA startup, GPS restoration, and ping never initiate it.
- Rearming requires ≥5 minutes observed continuous valid phone-away state;
  invalid/stale/poor-accuracy data breaks qualification. Named non-home zones
  count as away. Require GPS source, accuracy ≤100m, last update ≤15 minutes.
  This is a starting bound, not a validated phone delivery SLA. Sparse phone
  updates may suppress legitimate arrivals; do not loosen it blindly.
- Matching Tesla presence at arrival, or within 3 minutes, corroborates opening.
  The person must be home, with a maximum 15s grace only for initial propagation
  of the derived person state. Any subsequent person departure, disabled helper,
  invalid phone or expired window discards the attempt. Every qualified home
  arrival consumes rearming even if disabled or no vehicle. Ten-minute durable
  lockout; pending windows/rearming are discarded on restart.
- Require cover closed, motor off, helper enabled immediately before explicit
  `cover.open_cover`; never toggle. Wi-Fi reconnects cannot create attempts.
- **Residual false-open:** arriving on foot while your assigned Tesla is already
  parked/awake can open the assigned closed door. This follows the approved
  phone+vehicle policy. No vehicle-arrival guard was silently imposed, because
  Tesla sleep/reconnect behavior makes it unreliable without real observation.
- Shared engine manages independent per-door cycles. A trusted cycle starts at
  an observed fully-open transition (HA open **and position 100**). Confirmed
  closed clears it. Moving/partial/reversed transitions do not reset its clock.
  Existing open with no trusted timestamp gets a held cycle, never a guessed age.
- Alert once at 30 minutes even with auto-close disabled. Warning at 105 minutes
  only when auto-close and all accepted closing/notification gates are active,
  not cancelled/held. Close deadline is max(start+120m, warning+15m); scheduler
  precision is 15s. If enabled late/re-enabled, send a fresh warning and full
  15-minute grace; never close immediately. Changes to acceptance/notification
  gates invalidate old warnings/deadlines and require fresh grace.
- Restart or cover unknown/unavailable during a cycle preserves start/alerts/
  cancellation but puts closing on hold **until confirmed closed starts a new
  cycle**. Old notification buttons are invalidated. This is the selected safe
  recovery policy, not an automatic offline-duration guess.
- Close requires cover fully open (position 100), obstruction exactly off,
  motor exactly off. Unknown/unavailable safety is unsafe. Scheduled close also
  requires per-door auto-close, uncancelled/unheld cycle, notification/physical
  acceptance and unattended-closing consent. Manual current-cycle Close now may
  override cancellation but never safety or physical acceptance.
- At most one close attempt per cycle, including an unsafe deadline rejection.
  After 90s without confirmed closed, notify failure once if notifications are
  enabled, then wait for manual intervention. A service failure also holds the
  cycle. No recovery retry loop.
- Obstruction is opener/RatGDO-reported photoelectric safety information. Motor
  off is not occupancy. Neither detects every person, pet, vehicle or object.
  A clear beam cannot prove the whole doorway is empty. Keep the opener's
  physical safety/reversal mechanisms intact and supervised-test them safely.
  **Unattended closing requires explicit user comfort/consent before enabling.**
- Atomic HA Store persistence precedes notification/door effects, reducing
  duplicate-command risk on restart. Alerts are at-most-once attempts, not
  guaranteed delivery: a crash after saving before sending can omit an alert.
  Successful notify service calls do not prove phone delivery. Warning service
  failure blocks scheduled close; undetected push delivery failure remains risk.

## Controls and normal operation

1. To stop all physical automation: turn OFF
   `input_boolean.garage_guard_commands_enabled` (or turn ON dry run).
2. To disable one function: turn OFF `garage_south_auto_open` or
   `garage_south_auto_close`; North has separate helpers.
3. Cancel current closing: run `script.garage_south_cancel_cycle`, or press
   **Do not close** on the current South warning. `sensor.garage_south_cycle`
   exposes cancellation, trusted start, deadline, attempted/hold state.
   Cancellation survives restart and clears only on confirmed closed.
4. **Close now** is available only on a current warning, for its named door.
   Signed action identifiers encode door, cycle, verb and recipient identity.
   A current-cycle random nonce signs these fields and is never sent itself.
   Old-cycle, wrong-door,
   invalid nonce and unknown-source events are rejected. `authenticationRequired`
   requests phone authentication for Close now where supported.
5. Cancel acknowledgment targets only the device bound to the signed action.
   iPhone validation proved `device_id` is absent: its payload contains only
   `action`, with an authenticated HA user context. Therefore warnings fan out
   individually to exactly the existing group members with unique signed tokens,
   not one shared group token. At setup the mapping must exactly match the group.
   The handler validates the signature/current cycle/verb/member and requires
   authenticated user context; no service/recipient from event data is trusted.
   Tokens are bearer capabilities: do not share notification contents or expose
   the cycle Store to untrusted users. This change is installed/source-tested
   but still needs HA restart and live production-handler acceptance.
6. Per-door tags update/clear warnings on confirmed closed/control changes.
   iOS clear/tag/action behavior must be verified on both iPhones and Styx iPad.
7. All enable/acceptance helpers boot OFF; dry run boots ON. Review held cycles
   after restart; manually close safely to clear them. Do not edit cycle Store
   or fabricate a start timestamp to force recovery.

## Rollout/acceptance checklist

Operator selected **South arrival auto-open only**. After production profile
restart/validation, enabled command gate, disabled dry run, enabled South
auto-open. Notifications and unattended consent remain off; South auto-close and
both North functions remain off. South closed/no cycle, no pending arrival; phone
and person home, Tesla tracker not_home immediately before activation. No door
service call. Real phone+vehicle arrival still pending. Test only while present,
doorway clear and physical control accessible. A qualifying phone return can open
South if the Tesla is recently associated with the configured Wi-Fi, even if the
car was already parked there. Disable South auto-open outside intentional tests
if that behavior is not acceptable. Timed/unattended closing remains disabled.

**StyxUT live current-cycle Close now passed:** after one prior action timed out
to the scheduled fallback, a fresh separately approved supervised cycle was
opened. Operator expanded the warning and tapped Close now within grace. HA
observed authenticated current-cycle Close action; cycle marked attempted once;
cover closed/0%, cycle cleared. Operator confirms normal full close. No direct
cover command/retry from harness; all test/control/notification/consent gates
restored off, dry run on. Traci action assumed by user, iPad action assumed and
unobserved. Temporary accelerated profile still loaded. Physical reversal during
motion is intentionally not attempted; real qualified phone+vehicle arrival
remains pending. Restore production timings after supervised tests end.

Close-now action test was **not completed**. After explicit approval, corrected
runner armed gates, but operator did not activate notification action before its
60s grace. No authenticated current-cycle Close now event was observed. The
already-approved single scheduled fallback attempt proceeded; HA reported
closing→closed/0%, cycle reset, and operator confirms normal full closure. All
test gates restored off/dry run on; no retry. Count scheduled fallback as observed,
not Close now button. Temp profile still loaded; South closed/no cycle. A retry
needs fresh supervised open/notification and operator coordination; expand the
notification promptly. Production profile restoration pending.

**Bounded live scheduled-close and stale-cancel checks passed.** With operator
present and explicit possible-close consent, actual labeled test warning was sent;
operator left it untouched; HA closed the cycle under the temporary 60s grace
path (no explicit cover command by test harness), and operator confirms full,
normal closure. All test gates restored off/dry run on. This is not a production
120m-duration validation or unattended acceptance.

On next separately approved supervised cycle, sent a test-labeled StyxUT iPhone
notification with the prior cycle's valid signed `Do not close` action. Real
Companion event arrived with authenticated HA context; new active cycle remained
unchanged/uncancelled/unattempted, no deadline; stale action rejected and no ack
expected. Temporary capability record removed. This validates stale cancel on
StyxUT device only; stale `Close now` not separately tested. At last read South
open/100%, no warning/deadline; all gates off/dry run on. Temporary profile still
loaded pending remaining approved tests and eventual production restore.

Production restart verified: HA Ready/no Garage Guard setup errors; sensor shows
production mode alert 1800s, warning 6300s, close 7200s, grace 900s. South closed
0%, live/persisted cycles absent; North not installed. All command/notification/
consent/auto-open/auto-close gates off, dry run on, no arrival pending. Supervised
timing profile stage complete; no automatic function enabled. Remaining unverified:
Traci iPhone live current-cycle cancel/ack, stale live actions, Close now,
uncancelled scheduled close/failed-close/reversal, real qualified arrival/recovery,
unattended consent. iPad assumed, not observed. Do not infer acceptance from tests
or another member's action.

After operator-confirmed normal supervised close, production timing package
restored atomically from protected checkpoint and schema-validated: 30m alert,
105m warning, 120m close and 15m grace. Active supervised overlay also preserved
under the protected checkpoint directory. Runtime package hash matches protected
production copy. HA restart still required to load production thresholds; verify
sensor attributes after restart. No cycle/helper/door change from restore; gates
remain off/dry run on. Traci warning action, stale token, Close now, uncancelled
scheduled close and arrival remain unverified; iPad unobserved. No activation
consent inferred.

**StyxUT iPhone live warning cancellation passed:** separately approved bounded
test temporarily armed South warning/possible close only. Actual warning at
`1791752355.047205` gave full 60s grace; cycle
`121ca96baaa841b3a83ddcfa53cf1fb5` cancelled before deadline, deadline cleared,
attempted false in live sensor and Store. Observed beyond original deadline with
South open/100%, no attempt/errors. Operator confirms notification Do not close
tap and acknowledgment on StyxUT iPhone. All test/automatic/consent gates restored
off/dry run on; arrival opening and North never enabled. Temporary accelerated
profile remains loaded; production restore pending. Traci live-warning action,
stale live tokens, Close now and uncancelled scheduled close still separate;
iPad action behavior assumed, not observed. No additional movement authorized.

Temporary supervised profile staged while South closed/all cycles absent and
all gates off/dry run on: alert 30s, warning 60s, close 120s, grace 60s; other
timings unchanged. Protected production checkpoint:
`/config/.garage-timing-test-20261011T204455Z/garage_guard-production.yaml`.
Canonical package retains production timings. Manual restart required; loading
profile does not authorize door movement or arming. Restore production package
and verify loaded thresholds before production activation. Explicit supervised_test
gate rejects other timings without opt-in; messages clearly labeled, sensor
attributes expose profile/timings. 26 policy and installed-HA isolated adapter
tests passed; live warning/action/scheduled-close acceptance still pending.

Operator confirms second closing normally/completely. Live dashboard cancellation
→ restart with original cycle/timestamp/cancellation → supervised confirmed close
→ persistent reset is accepted. South closed/all automatic gates off/dry run on,
North inactive. Accelerated actual warning/GG2 actions/scheduled closing, actual
phone+vehicle arrivals, reversal/failed-close and unattended consent remain pending;
iPad action behavior assumed, not observed. No additional door operation implied.

Cancelled-cycle close/reset verified: after separate supervised close approval,
one explicit command produced closing/motor on then closed/0% motor off. Sensor
no active cycle, persistent South cycle null: timestamp/cancellation/restart hold
cleared only after confirmed closed. Gates unchanged off/dry run on, North no
cycle/inactive. User physical closure confirmation pending for this specific
close. Live dashboard cancellation/restart/reset sequence now verified; actual
GG2 warning actions/scheduled-close/arrival and physical reversal remain separate.

**Live cancelled-cycle restart persistence passed:** sensor and HA Store retain
cancelled true, cycle `24ea3613b5e442a0b5c68e0211fb526d`, start
`1791750310.992964`; attempted false/deadline null and conservative restart hold
present. HA Ready/no garage errors, South open/100% motor off, all gates off/dry
run on, no pending arrival, North inactive. No agent command during read-only
verification. Physical movement during offline interval requires operator report;
live notification-action cancellation still distinct from dashboard script test.
Next approved supervised close will verify clearing cancellation/hold/cycle.

Live dashboard cancellation verified saved before restart: South cycle
`24ea3613b5e442a0b5c68e0211fb526d`, trusted start `1791750310.992964`, cancelled
true in sensor and actual HA Store, attempted false; North remains no cycle.
South script triggered at `20:26:30Z`. All gates off/dry run on. Waiting manual
restart to verify same timestamp/cycle/cancellation and restart hold, no movement.

Second approved supervised South open for live cancellation persistence reached
open/100%, motor off/obstruction off, trusted cycle start `1791750310.992964`.
All gates off/dry run on. Awaiting operator dashboard cancellation, saved-state
verification and manual restart to prove actual cancelled-cycle recovery. No close
or additional automatic/physical permission inferred from this open approval.

Operator confirms South's first supervised close fully/normal. Basic approved
explicit opening/closing, stationary beam polarity/reporting and closed-cycle
reset now observed and accepted. All automatic gates remain off/dry run on;
South no active cycle/pending arrival; North inactive. Still pending live real-
cycle actionable cancellation/restart persistence, accelerated scheduled alert/
warning/close, qualified real arrival, physical reversal/failed-close and explicit
unattended-close consent. No next door command authorized by simple confirmation.

First separately approved supervised South close issued exactly once after
fresh fully-open/obstruction-clear/motor-stopped checks. HA observed closing,
motor running then closed/position 0 and motor stopped. Guard cleared the open
cycle/start/cancellation/attempt bookkeeping. User physical confirmation pending.
No retry/toggle/automatic enable or obstruction test during motion; scheduled
and actionable closing/reversal/unattended safety acceptance remain separate.

Stationary photoelectric reporting verified with South fully open/motor off:
operator blocks beam → obstruction on (`20:11:23Z`); removes object → obstruction
off (`20:18:41Z`). No movement/close commanded during either check. Validates
live polarity/reporting only, not physical reversal during motion, all doorway
occupancy or complete automated close acceptance. Supervised close remains pending.

Operator physically confirms first supervised South opening fully/normal.
Single explicit open and moving/fully-open reporting verified; arrival automation,
closing, beam reporting/reversal and unattended-close consent remain pending.

First separately approved supervised South open issued once via explicit
cover.open_cover with user present/doorway clear. HA observed motor on/opening
then motor off/open position 100; Guard created trusted monitoring cycle with
start `1791749349.693059`, no cancellation/attempt/hold. No close/toggle/retry,
automatic gate enabling or notification. User physical-opening confirmation
pending; closing/obstruction safety and actual automation acceptance not proven.

**Current live status after corrected restart:** component loaded, both cycle
sensors available, no garage setup errors, runtime source hash matches tested
revision. All controls/gates off/dry run on. South closed/position 0, obstruction
off, motor off, no active cycle/pending arrival; North not installed. Persistent
Store empty cycles verified. Core config/automation/script hashes unchanged.
24 policy tests pass again. This supersedes the preceding startup-failure note;
actual cycle/button handling, door/safety behavior and away/vehicle latency still
need acceptance. Next physical test is one separately approved supervised South
open, never unattended; closing/safety tests will be separately coordinated.

Latest post-restart check: HA Ready, helpers off/dry run on, but Garage Guard
setup failed with KeyError `service`. HA normalizes group notify entries to
`action`. Fixed membership guard to accept normalized action or legacy service;
no recipient expansion. Extended isolated HA tests invoke the real async_setup
using HA's installed group schema and verify setup succeeds plus mismatched
membership fails closed. Corrected source/runtime installed; another normal
restart is required before live handler acceptance. This supersedes earlier
successful-load status for the previous component revision.
Operator confirms acknowledgment receipt on both iPhones. iPad remains assumed,
not action-tested. No physical-door commands sent or automatic function enabled.

Inert Close now action transport also verified on both iPhones: Traci at
`19:45:13Z`, StyxUT at `19:45:14Z`; narrow acknowledgment service calls succeeded
only to mapped device. Thus both test button transports have been observed on
both iPhones, but actual acknowledgment receipt is pending confirmation.
Operator has no iPad access and elects to assume its behavior; it is explicitly
**untested**, not accepted as observed action delivery. All 24 policy/isolated
HA adapter tests rerun and passed; safety gates remain off/dry run on.
Production GG2 handler still requires restart and real non-operational-cycle
acceptance; GGTEST transport tests do not prove operational cancellation/closing.

Per-recipient inert Do not close action transport verified on both iPhones:
StyxUT `19:24:09Z`, Traci `19:34:23Z`. Both report only action/no device ID.
Test token mapped each event to its intended recipient, and acknowledgment
service calls succeeded only to that iPhone. Actual acknowledgment delivery/
absence on other devices still needs operator confirmation. iPad action, Close
now buttons and live production-handler/current-cycle cancellation remain untested.

StyxUT iPhone Do not close was observed as a real remote action event, containing
only `action` and authenticated user context, no device ID. This verifies action
transport on that phone, not a real open-cycle cancellation. Replaced the invalid
device-ID assumption with cycle/verb/recipient-bound HMAC tokens. Now 24 policy
tests and isolated installed-HA adapter checks pass; source/runtime files updated,
running production component still uses old code until restart. Started another
inert test using unique per-recipient test actions and acknowledgment only to its
mapped requesting device. No real cycle manipulation or door command.

Corrected notification follow-up: operator confirms normal tap opens Garage
safety and both action choices were visible. Notification was dismissed before
an action was selected. This validates reported navigation/button visibility,
not device-by-device action payloads, cancellation or acknowledgment behavior.
Resent inert test under standing notification approval for Do not close testing.

Operator subsequently authorized as many follow-up notifications as needed for
this testing/validation process, without broadening recipients. This supersedes
the individual-send approval requirement below for the active validation only;
door operation and enabling automatic functions still need separate approval.
Corrected inert-button Garage-linked test is in progress, with all physical and
automatic gates off. Device action payloads/navigation remain pending.

Approved initial inert-button notification test: operator confirms receipt on
all three existing group devices. Tapping the notification body opened the
Front Door dashboard; the test had no explicit URL, so last-view navigation is
possible, not proven. No button action event was observed at that point.
Added documented iOS `url` and Android `clickAction` to
`/garage-safety/garage` in notification source and future test payloads.
The production source change requires normal HA restart before taking effect;
no automatic restart or additional notification is authorized by this result.
Action buttons are revealed by pressing/holding an iOS alert; tapping its body
only navigates. Button delivery/payload/acknowledgment and corrected tap URL
remain unverified. A second notification needs separate approval.

Completed: read-only discovery, protected backups, hostname config flow,
Tesla tracker enabling/reload, new schemas, and 23 pure policy tests. An isolated
in-memory instance using the installed HA Python also passed stub-only adapter
checks for final command/safety gates, fully-open position, stale vehicle data,
notification group/actions, North inactivity, and actual atomic HA Store
save/load of cancellation/timestamps followed by restart hold. It never connects
to a controller, door or notification service. This is not live HA acceptance.
The tests use injected times and non-operational state snapshots—no two-hour wait.

Still required, with separate explicit approval:

1. One labeled notification test to **home_resident_devices** (both iPhones and
   Styx iPad). Physical-command gate stays OFF. Verify both buttons, requesting
   device payload, authentication and narrow acknowledgment. Do not inject fake
   events claiming to prove device delivery. Test buttons without door I/O.
2. Supervised South physical tests with user present and doorway clear: closed
   → open, position 100/moving semantics, obstruction on/off/unavailable, explicit
   close, reversal and no retries. Never operate unattended for testing.
3. Observe real phone-away/rearming, each signal ordering and Model 3 disconnect/
   sleep/wake/reconnect latency. Vehicle reconnect while person stays home must
   not open. Phone with parked Tesla false-open risk must be accepted.
4. Runtime restart while a non-operational test cycle is cancelled: persistence,
   warning invalidation, boot gates, no doors/no notifications. Do not overwrite
   real production cycle state just to test persistence.
5. Only after explicit acceptance enable each automatic function. For timed
   supervised tests temporarily shorten all timing fields consistently and use
   matching warning text; restore production 180/300/600/1800/6300/7200/900/90s.
   Production warning text promises 15 minutes and must not be used with shorter
   grace without a clearly labeled test change.

Full-site check currently cannot pass because of pre-existing unsupported
TP-Link YAML and unreachable Landroid dependency. Do not bypass errors without
documenting and isolating the garage validation; do not claim full-site validity.

**Runtime load status — verified after operator manual restart:** Garage Guard
and its sensors/helpers/cancellation service are loaded. HA is Ready on worker-04.
All per-door automatic controls and acceptance gates are off; dry run is on.
South cover is confirmed closed, no cycle or pending arrival; North reports not
installed. The actual cycle Store exists and contains no active cycles. Existing
core YAML/automation/script hashes still match the pre-change checkpoint.
This confirms loading and boot-safe state, not physical/notification acceptance.
Unrelated Landroid/startup/HomeKit/Wemo errors remain; full-site validity is not
claimed. NAS-presented mode bits for the cycle Store report 0777 despite HA's
private Store option; do not treat that option as verified filesystem isolation.
The Store contains timing/cycle data and warning capability nonces, not passwords.
NAS ACL effectiveness for this runtime file has not been verified; retain trusted
HA/NAS administration and do not expose `.storage` over a share or web route.

Registered an admin-only **Garage safety** sidebar dashboard at `/garage-safety`
through supported Lovelace WebSocket APIs; config readback matches
`config/dashboards/garage.yaml`. No existing dashboard was overwritten. Protected
dashboard inventory backup: `/config/.garage-dashboard-20261011T190943Z/`, mode
0700 with inventory file 0600. Browser rendering still needs operator acceptance.

## North activation

Keep `installed: false`, both North helpers OFF, and no cover/safety placeholders.
After installation: verify controller MAC/DHCP identity `.104.51`, publish
`ratgdo-north.home`, test runtime DNS, discover real ESPHome cover/obstruction/
motor entities, and configure using the hostname via supported flow. Back up
pfSense, add only HA `.60.224` → verified North host TCP/6053 before Automation
deny, apply via REST supported apply endpoint, inspect loaded rule and test
traffic. No OTA/web/mDNS or Tesla-facing pass unless separately needed.
Confirm Model Y identity/IP from live DHCP/controller, test notifications and
supervised hardware independently, then populate North's actual safety/cover
fields and set installed true. Explicitly accept North functions separately.
Never substitute South's entities.

## Protected checkpoints and rollback

Before integration changes: `/config/.garage-prechange-20261011T181615Z`, mode
0700, copies mode 0600 of core YAML, automations, scripts, config-entry/entity
registry snapshots. Registry snapshots are **backup only**, not live edit files.
Follow-up `/config/.garage-prechange-20261011T181630Z` precedes Tesla enabling.
Core/automation/script SHA-256:

- configuration: `69b836fa828fa8e04bd927b3036219abe2c1dbd512e8c70bc73e9a426f34a387`
- automations: `569196749c6ab806d6bdc2b0ea07af5bca7bc96ab2e001224048096c165e2509`
- scripts: `3bb1490b796cf9f5d6976c269ddc2257ccba55ac06e0386b1f12e0be9a9948c5`

Rollback narrowly: turn commands/notifications OFF and dry run ON, remove only
Garage Guard package/custom-component/dashboard files after preserving copies,
remove only its dashboard registration if installed, and use a supported HA
restart/reload. Leave HA-managed cycle Store inert rather than manually editing
`.storage`. Restore ESPHome host to `.104.50` through reconfigure if desired;
disable only the two newly enabled Tesla trackers through entity registry API/UI.
No pfSense mutation is part of this task, so no firewall rollback is necessary.
Do not restore entire core/firewall/registry backups over unrelated user changes.
