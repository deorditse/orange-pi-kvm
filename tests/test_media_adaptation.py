import unittest


class MediaAdaptationTests(unittest.TestCase):
    def test_marginal_headroom_never_upgrades_and_neutral_feedback_resets_stability(self):
        from opikvm.media_adaptation import ProfileController
        now = [0]
        controller = ProfileController(clock_ns=lambda: now[0])
        good = dict(available_bitrate_bps=4000000, loss_ppm=0,
                    rtt_ms=50, jitter_buffer_ms=20, pending_bytes=0)
        for second in range(41):
            now[0] = second * 1000000000
            self.assertEqual(controller.observe(**dict(good, available_bitrate_bps=1499999)), '480p15')
        for second in range(41, 61):
            now[0] = second * 1000000000
            self.assertEqual(controller.observe(**good), '480p15')
        now[0] = 61 * 1000000000
        self.assertEqual(controller.observe(**good), '720p15')
        for second in range(62, 82):
            now[0] = second * 1000000000
            self.assertEqual(controller.observe(**dict(good, loss_ppm=20000)), '720p15')
        for second in range(82, 102):
            now[0] = second * 1000000000
            self.assertEqual(controller.observe(**good), '720p15')
        now[0] = 102 * 1000000000
        self.assertEqual(controller.observe(**good), '720p20')

    def test_invalid_or_backward_clock_cannot_grant_upgrade_credit(self):
        from opikvm.media_adaptation import ProfileController
        good = dict(available_bitrate_bps=4000000, loss_ppm=0,
                    rtt_ms=50, jitter_buffer_ms=20, pending_bytes=0)
        for value in (True, None, [], {}, '1', 1.0, -1, 2**63, 17*1000000000):
            with self.subTest(value=repr(value)):
                now = [0]
                controller = ProfileController(clock_ns=lambda: now[0])
                for second in range(19):
                    now[0] = second * 1000000000
                    controller.observe(**good)
                now[0] = value
                with self.assertRaises(ValueError):
                    controller.observe(**good)
                for second in range(19, 39):
                    now[0] = second * 1000000000
                    self.assertEqual(controller.observe(**good), '480p15')
                now[0] = 39 * 1000000000
                self.assertEqual(controller.observe(**good), '720p15')
        for clock in (None, True, 1, [], {}):
            with self.subTest(clock=repr(clock)), self.assertRaises(ValueError):
                ProfileController(clock_ns=clock)

    def test_invalid_feedback_is_rejected_and_discards_upgrade_credit(self):
        from opikvm.media_adaptation import ProfileController
        good = dict(available_bitrate_bps=4000000, loss_ppm=0,
                    rtt_ms=50, jitter_buffer_ms=20, pending_bytes=0)
        maxima = dict(available_bitrate_bps=100000000, loss_ppm=1000000,
                      rtt_ms=60000, jitter_buffer_ms=60000, pending_bytes=16*1024*1024)
        for field in good:
            for value in (True, False, None, [], {}, '1', 1.0, float('nan'),
                          float('inf'), -1, maxima[field] + 1, 2**64):
                with self.subTest(field=field, value=repr(value)):
                    now = [0]
                    controller = ProfileController(clock_ns=lambda: now[0])
                    for second in range(19):
                        now[0] = second * 1000000000
                        controller.observe(**good)
                    now[0] = 19 * 1000000000
                    with self.assertRaises(ValueError):
                        controller.observe(**dict(good, **{field: value}))
                    for second in range(20, 40):
                        now[0] = second * 1000000000
                        self.assertEqual(controller.observe(**good), '480p15')
                    now[0] = 40 * 1000000000
                    self.assertEqual(controller.observe(**good), '720p15')

    def test_missing_samples_do_not_count_as_stable_headroom(self):
        from opikvm.media_adaptation import ProfileController
        now = [0]
        controller = ProfileController(clock_ns=lambda: now[0])
        good = dict(available_bitrate_bps=4000000, loss_ppm=0,
                    rtt_ms=50, jitter_buffer_ms=20, pending_bytes=0)
        controller.observe(**good)
        now[0] = 21 * 1000000000
        self.assertEqual(controller.observe(**good), '480p15')
        for second in range(22, 41):
            now[0] = second * 1000000000
            self.assertEqual(controller.observe(**good), '480p15')
        now[0] = 41 * 1000000000
        self.assertEqual(controller.observe(**good), '720p15')

    def test_congestion_downgrades_with_five_second_switch_floor(self):
        from opikvm.media_adaptation import ProfileController
        good = dict(available_bitrate_bps=4000000, loss_ppm=0,
                    rtt_ms=50, jitter_buffer_ms=20, pending_bytes=0)
        for field, value in (('pending_bytes', 1), ('loss_ppm', 30000),
                             ('rtt_ms', 400), ('jitter_buffer_ms', 200),
                             ('available_bitrate_bps', 100000)):
            with self.subTest(field=field):
                now = [0]
                controller = ProfileController(clock_ns=lambda: now[0])
                for second in range(41):
                    now[0] = second * 1000000000
                    controller.observe(**good)
                self.assertEqual(controller.profile, '720p20')
                bad = dict(good, **{field: value})
                for second in range(41, 45):
                    now[0] = second * 1000000000
                    self.assertEqual(controller.observe(**bad), '720p20')
                for second in range(45, 50):
                    now[0] = second * 1000000000
                    self.assertEqual(controller.observe(**bad), '720p15')
                for second in range(50, 61):
                    now[0] = second * 1000000000
                    self.assertEqual(controller.observe(**bad), '480p15')

    def test_upgrades_one_step_after_twenty_seconds_of_measured_headroom(self):
        from opikvm.media_adaptation import ProfileController
        now = [0]
        controller = ProfileController(clock_ns=lambda: now[0])
        good = dict(available_bitrate_bps=4000000, loss_ppm=0,
                    rtt_ms=50, jitter_buffer_ms=20, pending_bytes=0)
        for second in range(20):
            now[0] = second * 1000000000
            self.assertEqual(controller.observe(**good), '480p15')
        now[0] = 20 * 1000000000
        self.assertEqual(controller.observe(**good), '720p15')
        for second in range(21, 40):
            now[0] = second * 1000000000
            self.assertEqual(controller.observe(**good), '720p15')
        now[0] = 40 * 1000000000
        self.assertEqual(controller.observe(**good), '720p20')
        for second in range(41, 101):
            now[0] = second * 1000000000
            self.assertEqual(controller.observe(**good), '720p20')

    def test_controller_starts_at_lowest_approved_profile(self):
        from opikvm.media_adaptation import ProfileController
        controller = ProfileController(clock_ns=lambda: 0)
        self.assertEqual(controller.profile, '480p15')
