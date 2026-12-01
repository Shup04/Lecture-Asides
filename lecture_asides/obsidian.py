"""Open local exports and build links that follow a named Obsidian vault."""

from pathlib import Path
import shutil
import subprocess
from urllib.parse import quote, urlencode


def page_uri(vault: Path, page: Path, *, portable=False) -> str:
    relative = page.relative_to(vault)
    if not page.is_file():
        raise FileNotFoundError("This page has no Markdown export in the vault yet.")
    params = {"vault": vault.name, "file": relative.as_posix()} if portable else {"path": str(page)}
    return "obsidian://open?" + urlencode(params, quote_via=quote)


def launch(uri: str) -> subprocess.Popen:
    if executable := shutil.which("gio"):
        command = [executable, "open", uri]
    elif executable := shutil.which("xdg-open"):
        command = [executable, uri]
    else:
        raise RuntimeError("Install gio or xdg-utils to open Obsidian links from the desktop.")
    return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
