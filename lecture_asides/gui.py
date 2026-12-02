"""Native desktop window for Lecture Asides."""

import argparse
from datetime import date
from functools import partial
import os
from pathlib import Path
import queue
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from . import folders, jobs as transcriptions, obsidian
from .chooser import choose_path
from .demo import load_demo
from .desktop import Desktop
from .library import atomic_write
from .markdown import timestamp
from .player import Player
from .preferences import preference_file, preferred_vault
from .providers import PROGRESS_STAGES
from .reader import Reader
from .setup_ui import show_setup
from .theme import configure as configure_theme, mono_font, palette, reading_font, ui_font


TABS = {"Keynotes": "Keynotes", "Notes": "Full notes", "Remarks": "Remarks", "Transcripts": "Transcript"}
ACTIVE_JOBS = transcriptions.ACTIVE


def can_attach_audio(row):
    return row and row.status == "empty" and not (row.has_transcript or row.has_notes or row.has_deleted_transcript)


def button(parent, text, command, *, primary=False, flat=False):
    bg = palette.accent if primary else parent.cget("bg") if flat else palette.surface
    return tk.Button(parent, text=text, command=command, font=ui_font(10, bold=primary),
                     bg=bg, fg=palette.accentInk if primary else palette.ink, activebackground=palette.ink if primary else palette.soft,
                     activeforeground=palette.accentInk if primary else palette.on_selection, disabledforeground=palette.muted,
                     relief="flat", borderwidth=0, highlightthickness=1, highlightbackground=bg,
                     highlightcolor=palette.accent, cursor="hand2", padx=9, pady=5)


def label(parent, text, size=10, color=None, bold=False):
    return tk.Label(parent, text=text, bg=parent.cget("bg"), fg=color or palette.ink, anchor="w", justify="left",
                    font=ui_font(size, bold))


def page_title(parent, text):
    title = label(parent, text)
    title.configure(font=reading_font(24), padx=0)
    title.bind("<Configure>", lambda event: title.configure(wraplength=max(100, event.width - 4)))
    return title


class TranscriptionPanel(tk.Frame):
    def __init__(self, parent, cancel):
        super().__init__(parent, bg=palette.surface, padx=20, pady=10)
        self.columnconfigure(0, weight=1)
        self.heading = label(self, "", 11, bold=True)
        self.heading.grid(row=0, column=0, sticky="w")
        self.phase = label(self, "", 10, palette.accent)
        self.phase.grid(row=0, column=1, sticky="e")
        self.cancel_button = button(self, "Cancel transcription", cancel)
        self.cancel_button.grid(row=0, column=2, rowspan=2, padx=(14, 0))
        self.bar = ttk.Progressbar(self, maximum=100)
        self.bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 3))
        self.detail = label(self, "", 9, palette.muted)
        self.detail.grid(row=2, column=0, columnspan=2, sticky="w")
        self.identifier = None

    def display(self, job, title, duration, waiting):
        self.identifier = job["lecture_id"]
        self.heading.configure(text=title)
        state = job["status"]
        self.cancel_button.configure(state="disabled" if state == "cancelling" else "normal")
        percent = job.get("percent") if state == "running" else None
        phase = PROGRESS_STAGES.get(job.get("stage"), "Preparing transcription")
        if state == "queued":
            phase = "Queued"
        elif state == "cancelling":
            phase = "Stopping transcription…"
        self.phase.configure(text=phase if percent is None else f"{phase} · {percent:g}%")
        if percent is None and str(self.bar["mode"]) != "indeterminate":
            self.bar.configure(mode="indeterminate")
            self.bar.start(60)
        elif percent is not None:
            self.bar.stop()
            self.bar.configure(mode="determinate", value=percent)
        now = time.time()
        start = job.get("started_at") or job["queued_at"]
        parts = [f"{timestamp(max(0, now - start))} elapsed"]
        if duration:
            parts.append(f"{timestamp(duration)} recording")
        if waiting:
            parts.append(f"{waiting} waiting")
        if job.get("speech_ready") and job["diarize"]:
            parts.append("Speech transcript ready")
        age = now - job["updated_at"]
        if state == "running" and age >= 60:
            parts.append(f"Last engine update {timestamp(age)} ago")
        self.detail.configure(text="   ·   ".join(parts))

    def finish(self):
        self.bar.stop()
        self.bar.configure(mode="determinate", value=0)
        self.pack_forget()
        self.identifier = None


