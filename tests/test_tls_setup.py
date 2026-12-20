"""TLS setup gate uses the existing runtime owner and process-local latch."""
import unittest
from unittest.mock import patch
import test_connection_setup as legacy
from opikvm.api import access, runtime

class TLSSetupTests(unittest.TestCase):
    make_client = legacy.ConnectionSetupTests.make_client
    setUp = legacy.ConnectionSetupTests.setUp

    def test_initial_verification_waits_for_root_tls_without_revoking_verified_lan(self):
        running={'state':'Running','connected':True,'own_ips':['100.99.0.40'],
                 'tls':{'ready':False,'phase':'waiting'}}
        with patch.object(runtime.network,'status',return_value={'mode':'other','state':'connected'}), \
             patch.object(runtime.network,'lan_ready',return_value=True), \
             patch.object(runtime.tailscale,'status',return_value=running) as tailnet:
            before=self.store.path.read_bytes()
            response=self.client.post('/api/setup/verify',headers=self.headers,json={'tls':{'ready':True}})
            self.assertEqual(response.status_code,409)
            self.assertIn('HTTPS',response.json()['detail'])
            self.assertIsNone(runtime.verified_generation)
            running['tls']={'ready':True}
            response=self.client.post('/api/setup/verify',headers=self.headers,json={})
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.json()['setup']['tls_ready'])
            self.assertEqual(self.store.path.read_bytes(),before)
            generation=runtime.verified_generation
            tailnet.return_value={'state':'Stopped','connected':False,'tls':{'ready':False,'error':'expired'}}
            status=self.client.get('/api/setup/status',headers=self.headers).json()
            self.assertTrue(status['setup']['complete']); self.assertFalse(status['setup']['tls_ready'])
            self.assertEqual(self.client.get('/api/settings',headers=self.headers).status_code,200)
            self.assertEqual(runtime.verified_generation,generation)
            runtime.verified_generation=None
            self.assertEqual(self.client.get('/api/settings',headers=self.headers).status_code,403)

    def test_non_boolean_or_missing_tls_cannot_verify(self):
        with patch.object(runtime.network,'status',return_value={'mode':'other','state':'connected'}), \
             patch.object(runtime.network,'lan_ready',return_value=True), \
             patch.object(runtime.tailscale,'status') as tailnet:
            for tls in (None, {}, {'ready':'true'}, {'ready':1}, [], True):
                tailnet.return_value={'state':'Running','connected':True,'own_ips':['100.99.0.40'],'tls':tls}
                self.assertEqual(self.client.post('/api/setup/verify',headers=self.headers).status_code,409)
                self.assertIsNone(runtime.verified_generation)

    # Existing boundary regressions execute unchanged against the TLS-gated app.
    test_unverified_websocket_is_denied_before_input_claim = legacy.ConnectionSetupTests.test_unverified_websocket_is_denied_before_input_claim
    test_non_setup_aliases_stream_and_administration_are_all_denied = legacy.ConnectionSetupTests.test_non_setup_aliases_stream_and_administration_are_all_denied
    test_normal_password_mutation_cannot_bypass_unverified_settings = legacy.ConnectionSetupTests.test_normal_password_mutation_cannot_bypass_unverified_settings

    def test_tls_ready_does_not_bypass_origin_csrf_or_generation(self):
        login=self.client.post('/api/auth/login',headers={'Origin':'https://testserver'},
            json={'username':'owner','password':'LOCAL-test-password'}).json()
        good={'Origin':'https://testserver','X-CSRF-Token':login['csrf_token']}
        running={'state':'Running','connected':True,'own_ips':['100.99.0.40'],'tls':{'ready':True}}
        with patch.object(runtime.network,'status',return_value={'mode':'other','state':'connected'}), \
             patch.object(runtime.network,'lan_ready',return_value=True), \
             patch.object(runtime.tailscale,'status',return_value=running) as tailnet:
            for headers in ({},{'Origin':'https://testserver'},{**good,'Origin':'https://evil.example'},
                            {**good,'X-CSRF-Token':'invalid'}):
                self.assertEqual(self.client.post('/api/setup/verify',headers=headers).status_code,403)
                self.assertIsNone(runtime.verified_generation)
            def rotated():
                self.store.complete_onboarding('next-owner','LOCAL-next-password','test-kvm')
                return running
            tailnet.side_effect=rotated
            self.assertEqual(self.client.post('/api/setup/verify',headers=good).status_code,409)
            self.assertIsNone(runtime.verified_generation)

if __name__ == '__main__': unittest.main()
