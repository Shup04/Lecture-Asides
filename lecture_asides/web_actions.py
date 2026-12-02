"""The local reader's view of the existing desktop controller."""

import math
import re

from . import folders
from .gui import ACTIVE_JOBS, TABS, can_attach_audio
from .markers import list_markers, microphone_check
from .material_matches import show_matches
from .materials import list_materials
from .reader import HEADER, _page_rows, body
from .setup_ui import show_setup
from .speaker_ui import show_speakers


class Workspace:
    """Project desktop state and handle a finite set of user gestures on its UI thread."""

    def __init__(self, app):
        self.app = app
        self._rows = None
        self._page = None
        self._page_rows = []
        self.mic_status = ""
        app.prefer_remarks = True
        if app.row and app.row.has_notes and app.tab == "Keynotes":
            preferred = app.study_tab(app.selected)
            if preferred != app.tab:
                app.open_tab(preferred)

    def _refresh_library(self):
        app = self.app
        # App.refresh replaces the row list after a vault change, completed job,
        # attachment, folder move or speaker edit. Playback ticks reuse it.
        if self._rows is app.rows:
            return
        self._lectures = [
            dict(id=r.id, title=r.title, course=r.course, date=r.date, status=r.status,
                 folder=app.folder_members.get(r.id, ""), hasAudio=r.status == "ready",
                 hasNotes=r.has_notes, hasTranscript=r.has_transcript)
            for r in app.rows
        ]
        self._materials = []
        self._has_markers = False
        if app.selected:
            lecture = app.desktop.library.open(app.selected)
            self._materials = [dict(title=m.title, pages=m.pages, kind=m.kind)
                               for m in list_materials(lecture)]
            self._has_markers = bool(list_markers(lecture))
        self._rows = app.rows

    def snapshot(self):
        app = self.app
        self._refresh_library()
        page = app.current_page
        if self._page is not page:
            header = HEADER.match(page) if page else None
            remarks = bool(header and header[1] == "Remarks")
            self._page_rows = list(_page_rows(body(page), remarks)) if page else []
            self._page = page
        player = app.player
        progress = None
        panel = app.progress_panel
        if panel.identifier:
            job = app.background.get(panel.identifier, {})
            progress = dict(id=panel.identifier, title=panel.heading.cget("text"), phase=panel.phase.cget("text"),
                            detail=panel.detail.cget("text"), percent=job.get("percent") if job.get("status") == "running" else None,
                            canCancel=str(panel.cancel_button.cget("state")) != "disabled")
        selected_job = app.background.get(app.selected, {})
        return dict(
            lectures=self._lectures, folders=app.folder_options[2:], folderFilter=app.folder_filter,
            selected=app.selected, tab=app.tab, page=page, pageRows=self._page_rows, focusedSegment=app.focused_segment,
            progress=progress, jobStatus=selected_job.get("status"), jobError=selected_job.get("error"),
            recording=next((r.id for r in app.rows if r.status == "recording"), None),
            status=app.status.cget("text"), busy=bool(app.jobs), captureBusy="capture" in app.jobs,
            workBusy="work" in app.jobs, micStatus=self.mic_status,
            player=dict(available=bool(player.duration), duration=player.duration,
                        position=round(player.position, 1), playing=player.playing),
            hasDeletedTranscript=bool(app.row and app.row.has_deleted_transcript),
            canAttachAudio=bool(can_attach_audio(app.row)), materials=self._materials, hasMarkers=self._has_markers,
            vaultName=app.desktop.library.vault.name,
            canOpenObsidian=bool(app.row and str(app.obsidian_button.cget("state")) == "normal"),
            canCopyObsidian=app.reader is not None, hasApiKey=bool(app.notes_api_key),
        )

    def _folder(self, value, *, allow_all=False):
        if value is None and allow_all:
            return None
        if not isinstance(value, str) or value not in self.app.folder_options:
            raise ValueError("Choose a folder from the lecture library.")
        return value

    @staticmethod
    def _text(payload, key, default=""):
        value = payload.get(key, default)
        if not isinstance(value, str) or (value and not value.isprintable()):
            raise ValueError(f"Enter a valid {key}.")
        return value.strip()

    def dispatch(self, action, payload):
        if not isinstance(action, str) or not isinstance(payload, dict):
            raise ValueError("Invalid desktop action.")
        app = self.app
        if action == "select":
            identifier = payload.get("id")
            if not any(row.id == identifier for row in app.rows):
                raise ValueError("Choose a lecture from the library.")
            app.refresh(identifier)
            return
        if action == "filterFolder":
            app.folder_filter = self._folder(payload.get("folder"), allow_all=True)
            app.refresh()
            return
        if action == "newLecture" and payload:
            folder = self._folder(payload.get("folder", app.folder_filter or ""))
            lecture = folders.create_lecture(app.desktop.library, self._text(payload, "title"),
                                             self._text(payload, "course"), folder)
            app.finished("Lecture created", lecture.id)
            return
        if action == "newFolder" and payload:
            parent = self._folder(payload.get("folder", app.folder_filter or ""))
            app.folder_filter = folders.create_folder(app.desktop.library, self._text(payload, "name"), parent)
            app.finished("Folder created")
            return
        if action == "setupKey":
            key = self._text(payload, "key")
            if not key or any(ch.isspace() for ch in key):
                raise ValueError("Enter an API key without spaces or line breaks.")
            app.notes_api_key = key
            app.notice = "API key set for this session."
            app.controls()
            return
        if action == "checkMicrophone":
            if "mic" not in app.jobs:
                device = self._text(payload, "device", "default") or "default"
                self.mic_status = "Checking microphone…"
                def checked():
                    try:
                        return microphone_check(device)
                    except (OSError, RuntimeError, ValueError) as exc:
                        return str(exc)
                app.task("mic", self.mic_status, checked, lambda value: setattr(self, "mic_status", value))
            return
        if action == "record" and payload:
            if "capture" in app.jobs or any(r.status == "recording" for r in app.rows):
                raise ValueError("Finish the active recording before starting another.")
            folder = self._folder(payload.get("folder", app.folder_filter or ""))
            identifier = app.selected if can_attach_audio(app.row) else None
            title = self._text(payload, "title")
            if not identifier and not title:
                raise ValueError("Enter a lecture title.")
            app.capture_lecture(title, self._text(payload, "course"), folder, identifier=identifier,
                                device=self._text(payload, "device", "default") or "default")
            return
        general = {
            "sample": app.sample, "record": app.record, "import": app.import_file, "newLecture": app.new_lecture,
            "newFolder": app.new_folder, "queue": app.show_queue, "changes": app.show_course_changes,
            "setup": lambda: show_setup(app), "vault": app.choose_vault, "openVault": app.open_folder,
            "sync": app.sync_dialog, "cancelTranscription": app.cancel_transcription,
        }
        if action in general:
            if action == "sync" and app.jobs:
                raise ValueError("Finish the current operation before syncing.")
            if action == "cancelTranscription" and "id" in payload:
                if payload["id"] != app.progress_panel.identifier:
                    raise ValueError("The active transcription has changed.")
            general[action]()
            return
        if action == "mark":
            recording = next((r for r in app.rows if r.status == "recording"), None)
            if not recording:
                raise ValueError("Start recording before marking a moment.")
            app.mark_recording(recording.id)
            self._rows = None
            return
        row = app.row
        if not row:
            raise ValueError("Select a lecture first.")
        job = app.background.get(row.id, {})
        if action == "tab":
            tab = payload.get("tab")
            if not isinstance(tab, str) or tab not in app.tabs:
                raise ValueError("Choose an available lecture page.")
            app.open_tab(tab)
        elif action == "citation":
            segment = payload.get("segment")
            if not isinstance(segment, str) or not re.fullmatch(r"s[0-9]+", segment) or not app.tabs:
                raise ValueError("Choose a cited transcript passage.")
            app.jump_to(segment)
        elif action == "play" or action == "seek":
            if not app.player.duration:
                raise ValueError("This lecture has no playable recording.")
            if action == "play":
                app.toggle_play()
            else:
                seconds = payload.get("seconds")
                if type(seconds) not in (int, float) or not math.isfinite(seconds):
                    raise ValueError("Choose a playback time in seconds.")
                app.play_at(max(0, min(seconds, app.player.duration)))
        elif action == "moveLecture" and payload:
            folders.file_lecture(app.desktop.library.open(row.id), self._folder(payload.get("folder")))
            app.finished("Lecture moved", row.id)
        elif action == "recover" and row.status == "interrupted":
            app.stop_record(row.id)
        elif action == "retry" and job.get("status") in {"failed", "cancelled"}:
            app.start_transcription(row.id, job["diarize"])
        elif action == "transcribe" and row.status == "ready" and job.get("status") not in ACTIVE_JOBS:
            app.transcribe()
        elif action == "generate" and row.has_transcript and not row.has_deleted_transcript:
            app.generate(upgrade=app.tab == "Remarks" and row.has_notes and app.current_page is None)
        elif action == "deleteTranscript" and not row.has_deleted_transcript and job.get("status") not in ACTIVE_JOBS:
            if row.has_transcript or (app.tab == "Transcripts" and app.current_page is not None):
                app.delete_transcript()
        elif action == "restoreTranscript" and row.has_deleted_transcript:
            app.restore_transcript()
        elif action == "matches" and app.tab == "Remarks" and app.current_page and not row.has_deleted_transcript:
            show_matches(app)
        elif action == "speakers" and row.has_transcript and not row.has_deleted_transcript:
            show_speakers(app)
        elif action == "obsidian" and str(app.obsidian_button.cget("state")) == "normal":
            app.obsidian_button.invoke()
        elif action == "copyObsidian" and app.reader:
            app.copy_obsidian_link()
        elif action in ("course", "materials", "markers", "moveLecture"):
            {"course": app.assign_course, "materials": app.show_materials, "markers": app.show_markers,
             "moveLecture": app.move_lecture}[action]()
        else:
            raise ValueError("That action is unavailable for this lecture.")
