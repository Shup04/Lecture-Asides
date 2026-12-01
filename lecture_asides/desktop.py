"""Desktop access to the same local vault and commands as the terminal."""

from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys

from . import capture
from .library import Library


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

    def _command(self, *args: str) -> str:
        # Using the same interpreter also picks up a project venv and its optional SDK.
        result = subprocess.run(
            [sys.executable, "-m", "lecture_asides", "--vault", str(self.library.vault), *args],
            cwd=Path(__file__).resolve().parent.parent,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
        )
        if result.returncode:
            # Dependency logs can contain transcript text. Show the CLI's final error message.
            for line in reversed(result.stderr.splitlines()):
                if line.startswith("Lecture Asides: "):
                    raise RuntimeError(line.removeprefix("Lecture Asides: "))
                if line.startswith("Another Lecture Asides operation"):
                    raise RuntimeError(line)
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

    def transcribe(self, identifier: str, diarize: bool = True) -> str:
        args = ["transcribe", identifier]
        if not diarize:
            args.append("--no-diarize")
        return self._command(*args)

    def notes(self, identifier: str) -> str:
        return self._command("notes", identifier)

    def init_sync(self, remote: str) -> str:
        return self._command("sync", "init", f"--remote={remote}")

    def sync(self, include_transcripts: bool = False) -> str:
        args = ["sync", "run"]
        if include_transcripts:
            args.append("--include-transcripts")
        return self._command(*args)
