"""Desktop dependency checks and copyable setup commands for EndeavourOS."""

import importlib.util
from pathlib import Path
import shlex
import shutil
import sys
import tkinter as tk
import webbrowser


BACKGROUND = "#171513"
SURFACE = "#221f1c"
TEXT = "#f4ece4"
MUTED = "#c8bdb3"
ACCENT = "#f2b482"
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

    window = tk.Toplevel(owner, name="lecture_setup", background=BACKGROUND)
    window.title("Lecture Asides · Setup")
    window.transient(owner)
    window.geometry(f"{min(690, window.winfo_screenwidth()-30)}x{min(610, window.winfo_screenheight()-90)}")
    window.minsize(380, 300)
    window.bind("<Escape>", lambda _event: window.destroy())
    window.columnconfigure(0, weight=1)
    window.rowconfigure(1, weight=1)

    tk.Label(window, text="Tools & setup", fg=TEXT, bg=BACKGROUND, anchor="w",
             font=("TkDefaultFont", 19, "bold")).grid(row=0, column=0, sticky="ew", padx=20, pady=(14, 8))
    panel = tk.Frame(window, bg=SURFACE)
    panel.grid(row=1, column=0, sticky="nsew", padx=20)
    body = tk.Text(panel, wrap="word", padx=16, pady=8, relief="flat", bg=SURFACE, fg=TEXT,
                   font=("TkDefaultFont", 10), cursor="arrow", highlightthickness=0)
    scrollbar = tk.Scrollbar(panel, command=body.yview)
    scrollbar.pack(side="right", fill="y")
    body.configure(yscrollcommand=scrollbar.set)
    body.pack(fill="both", expand=True)
    body.tag_configure("heading", foreground=ACCENT, font=("TkDefaultFont", 12, "bold"),
                       spacing1=9, spacing3=2)
    body.tag_configure("state", foreground=TEXT, font=("TkDefaultFont", 10, "bold"), spacing3=3)
    body.tag_configure("description", foreground=MUTED, spacing3=5)

    footer = tk.Frame(window, bg=BACKGROUND)
    footer.grid(row=2, column=0, sticky="ew", padx=20, pady=12)
    feedback = tk.StringVar()
    tk.Label(footer, textvariable=feedback, bg=BACKGROUND, fg=ACCENT, anchor="w").pack(side="left", fill="x", expand=True)

    def button(container, label, action):
        return tk.Button(container, text=label, command=action, bg="#38312c", fg=TEXT, cursor="hand2",
                         activebackground=ACCENT, activeforeground=BACKGROUND, relief="flat",
                         highlightthickness=1, highlightbackground=SURFACE, padx=8, pady=4)

    def copy(command):
        window.clipboard_clear()
        window.clipboard_append(command)
        feedback.set("Command copied. Paste it in a terminal.")

    def actions(*items):
        for label, action in items:
            control = button(body, label, action)
            body.window_create("end", window=control, padx=2, pady=3)
        body.insert("end", "\n")

    def section(name, state, description):
        body.insert("end", name + "\n", "heading")
        body.insert("end", state + "\n", "state")
        body.insert("end", description + "\n", "description")

    def refresh(_event=None):
        have_audio = all(shutil.which(name) for name in ("ffmpeg", "ffprobe"))
        have_asr = bool(shutil.which("whisperx"))
        have_client = importlib.util.find_spec("openai") is not None
        install_uv = "" if shutil.which("uv") else "sudo pacman -S --needed uv && "

        feedback.set("")
        body.configure(state="normal")
        body.delete("1.0", "end")
        client = "Client available" if have_client else "Client missing"
        key = "API key configured" if app.notes_api_key else "API key missing"
        section("OpenAI notes", f"{client} · {key}",
                "The session key is used when you choose to send transcript text or selected document pages for notes.")
        key_row = tk.Frame(body, bg=SURFACE)
        entry = tk.Entry(key_row, name="api_key", width=24, show="•", exportselection=False,
                         bg=BACKGROUND, fg=TEXT, insertbackground=TEXT)
        entry.pack(side="left", padx=(0, 6), ipady=4)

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
        button(key_row, "Use for this session", apply_key).pack(side="left")
        body.window_create("end", window=key_row, pady=2)
        body.insert("end", "\n")
        if not have_client:
            actions(("Copy client install", lambda: copy(_client_install_command())))

        section("Recording and import", "FFmpeg tools available" if have_audio else "FFmpeg tools missing",
                "Live capture uses the default microphone. File import uses the first audio track.")
        if not have_audio:
            actions(("Copy FFmpeg install", lambda: copy("sudo pacman -S --needed ffmpeg")))

        pdf = all(shutil.which(name) for name in ("pdfinfo", "pdftoppm"))
        slides = bool(shutil.which("libreoffice"))
        section("Slides and textbooks",
                f"PDF rendering {'available' if pdf else 'missing'} · PowerPoint rendering {'available' if slides else 'missing'}",
                "PDF previews use Poppler. PowerPoint previews also need LibreOffice Impress.")

        section("Local transcription", "WhisperX available" if have_asr else "WhisperX missing",
                "WhisperX runs on this computer. The first transcription downloads model files.")
        if not have_asr:
            actions(("Copy WhisperX install", lambda: copy(install_uv + "uv tool install --python 3.12 whisperx")))

        section("Speaker labels", "Model access and sign-in required on first use",
                "Accept the Community-1 model terms on Hugging Face, then sign in on this computer. "
                "Plain transcription also works with speaker labels off.")
        login = "hf auth login" if shutil.which("hf") else install_uv + "uvx --from huggingface-hub hf auth login"
        actions(("Open model access", lambda: webbrowser.open(MODEL_ACCESS)),
                ("Copy sign-in command", lambda: copy(login)))

        body.configure(state="disabled")
        body.yview_moveto(0)

    button(footer, "Check again", refresh).pack(side="right", padx=(6, 0))
    button(footer, "Close", window.destroy).pack(side="right")
    window.bind("<<RefreshTools>>", refresh)
    refresh()
    return window
