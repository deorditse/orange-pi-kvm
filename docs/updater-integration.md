# Updater installation contract

The routine update runner is independent of the app venv and must never be loaded
from the user-writable `/home/orangepi/orange-pi-kvm` clone. Install
`src/opikvm/updater.py` root:root 0644 as
`/usr/local/lib/opikvm-updater/updater.py`, and `scripts/opikvm-update` root:root
0755 as `/usr/local/sbin/opikvm-update`. Use system `/usr/bin/python3 -I`.

## Bootstrap / installer order

1. Install OS prerequisites **during installation only**: Git, CA certificates,
   Python 3 + venv/pip, systemd. Create `/var/lib/opikvm-update` root:opikvm 0750,
   `/opt/opikvm-releases` root:root 0755, and the runner directories root:root 0755.
   Never place secret state in a release. Do not copy the user's Git configuration.
2. Preserve/create `/etc/opikvm-update.json` root:root 0644 with
   `{"repository":"https://github.com/deorditse/orange-pi-kvm.git"}`. It has no
   credentials. The checkout is `/var/lib/opikvm-update/repo`, not the user's clone.
3. Prepare the exact SHA under `/opt/opikvm-releases/<40-character-sha>`; create its
   venv **at this final path** (venv paths must not be renamed after preparation).
   Keep `/etc/opikvm`, `/etc/opikvm.env`, TLS keys, NM profiles and Tailscale state
   outside releases. Include `scripts/update-policy.json` in the release.
4. Install units/scripts root-owned. Install `opikvm-update-recovery.conf` as
   `/etc/systemd/system/<unit>.service.d/10-update-recovery.conf` for each of
   `opikvm`, `opikvm-video`, `opikvm-network`, `opikvm-tailscale`, `opikvm-gadget`.
   Install the dispatcher as `/etc/NetworkManager/dispatcher.d/90-opikvm-update`.
   Install updater/recovery services in `/etc/systemd/system`. Do not enable
   automatic checks before health finalization.
5. Migrate legacy `/opt/orange-pi-kvm` directory by moving it to
   `/opt/opikvm-releases/legacy-<timestamp>`; retain for manual recovery. Atomically
   replace `/opt/orange-pi-kvm` with a symlink to the new SHA. Never delete the
   live directory first. Parent installer owns its migration rollback.
6. `systemctl daemon-reload`; start `opikvm-update-recover.service` before normal
   services, then start web and video without resetting Wi-Fi or rebinding HID.
   New app **must** provide credential-free loopback `GET /healthz` returning
   HTTP 200 JSON `{"status":"ok"}` independent of capture/Tailscale presence;
   nginx must not expose the loopback authentication bypass to remote clients.
   No credentials enter argv/config.
7. Run `/usr/local/sbin/opikvm-update --finalize-bootstrap` after normal service
   startup. It checks loopback + web/video service liveness, verifies layout and
   policy, freezes the release, commits `last-good.json` and status. Failure is
   fatal to installer completion; restore the prior pointer/platform resources.
8. Enable `opikvm-update-recover.service` and `opikvm-update.service` (no timer).
   Use `systemctl start --no-block opikvm-update.service` for first optional check.
   Offline is nonfatal. Preserve active `resume-wifi` and existing credentials.

The recovery service runs before normal services, without network and without
restarting services; normal systemd startup then uses the recovered pointer.
The recovery drop-ins fail closed if an incomplete transaction cannot be restored.

## Runtime/API state

Read only `/var/lib/opikvm-update/status.json` from authenticated settings. It is
atomically replaced root:opikvm 0640, in a root-owned nonwritable directory. Fields:
`installed_sha`, `available_sha`, `last_check`, `updated_at` (Unix seconds),
`error`, `rollback_error`, and `failed_sha` when applicable. `last_check` includes
`checking`, `preparing`, `activating`, `updated`, `unchanged`, `offline`, `rejected`,
`failed`, `rolled_back`, `rollback_failed`, `recovered`, `bootstrapped`.
Missing status means not initialized, not a successful no-update check. Never expose
transaction/config contents through the API. A coalesced event returns `busy`
without overwriting the running update's status.

## Trust, compatibility and disable

Configured HTTPS main is trusted **root/device-code execution authority**, even
when commits are unsigned. Public installations require no SSH keys/tokens. Root
configuration, checkout identity, clean worktree, hooks, candidate ancestry and
source tree types are checked before candidate code/dependencies run.
`update-policy.json` version 1/state schema 1 excludes automatic schema migrations.
Only web/video unit files are eligible platform writes; network, HID, updater,
proxy and privilege changes require an explicit installer upgrade. Routine updates
never call apt/install.sh/nmcli, reboot, gadget setup, or network restart.

Disable automatic updates with `systemctl disable --now opikvm-update.service`
**and** remove/disable `/etc/NetworkManager/dispatcher.d/90-opikvm-update` (or mask
`opikvm-update.service`). Leave recovery enabled: it protects interrupted updates.
Keep current and one previous SHA release; legacy migration backups are not pruned.

Tests use real disposable Git repositories and loopback HTTP; Linux systemd
validation and live hardware/exact deployed SHA checks remain deployment gates.
