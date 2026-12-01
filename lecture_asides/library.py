"""On-disk lecture metadata and retryable, local-first processing."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4


def atomic_write(path, content):
    """Expose either the complete old file or complete new file."""
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def put_json(path, value):
    atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())


def get_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@contextmanager
def lock(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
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
        for name in (".lecture-asides", "Recordings", "Transcripts", "Notes", "Keynotes"):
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
