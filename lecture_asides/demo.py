"""Install the bundled synthetic dialogue and its prepared results into a local vault."""

from importlib.resources import files
import json

from .library import Library, Lecture, atomic_write, get_json, lock, put_json
from .speaker_names import export_pages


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
        if not transcript_file.exists():
            put_json(transcript_file, fixture["segments"])
        if not analysis_file.exists():
            put_json(analysis_file, fixture["analysis"])
        segments = get_json(transcript_file)
        analysis = get_json(analysis_file)
        export_pages(lecture, segments, analysis)
    return lecture
