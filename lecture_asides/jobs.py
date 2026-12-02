"""Durable, per-vault transcription work. Model processes never depend on a Tk window."""

from contextlib import closing, contextmanager, ExitStack, suppress
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

from . import capture, markdown, providers
from .library import Library, get_json, lock, put_json, subdir


ACTIVE = ("queued", "running", "cancelling")
DATABASE = "transcription-jobs.sqlite3"
SPEECH = "speech-checkpoint.json"
ALIGNMENT = "alignment-checkpoint.json"
WORK = ".transcription-work"
SCHEMA = """CREATE TABLE IF NOT EXISTS jobs (
    lecture_id TEXT PRIMARY KEY, status TEXT NOT NULL, stage TEXT NOT NULL, percent REAL,
    queued_at REAL NOT NULL, started_at REAL, updated_at REAL NOT NULL, finished_at REAL,
    diarize INTEGER NOT NULL, speech_ready INTEGER NOT NULL DEFAULT 0, error TEXT
)"""


def _connect(library, *, create=False):
    path = library.state / DATABASE
    if library.state.is_symlink() or path.is_symlink():
        raise ValueError("Unexpected link in the transcription queue.")
    db = sqlite3.connect(path.as_uri() + ("?mode=rwc" if create else "?mode=rw"),
                         uri=True, timeout=3, isolation_level=None)
    db.row_factory = sqlite3.Row
    if create:
        db.execute(SCHEMA)
    return db


@contextmanager
def _transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def list_jobs(library):
    if not (library.state / DATABASE).exists():
        return []
    with closing(_connect(library)) as db:
        return [_job(row) for row in db.execute("SELECT * FROM jobs ORDER BY queued_at, lecture_id")]


def _job(row):
    return dict(row, diarize=bool(row["diarize"]), speech_ready=bool(row["speech_ready"]))


def is_active(lecture):
    if not (lecture.library.state / DATABASE).exists():
        return False
    with closing(_connect(lecture.library)) as db:
        row = db.execute("SELECT status FROM jobs WHERE lecture_id=?", (lecture.id,)).fetchone()
        return bool(row and row["status"] in ACTIVE)


def enqueue(library, identifier, diarize=True):
    lecture = library.open(identifier)
    with lock(lecture.state), closing(_connect(library, create=True)) as db, _transaction(db):
        if lecture.has_deleted_transcript:
            raise ValueError("Restore this lecture’s transcript before queueing it.")
        if capture.recording_status(lecture.media) != "ready":
            raise ValueError("Finish recording or importing the lecture before queueing it.")
        job = db.execute("SELECT * FROM jobs WHERE lecture_id=?", (identifier,)).fetchone()
        speech_ready = (lecture.state / SPEECH).is_file()
        if not speech_ready and (lecture.state / "transcript.json").is_file():
            raise ValueError("This lecture already has a saved transcript. Import its audio as a new lecture to reprocess it.")
        if not job or (job["status"] not in ACTIVE and
                       not (job["status"] == "completed" and (job["diarize"] or not diarize))):
            now = time.time()
            db.execute("""INSERT OR REPLACE INTO jobs
                       (lecture_id,status,stage,queued_at,updated_at,diarize,speech_ready)
                       VALUES (?,'queued','loading',?,?,?,?)""", (identifier, now, now, bool(diarize), speech_ready))
    resume(library)
    with closing(_connect(library)) as db:
        return _job(db.execute("SELECT * FROM jobs WHERE lecture_id=?", (identifier,)).fetchone())


def cancel(library, identifier):
    library.open(identifier)
    if not (library.state / DATABASE).exists():
        return
    now = time.time()
    with closing(_connect(library)) as db, _transaction(db):
        db.execute("""UPDATE jobs SET status='cancelled', updated_at=?, finished_at=?
                      WHERE lecture_id=? AND status='queued'""", (now, now, identifier))
        db.execute("""UPDATE jobs SET status='cancelling', updated_at=?
                      WHERE lecture_id=? AND status='running'""", (now, identifier))
    resume(library)


