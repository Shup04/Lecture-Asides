"""Offline course review from cited lecture keynotes. Confirmed changes live in the vault."""

from dataclasses import dataclass
from datetime import date
from io import BytesIO
import hashlib
import html
import json
import re

from .library import atomic_write, get_json, lock, put_json, subdir
from .markdown import plain, timestamp


def course_key(name):
    return " ".join(name.split()).casefold()


def _export_heading(stream):
    """Locate the generated heading after any Obsidian properties or blank lines."""
    line = stream.readline()
    if line.rstrip(b"\r\n") == b"---":
        for line in stream:
            if line.rstrip(b"\r\n") in (b"---", b"..."):
                break
        line = stream.readline()
    while line and not line.strip():
        line = stream.readline()
    title = line.rstrip(b"\r\n").decode()
    stream.readline()
    offset = stream.tell()
    return title, offset, stream.readline().rstrip(b"\r\n").decode()


def assign_course(lecture, name):
    """Keep the course discoverable from an exported keynote on a second device."""
    name = name.strip()
    if not name:
        raise ValueError("Enter a course name.")
    with lock(lecture.state):
        metadata = get_json(lecture.state / "lecture.json")
        if metadata.get("course", "").strip():
            raise ValueError("This lecture already has a course. Reopen it to see the current name.")
        day = metadata["created"][:10]
        for folder, label in (("Keynotes", "Keynotes"), ("Notes", "Notes"), ("Transcripts", "Transcript")):
            path = subdir(lecture.library.vault, folder) / f"{lecture.id}.md"
            if path.is_symlink():
                raise ValueError(f"Unexpected link in exported notes: {path}")
            if not path.exists():
                continue
            content = path.read_bytes()
            title, offset, date_line = _export_heading(BytesIO(content))
            if not title.endswith(" — " + label) or date_line != day:
                continue
            end = offset + len(day)
            updated = content[:end] + (" · " + plain(name)).encode() + content[end:]
            receipt = lecture.state / f"{folder}.sha256"
            unedited = receipt.is_file() and receipt.read_text() == hashlib.sha256(content).hexdigest()
            if path.read_bytes() != content:
                raise ValueError(f"The page changed during course assignment. Retry to include its edits: {path}")
            atomic_write(path, updated)
            if unedited:
                atomic_write(receipt, hashlib.sha256(updated).hexdigest().encode())
        metadata["course"] = name
        put_json(lecture.state / "lecture.json", metadata)
    if (lecture.state / "analysis.json").is_file():
        refresh_course(lecture.library, name)


def _digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:20]


@dataclass(frozen=True)
class Quote:
    segment: str
    time: str
    speaker: str
    text: str


@dataclass(frozen=True)
class Announcement:
    lecture: str
    title: str
    day: str
    course: str
    kind: str
    summary: str
    quotes: tuple[Quote, ...]

    @property
    def key(self):
        # The exported Markdown folds whitespace. Use the same key on a notes-only device.
        return _digest(self.lecture, self.kind, plain(self.summary), [(q.segment, plain(q.text)) for q in self.quotes])

    @property
    def label(self):
        return f"{self.day} · {self.title} · {self.summary}"

    @property
    def wording(self):
        return self.summary, tuple(quote.text for quote in self.quotes)


_LECTURE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,120}")
_LINK = re.compile(r"\[\[Transcripts/([a-z0-9-]+)#\^(s[0-9]+)\|((?:[0-9]{2,}:)?[0-9]{2,}:[0-9]{2})\]\]")
_KEYNOTE = re.compile(r"^- \*\*([a-z]+)\*\* — (.*)$")
_ESCAPED = re.compile(r"\\([\\`*_\[\]|#^~=])")


def _unplain(text):
    return html.unescape(_ESCAPED.sub(r"\1", text))


def _exports(library):
    folder = library.vault / "Keynotes"
    if folder.is_symlink():
        raise ValueError("The Keynotes folder must be inside the lecture vault.")
    for page in sorted(folder.glob("*.md")):
        if _LECTURE_ID.fullmatch(page.stem) and not page.is_symlink() and page.is_file():
            yield page


def _header(page):
    # Read just the generated header when listing courses or filtering unrelated lectures.
    with page.open("rb") as stream:
        title, _, date_line = _export_heading(stream)
        day, _, course = date_line.partition(" · ")
    if not (title.startswith("# ") and title.endswith(" — Keynotes") and course):
        return None
    try:
        date.fromisoformat(day)
    except ValueError:
        return None
    return _unplain(title[2:-len(" — Keynotes")]), day, _unplain(course)


