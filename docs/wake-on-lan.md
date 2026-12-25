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

## Required network policy

The configuration is not operational until pfSense permits the narrowly scoped
flows described in `/var/Projects/k3s-WoL/README.md`:

- Home Assistant → worker-03, TCP/30880.
- worker-03 → Arch, UDP/9.

A read-only `/healthz` request from Home Assistant timed out after deployment,
so the first rule was not passing at that check. A successful WoL packet sent
by pfSense proves Arch's NIC can wake; it does not prove that the two separate
HA/worker-03 paths are allowed. Inspect the existing DHCP/ARP state before
adding static ARP; none was changed as part of this update.

## Reload and rollback

The active `/config/configuration.yaml` and `/config/scripts.yaml` were changed
in place after creating a mode-0700 backup directory with mode-0600 copies.
After a successful Home Assistant configuration check, reload the REST command
and scripts using the Home Assistant `rest_command.reload` and `script.reload`
actions, or perform a planned Core restart. No `.storage` files were edited.

To roll back, restore those two files from the protected `.wol-prechange-*`
backup directory, then reload them again. Keep the backup out of Git.
