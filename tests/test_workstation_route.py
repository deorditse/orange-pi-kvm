"""Deterministic OS fixtures; no real privileged/routing calls in discovery."""
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def route(target='100.88.127.40', interface='en0', host=False, flags=None):
    flags = flags or ('UP,HOST,DONE,STATIC' if host else 'UP,GATEWAY,DONE,STATIC,PRCLONING')
    return ('   route to: ' + target + '\ndestination: ' + (target if host else '100.64.0.0')
            + '\n' + ('' if host else '       mask: 255.192.0.0\n    gateway: 10.5.0.1\n')
            + '  interface: ' + interface + '\n      flags: <' + flags + '>\n')


def fixture_config():
    return {'version': 1, 'own_ips': ['100.101.2.3', 'fd7a:115c:a1e0::aaaa:bbbb'],
            'self_id': 'nSyntheticSelfCNTRL', 'peer_id': 'nSyntheticPeerCNTRL'}


def status():
    ips = ['100.101.2.3', 'fd7a:115c:a1e0::aaaa:bbbb']
    return json.dumps({'BackendState': 'Running', 'TailscaleIPs': ips,
                       'Self': {'ID': 'nSyntheticSelfCNTRL', 'TailscaleIPs': ips},
                       'Peer': {'nodekey:fixture': {'ID': 'nSyntheticPeerCNTRL', 'Online': True,
                                'DNSName': 'orangepizero2w.taila06ad9.ts.net.',
                                'TailscaleIPs': ['100.88.127.40', 'fd7a:115c:a1e0::6b32:7f29']}}})


def interface(name='utun12'):
    return (name + ': flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1280\n'
            '\tinet 100.101.2.3 --> 100.101.2.3 netmask 0xffffffff\n'
            '\tinet6 fd7a:115c:a1e0::aaaa:bbbb prefixlen 48\n')


def routing_table(rows=''):
    # Synthetic addresses, matching Apple's numeric -rna -f inet grammar.
    return ('Routing tables\n\nInternet:\nDestination Gateway Flags Netif Expire\n'
            'default 192.0.2.1 UGSc en0\n100.64/10 192.0.2.1 UGSc en0\n'
            '127.0.0.1 127.0.0.1 UH lo0\n' + rows)


class ParsingTests(unittest.TestCase):
    def test_identity_is_captured_once_for_local_config_not_baked_into_source(self):
        helper = load('route_helper', ROOT / 'src/opikvm/workstation_route.py')
        self.assertTrue(hasattr(helper, 'capture_identity'), 'local identity capture missing')
        self.assertEqual(helper.capture_identity(status()), fixture_config())
        self.assertFalse(hasattr(helper, 'OWN_IPS'))
        self.assertFalse(hasattr(helper, 'SELF_ID'))
        self.assertFalse(hasattr(helper, 'default_config'))

    def test_revision2_capture_requires_exact_peer_fqdn(self):
        h = load('route_helper', ROOT / 'src/opikvm/workstation_route.py')
        for name in ('evil.example.', '', 'orangepizero2w.taila06ad9.ts.net.evil.'):
            data = json.loads(status())
            data['Peer']['nodekey:fixture']['DNSName'] = name
            with self.subTest(name=name), self.assertRaises(h.Refusal):
                h.capture_identity(json.dumps(data))

    def test_real_os_shapes_bind_wrong_route_to_pinned_interface(self):
        self.assertTrue((ROOT / 'src/opikvm/workstation_route.py').is_file(), 'standalone helper missing')
        helper = load('route_helper', ROOT / 'src/opikvm/workstation_route.py')
        observed = helper.parse_route(route(), helper.TARGET)
        self.assertEqual(observed['interface'], 'en0')
        self.assertEqual(helper.verify_status(status(), fixture_config()), None)
        self.assertEqual(helper.parse_interface(interface(), 'utun12', fixture_config()['own_ips']), None)
        ipv6 = helper.parse_route(route(helper.PEER6, 'utun12', True,
                                      'UP,HOST,DONE,WASCLONED,IFSCOPE,IFREF'), helper.PEER6)
        self.assertEqual(ipv6['interface'], 'utun12')

    def test_interface_parser_rejects_multiple_headers_and_foreign_global_addresses(self):
        helper = load('route_helper', ROOT / 'src/opikvm/workstation_route.py')
        for text in [interface() + interface('utun13'),
                     interface() + '\tinet 100.99.88.77 netmask 0xffffffff\n',
                     interface() + '\tinet6 fd7a:115c:a1e0::cccc:dddd prefixlen 48\n']:
            with self.subTest(text=text), self.assertRaises(helper.Refusal):
                helper.parse_interface(text, 'utun12', fixture_config()['own_ips'])

    def test_pinned_config_cannot_introduce_hosts_commands_or_executables(self):
        helper = load('route_helper', ROOT / 'src/opikvm/workstation_route.py')
        for update in [{'target': '100.1.1.1'}, {'command': '/bin/sh'}, {'executable': '/bin/sh'},
                       {'version': True}, {'self_id': ' bad token '},
                       {'own_ips': ['192.0.2.123', 'fd7a:115c:a1e0::aaaa:bbbb']},
                       {'own_ips': [helper.TARGET, helper.PEER6]}]:
            value = dict(fixture_config(), **update)
            with self.subTest(update=update), self.assertRaises(helper.Refusal):
                helper.validate_config(value)

    def test_pinned_identity_or_peer_change_is_not_auto_adopted(self):
        helper = load('route_helper', ROOT / 'src/opikvm/workstation_route.py')
        for text in [status().replace('nSyntheticSelfCNTRL', 'nDifferentSelfCNTRL'),
                     status().replace('nSyntheticPeerCNTRL', 'nDifferentPeerCNTRL'),
                     status().replace('Running', 'Stopped'),
                     status().replace('true', 'false')]:
            with self.subTest(text=text), self.assertRaises(helper.Refusal):
                helper.verify_status(text, fixture_config())
        value = json.loads(status())
        value['Peer']['nodekey:other'] = dict(value['Peer']['nodekey:fixture'])
        with self.assertRaises(helper.Refusal):
            helper.capture_identity(json.dumps(value))


