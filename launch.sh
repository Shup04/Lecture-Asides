#!/bin/sh
# Launch the local desktop app from a checkout or register it in the app menu.
set -eu
cd -P -- "$(dirname -- "$(realpath -- "$0")")"
# uv installs command-line tools here; graphical login sessions can omit it.
export PATH="${PATH:+$PATH:}$HOME/.local/bin"

if [ "${1:-}" = "--install-menu" ]; then
    exec python3 - <<'PY'
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

launcher = str(Path.cwd() / "launch.sh")
if "\n" in launcher or "\r" in launcher:
    raise SystemExit("The desktop launcher needs a checkout path on one line.")

# Escape the Exec argument first, then the desktop entry value containing it.
quoted = "".join("\\" + char if char in '`"$\\' else char for char in launcher)
command = '"' + quoted.replace("\\", "\\\\").replace("%", "%%") + '"'
directory = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"
directory.mkdir(parents=True, exist_ok=True)
entry = directory / "lecture-asides.desktop"
content = f"""[Desktop Entry]
Type=Application
Name=Lecture Asides
Comment=Record lectures and review speaker transcripts and study notes
Exec=/bin/sh {command}
Icon=audio-input-microphone-symbolic
Terminal=false
Categories=Education;
Keywords=Recorder;Transcription;Obsidian;Class;
"""
with NamedTemporaryFile("w", dir=directory, encoding="utf-8", delete=False) as handle:
    staging = Path(handle.name)
    try:
        handle.write(content)
        handle.close()
        staging.chmod(0o644)
        staging.replace(entry)
    finally:
        staging.unlink(missing_ok=True)
print(f"Installed Lecture Asides in your application menu ({entry}).")
PY
fi

for python in "./.venv/bin/python" python3 /usr/bin/python3; do
    if "$python" -c 'import sys, tkinter; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
        exec "$python" -m lecture_asides.web_window "$@"
    fi
done

message="Lecture Asides needs Python 3.11 or newer with Tk. On EndeavourOS, install the python and tk packages."
printf '%s\n' "$message" >&2
if command -v notify-send >/dev/null 2>&1; then
    notify-send "Lecture Asides" "$message" || true
fi
exit 1
