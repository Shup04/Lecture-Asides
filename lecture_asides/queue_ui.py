"""Review transcription jobs without owning their workers."""

import tkinter as tk
from tkinter import ttk

from .theme import palette
from .gui import ACTIVE_JOBS, button, label
from .providers import PROGRESS_STAGES


class QueueWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root, bg=palette.paper, padx=16, pady=12)
        self.app = app
        self.records = {}
        self.title("Transcription queue")
        self.transient(app.root)
        self.geometry("640x350")
        self.minsize(440, 260)
        self.bind("<Escape>", lambda _: self.destroy())
        label(self, "Transcription queue", 16, bold=True).pack(anchor="w", pady=(0, 8))
        body = tk.Frame(self, bg=palette.paper)
        body.pack(fill="both", expand=True)
        self.table = ttk.Treeview(body, columns=("status",), selectmode="browse")
        self.table.heading("#0", text="Lecture", anchor="w")
        self.table.heading("status", text="Status", anchor="w")
        self.table.column("#0", width=245, minwidth=110)
        self.table.column("status", width=210, minwidth=100)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda _: self.controls())
        self.table.bind("<Double-Button-1>", lambda _: self.open_selected())
        self.detail = label(self, "", 10, palette.muted)
        self.detail.configure(wraplength=570)
        self.detail.pack(fill="x", pady=8)
        actions = tk.Frame(self, bg=palette.paper)
        actions.pack(fill="x")
        self.open_btn = button(actions, "Open lecture", self.open_selected)
        self.open_btn.pack(side="left")
        self.retry_btn = button(actions, "Retry transcription", self.retry)
        self.retry_btn.pack(side="left", padx=4)
        self.cancel_btn = button(actions, "Cancel job", self.cancel)
        self.cancel_btn.pack(side="left")
        self.controls()

    def update_jobs(self, jobs, rows):
        titles = {row.id: row.title for row in rows}
        self.records = {job["lecture_id"]: job for job in jobs}
        for identifier in self.table.get_children():
            if identifier not in self.records:
                self.table.delete(identifier)
        for index, job in enumerate(sorted(jobs, key=lambda item: item["queued_at"], reverse=True)):
            identifier = job["lecture_id"]
            state = job["status"].capitalize()
            if job["status"] == "running":
                state = PROGRESS_STAGES.get(job["stage"], state)
                if job.get("percent") is not None:
                    state += f" · {job['percent']:g}%"
            if self.table.exists(identifier):
                self.table.item(identifier, text=titles.get(identifier, identifier), values=(state,))
                if self.table.index(identifier) != index:
                    self.table.move(identifier, "", index)
            else:
                self.table.insert("", index, iid=identifier, text=titles.get(identifier, identifier), values=(state,))
        if jobs and not self.table.selection():
            active = next((job for job in jobs if job["status"] in ACTIVE_JOBS), None)
            self.table.selection_set(active["lecture_id"] if active else self.table.get_children()[0])
        self.controls()

    def selected(self):
        selection = self.table.selection()
        return self.records.get(selection[0]) if selection else None

    def controls(self):
        job = self.selected() or {}
        state = job.get("status")
        self.open_btn.configure(state="normal" if job else "disabled")
        self.cancel_btn.configure(state="normal" if state in ("queued", "running") else "disabled")
        retry_speakers = job.get("speech_ready") and job.get("diarize")
        can_label = state == "completed" and job.get("speech_ready") and not job.get("diarize")
        retry_label = "Retry speaker labels" if retry_speakers else "Retry transcription"
        self.retry_btn.configure(text="Add speaker labels" if can_label else retry_label,
                                 state="normal" if can_label or state in ("failed", "cancelled") else "disabled")
        detail = job.get("error") or ("Speech transcript ready." if job.get("speech_ready") else "")
        if not job:
            detail = "Choose Transcribe on a lecture to add it to the queue."
        self.detail.configure(text=detail, fg=palette.accent if state == "failed" else palette.muted)

    def open_selected(self):
        if job := self.selected():
            self.app.refresh(job["lecture_id"])
            self.app.open_tab("Transcripts")
            self.destroy()

    def retry(self):
        if job := self.selected():
            self.app.start_transcription(job["lecture_id"], job["status"] == "completed" or job["diarize"])

    def cancel(self):
        if job := self.selected():
            self.app.cancel_transcription(job["lecture_id"])
