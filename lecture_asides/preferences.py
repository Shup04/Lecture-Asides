"""Locate the lecture vault consistently from the window, terminal, and desktop shortcuts."""

import os
from pathlib import Path


def preference_file():
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return config / "lecture-asides" / "vault"


def preferred_vault():
    if value := os.environ.get("LECTURE_ASIDES_VAULT"):
        return Path(value)
    try:
        if value := preference_file().read_text().strip():
            return Path(value)
    except FileNotFoundError:
        pass
    return Path.home() / "Documents" / "Lecture Asides"
