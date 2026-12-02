"""Replay recording bookmarks and show their context in the transcript."""

from tkinter import ttk

from .theme import palette
from .gui import button, label
from .library import get_json
from .markdown import timestamp
from .markers import list_markers


def segment_at(segments, seconds):
    return min(segments, key=lambda part: max(part["start"] - seconds, seconds - part["end"], 0),
               default=None)


def show_marked_moments(app, lecture):
    marks = list_markers(lecture)
    path = lecture.state / "transcript.json"
    segments = get_json(path) if path.is_file() and not path.is_symlink() and not lecture.has_deleted_transcript else []
    window, frame = app.dialog("Marked moments")
    if not marks:
        label(frame, "Mark a moment during recording to find it here after class.", 11, palette.muted).pack(anchor="w")
        button(frame, "Close", window.destroy).pack(anchor="e", pady=(10, 0))
        return
    table = ttk.Treeview(frame, columns=("words",), height=min(9, len(marks)), selectmode="browse")
    table.heading("#0", text="Time", anchor="w")
    table.heading("words", text="Transcript near the marker", anchor="w")
    table.column("#0", width=76, stretch=False)
    table.column("words", width=350)
    table.pack(fill="both", expand=True)
    contexts = []
    for index, mark in enumerate(marks):
        part = segment_at(segments, mark["seconds"])
        contexts.append(part)
        excerpt = " ".join(part["text"].split()) if part else "Marked during recording"
        table.insert("", "end", iid=str(index), text=timestamp(mark["seconds"]), values=(excerpt,))
    table.selection_set("0")

    def replay(_event=None):
        selected = table.selection()
        if not selected or not app.player.duration:
            return
        index = int(selected[0])
        window.destroy()
        if part := contexts[index]:
            app.jump_to(part["id"])
        app.play_at(marks[index]["play_from"])

    if app.player.duration:
        button(frame, "Replay from 15 seconds earlier", replay, primary=True).pack(anchor="e", pady=(10, 0))
        table.bind("<Return>", replay)
        table.bind("<Double-Button-1>", replay)
    else:
        label(frame, "Playback is available after the recording is saved.", 10, palette.muted).pack(anchor="w", pady=8)
