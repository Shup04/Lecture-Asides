"""Audio preview and timestamp seeking for the desktop window."""

import math
from pathlib import Path
import subprocess
import tempfile
import time

from .capture import audio_duration


class Player:
    def __init__(self):
        self.duration = 0.0
        self._path = None
        self._process = None
        self._errors = None
        self._offset = 0.0
        self._started = 0.0

    def load(self, path: Path | None):
        path = path.resolve() if path is not None else None
        if path == self._path:
            return
        self.close()
        if path is not None:
            self.duration = audio_duration(path)
            self._path = path

    @property
    def playing(self):
        if self._process is None:
            return False
        status = self._process.poll()
        if status is None:
            return True
        self._process = None
        self._errors.seek(0)
        message = self._errors.read(1024).decode(errors="replace").strip()
        self._errors.close()
        self._errors = None
        # FFplay can exit successfully even when SDL cannot open an audio device.
        if status or message:
            detail = message or f"ffplay exited with status {status}."
            raise RuntimeError(f"Audio playback failed. Check your sound output.\n{detail}")
        self._offset = self.duration
        return False

    @property
    def position(self):
        if self.playing:
            return min(self.duration, self._offset + time.monotonic() - self._started)
        return self._offset

    def play(self, seconds: float | None = None):
        if self._path is None:
            raise ValueError("Select a lecture with audio to play.")
        if seconds is None:
            if self.playing:
                return
            seconds = self._offset if self._offset < self.duration else 0.0
        if not math.isfinite(seconds):
            raise ValueError("Choose a finite playback time.")
        self.pause()
        self._offset = max(0.0, min(seconds, self.duration))
        if self._offset == self.duration:
            return
        self._errors = tempfile.TemporaryFile()
        try:
            self._process = subprocess.Popen(
                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "error", "-nostats",
                 "-ss", str(self._offset), "-i", str(self._path)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=self._errors,
            )
        except OSError as exc:
            self._errors.close()
            self._errors = None
            raise RuntimeError("Audio playback needs the ffplay command from FFmpeg.") from exc
        self._started = time.monotonic()

    def pause(self):
        if not self.playing:
            return
        self._offset = min(self.duration, self._offset + time.monotonic() - self._started)
        self._stop()

    def _stop(self):
        if self._process is not None:
            self._process.terminate()
            try:
                self._process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
            self._process = None
            self._errors.close()
            self._errors = None

    def close(self):
        self._stop()
        self._path = None
        self.duration = 0.0
        self._offset = 0.0
