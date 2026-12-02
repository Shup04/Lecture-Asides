"""Render Obsidian Markdown. All citations resolve to the stored source segments."""

import hashlib
import html
import json
import re


SPELLING_NOTE = "This page includes reviewed name spellings. The original transcription is kept locally."


def correct_names(text, corrections):
    """Replace complete names once, including possessives, without changing longer names."""
    if not corrections:
        return text
    names = {name.casefold(): replacement for name, replacement in corrections.items() if name}
    if not names:
        return text
    # Prefer a full name over its first name. Keep surnames like O’Brian and
    # hyphenated names intact when only the standalone name has been corrected.
    choices = "|".join(re.escape(name) for name in sorted(corrections, key=len, reverse=True) if name)
    pattern = rf"(?<!\w)(?<!\w[-‐‑'’])(?:{choices})(?!\w|[-‐‑]\w|['’](?!s\b)\w)"
    return re.sub(pattern, lambda match: names.get(match[0].casefold(), match[0]), text, flags=re.IGNORECASE)


def corrected_prose(text, names=None, corrections=None):
    """Generated prose may contain either a speaker label or a misspelled name."""
    return correct_names(text, {**(corrections or {}), **(names or {})})


def quote_speaker(segment, names=None):
    names = names or {}
    turns = segment.get("turns") or [segment]
    return " / ".join(dict.fromkeys(names.get(turn["speaker"], turn["speaker"]) for turn in turns))


def plain(value):
    # A speaker can literally say a Markdown link, a heading, or an HTML tag.
    value = html.escape(" ".join(str(value).split()), quote=False)
    return re.sub(r"([\\\x60*_\[\]|#^~=])", r"\\\1", value)


def source_key(lecture_id, kind, summary, evidence):
    """Use the original wording for a stable course citation on either device."""
    parts = (lecture_id, kind, plain(summary), [(sid, plain(text)) for sid, text in evidence])
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:20]


def timestamp(seconds):
    hours, rest = divmod(int(seconds), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


def header(lecture, label):
    meta = lecture.metadata
    course = plain(meta["course"])
    return [f"# {plain(meta['title'])} — {label}", "", " · ".join(filter(None, [meta["created"][:10], course])), ""]


def citations(lecture, indexed, evidence):
    return " ".join(
        f"[[Transcripts/{lecture.id}#^{sid}|{timestamp(indexed[sid]['start'])}]]"
        for sid in evidence
    )


def transcript_markdown(lecture, segments, analysis=None, *, names=None, corrections=None):
    names = names or {}
    spelling_changed = False
    lines = header(lecture, "Transcript")
    lines += [f"![[Recordings/{lecture.id}/audio.mp3]]", ""]
    if analysis and analysis.get("roles"):
        lines.extend(["## Possible speaker roles", ""])
        indexed = {segment["id"]: segment for segment in segments}
        for role in analysis["roles"]:
            links = citations(lecture, indexed, role["evidence"])
            speaker = names.get(role["speaker"], role["speaker"])
            lines.append(f"- **{plain(speaker)}** may be the {plain(role['role'])}. {links}")
        lines.append("")
    lines.extend(["## Transcript", ""])
    for segment in segments:
        parts = []
        for turn in segment.get("turns") or [segment]:
            time = timestamp(turn["start"])
            speaker = names.get(turn["speaker"], turn["speaker"])
            wording = correct_names(turn["text"], corrections)
            spelling_changed |= wording != turn["text"]
            parts.append(f"[{time}](#audio-time={time}) **{plain(speaker)}** — {plain(wording)}")
        lines.append(" · ".join(parts) + f" ^{segment['id']}")
        lines.append("")
    if spelling_changed:
        lines.extend([SPELLING_NOTE, ""])
    return "\n".join(lines)


def remark_statement(item):
    """Carry the source's scope into course comparisons as well as the lecture page."""
    if "scope_basis" not in item:
        return item["text"]
    scope = {"explicit": "Stated scope", "inferred": "Likely scope from context",
             "unknown": "Scope unspecified in the transcript"}[item["scope_basis"]]
    if item["scope_basis"] != "unknown":
        scope += " — " + item["scope"]
    return f"{item['text']} ({scope})"


def note_pages(lecture, segments, analysis, *, names=None, corrections=None):
    changed_pages = set()

    def render(text, page, *, spoken=False):
        wording = correct_names(text, corrections)
        if wording != text:
            changed_pages.add(page)
        return plain(wording if spoken or not names else corrected_prose(text, names, corrections))

    indexed = {segment["id"]: segment for segment in segments}
    modern = "remarks" in analysis
    remarks_link = f" · [[Remarks/{lecture.id}|Remarks]]" if modern else ""
    notes = header(lecture, "Notes")
    notes += [f"[[Transcripts/{lecture.id}|Full transcript]] · [[Keynotes/{lecture.id}|Keynotes]]{remarks_link}", ""]
    for section in analysis["notes"]:
        notes.extend([f"## {render(section['heading'], 'Notes')}", ""])
        for point in section["points"]:
            links = citations(lecture, indexed, point["evidence"])
            notes.append(f"- {render(point['text'], 'Notes')} {links}")
        notes.append("")
    nav = f"[[Notes/{lecture.id}|Full notes]] · [[Transcripts/{lecture.id}|Full transcript]]"
    folder = "Remarks" if modern else "Keynotes"
    announcements = header(lecture, folder) + [nav, ""]
    for item in analysis.get("remarks", analysis["keynotes"]):
        evidence = list(dict.fromkeys(item["evidence"]))
        links = citations(lecture, indexed, evidence)
        statement = remark_statement(item)
        summary = render(statement, folder)
        wording_changed = summary != plain(statement)
        announcements.append(f"- **{plain(item['kind'])}** — {summary} {links}")
        for sid in evidence:
            source = indexed[sid]
            quote = render(source["text"], folder, spoken=True)
            wording_changed |= quote != plain(source["text"])
            speaker = plain(quote_speaker(source, names))
            announcements.extend(["", f"  > {quote} — {speaker}, {timestamp(source['start'])}"])
        if wording_changed:
            original = [(sid, indexed[sid]["text"]) for sid in evidence]
            key = source_key(lecture.id, item["kind"], statement, original)
            announcements.append(f"<!-- lecture-asides:source:{key} -->")
        if modern:
            clocks = [timestamp(indexed[sid]["start"]) for sid in evidence]
            announcements.extend(["", "  Replay " + " · ".join(f"[{clock}](#audio-time={clock})" for clock in clocks)])
            if item["implication"].strip():
                announcements.extend(["", f"  **Study implication** — {render(item['implication'], folder)}"])
        announcements.append("")
    if not analysis.get("remarks", analysis["keynotes"]):
        announcements.append("No supported exam, grading, deadline, or other study-changing remarks were identified.")
    pages = {"Notes": notes, folder: announcements}
    if modern:
        keynotes = header(lecture, "Keynotes") + [nav + remarks_link, ""]
        for item in analysis["keynotes"]:
            keynotes.append(f"- {render(item['text'], 'Keynotes')} {citations(lecture, indexed, item['evidence'])}")
        if not analysis["keynotes"]:
            keynotes.append("No substantive overview points were identified in the transcript.")
        pages["Keynotes"] = keynotes
    for page in changed_pages:
        pages[page].extend(["", SPELLING_NOTE])
    return {folder: "\n".join(lines).rstrip() + "\n" for folder, lines in pages.items()}
