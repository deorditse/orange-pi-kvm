import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opikvm.system import HelperClient, SystemActionError


class FakeRunner:
    def __init__(self):
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 0, stdout="ok\n", stderr="")


class HelperClientTests(unittest.TestCase):
    def test_provisioning_uses_stdin_and_validates_transaction_identifier(self):
        runner = FakeRunner()

        def json_runner(args, **kwargs):
            runner.calls.append((args, kwargs))
            return subprocess.CompletedProcess(args, 0, stdout='{"ok":true}')
        helper = HelperClient('/helper', runner=json_runner)
        self.assertEqual(helper.provision({'password': 'secret-value'}), {'ok': True})
        self.assertNotIn('secret-value', str(runner.calls[0][0]))
        self.assertIn('secret-value', runner.calls[0][1]['input'])
        with self.assertRaises(SystemActionError):
            helper.transaction_status('../state')
        helper.transaction_status('a' * 32)
        self.assertEqual(runner.calls[-1][0][-2:], ['transaction-status', 'a' * 32])
        self.assertEqual(helper.latest_transaction(), {'ok': True})
        self.assertEqual(runner.calls[-1][0][-1], 'transaction-latest')

    def test_only_allowlisted_services_can_restart(self):
        runner = FakeRunner()
        helper = HelperClient("/usr/local/sbin/opikvm-helper", runner=runner)
        helper.restart("opikvm-video")
        self.assertIn("opikvm-video", runner.calls[0][0])
        with self.assertRaises(SystemActionError):
            helper.restart("ssh;reboot")

    def test_hostname_and_video_values_are_validated(self):
        helper = HelperClient("/helper", runner=FakeRunner())
        with self.assertRaises(SystemActionError):
            helper.set_hostname("bad host")
        with self.assertRaises(SystemActionError):
            helper.apply_video("4k", 999, 0)

    def test_secrets_are_sent_on_stdin_not_argv(self):
        runner = FakeRunner()
        helper = HelperClient("/helper", runner=runner)
        helper.connect_wifi("Office", "wifi-secret")
        args, kwargs = runner.calls[0]
        self.assertNotIn("wifi-secret", args)
        self.assertEqual(kwargs["input"], "wifi-secret\n")

        helper.tailscale_interactive("Hidden Office", "other-secret", hidden=True)
        args, kwargs = runner.calls[1]
        self.assertEqual(args[-2:], ["Hidden Office", "yes"])
        self.assertNotIn("other-secret", args)
        self.assertEqual(kwargs["input"], "other-secret\n")


if __name__ == "__main__":
    unittest.main()
