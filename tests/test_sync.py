from pathlib import Path
import subprocess
import tempfile
import unittest

from lecture_asides.sync import init_sync, sync_vault, SyncError


def git(directory, *args):
    return subprocess.run(["git", "-C", str(directory), *args], check=True,
                          text=True, capture_output=True).stdout.strip()


class VaultSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.server = self.root / "remote.git"
        git(self.root, "init", "--bare", "--initial-branch=main", str(self.server))
        self.vault = self.root / "first"
        init_sync(self.vault, str(self.server))
        self.identity(self.vault)

    @staticmethod
    def identity(vault):
        git(vault, "config", "user.name", "Test Student")
        git(vault, "config", "user.email", "test@example.invalid")
        git(vault, "config", "commit.gpgSign", "false")
        git(vault, "config", "core.hooksPath", str(vault / ".git/hooks"))

    def put(self, relative, content="sample"):
        target = self.vault / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)

    def clone(self):
        second = self.root / "second"
        git(self.root, "clone", str(self.server), str(second))
        self.identity(second)
        init_sync(second, str(self.server))
        return second

    def test_two_devices_and_privacy(self):
        for name in ["Notes/Stats/week 1.md", "Keynotes/week 1.md", "Remarks/week 1.md", "Transcripts/week 1.md",
                     "Materials/lecture/source.pdf", "Materials/lecture/.analysis.json",
                     "Recordings/lab/audio.mp3", ".lecture-asides/private.md",
                     "Notes/photo.png", "Notes/.secret/hidden.md", ".obsidian/foo.json"]:
            self.put(name)
        sync_vault(self.vault)
        for name in ["Recordings/lab/audio.mp3", "Materials/lecture/source.pdf", ".lecture-asides/private.md", ".obsidian/foo.json"]:
            self.assertEqual(git(self.vault, "check-ignore", name), name)
        self.assertEqual(set(git(self.server, "ls-tree", "-r", "--name-only", "main").splitlines()),
                         {".lecture-asides-vault", "Keynotes/week 1.md", "Notes/Stats/week 1.md", "Remarks/week 1.md"})
        second = self.clone()
        self.put("Notes/pc.md")
        (second / "Notes/laptop.md").write_text("from the laptop")
        sync_vault(self.vault)
        sync_vault(second)
        sync_vault(self.vault)
        self.assertEqual((self.vault / "Notes/laptop.md").read_text(), "from the laptop")
        self.assertTrue((second / "Notes/pc.md").exists())
        (self.vault / "Notes/pc.md").unlink()
        sync_vault(self.vault)
        sync_vault(second)
        self.assertFalse((second / "Notes/pc.md").exists())

    def test_transcripts_require_opt_in(self):
        self.put("Transcripts/exam.md")
        sync_vault(self.vault, include_transcripts=True)
        second = self.clone()
        with self.assertRaisesRegex(SyncError, "include-transcripts"):
            sync_vault(second)
        sync_vault(second, include_transcripts=True)
        self.assertEqual((second / "Transcripts/exam.md").read_text(), "sample")

    def test_conflict_stays_local(self):
        self.put("Notes/exam.md", "Original\n")
        sync_vault(self.vault)
        second = self.clone()
        self.put("Notes/exam.md", "Due Friday\n")
        (second / "Notes/exam.md").write_text("Due Wednesday\n")
        sync_vault(self.vault)
        before = git(self.server, "rev-parse", "main")
        with self.assertRaisesRegex(SyncError, "merge"):
            sync_vault(second)
        self.assertEqual((second / "Notes/exam.md").read_text(), "Due Wednesday\n")
        self.assertEqual(git(self.server, "rev-parse", "main"), before)
        self.assertFalse((second / ".git/MERGE_HEAD").exists())

    def test_no_symlink_or_overbroad_staging(self):
        self.put("Notes/source.txt", "private")
        (self.vault / "Notes/linked.md").symlink_to("source.txt")
        with self.assertRaisesRegex(SyncError, "symlink"):
            sync_vault(self.vault)
        (self.vault / "Notes/linked.md").unlink()
        git(self.vault, "add", "Notes/source.txt")
        with self.assertRaisesRegex(SyncError, "staged"):
            sync_vault(self.vault)
        self.assertFalse(git(self.server, "for-each-ref"))

    def test_audits_hook_changes_and_retries_failed_commit(self):
        hook = self.vault / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.put("Notes/ok.md")
        with self.assertRaisesRegex(SyncError, "commit failed"):
            sync_vault(self.vault)
        self.assertFalse(git(self.vault, "diff", "--cached", "--name-only"))
        hook.write_text("#!/bin/sh\ngit add -- private.txt\n")
        self.put("private.txt")
        with self.assertRaisesRegex(SyncError, "outside"):
            sync_vault(self.vault)
        self.assertFalse(git(self.server, "for-each-ref"))

    def test_rejects_existing_remote_with_unrelated_main(self):
        unrelated = self.root / "unrelated"
        git(self.root, "clone", str(self.server), str(unrelated))
        self.identity(unrelated)
        (unrelated / "README.md").write_text("Existing project")
        git(unrelated, "add", "README.md")
        git(unrelated, "commit", "-m", "Existing project")
        git(unrelated, "push", "origin", "HEAD:refs/heads/main")
        before = git(self.server, "rev-parse", "main")
        self.put("Notes/private.md")
        with self.assertRaises(SyncError):
            sync_vault(self.vault)
        self.assertEqual(git(self.server, "rev-parse", "main"), before)

    def test_rejects_changed_origin_and_unselected_outgoing_history(self):
        self.put("Notes/ok.md")
        sync_vault(self.vault)
        before = git(self.server, "rev-parse", "main")
        self.put("private.json")
        git(self.vault, "add", "private.json")
        git(self.vault, "commit", "-m", "accidentally added private material")
        git(self.vault, "rm", "private.json")
        git(self.vault, "commit", "-m", "removed")
        with self.assertRaisesRegex(SyncError, "outside"):
            sync_vault(self.vault)
        self.assertEqual(git(self.server, "rev-parse", "main"), before)
        git(self.vault, "remote", "set-url", "--push", "origin", str(self.root / "different.git"))
        with self.assertRaisesRegex(SyncError, "differs"):
            sync_vault(self.vault)


if __name__ == "__main__":
    unittest.main()