class OSFixture:
    """Stateful Darwin adapter: route lookup changes only on mutation argv."""
    def __init__(self, helper):
        self.h = helper
        self.current = route()
        self.name = 'utun12'
        self.calls = []
        self.events = []
        self.record = None
        self.failure = None
        self.bad_readback = False
        self.status_text = status()
        self.boot = 'AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA'
        self.generations = {'utun12': 101, 'utun27': 203}
        self.host_entries = []
        self.table_text = None

    def run_command(self, argv):
        self.calls.append(argv)
        if argv == ['/usr/sbin/sysctl', '-n', 'kern.bootsessionuuid']:
            return self.boot + '\n'
        if argv == ['/usr/sbin/netstat', '-rna', '-f', 'inet']:
            return self.table_text if self.table_text is not None else routing_table(''.join(
                self.h.TARGET + ' link#47 UHS ' + name + '\n' for name in self.host_entries))
        if argv[:2] == ['/sbin/ifconfig', '-v']:
            name = argv[2]
            if name not in self.generations:
                raise self.h.CommandFailure(1)
            return (interface(name).replace(' mtu 1280\n', ' mtu 1280 index 47\n')
                    + '\tgeneration id: ' + str(self.generations[name]) + '\n')
        if argv == [self.h.TAILSCALE, 'status', '--json']:
            return self.status_text
        if argv[:4] == ['/sbin/route', '-n', 'get', '-inet6']:
            return route(self.h.PEER6, self.name, True, 'UP,HOST,DONE,WASCLONED,IFSCOPE,IFREF')
        if argv[:2] == ['/sbin/ifconfig', self.name]:
            return interface(self.name)
        if argv[:4] == ['/sbin/route', '-n', 'get', '-inet']:
            return self.current
        self.events.append(('command', list(argv)))
        if self.failure:
            raise self.failure
        if argv[2] == 'add' and not self.bad_readback:
            self.current = route(interface=argv[-1], host=True)
            self.host_entries.append(argv[-1])
        elif argv[2] == 'delete':
            self.current = route()
            self.host_entries.remove(argv[-1])
        return ''

    def save(self, record):
        self.record = json.loads(json.dumps(record))
        self.events.append(('save', self.record))


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.h = load('route_helper', ROOT / 'src/opikvm/workstation_route.py')
        self.os = OSFixture(self.h)

    def test_wrong_route_is_repaired_only_after_pending_journal_and_fresh_proof(self):
        self.assertTrue(hasattr(self.h, 'reconcile'), 'route lifecycle missing')
        result = self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.assertEqual(result, 'owned')
        self.assertEqual(self.os.record['phase'], 'owned')
        self.assertEqual(self.os.events[0][0], 'save')
        self.assertEqual(self.os.events[0][1]['phase'], 'adding')
        commands = [e[1] for e in self.os.events if e[0] == 'command']
        self.assertEqual(commands, [['/sbin/route', '-n', 'add', '-host', self.h.TARGET, '-interface', 'utun12']])
        self.assertGreaterEqual(sum(a == ['/sbin/route', '-n', 'get', '-inet6', self.h.PEER6] for a in self.os.calls), 3)

    def test_revision2_root_runtime_and_cleanup_never_execute_tailscale(self):
        def root_command(argv):
            self.assertNotEqual(argv[0], self.h.TAILSCALE, 'root must not execute Tailscale')
            return self.os.run_command(argv)
        self.h.reconcile(root_command, fixture_config(), None, self.os.save)
        self.h.cleanup(root_command, fixture_config(), self.os.record, self.os.save)

    def test_revision2_ipv6_gateway_cannot_authorize_mutation(self):
        original = self.os.run_command
        def run_command(argv):
            text = original(argv)
            return text + 'gateway: fe80::1%utun12\n' if '-inet6' in argv else text
        with self.assertRaises(self.h.Refusal):
            self.h.reconcile(run_command, fixture_config(), None, self.os.save)
        self.assertEqual(self.os.events, [])

    def test_revision2_cleanup_restores_cloned_conflicting_host_baseline(self):
        baseline = route(interface='en0', host=True, flags='UP,HOST,GATEWAY,DONE,WASCLONED,IFSCOPE,IFREF')
        self.os.current = baseline
        original = self.os.run_command
        def run_command(argv):
            text = original(argv)
            if argv[:3] == ['/sbin/route', '-n', 'delete']:
                self.os.current = baseline
            return text
        self.h.reconcile(run_command, fixture_config(), None, self.os.save)
        self.assertEqual(self.h.cleanup(run_command, fixture_config(), self.os.record, self.os.save), 'removed')
        self.assertEqual(self.os.current, baseline)
        self.assertEqual(self.os.record['baseline'], self.h.parse_route(baseline, self.h.TARGET))

    def test_revision2_ipv4_gateway_readback_is_not_a_direct_owned_route(self):
        original = self.os.run_command
        def run_command(argv):
            text = original(argv)
            if '-inet' in argv and self.os.record and self.os.record['phase'] == 'adding':
                if 'interface: utun12' in text:
                    return text + 'gateway: 100.101.2.3\n'
            return text
        with self.assertRaises(self.h.Refusal):
            self.h.reconcile(run_command, fixture_config(), None, self.os.save)
        self.assertEqual(self.os.record['phase'], 'uncertain')

    def test_revision2_repeated_proof_refuses_switch_before_each_mutation(self):
        for action in ('add', 'delete'):
            with self.subTest(action=action):
                system = OSFixture(self.h)
                if action == 'delete':
                    self.h.reconcile(system.run_command, fixture_config(), None, system.save)
                system.events.clear()
                original = system.run_command
                lookups = []
                def run_command(argv):
                    if '-inet6' in argv:
                        lookups.append(argv)
                        if len(lookups) == 2:
                            system.name = 'utun27'
                    return original(argv)
                operation = self.h.reconcile if action == 'add' else self.h.cleanup
                with self.assertRaisesRegex(self.h.Refusal, 'observations changed'):
                    operation(run_command, fixture_config(), system.record, system.save)
                self.assertFalse(any(event[0] == 'command' for event in system.events))
                self.assertEqual(system.record['phase'], 'uncertain')

    def test_revision2_kernel_proof_matrix_refuses_missing_down_foreign_and_ambiguous(self):
        transforms = (
            ('-inet6', lambda text: ''),
            ('-inet6', lambda text: text + 'interface: utun12\n'),
            ('-inet6', lambda text: text.replace('utun12', 'en0')),
            ('/sbin/ifconfig', lambda text: text.replace('RUNNING', 'DOWN')),
            ('/sbin/ifconfig', lambda text: text.replace('\tinet 100.101.2.3 --> 100.101.2.3 netmask 0xffffffff\n', '')),
            ('/sbin/ifconfig', lambda text: text.replace('\tinet6 fd7a:115c:a1e0::aaaa:bbbb prefixlen 48\n', '')),
            ('/sbin/ifconfig', lambda text: text.replace('fd7a:115c:a1e0::aaaa:bbbb', 'fd7a:115c:a1e0::dead:beef')),
        )
        for marker, transform in transforms:
            system = OSFixture(self.h)
            def run_command(argv):
                text = system.run_command(argv)
                return transform(text) if marker in argv else text
            with self.subTest(marker=marker, transform=transform), self.assertRaises(self.h.Refusal):
                self.h.reconcile(run_command, fixture_config(), None, system.save)
            self.assertEqual(system.events, [])

    def test_revision2_primary_mutation_error_survives_failed_uncertain_publication(self):
        self.os.failure = RuntimeError('primary mutation')
        def save(record):
            if record['phase'] == 'uncertain':
                raise OSError('secondary evidence failure')
            self.os.save(record)
        with self.assertRaisesRegex(RuntimeError, 'primary mutation'):
            self.h.reconcile(self.os.run_command, fixture_config(), None, save)

    def test_owned_route_is_idempotent_then_reconciles_changed_utun(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        owned = self.os.record
        self.os.events.clear()
        self.assertEqual(self.h.reconcile(self.os.run_command, fixture_config(), owned, self.os.save), 'owned')
        self.assertEqual(self.os.events, [])
        self.os.name = 'utun27'
        self.assertEqual(self.h.reconcile(self.os.run_command, fixture_config(), owned, self.os.save), 'owned')
        self.assertEqual(self.os.record['interface'], 'utun27')
        mutations = [e[1] for e in self.os.events if e[0] == 'command']
        self.assertEqual([a[2] for a in mutations], ['delete', 'add'])
        self.assertEqual([a[-1] for a in mutations], ['utun12', 'utun27'])

    def test_cleanup_deletes_only_exact_owned_route(self):
        self.assertTrue(hasattr(self.h, 'cleanup'), 'cleanup missing')
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.assertEqual(self.h.cleanup(self.os.run_command, fixture_config(), self.os.record, self.os.save), 'removed')
        self.assertEqual(self.os.record['phase'], 'absent')
        self.assertEqual(self.os.current, route())

    def test_uncertain_add_is_journaled_without_cleanup_hiding_failure(self):
        self.os.failure = RuntimeError('primary failure')
        with self.assertRaisesRegex(RuntimeError, 'primary failure'):
            self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.assertEqual(self.os.record['phase'], 'uncertain')
        self.assertEqual(len([e for e in self.os.events if e[0] == 'command']), 1)

    def test_foreign_correct_is_never_claimed(self):
        self.os.current = route(interface='utun12', host=True)
        self.assertEqual(self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save), 'foreign-correct')
        self.assertEqual(self.os.events, [])

    def test_foreign_static_wrong_route_is_never_changed(self):
        self.os.current = route(interface='en0', host=True)
        with self.assertRaises(self.h.Refusal):
            self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.assertEqual(self.os.events, [])

    def test_mismatch_identity_refuses_without_write(self):
        pins = dict(fixture_config(), own_ips=['100.101.2.4', 'fd7a:115c:a1e0::aaaa:bbbb'])
        with self.assertRaises(self.h.Refusal):
            self.h.reconcile(self.os.run_command, pins, None, self.os.save)
        self.assertEqual(self.os.events, [])

    def test_bad_readback_cannot_claim_route(self):
        self.os.bad_readback = True
        with self.assertRaises(self.h.Refusal):
            self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.assertEqual(self.os.record['phase'], 'uncertain')

    def test_pending_record_is_not_proof_of_ownership(self):
        self.os.current = route(interface='utun12', host=True)
        with self.assertRaises(self.h.Refusal):
            self.h.reconcile(self.os.run_command, fixture_config(), {'phase': 'adding'}, self.os.save)
        self.assertEqual(self.os.events, [])

    def test_foreign_replacement_is_preserved_on_cleanup(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        owned = self.os.record
        self.os.current = route(interface='utun18', host=True)
        self.os.events.clear()
        with self.assertRaises(self.h.Refusal):
            self.h.cleanup(self.os.run_command, fixture_config(), owned, self.os.save)
        self.assertFalse(any(e[0] == 'command' for e in self.os.events))

    def test_missing_owned_effective_route_is_uncertain_not_proof_of_removal(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        owned = self.os.record
        self.os.current = route()
        self.os.events.clear()
        with self.assertRaises(self.h.Refusal):
            self.h.cleanup(self.os.run_command, fixture_config(), owned, self.os.save)
        self.assertEqual(self.os.events, [])

    def test_startup_after_kernel_boot_change_expires_old_claim_without_delete(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.os.current = route()
        self.os.name = 'utun27'
        self.os.boot = 'BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB'
        self.os.events.clear()
        results = []
        for _ in range(3):
            try:
                results.append(self.h.reconcile(self.os.run_command, fixture_config(), self.os.record, self.os.save))
            except self.h.Refusal:
                results.append('refused')
        self.assertEqual(results, ['owned'] * 3, 'persisted old-kernel journal permanently blocks RunAtLoad')
        self.assertEqual(self.os.record['boot'], self.os.boot)
        mutations = [e[1] for e in self.os.events if e[0] == 'command']
        self.assertEqual(mutations, [['/sbin/route', '-n', 'add', '-host', self.h.TARGET, '-interface', 'utun27']])
        self.assertEqual(self.os.events[0][1]['phase'], 'absent')

    def test_same_name_new_incarnation_never_adopts_or_deletes_foreign_lookalike(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        old = self.os.record
        self.os.generations['utun12'] += 1
        self.os.events.clear()
        self.assertEqual(self.h.reconcile(self.os.run_command, fixture_config(), old, self.os.save), 'foreign-correct')
        self.assertEqual(self.os.record['phase'], 'absent')
        self.assertEqual(self.h.cleanup(self.os.run_command, fixture_config(), self.os.record, self.os.save), 'not-owned')
        self.assertFalse(any(e[0] == 'command' for e in self.os.events))

    def test_destroyed_utun_recovers_only_after_complete_positive_absence_proof(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.os.current = route()
        self.os.name = 'utun27'
        self.os.generations.pop('utun12')
        self.os.host_entries.clear()
        self.os.events.clear()
        try:
            result = self.h.reconcile(self.os.run_command, fixture_config(), self.os.record, self.os.save)
        except self.h.Refusal:
            result = 'refused'
        self.assertEqual(result, 'owned', 'positive full-table absence must recover a destroyed utun')
        self.assertEqual(self.os.record['interface'], 'utun27')
        self.assertEqual([e[1][2] for e in self.os.events if e[0] == 'command'], ['add'])
        self.assertEqual(self.os.events[0][1]['phase'], 'absent')
        self.assertIn(['/usr/sbin/netstat', '-rna', '-f', 'inet'], self.os.calls)

    def test_old_interface_name_reuse_cannot_authorize_deleting_foreign_route(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.os.name = 'utun27'
        self.os.generations['utun12'] += 1
        self.os.events.clear()
        results = []
        try:
            results.append(self.h.reconcile(self.os.run_command, fixture_config(), self.os.record, self.os.save))
        except self.h.Refusal:
            results.append('refused')
        self.assertEqual(results, ['refused'], 'old name now denotes a different interface incarnation')
        self.assertFalse(any(e[0] == 'command' for e in self.os.events))

    def test_lifetime_is_repeated_after_pending_before_each_network_mutation(self):
        for action in ('adding', 'deleting'):
            for change in ('boot', 'incarnation'):
                with self.subTest(action=action, change=change):
                    system = OSFixture(self.h)
                    if action == 'deleting':
                        self.h.reconcile(system.run_command, fixture_config(), None, system.save)
                    system.events.clear()
                    def save(record):
                        system.save(record)
                        if record['phase'] == action:
                            if change == 'boot':
                                system.boot = 'BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB'
                            else:
                                system.generations['utun12'] += 1
                    operation = self.h.reconcile if action == 'adding' else self.h.cleanup
                    with self.assertRaises(self.h.Refusal):
                        operation(system.run_command, fixture_config(), system.record, save)
                    self.assertFalse(any(e[0] == 'command' for e in system.events))
                    self.assertEqual(system.record['phase'], 'uncertain')

    def test_lifetime_change_during_mutation_is_uncertain_not_ownership_readback(self):
        for action in ('add', 'delete'):
            for change in ('boot', 'incarnation'):
                with self.subTest(action=action, change=change):
                    system = OSFixture(self.h)
                    if action == 'delete':
                        self.h.reconcile(system.run_command, fixture_config(), None, system.save)
                    def run_command(argv):
                        result = system.run_command(argv)
                        if argv[:3] == ['/sbin/route', '-n', action]:
                            if change == 'boot':
                                system.boot = 'BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB'
                            else:
                                system.generations['utun12'] += 1
                        return result
                    operation = self.h.reconcile if action == 'add' else self.h.cleanup
                    with self.assertRaises(self.h.Refusal):
                        operation(run_command, fixture_config(), system.record, system.save)
                    self.assertEqual(system.record['phase'], 'uncertain')

    def test_absence_inventory_is_strict_complete_numeric_and_unambiguous(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        owned = self.os.record
        self.os.current, self.os.name = route(), 'utun27'
        invalid = [
            '', 'Routing tables\n', routing_table()[:-1],
            routing_table().replace('Internet:', 'Internet6:'),
            routing_table().replace('Netif Expire', 'Netif'),
            routing_table() + 'partial row\n',
            routing_table() + 'Internet6:\n',
            routing_table('127.0.0.1 127.0.0.1 UH lo0\n'),
            routing_table('192.0.2.9 link#47 U? utun12\n'),
            routing_table('192.0.2.9 link#47 UUHS utun12\n'),
            routing_table('192.0.2.9 link#47 UGHRDMmdCS utun12\n'),
            routing_table('fd00::1 link#47 UHS utun12\n'),
            routing_table('192.0.2.9 router.example UHS utun12\n'),
            routing_table('192.0.2.9 link#47 UHS utun12 never\n'),
            routing_table('0/00 link#47 UCS utun12\n'),
            routing_table('192.0.2.9 link#47 UHS abcdefghijklmn\n'),
        ]
        for index, text in enumerate(invalid):
            self.os.table_text = text
            self.os.events.clear()
            with self.subTest(case=index):
                with self.assertRaises(self.h.Refusal):
                    self.h.cleanup(self.os.run_command, fixture_config(), owned, self.os.save)
                self.assertEqual(self.os.events, [])

    def test_boot_change_preserves_identical_foreign_correct_route_in_reconcile_and_cleanup(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        owned = self.os.record
        self.os.boot = 'BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB'
        before = self.os.current
        self.os.events.clear()
        self.assertEqual(self.h.reconcile(self.os.run_command, fixture_config(), owned, self.os.save), 'foreign-correct')
        self.assertEqual(self.h.cleanup(self.os.run_command, fixture_config(), owned, self.os.save), 'expired')
        self.assertEqual(self.os.current, before)
        self.assertFalse(any(e[0] == 'command' for e in self.os.events))
        self.assertTrue(all(e[1]['phase'] == 'absent' for e in self.os.events))

    def test_boot_change_never_makes_foreign_wrong_static_replaceable(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.os.boot = 'BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB'
        self.os.current = route(interface='en0', host=True)
        self.os.events.clear()
        with self.assertRaises(self.h.Refusal):
            self.h.reconcile(self.os.run_command, fixture_config(), self.os.record, self.os.save)
        self.assertFalse(any(e[0] == 'command' for e in self.os.events))

    def test_same_name_new_incarnation_can_recover_eligible_broad_lookup(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.os.generations['utun12'] += 1
        self.os.current = route()
        self.os.host_entries.clear()
        self.os.events.clear()
        self.assertEqual(self.h.reconcile(self.os.run_command, fixture_config(), self.os.record, self.os.save), 'owned')
        self.assertEqual(self.os.record['incarnation'], self.os.generations['utun12'])
        self.assertEqual([e[1][2] for e in self.os.events if e[0] == 'command'], ['add'])

    def test_scoped_or_nonselected_target_entries_prevent_false_absence(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        owned = self.os.record
        self.os.current, self.os.name = route(), 'utun27'
        for row in ('100.88.127.40 link#47 UHSI utun12\n',
                    '100.88.127.40/32 link#47 UCSI utun12\n',
                    '100.88.127.40 link#47 HS utun12\n',
                    '100.88.127.40 link#22 UHSI utun18\n',
                    '100.88.127.40 192.0.2.1 UGHWIi en0 92\n'):
            self.os.table_text = routing_table(row)
            self.os.events.clear()
            with self.subTest(row=row), self.assertRaises(self.h.Refusal):
                self.h.cleanup(self.os.run_command, fixture_config(), owned, self.os.save)
            self.assertEqual(self.os.events, [])

    def test_complete_inventory_allows_selected_clone_fallback_not_old_static_claim(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.os.current = route(interface='en0', host=True, flags='UP,HOST,GATEWAY,DONE,WASCLONED,IFSCOPE,IFREF')
        self.os.name = 'utun27'
        self.os.host_entries.clear()
        self.os.table_text = routing_table(
            '100.88.127.40 192.0.2.1 UGHWIi en0 92\n'
            '10 192.0.2.1 UGSc en0\n169.254 link#14 UCS en0 !\n'
            '192.0.2.9 0:a:bb:1:2:ff UHLWIir en0 1174\n')
        self.os.events.clear()
        self.assertEqual(self.h.reconcile(self.os.run_command, fixture_config(), self.os.record, self.os.save), 'owned')
        self.assertEqual([e[1][2] for e in self.os.events if e[0] == 'command'], ['add'])

    def test_legacy_or_missing_lifetime_metadata_never_authorizes_any_mutation(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        old = self.os.record
        invalid = [dict(old, version=1), dict(old, boot=''), dict(old, incarnation=True),
                   dict(old, incarnation=0), dict(old, incarnation=2 ** 64)]
        for key in ('boot', 'incarnation'):
            invalid.append({k: v for k, v in old.items() if k != key})
        for record in invalid:
            self.os.events.clear()
            with self.subTest(record=record), self.assertRaises(self.h.Refusal):
                self.h.reconcile(self.os.run_command, fixture_config(), record, self.os.save)
            self.assertEqual(self.os.events, [])

    def test_missing_or_malformed_boot_observation_never_retires_a_claim(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        old = self.os.record
        self.os.current = route()
        self.os.name = 'utun27'
        self.os.host_entries.clear()
        for boot in ('', 'bad', old['boot'].lower(), old['boot'] + '\n' + old['boot'], old['boot'] + ' '):
            self.os.boot = boot
            self.os.events.clear()
            with self.subTest(boot=boot), self.assertRaises(self.h.Refusal):
                self.h.reconcile(self.os.run_command, fixture_config(), old, self.os.save)
            self.assertEqual(self.os.events, [])

    def test_absence_proof_rechecks_inventory_before_metadata_expiration(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.os.current, self.os.name = route(), 'utun27'
        self.os.host_entries.clear()
        self.os.events.clear()
        calls = []
        def run_command(argv):
            text = self.os.run_command(argv)
            if argv[0] == '/usr/sbin/netstat':
                calls.append(argv)
                if len(calls) == 2:
                    return routing_table('100.88.127.40 link#47 UHSI utun12\n')
            return text
        with self.assertRaises(self.h.Refusal):
            self.h.reconcile(run_command, fixture_config(), self.os.record, self.os.save)
        self.assertEqual(self.os.events, [])

    def test_boot_expiration_still_requires_fresh_both_own_ip_proof(self):
        self.h.reconcile(self.os.run_command, fixture_config(), None, self.os.save)
        self.os.boot = 'BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB'
        self.os.events.clear()
        pins = dict(fixture_config(), own_ips=['100.101.2.4', 'fd7a:115c:a1e0::aaaa:bbbb'])
        with self.assertRaises(self.h.Refusal):
            self.h.reconcile(self.os.run_command, pins, self.os.record, self.os.save)
        self.assertEqual(self.os.events, [])

    def test_wrong_interface_address_family_labels_refuse_before_add_or_cleanup(self):
        # Deliberately malformed producer text, not an observed Apple output.
        transforms = (
            lambda text: text.replace('\tinet ', '\tinet6 '),
            lambda text: text.replace('\tinet6 ', '\tinet '),
            lambda text: text.replace('\tinet ', '\tTEMP ').replace(
                '\tinet6 ', '\tinet ').replace('\tTEMP ', '\tinet6 '),
        )
        for action in ('reconcile', 'cleanup'):
            for index, transform in enumerate(transforms):
                with self.subTest(action=action, case=index):
                    system = OSFixture(self.h)
                    if action == 'cleanup':
                        self.h.reconcile(system.run_command, fixture_config(), None, system.save)
                    record, current = system.record, system.current
                    system.events.clear()
                    def run_command(argv):
                        text = system.run_command(argv)
                        return transform(text) if argv == ['/sbin/ifconfig', system.name] else text
                    with self.assertRaises(self.h.Refusal):
                        getattr(self.h, action)(run_command, fixture_config(), record, system.save)
                    self.assertEqual(system.events, [])
                    self.assertEqual(system.record, record)
                    self.assertEqual(system.current, current)

    def test_bad_ipv6_proof_never_authorizes_ipv4_mutation(self):
        original = self.os.run_command
        for change in [lambda text: text.replace('UP,HOST,DONE', 'UP,HOST,DONE,BLACKHOLE'),
                       lambda text: text.replace('destination: ' + self.h.PEER6, 'destination: fd7a:115c:a1e0::beef')]:
            def run_command(argv):
                text = original(argv)
                return change(text) if '-inet6' in argv else text
            with self.subTest(change=change), self.assertRaises(self.h.Refusal):
                self.h.reconcile(run_command, fixture_config(), None, self.os.save)
            self.assertEqual(self.os.events, [])


class TrustTests(unittest.TestCase):
    def setUp(self):
        import os
        import tempfile
        self.h = load('route_helper', ROOT / 'src/opikvm/workstation_route.py')
        self.temp = tempfile.TemporaryDirectory(dir=str(ROOT))
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.uid = os.geteuid()

    def test_trusted_atomic_store_rejects_symlink_and_mutable_file(self):
        self.assertTrue(hasattr(self.h, 'TrustedFS'), 'trusted storage missing')
        fs = self.h.TrustedFS(self.root, self.uid)
        (self.root / 'state').mkdir(mode=0o700)
        fs.write('/state/record.json', b'{"phase":"adding"}', 0o600, exclusive=True)
        self.assertEqual(fs.read('/state/record.json'), b'{"phase":"adding"}')
        fs.write('/state/record.json', b'{"phase":"owned"}', 0o600)
        (self.root / 'state/record.json').chmod(0o666)
        with self.assertRaises(self.h.Refusal):
            fs.read('/state/record.json')
        (self.root / 'state/record.json').unlink()
        (self.root / 'state/record.json').symlink_to('/etc/hosts')
        with self.assertRaises(self.h.Refusal):
            fs.write('/state/record.json', b'bad', 0o600)

    def test_lock_rejects_unlinked_inode_after_acquisition(self):
        from unittest.mock import patch
        fs = self.h.TrustedFS(self.root, self.uid)
        fs.path(self.h.STATE_DIR).mkdir(parents=True, mode=0o700)
        fs.write(self.h.LOCK, b'', 0o600, exclusive=True)
        flock = self.h.fcntl.flock
        def interpose(fd, flags):
            flock(fd, flags)
            fs.remove(self.h.LOCK)
            fs.write(self.h.LOCK, b'', 0o600, exclusive=True)
        with patch.object(self.h.fcntl, 'flock', side_effect=interpose):
            with self.assertRaisesRegex(self.h.Refusal, 'lock.*changed'):
                with fs.locked():
                    pass

    def test_lock_never_creates_unowned_missing_lock(self):
        fs = self.h.TrustedFS(self.root, self.uid)
        fs.path(self.h.STATE_DIR).mkdir(parents=True, mode=0o700)
        with self.assertRaises((self.h.Refusal, FileNotFoundError)):
            with fs.locked():
                pass
        self.assertFalse(fs.exists(self.h.LOCK), 'only admitted installer may publish the lock')

    def test_command_adapter_rejects_free_argv_and_bounds_processes(self):
        from unittest.mock import patch
        import subprocess
        self.assertTrue(hasattr(self.h, 'CommandRunner'), 'bounded command adapter missing')
        runner = self.h.CommandRunner(trust=lambda path: None)
        for argv in [['route', 'add'], ['/bin/sh', '-c', 'true'],
                     ['/sbin/route', '-n', 'add', '-host', '1.2.3.4', '-interface', 'utun12'],
                     ['/sbin/ifconfig', 'en0', 'down']]:
            with self.subTest(argv=argv), self.assertRaises(self.h.Refusal):
                runner(argv)
        with patch.object(self.h.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'ok', '')) as run:
            self.assertEqual(runner(['/sbin/route', '-n', 'get', '-inet', self.h.TARGET]), 'ok')
            kw = run.call_args.kwargs
            self.assertFalse(kw['shell'])
            self.assertEqual(kw['cwd'], '/')
            self.assertLessEqual(kw['timeout'], 8)
            self.assertNotIn('PYTHONPATH', kw['env'])

    def test_runtime_refuses_source_tree_before_any_command(self):
        self.assertTrue(hasattr(self.h, 'main'), 'runtime entrypoint missing')
        from unittest.mock import patch
        import contextlib
        import io
        with patch.object(self.h, 'CommandRunner', side_effect=AssertionError('must not execute')), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.h.main(['reconcile']), 1)


    def test_revision2_capture_cli_requires_nonroot_owner_tty_and_pin_confirmation(self):
        from unittest.mock import patch
        import contextlib
        import io
        for uid, tty, answer, expected in ((501, True, 'PIN INITIAL ROUTE', 0),
                                          (0, True, 'PIN INITIAL ROUTE', 1),
                                          (501, False, 'PIN INITIAL ROUTE', 1),
                                          (501, True, 'no', 1)):
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(uid=uid, tty=tty, answer=answer), \
                    patch.object(self.h.sys, 'platform', 'darwin'), \
                    patch.object(self.h.os, 'geteuid', return_value=uid), \
                    patch.object(self.h.sys.stdin, 'isatty', return_value=tty), \
                    patch('builtins.input', return_value=answer), \
                    patch.object(self.h, 'CommandRunner', return_value=lambda argv: status()) as runner, \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(self.h.main(['capture']), expected)
            if expected == 0:
                self.assertTrue(out.getvalue().strip(), 'confirmed capture must emit JSON')
                self.assertEqual(json.loads(out.getvalue()), fixture_config())
                self.assertIn('audit', err.getvalue())
            else:
                self.assertEqual(out.getvalue(), '')
                if uid == 0 or not tty:
                    runner.assert_not_called()

    def test_revision2_capture_closed_owner_input_fails_without_emitting_pins(self):
        from unittest.mock import patch
        import contextlib
        import io
        out = io.StringIO()
        with patch.object(self.h.sys, 'platform', 'darwin'), \
                patch.object(self.h.os, 'geteuid', return_value=501), \
                patch.object(self.h.sys.stdin, 'isatty', return_value=True), \
                patch.object(self.h, 'CommandRunner', return_value=lambda argv: status()), \
                patch('builtins.input', side_effect=EOFError), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.h.main(['capture']), 1)
        self.assertEqual(out.getvalue(), '')

    def test_revision2_root_cannot_dispatch_cli_even_with_injected_trust(self):
        from unittest.mock import patch
        for mutate in (False, True):
            with self.subTest(mutate=mutate), patch.object(self.h.os, 'geteuid', return_value=0), \
                    patch.object(self.h.subprocess, 'run', side_effect=AssertionError('no dispatch')) as run:
                with self.assertRaises(self.h.Refusal):
                    self.h.CommandRunner(trust=lambda path: None, mutate=mutate)([self.h.TAILSCALE, 'status', '--json'])
                run.assert_not_called()

    def test_tailscale_minimal_environment_requests_cli_mode_without_a_shell(self):
        from unittest.mock import patch
        import subprocess
        with patch.object(self.h.os, 'geteuid', return_value=501), \
                patch.object(self.h.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, status(), '')) as run:
            self.h.CommandRunner(trust=lambda path: None)([self.h.TAILSCALE, 'status', '--json'])
            self.assertEqual(run.call_args.kwargs['env'].get('SHLVL'), '1')

    def test_python_is_not_the_mutable_xcode_selection_trampoline(self):
        self.assertEqual(self.h.PYTHON, '/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/bin/python3.9')


    def test_kernel_metadata_reader_rejects_warnings_even_with_zero_exit(self):
        from unittest.mock import patch
        import subprocess
        # Apple routepr can warn about a failed dump yet return zero. Neither
        # that partial inventory nor warning text is ownership/absence proof.
        for argv in (['/usr/sbin/netstat', '-rna', '-f', 'inet'],
                     ['/usr/sbin/sysctl', '-n', 'kern.bootsessionuuid'],
                     ['/sbin/ifconfig', '-v', 'utun12']):
            with self.subTest(argv=argv), patch.object(self.h.subprocess, 'run',
                    return_value=subprocess.CompletedProcess(argv, 0, routing_table(), 'private diagnostic')):
                with self.assertRaises(self.h.Refusal) as error:
                    self.h.CommandRunner(trust=lambda path: None)(argv)
                self.assertNotIn('private', str(error.exception))

    def test_kernel_metadata_argv_is_fixed_trusted_numeric_and_bounded(self):
        from unittest.mock import patch
        import subprocess
        trusted = []
        runner = self.h.CommandRunner(trust=trusted.append)
        good = (['/usr/sbin/sysctl', '-n', 'kern.bootsessionuuid'],
                ['/usr/sbin/netstat', '-rna', '-f', 'inet'], ['/sbin/ifconfig', '-v', 'utun12'])
        with patch.object(self.h.subprocess, 'run',
                          return_value=subprocess.CompletedProcess([], 0, 'bounded observation', '')) as run:
            for argv in good:
                runner(argv)
                self.assertEqual(trusted[-1], argv[0])
                self.assertLessEqual(run.call_args.kwargs['timeout'], 8)
                self.assertEqual(run.call_args.kwargs['env']['LC_ALL'], 'C')
                self.assertFalse(run.call_args.kwargs['shell'])
        for argv in (['/usr/sbin/sysctl', '-a'], ['/usr/sbin/sysctl', '-w', 'kern.bootsessionuuid=x'],
                     ['/usr/sbin/sysctl', '-n', 'kern.hostname'], ['/usr/sbin/netstat', '-r', '-f', 'inet'],
                     ['/usr/sbin/netstat', '-rna', '-f', 'inet6'], ['/usr/sbin/netstat', '-rna', '-I', 'utun12'],
                     ['/sbin/ifconfig', '-v', 'utun12', 'down']):
            with self.subTest(argv=argv), self.assertRaises(self.h.Refusal):
                runner(argv)
        for argv in good:
            with self.subTest(argv=argv), patch.object(self.h.subprocess, 'run',
                    return_value=subprocess.CompletedProcess(argv, 0, 'x' * 2097153, '')):
                with self.assertRaises(self.h.Refusal):
                    runner(argv)

    def test_missing_duplicate_or_malformed_interface_generation_is_not_incarnation_proof(self):
        base = interface().replace(' mtu 1280\n', ' mtu 1280 index 47\n')
        for suffix in ('', '\tgeneration id: 0\n', '\tgeneration id: 18446744073709551616\n',
                       '\tgeneration id: 101\n\tgeneration id: 102\n', '\tgeneration id: bad\n',
                       '\tgeneration id: 101', '\tgeneration id: 101\nutun27: flags=1<UP> mtu 1\n'):
            with self.subTest(suffix=suffix), self.assertRaises(self.h.Refusal):
                self.h.interface_incarnation(lambda argv: base + suffix, 'utun12')

    def test_command_exit_status_is_typed_without_secret_output(self):
        from unittest.mock import patch
        import subprocess
        self.assertTrue(hasattr(self.h, 'CommandFailure'), 'typed command result missing')
        with patch.object(self.h.subprocess, 'run', return_value=subprocess.CompletedProcess([], 113, 'private stdout', 'private stderr')):
            with self.assertRaises(self.h.CommandFailure) as caught:
                self.h.CommandRunner(trust=lambda path: None)(['/bin/launchctl', 'print', 'system/' + self.h.LABEL])
            self.assertEqual(caught.exception.returncode, 113)
            self.assertNotIn('private', str(caught.exception))


    def test_shebangs_do_not_enter_mutable_xcode_before_the_guard(self):
        expected = '#!' + self.h.PYTHON + ' -I'
        for path in [ROOT / 'src/opikvm/workstation_route.py', ROOT / 'scripts/install_macos_route.py']:
            with self.subTest(path=path):
                self.assertEqual(path.read_text().splitlines()[0], expected)

    def test_duplicate_and_malformed_observations_are_fail_closed(self):
        cases = [('', self.h.parse_route, self.h.TARGET),
                 (route() + ' interface: utun12\n', self.h.parse_route, self.h.TARGET),
                 (route().replace('<UP,', '<UP,UP,'), self.h.parse_route, self.h.TARGET),
                 ('{"BackendState":"Running","BackendState":"Stopped"}', self.h.verify_status, fixture_config()),
                 ('[]', self.h.verify_status, fixture_config()),
                 ('{}', self.h.verify_status, fixture_config())]
        for text, parser, arg in cases:
            with self.subTest(text=text), self.assertRaises(self.h.Refusal):
                parser(text, arg)
        for text in [interface() + '\tinet 100.101.2.3 netmask 0xffffffff\n',
                     interface().replace('RUNNING', 'DOWN'),
                     interface().replace('100.101.2.3', '100.1.1.1')]:
            with self.subTest(text=text), self.assertRaises(self.h.Refusal):
                self.h.parse_interface(text, 'utun12', fixture_config()['own_ips'])

    def test_owned_store_rejects_wrong_owner_hardlinks_and_mutable_ancestors(self):
        import os
        fs = self.h.TrustedFS(self.root, self.uid)
        (self.root / 'state').mkdir(mode=0o700)
        fs.write('/state/data', b'original', 0o600, exclusive=True)
        with self.assertRaises(self.h.Refusal):
            self.h.TrustedFS(self.root, self.uid + 1).read('/state/data')
        os.link(str(self.root / 'state/data'), str(self.root / 'state/hardlink'))
        with self.assertRaises(self.h.Refusal):
            fs.read('/state/data')
        (self.root / 'state/hardlink').unlink()
        (self.root / 'state').chmod(0o777)
        with self.assertRaises(self.h.Refusal):
            fs.read('/state/data')
        (self.root / 'state').chmod(0o700)
        with self.assertRaises(self.h.Refusal):
            fs.write('/state/data', b'not ours', 0o600, exclusive=True)
        self.assertEqual(fs.read('/state/data'), b'original')

    def test_command_deadline_timeout_and_readonly_mode_cannot_mutate(self):
        import subprocess
        from unittest.mock import patch
        runner = self.h.CommandRunner(trust=lambda path: None)
        with self.assertRaises(self.h.Refusal):
            runner(['/sbin/route', '-n', 'add', '-host', self.h.TARGET, '-interface', 'utun12'])
        with patch.object(self.h.subprocess, 'run', side_effect=subprocess.TimeoutExpired('fixture', 8)):
            with self.assertRaises(self.h.Refusal):
                runner(['/sbin/route', '-n', 'get', '-inet', self.h.TARGET])
        expired = self.h.CommandRunner(trust=lambda path: None, seconds=-1)
        with patch.object(self.h.subprocess, 'run', side_effect=AssertionError('deadline must prevent dispatch')):
            with self.assertRaises(self.h.Refusal):
                expired(['/sbin/route', '-n', 'get', '-inet', self.h.TARGET])


class LaunchFixture(OSFixture):
    def __init__(self, helper):
        super().__init__(helper)
        self.loaded = False
        self.fail_stage = None

    def __call__(self, argv):
        if argv[:1] == ['/bin/launchctl']:
            self.calls.append(argv)
            if argv[1] == 'print':
                if not self.loaded:
                    raise self.h.CommandFailure(113)
                return 'system/' + self.h.LABEL + ' = {\n path = ' + self.h.PLIST + '\n program = ' + self.h.PYTHON + '\n}\n'
            self.events.append(('launchctl', list(argv)))
            if argv[1] == self.fail_stage:
                raise self.h.Refusal('injected launchctl failure')
            self.loaded = argv[1] == 'bootstrap'
            return ''
        if argv[:1] == ['/usr/bin/plutil']:
            self.calls.append(argv)
            return 'OK'
        return self.run_command(argv)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        import os
        import tempfile
        self.h = load('route_helper', ROOT / 'src/opikvm/workstation_route.py')
        self.temp = tempfile.TemporaryDirectory(dir=str(ROOT))
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for path in ['Library/PrivilegedHelperTools', 'Library/LaunchDaemons', 'Library/Application Support', 'private/var/db']:
            (self.root / path).mkdir(parents=True, mode=0o700)
        self.fs = self.h.TrustedFS(self.root, os.geteuid())
        self.os = LaunchFixture(self.h)
        self.source = (ROOT / 'src/opikvm/workstation_route.py').read_bytes()

    def installer(self):
        self.assertTrue((ROOT / 'scripts/install_macos_route.py').is_file(), 'installer missing')
        return load('route_installer', ROOT / 'scripts/install_macos_route.py')

    def test_revision2_installer_consumes_data_only_without_root_cli(self):
        import inspect
        installer = self.installer()
        self.assertIn('config', inspect.signature(installer.install).parameters,
                      'root installer must accept previously captured data')
        def root_command(argv):
            self.assertNotEqual(argv[0], self.h.TAILSCALE)
            return self.os(argv)
        self.assertEqual(installer.install(self.h, self.fs, root_command, self.source,
                                           fixture_config()), 'installed')
        installer.uninstall(self.h, self.fs, root_command)

    def test_revision2_archive_capture_is_bounded_strict_data_at_fixed_relative_path(self):
        from unittest.mock import patch
        installer = self.installer()
        self.assertTrue(hasattr(installer, 'load_capture'), 'fixed data-only archive reader missing')
        good = self.h.encoded(fixture_config())
        with patch.object(installer, 'read_trusted', return_value=good) as read:
            self.assertEqual(installer.load_capture(self.h), fixture_config())
        self.assertEqual(read.call_args.args[0], ROOT / 'route-compat-capture.json')
        for raw in (b' ' * 4097, b'{"version":1,"version":1}', b'[]',
                    self.h.encoded(dict(fixture_config(), command='/bin/sh')),
                    self.h.encoded(dict(fixture_config(), version=True)),
                    self.h.encoded(dict(fixture_config(), own_ips=[self.h.TARGET, self.h.PEER6])),
                    self.h.encoded(dict(fixture_config(), peer_id=fixture_config()['self_id'])),
                    b'__import__("os").system("false")', b'\xff'):
            with self.subTest(raw=raw[:40]), patch.object(installer, 'read_trusted', return_value=raw), \
                    self.assertRaises((self.h.Refusal, UnicodeError)):
                installer.load_capture(self.h)

    def test_revision2_root_entrypoint_loads_archive_data_without_vendor_trust(self):
        from unittest.mock import patch
        import contextlib
        import io
        import types
        installer = self.installer()
        trusted = []
        python_path = self.fs.path(self.h.PYTHON)
        python_path.parent.mkdir(parents=True, mode=0o700)
        python_path.write_bytes(b'fixture interpreter')
        self.os.trust = trusted.append
        with patch.object(installer.sys, 'platform', 'darwin'), \
                patch.object(installer.os, 'geteuid', return_value=0), \
                patch.object(installer.sys.stdin, 'isatty', return_value=True), \
                patch.object(installer.sys, 'flags', types.SimpleNamespace(isolated=1)), \
                patch.object(installer.sys, 'executable', self.h.PYTHON), \
                patch.object(installer, 'load_snapshot', return_value=(self.h, self.source)), \
                patch.object(installer, 'load_capture', return_value=fixture_config()) as capture, \
                patch.object(self.h, 'TrustedFS', return_value=self.fs), \
                patch.object(self.h, 'CommandRunner', return_value=self.os), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(installer.main(['install']), 0)
            capture.assert_called_once_with(self.h)
            self.assertEqual(installer.main(['uninstall']), 0)
            capture.assert_called_once_with(self.h)
        self.assertNotIn(self.h.TAILSCALE, trusted)
        self.assertFalse(any(argv[0] == self.h.TAILSCALE for argv in self.os.calls))

    def test_revision2_runtime_reports_only_route_despite_offline_same_ip_id_changes(self):
        from unittest.mock import patch
        import contextlib
        import io
        installer = self.installer()
        installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.os.calls.clear()
        self.os.status_text = status().replace('true', 'false').replace('nSynthetic', 'nChanged')
        out = io.StringIO()
        with patch.object(self.h, 'root_context', return_value=self.fs), \
                patch.object(self.h, 'CommandRunner', return_value=self.os), contextlib.redirect_stdout(out):
            self.assertEqual(self.h.main(['reconcile']), 0)
        report = json.loads(out.getvalue())
        self.assertEqual(report.get('proof'), 'kernel-route-and-pinned-own-ips-only')
        self.assertEqual(report.get('limitations'), ['offline-peer-not-detected', 'same-ip-node-id-change-not-detected'])
        self.assertIs(report.get('fresh_node_identity_verified'), False)
        self.assertIsNone(report.get('peer_online'))
        self.assertIs(report.get('server_authenticated'), False)
        self.assertIs(report.get('kvm_ready'), False)
        self.assertFalse(any(argv[0] == self.h.TAILSCALE for argv in self.os.calls))

    def test_install_writes_fixed_root_job_and_verifies_registration(self):
        import plistlib
        installer = self.installer()
        self.assertEqual(installer.install(self.h, self.fs, self.os, self.source, fixture_config()), 'installed')
        job = plistlib.loads(self.fs.read(self.h.PLIST))
        self.assertEqual(job['ProgramArguments'], [self.h.PYTHON, '-I', '-B', self.h.CODE, 'reconcile'])
        self.assertTrue(job['RunAtLoad'])
        self.assertEqual(job['StartInterval'], 15)
        self.assertEqual(job['UserName'], 'root')
        self.assertEqual(job['WorkingDirectory'], '/')
        self.assertNotIn('KeepAlive', job)
        manifest = self.h.verify_installation(self.fs)
        self.assertEqual(manifest['phase'], 'installed')
        self.assertEqual(self.h.load_record(self.fs)['phase'], 'owned')
        self.assertTrue(self.os.loaded)
        self.assertEqual(self.os.calls[-1], ['/bin/launchctl', 'print', 'system/' + self.h.LABEL])

    def test_uninstall_stops_verified_job_and_removes_only_own_route_resources(self):
        installer = self.installer()
        self.assertTrue(hasattr(installer, 'uninstall'), 'uninstaller missing')
        installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertEqual(installer.uninstall(self.h, self.fs, self.os), 'removed')
        self.assertFalse(self.os.loaded)
        self.assertEqual(self.os.current, route())
        for path in [self.h.CODE, self.h.PLIST, self.h.STATE_DIR, self.h.CONFIG_DIR]:
            self.assertFalse(self.fs.exists(path))
        self.assertTrue((self.root / 'Library/PrivilegedHelperTools').is_dir())

    def test_foreign_correct_route_survives_uninstall(self):
        installer = self.installer()
        self.assertTrue(hasattr(installer, 'uninstall'), 'uninstaller missing')
        self.os.current = route(interface='utun12', host=True)
        installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertIsNone(self.h.load_record(self.fs))
        installer.uninstall(self.h, self.fs, self.os)
        self.assertEqual(self.os.current, route(interface='utun12', host=True))
        self.assertFalse(any(e[0] == 'command' for e in self.os.events))

    def test_registration_failure_rolls_back_owned_route_and_created_resources(self):
        installer = self.installer()
        self.os.fail_stage = 'bootstrap'
        with self.assertRaisesRegex(self.h.Refusal, 'injected launchctl failure'):
            installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertEqual(self.os.current, route())
        self.assertFalse(self.os.loaded)
        for path in [self.h.CODE, self.h.PLIST, self.h.CONFIG_DIR, self.h.STATE_DIR]:
            self.assertFalse(self.fs.exists(path), path)

    def test_partial_file_stage_rolls_back_without_any_route_command(self):
        from unittest.mock import patch
        installer = self.installer()
        original = self.fs.write
        def fail_plist(path, *args, **kwargs):
            if path == self.h.PLIST:
                raise OSError('injected disk failure')
            return original(path, *args, **kwargs)
        with patch.object(self.fs, 'write', side_effect=fail_plist):
            with self.assertRaisesRegex(OSError, 'injected disk failure'):
                installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertFalse(any(e[0] == 'command' for e in self.os.events))
        for path in [self.h.CODE, self.h.PLIST, self.h.CONFIG_DIR, self.h.STATE_DIR]:
            self.assertFalse(self.fs.exists(path), path)

    def test_interposed_winner_at_first_mkdir_is_not_rolled_back_by_loser(self):
        from unittest.mock import patch
        installer = self.installer()
        mkdir = self.fs.mkdir
        winner = {}
        def interpose(path):
            if not winner:
                # Both invocations passed the absence checks. The winner
                # completes before the loser's first atomic creation attempt.
                with patch.object(self.fs, 'mkdir', side_effect=mkdir):
                    installer.install(self.h, self.fs, self.os, self.source, fixture_config())
                winner.update({p: self.fs.path(p).stat().st_ino for p in
                               (self.h.CODE, self.h.PLIST, self.h.CONFIG_DIR, self.h.STATE_DIR)})
            return mkdir(path)
        with patch.object(self.fs, 'mkdir', side_effect=interpose):
            with self.assertRaises(FileExistsError):
                installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertTrue(self.fs.exists(self.h.CODE),
                        'loser removed matching code created by winner')
        self.assertEqual(self.fs.read(self.h.CODE), self.source)
        self.assertEqual({p: self.fs.path(p).stat().st_ino for p in winner}, winner)
        self.assertTrue(self.os.loaded)
        self.assertEqual(self.h.verify_installation(self.fs)['phase'], 'installed')

    def test_staging_rollback_preserves_identical_foreign_inode(self):
        from unittest.mock import patch
        import contextlib
        import io
        installer = self.installer()
        write = self.fs.write
        replacement = []
        def interpose(path, *args, **kwargs):
            if path == self.h.PLIST:
                # Replace a successfully staged file with identical bytes.
                self.fs.remove(self.h.CODE)
                write(self.h.CODE, self.source, 0o600, exclusive=True)
                replacement.append(self.fs.path(self.h.CODE).stat().st_ino)
                raise OSError('primary stage failure')
            return write(path, *args, **kwargs)
        with patch.object(self.fs, 'write', side_effect=interpose), \
                contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaisesRegex(OSError, 'primary stage failure'):
            installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertTrue(self.fs.exists(self.h.CODE), 'matching bytes do not convey creation ownership')
        self.assertEqual(self.fs.path(self.h.CODE).stat().st_ino, replacement[0])
        self.assertTrue(self.fs.exists(self.h.CONFIG_DIR), 'retain admission barrier on unknown cleanup')
        self.assertEqual(self.os.events, [])

    def test_concurrent_uninstall_cannot_stop_installers_job(self):
        installer = self.installer()
        contender = []
        def run_command(argv):
            result = self.os(argv)
            if argv[:2] == ['/bin/launchctl', 'bootstrap']:
                with self.assertRaisesRegex(self.h.Refusal, 'operation is active'):
                    installer.uninstall(self.h, self.fs, self.os)
                contender.append(True)
                self.assertTrue(self.os.loaded, 'contender stopped job before acquiring lock')
            return result
        installer.install(self.h, self.fs, run_command, self.source, fixture_config())
        self.assertEqual(contender, [True])
        self.assertFalse(any(a[:2] == ['/bin/launchctl', 'bootout'] for a in self.os.calls))

    def test_staging_registration_and_rollback_share_one_lock(self):
        from unittest.mock import patch
        import contextlib
        installer = self.installer()
        locked = self.fs.locked
        releases = []
        @contextlib.contextmanager
        def trace_lock():
            with locked():
                yield
            releases.append(self.h.decode(self.fs.read(self.h.MANIFEST))['phase']
                            if self.fs.exists(self.h.STATE_DIR) and self.fs.exists(self.h.MANIFEST)
                            else 'removed')
        with patch.object(self.fs, 'locked', side_effect=trace_lock):
            installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertEqual(releases, ['installed'], 'ready staging exposed between lock acquisitions')
        installer.uninstall(self.h, self.fs, self.os)
        releases.clear()
        self.os.fail_stage = 'bootstrap'
        with patch.object(self.fs, 'locked', side_effect=trace_lock), \
                self.assertRaisesRegex(self.h.Refusal, 'injected launchctl failure'):
            installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertEqual(releases, [], 'lock body must propagate primary failure')

    def test_uninstall_releases_admission_last_and_does_not_touch_next_install(self):
        from unittest.mock import patch
        installer = self.installer()
        installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        rmdir = self.fs.rmdir
        admitted = []
        def interpose(path, *args, **kwargs):
            if path == self.h.CONFIG_DIR:
                for other in (self.h.CODE, self.h.PLIST, self.h.STATE_DIR):
                    self.assertFalse(self.fs.exists(other), 'admission released before teardown completed')
                result = rmdir(path, *args, **kwargs)
                installer.install(self.h, self.fs, self.os, self.source, fixture_config())
                admitted.append(True)
                return result
            return rmdir(path, *args, **kwargs)
        with patch.object(self.fs, 'rmdir', side_effect=interpose):
            self.assertEqual(installer.uninstall(self.h, self.fs, self.os), 'removed')
        self.assertEqual(admitted, [True])
        self.assertTrue(self.os.loaded)
        self.assertEqual(self.h.verify_installation(self.fs)['phase'], 'installed')

    def test_activation_rollback_preserves_identical_foreign_code_inode(self):
        import contextlib
        import io
        installer = self.installer()
        replacement = []
        def interpose(argv):
            if argv[:2] == ['/bin/launchctl', 'bootstrap']:
                self.fs.remove(self.h.CODE)
                self.fs.write(self.h.CODE, self.source, 0o600, exclusive=True)
                replacement.append(self.fs.token(self.h.CODE))
                raise self.h.Refusal('primary bootstrap failure')
            return self.os(argv)
        with contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaisesRegex(self.h.Refusal, 'primary bootstrap failure'):
            installer.install(self.h, self.fs, interpose, self.source, fixture_config())
        self.assertTrue(self.fs.exists(self.h.CODE), 'activation rollback adopted a matching foreign inode')
        self.assertEqual(self.fs.token(self.h.CODE), replacement[0])
        self.assertTrue(self.fs.exists(self.h.MANIFEST))
        self.assertTrue(self.fs.exists(self.h.CONFIG_DIR))

    def test_uninstall_preserves_same_bytes_replacement_after_verification(self):
        installer = self.installer()
        installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        replacement = []
        def interpose(argv):
            result = self.os(argv)
            if argv[:2] == ['/bin/launchctl', 'bootout']:
                self.fs.remove(self.h.CODE)
                self.fs.write(self.h.CODE, self.source, 0o600, exclusive=True)
                replacement.append(self.fs.token(self.h.CODE))
            return result
        with self.assertRaises(self.h.Refusal):
            installer.uninstall(self.h, self.fs, interpose)
        self.assertEqual(self.fs.token(self.h.CODE), replacement[0])
        self.assertTrue(self.fs.exists(self.h.MANIFEST))
        self.assertTrue(self.fs.exists(self.h.CONFIG_DIR))

    def test_uninstall_does_not_adopt_replaced_cleanup_journal(self):
        from unittest.mock import patch
        installer = self.installer()
        installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        cleanup = self.h.cleanup
        replacement = []
        def interpose(*args, **kwargs):
            result = cleanup(*args, **kwargs)
            content = self.fs.read(self.h.RECORD)
            self.fs.remove(self.h.RECORD)
            self.fs.write(self.h.RECORD, content, 0o600, exclusive=True)
            replacement.append(self.fs.token(self.h.RECORD))
            return result
        with patch.object(self.h, 'cleanup', side_effect=interpose), self.assertRaises(self.h.Refusal):
            installer.uninstall(self.h, self.fs, self.os)
        self.assertEqual(self.fs.token(self.h.RECORD), replacement[0])
        self.assertTrue(self.fs.exists(self.h.MANIFEST))

    def test_foreign_exclusive_publication_is_not_creation_ownership(self):
        from unittest.mock import patch
        import contextlib
        import io
        installer = self.installer()
        write = self.fs.write
        foreign = []
        def interpose(path, *args, **kwargs):
            if path == self.h.CODE:
                write(path, self.source, 0o600, exclusive=True)
                foreign.append(self.fs.token(path))
            return write(path, *args, **kwargs)
        with patch.object(self.fs, 'write', side_effect=interpose), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(self.h.Refusal):
            installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertEqual(self.fs.token(self.h.CODE), foreign[0])
        self.assertTrue(self.fs.exists(self.h.CONFIG_DIR))
        self.assertEqual(self.os.events, [])

    def test_publication_sync_failure_retains_unknown_file_and_primary_error(self):
        from unittest.mock import patch
        import contextlib
        import io
        installer = self.installer()
        sync = self.fs.sync_parent
        def interpose(path):
            if path == self.h.CODE:
                raise OSError('primary publication sync failure')
            return sync(path)
        with patch.object(self.fs, 'sync_parent', side_effect=interpose), \
                contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaisesRegex(OSError, 'primary publication sync failure'):
            installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertEqual(self.fs.read(self.h.CODE), self.source)
        self.assertTrue(self.fs.exists(self.h.CONFIG_DIR))
        self.assertTrue(self.fs.exists(self.h.STATE_DIR))
        self.assertEqual(self.os.events, [])

    def test_interposed_foreign_state_directory_is_not_removed(self):
        from unittest.mock import patch
        import contextlib
        import io
        installer = self.installer()
        mkdir = self.fs.mkdir
        foreign = []
        def interpose(path):
            if path == self.h.STATE_DIR:
                foreign.append(mkdir(path))
            return mkdir(path)
        with patch.object(self.fs, 'mkdir', side_effect=interpose), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(FileExistsError):
            installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertEqual(self.fs.token(self.h.STATE_DIR, directory=True), foreign[0])
        self.assertTrue(self.fs.exists(self.h.CONFIG_DIR))
        self.assertEqual(self.os.events, [])

    def test_directory_sync_failure_retains_unknown_creation(self):
        from unittest.mock import patch
        import contextlib
        import io
        installer = self.installer()
        sync = self.fs.sync_parent
        def interpose(path):
            if path == self.h.STATE_DIR:
                raise OSError('primary directory sync failure')
            return sync(path)
        with patch.object(self.fs, 'sync_parent', side_effect=interpose), \
                contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaisesRegex(OSError, 'primary directory sync failure'):
            installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertTrue(self.fs.exists(self.h.STATE_DIR))
        self.assertTrue(self.fs.exists(self.h.CONFIG_DIR))
        self.assertEqual(self.os.events, [])

    def test_real_process_uninstall_contender_is_nonblocking_and_has_no_side_effects(self):
        import subprocess
        import sys
        installer = self.installer()
        installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        script = '''import importlib.util, os, sys
spec = importlib.util.spec_from_file_location('fixtures', sys.argv[1])
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)
h = t.load('helper', t.ROOT / 'src/opikvm/workstation_route.py')
i = t.load('installer', t.ROOT / 'scripts/install_macos_route.py')
fs = h.TrustedFS(sys.argv[2], os.geteuid())
runner = t.LaunchFixture(h)
try:
    i.uninstall(h, fs, runner)
except h.Refusal as error:
    assert str(error) == 'another compatibility operation is active', str(error)
    assert runner.calls == [], runner.calls
    print('contender refused without commands')
else:
    raise AssertionError('contender entered active operation')
'''
        with self.fs.locked():
            result = subprocess.run([sys.executable, '-I', '-B', '-c', script,
                                     str(ROOT / 'tests/test_workstation_route.py'), str(self.root)],
                                    capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'contender refused without commands')
        self.assertTrue(self.os.loaded)
        self.assertEqual(self.h.verify_installation(self.fs)['phase'], 'installed')

    def test_stale_uninstall_cannot_adopt_next_generation_before_lock_open(self):
        from unittest.mock import patch
        import contextlib
        installer = self.installer()
        installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        locked = self.fs.locked
        replacement = []
        @contextlib.contextmanager
        def interpose():
            with patch.object(self.fs, 'locked', side_effect=locked):
                installer.uninstall(self.h, self.fs, self.os)
                installer.install(self.h, self.fs, self.os, self.source, fixture_config())
            replacement.append(self.fs.token(self.h.CONFIG_DIR, directory=True))
            with locked():
                yield
        with patch.object(self.fs, 'locked', side_effect=interpose), self.assertRaises(self.h.Refusal):
            installer.uninstall(self.h, self.fs, self.os)
        self.assertEqual(self.fs.token(self.h.CONFIG_DIR, directory=True), replacement[0])
        self.assertEqual(self.h.verify_installation(self.fs)['phase'], 'installed')
        self.assertTrue(self.os.loaded)

    def test_persisted_journal_runtime_recovers_three_startups_then_cleans_new_route(self):
        from unittest.mock import patch
        import contextlib
        import io
        self.installer().install(self.h, self.fs, self.os, self.source, fixture_config())
        self.os.current = route()
        self.os.name = 'utun27'
        self.os.boot = 'BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB'
        self.os.host_entries.clear()
        self.os.events.clear()
        output = io.StringIO()
        with patch.object(self.h, 'root_context', return_value=self.fs), \
                patch.object(self.h, 'CommandRunner', return_value=self.os), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            for _ in range(3):
                self.assertEqual(self.h.main(['reconcile']), 0)
            self.assertEqual(self.h.load_record(self.fs)['boot'], self.os.boot)
            self.assertEqual(self.h.load_record(self.fs)['incarnation'], self.os.generations['utun27'])
            self.assertEqual(self.h.main(['cleanup']), 0)
        self.assertEqual([e[1][2:] for e in self.os.events if e[0] == 'command'],
                         [['add', '-host', self.h.TARGET, '-interface', 'utun27'],
                          ['delete', '-host', self.h.TARGET, '-interface', 'utun27']])
        self.assertEqual(self.h.load_record(self.fs)['phase'], 'absent')
        self.assertNotIn(self.os.boot, output.getvalue())
        self.assertFalse(any(argv[0] == self.h.TAILSCALE for argv in self.os.calls))

    def test_installer_cli_refuses_user_source_and_linux_before_loading_code(self):
        from unittest.mock import patch
        import contextlib
        import io
        installer = self.installer()
        self.assertTrue(hasattr(installer, 'main'), 'trusted installer entrypoint missing')
        for platform in ['linux', 'darwin']:
            with self.subTest(platform=platform), patch.object(installer.sys, 'platform', platform), \
                    patch.object(installer, 'load_snapshot', side_effect=AssertionError('must not load mutable code')) as snapshot, \
                    patch.object(installer.os, 'geteuid', return_value=501), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(installer.main(['install']), 1)
                snapshot.assert_not_called()

    def test_installer_snapshot_uses_file_relative_path_without_user_imports(self):
        installer = self.installer()
        self.assertTrue(hasattr(installer, 'load_snapshot'), 'snapshot loader missing')
        from unittest.mock import patch
        with patch.object(installer, 'read_trusted', side_effect=PermissionError('untrusted fixture archive')) as read, self.assertRaises(PermissionError):
            installer.load_snapshot()
        self.assertEqual(read.call_args.args[0], ROOT / 'scripts/install_macos_route.py')

    def test_uninstall_refuses_unknown_directory_content_without_erasing_evidence(self):
        installer = self.installer()
        installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.fs.write(self.h.CONFIG_DIR + '/foreign.json', b'{}', 0o600, exclusive=True)
        self.os.events.clear()
        with self.assertRaises((self.h.Refusal, OSError)):
            installer.uninstall(self.h, self.fs, self.os)
        for path in [self.h.CODE, self.h.PLIST, self.h.CONFIG, self.h.MANIFEST]:
            self.assertTrue(self.fs.exists(path), path)
        self.assertEqual(self.os.events, [])

    def test_rollback_never_removes_independently_changed_installed_code(self):
        import contextlib
        import io
        installer = self.installer()
        original = self.os.__call__
        def change_on_bootstrap(argv):
            if argv[:2] == ['/bin/launchctl', 'bootstrap']:
                self.fs.write(self.h.CODE, b'# independent owner change\n', 0o600)
                raise self.h.Refusal('primary bootstrap failure')
            return original(argv)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaisesRegex(self.h.Refusal, 'primary bootstrap failure'):
            installer.install(self.h, self.fs, change_on_bootstrap, self.source, fixture_config())
        self.assertTrue(self.fs.exists(self.h.CODE))
        self.assertEqual(self.fs.read(self.h.CODE), b'# independent owner change\n')
        self.assertTrue(self.fs.exists(self.h.MANIFEST))

    def test_uncertain_mutation_keeps_evidence_and_never_blindly_rolls_back(self):
        import contextlib
        import io
        installer = self.installer()
        self.os.failure = self.h.Refusal('injected unknown add outcome')
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaisesRegex(self.h.Refusal, 'injected unknown add outcome'):
            installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertEqual(self.h.load_record(self.fs)['phase'], 'uncertain')
        self.assertTrue(self.fs.exists(self.h.MANIFEST))
        commands = [event[1] for event in self.os.events if event[0] == 'command']
        self.assertEqual([argv[2] for argv in commands], ['add'])
        self.assertFalse(self.os.loaded)

    def test_unknown_existing_resources_and_foreign_job_are_never_adopted(self):
        installer = self.installer()
        self.fs.write(self.h.CODE, b'foreign', 0o600, exclusive=True)
        with self.assertRaises(self.h.Refusal):
            installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertEqual(self.fs.read(self.h.CODE), b'foreign')
        self.assertEqual(self.os.calls, [])
        self.fs.remove(self.h.CODE)
        self.os.loaded = True
        with self.assertRaises(self.h.Refusal):
            installer.install(self.h, self.fs, self.os, self.source, fixture_config())
        self.assertFalse(self.fs.exists(self.h.CONFIG_DIR))
        self.assertFalse(self.os.events)


if __name__ == '__main__':
    unittest.main()
