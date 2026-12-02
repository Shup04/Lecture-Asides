"""Command-line interface for the lecture vault."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

from . import capture, jobs, markers
from .library import Library, get_json, lock, put_json
from .preferences import preferred_vault
from .speaker_names import export_pages


def parser():
    cli = argparse.ArgumentParser(prog="lecture-asides", description="Record, transcribe, and review a lecture locally.")
    cli.add_argument("--vault", type=Path, default=preferred_vault(),
                     help="Obsidian vault root (also LECTURE_ASIDES_VAULT)")
    commands = cli.add_subparsers(dest="action", required=True)
    jobs.add_commands(commands)
    commands.add_parser("init", help="prepare the lecture directories in a vault")
    commands.add_parser("list", help="list lectures captured on this machine")
    new = commands.add_parser("new", help="create a lecture before adding a recording or slides")
    new.add_argument("title")
    new.add_argument("--course", default="")
    new.add_argument("--folder", default="", help="existing lecture folder")
    folder = commands.add_parser("folder", help="create a lecture folder")
    folder.add_argument("name")
    folder.add_argument("--parent", default="")
    ingest = commands.add_parser("import", help="import local audio or video; omit the file to use the file picker")
    ingest.add_argument("file", type=Path, nargs="?")
    ingest.add_argument("--title")
    ingest.add_argument("--course", default="")
    ingest.add_argument("--lecture", help="attach audio to an existing lecture ID")
    record = commands.add_parser("record", help="control the background microphone recorder")
    controls = record.add_subparsers(dest="operation", required=True)
    start = controls.add_parser("start")
    start.add_argument("--title")
    start.add_argument("--lecture", help="record into an existing lecture ID")
    start.add_argument("--course", default="")
    start.add_argument("--device", default="default", help="PulseAudio/PipeWire-Pulse source name")
    controls.add_parser("status")
    controls.add_parser("stop").add_argument("id", nargs="?", help="optional lecture ID to stop or recover")
    markers.add_commands(commands)
    transcribe = commands.add_parser("transcribe", help="create the timestamped transcript with local WhisperX")
    transcribe.add_argument("id")
    transcribe.add_argument("--no-diarize", action="store_true", help="transcribe without distinguishing voices")
    commands.add_parser("delete-transcript", help="move a transcript to the lecture's local trash").add_argument("id")
    commands.add_parser("restore-transcript", help="restore the deleted transcript and its edits").add_argument("id")
    notes = commands.add_parser("notes", help="send the transcript to OpenAI for notes, keynotes and possible roles")
    notes.add_argument("id")
    notes.add_argument("--upgrade", action="store_true", help="generate scoped remarks and summary keynotes for legacy notes")
    sync = commands.add_parser("sync", help="opt-in Git sync for the vault's Markdown")
    git = sync.add_subparsers(dest="operation", required=True)
    git.add_parser("init").add_argument("--remote", required=True, help="your dedicated private GitHub repository URL")
    git.add_parser("run").add_argument("--include-transcripts", action="store_true",
                                       help="also publish transcript Markdown")
    return cli


def pick_media():
    from .chooser import choose_path
    return choose_path()


def ingest(library, args, source=None):
    existing = getattr(args, "lecture", None)
    if existing:
        if args.title or args.course:
            raise ValueError("Choose an existing lecture or provide a title and course for a new one.")
        lecture = library.open(existing)
    else:
        title = args.title if args.title is not None else (source.stem if source else "")
        lecture = library.create(title, args.course)
    try:
        with lock(lecture.state):
            if existing and (lecture.has_deleted_transcript or (lecture.state / "transcript.json").is_file()
                             or (lecture.state / "analysis.json").is_file()
                             or (library.vault / "Keynotes" / f"{lecture.id}.md").is_file()):
                raise ValueError("This lecture already has transcript evidence. Create a new lecture for different audio.")
            if source is None:
                capture.start_recording(lecture.media, device=args.device)
            else:
                capture.import_media(lecture.media, source)
    except (RuntimeError, ValueError, OSError):
        # Keep recoverable recordings and only remove a fresh, unused entry.
        if not existing and capture.recording_status(lecture.media) == "empty":
            (lecture.media / ".recorder.log").unlink(missing_ok=True)
            lecture.media.rmdir()
            (lecture.state / "lecture.json").unlink()
            lecture.state.rmdir()
        raise
    print(lecture.id)


def recordings(library):
    return [(item, status) for item in library.lectures()
            if (status := capture.recording_status(item.media)) in ("recording", "interrupted")]


def run(args):
    library = Library(args.vault)
    if args.action == "init":
        library.initialize()
        print(library.vault)
    elif args.action == "list":
        for lecture in library.lectures():
            print(f"{lecture.id}\t{capture.recording_status(lecture.media)}\t{lecture.metadata['title']}")
    elif args.action in ("new", "folder"):
        from . import folders
        if args.action == "folder":
            print(folders.create_folder(library, args.name, args.parent))
        else:
            print(folders.create_lecture(library, args.title, args.course, args.folder).id)
    elif args.action == "queue":
        jobs.command(library, args)
    elif args.action == "import":
        source = args.file.expanduser() if args.file else pick_media()
        if source is not None:
            if not source.is_file():
                raise ValueError(f"Media file does not exist: {source}")
            ingest(library, args, source)
    elif args.action in ("mark", "markers", "recording-indicator", "mic-check"):
        markers.run(library, args)
    elif args.action == "record":
        if args.operation == "start":
            library.initialize()
            # Hold until the recorder reports ready so two terminals cannot both start it.
            with lock(library.state):
                for item, status in recordings(library):
                    if status == "recording":
                        raise ValueError(f"Already recording {item.id}. Use 'record stop' first.")
                ingest(library, args)
        elif args.operation == "status":
            current = recordings(library)
            for lecture, status in current:
                print(f"{status}\t{lecture.id}\t{lecture.metadata['title']}")
            if not current:
                print("No active or interrupted recording.")
        else:
            if args.id:
                lecture = library.open(args.id)
            else:
                candidates = recordings(library)
                active = [item for item, status in candidates if status == "recording"]
                targets = active or [item for item, _ in candidates]
                if len(targets) != 1:
                    raise ValueError("Use 'record status' to find an active or interrupted recording, then 'record stop ID'.")
                lecture = targets[0]
            with lock(lecture.state):
                print(capture.stop_recording(lecture.media))
    elif args.action in ("transcribe", "notes"):
        process(library.open(args.id), args)
    elif args.action in ("delete-transcript", "restore-transcript"):
        lecture = library.open(args.id)
        with lock(lecture.state):
            if jobs.is_active(lecture):
                raise ValueError("Cancel the queued transcription and wait for it to stop before changing the transcript.")
            if args.action == "delete-transcript":
                lecture.delete_transcript()
                print("Transcript moved to trash.")
            else:
                lecture.restore_transcript()
                print("Transcript restored.")
            from .folders import refresh_index
            refresh_index(lecture)
    elif args.action == "sync":
        from . import sync
        if args.operation == "init":
            sync.init_sync(library.vault, args.remote)
            print("Vault connected. Use 'sync run' when your Markdown is ready to share.")
        else:
            print(sync.sync_vault(library.vault, include_transcripts=args.include_transcripts))


def report_transcription(stage, percent=None):
    from .providers import PROGRESS_PREFIX, PROGRESS_STAGES
    if os.environ.get("LECTURE_ASIDES_PROGRESS") == "json":
        message = PROGRESS_PREFIX + json.dumps({"stage": stage, "percent": percent})
    else:
        message = PROGRESS_STAGES[stage]
        if percent is not None:
            message += f" · {percent:g}% of speech segments"
    print(message, file=sys.stderr, flush=True)


def process(lecture, args):
    from . import providers
    with lock(lecture.state):
        if args.action == "transcribe" and jobs.is_active(lecture):
            raise ValueError("This transcription is in the background queue. Use 'queue list' to check progress.")
        if lecture.has_deleted_transcript:
            raise ValueError("This transcript is in the trash. Use 'restore-transcript ID' to recover it, "
                             "or import the saved recording as a new lecture for a fresh transcript.")
        transcript_file = lecture.state / "transcript.json"
        analysis_file = lecture.state / "analysis.json"
        if transcript_file.is_file():
            segments = get_json(transcript_file)
            if args.action == "transcribe":
                print("Using the saved transcript. To try different speaker settings, import the recording as a new lecture.")
        elif args.action == "transcribe":
            if capture.recording_status(lecture.media) != "ready":
                raise ValueError("A finished recording or imported media file is required. Check 'record status'.")
            segments = providers.transcribe(lecture.media / "audio.mp3", diarize=not args.no_diarize,
                                           on_progress=report_transcription)
            report_transcription("saving")
            put_json(transcript_file, segments)
        else:
            raise ValueError("Use 'transcribe ID' to create a local transcript first.")
        analysis = get_json(analysis_file) if analysis_file.is_file() else None
        if args.action == "notes" and (analysis is None or (getattr(args, "upgrade", False) and "remarks" not in analysis)):
            updated = providers.extract_notes(segments)
            if analysis is not None:
                backup = lecture.state / "analysis-before-remarks.json"
                if not backup.exists():
                    put_json(backup, analysis)
            put_json(analysis_file, updated)
            analysis = updated
        for result in export_pages(lecture, segments, analysis, include_notes=args.action == "notes").values():
            print(result)
    if args.action == "notes" and (course := lecture.metadata.get("course", "").strip()):
        from .courses import refresh_course
        try:
            refresh_course(lecture.library, course)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"Notes saved. Open Course changes to refresh the course page. {exc}", file=sys.stderr)


def main(argv=None):
    if not (sys.argv[1:] if argv is None else argv):
        try:
            from .gui import main as open_window
        except ImportError as exc:
            print(f"Desktop UI unavailable ({exc}). Use --help for terminal commands.", file=sys.stderr)
            return 1
        return open_window([])
    try:
        run(parser().parse_args(argv))
    except BlockingIOError:
        print("Another Lecture Asides operation is using this lecture or vault. Retry when it finishes.", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        print(f"Lecture Asides: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
