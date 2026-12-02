"""Open local exports and build links that follow a named Obsidian vault."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from urllib.parse import quote, urlencode


def registered_vault(directory: Path) -> Path | None:
    """Find the nearest enclosing vault registered by native or Flatpak Obsidian on Linux."""
    directory = directory.resolve()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    profiles = (config, Path.home() / ".var/app/md.obsidian.Obsidian/config")
    matches = []
    for profile in profiles:
        try:
            settings = json.loads((profile / "obsidian/obsidian.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        vaults = settings.get("vaults") if isinstance(settings, dict) else None
        if not isinstance(vaults, dict):
            continue
        for entry in vaults.values():
            path = entry.get("path") if isinstance(entry, dict) else None
            if isinstance(path, str) and Path(path).is_absolute():
                root = Path(path).resolve()
                if directory.is_relative_to(root):
                    matches.append(root)
    return max(matches, key=lambda root: len(root.parts), default=None)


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
