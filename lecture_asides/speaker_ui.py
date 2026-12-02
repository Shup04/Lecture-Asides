"""Review the voices and name spellings for one lecture."""

import tkinter as tk
from tkinter import messagebox, ttk

from .theme import palette
from . import speaker_names
from .gui import button, label
from .markdown import timestamp


def show_speakers(app):
    if not app.selected:
        return
    try:
        lecture = app.desktop.library.open(app.selected)
        review = speaker_names.speaker_review(lecture)
    except (OSError, ValueError, RuntimeError) as exc:
        messagebox.showerror("Speaker names", str(exc), parent=app.root)
        return

    window, frame = app.dialog("Speaker names")
    window.title(f"Speaker names · {lecture.metadata['title']}")
    window.geometry(f"{min(660, window.winfo_screenwidth() - 48)}x{min(560, window.winfo_screenheight() - 80)}")
    window.rowconfigure(0, weight=1)
    label(frame, lecture.metadata["title"], 10, palette.muted).pack(anchor="w", pady=(0, 9))
    tabs = ttk.Notebook(frame)
    tabs.pack(fill="both", expand=True)
    voices = tk.Frame(tabs, bg=palette.rail, padx=12, pady=8)
    spellings = tk.Frame(tabs, bg=palette.rail, padx=12, pady=8)
    tabs.add(voices, text="Speaker labels")
    tabs.add(spellings, text="Name spellings")

    speakers = review["speakers"]
    original_names = review["names"]
    names = {speaker: tk.StringVar(window, original_names.get(speaker, "")) for speaker in speakers}
    if speakers:
        _voice_fields(app, voices, review, names)
    else:
        label(voices, "Add speaker labels in the transcription queue to name individual voices.",
              11, palette.muted).pack(anchor="w")
        tabs.select(spellings)

    initial_spellings = review["corrections"]
    read_spellings = _spelling_fields(spellings, initial_spellings)
    actions = tk.Frame(frame, bg=palette.rail)
    actions.pack(fill="x", pady=(12, 0))

    def save():
        values = {key: value.get().strip() for key, value in names.items() if value.get().strip()}
        try:
            corrections = read_spellings()
            drafts = speaker_names.save_names(
                lecture, values, corrections=corrections,
                previous_names=original_names, previous_corrections=initial_spellings,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            messagebox.showerror("Save speaker names", str(exc), parent=window)
            return
        window.destroy()
        app.finished("Speaker names saved", lecture.id)
        if drafts:
            messagebox.showinfo("Speaker names saved",
                                "Your edited pages have updated drafts at\n\n" + "\n".join(map(str, drafts)),
                                parent=app.root)

    button(actions, "Save changes", save, primary=True).pack(side="right")
    button(actions, "Cancel", window.destroy, flat=True).pack(side="right", padx=5)
    return window


def _voice_fields(app, parent, review, names):
    speakers = review["speakers"]
    source = {segment["id"]: segment for segment in review["segments"]}
    form = tk.Frame(parent, bg=palette.rail)
    form.pack(fill="x")
    form.columnconfigure(1, weight=1)

    label(form, "Recorded voice", bold=True).grid(row=0, column=0, sticky="w", padx=(0, 8))
    suggested = {item["speaker"] for item in review["suggestions"]}
    choices = []
    for speaker in speakers:
        detail = review["names"].get(speaker) or ("suggestion available" if speaker in suggested else "")
        choices.append(f"{speaker} · {detail}" if detail else speaker)
    voice = ttk.Combobox(form, values=choices, state="readonly", width=23)
    voice.grid(row=0, column=1, sticky="ew", pady=3)

    def selected_voice():
        return speakers[voice.current()]

    label(form, "Display name", bold=True).grid(row=1, column=0, sticky="w", padx=(0, 8))
    display_name = ttk.Entry(form)
    display_name.grid(row=1, column=1, sticky="ew", pady=3)
    button(form, "Clear name", lambda: names[selected_voice()].set(""), flat=True).grid(row=1, column=2, padx=(5, 0))

    suggestion_row = tk.Frame(parent, bg=palette.rail)
    suggestion_row.pack(fill="x", pady=(8, 4))
    label(suggestion_row, "Suggested name", bold=True).pack(side="left")
    suggestion = ttk.Combobox(suggestion_row, state="readonly", width=15)
    suggestion.pack(side="left", padx=8, fill="x", expand=True)
    use = button(suggestion_row, "Use suggestion", lambda: names[selected_voice()].set(suggestion.get()))
    use.pack(side="left")
    heading = label(parent, "Transcript", bold=True)
    heading.pack(anchor="w", pady=(8, 4))
    panel = tk.Frame(parent, bg=palette.surface)
    panel.pack(fill="both", expand=True)
    excerpt = tk.Text(panel, height=4, width=1, wrap="word", padx=8, pady=6, relief="flat",
                      bg=palette.surface, fg=palette.ink, font=("TkDefaultFont", 10), cursor="arrow")
    scroll = ttk.Scrollbar(panel, command=excerpt.yview)
    scroll.pack(side="right", fill="y")
    excerpt.configure(yscrollcommand=scroll.set)
    excerpt.pack(fill="both", expand=True)
    excerpt.tag_configure("speaker", foreground=palette.accent, spacing1=3)
    playback = tk.Frame(parent, bg=palette.rail)
    playback.pack(anchor="w", pady=(5, 0))
    start_time = 0

    def play():
        app.play_at(start_time)

    play_button = button(playback, "Play from here", play, flat=True)
    play_button.pack(side="left")
    if app.player.duration:
        button(playback, "Pause", app.player.pause, flat=True).pack(side="left")

    options = []

    def show_evidence(_event=None):
        nonlocal start_time
        if options:
            item = options[suggestion.current()]
            if item.get("turns"):
                turns = [(source[sid].get("turns") or [source[sid]])[index] for sid, index in item["turns"]]
            else:
                blocks = [source[sid] for sid in item["evidence"] if sid in source]
                turns = [turn for segment in blocks for turn in (segment.get("turns") or [segment])]
            heading.configure(text="Exchange behind this suggestion")
        else:
            turns = [turn for segment in source.values() for turn in (segment.get("turns") or [segment])
                     if turn["speaker"] == selected_voice()][:2]
            heading.configure(text="Examples from this voice")
        start_time = turns[0]["start"] if turns else 0
        play_button.configure(state="normal" if turns and app.player.duration else "disabled")
        excerpt.configure(state="normal")
        excerpt.delete("1.0", "end")
        for turn in turns:
            excerpt.insert("end", f"{timestamp(turn['start'])}   {turn['speaker']}\n", "speaker")
            excerpt.insert("end", turn["text"] + "\n\n")
        excerpt.configure(state="disabled")
        excerpt.yview_moveto(0)

    def choose_voice(_event=None):
        nonlocal options
        display_name.configure(textvariable=names[selected_voice()])
        options = [item for item in review["suggestions"] if item["speaker"] == selected_voice()]
        suggestion.configure(values=[item["name"] for item in options],
                             state="readonly" if options else "disabled")
        if options:
            suggestion.current(0)
        else:
            suggestion.set("No suggestion")
        use.configure(state="normal" if options else "disabled")
        show_evidence()

    voice.bind("<<ComboboxSelected>>", choose_voice)
    suggestion.bind("<<ComboboxSelected>>", show_evidence)
    voice.current(next((i for i, speaker in enumerate(speakers)
                        if speaker in suggested and speaker not in review["names"]), 0))
    choose_voice()


def _spelling_fields(parent, initial):
    tip = label(parent, "Correct a name wherever it appears in this lecture’s displayed transcript, "
                        "quotations, and generated notes. The original transcription is kept.", 10, palette.muted)
    tip.pack(fill="x", pady=(0, 8))
    tip.bind("<Configure>", lambda event: tip.configure(wraplength=max(220, event.width - 4)))
    area = tk.Frame(parent, bg=palette.rail)
    area.pack(fill="both", expand=True)
    canvas = tk.Canvas(area, bg=palette.rail, highlightthickness=0, width=1, height=88)
    scrollbar = ttk.Scrollbar(area, command=canvas.yview)
    scrollbar.pack(side="right", fill="y")
    canvas.configure(yscrollcommand=scrollbar.set)
    canvas.pack(fill="both", expand=True)
    table = tk.Frame(canvas, bg=palette.rail)
    inner = canvas.create_window(0, 0, anchor="nw", window=table)
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(inner, width=event.width))
    table.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
    table.columnconfigure((0, 1), weight=1, uniform="names")
    label(table, "As transcribed", bold=True).grid(row=0, column=0, sticky="w")
    label(table, "Correct spelling", bold=True).grid(row=0, column=1, sticky="w")
    rows = {}

    def add_row(old="", new="", *, focus=False):
        index = table.grid_size()[1]
        left = ttk.Entry(table, width=10)
        left.insert(0, old)
        left.grid(row=index, column=0, sticky="ew", padx=(0, 6), pady=3)
        right = ttk.Entry(table, width=10)
        right.insert(0, new)
        right.grid(row=index, column=1, sticky="ew", padx=(0, 6), pady=3)

        def remove():
            del rows[left]
            for widget in (left, right, remove_button):
                widget.destroy()

        remove_button = button(table, "Remove", remove, flat=True)
        remove_button.grid(row=index, column=2, sticky="e")
        rows[left] = right
        if focus:
            table.update_idletasks()
            canvas.yview_moveto(1)
            left.focus_set()

    for old, new in initial.items():
        add_row(old, new)
    if not initial:
        add_row()
    button(parent, "Add spelling", lambda: add_row(focus=True)).pack(anchor="w", pady=(4, 0))

    def read():
        result = {}
        seen = set()
        for left, right in rows.items():
            old, new = left.get().strip(), right.get().strip()
            if not old and not new:
                continue
            if not old or not new:
                raise ValueError("Enter both spellings or remove the incomplete row.")
            if old.casefold() in seen:
                raise ValueError(f"The original spelling “{old}” appears more than once.")
            seen.add(old.casefold())
            result[old] = new
        return result

    return read
