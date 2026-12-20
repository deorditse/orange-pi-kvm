"""Native public TLS evidence fixtures; ownership mocked only here."""
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
DOMAIN = 'orangepizero2w.taila06ad9.ts.net'
BOOT = '12345678-1234-4234-8234-123456789abc'

class TLSStatusTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('opikvm.tls_status'), 'public TLS reader is missing')
        from opikvm import tls_status as tls
        self.tls = tls
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        directory = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.path = Path(directory) / 'status.json'
        self.value = dict(version=1, phase='ready', domain=DOMAIN, fingerprint='a'*64,
                          not_after=2000, activated_at=900, boot_id=BOOT)
        self.bad_uid = False; self.bad_parent = False
        self.bad_parent_uid = False; self.bad_file_type = False
        real = os.fstat
        def owned(fd):
            value = real(fd); directory = stat.S_ISDIR(value.st_mode)
            return SimpleNamespace(st_uid=(1000 if (self.bad_parent_uid if directory else self.bad_uid) else 0),
                st_mode=((stat.S_IFDIR | (0o777 if self.bad_parent else 0o755)) if directory else
                         (stat.S_IFIFO | 0o644) if self.bad_file_type else value.st_mode), st_size=value.st_size)
        for p in (patch.object(tls, 'STATUS_PATH', self.path), patch.object(tls.os, 'fstat', side_effect=owned),
                  patch.object(tls.time, 'time', return_value=1000), patch.object(tls, '_boot_id', return_value=BOOT)):
            self.stack.enter_context(p)
        self.write()

    def write(self):
        self.path.write_text(json.dumps(self.value)); self.path.chmod(0o644)

    def read(self, domain=DOMAIN, connected=True):
        return self.tls.read_tls_status(domain, connected)

    def test_root_activation_is_bound_to_own_domain_and_boot(self):
        self.assertEqual(self.read(), dict(ready=True, domain=DOMAIN, expires_at=2000, phase='ready', error=None))

    def test_untrusted_or_stale_evidence_never_projects_readiness(self):
        invalid = [('version', True), ('version', 2), ('phase', 'unknown'), ('phase', []),
                   ('domain', 'peer.tail.ts.net'), ('domain', 'https://'+DOMAIN), ('domain', DOMAIN+'.'),
                   ('fingerprint', 'A'*64), ('fingerprint','a'*63), ('not_after',1000), ('not_after',True),
                   ('not_after',float('inf')), ('activated_at',1001), ('activated_at',True),
                   ('activated_at',-1), ('boot_id','not-a-uuid'), ('boot_id','22345678-1234-4234-8234-123456789abc'),
                   ('retry_at',True), ('retry_at',10**30), ('error','<secret tool output>')]
        baseline = self.value.copy()
        for field,value in invalid:
            with self.subTest(field=field,value=value):
                self.value = dict(baseline, **{field:value}); self.write()
                self.assertFalse(self.read()['ready'])
        for field in baseline:
            with self.subTest(missing=field):
                self.value=baseline.copy(); del self.value[field]; self.write()
                self.assertFalse(self.read()['ready'])
        self.value=baseline; self.write()
        for domain in (None, '', 'peer.tail.ts.net', 'https://'+DOMAIN, DOMAIN+'.', [], 123):
            self.assertFalse(self.read(domain)['ready'])
        for connected in (False, 'true', 1, None): self.assertFalse(self.read(connected=connected)['ready'])

    def test_file_and_each_parent_must_be_root_trusted_and_not_symlinks(self):
        for field in ('bad_uid','bad_parent','bad_parent_uid','bad_file_type'):
            setattr(self,field,True)
            self.assertFalse(self.read()['ready'],field)
            setattr(self,field,False)
        for mode in (0o666,0o664,0o600):
            self.path.chmod(mode); self.assertFalse(self.read()['ready'])
        self.path.chmod(0o644)
        target=self.path.with_name('target'); self.path.rename(target); self.path.symlink_to(target)
        self.assertFalse(self.read()['ready'])
        self.path.unlink(); self.path=target
        # A symlink in an ancestor must also fail, even to a trusted directory.
        link=target.parent/'linked'; link.symlink_to(target.parent, target_is_directory=True)
        with patch.object(self.tls,'STATUS_PATH',link/'target'): self.assertFalse(self.read()['ready'])

    def test_missing_oversized_and_malformed_public_files_fail_closed(self):
        for raw in ('{', '[]', 'null', '"value"', ' '*20000,
                    '{"version":1,"version":1}', json.dumps(dict(self.value, unexpected='private'))):
            self.path.write_text(raw); self.assertFalse(self.read()['ready'])
        self.path.unlink(); self.assertFalse(self.read()['ready'])

    def test_controlled_waiting_failure_and_renewing_are_not_active(self):
        for phase in ('waiting','failed','renewing'):
            self.value=dict(version=1,phase=phase,domain=DOMAIN,error='preparation_failed',retry_at=1500)
            self.write(); result=self.read()
            self.assertFalse(result['ready']); self.assertEqual(result['phase'],phase)
            self.assertEqual(result['domain'],DOMAIN); self.assertIsNone(result['expires_at'])
            self.assertEqual(result['error'],'preparation_failed')

    def test_actual_lifecycle_failure_records_preserve_controlled_reasons(self):
        import test_tls_lifecycle as fixtures
        fixture = fixtures.LifecycleTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        engine = fixture.engine()
        with patch.object(self.tls, 'STATUS_PATH', engine.state / 'status.json'):
            for phase, error in (('waiting', 'consent_required'), ('waiting', 'daemon_unavailable'),
                                 ('failed', 'state_invalid'), ('failed', 'rollback_failed')):
                with self.subTest(error=error):
                    engine.publish(phase, error)
                    result = self.read()
                    self.assertFalse(result['ready'])
                    self.assertEqual(result['phase'], phase)
                    self.assertEqual(result['error'], error)
                    self.assertEqual(result['domain'], DOMAIN)

    def test_tailscale_prefers_only_activated_own_dns_and_preserves_ip_diagnostics(self):
        from opikvm.tailscale import TailscaleClient
        data={'BackendState':'Running','TailscaleIPs':['100.99.0.40'],
              'Self':{'DNSName':DOMAIN+'.','TailscaleIPs':['fd7a:115c:a1e0::1234']}}
        def runner(*args, **kwargs):
            return subprocess.CompletedProcess(args,0,json.dumps(data),'')
        client=TailscaleClient(runner)
        status=client.status()
        self.assertEqual(status['dashboard_url'],'https://'+DOMAIN+'/')
        self.assertTrue(status.get('tls',{}).get('ready'))
        self.assertEqual(status['own_ips'],['100.99.0.40','fd7a:115c:a1e0::1234'])
        self.value['not_after']=999; self.write()
        status=client.status(); self.assertFalse(status['tls']['ready'])
        self.assertEqual(status['dashboard_url'],'https://100.99.0.40/')
        self.value['not_after']=2000; self.write()
        for dns in ('peer.tail.ts.net',DOMAIN+'..','https://'+DOMAIN):
            data['Self']['DNSName']=dns
            self.assertFalse(client.status()['tls']['ready'])
        data['Self']['DNSName']=DOMAIN+'.'; data['BackendState']='Stopped'
        self.assertFalse(client.status()['tls']['ready']); self.assertIsNone(client.status()['dashboard_url'])
        def failed(*args, **kwargs): raise OSError('fixture')
        self.assertFalse(TailscaleClient(failed).status().get('tls',{}).get('ready',True))

if __name__ == '__main__': unittest.main()
