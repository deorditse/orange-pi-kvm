import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opikvm.hardware import find_uvc_video_device, resolve_video_device


class HardwareTests(unittest.TestCase):
    def test_explicit_video_device_is_preserved(self):
        self.assertEqual(resolve_video_device("/dev/video7"), "/dev/video7")

    def test_uvc_device_is_selected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            drivers = root / "drivers"
            (drivers / "cedrus").mkdir(parents=True)
            (drivers / "uvcvideo").mkdir(parents=True)
            for name, driver in (("video0", "cedrus"), ("video2", "uvcvideo")):
                device = root / name / "device"
                device.mkdir(parents=True)
                os.symlink(drivers / driver, device / "driver")
            self.assertEqual(find_uvc_video_device(root), "/dev/video2")


if __name__ == "__main__":
    unittest.main()
