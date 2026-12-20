"""Explicit discovery prerequisite; all OS mutations use a disposable adapter."""
import subprocess
import unittest
from unittest.mock import patch
from test_install_runtime import load_helper


class DiscoveryInstallationTests(unittest.TestCase):
    def test_explicit_bootstrap_installs_only_missing_avahi_without_os_upgrade(self):
        helper = load_helper()
        self.assertTrue(hasattr(helper, 'ensure_local_discovery'), 'explicit discovery bootstrap missing')
        calls = []
        def run(args):
            calls.append(args)
            if args[0] == '/usr/bin/dpkg-query':
                raise subprocess.CalledProcessError(1, args)
            return ''
        helper.ensure_local_discovery(run=run)
        self.assertEqual(calls[0], ['/usr/bin/dpkg-query', '-W', '-f=${Status}', 'avahi-daemon'])
        apt = [args for args in calls if args[0] == '/usr/bin/apt-get']
        self.assertEqual(len(apt), 2)
        self.assertEqual(apt[0][-1], 'update')
        self.assertEqual(apt[1][-4:], ['--no-upgrade', 'install', '-y', 'avahi-daemon'])
        self.assertEqual(calls[-1], ['/usr/bin/systemctl', 'enable', '--now', 'avahi-daemon.service'])
        self.assertFalse(any('upgrade' in args or 'restart' in args or 'reboot' in args for args in calls))

    def test_existing_package_does_not_run_apt_or_change_hostname(self):
        helper = load_helper()
        self.assertTrue(hasattr(helper, 'ensure_local_discovery'), 'explicit discovery bootstrap missing')
        calls = []
        def run(args):
            calls.append(args)
            return 'install ok installed' if args[0] == '/usr/bin/dpkg-query' else ''
        helper.ensure_local_discovery(run=run)
        self.assertEqual(len(calls), 2)
        self.assertNotIn('hostnamectl', str(calls))
        self.assertNotIn('nmcli', str(calls))

    def test_discovery_commands_have_trusted_environment_and_deadline(self):
        helper = load_helper()
        self.assertTrue(hasattr(helper, 'discovery_command'), 'bounded discovery command missing')
        with patch.object(helper.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout='ok\n')) as run:
            self.assertEqual(helper.discovery_command(['/usr/bin/dpkg-query', '--version']), 'ok')
        options = run.call_args.kwargs
        self.assertEqual(options['cwd'], '/')
        self.assertEqual(options['timeout'], 240)
        self.assertTrue(options['check'])
        self.assertEqual(options['env']['DEBIAN_FRONTEND'], 'noninteractive')
        self.assertNotIn('PYTHONPATH', options['env'])

    def test_setup_helper_sudoers_are_scoped_not_wildcard_executors(self):
        rules = load_helper().sudoers().decode()
        for action in ['setup-update-status', 'setup-update-check', 'setup-update-continue *', 'tailscale-login-retry']:
            self.assertIn('/usr/local/sbin/opikvm-helper ' + action + '\n', rules)
        self.assertNotIn('/usr/local/sbin/opikvm-helper *', rules)


if __name__ == '__main__':
    unittest.main()
