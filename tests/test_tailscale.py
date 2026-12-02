import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opikvm.tailscale import TailscaleClient, TailscaleError


class FakeRunner:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        result = self.outputs.pop(0)
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(args, 0, stdout=result, stderr="")


class TailscaleClientTests(unittest.TestCase):
    def test_parses_connected_status(self):
        data = {"BackendState": "Running", "TailscaleIPs": ["100.64.0.2"], "Self": {"DNSName": "kvm.tailnet.ts.net."}}
        status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
        self.assertTrue(status["connected"])
        self.assertEqual(status["ips"], ["100.64.0.2"])
        self.assertEqual(status["dns_name"], "kvm.tailnet.ts.net")

    def test_auth_key_is_not_in_result_or_error(self):
        runner = FakeRunner([""])
        result = TailscaleClient(runner=runner).up_with_key("tskey-auth-secret")
        self.assertNotIn("tskey-auth-secret", repr(result))
        self.assertNotIn("tskey-auth-secret", runner.calls[0][0])
        self.assertTrue(any(str(value).startswith("--auth-key=file:") for value in runner.calls[0][0]))
        failure = subprocess.CalledProcessError(1, ["tailscale"], stderr="failed")
        with self.assertRaises(TailscaleError) as ctx:
            TailscaleClient(runner=FakeRunner([failure])).up_with_key("tskey-auth-secret")
        self.assertNotIn("tskey-auth-secret", str(ctx.exception))

    def test_interactive_login_returns_only_url(self):
        output = "To authenticate, visit:\n\nhttps://login.tailscale.com/a/example\n"
        result = TailscaleClient(runner=FakeRunner([output])).login_url()
        self.assertEqual(result, "https://login.tailscale.com/a/example")


if __name__ == "__main__":
    unittest.main()
