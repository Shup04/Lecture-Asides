"""Organize lectures with movable Markdown indexes, leaving citation paths stable."""

import os
from pathlib import Path
import re
import warnings

from .library import atomic_write, lock, subdir
from .markdown import plain


_BEGIN = "<!-- lecture-asides:links -->"
_END = "<!-- lecture-asides:links:end -->"
_LECTURE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9-]+-[0-9a-f]{8}")


def _root(library, create=False):
    if create:
        library.initialize()
        return subdir(library.vault / "Notes", "Library")
    root = library.vault / "Notes" / "Library"
    if root.parent.is_symlink() or root.is_symlink():
        raise ValueError("The lecture folders must be inside the vault.")
    return root


def catalog(library, *, require_unique=None):
    """List real folders and locate indexes, including moves made directly in Obsidian."""
    root = _root(library)
    dirs, members = [], {}
    ambiguous = set()
    for current, children, files in os.walk(root):
        path = Path(current)
        children[:] = sorted(c for c in children if not c.startswith(".") and not (path / c).is_symlink())
        folder = "" if path == root else path.relative_to(root).as_posix()
        if folder:
            dirs.append(folder)
        for name in files:
            item = path / name
            if item.suffix == ".md" and _LECTURE.fullmatch(item.stem) and not item.is_symlink():
                if item.stem in members:
                    if item.stem == require_unique:
                        raise ValueError(f"Found two lecture indexes named {name} in Notes/Library. Keep one before moving it.")
                    ambiguous.add(item.stem)
                else:
                    members[item.stem] = folder
    for identifier in ambiguous:
        del members[identifier]
    return dirs, members


def _directory(root, folder):
    directory = root
    for component in folder.split("/") if folder else ():
        if not component or component.startswith(".") or not component.isprintable() or "\\" in component:
            raise ValueError("Choose a folder in the lecture library.")
        directory = directory / component
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError(f"Lecture folder is unavailable: {folder}")
    return directory


def create_folder(library, name, parent=""):
    name = name.strip()
    if not name or name.startswith(".") or not name.isprintable() or any(c in name for c in '/\\[]#|^:'):
        raise ValueError("Enter a folder name without path separators or Obsidian link characters.")
    root = _root(library, create=True)
    with lock(root):
        path = _directory(root, parent) / name
        path.mkdir(mode=0o700)
        # Git can carry an empty lecture folder to a second vault via its Markdown index.
        try:
            atomic_write(path / "Index.md", f"# {plain(name)}\n".encode(), replace=False)
        except OSError:
            path.rmdir()
            raise
    return path.relative_to(root).as_posix()


def _links(lecture):
    vault = lecture.library.vault
    lines = []
    for folder, title in (("Notes", "Full notes"), ("Keynotes", "Keynotes"), ("Remarks", "Remarks"),
                          ("Transcripts", "Transcript")):
        if (vault / folder / f"{lecture.id}.md").is_file():
            lines.append(f"- [[{folder}/{lecture.id}|{title}]]")
    from .materials import list_materials, page_notes_path
    for material in list_materials(lecture):
        notes = page_notes_path(lecture, material)
        target = notes.with_suffix("") if notes.is_file() else material.pdf
        lines.append(f"- [[{target.relative_to(vault).as_posix()}|{plain(material.title)}]]")
    return "\n".join(lines)


def _write_index(lecture, path):
    if path.is_symlink():
        raise ValueError("The lecture index must be a regular Markdown file.")
    original = path.read_bytes() if path.exists() else None
    contents = original.decode() if original is not None else f"# {plain(lecture.metadata['title'])}\n\n{_BEGIN}\n{_END}\n"
    if contents.count(_BEGIN) != 1 or contents.count(_END) != 1:
        return  # A hand-written index belongs to its author.
    before, _, tail = contents.partition(_BEGIN)
    _, end, after = tail.partition(_END)
    if not end:
        return
    links = _links(lecture)
    newline = "\r\n" if "\r\n" in contents else "\n"
    result = before + _BEGIN + newline + (links.replace("\n", newline) + newline if links else "") + _END + after
    if original is None:
        atomic_write(path, result.encode(), replace=False)
    elif result != contents:
        if path.is_symlink() or path.read_bytes() != original:
            raise ValueError("The lecture index changed during this operation. Reopen it to include your edits.")
        atomic_write(path, result.encode())


def file_lecture(lecture, folder):
    root = _root(lecture.library, create=True)
    with lock(root):
        target = _directory(root, folder) / f"{lecture.id}.md"
        _, members = catalog(lecture.library, require_unique=lecture.id)
        if target.is_symlink():
            raise ValueError("Choose a local Markdown index for this lecture.")
        old = members.get(lecture.id)
        if old is not None and old != folder:
            (root / old / target.name).rename(target)
        _write_index(lecture, target)


def create_lecture(library, title, course="", folder=""):
    root = _root(library, create=True)
    with lock(root):
        target = _directory(root, folder)
        lecture = library.create(title, course)
        _write_index(lecture, target / f"{lecture.id}.md")
    return lecture


def refresh_index(lecture):
    # This secondary index must not turn a successful capture or export into a failed job.
    try:
        root = _root(lecture.library)
        if root.is_dir():
            with lock(root, blocking=True):
                _, members = catalog(lecture.library)
                if lecture.id in members:
                    _write_index(lecture, root / members[lecture.id] / f"{lecture.id}.md")
    except (OSError, ValueError) as exc:
        warnings.warn(f"Could not update this lecture's folder index: {exc}", stacklevel=2)
