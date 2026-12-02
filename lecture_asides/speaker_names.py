"""Review names for a single lecture while keeping the original transcription intact."""

from . import markdown
from .library import get_json, lock, put_json
from .name_suggestions import suggest_names


REVIEW_FILE = "speaker-names.json"


def reviewed_names(lecture):
    path = lecture.state / REVIEW_FILE
    if path.is_symlink():
        raise ValueError("The speaker review must be a regular file inside the lecture folder.")
    if not path.exists():
        return {"names": {}, "corrections": {}}
    return get_json(path)


def _segments(lecture):
    path = lecture.state / "transcript.json"
    if lecture.has_deleted_transcript or not path.is_file() or path.is_symlink():
        raise ValueError("Open a saved transcript to review its speakers.")
    return get_json(path)


def _speakers(segments):
    labels = (turn["speaker"] for segment in segments for turn in (segment.get("turns") or [segment]))
    return list(dict.fromkeys(label for label in labels if label and label != "Unknown"))


def speaker_review(lecture):
    with lock(lecture.state):
        segments = _segments(lecture)
        saved = reviewed_names(lecture)
    suggestions = suggest_names(segments)
    for item in suggestions:
        item["name"] = markdown.correct_names(item["name"], saved["corrections"])
    return {**saved, "speakers": _speakers(segments), "segments": segments, "suggestions": suggestions}


def export_pages(lecture, segments, analysis=None, *, include_notes=True):
    """Publish reviewed pages through the vault's existing handwritten-edit protection."""
    options = reviewed_names(lecture)
    pages = {"Transcripts": markdown.transcript_markdown(lecture, segments, analysis, **options)}
    if include_notes and analysis is not None:
        pages.update(markdown.note_pages(lecture, segments, analysis, **options))
    results = {folder: lecture.export(folder, content) for folder, content in pages.items()}
    from .folders import refresh_index
    refresh_index(lecture)
    return results


def _name(value):
    if not isinstance(value, str) or not value.strip() or not value.strip().isprintable():
        raise ValueError("Enter each name on one line.")
    return value.strip()


def save_names(lecture, names, *, previous_names=None, corrections=None, previous_corrections=None):
    """Save confirmed choices and rebuild the same lecture's exports without a model call."""
    with lock(lecture.state):
        lecture = lecture.library.open(lecture.id)
        segments = _segments(lecture)
        speakers = _speakers(segments)
        if any(label not in speakers for label in names):
            raise ValueError("The speaker labels have changed. Reopen Speaker names to review this transcript.")
        saved = reviewed_names(lecture)
        names = {label: _name(value) for label, value in names.items()}
        if corrections is None:
            corrections = saved["corrections"]
        spellings = {_name(wrong): _name(right) for wrong, right in corrections.items()}
        if len({word.casefold() for word in spellings}) != len(spellings):
            raise ValueError("Each original spelling can have only one correction.")
        # Changing a spelling also fixes any previously accepted label with that spelling.
        # Apply only new/changed rules so repeated saves cannot cascade replacements.
        initial_rules = saved["corrections"] if previous_corrections is None else previous_corrections
        changed_rules = {wrong: right for wrong, right in spellings.items() if initial_rules.get(wrong) != right}
        names = {label: markdown.correct_names(value, changed_rules) for label, value in names.items()}
        current = {"names": names, "corrections": spellings}
        for field, previous in (("names", previous_names), ("corrections", previous_corrections)):
            if previous is not None and previous != saved[field] and current[field] != saved[field]:
                raise ValueError("Another window updated the speaker review. Reopen it to see the latest names.")
        analysis_file = lecture.state / "analysis.json"
        analysis = get_json(analysis_file) if analysis_file.is_file() else None
        if current != saved:
            if analysis is not None and lecture.metadata.get("course"):
                from .courses import update_reviewed_sources
                update_reviewed_sources(lecture, segments, analysis, saved, current)
            put_json(lecture.state / REVIEW_FILE, current)
        results = export_pages(lecture, segments, analysis)
        drafts = [lecture.state / f"{folder}.generated.md" for folder, result in results.items()
                  if result != str(lecture.library.vault / folder / f"{lecture.id}.md")]
        return drafts
