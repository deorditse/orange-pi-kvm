import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class UpdaterPlatformTests(unittest.TestCase):
    def test_dispatcher_only_enqueues_infrastructure_up_without_waiting(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            log = path / "log"
            (path / "nmcli").write_text('#!/bin/sh\ncase "$*" in\n*"--get-values connection.type"*) printf "%s\\n" "$FIXTURE_CONN";;\n*"--get-values 802-11-wireless.mode"*) printf "%s\\n" "$FIXTURE_MODE";;\n*) printf "%s\\n" "$FIXTURE_METHOD";;\nesac\n')
            (path / "systemctl").write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FIXTURE_LOG"\n')
            for name in ("nmcli", "systemctl"):
                (path / name).chmod(0o755)
            env = dict(os.environ, PATH=str(path) + ":" + os.environ["PATH"],
                       FIXTURE_LOG=str(log), CONNECTION_UUID="fixture-uuid")
            hook = ROOT / "scripts/90-opikvm-update"
            for action, kind, expected in (("up", "802-11-wireless:infrastructure:auto", True),
                                            ("up", "802-11-wireless:ap:shared", False),
                                            ("down", "802-11-wireless:infrastructure:auto", False),
                                            ("up", "802-3-ethernet::auto", True),
                                            ("up", "tun::auto", False)):
                with self.subTest(action=action, kind=kind):
                    log.unlink(missing_ok=True)
                    conn, mode, method = kind.split(":")
                    subprocess.run(["sh", str(hook), "wlan0", action], env=dict(env, FIXTURE_CONN=conn, FIXTURE_MODE=mode, FIXTURE_METHOD=method), check=True)
                    self.assertEqual(log.exists(), expected)
                    if expected:
                        self.assertEqual(log.read_text().strip(), "start --no-block opikvm-update.service")

    def test_stable_runner_and_ordered_fail_closed_recovery(self):
        runner = (ROOT / "scripts/opikvm-update").read_text()
        self.assertIn("/usr/bin/python3 -I /usr/local/lib/opikvm-updater/updater.py", runner)
        self.assertNotIn("/opt/orange-pi-kvm", runner)
        update = (ROOT / "systemd/opikvm-update.service").read_text()
        self.assertIn("Type=oneshot", update)
        self.assertNotIn("RemainAfterExit", update)
        self.assertIn("TimeoutStartSec=", update)
        recovery = (ROOT / "systemd/opikvm-update-recover.service").read_text()
        self.assertIn("Before=opikvm.service", recovery)
        self.assertIn("--recover", recovery)
        dropin = (ROOT / "systemd/opikvm-update-recovery.conf").read_text()
        self.assertIn("Requires=opikvm-update-recover.service", dropin)
        self.assertIn("After=opikvm-update-recover.service", dropin)