def resume(library):
    """Take the worker lock before spawning so simultaneous app launches start one worker."""
    if not (library.state / DATABASE).is_file():
        return
    with closing(_connect(library)) as db:
        if not db.execute("SELECT 1 FROM jobs WHERE status IN ('queued','running','cancelling') LIMIT 1").fetchone():
            return
    path = library.state / "transcription-worker.lock"
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        env = dict(os.environ)
        env.pop("OPENAI_API_KEY", None)
        proc = subprocess.Popen([sys.executable, "-m", "lecture_asides.jobs", str(library.vault), str(fd)],
                                cwd=Path(__file__).resolve().parent.parent, pass_fds=(fd,), env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True, umask=0o077)
        threading.Thread(target=proc.wait, daemon=True).start()
    finally:
        os.close(fd)


class Cancelled(Exception):
    pass


def _check_cancel(db, identifier):
    if db.execute("SELECT status FROM jobs WHERE lecture_id=?", (identifier,)).fetchone()[0] == "cancelling":
        raise Cancelled()


def _progress(db, identifier, stage, percent=None):
    db.execute("UPDATE jobs SET stage=?, percent=?, updated_at=? WHERE lecture_id=? AND status='running'",
               (stage, percent, time.time(), identifier))


@contextmanager
def _publish(db, lecture):
    # Notes can be generated while labels are running. Wait for that same lecture lock to publish.
    with ExitStack() as stack:
        while True:
            _check_cancel(db, lecture.id)
            try:
                stack.enter_context(lock(lecture.state))
                break
            except BlockingIOError:
                time.sleep(.2)
        if lecture.has_deleted_transcript:
            raise ValueError("The lecture transcript is in the trash.")
        yield


def _stop_group(child):
    # A live, unreaped child is the leader of this stage's private process group.
    with suppress(ProcessLookupError):
        os.killpg(child.pid, signal.SIGTERM)
    time.sleep(.3)
    with suppress(ProcessLookupError):
        os.killpg(child.pid, signal.SIGKILL)
    child.wait()


def _whisper_python():
    tool = shutil.which("whisperx")
    if not tool:
        raise RuntimeError("Install WhisperX and put its command on PATH.")
    executable = Path(tool).resolve()
    # uv/pipx and virtualenv launchers keep Python beside the resolved entry point.
    # A user-site pip install instead points at its Python in the entry point's shebang.
    with executable.open("rb") as handle:
        first = handle.readline(512).decode(errors="replace").strip()
    words = first[2:].split() if first.startswith("#!") else []
    interpreter = None
    if len(words) == 1 and Path(words[0]).name.startswith("python"):
        interpreter = words[0]
    elif len(words) == 2 and Path(words[0]).name == "env" and words[1].startswith("python"):
        interpreter = shutil.which(words[1])
    for path in (executable.with_name("python"), interpreter, executable.with_name("python3")):
        if path and Path(path).is_file() and os.access(path, os.X_OK):
            return str(path)
    raise RuntimeError("Install WhisperX in a Python environment or use its Python console entry point.")


def _run_stage(db, lecture, phase, source):
    _check_cancel(db, lecture.id)
    stage = {"speech": "loading", "align": "aligning", "speakers": "diarizing"}[phase]
    _progress(db, lecture.id, stage)
    python = _whisper_python()
    engine = Path(__file__).with_name("queue_engine.py")
    scratch = subdir(lecture.library.state, WORK)
    with tempfile.TemporaryDirectory(dir=scratch, prefix="stage-") as temp:
        work = Path(temp)
        command = [str(python), str(engine), phase, str(lecture.media / "audio.mp3"),
                   str(source), str(work), str(os.getpid())]
        env = dict(os.environ, PYANNOTE_METRICS_ENABLED="0", TMPDIR=temp)
        env.pop("OPENAI_API_KEY", None)
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, start_new_session=True, env=env) as child:
            previous = None
            try:
                while child.poll() is None:
                    _check_cancel(db, lecture.id)
                    progress = work / "progress.json"
                    if progress.is_file():
                        event = get_json(progress)
                        if event != previous:
                            _progress(db, lecture.id, *event)
                            previous = event
                    time.sleep(.2)
            except BaseException:
                if child.returncode is None:
                    _stop_group(child)
                raise
        if child.returncode:
            hint = {"speech": "Check the recording and WhisperX speech model.",
                    "align": "Check availability of the word-alignment model for this language.",
                    "speakers": "Check Hugging Face access to the pyannote Community-1 model."}[phase]
            raise RuntimeError(f"{providers.PROGRESS_STAGES[stage]} failed. {hint}")
        return get_json(work / "output.json")


