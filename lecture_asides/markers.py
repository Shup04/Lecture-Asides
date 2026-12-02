"""Recording-time bookmarks, a read-only bar indicator, and an explicit microphone check."""

from array import array
import math
import subprocess
import sys
import time

from . import capture
from .library import Library, get_json, lock, put_json
from .markdown import timestamp
from .preferences import preferred_vault


def _marker_path(lecture):
    path = lecture.state / "markers.json"
    if path.is_symlink():
        raise ValueError("The lecture markers file must be a regular file.")
    return path


def list_markers(lecture):
    """Return markers in tap order, including the playback position with 15 seconds of lead-in."""
    path = _marker_path(lecture)
    try:
        values = get_json(path)
    except FileNotFoundError:
        return []
    return [dict(number=i, seconds=value, play_from=max(0.0, value - 15))
            for i, value in enumerate(values, 1)]


def _active_lecture(library):
    # A bar refresh checks recorder descriptors, never the contents of a lecture.
    candidates = [library.open(path.parent.name)
                  for path in (library.vault / "Recordings").glob("*/.recorder.json")]
    if len(candidates) == 1:
        return candidates[0]  # The caller checks process identity under the media lock.
    active = []
    for lecture in candidates:
        with lock(lecture.media, blocking=True):
            if capture.recording_position(lecture.media) is not None:
                active.append(lecture)
    if len(active) > 1:
        raise ValueError("Multiple lectures are recording. Specify the lecture ID to mark.")
    return active[0] if active else None


def add_marker(library, identifier=None):
    lecture = library.open(identifier) if identifier else _active_lecture(library)
    if lecture is not None:
        with lock(lecture.media, blocking=True):
            seconds = capture.recording_position(lecture.media)
            if seconds is not None:
                marks = list_markers(lecture)
                put_json(_marker_path(lecture), [mark["seconds"] for mark in marks] + [seconds])
                return dict(number=len(marks) + 1, seconds=seconds, play_from=max(0.0, seconds - 15))
    raise ValueError("Start a lecture recording before marking a moment.")


def indicator(library):
    """A private bar label. A blank label hides the widget between lectures."""
    lecture = _active_lecture(library)
    if lecture is None:
        return ""
    with lock(lecture.media, blocking=True):
        elapsed = capture.recording_position(lecture.media)
        if elapsed is None:
            return ""
        marks = list_markers(lecture)
        if marks and 0 <= elapsed - marks[-1]["seconds"] < 3:
            return f"✓ Mark {marks[-1]['number']} · {timestamp(marks[-1]['seconds'])}"
        return f"● {timestamp(elapsed)}"


def microphone_check(device="default"):
    """Sample two seconds in memory when requested. Report the peak level."""
    command = ["ffmpeg", "-nostdin", "-v", "error", *capture._microphone_input(device),
               "-t", "2", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"]
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=7)
    except subprocess.TimeoutExpired:
        raise RuntimeError("The microphone did not deliver audio in time. Check the selected input.") from None
    except FileNotFoundError:
        raise RuntimeError("Install FFmpeg to check the microphone.") from None
    if result.returncode or not result.stdout:
        raise RuntimeError("The microphone could not be opened. Check the selected input device.")
    samples = array("h", result.stdout)
    if sys.byteorder != "little":
        samples.byteswap()
    peak = max(abs(value) for value in samples)
    if not peak:
        return "Silence detected. Check the microphone input and mute switch."
    decibels = 20 * math.log10(peak / 32768)
    if decibels < -45:
        description = "Very quiet"
    elif decibels >= -1:
        description = "Near clipping"
    else:
        description = "Sound detected"
    return f"{description} · peak {decibels:.0f} dBFS"


def add_commands(commands):
    commands.add_parser("mark", help="bookmark the current moment in a live recording").add_argument("id", nargs="?")
    commands.add_parser("markers", help="list saved lecture bookmarks").add_argument("id")
    bar = commands.add_parser("recording-indicator", help="print a quiet recording status for a desktop bar")
    bar.add_argument("--watch", action="store_true", help="stream updates until the bar closes")
    bar.add_argument("--follow-selection", action="store_true", help="follow the vault selected in the app")
    commands.add_parser("mic-check", help="sample two seconds and report microphone level").add_argument(
        "--device", default="default")


def run(library, args):
    if args.action == "mark":
        mark = add_marker(library, args.id)
        print(f"Marked {timestamp(mark['seconds'])}")
    elif args.action == "markers":
        for mark in list_markers(library.open(args.id)):
            print(f"{mark['number']}\t{timestamp(mark['seconds'])}\tplay from {timestamp(mark['play_from'])}")
    elif args.action == "mic-check":
        print(microphone_check(args.device))
    else:
        previous = None
        while True:
            if args.follow_selection:
                library = Library(preferred_vault())
            try:
                label = indicator(library)
            except (ValueError, OSError, RuntimeError):
                if not args.watch:
                    raise
                label = ""  # A removed vault or finalized recording can disappear mid-refresh.
            if label != previous:
                print(label or ("idle" if args.watch else ""), flush=True)
                previous = label
            if not args.watch:
                return
            time.sleep(0.5 if label else 2)
