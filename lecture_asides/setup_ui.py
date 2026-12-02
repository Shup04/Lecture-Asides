"""Desktop dependency checks and copyable setup commands for EndeavourOS."""

import importlib.util
from pathlib import Path
import shlex
import shutil
import sys
import tkinter as tk
from tkinter import ttk
import webbrowser

from .theme import palette, reading_font, ui_font

MODEL_ACCESS = "https://huggingface.co/pyannote/speaker-diarization-community-1"


def _client_install_command():
    project = Path(__file__).resolve().parent.parent
    if (project / "launch.sh").is_file() and (project / "pyproject.toml").is_file():
        return (f"cd -- {shlex.quote(str(project))} && python3 -m venv .venv && "
                ".venv/bin/python -m pip install -e '.[notes]'")
    return shlex.join([sys.executable, "-m", "pip", "install", "openai>=2,<4"])


def show_setup(app):
    """Open or refresh the parent's setup window without blocking the Tk event loop."""
    owner = app.root
    for child in owner.winfo_children():
        if child.winfo_name() == "lecture_setup":
            child.deiconify()
            child.event_generate("<<RefreshTools>>")
            child.lift()
            child.focus_set()
            return child

    window = tk.Toplevel(owner, name="lecture_setup", background=palette.paper)
    window.title("Lecture Asides · Setup")
    window.transient(owner)
    window.geometry(f"{min(690, window.winfo_screenwidth()-30)}x{min(610, window.winfo_screenheight()-90)}")
    window.minsize(380, 300)
    window.bind("<Escape>", lambda _event: window.destroy())
    window.columnconfigure(0, weight=1)
    window.rowconfigure(1, weight=1)

    tk.Label(window, text="Setup", fg=palette.ink, bg=palette.paper, anchor="w",
             font=reading_font(22)).grid(row=0, column=0, sticky="ew", padx=22, pady=(14, 8))
    panel = tk.Frame(window, bg=palette.rail)
    panel.grid(row=1, column=0, sticky="nsew", padx=20)
    body = tk.Text(panel, wrap="word", padx=14, pady=6, relief="flat", bg=palette.rail, fg=palette.ink,
                   font=ui_font(11), cursor="arrow", highlightthickness=0,
                   selectbackground=palette.soft, selectforeground=palette.on_selection)
    scrollbar = ttk.Scrollbar(panel, command=body.yview)
    scrollbar.pack(side="right", fill="y")
    body.configure(yscrollcommand=scrollbar.set)
    body.pack(fill="both", expand=True)
    body.tag_configure("heading", foreground=palette.ink, font=ui_font(13, True), spacing1=10)
    body.tag_configure("state", foreground=palette.accent, font=ui_font(10), spacing3=3)
    body.tag_configure("description", foreground=palette.ink, spacing2=1, spacing3=5)
    body.tag_configure("field", foreground=palette.muted, font=ui_font(10), spacing3=2)

    footer = tk.Frame(window, bg=palette.paper)
    footer.grid(row=2, column=0, sticky="ew", padx=20, pady=10)
    footer.columnconfigure(0, weight=1)
    feedback = tk.StringVar(window)
    tk.Label(footer, textvariable=feedback, bg=palette.paper, fg=palette.accent, font=ui_font(10),
             anchor="w", wraplength=180, justify="left").grid(row=0, column=0, sticky="w")

    def button(container, label, action):
        return tk.Button(container, text=label, command=action, bg=palette.surface, fg=palette.ink,
                         font=ui_font(10), cursor="hand2", activebackground=palette.soft,
                         activeforeground=palette.on_selection, relief="flat", borderwidth=0,
                         highlightthickness=1, highlightbackground=palette.line, highlightcolor=palette.accent,
                         padx=9, pady=4)

    def copy(command):
        window.clipboard_clear()
        window.clipboard_append(command)
        feedback.set("Command copied to clipboard.")

    def actions(*items):
        for label, action in items:
            control = button(body, label, action)
            body.window_create("end", window=control, padx=2, pady=3)
        body.insert("end", "\n")

    def section(name, state, description):
        body.insert("end", name + "\n", "heading")
        body.insert("end", state + "\n", "state")
        body.insert("end", description + "\n", "description")

    def fit_key_field(_event=None):
        space = body.winfo_width() - 2 * int(body.cget("padx"))
        beside = entry.winfo_reqwidth() + submit.winfo_reqwidth() + 6 <= space
        submit.grid(row=0 if beside else 1, column=1 if beside else 0,
                    padx=(6 if beside else 0, 0), pady=(0 if beside else 4, 0), sticky="w")

    entry = submit = None

    def refresh(_event=None):
        nonlocal entry, submit
        have_audio = all(shutil.which(name) for name in ("ffmpeg", "ffprobe"))
        have_asr = bool(shutil.which("whisperx"))
        have_client = importlib.util.find_spec("openai") is not None
        install_uv = "" if shutil.which("uv") else "sudo pacman -S --needed uv && "

        feedback.set("")
        body.configure(state="normal")
        body.delete("1.0", "end")
        client = "OpenAI client installed" if have_client else "OpenAI client missing"
        key = "Key available" if app.notes_api_key else "No key set"
        section("OpenAI notes", f"{client} · {key}",
                "Generating notes sends the lecture transcript or the page images you select to OpenAI. "
                "OpenAI bills your API account. A key entered here lasts until you quit.")
        body.insert("end", "Replace API key\n" if app.notes_api_key else "API key\n", "field")
        key_row = tk.Frame(body, bg=palette.rail)
        entry = tk.Entry(key_row, name="api_key", width=20, show="•", exportselection=False,
                         bg=palette.paper, fg=palette.ink, insertbackground=palette.ink, font=ui_font(11), relief="flat",
                         highlightthickness=1, highlightbackground=palette.line, highlightcolor=palette.accent)
        entry.grid(row=0, column=0, sticky="w", ipady=4)

        def apply_key(_event=None):
            value = entry.get().strip()
            if not value or not value.isprintable() or any(ch.isspace() for ch in value):
                feedback.set("Enter a key without spaces or line breaks.")
                entry.focus_set()
                return
            app.notes_api_key = value
            entry.delete(0, "end")
            refresh()
            feedback.set("Key set for this session.")

        entry.bind("<Return>", apply_key)
        submit = button(key_row, "Use for this session", apply_key)
        fit_key_field()
        body.window_create("end", window=key_row, pady=2)
        body.insert("end", "\n")
        if not have_client:
            actions(("Copy install command", lambda: copy(_client_install_command())))

        section("Recordings", "FFmpeg installed" if have_audio else "FFmpeg missing",
                "Record with your default microphone or import an audio or video file.")
        if not have_audio:
            actions(("Copy FFmpeg install", lambda: copy("sudo pacman -S --needed ffmpeg")))

        pdf = all(shutil.which(name) for name in ("pdfinfo", "pdftoppm"))
        slides = bool(shutil.which("libreoffice"))
        section("Slides and textbooks",
                f"Poppler {'installed' if pdf else 'missing'} · LibreOffice {'installed' if slides else 'missing'}",
                "Open PDF pages with Poppler. PowerPoint decks also need LibreOffice Impress.")

        section("Transcription", "WhisperX installed" if have_asr else "WhisperX missing",
                "WhisperX transcribes audio on your computer. It downloads its models on first use.")
        if not have_asr:
            actions(("Copy WhisperX install", lambda: copy(install_uv + "uv tool install --python 3.12 whisperx")))

        section("Speaker labels", "Optional for transcription",
                "To distinguish voices, accept the Community-1 model terms on Hugging Face "
                "and sign in on this computer.")
        login = "hf auth login" if shutil.which("hf") else install_uv + "uvx --from huggingface-hub hf auth login"
        actions(("Open model access", lambda: webbrowser.open(MODEL_ACCESS)),
                ("Copy sign-in command", lambda: copy(login)))

        body.configure(state="disabled")
        body.yview_moveto(0)

    button(footer, "Check again", refresh).grid(row=0, column=1, padx=(4, 6))
    button(footer, "Close", window.destroy).grid(row=0, column=2)
    window.bind("<<RefreshTools>>", refresh)
    refresh()
    body.bind("<Configure>", fit_key_field)
    return window
