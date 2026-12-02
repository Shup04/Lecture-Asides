"""On-disk lecture metadata and retryable, local-first processing."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import fcntl
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile


def atomic_write(path, content, *, replace=True):
    """Expose either the complete old file or complete new file."""
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            if replace:
                temporary.replace(path)
            else:
                os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def put_json(path, value):
    atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())


def get_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@contextmanager
def lock(directory, *, blocking=False):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def subdir(parent, name):
    directory = parent / name
    if directory.is_symlink():
        raise ValueError(f"Choose a local directory in the vault in place of the link: {directory}")
    directory.mkdir(mode=0o700, exist_ok=True)
    return directory


class Library:
    def __init__(self, vault):
        self.vault = vault.expanduser().resolve()
        self.state = self.vault / ".lecture-asides"

    def initialize(self):
        self.vault.mkdir(parents=True, exist_ok=True)
        for name in (".lecture-asides", "Recordings", "Transcripts", "Notes", "Keynotes", "Remarks"):
            subdir(self.vault, name)

    def lectures(self):
        if not self.state.exists():
            return []
        return [self.open(p.parent.name) for p in sorted(self.state.glob("*/lecture.json"))]

    def open(self, identifier):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,120}", identifier):
            raise ValueError(f"Invalid lecture ID: {identifier}")
        directory = self.state / identifier
        if self.state.is_symlink() or directory.is_symlink():
            raise ValueError(f"Unexpected link in lecture state: {directory}")
        metadata = directory / "lecture.json"
        if not metadata.is_file():
            raise ValueError(f"Unknown lecture '{identifier}'. Use list to see local lecture IDs.")
        return Lecture(self, identifier, get_json(metadata))

    def create(self, title, course):
        title = title.strip()
        if not title:
            raise ValueError("Enter a lecture title.")
        self.initialize()
        now = datetime.now().astimezone()
        slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:54].rstrip("-") or "lecture"
        identifier = f"{now.date()}-{slug}-{uuid4().hex[:8]}"
        directory = self.state / identifier
        directory.mkdir(mode=0o700)
        metadata = {"title": title, "course": course.strip(), "created": now.isoformat(timespec="seconds")}
        subdir(subdir(self.vault, "Recordings"), identifier)
        put_json(directory / "lecture.json", metadata)
        return Lecture(self, identifier, metadata)


@dataclass
class Lecture:
    library: Library
    id: str
    metadata: dict

    @property
    def state(self):
        return self.library.state / self.id

    @property
    def media(self):
        directory = self.library.vault / "Recordings" / self.id
        if directory.parent.is_symlink() or directory.is_symlink():
            raise ValueError(f"Unexpected link in recordings: {directory}")
        return directory

    @property
    def _transcript_trash(self):
        return self.state / "deleted-transcript.zip"

    @property
    def has_deleted_transcript(self):
        return os.path.lexists(self._transcript_trash)

    def _transcript_files(self):
        files = {name: self.state / name for name in
                 ("transcript.json", "analysis.json", "analysis-before-remarks.json", "speaker-names.json",
                  "speech-checkpoint.json", "alignment-checkpoint.json",
                  "Transcripts.sha256", "Transcripts.generated.md")}
        files["transcript.md"] = subdir(self.library.vault, "Transcripts") / f"{self.id}.md"
        for path in (*files.values(), self._transcript_trash):
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise ValueError(f"Expected a regular file at {path}")
        return files

    def _archived_contents(self, files):
        try:
            with ZipFile(self._transcript_trash) as archive:
                names = archive.namelist()
                if (not {"transcript.md", "transcript.json"}.intersection(names)
                        or not set(names).issubset(files) or len(names) != len(set(names))):
                    raise ValueError("Unexpected contents in the deleted transcript archive.")
                saved = {name: archive.read(name) for name in names}
        except BadZipFile:
            raise ValueError("The deleted transcript archive is damaged.") from None
        # An editor or vault sync may have supplied another version of a page.
        for name, path in files.items():
            if path.exists() and path.read_bytes() != saved.get(name):
                raise ValueError(f"A different file exists at {path}. Move it aside and retry.")
        return saved

    def delete_transcript(self):
        """Snapshot the exact export and caches before removing them, under the lecture lock."""
        files = self._transcript_files()
        if not self.has_deleted_transcript:
            if not (files["transcript.md"].exists() or files["transcript.json"].exists()):
                raise ValueError("This lecture has no transcript to delete.")
            buffer = BytesIO()
            with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
                for name, path in files.items():
                    if path.exists():
                        archive.writestr(name, path.read_bytes())
            atomic_write(self._transcript_trash, buffer.getvalue())
        for name in self._archived_contents(files):
            files[name].unlink(missing_ok=True)

    def restore_transcript(self):
        """Restore missing members; keep the archive until all original files are present."""
        files = self._transcript_files()
        if not self.has_deleted_transcript:
            raise ValueError("This lecture has no deleted transcript to restore.")
        for name, data in self._archived_contents(files).items():
            path = files[name]
            try:
                atomic_write(path, data, replace=False)
            except FileExistsError:
                if path.is_symlink() or path.read_bytes() != data:
                    raise ValueError(f"A different file exists at {path}. Move it aside and retry.") from None
        self._transcript_trash.unlink()

    def export(self, folder, content):
        """Refresh our previous export, preserving handwritten edits or unrelated files."""
        path = subdir(self.library.vault, folder) / f"{self.id}.md"
        if path.is_symlink():
            raise ValueError(f"Unexpected link in exported notes: {path}")
        data = content.encode()
        receipt = self.state / f"{folder}.sha256"
        digest = hashlib.sha256(data).hexdigest()
        if path.exists():
            current = hashlib.sha256(path.read_bytes()).hexdigest()
            if current != digest and (not receipt.is_file() or current != receipt.read_text()):
                # Keep the original name stable for Obsidian links and Git sync.
                draft = self.state / f"{folder}.generated.md"
                atomic_write(draft, data)
                return f"Kept edits in {path}. Updated draft: {draft}"
        if not path.exists() or current != digest:
            atomic_write(path, data)
        atomic_write(receipt, digest.encode())
        return str(path)
