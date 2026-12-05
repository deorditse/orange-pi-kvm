import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PlatformCleanupTests(unittest.TestCase):
    def test_diagnostics_do_not_emit_journal_or_unfiltered_process_secrets(self):
        marker = 'fixture-sensitive-never-print'
        with tempfile.TemporaryDirectory() as directory:
            bin_dir = Path(directory)
            fixtures = {
                'systemctl': '#!/bin/sh\ncase "$*" in *status*) echo '+marker+';; *) echo active;; esac\n',
                'journalctl': '#!/bin/sh\necho '+marker+'\n',
                'tailscale': '#!/bin/sh\nprintf \'%s\\n\' \''+json.dumps({'BackendState': 'Running', 'TailscaleIPs': [], 'Secret': marker})+'\'\n',
                'nmcli': '#!/bin/sh\necho connected\n',
            }
            for name, script in fixtures.items():
                path = bin_dir / name
                path.write_text(script)
                path.chmod(0o755)
            output = subprocess.run(['bash', str(ROOT/'scripts/diagnose.sh')], env={**os.environ, 'PATH':str(bin_dir)+os.pathsep+os.environ['PATH']}, capture_output=True, text=True, timeout=15)
            self.assertNotIn(marker, output.stdout)

    def test_uninstaller_removes_updater_and_only_project_network_profiles(self):
        text = (ROOT/'scripts/uninstall.sh').read_text()
        for path in ['/etc/NetworkManager/dispatcher.d/90-opikvm-update', '/usr/local/sbin/opikvm-update', '/usr/local/lib/opikvm-updater', '/opt/opikvm-releases', '/var/lib/opikvm-update', '/etc/opikvm-update.json', '/etc/tmpfiles.d/opikvm.conf']:
            self.assertIn(path, text)
        self.assertIn('opikvm-update-recover', text)
        self.assertIn('10-update-recovery.conf', text)
        self.assertNotIn('rm -rf /etc/NetworkManager', text)
        self.assertNotIn('tailscale logout', text)


if __name__ == '__main__':
    unittest.main()
