# Wake arch.home

The active Home Assistant configuration already contains the `wake_up_my_pc`
script used by Siri. Its entity/script ID is preserved. The REST command it
calls now targets the restricted k3s WoL service at
`http://192.168.50.223:30880/wol` and sends the current Arch NIC MAC
`f4:e9:d4:bd:50:92`.

The WoL pod is pinned to `k3s-worker-03`, not worker-02 or Arch. The pod sends
a unicast UDP/9 packet to `192.168.0.13`; a subnet broadcast from Services
would not cross VLANs. Its API accepts requests only from Home Assistant
(`192.168.60.224/32`) and the configured Arch MAC.

## Network policy and verification

The narrowly scoped pfSense rules are applied and documented in
`/var/Projects/k3s-WoL/README.md` and the network firewall matrix. After the
rules were applied, HA's read-only `/healthz` request returned 204, and a POST
with the configured MAC returned 204. pfSense counters confirmed the HA-to-API
TCP pass and worker-03-to-Arch UDP/9 pass. Arch remained reachable. The packet
was sent while Arch was online; no powered-off wake cycle was performed.

The DHCP mapping already matches Arch's `.13` address and current MAC, but its
static-ARP option is off. DHCP apply status was already pending before this
change, so no DHCP configuration was applied to avoid including unrelated
pending changes. The test used the live dynamic ARP entry. Once the existing
DHCP pending state is reviewed/applied separately, enable static ARP on that
existing mapping to avoid depending on a recent ARP entry for long-sleep wake.
Do not enable subnet-directed broadcasts.

## Reload and rollback

The active `/config/configuration.yaml` and `/config/scripts.yaml` were changed
in place after creating a mode-0700 backup directory with mode-0600 copies.
After a successful Home Assistant configuration check, reload the REST command
and scripts using the Home Assistant `rest_command.reload` and `script.reload`
actions, or perform a planned Core restart. No `.storage` files were edited.

To roll back, restore those two files from the protected `.wol-prechange-*`
backup directory, then reload them again. Keep the backup out of Git.
