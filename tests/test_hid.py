import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opikvm.hid import Keyboard, Mouse


class KeyboardTests(unittest.TestCase):
    def setUp(self):
        self.keyboard = Keyboard("/not/a/device")
        self.keyboard.writer.write = Mock()

    def test_letter_press_and_release(self):
        self.keyboard.event("KeyA", True)
        self.assertEqual(self.keyboard.report(), bytes([0, 0, 4, 0, 0, 0, 0, 0]))
        self.keyboard.event("KeyA", False)
        self.assertEqual(self.keyboard.report(), bytes(8))

    def test_modifiers(self):
        self.keyboard.event("ControlLeft", True)
        self.keyboard.event("AltLeft", True)
        self.assertEqual(self.keyboard.report()[0], 0x05)

    def test_only_six_keys(self):
        for code in ("KeyA", "KeyB", "KeyC", "KeyD", "KeyE", "KeyF", "KeyG"):
            self.keyboard.event(code, True)
        self.assertEqual(len(self.keyboard.keys), 6)


class MouseTests(unittest.TestCase):
    def setUp(self):
        self.mouse = Mouse("/not/a/device")
        self.mouse.writer.write = Mock()

    def test_small_motion(self):
        self.mouse.event(dx=12, dy=-3, buttons=1)
        self.mouse.writer.write.assert_called_once_with(bytes([1, 12, 253, 0]))

    def test_large_motion_is_split(self):
        self.mouse.event(dx=300, dy=-260)
        reports = [call.args[0] for call in self.mouse.writer.write.call_args_list]
        self.assertEqual(len(reports), 3)
        self.assertEqual(sum(int.from_bytes(r[1:2], "little", signed=True) for r in reports), 300)
        self.assertEqual(sum(int.from_bytes(r[2:3], "little", signed=True) for r in reports), -260)


if __name__ == "__main__":
    unittest.main()
