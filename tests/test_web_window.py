"""Drive the shipped offline reader through WebKit's DOM on the opt-in test display."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


EXERCISE = """
const query = s => document.querySelector(s);
async function until(read, description) {
  for (let attempt = 0; attempt < 120; attempt++) {
    const value = read();
    if (value) return value;
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  throw new Error('Timed out waiting for ' + description);
}

await until(() => query('[role="tab"][aria-selected="true"]')?.textContent === 'Remarks'
  && query('article')?.textContent.includes('Monday at noon'), 'sample Remarks');
const accent = document.documentElement.style.getPropertyValue('--accent').trim();
if (accent !== window.__lectureState.theme.colors.accent) throw new Error('Desktop accent was not applied');

query('button[aria-label="Read this passage in the transcript"]').click();
await until(() => query('[role="tab"][aria-selected="true"]')?.textContent === 'Transcript'
  && document.activeElement?.dataset.segment === 's0002'
  && document.activeElement.hasAttribute('data-highlighted'), 'focused transcript citation');

query('button[aria-label="Settings"]').click();
await until(() => query('[role="dialog"] input[type="password"]'), 'key field in Settings');
query('[role="dialog"] button[aria-label="Close"]').click();
await until(() => !query('[role="dialog"]'), 'closed Settings');

const add = query('button[aria-label="Add to library"]');
add.focus();
add.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
const create = await until(() => [...document.querySelectorAll('[role="menuitem"]')]
  .find(item => item.textContent.trim() === 'New lecture'), 'library menu');
create.click();
const title = await until(() => query('[role="dialog"] input[required]'), 'new lecture form');
Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(title, 'Field methods');
title.dispatchEvent(new Event('input', { bubbles: true }));
const submit = await until(() => query('[role="dialog"] button[type="submit"]:enabled'), 'enabled submit');
submit.click();
await until(() => query('main h1')?.textContent === 'Field methods' && !query('[role="dialog"]'),
  'saved lecture and acknowledged form');
return true;
"""


def exercise_desktop(vault):
    from lecture_asides import web_window
    try:
        _, GLib, Gtk, WebKit = web_window._gtk_modules()
    except (ImportError, ValueError, OSError):
        return 77
    if not os.environ.get("DISPLAY") or not Gtk.init_check():
        return 77

    result = []

    class DrivenWindow(web_window.DesktopWindow):
        def on_load(self, view, event):
            super().on_load(view, event)
            if event == WebKit.LoadEvent.FINISHED and view.get_uri() == web_window.START_URI:
                view.call_async_javascript_function(EXERCISE, -1, None, None, None, None, self.finished)

        def finished(self, view, task):
            try:
                result.append(view.call_async_javascript_function_finish(task).to_boolean())
            except GLib.Error as error:
                result.append(str(error))
            self.window.close()

    with patch.object(web_window, "DesktopWindow", DrivenWindow):
        web_window.main(["--sample", "--vault", str(vault)])
    if result != [True]:
        raise AssertionError(f"WebKit interaction failed: {result}")
    return 0


@unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop tests are opt-in")
class WebWindowTest(unittest.TestCase):
    def test_sample_citation_and_new_lecture(self):
        from lecture_asides.library import Library
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            vault = root / "Vault"
            env = {**os.environ, "HOME": directory, "XDG_CONFIG_HOME": str(root / "config"),
                   "XDG_DATA_HOME": str(root / "data"), "XDG_CACHE_HOME": str(root / "cache"),
                   "XDG_STATE_HOME": str(root / "state"), "GSETTINGS_BACKEND": "memory",
                   "GSK_RENDERER": "cairo", "LIBGL_ALWAYS_SOFTWARE": "1",
                   "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
            process = subprocess.run([sys.executable, __file__, str(vault)], env=env,
                                     timeout=35, capture_output=True, text=True)
            if process.returncode == 77:
                self.skipTest("The web workspace requires GTK 4, WebKitGTK 6, and a test display")
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertIn("Field methods", [item.metadata["title"] for item in Library(vault).lectures()])


if __name__ == "__main__":
    raise SystemExit(exercise_desktop(Path(sys.argv[1])))
