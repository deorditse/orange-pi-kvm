"""USB transport fault injection; never opens a physical HID device."""
import errno
import sys
import time
import unittest
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from opikvm.hid import HIDWriter, HIDUnavailable, Keyboard, Mouse, HIDController


class HIDBackpressureTests(unittest.TestCase):
    def test_cad_neutralizes_previous_failed_release_before_new_press(self):
        keyboard = Keyboard('/fixture')
        with patch.object(keyboard.writer, 'write', side_effect=[None, HIDUnavailable('busy')]):
            with self.assertRaises(HIDUnavailable):
                keyboard.ctrl_alt_delete()
        with patch.object(keyboard.writer, 'write') as write:
            keyboard.ctrl_alt_delete()
            self.assertEqual([call.args[0] for call in write.call_args_list], [bytes(8), bytes([5, 0, 0x4c, 0, 0, 0, 0, 0]), bytes(8)])

    def test_failed_cad_press_still_attempts_neutral_cleanup(self):
        keyboard = Keyboard('/fixture')
        with patch.object(keyboard.writer, 'write'):
            keyboard.event('KeyA', True)
        with patch.object(keyboard.writer, 'write', side_effect=[HIDUnavailable('offline'), None]) as write:
            with self.assertRaises(HIDUnavailable):
                keyboard.ctrl_alt_delete()
            self.assertEqual(write.call_count, 2)
            self.assertEqual(write.call_args_list[-1].args[0], bytes(8))
        self.assertEqual(keyboard.report(), bytes(8))

    def test_permanent_eagain_has_bounded_failure_without_state_commit(self):
        keyboard = Keyboard('/fixture')
        keyboard.writer._fd = 123
        started = time.monotonic()
        with patch('opikvm.hid.os.write', side_effect=BlockingIOError(errno.EAGAIN, 'busy')) as write:
            with self.assertRaises(HIDUnavailable):
                keyboard.event('KeyA', True)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.2)
        self.assertGreater(write.call_count, 1)
        self.assertEqual(keyboard.report(), bytes(8))

    def test_disconnected_device_closes_descriptor_and_reopens_on_next_report(self):
        writer = HIDWriter('/fixture')
        writer._fd = 123
        with patch('opikvm.hid.os.write', side_effect=[OSError(errno.ENODEV, 'gone'), 8]), \
                patch('opikvm.hid.os.close') as close, patch('opikvm.hid.os.open', return_value=124) as opened:
            with self.assertRaises(HIDUnavailable):
                writer.write(bytes(8))
            close.assert_called_once_with(123)
            self.assertIsNone(writer._fd)
            writer.write(bytes(8))
            self.assertEqual(writer._fd, 124)
            self.assertEqual(opened.call_count, 1)

    def test_short_report_is_never_retried_as_new_report(self):
        writer = HIDWriter('/fixture')
        writer._fd = 123
        with patch('opikvm.hid.os.write', return_value=4) as write:
            with self.assertRaisesRegex(HIDUnavailable, 'Short HID write'):
                writer.write(bytes(8))
            self.assertEqual(write.call_count, 1)

    def test_failed_keyup_cannot_reassert_old_key_on_next_event(self):
        keyboard = Keyboard('/fixture')
        with patch.object(keyboard.writer, 'write') as write:
            keyboard.event('KeyA', True)
            write.side_effect = HIDUnavailable('offline')
            with self.assertRaises(HIDUnavailable):
                keyboard.event('KeyA', False)
            write.side_effect = None
            write.reset_mock()
            keyboard.event('KeyB', True)
            self.assertEqual([call.args[0] for call in write.call_args_list], [bytes(8), bytes([0, 0, 5, 0, 0, 0, 0, 0])])

    def test_partial_motion_failure_requires_neutral_without_motion_replay(self):
        mouse = Mouse('/fixture')
        with patch.object(mouse.writer, 'write', side_effect=[None, HIDUnavailable('offline')]) as write:
            with self.assertRaises(HIDUnavailable):
                mouse.event(dx=300, buttons=1)
            self.assertEqual(mouse.buttons, 1)  # first report really committed
            self.assertEqual(write.call_count, 2)
        with patch.object(mouse.writer, 'write') as write:
            mouse.event(dx=2)
            self.assertEqual([call.args[0] for call in write.call_args_list], [bytes(4), bytes([0, 2, 0, 0])])

    def test_failed_release_requires_neutral_before_new_input(self):
        keyboard, mouse = Keyboard('/fixture'), Mouse('/fixture')
        for device, press, next_input, neutral, expected in (
                (keyboard, lambda: keyboard.event('KeyA', True), lambda: keyboard.event('KeyB', True), bytes(8), bytes([0, 0, 5, 0, 0, 0, 0, 0])),
                (mouse, lambda: mouse.event(buttons=1), lambda: mouse.event(dx=1), bytes(4), bytes([0, 1, 0, 0]))):
            with self.subTest(device=type(device).__name__), patch.object(device.writer, 'write') as write:
                press()
                write.side_effect = HIDUnavailable('offline')
                with self.assertRaises(HIDUnavailable):
                    device.release_all()
                write.side_effect = None
                write.reset_mock()
                next_input()
                self.assertEqual([call.args[0] for call in write.call_args_list], [neutral, expected])

    def test_release_cannot_interleave_an_inflight_device_operation(self):
        keyboard, mouse = Keyboard('/fixture'), Mouse('/fixture')
        for device, event in ((keyboard, keyboard.ctrl_alt_delete), (mouse, lambda: mouse.event(dx=300, buttons=1))):
            with self.subTest(device=type(device).__name__):
                entered, proceed, releasing, interleaved = (threading.Event() for _ in range(4))
                reports = []
                def write(report):
                    reports.append(report)
                    if len(reports) == 1:
                        entered.set()
                        if not proceed.wait(2):
                            raise AssertionError('fixture worker deadline')
                    elif not proceed.is_set():
                        interleaved.set()
                def release():
                    releasing.set()
                    device.release_all()
                with patch.object(device.writer, 'write', side_effect=write), ThreadPoolExecutor(2) as pool:
                    first = pool.submit(event)
                    try:
                        self.assertTrue(entered.wait(1))
                        last = pool.submit(release)
                        self.assertTrue(releasing.wait(1))
                        self.assertFalse(interleaved.wait(0.03), 'release overtook operation')
                    finally:
                        proceed.set()
                    first.result(2)
                    last.result(2)
                self.assertEqual(reports[-1], bytes(8 if device is keyboard else 4))
                self.assertEqual(keyboard.report(), bytes(8))
                self.assertEqual(mouse.buttons, 0)

    def test_partial_controller_release_reports_failure_but_attempts_both(self):
        hid = HIDController('/fixture', '/fixture')
        with patch.object(hid.keyboard.writer, 'write', side_effect=HIDUnavailable('offline')), \
                patch.object(hid.mouse.writer, 'write') as mouse_write:
            with self.assertRaises(HIDUnavailable):
                hid.release_all()
            mouse_write.assert_called_once_with(bytes(4))

    def test_partial_cad_failure_tracks_pressed_report_until_cleanup(self):
        keyboard = Keyboard('/fixture')
        with patch.object(keyboard.writer, 'write', side_effect=[None, HIDUnavailable('busy')]):
            with self.assertRaises(HIDUnavailable):
                keyboard.ctrl_alt_delete()
        self.assertEqual(keyboard.report(), bytes([5, 0, 0x4c, 0, 0, 0, 0, 0]))
        with patch.object(keyboard.writer, 'write'):
            keyboard.release_all()
        self.assertEqual(keyboard.report(), bytes(8))

    def test_failed_release_retains_last_committed_state_and_retries(self):
        keyboard, mouse = Keyboard('/fixture'), Mouse('/fixture')
        for device, event, state in (
                (keyboard, lambda: keyboard.event('KeyA', True), lambda: keyboard.report()),
                (mouse, lambda: mouse.event(buttons=1), lambda: mouse.buttons)):
            with self.subTest(device=type(device).__name__), patch.object(device.writer, 'write') as write:
                event()
                before = state()
                write.side_effect = HIDUnavailable('busy')
                with self.assertRaises(HIDUnavailable):
                    device.release_all()
                self.assertEqual(state(), before)
                write.side_effect = None
                device.release_all()
                self.assertFalse(any(state()) if isinstance(state(), bytes) else state())

    def test_failed_reports_do_not_commit_keyboard_or_mouse_state(self):
        keyboard, mouse = Keyboard('/fixture'), Mouse('/fixture')
        for device, event, state in (
                (keyboard, lambda: keyboard.event('KeyA', True), lambda: keyboard.report()),
                (mouse, lambda: mouse.event(buttons=1), lambda: mouse.buttons)):
            with self.subTest(device=type(device).__name__):
                before = state()
                with patch.object(device.writer, 'write', side_effect=HIDUnavailable('offline')):
                    with self.assertRaises(HIDUnavailable):
                        event()
                self.assertEqual(state(), before)

    def test_transient_eagain_retries_same_complete_report(self):
        writer = HIDWriter('/fixture-never-opened')
        writer._fd = 123
        report = bytes(8)
        with patch('opikvm.hid.os.write', side_effect=[BlockingIOError(errno.EAGAIN, 'busy'), 8]) as write:
            writer.write(report)
        self.assertEqual(write.call_count, 2)
        self.assertTrue(all(call.args == (123, report) for call in write.call_args_list))


if __name__ == '__main__':
    unittest.main()
