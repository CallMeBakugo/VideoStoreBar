"""ytdl-box core: pure download logic, zero GUI imports.

Wraps the yt-dlp CLI as a subprocess so the same grab() contract can drive
the PySide6 desktop app today and an Android (BeeWare/Kivy) shell later.
"""

import os
import re
import signal
import subprocess
from collections.abc import Callable
from pathlib import Path

FORMATS = {
    "label_best": {
        "label": "Best video+audio",
        "args": ["-f", "bv*+ba/b"],
    },
    "label_1080": {
        "label": "Best ≤1080p",
        "args": ["-f", "bv*[height<=1080]+ba/b[height<=1080]/b"],
    },
    "label_720": {
        "label": "Best ≤720p",
        "args": ["-f", "bv*[height<=720]+ba/b[height<=720]/b"],
    },
    "label_audio_mp3": {
        "label": "Audio only (mp3)",
        "args": ["-x", "--audio-format", "mp3"],
    },
    "label_audio_best": {
        "label": "Audio only (best)",
        "args": ["-f", "ba/b"],
    },
}

OUTPUT_TEMPLATE = "%(title)s.%(ext)s"

PROGRESS_RE = re.compile(r"(\d+(?:\.\d+)?)%")
DEST_RE = re.compile(r"Destination:\s+(.+)$")
Merging_RE = re.compile(r"\[Merger\].*?into\s+(.+)$")


class PlaylistRejected(RuntimeError):
    """The URL points to a collection instead of an individual video."""


class Grabber:
    """Builds and runs yt-dlp. Pure logic; safe to headless-test."""

    def __init__(self, yt_dlp_bin: str = "yt-dlp") -> None:
        self.bin = yt_dlp_bin
        self.proc: subprocess.Popen | None = None  # set by run(); kill via cancel()

    def cancel(self) -> None:
        """Terminate the running yt-dlp, if any."""
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    @staticmethod
    def default_outdir() -> str:
        return os.path.expanduser("~/Downloads")

    def build_cmd(self, format_key: str) -> list[str]:
        fmt = FORMATS.get(format_key)
        if fmt is None:
            raise ValueError(f"unknown format key: {format_key}")
        return [
            self.bin,
            "--ignore-config",
            "--no-plugin-dirs",
            "--plugin-dirs", str(Path(__file__).resolve().parent / "plugins"),
            "--use-postprocessor", "VideoStorePrivateArgs",
            "--downloader", "native",
            *fmt["args"],
            "--no-playlist",
            "--playlist-items", "1",
            "--break-match-filters", "!playlist & !playlist_index",
            "--no-mtime",
            "--restrict-filenames",
            "--newline",  # progress: one line per update, easy to parse
            "-o", OUTPUT_TEMPLATE,
            "--batch-file", "-",
        ]

    def run(
        self,
        cmd: list[str],
        url: str,
        outdir: str,
        on_progress: Callable[[float], None],
        on_file: Callable[[str], None],
    ) -> str:
        """Run the command synchronously; parse progress/dest from stdout."""
        if not url or any(c.isspace() or ord(c) < 32 for c in url):
            raise ValueError("expected a single URL")
        outdir = os.path.expanduser(outdir)
        os.makedirs(outdir, exist_ok=True)
        final_file = ""
        with subprocess.Popen(
            cmd,
            cwd=outdir,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        ) as proc:
            self.proc = proc
            assert proc.stdin is not None and proc.stdout is not None
            try:
                with proc.stdin:
                    proc.stdin.write(url + "\n")
            except BrokenPipeError:
                pass  # The exit code below reports a failed or cancelled startup.
            for line in proc.stdout:
                line = line.strip()
                m = PROGRESS_RE.search(line)
                if m:
                    on_progress(float(m.group(1)))
                    continue
                d = DEST_RE.search(line)
                if d:
                    on_file(d.group(1))
                    continue
                d = Merging_RE.search(line)
                if d:
                    final_file = d.group(1)
                    on_file(final_file)
            rc = proc.wait()
        if rc == 101:  # yt-dlp aborts when the single-video filter rejects a result.
            raise PlaylistRejected()
        if rc != 0:
            raise RuntimeError(f"yt-dlp exited with code {rc}")
        return final_file
