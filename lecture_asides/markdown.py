"""Render Obsidian Markdown. All citations resolve to the stored source segments."""

import html
import re


def plain(value):
    # A speaker can literally say a Markdown link, a heading, or an HTML tag.
    value = html.escape(" ".join(str(value).split()), quote=False)
    return re.sub(r"([\\\x60*_\[\]|#^~=])", r"\\\1", value)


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


def transcript_markdown(lecture, segments, analysis=None):
    lines = header(lecture, "Transcript")
    lines += [f"![[Recordings/{lecture.id}/audio.mp3]]", ""]
    if analysis and analysis.get("roles"):
        lines.extend(["## Possible speaker roles", ""])
        indexed = {segment["id"]: segment for segment in segments}
        for role in analysis["roles"]:
            links = citations(lecture, indexed, role["evidence"])
            lines.append(f"- **{plain(role['speaker'])}** may be the {plain(role['role'])}. {links}")
        lines.append("")
    lines.extend(["## Transcript", ""])
    for segment in segments:
        parts = []
        for turn in segment.get("turns") or [segment]:
            time = timestamp(turn["start"])
            parts.append(f"[{time}](#audio-time={time}) **{plain(turn['speaker'])}** — {plain(turn['text'])}")
        lines.append(" · ".join(parts) + f" ^{segment['id']}")
        lines.append("")
    return "\n".join(lines)


def note_pages(lecture, segments, analysis):
    indexed = {segment["id"]: segment for segment in segments}
    notes = header(lecture, "Notes")
    notes += [f"[[Transcripts/{lecture.id}|Full transcript]] · [[Keynotes/{lecture.id}|Keynotes]]", ""]
    for section in analysis["notes"]:
        notes.extend([f"## {plain(section['heading'])}", ""])
        for point in section["points"]:
            links = citations(lecture, indexed, point["evidence"])
            notes.append(f"- {plain(point['text'])} {links}")
        notes.append("")
    keynotes = header(lecture, "Keynotes")
    keynotes += [f"[[Notes/{lecture.id}|Full notes]] · [[Transcripts/{lecture.id}|Full transcript]]", ""]
    for item in analysis["keynotes"]:
        links = citations(lecture, indexed, item["evidence"])
        keynotes.append(f"- **{plain(item['kind'])}** — {plain(item['text'])} {links}")
        for sid in dict.fromkeys(item["evidence"]):
            source = indexed[sid]
            keynotes.extend(["", f"  > {plain(source['text'])} — {plain(source['speaker'])}, {timestamp(source['start'])}"])
        keynotes.append("")
    if not analysis["keynotes"]:
        keynotes.append("No supported exam, grading, deadline, or other study-changing remarks were identified.")
    return {"Notes": "\n".join(notes).rstrip() + "\n", "Keynotes": "\n".join(keynotes).rstrip() + "\n"}
