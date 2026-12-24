import json
import os
import runpy
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import Grabber, OUTPUT_TEMPLATE

ROOT = Path(__file__).resolve().parents[1]


class PrivateInputTests(unittest.TestCase):
    def test_http_rejected_before_worker_launch(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, XDG_STATE_HOME=directory):
            daemon = runpy.run_path(str(ROOT / "vsb-daemon"))
            daemon["STATE_DIR"].mkdir()
            clipboard = b"http://example.invalid/clip"
            with patch.dict(daemon["get_url"].__globals__, read_clipboard=lambda: clipboard), patch("os.fork") as fork:
                self.assertIn("HTTPS", daemon["start_download"]()["error"])
                fork.assert_not_called()
                clipboard = b"https://example.invalid/clip"
                self.assertEqual(daemon["get_url"](), clipboard.decode())

    def test_url_and_output_folder_stay_out_of_argv(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = str(Path(directory, "private-folder-marker with spaces"))
            panel = (ROOT / "Panel.qml").read_text()
            self.assertIn('command: [root.daemonPath, "set", "--outdir-stdin"]', panel)
            self.assertNotIn("outdir=", panel)
            save = subprocess.run([str(ROOT / "vsb-daemon"), "set", "--outdir-stdin"],
                                  input=folder, text=True, capture_output=True, check=True,
                                  env=dict(os.environ, XDG_STATE_HOME=directory), timeout=5)
            self.assertNotIn("private-folder-marker", " ".join(save.args))
            self.assertEqual(json.loads(save.stdout)["outdir"], folder)
            engine = Path(directory, "engine")
            engine.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "from pathlib import Path\n"
                "url = sys.stdin.buffer.read()\n"
                "assert url == b'https://example.invalid/clip?sig=private-test-marker\\n'\n"
                "argv = Path('/proc/self/cmdline').read_bytes()\n"
                "assert b'private-test-marker' not in argv and b'private-folder-marker' not in argv\n"
                "assert Path.cwd().name == 'private-folder-marker with spaces'\n"
                "print('[download] 50%')\n"
            )
            engine.chmod(0o700)
            grabber = Grabber(str(engine))
            cmd = grabber.build_cmd("label_best")
            self.assertEqual(cmd[cmd.index("--batch-file") + 1], "-")
            self.assertEqual(cmd[cmd.index("-o") + 1], OUTPUT_TEMPLATE)
            progress = []
            grabber.run(cmd, "https://example.invalid/clip?sig=private-test-marker", folder, progress.append, self.fail)
            self.assertEqual(progress, [50])
            with self.assertRaises(ValueError):
                grabber.run(cmd, "https://example.invalid/1\nhttps://example.invalid/2", folder, self.fail, self.fail)

    @unittest.skipUnless(shutil.which("yt-dlp") and shutil.which("ffmpeg"), "requires yt-dlp and FFmpeg")
    def test_live_hls_cannot_pass_a_remote_url_to_ffmpeg(self):
        with tempfile.TemporaryDirectory() as directory:
            info = Path(directory, "fixture.info.json")
            info.write_text(json.dumps({
                "id": "clip", "title": "clip", "extractor": "test", "extractor_key": "Test",
                "is_live": True, "protocol": "m3u8", "ext": "mp4",
                "url": "http://127.0.0.1:1/live.m3u8?sig=private-test-marker",
            }))
            Path(directory, "yt-dlp/plugins/extra/yt_dlp_plugins").mkdir(parents=True)
            cmd = Grabber().build_cmd("label_best")
            result = subprocess.run([*cmd, "--verbose", "--load-info-json", info.name], input="",
                                    cwd=directory, env=dict(os.environ, XDG_CONFIG_HOME=directory),
                                    capture_output=True, text=True, timeout=20)
            bundled = ROOT / "plugins/videostorebar/yt_dlp_plugins"
            self.assertIn(f"[debug] Plugin directories: {bundled}", result.stderr.splitlines())
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("VideoStoreBar blocked a remote URL in helper arguments", result.stderr)