class App:
    def __init__(self, root, vault):
        self.root = root
        self.desktop = Desktop(vault)
        self.notes_api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        self.player = Player()
        self.rows = []
        self.folder_filter = None
        self.last_media_directory = None
        self.selected = None
        self.tab = "Keynotes"
        self.prefer_remarks = False
        self.focus_sequence = 0
        self.jobs = {}
        self.background = {}
        self.next_queue_poll = 0
        self.next_worker_check = 0
        self.queue_view = None
        self.closed = False
        self.events = queue.SimpleQueue()
        self.seeking = False
        self.notice = "Ready"
        configure_theme(root)
        root.title("Lecture Asides")
        root.geometry(f"{min(1020, root.winfo_screenwidth()-60)}x{min(670, root.winfo_screenheight()-90)}")
        root.minsize(690, 440)
        root.configure(bg=palette.paper)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._layout()
        self.refresh()
        self.attach_queue()
        self.timer = root.after(130, self.tick)

    def _layout(self):
        root = self.root
        footer = tk.Frame(root, bg=palette.paper, padx=12, pady=3)
        footer.pack(side="bottom", fill="x")
        self.status = label(footer, "", 9, palette.muted)
        self.status.pack(side="left", fill="x", expand=True)
        self.vault_name = label(footer, "", 9, palette.muted)
        self.vault_name.pack(side="right")
        tk.Frame(root, bg=palette.line, height=1).pack(side="bottom", fill="x")

        self.progress_panel = TranscriptionPanel(root, self.cancel_transcription)
        self.body = body = tk.Frame(root, bg=palette.paper)
        body.pack(fill="both", expand=True)
        self.sidebar = side = tk.Frame(body, bg=palette.rail, width=248)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(body, bg=palette.line, width=1).pack(side="left", fill="y")

        wordmark = label(side, "Lecture Asides")
        wordmark.configure(font=reading_font(18), padx=0)
        wordmark.pack(anchor="w", padx=16, pady=(17, 10))
        capture = tk.Frame(side, bg=palette.rail)
        capture.pack(fill="x", padx=12, pady=(0, 16))
        self.record_btn = button(capture, "Record lecture", self.record, primary=True)
        self.record_btn.pack(side="left")
        self.import_btn = button(capture, "Import file", self.import_file, flat=True)
        self.import_btn.pack(side="left", padx=(4, 0))
        tk.Frame(side, bg=palette.line, height=1).pack(fill="x")

        library_header = tk.Frame(side, bg=palette.rail)
        library_header.pack(fill="x", padx=8, pady=(12, 4))
        self.library_btn = button(library_header, "Library ▾", self.folder_menu, flat=True)
        self.library_btn.configure(font=ui_font(11, bold=True), padx=5)
        self.library_btn.pack(side="left")
        button(library_header, "New lecture…", self.new_lecture, flat=True).pack(side="right")
        self.folder_box = ttk.Combobox(side, state="readonly", width=16)
        self.folder_box.pack(fill="x", padx=12, pady=(0, 8))
        self.folder_box.bind("<<ComboboxSelected>>", self.filter_changed)

        tools = tk.Frame(side, bg=palette.rail, padx=8, pady=8)
        tools.pack(side="bottom", fill="x")
        button(tools, "Transcription queue", self.show_queue, flat=True).pack(anchor="w")
        button(tools, "Course changes", self.show_course_changes, flat=True).pack(anchor="w")
        tk.Frame(tools, bg=palette.line, height=1).pack(fill="x", padx=4, pady=6)
        self.vault_btn = button(tools, "Vault options ▾", self.vault_menu, flat=True)
        self.vault_btn.pack(side="left")
        button(tools, "Setup", lambda: show_setup(self), flat=True).pack(side="right")
        library_rows = tk.Frame(side, bg=palette.rail)
        library_rows.pack(padx=8, fill="both", expand=True)
        library_rows.rowconfigure(0, weight=1)
        library_rows.columnconfigure(0, weight=1)
        self.library_list = ttk.Treeview(library_rows, show="tree", selectmode="browse",
                                         style="Library.Treeview", height=2)
        self.library_list.column("#0", width=140, minwidth=1)
        self.library_list.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(library_rows, command=self.library_list.yview)
        scroll.grid(row=0, column=1, sticky="ns")

        def scroll_library(first, last):
            scroll.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scroll.grid_remove()
            else:
                scroll.grid()

        self.library_list.configure(yscrollcommand=scroll_library)
        self.library_list.bind("<<TreeviewSelect>>", self.on_select)

        self.main = tk.Frame(body, bg=palette.paper, padx=28, pady=16)
        self.main.pack(fill="both", expand=True)
        root.bind("<Configure>", self.resize)
        self.root.bind("<Control-o>", lambda e: self.import_file())
        self.root.bind("<Control-n>", lambda e: self.record())

    def resize(self, event):
        if event.widget == self.root:
            compact = event.width < 840
            self.sidebar.configure(width=208 if compact else 248)
            self.main.configure(padx=16 if compact else 28)

    def refresh(self, select=None):
        self.rows = self.desktop.list_lectures()
        try:
            paths, members = folders.catalog(self.desktop.library)
        except (OSError, ValueError) as exc:
            paths, members = [], {}
            self.notice = f"Lecture folders unavailable · {exc}"
        self.folder_members = members
        if self.folder_filter and self.folder_filter not in paths:
            self.folder_filter = None
        if select and self.folder_filter is not None and members.get(select, "") != self.folder_filter:
            self.folder_filter = members.get(select, "")
        self.folder_options = [None, "", *paths]
        self.folder_box.configure(values=["All lectures", "Unfiled lectures", *["Folder · " + p for p in paths]])
        self.folder_box.current(self.folder_options.index(self.folder_filter))
        self.visible_rows = [r for r in self.rows if self.folder_filter is None or members.get(r.id, "") == self.folder_filter]
        self.library_list.delete(*self.library_list.get_children())
        for row in self.visible_rows:
            prefix = "● " if row.status == "recording" else ""
            self.library_list.insert("", "end", iid=row.id, text=prefix + row.title)
        target = select or self.selected
        row = next((r for r in self.visible_rows if r.id == target), self.visible_rows[0] if self.visible_rows else None)
        if row:
            self.library_list.selection_set(row.id)
            self.library_list.focus(row.id)
            self.library_list.see(row.id)
        self.select(row)
        self.vault_name.configure(text=f"Vault · {self.desktop.library.vault.name}")

    def on_select(self, _event):
        selection = self.library_list.selection()
        if selection and selection[0] != self.selected:
            # A queued lecture may have finished since the list was last drawn.
            self.refresh(selection[0])

    def study_tab(self, identifier):
        if self.prefer_remarks and self.desktop.page_path(identifier, "Remarks").is_file():
            return "Remarks"
        return "Keynotes"

    def select(self, row):
        if row is None or self.selected != row.id:
            self.tab = self.study_tab(row.id) if row and row.has_notes else "Transcripts"
        self.selected = row.id if row else None
        self.row = row
        audio = self.desktop.library.open(row.id).media / "audio.mp3" if row else None
        try:
            self.player.load(audio if audio and audio.is_file() else None)
        except (OSError, RuntimeError, ValueError) as exc:
            self.notice = f"Audio preview unavailable · {exc}"
        for child in self.main.winfo_children():
            child.destroy()
        self.reader = None
        self.current_page = None
        self.focused_segment = None
        self.sample_btn = None
        self.play_btn = None
        self.transcript_action = None
        self.tabs = {}
        if not row:
            self._welcome()
        else:
            self._lecture(row)
        self.controls()

    def _welcome(self):
        first = self.folder_filter is None
        text = "Your first lecture" if first else "This folder is empty"
        page_title(self.main, text).pack(fill="x", pady=(24, 8))
        desc = label(self.main, "Create a lecture to keep its recording, slides, and notes together.", 12, palette.muted)
        desc.configure(wraplength=370)
        desc.pack(anchor="w", pady=(0, 16))
        button(self.main, "New lecture…", self.new_lecture, primary=True).pack(anchor="w")
        if first:
            tk.Frame(self.main, bg=palette.line, height=1).pack(fill="x", pady=(28, 14))
            label(self.main, "Pendulum lab · 31 seconds", 12, bold=True).pack(anchor="w")
            desc = label(self.main, "A student asks if the report is due Friday. Open Remarks to hear the instructor’s answer.", 11, palette.muted)
            desc.configure(wraplength=390)
            desc.pack(anchor="w", pady=(4, 8))
            self.sample_btn = button(self.main, "Open sample lecture", self.sample)
            self.sample_btn.pack(anchor="w")

    def _lecture(self, row):
        try:
            lecture_date = date.fromisoformat(row.date).strftime("%b %d, %Y").replace(" 0", " ")
        except ValueError:
            lecture_date = row.date
        meta = label(self.main, "   ·   ".join(filter(None, (row.course, lecture_date))), 10, palette.muted)
        meta.pack(fill="x", pady=(4, 0))
        meta.bind("<Configure>", lambda event: meta.configure(wraplength=max(100, event.width - 4)))
        page_title(self.main, row.title).pack(fill="x", pady=(1, 9))

        toolbar = tk.Frame(self.main, bg=palette.paper)
        toolbar.pack(fill="x", pady=(0, 8))
        actions = tk.Frame(toolbar, bg=palette.paper)
        actions.grid(row=0, column=0, sticky="w")
        toolbar.columnconfigure(0, weight=1)
        if not can_attach_audio(row):
            button(actions, "Materials…", self.show_materials).pack(side="left")
        if not row.course:
            button(actions, "Add course…", self.assign_course, flat=True).pack(side="left")
        if row.has_transcript and not row.has_deleted_transcript:
            from .speaker_ui import show_speakers
            button(actions, "Speaker names…", lambda: show_speakers(self), flat=True).pack(side="left")
        from .markers import list_markers
        if list_markers(self.desktop.library.open(row.id)) or row.status == "recording":
            button(actions, "Marked moments", self.show_markers, flat=True).pack(side="left")

        if can_attach_audio(row):
            from .materials import list_materials
            library = self.desktop.library
            items = list_materials(library.open(row.id))
            label(self.main, "Lecture materials", 13, bold=True).pack(anchor="w", pady=(12, 4))
            for item in items[:3]:
                label(self.main, f"{item.title} · {item.pages} pages", 11).pack(anchor="w")
            if len(items) > 3:
                label(self.main, f"{len(items) - 3} more in Materials", 10, palette.muted).pack(anchor="w")
            if not items:
                label(self.main, "Add a slide deck or a chapter to read alongside your notes.", 11, palette.muted).pack(anchor="w")
            button(self.main, "Review materials…" if items else "Add slides or textbook…",
                   self.show_materials, primary=True).pack(anchor="w", pady=8)
            path = items[0].pdf if len(items) == 1 else None
            if row.id in self.folder_members:
                path = library.vault / "Notes/Library" / self.folder_members[row.id] / f"{row.id}.md"
            self.obsidian_button = button(toolbar, "Open in Obsidian", lambda: self.open_obsidian_page(path), flat=True)
            self.obsidian_button.configure(state="normal" if path else "disabled")
            self._place_obsidian_action(toolbar, actions)
            return
        if self.player.duration:
            self._audio_bar()
        if row.status in ("recording", "interrupted"):
            phrase = "Recording from the microphone" if row.status == "recording" else "Interrupted recording"
            label(self.main, phrase, 12, palette.accent, True).pack(anchor="w", pady=8)
            if row.status == "interrupted":
                button(self.main, "Recover recording", lambda: self.stop_record(row.id)).pack(anchor="w")
            else:
                button(self.main, "Mark moment", lambda: self.mark_recording(row.id)).pack(anchor="w")
        self.obsidian_button = button(toolbar, "Open in Obsidian", self.obsidian, flat=True)
        self._place_obsidian_action(toolbar, actions)
        tabs = tk.Frame(self.main, bg=palette.paper)
        tabs.pack(fill="x")
        self.tab_lines = {}
        tab_keys = tuple(TABS)
        for index, (folder, name) in enumerate(TABS.items()):
            item = tk.Frame(tabs, bg=palette.paper)
            item.pack(side="left", padx=(0, 8))
            tab = button(item, name, lambda f=folder: self.open_tab(f), flat=True)
            tab.configure(padx=4)
            tab.bind("<Left>", lambda _, f=tab_keys[index - 1]: self.focus_tab(f))
            tab.bind("<Right>", lambda _, f=tab_keys[(index + 1) % len(tab_keys)]: self.focus_tab(f))
            tab.pack()
            self.tabs[folder] = tab
            line = tk.Frame(item, bg=palette.paper, height=2)
            line.pack(fill="x")
            self.tab_lines[folder] = line
        tk.Frame(self.main, bg=palette.line, height=1).pack(fill="x")
        self.content = tk.Frame(self.main, bg=palette.paper)
        self.content.pack(fill="both", expand=True)
        self.open_tab(self.tab)

    def _place_obsidian_action(self, toolbar, actions):
        control = self.obsidian_button
        control.grid(row=0, column=1, sticky="e")

        def fit(event):
            if event.width < actions.winfo_reqwidth() + control.winfo_reqwidth():
                control.grid_configure(row=1, column=0, columnspan=2, sticky="w")
            else:
                control.grid_configure(row=0, column=1, columnspan=1, sticky="e")

        toolbar.bind("<Configure>", fit)

    def _audio_bar(self):
        bar = tk.Frame(self.main, bg=palette.rail, padx=8, pady=3)
        bar.pack(side="bottom", fill="x", pady=(8, 0))
        self.play_btn = button(bar, "▶  Play", self.toggle_play, flat=True)
        self.play_btn.configure(width=7, anchor="w")
        self.play_btn.pack(side="left")
        self.position = tk.DoubleVar(value=self.player.position)
        self.slider = ttk.Scale(bar, from_=0, to=self.player.duration, variable=self.position)
        self.slider.pack(side="left", fill="x", expand=True, padx=10)
        self.slider.bind("<ButtonPress-1>", lambda _e: setattr(self, "seeking", True))
        self.slider.bind("<ButtonRelease-1>", self.release_seek)
        self.slider.bind("<KeyRelease>", self.release_seek)
        self.counter = label(bar, "", 9, palette.muted)
        self.counter.configure(font=mono_font(9))
        self.counter.pack(side="right")
        self.update_player()

    def focus_tab(self, folder):
        self.tabs[folder].focus_set()
        self.open_tab(folder)
        return "break"

    def open_tab(self, folder):
        self.tab = folder
        self.focused_segment = None
        for key, tab in self.tabs.items():
            tab.configure(fg=palette.ink if key == folder else palette.muted)
            self.tab_lines[key].configure(bg=palette.accent if key == folder else palette.paper)
        for child in self.content.winfo_children():
            child.destroy()
        self.reader = None
        self.transcript_action = None
        job = self.background.get(self.selected, {})
        pending = job.get("status") in ACTIVE_JOBS
        page = self.desktop.read_page(self.selected, folder)
        in_trash = self.row.has_deleted_transcript
        can_open = page is not None and not (folder == "Transcripts" and in_trash)
        self.current_page = page if can_open else None
        self.obsidian_button.configure(state="normal" if can_open else "disabled")
        if folder == "Transcripts" and not in_trash and (page is not None or self.row.has_transcript):
            self.transcript_action = button(self.content, "Delete transcript…", self.delete_transcript, flat=True)
            self.transcript_action.pack(side="bottom", anchor="e", pady=(3, 0))
            self.transcript_action.configure(state="disabled" if "work" in self.jobs or pending else "normal")
        if in_trash and (folder == "Transcripts" or page is None):
            prompt = label(self.content, "This transcript is in the local trash. Restore it to follow citations again.", 12, palette.muted)
            prompt.configure(wraplength=390)
            prompt.pack(anchor="w", pady=(22, 10))
            self.transcript_action = button(self.content, "Restore transcript", self.restore_transcript, primary=True)
            self.transcript_action.pack(anchor="w")
            self.transcript_action.configure(state="disabled" if "work" in self.jobs else "normal")
            return
        if folder == "Transcripts" and job.get("status") in ("failed", "cancelled") and not in_trash:
            retry = "Retry speaker labels" if job.get("speech_ready") and job["diarize"] else "Retry transcription"
            button(self.content, retry, lambda: self.start_transcription(self.selected, job["diarize"])).pack(anchor="w")
            if job.get("error"):
                message = label(self.content, job["error"], 10, palette.muted)
                message.configure(wraplength=420)
                message.pack(anchor="w", pady=(2, 5))
        if page is not None:
            if folder == "Remarks" and not in_trash:
                from .material_matches import show_matches
                button(self.content, "Find related material…", lambda: show_matches(self),
                       flat=True).pack(side="bottom", anchor="e")
            self.reader = Reader(self.content, play_at=self.play_at, jump_to=self.jump_to)
            self.reader.pack(fill="both", expand=True)
            self.reader.show(page)
            return
        if pending:
            label(self.content, "This lecture is in the transcription queue.", 11, palette.muted).pack(anchor="w", pady=16)
            return
        if folder == "Transcripts" and job.get("status") in ("failed", "cancelled"):
            return
        state = self.row.status
        if folder == "Remarks" and self.row.has_notes and self.row.has_transcript:
            label(self.content, "Generate a summary and cited remarks for this older lecture.", 11, palette.muted).pack(anchor="w", pady=12)
            button(self.content, "Generate remarks…", lambda: self.generate(upgrade=True), primary=True).pack(anchor="w")
            return
        if state in ("recording", "interrupted", "busy"):
            text = "Finish the recording to prepare a transcript."
        elif not self.row.has_transcript:
            text = "Transcribe the recording on this computer to see who said what."
        else:
            text = "Generate full notes, summary keynotes, and cited remarks from this transcript."
        prompt = label(self.content, text, 12, palette.muted)
        prompt.configure(wraplength=400)
        prompt.pack(anchor="w", pady=(26, 12))
        if state == "ready":
            if self.row.has_transcript:
                button(self.content, "Generate notes…", self.generate, primary=True).pack(anchor="w")
            else:
                button(self.content, "Transcribe…", self.transcribe, primary=True).pack(anchor="w")

    def jump_to(self, segment):
        self.open_tab("Transcripts")
        if self.reader and self.reader.focus_segment(segment):
            self.focus_sequence += 1
            self.focused_segment = {"id": segment, "nonce": self.focus_sequence}

    def release_seek(self, _event):
        self.seeking = False
        self.play_at(self.position.get())

    def toggle_play(self):
        if self.player.playing:
            self.player.pause()
        else:
            self.play_at(None)
        self.update_player()

    def play_at(self, seconds):
        try:
            self.player.play(seconds)
            self.update_player()
        except (OSError, RuntimeError, ValueError) as exc:
            messagebox.showerror("Audio playback", str(exc), parent=self.root)

    def update_player(self):
        if self.play_btn:
            self.play_btn.configure(text="Ⅱ  Pause" if self.player.playing else "▶  Play")
            if not self.seeking:
                self.position.set(self.player.position)
            self.counter.configure(text=f"{timestamp(self.position.get())} / {timestamp(self.player.duration)}")

    def controls(self):
        recording = next((r for r in self.rows if r.status == "recording"), None)
        empty = can_attach_audio(self.row)
        self.record_btn.configure(text="Stop recording" if recording else ("Record here…" if empty else "Record lecture"),
                                  state="disabled" if "capture" in self.jobs else "normal")
        self.import_btn.configure(text="Import audio…" if empty else "Import file",
                                  state="disabled" if "work" in self.jobs else "normal")
        if self.sample_btn is not None:
            self.sample_btn.configure(state="disabled" if "work" in self.jobs else "normal")
        if self.transcript_action is not None:
            busy = self.background.get(self.selected, {}).get("status") in ACTIVE_JOBS
            self.transcript_action.configure(state="disabled" if busy or "work" in self.jobs else "normal")
        self.status.configure(text=next(reversed(self.jobs.values())) if self.jobs else self.notice)

    def task(self, slot, message, work, done):
        if slot in self.jobs:
            return
        self.jobs[slot] = message
        self.controls()

        def worker():
            try:
                value = work()
            except Exception as exc:
                self.events.put(partial(self.task_finished, slot, done, None, exc))
            else:
                self.events.put(partial(self.task_finished, slot, done, value, None))

        threading.Thread(target=worker, daemon=True).start()

    def task_finished(self, slot, done, value, error):
        self.jobs.pop(slot, None)
        if error is not None:
            self.notice = "Action needs attention"
            self.refresh()
            messagebox.showerror("Lecture Asides", str(error), parent=self.root)
        else:
            done(value)
        self.controls()

    def tick(self):
        try:
            while not self.events.empty():
                self.events.get_nowait()()
                if self.closed:
                    return
            self.poll_queue()
            self.update_player()
        finally:
            if not self.closed:
                self.timer = self.root.after(160, self.tick)

    def finished(self, text, identifier=None):
        self.notice = text
        self.refresh(identifier)

    def sample(self):
        self.task("work", "Opening sample…", lambda: load_demo(self.desktop.library).id,
                  lambda key: self.finished("Sample ready", key))

    def filter_changed(self, _event=None):
        self.folder_filter = self.folder_options[self.folder_box.current()]
        self.refresh()

    def folder_menu(self):
        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label="New folder…", command=self.new_folder)
        menu.add_command(label="Move lecture to folder…", command=self.move_lecture,
                         state="normal" if self.selected else "disabled")
        menu.add_separator()
        menu.add_command(label="Open sample lecture", command=self.sample,
                         state="disabled" if "work" in self.jobs else "normal")
        menu.tk_popup(self.library_btn.winfo_rootx(), self.library_btn.winfo_rooty() + self.library_btn.winfo_height())

    def new_folder(self):
        parent = self.folder_filter or ""
        name = simpledialog.askstring("New folder", f"Folder name inside {parent or 'Library'}", parent=self.root)
        if name is not None:
            try:
                self.folder_filter = folders.create_folder(self.desktop.library, name, parent)
            except (ValueError, OSError) as exc:
                messagebox.showerror("New folder", str(exc), parent=self.root)
                return
            self.finished("Folder created")

    def folder_field(self, frame, current):
        paths, _ = folders.catalog(self.desktop.library)
        label(frame, "Folder", 10, palette.muted).pack(anchor="w", pady=(5, 3))
        options = ["", *paths]
        box = ttk.Combobox(frame, values=["Unfiled lectures", *["Folder · " + p for p in paths]], state="readonly")
        box.pack(fill="x", ipady=3)
        box.current(options.index(current or "") if current in options else 0)
        return lambda: options[box.current()]

    def new_lecture(self):
        win, frame = self.dialog("New lecture")
        title = self.field(frame, "Lecture title")
        course = self.field(frame, "Course (optional)")
        folder = self.folder_field(frame, self.folder_filter)
        title.focus_set()

        def submit(_event=None):
            try:
                lecture = folders.create_lecture(self.desktop.library, title.get(), course.get(), folder())
            except (ValueError, OSError) as exc:
                messagebox.showerror("New lecture", str(exc), parent=win)
                return
            win.destroy()
            self.finished("Lecture created", lecture.id)

        button(frame, "Create lecture", submit, primary=True).pack(anchor="e", pady=(12, 0))
        win.bind("<Return>", submit)

    def move_lecture(self):
        lecture = self.desktop.library.open(self.selected)
        win, frame = self.dialog("Move lecture")
        _, members = folders.catalog(self.desktop.library)
        folder = self.folder_field(frame, members.get(lecture.id, ""))

        def submit():
            try:
                folders.file_lecture(lecture, folder())
            except (ValueError, OSError) as exc:
                messagebox.showerror("Move lecture", str(exc), parent=win)
                return
            win.destroy()
            self.finished("Lecture moved", lecture.id)

        button(frame, "Move lecture", submit, primary=True).pack(anchor="e", pady=(12, 0))

    def show_materials(self):
        from .materials_ui import show_materials
        show_materials(self)

    def attach_recording(self):
        identifier = self.selected
        parent_xid = int(str(self.root.wm_frame()), 0)

        def attach(path):
            if path is not None:
                self.last_media_directory = path.parent
                self.task("work", "Importing recording…", lambda: self.desktop.attach_audio(identifier, path),
                          lambda key: self.finished("Recording attached", key))

        self.task("work", "Choosing a recording…",
                  lambda: choose_path(initial_directory=self.last_media_directory, parent_xid=parent_xid), attach)

    def record_here(self):
        self.capture_dialog(identifier=self.selected)

    def import_file(self):
        if "work" in self.jobs:
            return
        if can_attach_audio(self.row):
            self.attach_recording()
            return
        parent_xid = int(str(self.root.wm_frame()), 0)

        def selected(path):
            if path is not None:
                self.last_media_directory = path.parent
                self.capture_dialog(path)

        self.task("work", "Choosing a lecture file…",
                  lambda: choose_path(initial_directory=self.last_media_directory, parent_xid=parent_xid), selected)

    def record(self):
        if "capture" in self.jobs:
            return
        active = next((r for r in self.rows if r.status == "recording"), None)
        if active:
            self.stop_record(active.id)
        elif can_attach_audio(self.row):
            self.record_here()
        else:
            self.capture_dialog()

    def stop_record(self, identifier):
        self.task("capture", "Saving recording…", lambda: self.desktop.stop_recording(identifier),
                  lambda _: self.finished("Recording saved", identifier))

    def mark_recording(self, identifier):
        from .markers import add_marker
        try:
            mark = add_marker(self.desktop.library, identifier)
        except (ValueError, RuntimeError, OSError) as exc:
            self.notice = str(exc)
        else:
            self.notice = f"Marked moment {mark['number']} at {timestamp(mark['seconds'])}"
        self.controls()

    def show_markers(self):
        from .marker_review import show_marked_moments
        if self.selected:
            show_marked_moments(self, self.desktop.library.open(self.selected))

    def assign_course(self):
        if not self.selected or self.row.course:
            return
        lecture = self.desktop.library.open(self.selected)
        name = simpledialog.askstring("Add course", f"Course for {self.row.title}", parent=self.root)
        if not name or not name.strip():
            return
        from .courses import assign_course
        try:
            assign_course(lecture, name)
        except (OSError, ValueError, RuntimeError) as exc:
            self.refresh(lecture.id)
            messagebox.showerror("Add course", str(exc), parent=self.root)
            return
        self.finished("Course added", lecture.id)

    def show_course_changes(self):
        from .course_ui import show_changes
        show_changes(self)

    def dialog(self, title):
        win = tk.Toplevel(self.root, bg=palette.rail)
        win.title(title)
        win.transient(self.root)
        win.columnconfigure(0, weight=1)
        frame = tk.Frame(win, bg=palette.rail, padx=22, pady=18)
        frame.grid(sticky="nsew")
        label(frame, title, 16, bold=True).pack(fill="x", pady=(0, 10))
        win.bind("<Escape>", lambda _e: win.destroy())
        win.grab_set()
        return win, frame

    def field(self, parent, name, initial=""):
        label(parent, name, 10, palette.muted).pack(anchor="w", pady=(5, 3))
        field = tk.Entry(parent, width=38, bg=palette.paper, fg=palette.ink, insertbackground=palette.accent,
                         highlightthickness=1, highlightcolor=palette.accent, highlightbackground=palette.line, relief="flat")
        field.insert(0, initial)
        field.pack(fill="x", ipady=6)
        return field

    def capture_dialog(self, source=None, identifier=None):
        win, frame = self.dialog("Import lecture" if source else "Record lecture")
        destination = self.folder_filter
        if identifier:
            label(frame, self.desktop.library.open(identifier).metadata["title"], 12, bold=True).pack(anchor="w")
        else:
            title = self.field(frame, "Lecture title", source.stem if source else f"Lecture · {date.today().isoformat()}")
            title.focus_set()
            title.selection_range(0, "end")
            course = self.field(frame, "Course (optional)")
            if destination:
                label(frame, "Folder · " + destination, 10, palette.muted).pack(anchor="w", pady=5)
        if not source:
            label(frame, "Recording continues if you close this window.", 9, palette.muted).pack(anchor="w", pady=(8, 0))
            level = label(frame, "", 9, palette.muted)
            level.pack(anchor="w")
            def check_mic():
                from .markers import microphone_check
                level.configure(text="Listening for two seconds…")
                self.task("mic", "Checking microphone…", microphone_check,
                          lambda result: level.configure(text=result) if level.winfo_exists() else None)
            button(frame, "Check microphone", check_mic, flat=True).pack(anchor="w")

        def submit(_event=None):
            name = title.get().strip() if not identifier else ""
            if not name and not identifier:
                title.focus_set()
                return
            subject = course.get().strip() if not identifier else ""
            win.destroy()
            self.capture_lecture(name, subject, destination, source=source, identifier=identifier)

        button(frame, "Import file" if source else "Start recording", submit, primary=True).pack(anchor="e", pady=(16, 0))
        win.bind("<Return>", submit)

    def capture_lecture(self, title, course, folder, *, source=None, identifier=None, device="default"):
        desktop = self.desktop
        if identifier:
            self.task("capture", "Starting microphone…", lambda: desktop.attach_audio(identifier, device=device),
                      lambda key: self.finished("Recording · use Stop recording when finished", key))
            return

        def saved(key, notice):
            try:
                folders.file_lecture(desktop.library.open(key), folder or "")
            except (OSError, ValueError) as exc:
                notice += f" · Could not update the folder index: {exc}"
            self.finished(notice, key)

        if source:
            self.task("work", "Importing audio…", lambda: desktop.import_file(source, title, course),
                      lambda key: saved(key, "Audio imported"))
        else:
            self.task("capture", "Starting microphone…", lambda: desktop.start_recording(title, course, device),
                      lambda key: saved(key, "Recording · use Stop recording when finished"))

    def transcribe(self):
        if "work" in self.jobs:
            return
        if not shutil.which("whisperx"):
            show_setup(self)
            return
        identifier = self.selected
        win, frame = self.dialog("Transcribe on this computer")
        voices = tk.BooleanVar(value=True)
        tk.Checkbutton(frame, text="Distinguish speakers (requires Community-1 access)", variable=voices,
                       bg=palette.rail, fg=palette.ink, selectcolor=palette.paper, activebackground=palette.rail, activeforeground=palette.ink).pack(anchor="w")
        label(frame, "For a faster transcript, clear this to skip word alignment and speaker identification.",
              9, palette.muted).pack(anchor="w", pady=(2, 0))

        def submit():
            use_voices = voices.get()
            win.destroy()
            self.start_transcription(identifier, use_voices)

        label(frame, "The queue keeps working when you close the window.", 9, palette.muted).pack(anchor="w")
        button(frame, "Queue transcription", submit, primary=True).pack(anchor="e", pady=(12, 0))

    def start_transcription(self, identifier, use_voices):
        try:
            transcriptions.enqueue(self.desktop.library, identifier, diarize=use_voices)
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
            messagebox.showerror("Queue transcription", str(exc), parent=self.root)
            return
        self.notice = "Transcription queued · you can close this window"
        self.poll_queue(force=True)

    def cancel_transcription(self, identifier=None):
        identifier = identifier or self.progress_panel.identifier
        if identifier:
            try:
                transcriptions.cancel(self.desktop.library, identifier)
            except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
                messagebox.showerror("Cancel transcription", str(exc), parent=self.root)
            self.poll_queue(force=True)

    def attach_queue(self):
        self.background = {}
        try:
            transcriptions.resume(self.desktop.library)
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            self.notice = f"Transcription queue: {exc}"
        self.poll_queue(force=True)

    def poll_queue(self, *, force=False):
        now = time.monotonic()
        if not force and now < self.next_queue_poll:
            return
        self.next_queue_poll = now + 0.8
        previous = self.background
        try:
            records = transcriptions.list_jobs(self.desktop.library)
            if now >= self.next_worker_check and any(row["status"] in ACTIVE_JOBS for row in records):
                self.next_worker_check = now + 12
                transcriptions.resume(self.desktop.library)
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
            self.notice = f"Transcription queue: {exc}"
            self.controls()
            return
        self.background = {item["lecture_id"]: item for item in records}
        for identifier, job in self.background.items():
            if previous.get(identifier, {}).get("status") in ACTIVE_JOBS and job["status"] not in ACTIVE_JOBS:
                self.notice = {"completed": "Transcript ready", "failed": "Transcription needs attention · see queue",
                               "cancelled": "Transcription cancelled · recording saved"}.get(job["status"], job["status"])
                if job["status"] == "completed" and job.get("started_at") and job.get("finished_at"):
                    self.notice += f" · {timestamp(max(0, job['finished_at'] - job['started_at']))} elapsed"
        before = previous.get(self.selected, {})
        after = self.background.get(self.selected, {})
        if any(before.get(key) != after.get(key) for key in ("status", "speech_ready")):
            self.refresh()
        pending = [item for item in records if item["status"] in ACTIVE_JOBS]
        if pending:
            active = next((item for item in pending if item["status"] != "queued"), None)
            active = active or min(pending, key=lambda item: item["queued_at"])
            identifier = active["lecture_id"]
            title = next((row.title for row in self.rows if row.id == identifier), identifier)
            duration = self.player.duration if identifier == self.selected else None
            self.progress_panel.display(active, title, duration, len(pending) - 1)
            if not self.progress_panel.winfo_manager():
                self.progress_panel.pack(fill="x", before=self.body)
        elif self.progress_panel.identifier:
            self.progress_panel.finish()
        if self.queue_view is not None and self.queue_view.winfo_exists():
            self.queue_view.update_jobs(records, self.rows)
        self.controls()

    def show_queue(self):
        from .queue_ui import QueueWindow
        if self.queue_view is None or not self.queue_view.winfo_exists():
            self.queue_view = QueueWindow(self)
        else:
            self.queue_view.lift()
        self.poll_queue(force=True)

    def generate(self, *, upgrade=False):
        if "work" in self.jobs:
            return
        identifier = self.selected
        api_key = self.notes_api_key
        if not api_key:
            show_setup(self)
            return
        if messagebox.askokcancel("Generate notes with OpenAI",
                                  "Send this transcript to the OpenAI API for full notes, a summary, and cited remarks? API usage is billed to your account.",
                                  parent=self.root):
            options = {"upgrade": True} if upgrade else {}
            self.task("work", "Generating notes…", lambda: self.desktop.notes(identifier, api_key=api_key, **options),
                      lambda _: self.after_notes(identifier))

    def after_notes(self, identifier):
        self.tab = self.study_tab(identifier)
        self.finished("Notes ready", identifier)

    def delete_transcript(self):
        if "work" in self.jobs or self.row is None:
            return
        row = self.row
        if messagebox.askyesno(
            "Delete transcript?", f'Move the transcript for “{row.title}” to the local trash?\n\n'
            "You can restore it here. Your recording and notes stay available. "
            "Links to transcript passages will work again after you restore it.",
            parent=self.root, default="no",
        ):
            self.task("work", "Moving transcript to trash…", lambda: self.desktop.delete_transcript(row.id),
                      lambda _: self.finished("Transcript moved to trash", row.id))

    def restore_transcript(self):
        if "work" in self.jobs or self.row is None:
            return
        identifier = self.selected
        self.task("work", "Restoring transcript…", lambda: self.desktop.restore_transcript(identifier),
                  lambda _: self.transcript_restored(identifier))

    def transcript_restored(self, identifier):
        self.tab = "Transcripts"
        self.finished("Transcript restored", identifier)

    def vault_menu(self):
        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label="Open vault folder", command=self.open_folder)
        page_state = "normal" if self.reader is not None else "disabled"
        menu.add_command(label="Open lecture in Obsidian", command=self.obsidian,
                         state=page_state)
        menu.add_command(label="Copy Obsidian link", command=self.copy_obsidian_link, state=page_state)
        menu.add_command(label="Choose Obsidian vault…", command=self.choose_vault, state="disabled" if self.jobs else "normal")
        menu.add_separator()
        menu.add_command(label="Git sync…", command=self.sync_dialog, state="disabled" if self.jobs else "normal")
        menu.tk_popup(self.vault_btn.winfo_rootx(), self.vault_btn.winfo_rooty())

    def open_folder(self):
        self.desktop.library.initialize()
        subprocess.Popen(["xdg-open", str(self.desktop.library.vault)], start_new_session=True)

    def obsidian(self):
        try:
            path = self.desktop.page_path(self.selected, self.tab)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Open in Obsidian", str(exc), parent=self.root)
            return
        self.open_obsidian_page(path)

    def open_obsidian_page(self, path):
        vault = self.desktop.library.vault
        try:
            uri = obsidian.page_uri(vault, path)
            registered = obsidian.registered_vault(path.parent)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Open in Obsidian", str(exc), parent=self.root)
            return
        if registered is not None:
            self.launch_obsidian(uri)
            return

        win, frame = self.dialog("Connect this folder to Obsidian")
        help_text = label(frame, "In Obsidian’s vault manager, choose Open folder as vault and select the folder below. "
                                "Then return here and choose Open note.", 11)
        help_text.configure(wraplength=420)
        help_text.pack(fill="x")
        folder = self.field(frame, "Lecture folder", str(vault))
        folder.configure(state="readonly", readonlybackground=palette.paper)
        actions = tk.Frame(frame, bg=palette.rail)
        actions.pack(anchor="w", pady=(12, 0))

        def copy_folder():
            self.root.clipboard_clear()
            self.root.clipboard_append(str(vault))

        def open_note():
            win.destroy()
            self.launch_obsidian(uri)

        button(actions, "Copy folder path", copy_folder).pack(side="left")
        button(actions, "Open vault manager", lambda: self.launch_obsidian("obsidian://choose-vault"),
               primary=True).pack(side="left", padx=6)
        button(actions, "Open note", open_note).pack(side="left")

    def launch_obsidian(self, uri):
        try:
            opener = obsidian.launch(uri)
        except (OSError, RuntimeError) as exc:
            messagebox.showerror("Open in Obsidian", str(exc), parent=self.root)
            return

        def check_launch():
            if opener.wait():
                message = "The desktop could not open the Obsidian link. Check that Obsidian is installed with its obsidian:// link handler."
                self.events.put(partial(messagebox.showerror, "Open in Obsidian", message, parent=self.root))

        threading.Thread(target=check_launch, daemon=True).start()

    def copy_obsidian_link(self):
        try:
            path = self.desktop.page_path(self.selected, self.tab)
            vault = obsidian.registered_vault(path.parent) or self.desktop.library.vault
            uri = obsidian.page_uri(vault, path, portable=True)
            self.root.clipboard_clear()
            self.root.clipboard_append(uri)
        except (OSError, ValueError, tk.TclError) as exc:
            messagebox.showerror("Copy Obsidian link", str(exc), parent=self.root)
            return
        self.notice = f"Copied Obsidian link to {TABS[self.tab].lower()}"
        self.controls()

    def choose_vault(self):
        if self.jobs:
            return
        if any(r.status == "recording" for r in self.rows):
            messagebox.showinfo("Recording in progress", "Stop the recording before switching vaults.", parent=self.root)
            return
        parent_xid = int(str(self.root.wm_frame()), 0)
        initial = self.desktop.library.vault

        def selected(path):
            if path is None:
                return
            if self.jobs or any(r.status == "recording" for r in self.rows):
                self.notice = "Finish the current operation before switching vaults."
                return
            desktop = Desktop(path)
            desktop.list_lectures()
            prefs = preference_file()
            prefs.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(prefs, os.fsencode(path))
            course_review = self.root.children.get("course_review")
            if course_review is not None:
                course_review.destroy()
            for child in self.root.winfo_children():
                if child.winfo_name().startswith("materials_"):
                    child.destroy()
            self.desktop = desktop
            self.selected = None
            self.folder_filter = None
            self.background = {}
            self.finished("Vault opened")
            self.attach_queue()

        self.task("work", "Choosing an Obsidian vault…",
                  lambda: choose_path(directory=True, initial_directory=initial, parent_xid=parent_xid), selected)

    def sync_dialog(self):
        win, frame = self.dialog("Sync reviewed notes")
        label(frame, "Use a dedicated private notes repository.", 10, palette.muted).pack(anchor="w")
        url = self.field(frame, "Remote URL (for first-time connection)")
        transcripts = tk.BooleanVar(value=False)
        tk.Checkbutton(frame, text="Include full transcript Markdown", variable=transcripts, bg=palette.rail,
                       fg=palette.ink, activebackground=palette.rail, activeforeground=palette.ink, selectcolor=palette.paper).pack(anchor="w", pady=8)

        def submit():
            remote, include = url.get().strip(), transcripts.get()
            win.destroy()

            def sync():
                if remote:
                    self.desktop.init_sync(remote)
                return self.desktop.sync(include)

            self.task("work", "Syncing vault notes…", sync, lambda _: self.finished("Vault sync complete"))

        button(frame, "Sync notes now", submit, primary=True).pack(anchor="e")

    def close(self):
        if self.closed:
            return
        if self.jobs:
            messagebox.showinfo("Work in progress", "Let the current operation finish before closing the window.", parent=self.root)
            return
        self.destroy()

    def destroy(self):
        self.closed = True
        self.root.after_cancel(self.timer)
        self.progress_panel.finish()
        self.player.close()
        self.root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Open the Lecture Asides desktop app.")
    parser.add_argument("--vault", type=Path, help="open a specific local vault")
    parser.add_argument("--sample", action="store_true", help="open the bundled demonstration lecture")
    args = parser.parse_args(argv)
    try:
        root = tk.Tk(className="LectureAsides")
    except tk.TclError as exc:
        print(f"Lecture Asides needs a graphical session: {exc}", file=sys.stderr)
        return 1
    root.report_callback_exception = lambda typ, exc, tb: messagebox.showerror("Lecture Asides", str(exc), parent=root)
    app = App(root, args.vault or preferred_vault())
    from .classic_theme import watch
    stop_theme = watch(root)
    if args.sample:
        root.after_idle(app.sample)
    try:
        root.mainloop()
    finally:
        stop_theme()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
