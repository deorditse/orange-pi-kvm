import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opikvm.config import Settings
from opikvm.video import FrameParser, ffmpeg_command


class VideoTests(unittest.TestCase):
    def test_parser_handles_split_and_multiple_frames(self):
        parser = FrameParser(max_buffer=1024)
        self.assertEqual(parser.feed(b"noise\xff\xd8abc"), [])
        frames = parser.feed(b"def\xff\xd9\xff\xd8x\xff\xd9")
        self.assertEqual(frames, [b"\xff\xd8abcdef\xff\xd9", b"\xff\xd8x\xff\xd9"])

    def test_parser_bounds_malformed_buffer(self):
        parser = FrameParser(max_buffer=32)
        parser.feed(b"x" * 100)
        self.assertLessEqual(parser.buffer_size, 32)

    def test_ffmpeg_command_validates_and_uses_copy(self):
        settings = Settings(video_size="1280x720", video_fps=30, video_quality=5)
        command = ffmpeg_command(settings, "/dev/video7")
        self.assertIn("/dev/video7", command)
        self.assertIn("copy", command)


if __name__ == "__main__":
    unittest.main()
