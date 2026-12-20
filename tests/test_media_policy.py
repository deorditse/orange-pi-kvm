import unittest
from dataclasses import FrozenInstanceError


class MediaPolicyTests(unittest.TestCase):
    def test_confirmed_peer_reflexive_udp_is_not_a_relay(self):
        try:
            verdict = self.validate(self.selected(remote_type='prflx'))
        except ValueError:
            self.fail('Actual confirmed tailnet peer-reflexive UDP was incorrectly rejected as non-direct')
        self.assertEqual(verdict.transport, 'direct-tailnet-udp')
        self.assertEqual(verdict.underlay, 'unknown')
        for changes in ({'protocol':'tcp'}, {'udp_confirmed':False},
                        {'tailnet_direct_confirmed':False}, {'remote_address':'100.64.0.9'},
                        {'remote_address':'8.8.8.8'}, {'remote_type':'srflx'},
                        {'remote_type':'relay'}, {'local_type':'prflx'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.validate(self.selected(**{'remote_type':'prflx', **changes}))

    def selected(self, **changes):
        value = dict(protocol='udp', local_address='100.88.127.40',
                     remote_address='100.119.81.83', local_port=8189,
                     remote_port=40000, local_type='host', remote_type='host',
                     state='succeeded', nominated=True, udp_confirmed=True,
                     tailnet_direct_confirmed=True)
        value.update(changes)
        return value

    def validate(self, selected, **changes):
        from opikvm.media_policy import validate_direct_transport
        args = dict(expected_local='100.88.127.40', expected_peer='100.119.81.83')
        args.update(changes)
        return validate_direct_transport(selected, **args)

    def test_strict_direct_accepts_only_confirmed_udp_without_underlay_claim(self):
        from dataclasses import FrozenInstanceError
        verdict = self.validate(self.selected())
        self.assertEqual(verdict.transport, 'direct-tailnet-udp')
        self.assertEqual(verdict.underlay, 'unknown')
        self.assertEqual(self.validate(self.selected(), underlay='managed-vpn').underlay, 'managed-vpn')
        with self.assertRaises(FrozenInstanceError):
            verdict.underlay = 'no-vpn'
        for field, value in [('protocol', 'tcp'), ('remote_type', 'relay'),
                             ('local_type', 'srflx'), ('udp_confirmed', False),
                             ('tailnet_direct_confirmed', False), ('state', 'checking'),
                             ('nominated', False)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.validate(self.selected(**{field: value}))

    def test_strict_addresses_require_exact_authorized_tailnet_endpoints(self):
        for field in ('local_address', 'remote_address'):
            for address in ('8.8.8.8', '192.168.0.2', '127.0.0.1', '0.0.0.0',
                            '100.64.0.9', '100.128.0.1', '100.063.1.1', '100.88.127.40:8189',
                            '::1', '::ffff:100.119.81.83', 'host.local', 'x'*10000,
                            True, 123, None, [], {}, '100.119.81.83\n'):
                with self.subTest(field=field, address=repr(address)[:60]), self.assertRaises(ValueError):
                    self.validate(self.selected(**{field: address}))
        for name in ('expected_local', 'expected_peer'):
            for address in ('8.8.8.8', None, True, [], '100.119.81.83 '):
                with self.subTest(name=name, address=address), self.assertRaises(ValueError):
                    self.validate(self.selected(), **{name: address})

    def test_strict_schema_rejects_malformed_types_overflow_and_no_vpn_claim(self):
        for selected in (None, True, 1, [], 'udp', {}, {**self.selected(), 'extra': 1}):
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                self.validate(selected)
        for field in ('nominated', 'udp_confirmed', 'tailnet_direct_confirmed'):
            for value in (1, 0, 'true', [], None):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.validate(self.selected(**{field: value}))
        for field in ('local_port', 'remote_port'):
            for value in (True, 0, -1, 65536, 2**100, 8.5, '8189', None):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.validate(self.selected(**{field: value}))
        for underlay in ('no-vpn', 'direct', True, None, [], {}):
            with self.subTest(underlay=underlay), self.assertRaises(ValueError):
                self.validate(self.selected(), underlay=underlay)
        for field in ('protocol', 'state', 'local_type', 'remote_type'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.validate(self.selected(**{field: []}))

    def test_scale_preserves_aspect_inside_even_encoder_canvas(self):
        from opikvm.media_policy import fitted_size
        self.assertEqual(fitted_size('480p15', 1920, 1080), (852, 480))
        self.assertEqual(fitted_size('720p15', 1024, 768), (960, 720))
        self.assertEqual(fitted_size('720p20', 768, 1024), (540, 720))
        for value in (True, 0, -1, 1.5, '1920', 2**63, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                fitted_size('480p15', value, 1080)
        for key in ('unknown', None, True, [], {}):
            with self.subTest(key=key), self.assertRaises(ValueError):
                fitted_size(key, 1920, 1080)

    def test_allowed_profiles_are_immutable_speed_first_output_rates(self):
        from opikvm.media_policy import PROFILES, DEFAULT_PROFILE
        self.assertEqual(DEFAULT_PROFILE, '480p15')
        self.assertEqual([(k, v.width, v.height, v.fps, v.bitrate_bps) for k, v in PROFILES.items()], [
            ('480p15', 854, 480, 15, 500000),
            ('720p15', 1280, 720, 15, 1000000),
            ('720p20', 1280, 720, 20, 2000000)])
        with self.assertRaises(TypeError):
            PROFILES['other'] = PROFILES[DEFAULT_PROFILE]
        with self.assertRaises(FrozenInstanceError):
            PROFILES[DEFAULT_PROFILE].fps = 30
