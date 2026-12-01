"""Desktop access to the same local vault and commands as the terminal."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from . import capture
from .library import Library
from .providers import PROGRESS_PREFIX, PROGRESS_STAGES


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
                (lecture.state / "transcript.json").is_file(), (lecture.state / "analysis.json").is_file(),
            ))
        return rows

    def read_page(self, identifier: str, folder: str) -> str | None:
        if folder not in ("Transcripts", "Notes", "Keynotes"):
            raise ValueError(f"Unknown lecture page: {folder}")
        lecture = self.library.open(identifier)
        path = self.library.vault / folder / f"{lecture.id}.md"
        if path.parent.is_symlink() or path.is_symlink():
            raise ValueError(f"Unexpected link in exported notes: {path}")
        try:
            return path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def _command(self, *args: str, progress=None) -> str:
        # Using the same interpreter also picks up a project venv and its optional SDK.
        command = [sys.executable, "-m", "lecture_asides", "--vault", str(self.library.vault), *args]
        options = dict(cwd=Path(__file__).resolve().parent.parent, stdin=subprocess.DEVNULL, text=True, errors="replace")
        if progress is not None:
            # Keep normal stdout separate from progress and drain stderr while the job runs.
            with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as output, subprocess.Popen(
                command, **options, stdout=output, stderr=subprocess.PIPE,
                env=dict(os.environ, LECTURE_ASIDES_PROGRESS="json"),
            ) as child:
                error = None
                for line in child.stderr:
                    event = _progress_event(line)
                    if event is not None:
                        progress(*event)
                    elif message := _error_message(line):
                        error = message
                if child.wait():
                    raise RuntimeError(error or f"Transcription failed (exit {child.returncode}).")
                output.seek(0)
                return output.read().strip()
        result = subprocess.run(command, **options, capture_output=True)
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

    def transcribe(self, identifier: str, diarize: bool = True, *, progress=None) -> str:
        args = ["transcribe", identifier]
        if not diarize:
            args.append("--no-diarize")
        return self._command(*args, progress=progress)

    def notes(self, identifier: str) -> str:
        return self._command("notes", identifier)

    def init_sync(self, remote: str) -> str:
        return self._command("sync", "init", f"--remote={remote}")

    def sync(self, include_transcripts: bool = False) -> str:
        args = ["sync", "run"]
        if include_transcripts:
            args.append("--include-transcripts")
        return self._command(*args)