def course_names(library):
    names = {}
    local = {lecture.id: lecture for lecture in library.lectures()}
    for lecture in local.values():
        name = lecture.metadata.get("course", "").strip()
        if name:
            names.setdefault(course_key(name), name)
    for page in _exports(library):
        if page.stem in local:
            continue
        header = _header(page)
        if header:
            name = header[2]
            names.setdefault(course_key(name), name)
    return sorted(names.values(), key=course_key)


def _local_entries(lecture):
    cache = lecture.state / "analysis.json"
    transcript = lecture.state / "transcript.json"
    if lecture.has_deleted_transcript or not (cache.is_file() and transcript.is_file()):
        return None
    if cache.is_symlink() or transcript.is_symlink():
        raise ValueError("Expected local analysis and transcript files inside the lecture folder.")
    segments = {s["id"]: s for s in get_json(transcript)}
    meta = lecture.metadata
    entries = []
    for item in get_json(cache)["keynotes"]:
        evidence = list(dict.fromkeys(item["evidence"]))
        if not evidence or any(s not in segments or not re.fullmatch(r"s[0-9]+", s) for s in evidence):
            continue
        quotes = tuple(Quote(s, timestamp(segments[s]["start"]), segments[s]["speaker"], segments[s]["text"])
                       for s in evidence)
        entries.append(Announcement(lecture.id, meta["title"], meta["created"][:10], meta["course"],
                                    item["kind"], item["text"], quotes))
    return entries


def _export_entries(page, header):
    """Read evidence already shared by notes-only sync without needing the private cache."""
    title, day, course = header
    lines = page.read_text(encoding="utf-8").splitlines()
    if f"[[Notes/{page.stem}|Full notes]] · [[Transcripts/{page.stem}|Full transcript]]" not in lines:
        return
    for i, line in enumerate(lines):
        match = _KEYNOTE.fullmatch(line)
        if not match:
            continue
        kind, detail = match.groups()
        links = list(_LINK.finditer(detail))
        if not links or any(m[1] != page.stem for m in links):
            continue
        # Exported quotes follow their citations in order. Reject an independently edited
        # layout if its quote timestamps can no longer be matched to those citations.
        summary = detail[:links[0].start()].rstrip()
        quotes = []
        for m in links:
            i += 1
            while i < len(lines) and not lines[i].strip():
                i += 1
            if i >= len(lines) or not lines[i].startswith("  > "):
                break
            text, _, label = lines[i][4:].rpartition(" — ")
            speaker, _, clock = label.rpartition(", ")
            if not text or not speaker or clock != m[3]:
                break
            quotes.append(Quote(m[2], clock, _unplain(speaker), _unplain(text)))
        if summary and len(quotes) == len(links):
            yield Announcement(page.stem, title, day, course, kind, _unplain(summary), tuple(quotes))


def announcements(library, course):
    key = course_key(course)
    if not key:
        raise ValueError("Choose a course to review.")
    entries = []
    covered = set()
    local = {lecture.id: lecture for lecture in library.lectures()}
    for lecture in local.values():
        if course_key(lecture.metadata.get("course", "")) == key:
            found = _local_entries(lecture)
            if found is not None:
                covered.add(lecture.id)
                entries.extend(found)
    for page in _exports(library):
        if page.stem in covered:
            continue
        header = _header(page)
        # The locally assigned course takes precedence over an older exported header.
        if page.stem in local and header:
            header = (header[0], header[1], local[page.stem].metadata.get("course", ""))
        if header and course_key(header[2]) == key:
            entries.extend(_export_entries(page, header))
    return sorted({e.key: e for e in entries}.values(), key=lambda e: (e.day, e.lecture, e.quotes[0].segment))


_STOP = set("a an the it to of for this that is was are be on in will now next from as my your our has at and by with instead due deadline monday tuesday wednesday thursday friday saturday sunday".split())
_ALIASES = {"laboratory": "lab", "midterm": "exam", "examination": "exam", "handin": "submission", "submit": "submission"}


def _terms(entry):
    words = re.findall(r"[^\W_]+", entry.summary.casefold(), re.UNICODE)
    return {_ALIASES.get(w, w).removesuffix("s") for w in words if len(w) > 1 and w not in _STOP}


def comparisons(current, entries):
    """Rank all other lectures. A paraphrase with no shared wording remains selectable."""
    words = _terms(current)
    ranked = []
    for other in entries:
        if other.lecture == current.lecture:
            continue
        terms = _terms(other)
        overlap = len(words & terms) / max(1, len(words | terms))
        ranked.append((overlap + (0.2 if current.kind == other.kind else 0), other))
    return sorted(ranked, key=lambda pair: (pair[0], pair[1].day), reverse=True)