def _export(lecture, segments):
    analysis = lecture.state / "analysis.json"
    lecture.export("Transcripts", markdown.transcript_markdown(
        lecture, segments, get_json(analysis) if analysis.is_file() else None))


def _complete(db, identifier):
    now = time.time()
    db.execute("""UPDATE jobs SET status='completed',stage='saving',percent=NULL,finished_at=?,updated_at=?
                  WHERE lecture_id=?""", (now, now, identifier))


def _process(db, lecture, diarize):
    speech_file = lecture.state / SPEECH
    alignment_file = lecture.state / ALIGNMENT
    transcript = lecture.state / "transcript.json"
    if not speech_file.exists():
        raw = _run_stage(db, lecture, "speech", speech_file)
        speech = {"language": raw["language"], "segments": providers.transcript_segments(raw)}
        with _publish(db, lecture):
            put_json(speech_file, speech)
    speech = get_json(speech_file)
    with _publish(db, lecture), _transaction(db):
        _check_cancel(db, lecture.id)
        if not transcript.exists():
            put_json(transcript, speech["segments"])
        _export(lecture, get_json(transcript))
        db.execute("UPDATE jobs SET speech_ready=1, updated_at=? WHERE lecture_id=?", (time.time(), lecture.id))
        if not diarize:
            _complete(db, lecture.id)
    if not diarize:
        return
    if not alignment_file.exists():
        alignment = _run_stage(db, lecture, "align", speech_file)
        with _publish(db, lecture):
            put_json(alignment_file, alignment)
    labeled = providers.apply_speakers(speech["segments"], _run_stage(db, lecture, "speakers", alignment_file))
    with _publish(db, lecture), _transaction(db):
        _check_cancel(db, lecture.id)
        put_json(transcript, labeled)
        _export(lecture, labeled)
        _complete(db, lecture.id)


def _worker(library, guard):
    # A killed supervisor cannot run TemporaryDirectory's cleanup. Only this worker can own
    # inference stages for the vault, and a new attempt always receives a fresh directory.
    for stale in subdir(library.state, WORK).glob("stage-*"):
        if stale.is_dir() and not stale.is_symlink():
            shutil.rmtree(stale)
    with closing(_connect(library)) as db:
        now = time.time()
        with _transaction(db):
            # Holding the inherited worker lock proves any predecessor has exited.
            db.execute("UPDATE jobs SET status='queued', updated_at=? WHERE status='running'", (now,))
            db.execute("UPDATE jobs SET status='cancelled', updated_at=?, finished_at=? WHERE status='cancelling'", (now, now))
        while True:
            with _transaction(db):
                row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY queued_at,lecture_id LIMIT 1").fetchone()
                if row is None:
                    # Release before committing the empty check, so a concurrent enqueue can take over.
                    fcntl.flock(guard, fcntl.LOCK_UN)
                    return
                identifier = row["lecture_id"]
                now = time.time()
                db.execute("UPDATE jobs SET status='running',started_at=?,updated_at=? WHERE lecture_id=?",
                           (now, now, identifier))
            error = None
            try:
                _process(db, library.open(identifier), row["diarize"])
                continue
            except Cancelled:
                status = "cancelled"
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                status = "failed"
                error = str(exc) if isinstance(exc, (ValueError, RuntimeError, OSError)) else "Unexpected model output."
            now = time.time()
            db.execute("""UPDATE jobs SET status=CASE WHEN status='cancelling' THEN 'cancelled' ELSE ? END,
                          error=CASE WHEN status='cancelling' THEN NULL ELSE ? END,finished_at=?,updated_at=?
                          WHERE lecture_id=?""", (status, error, now, now, identifier))


def add_commands(commands):
    queue_parser = commands.add_parser("queue", help="manage detached local transcription")
    operations = queue_parser.add_subparsers(dest="operation", required=True)
    add = operations.add_parser("add")
    add.add_argument("id")
    add.add_argument("--no-diarize", action="store_true")
    operations.add_parser("cancel").add_argument("id")
    operations.add_parser("list")
    operations.add_parser("resume")


def command(library, args):
    if args.operation == "add":
        print(json.dumps(enqueue(library, args.id, not args.no_diarize)))
    elif args.operation == "cancel":
        cancel(library, args.id)
    elif args.operation == "resume":
        resume(library)
    else:
        print(json.dumps(list_jobs(library)))


if __name__ == "__main__":
    _worker(Library(Path(sys.argv[1])), int(sys.argv[2]))
