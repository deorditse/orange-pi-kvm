import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opikvm.network import NetworkError, NetworkManager


class FakeRunner:
    def __init__(self, outputs=None):
        self.outputs = list(outputs or [])
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        result = self.outputs.pop(0) if self.outputs else ""
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(args, 0, stdout=result, stderr="")


class NetworkManagerTests(unittest.TestCase):
    def test_scan_parses_escaped_fields_and_hides_secrets(self):
        runner = FakeRunner(["Cafe\\:Guest:72:WPA2\nOpen:30:--\n"])
        networks = NetworkManager(runner=runner).scan()
        self.assertEqual(networks[0]["ssid"], "Cafe:Guest")
        self.assertEqual(networks[0]["signal"], 72)
        self.assertNotIn("password", networks[0])

    def test_setup_profile_is_idempotent(self):
        runner = FakeRunner(["wlan0:wifi\n", "opikvm-setup\n", ""])
        network = NetworkManager(runner=runner)
        network.ensure_setup_profile()
        commands = [call[0] for call in runner.calls]
        self.assertTrue(any("OrangePi-KVM-Setup" in command for command in commands))
        flat = " ".join(" ".join(command) for command in commands)
        self.assertIn("192.168.4.1/24", flat)
        self.assertIn("12345678", flat)
        self.assertIn("802-11-wireless-security.proto rsn", flat)
        self.assertIn("802-11-wireless-security.pairwise ccmp", flat)
        self.assertIn("802-11-wireless-security.group ccmp", flat)

    def test_connect_uses_argument_array_and_redacts_password(self):
        runner = FakeRunner([""])
        network = NetworkManager(runner=runner)
        network.connect("Office WiFi", "top-secret")
        args, kwargs = runner.calls[0]
        self.assertIsInstance(args, list)
        self.assertNotIn("top-secret", args)
        self.assertEqual(kwargs["input"], "top-secret\n")

    def test_errors_do_not_echo_password(self):
        failure = subprocess.CalledProcessError(10, ["nmcli"], stderr="bad")
        network = NetworkManager(runner=FakeRunner([failure]))
        with self.assertRaises(NetworkError) as ctx:
            network.connect("Office", "top-secret")
        self.assertNotIn("top-secret", str(ctx.exception))

    def test_unrelated_connected_profile_is_not_project_client(self):
        runner = FakeRunner(["wlan0:wifi:connected:home-profile\n"])
        self.assertEqual(NetworkManager(runner=runner).status()["mode"], "other")


if __name__ == "__main__":
    unittest.main()
