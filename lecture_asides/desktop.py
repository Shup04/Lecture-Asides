"""Desktop access to the same local vault and commands as the terminal."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

from . import capture
from .library import Library
from .providers import PROGRESS_PREFIX, PROGRESS_STAGES


class TranscriptionCancelled(Exception):
    """The user stopped this desktop transcription."""


def _wait_for_transcription(child, cancel_event):
    if cancel_event is None:
        return child.wait()
    while child.poll() is None:
        if cancel_event.wait(0.15) and child.poll() is None:
            # The CLI and its model workers belong to this job's private session.
            # Keep the leader unreaped until both signals have been sent so its
            # process-group ID cannot be recycled between signals.
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGINT)
            time.sleep(0.75)
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()
            raise TranscriptionCancelled("Transcription stopped.")
    return child.returncode


def _read_updates(stream, progress):
    error = None
    for line in stream:
        event = _progress_event(line)
        if event is not None:
            if progress is not None:
                progress(*event)
        elif message := _error_message(line):
            error = message
    return error


def _progress_event(line):
    if not line.startswith(PROGRESS_PREFIX):
        return None
    try:
        event = json.loads(line[len(PROGRESS_PREFIX):])
    except ValueError:
        return None
    if not isinstance(event, dict):
        return None
    stage = event.get("stage")
    if not isinstance(stage, str) or stage not in PROGRESS_STAGES:
        return None
    percent = event.get("percent")
    if percent is not None and (stage != "transcribing" or type(percent) not in (int, float) or not 0 <= percent <= 100):
        return None
    return stage, percent


def _error_message(line):
    if line.startswith("Lecture Asides: "):
        return line.removeprefix("Lecture Asides: ").strip()
    if line.startswith("Another Lecture Asides operation"):
        return line.strip()
    return None


@dataclass(frozen=True)
class LectureRow:
    id: str
    title: str
    course: str
    date: str
    status: str
    has_transcript: bool
    has_notes: bool
    has_deleted_transcript: bool


class Desktop:
    def __init__(self, vault: Path):
        self.library = Library(Path(vault))

    def list_lectures(self) -> list[LectureRow]:
        """List local lectures, newest first, including captures still in progress."""
        lectures = sorted(self.library.lectures(), key=lambda item: item.metadata["created"], reverse=True)
        rows = []
        for lecture in lectures:
            try:
                status = capture.recording_status(lecture.media)
            except BlockingIOError:
                status = "busy"
            meta = lecture.metadata
            rows.append(LectureRow(
                lecture.id, meta["title"], meta["course"], meta["created"][:10], status,
                (lecture.state / "transcript.json").is_file(),
                (lecture.state / "analysis.json").is_file() or (self.library.vault / "Keynotes" / f"{lecture.id}.md").is_file(),
                lecture.has_deleted_transcript,
            ))
        return rows

    def page_path(self, identifier: str, folder: str) -> Path:
        if folder not in ("Transcripts", "Notes", "Keynotes", "Remarks"):
            raise ValueError(f"Unknown lecture page: {folder}")
        lecture = self.library.open(identifier)
        path = self.library.vault / folder / f"{lecture.id}.md"
        if path.parent.is_symlink() or path.is_symlink():
            raise ValueError(f"Unexpected link in exported notes: {path}")
        return path

    def read_page(self, identifier: str, folder: str) -> str | None:
        path = self.page_path(identifier, folder)
        try:
            return path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def _command(self, *args: str, progress=None, cancel_event=None, env=None) -> str:
        # Using the same interpreter also picks up a project venv and its optional SDK.
        command = [sys.executable, "-m", "lecture_asides", "--vault", str(self.library.vault), *args]
        options = dict(cwd=Path(__file__).resolve().parent.parent, stdin=subprocess.DEVNULL, text=True, errors="replace")
        if progress is not None or cancel_event is not None:
            if cancel_event is not None and cancel_event.is_set():
                raise TranscriptionCancelled("Transcription stopped.")
            # Keep normal stdout separate from progress and drain stderr while the job runs.
            with (
                tempfile.TemporaryDirectory(prefix="lecture-asides-job-") as scratch,
                tempfile.TemporaryFile(mode="w+", encoding="utf-8") as output,
                subprocess.Popen(command, **options, stdout=output, stderr=subprocess.PIPE, start_new_session=True,
                                 env=dict(os.environ if env is None else env, LECTURE_ASIDES_PROGRESS="json", TMPDIR=scratch)) as child,
                ThreadPoolExecutor(max_workers=1) as reader,
            ):
                updates = reader.submit(_read_updates, child.stderr, progress)
                status = _wait_for_transcription(child, cancel_event)
                error = updates.result()
                if status:
                    raise RuntimeError(error or f"Transcription failed (exit {child.returncode}).")
                output.seek(0)
                return output.read().strip()
        result = subprocess.run(command, **options, capture_output=True, env=env)
        if result.returncode:
            # Dependency logs can contain transcript text. Show the CLI's final error message.
            for line in reversed(result.stderr.splitlines()):
                if message := _error_message(line):
                    raise RuntimeError(message)
            raise RuntimeError(f"Lecture Asides could not complete {args[0]} (exit {result.returncode}).")
        return result.stdout.strip()

    def import_file(self, path: Path, title: str | None = None, course: str = "") -> str:
        args = ["import", str(Path(path).expanduser().resolve()), f"--course={course}"]
        if title is not None:
            args.append(f"--title={title}")
        return self._command(*args)

    def start_recording(self, title: str, course: str = "", device: str = "default") -> str:
        return self._command("record", "start", f"--title={title}", f"--course={course}", f"--device={device}")

    def stop_recording(self, identifier: str) -> str:
        return self._command("record", "stop", identifier)

    def attach_audio(self, identifier, source=None, *, device="default"):
        if source is None:
            return self._command("record", "start", "--lecture", identifier, f"--device={device}")
        return self._command("import", str(Path(source).resolve()), "--lecture", identifier)

    def transcribe(self, identifier: str, diarize: bool = True, *, progress=None, cancel_event=None) -> str:
        args = ["transcribe", identifier]
        if not diarize:
            args.append("--no-diarize")
        return self._command(*args, progress=progress, cancel_event=cancel_event)

    def notes(self, identifier: str, *, api_key=None, upgrade=False) -> str:
        env = dict(os.environ, OPENAI_API_KEY=api_key) if api_key is not None else None
        return self._command("notes", identifier, *(["--upgrade"] if upgrade else []), env=env)

    def delete_transcript(self, identifier: str) -> str:
        return self._command("delete-transcript", identifier)

    def restore_transcript(self, identifier: str) -> str:
        return self._command("restore-transcript", identifier)

    def init_sync(self, remote: str) -> str:
        return self._command("sync", "init", f"--remote={remote}")

    def sync(self, include_transcripts: bool = False) -> str:
        args = ["sync", "run"]
        if include_transcripts:
            args.append("--include-transcripts")
        return self._command(*args)
