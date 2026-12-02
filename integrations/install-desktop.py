#!/usr/bin/env python3
"""Install the lecture marker shortcut and Noctalia 5 bar widget for the current user."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile
import tomllib


HERE = Path(__file__).resolve().parent
PLUGIN = "lecture-asides/lecture-markers"
WIDGET = "lecture_asides_recording"
HEADER = "# Managed by Lecture Asides integrations/install-desktop.py"
LUA_BIND = 'hl.bind("SUPER + SHIFT + B", hl.dsp.exec_cmd("~/.local/bin/lecture-asides-control mark"))'
CONF_BIND = "bind = SUPER SHIFT, B, exec, ~/.local/bin/lecture-asides-control mark"


def write(path, content):
    data = content.encode()
    if path.is_symlink():
        raise ValueError(f"Refusing to replace a link at {path}")
    if path.exists() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stage = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            stage.replace(path)
        finally:
            stage.unlink(missing_ok=True)


def effective():
    raw = subprocess.check_output(["noctalia", "config", "export", "full", "--credentials", "omit"])
    return tomllib.loads(raw.decode())


def ipc(*args):
    subprocess.run(["noctalia", "msg", *args], check=True)


def shortcut(config, offline):
    candidates = [(config / "hypr/hyprland.lua", LUA_BIND), (config / "hypr/hyprland.conf", CONF_BIND)]
    for target, binding in candidates:
        if not target.is_file():
            continue
        contents = target.read_text()
        already_installed = binding in contents.splitlines()
        if not already_installed:
            pattern = (r'hl\.bind\(\s*"SUPER\s*\+\s*SHIFT\s*\+\s*B"' if target.suffix == ".lua"
                       else r"^\s*bind\w*\s*=\s*(?:SUPER|\$mainMod)\s+SHIFT\s*,\s*B\s*,")
            if re.search(pattern, contents, re.IGNORECASE | re.MULTILINE):
                raise ValueError(f"Super+Shift+B is already assigned in {target}.")
            if not offline and os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
                bindings = json.loads(subprocess.check_output(["hyprctl", "binds", "-j"]))
                if any(b.get("modmask") == 65 and b.get("key", "").lower() == "b" for b in bindings):
                    raise ValueError("Super+Shift+B is already assigned in the running compositor.")
        return target, binding, already_installed
    return None, None, False


def install(offline):
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    shell_dir = Path(os.environ.get("NOCTALIA_CONFIG_HOME") or config) / "noctalia"
    current = effective()
    bar = current["bar"]["order"][0]
    center = list(current["bar"][bar]["center"])
    enabled = list(current["plugins"]["enabled"])
    widget_type = PLUGIN + ":recording"
    widget = current.get("widget", {}).get(WIDGET)
    if widget and widget.get("type") != widget_type:
        raise ValueError(f"Noctalia already has a different widget named {WIDGET}.")
    if not any(WIDGET in current["bar"][bar][group] for group in ("start", "center", "end")):
        center.append(WIDGET)
    if PLUGIN not in enabled:
        enabled.append(PLUGIN)

    snippet = shell_dir / "lecture-asides.toml"
    if snippet.exists() and not snippet.read_text().startswith(HEADER + "\n"):
        raise ValueError(f"An unrelated file exists at {snippet}.")
    plugin_dir = data / "noctalia/plugins/lecture-markers"
    if plugin_dir.exists():
        manifest = plugin_dir / "plugin.toml"
        if not manifest.is_file() or tomllib.loads(manifest.read_text()).get("id") != PLUGIN:
            raise ValueError(f"An unrelated plugin exists at {plugin_dir}.")
    helper = Path.home() / ".local/bin/lecture-asides-control"
    if os.path.lexists(helper) and helper.resolve() != HERE / helper.name:
        raise ValueError(f"An unrelated command exists at {helper}.")
    target, binding, already_installed = shortcut(config, offline)

    helper.parent.mkdir(parents=True, exist_ok=True)
    if not helper.is_symlink():
        helper.symlink_to(HERE / helper.name)
    for asset in (HERE / "noctalia/lecture-markers").iterdir():
        write(plugin_dir / asset.name, asset.read_text())
    write(snippet, f'{HEADER}\n[widget.{WIDGET}]\ntype = "{widget_type}"\n\n'
                   f'[bar.{json.dumps(bar)}]\ncenter = {json.dumps(center, ensure_ascii=False)}\n\n'
                   f'[plugins]\nenabled = {json.dumps(enabled, ensure_ascii=False)}\n')
    subprocess.run(["noctalia", "config", "validate"], check=True)
    if not offline:
        ipc("config-reload")
    # Noctalia's settings UI can override the snippet with higher-priority saved settings.
    updated = effective()
    visible = any(WIDGET in updated["bar"][bar][group] for group in ("start", "center", "end"))
    if not offline:
        if PLUGIN not in updated["plugins"]["enabled"]:
            ipc("plugins", "enable", PLUGIN)
        if not visible:
            widgets = [*updated["bar"][bar]["center"], WIDGET]
            ipc("config-set", f"bar.{bar}.center", json.dumps(widgets, ensure_ascii=False))

    if target:
        if not already_installed:
            with target.open("a") as stream:
                stream.write("\n" + binding + "\n")
        print(f"Super+Shift+B marks the active recording. Shortcut file: {target}")
    else:
        print("Bind ~/.local/bin/lecture-asides-control mark in your compositor for a global shortcut.")
    if offline and (PLUGIN not in updated["plugins"]["enabled"] or not visible):
        print("The files are installed. Saved Noctalia settings override the indicator. "
              "Run this installer again without --offline after logging in to enable it.")
    else:
        print(f"Recording indicator installed on the {bar} bar. It appears only while recording.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="prepare files without contacting a live session")
    try:
        install(parser.parse_args().offline)
    except (OSError, ValueError, KeyError, IndexError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
