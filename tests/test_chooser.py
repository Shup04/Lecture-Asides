import os
from pathlib import Path
from subprocess import CompletedProcess
import tempfile
import unittest
from unittest.mock import Mock, patch

from lecture_asides.chooser import choose_path


class ChooserIntegrationTests(unittest.TestCase):
    def test_desktop_reuses_the_selected_media_directory(self):
        from lecture_asides.gui import App

        app = Mock(last_media_directory=None, jobs={})
        app.root.wm_frame.return_value = "0x1f"
        chosen = Path("/lectures/Physics lecture.mp4")
        with patch("lecture_asides.gui.choose_path", side_effect=[chosen, None]) as picker:
            App.import_file(app)
            slot, _, work, selected = app.task.call_args.args
            self.assertEqual(slot, "work")
            picker.assert_not_called()
            selected(work())
            picker.assert_called_once_with(initial_directory=None, parent_xid=31)
            app.capture_dialog.assert_called_once_with(chosen)

            App.import_file(app)
            _, _, work, selected = app.task.call_args.args
            selected(work())
            picker.assert_called_with(initial_directory=chosen.parent, parent_xid=31)
            app.capture_dialog.assert_called_once()

    def test_desktop_keeps_vault_if_microphone_starts_during_selection(self):
        from lecture_asides.gui import App

        app = Mock(jobs={}, rows=[])
        desktop = app.desktop
        app.root.wm_frame.return_value = "0x2"
        App.choose_vault(app)
        _, _, _, selected = app.task.call_args.args
        app.jobs["capture"] = "Starting microphone…"
        selected(Path("/other/vault"))
        self.assertIs(app.desktop, desktop)
        app.finished.assert_not_called()


class DesktopChooserTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.dict(os.environ, DISPLAY=":stub", WAYLAND_DISPLAY=""))
        self.which = self.enterContext(patch("lecture_asides.chooser.shutil.which", side_effect=lambda name: "/bin/" + name))
        self.run_picker = self.enterContext(patch("lecture_asides.chooser.subprocess.run"))

    def test_native_media_selection_preserves_path_and_starts_in_videos(self):
        videos = self.home / "Videos"
        videos.mkdir()
        selected = videos / "Énergie — part 1 \n.mp4"
        self.run_picker.return_value = CompletedProcess([], 0, stdout=os.fsencode(selected) + b"\n")
        self.assertEqual(choose_path(parent_xid=100), selected)
        command = self.run_picker.call_args.args[0]
        self.assertEqual(command[0], "/bin/zenity")
        self.assertIn(f"--filename={videos}/", command)
        self.assertTrue(any(arg.startswith("--file-filter=Audio and video") for arg in command))
        self.assertIn("--file-filter=All files | *", command)
        self.assertNotIn("--attach", command)  # Zenity 4 no longer supports X window attachment.

    def test_cancel_does_not_launch_another_dialog(self):
        vault = self.home / "Physics vault"
        vault.mkdir()
        self.run_picker.return_value = CompletedProcess([], 1, stdout=b"")
        self.assertIsNone(choose_path(directory=True, initial_directory=vault))
        command = self.run_picker.call_args.args[0]
        self.assertIn(f"--filename={vault}/", command)
        self.assertIn("--directory", command)
        self.which.assert_called_once_with("zenity")
        self.run_picker.assert_called_once()

    def test_document_selection_uses_pdf_and_powerpoint_filters(self):
        docs = self.home / "Documents"
        docs.mkdir()
        source = docs / "Signals.PPTX"
        self.run_picker.return_value = CompletedProcess([], 0, stdout=os.fsencode(source) + b"\n")
        self.assertEqual(choose_path(documents=True), source)
        command = self.run_picker.call_args.args[0]
        self.assertIn(f"--filename={docs}/", command)
        self.assertIn("--file-filter=PDF and PowerPoint | *.pdf *.PDF *.pptx *.PPTX", command)

    def test_kdialog_alternative_and_x11_parent(self):
        self.which.side_effect = lambda name: "/bin/kdialog" if name == "kdialog" else None
        self.run_picker.return_value = CompletedProcess([], 0, stdout=os.fsencode(self.home) + b"\n")
        self.assertEqual(choose_path(directory=True, parent_xid=123), self.home)
        command = self.run_picker.call_args.args[0]
        self.assertEqual(command[-4:], ["--attach", "123", "--getexistingdirectory", str(self.home)])

    def test_missing_or_failed_helper_gives_an_error_without_falling_back_to_tk(self):
        self.run_picker.return_value = CompletedProcess([], 2, stdout=b"")
        with self.assertRaisesRegex(RuntimeError, "status 2"):
            choose_path()
        self.run_picker.assert_called_once()
        self.which.side_effect = lambda _name: None
        with self.assertRaisesRegex(RuntimeError, "zenity or kdialog"):
            choose_path()
        self.run_picker.assert_called_once()