def course_page(library, course):
    key = course_key(course)
    if not key:
        raise ValueError("Choose a course to review.")
    slug = re.sub(r"[^a-z0-9]+", "-", key).strip("-")[:54] or "course"
    library.initialize()
    root = subdir(subdir(library.vault, "Notes"), "Courses")
    return subdir(root, f"{slug}-{_digest(key)[:10]}") / "What changed.md"


def _citations(entry):
    return " ".join(f"[[Transcripts/{entry.lecture}#^{q.segment}|{q.time}]]" for q in entry.quotes)


def _source(entry):
    link = f"[[Keynotes/{entry.lecture}|Keynotes]]"
    lines = [f"**{plain(entry.title)}** · {entry.day} · {link}", "", plain(entry.summary), ""]
    for q in entry.quotes:
        lines.append(f"> {plain(q.text)} — {plain(q.speaker)} · [[Transcripts/{entry.lecture}#^{q.segment}|{q.time}]]")
    return "\n".join(lines)


_SECTIONS = {"confirmed": "Confirmed for my section", "comparisons": "Possible changes to review", "history": "Cited announcements"}


def _end(section):
    return f"<!-- lecture-asides:{section}:end -->"


def _read_page(page, course):
    if page.is_symlink() or (page.exists() and not page.is_file()):
        raise ValueError(f"Expected a regular course page at {page}")
    if not page.exists():
        return f"# What changed? · {plain(course)}\n\n" + "\n\n".join(
            f"## {heading}\n\n{_end(key)}" for key, heading in _SECTIONS.items()) + "\n"
    content = page.read_text(encoding="utf-8")
    if any(content.count(_end(key)) != 1 for key in _SECTIONS):
        raise ValueError(f"Course page has custom content or missing section markers. Keep a copy and move it aside to rebuild: {page}")
    return content


def _insert(content, section, key, block):
    marker = f"<!-- lecture-asides:{section}:{key} -->"
    if marker in content:
        return content
    return content.replace(_end(section), f"{marker}\n{block}\n\n{_end(section)}", 1)


def _with_announcements(content, entries):
    recorded = set(re.findall(r"<!-- lecture-asides:history:([0-9a-f]{20}) -->", content))
    if all(item.key in recorded for item in entries):
        return content
    for i, item in enumerate(entries):
        content = _insert(content, "history", item.key, _source(item))
        ranked = comparisons(item, [other for other in entries[:i] if other.wording != item.wording])
        # A sole previous announcement in the same category is worth comparing even if
        # the instructor used entirely different words. It remains a suggestion.
        same_kind = [other for _, other in ranked if other.kind == item.kind]
        if ranked and (ranked[0][0] >= 0.32 or same_kind == [ranked[0][1]]):
            previous = ranked[0][1]
            block = f"### {plain(item.summary)}\n\n{_source(previous)}\n\n{_source(item)}"
            content = _insert(content, "comparisons", _digest(previous.key, item.key), block)
    return content


def _save_page(page, content, updated):
    if not page.exists():
        atomic_write(page, updated.encode(), replace=False)
    elif updated != content:
        if page.is_symlink() or page.read_text(encoding="utf-8") != content:
            raise ValueError("The course page changed during review. Reopen it to include the latest edits.")
        atomic_write(page, updated.encode())


def review_course(library, course):
    page = course_page(library, course)
    with lock(page.parent):
        content = _read_page(page, course)
        entries = announcements(library, course)
        _save_page(page, content, _with_announcements(content, entries))
    return page, entries


def refresh_course(library, course):
    page, _ = review_course(library, course)
    return page


def confirm_change(library, course, previous_key, effective_key, scope, action):
    scope, action = scope.strip(), action.strip()
    if not scope or not action:
        raise ValueError("Enter the applicable section and the task you want to keep.")
    page = course_page(library, course)
    with lock(page.parent):
        entries = announcements(library, course)
        lookup = {item.key: item for item in entries}
        previous, effective = lookup.get(previous_key), lookup.get(effective_key)
        if previous is None or effective is None or previous.lecture == effective.lecture:
            raise ValueError("Choose two announcements from different lectures in this course.")
        content = _read_page(page, course)
        updated = _with_announcements(content, entries)
        identity = _digest(previous.key, effective.key, course_key(scope))
        block = (f"- [ ] {plain(action)} **({plain(scope)})** · {_citations(effective)}\n\n"
                 f"Previously recorded\n\n{_source(previous)}\n\nConfirmed source\n\n{_source(effective)}")
        updated = _insert(updated, "confirmed", identity, block)
        _save_page(page, content, updated)
    return page
