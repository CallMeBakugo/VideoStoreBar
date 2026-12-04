import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from core import Grabber


class PrivateInputTests(unittest.TestCase):
    def test_engine_receives_one_url_on_stdin_only(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = Path(directory, "engine")
            engine.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "from pathlib import Path\n"
                "url = sys.stdin.buffer.read()\n"
                "assert url == b'https://example.invalid/clip?sig=private-test-marker\\n'\n"
                "assert b'private-test-marker' not in Path('/proc/self/cmdline').read_bytes()\n"
                "print('[download] 50%')\n"
            )
            engine.chmod(0o700)
            grabber = Grabber(str(engine))
            cmd = grabber.build_cmd("label_best", directory)
            self.assertEqual(cmd[cmd.index("--batch-file") + 1], "-")
            progress = []
            grabber.run(cmd, "https://example.invalid/clip?sig=private-test-marker", progress.append, self.fail)
            self.assertEqual(progress, [50])
            with self.assertRaises(ValueError):
                grabber.run(cmd, "https://example.invalid/1\nhttps://example.invalid/2", self.fail, self.fail)

    @unittest.skipUnless(shutil.which("yt-dlp") and shutil.which("ffmpeg"), "requires yt-dlp and FFmpeg")
    def test_live_hls_cannot_pass_a_remote_url_to_ffmpeg(self):
        with tempfile.TemporaryDirectory() as directory:
            info = Path(directory, "fixture.info.json")
            info.write_text(json.dumps({
                "id": "clip", "title": "clip", "extractor": "test", "extractor_key": "Test",
                "is_live": True, "protocol": "m3u8", "ext": "mp4",
                "url": "http://127.0.0.1:1/live.m3u8?sig=private-test-marker",
            }))
            cmd = Grabber().build_cmd("label_best", directory)
            result = subprocess.run([*cmd, "--load-info-json", str(info)], input="",
                                    capture_output=True, text=True, timeout=20)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("VideoStoreBar blocked a remote URL in helper arguments", result.stderr)
