"""Local media import and detached microphone capture for Linux."""

import math
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import tempfile
import time

from .library import get_json, lock, put_json


AUDIO_NAME = "audio.mp3"
_PARTIAL = ".recording.mp3"
_STATE = ".recorder.json"
_LOG = ".recorder.log"
_PROGRESS = ".recorder-progress"
_ENCODING = [
    "-map", "0:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
    "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "48k",
    "-flush_packets", "1",
]


def _check_tools():
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise RuntimeError(f"Install FFmpeg to provide the missing {tool} command.")


def audio_duration(path: Path) -> float:
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
             "stream=duration", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, errors="replace",
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Install FFmpeg to provide the missing ffprobe command.") from exc
    try:
        duration = float(probe.stdout.strip())
    except ValueError:
        duration = 0
    if probe.returncode or not math.isfinite(duration) or duration <= 0:
        raise RuntimeError(f"No readable audio in {path.name}.")
    return duration


def _assert_empty(directory):
    if (directory / AUDIO_NAME).exists():
        raise ValueError("This lecture already has audio. Choose a new lecture for another recording or import.")
    if (directory / _STATE).exists() or (directory / _PARTIAL).exists():
        raise ValueError("A recording is active or unfinished. Stop and finalize it first.")


def import_media(lecture_dir: Path, source: Path) -> Path:
    """Extract the first audio track from a local audio/video file and atomically publish it."""
    _check_tools()
    source = Path(source).expanduser().resolve(strict=True)
    if not source.is_file():
        raise ValueError("Select a regular audio or video file.")
    directory = Path(lecture_dir).resolve()
    with lock(directory):
        _assert_empty(directory)
        with tempfile.TemporaryDirectory(dir=directory, prefix=".import-") as temporary:
            staged = Path(temporary) / AUDIO_NAME
            result = subprocess.run(
                ["ffmpeg", "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file",
                 "-i", str(source), *_ENCODING, str(staged)],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace", umask=0o077,
            )
            if result.returncode:
                raise ValueError(f"Could not import the audio track: {result.stderr.strip()[-1500:]}")
            audio_duration(staged)
            return staged.replace(directory / AUDIO_NAME)


def _identity(pid):
    # /proc/PID/stat has a parenthesized command name (possibly containing spaces) before the state.
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except (FileNotFoundError, ProcessLookupError):
        return None
    if fields[0] in ("Z", "X"):
        return None
    return [Path("/proc/sys/kernel/random/boot_id").read_text().strip(), fields[19]]


def _recorder_fd(directory):
    """Return a pidfd only for the original process writing this lecture."""
    state_path = directory / _STATE
    if not state_path.exists():
        return None
    state = get_json(state_path)
    pid = state["pid"]
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return None
    try:
        if _identity(pid) == state["identity"]:
            args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            if args[-2:-1] == [os.fsencode(directory / _PARTIAL)]:
                return fd
    except (FileNotFoundError, ProcessLookupError):
        pass
    os.close(fd)
    return None


def recording_status(lecture_dir: Path) -> str:
    """Return empty, recording, interrupted (recover using stop), or ready."""
    directory = Path(lecture_dir).resolve()
    with lock(directory):
        if (directory / AUDIO_NAME).exists():
            return "ready"
        fd = _recorder_fd(directory)
        if fd is not None:
            os.close(fd)
            return "recording"
        if (directory / _STATE).exists() or (directory / _PARTIAL).exists():
            return "interrupted"
        return "empty"


def _microphone_input(device):
    return ["-f", "pulse", "-name", "Lecture Asides", "-i", device]


def recording_position(directory):
    """Return the encoder's media time for a live capture. Caller holds the media lock."""
    fd = _recorder_fd(directory)
    if fd is None:
        return None
    os.close(fd)
    try:
        with (directory / _PROGRESS).open("rb") as progress:
            progress.seek(max(0, os.fstat(progress.fileno()).st_size - 4096))
            # FFmpeg appends key=value records; ignore a concurrently written partial line.
            lines = progress.read().split(b"\n")[:-1]
        for line in reversed(lines):
            key, _, value = line.partition(b"=")
            if key == b"out_time_us" and value.isdigit():
                return int(value) / 1_000_000
        return 0.0
    except FileNotFoundError:
        # A recorder started by an older release has no machine-readable progress file.
        return audio_duration(directory / _PARTIAL)


def start_recording(lecture_dir: Path, device: str = "default") -> int:
    """Start a background FFmpeg recorder. Return once audio reaches disk."""
    _check_tools()
    directory = Path(lecture_dir).resolve()
    partial = directory / _PARTIAL
    state_path = directory / _STATE
    log = directory / _LOG
    with lock(directory):
        _assert_empty(directory)
        # If this CLI dies before persisting the PID, EOF makes the shell exit without opening the mic.
        command = ["sh", "-c", 'read -r go && exec "$@"', "recorder",
                   "ffmpeg", "-nostdin", "-loglevel", "error", "-stats_period", "0.5",
                   "-progress", str(directory / _PROGRESS), *_microphone_input(device),
                   *_ENCODING, "-n", str(partial)]
        with log.open("wb") as errors:
            proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=errors, start_new_session=True, umask=0o077)
        try:
            with proc.stdin:
                state = {"pid": proc.pid, "identity": _identity(proc.pid)}
                put_json(state_path, state)
                proc.stdin.write(b"record\n")
            deadline = time.monotonic() + 8
            while proc.poll() is None and time.monotonic() < deadline:
                if partial.exists() and partial.stat().st_size > 1024:
                    return proc.pid
                time.sleep(0.05)
            detail = log.read_text(errors="replace").strip()[-1000:]
            raise RuntimeError(detail or "No audio arrived from the microphone. Check the selected input device.")
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            # Retain a usable partial from an interrupted start for explicit recovery.
            if not partial.exists() or partial.stat().st_size <= 1024:
                partial.unlink(missing_ok=True)
                state_path.unlink(missing_ok=True)
                (directory / _PROGRESS).unlink(missing_ok=True)
            raise


def stop_recording(lecture_dir: Path) -> Path:
    """Stop gracefully, validate, and publish the recording. Also finalizes interrupted recordings."""
    _check_tools()
    directory = Path(lecture_dir).resolve()
    partial = directory / _PARTIAL
    audio = directory / AUDIO_NAME
    state_path = directory / _STATE
    with lock(directory):
        if audio.exists():
            return audio
        fd = _recorder_fd(directory)
        if fd is not None:
            try:
                try:
                    signal.pidfd_send_signal(fd, signal.SIGINT)
                except ProcessLookupError:
                    pass
                poll = select.poll()
                poll.register(fd, select.POLLIN)
                if not poll.poll(6000):
                    raise RuntimeError("The recorder is still closing. Retry stop to finalize the audio.")
            finally:
                os.close(fd)
        if not partial.exists():
            state_path.unlink(missing_ok=True)
            (directory / _PROGRESS).unlink(missing_ok=True)
            raise ValueError("This lecture has no recording to finalize.")
        audio_duration(partial)
        partial.replace(audio)
        state_path.unlink(missing_ok=True)
        (directory / _PROGRESS).unlink(missing_ok=True)
        return audio
