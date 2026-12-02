"""Install the bundled synthetic dialogue and its prepared results into a local vault."""

import hashlib
from importlib.resources import files
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import materials
from .folders import refresh_index
from .library import Library, Lecture, atomic_write, get_json, lock, put_json
from .speaker_names import export_pages


# Digest of the exact original distributed analysis, before separate Keynotes and Remarks.
_LEGACY_ANALYSIS = "8eb566005783d56a829970e35739862ac6c479411cf779cb307f211472f29824"


def _sample_slides(lecture, data):
    pages = {int(n): value for n, value in json.loads(data.joinpath("pendulum-pages.json").read_text()).items()}
    resource = data.joinpath("Pendulum lab.pdf")
    content = resource.read_bytes()
    # Keep a stable filename even when importlib serves resources from a zip archive.
    with TemporaryDirectory() as temporary:
        source = Path(temporary) / resource.name
        source.write_bytes(content)
        item = materials._attach(lecture, source, "slides", lambda _: len(pages))
    with lock(item.pdf.parent, blocking=True):
        if not item.pdf.exists():
            atomic_write(item.pdf, content, replace=False)
        if item.pdf.read_bytes() != content:
            return  # Someone replaced their copy of the slides; its content is no longer our sample.
        existing = materials.analyzed_pages(lecture, item)
        combined = {**pages, **existing}
        if combined != existing:
            put_json(item.pdf.parent / ".analysis.json", combined)
        materials._export(lecture, item, combined)
    refresh_index(lecture)


def load_demo(library: Library) -> Lecture:
    """Reopen the sample and repair missing assets, respecting transcript deletion."""
    data = files(__package__).joinpath("data")
    fixture = json.loads(data.joinpath("physics-lab.json").read_text(encoding="utf-8"))
    library.initialize()
    with lock(library.state):
        lecture = next((item for item in library.lectures() if item.metadata.get("sample") == "physics-lab"), None)
        if lecture is None:
            lecture = library.create("Physics lab briefing (sample)", "Physics 101 · Synthetic audio and prepared notes")
            lecture.metadata.update(demo=True, sample="physics-lab")
            put_json(lecture.state / "lecture.json", lecture.metadata)

    _sample_slides(lecture, data)
    with lock(lecture.state):
        audio = lecture.media / "audio.mp3"
        if audio.is_symlink():
            raise ValueError(f"Unexpected link in sample recording: {audio}")
        if not audio.exists():
            atomic_write(audio, data.joinpath("physics-lab.mp3").read_bytes())
        if lecture.has_deleted_transcript:
            return lecture
        transcript_file = lecture.state / "transcript.json"
        analysis_file = lecture.state / "analysis.json"
        if transcript_file.is_symlink() or analysis_file.is_symlink():
            raise ValueError("Sample transcript and analysis files must be local to this lecture.")
        if not transcript_file.exists():
            put_json(transcript_file, fixture["segments"])
        segments = get_json(transcript_file)
        analysis = get_json(analysis_file) if analysis_file.exists() else None
        if segments == fixture["segments"]:
            serialized = json.dumps(analysis, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            if analysis is None or hashlib.sha256(serialized.encode()).hexdigest() == _LEGACY_ANALYSIS:
                analysis = fixture["analysis"]
                put_json(analysis_file, analysis)
        export_pages(lecture, segments, analysis)
    return lecture
