"""Select local lecture media and vault folders using a desktop-native dialog."""

import os
from pathlib import Path
import shutil
import subprocess


MEDIA_PATTERNS = "*.mp4 *.mkv *.mov *.webm *.avi *.m4v *.mp3 *.m4a *.wav *.flac *.ogg *.opus *.aac *.aiff"


def choose_path(*, directory=False, documents=False, initial_directory=None, parent_xid=None) -> Path | None:
    """Return the selected path, or None when the user dismisses the dialog."""
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        if documents:
            raise RuntimeError("Attaching a document from the desktop picker needs a graphical session.")
        raise RuntimeError("The file picker needs a graphical session. You can pass a path to the import command.")
    title = "Choose Obsidian vault" if directory else "Import lecture video or audio"
    folder = Path.home() if directory else Path.home() / "Videos"
    filter_label, patterns = "Audio and video", MEDIA_PATTERNS
    if documents:
        title, folder = "Attach lecture material", Path.home() / "Documents"
        filter_label, patterns = "PDF and PowerPoint", "*.pdf *.PDF *.pptx *.PPTX"
    if initial_directory and Path(initial_directory).expanduser().is_dir():
        folder = Path(initial_directory).expanduser().resolve()
    if not folder.is_dir():
        folder = Path.home()

    if zenity := shutil.which("zenity"):
        command = [zenity, "--file-selection", f"--title={title}", f"--filename={os.path.join(folder, '')}"]
        if directory:
            command.append("--directory")
        else:
            command += [f"--file-filter={filter_label} | {patterns}", "--file-filter=All files | *"]
    elif kdialog := shutil.which("kdialog"):
        action = "--getexistingdirectory" if directory else "--getopenfilename"
        command = [kdialog, "--title", title]
        if parent_xid and os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            command += ["--attach", str(parent_xid)]
        command += [action, str(folder)]
        if not directory:
            command.append(f"{filter_label} ({patterns})\nAll files (*)")
    else:
        if documents:
            raise RuntimeError("Install zenity or kdialog to select PDFs and PowerPoint files.")
        raise RuntimeError("Install zenity or kdialog to use the desktop picker. You can also import a file by path.")

    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True)
    if result.returncode == 1:
        return None
    if result.returncode:
        raise RuntimeError(f"The desktop picker exited with status {result.returncode}. Check your graphical session.")
    # The chooser adds a single newline. Whitespace can also belong to the filename.
    selected = Path(os.fsdecode(result.stdout.removesuffix(b"\n")))
    if not selected.is_absolute():
        raise RuntimeError("Select a local file or folder in the desktop picker.")
    return selected
