"""Explicit Git sync for a dedicated lecture-note vault."""

import fcntl
import os
from pathlib import Path, PurePosixPath
import re
import subprocess


class SyncError(RuntimeError):
    pass


MARKER = ".lecture-asides-vault"
MARKER_TEXT = "Lecture Asides notes vault v1\n"
GITHUB = re.compile(
    r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"([A-Za-z0-9-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?"
)


def _git(vault, *args, check=True, input_text=None):
    # A shell launched by another Git command can inherit a different index/work tree.
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE"):
        env.pop(key, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        result = subprocess.run(
            ["git", "--literal-pathspecs", "-C", str(vault), *args],
            input=input_text, capture_output=True, text=True,
            encoding="utf-8", errors="surrogateescape", env=env,
        )
    except FileNotFoundError as exc:
        raise SyncError("Install Git to sync a vault.") from exc
    if check and result.returncode:
        # Git and user hooks can echo credential-bearing URLs in either output stream.
        operation = "push" if "push" in args else args[0]
        hint = {
            "commit": "Check your Git author identity, signing setup and commit hooks.",
            "fetch": "Check network access and Git credentials.",
            "ls-remote": "Check network access and Git credentials.",
            "push": "Check network access and branch permissions, then sync again.",
            "merge": "Inspect git status for local files that overlap the remote.",
        }.get(operation, "Inspect the vault with git status.")
        raise SyncError(f"Git {operation} failed (exit {result.returncode}). {hint}")
    return result


def _check_url(url):
    if Path(url).is_absolute() and "\n" not in url:
        return None  # A local bare repository is useful for offline backups.
    match = GITHUB.fullmatch(url)
    if not match or match[1].split("/")[-1] in {".", ".."}:
        raise SyncError("Use a GitHub HTTPS or SSH repository URL without credentials, or a local absolute path.")
    return match[1]


def _check_private(repository):
    if repository is None:
        return
    try:
        result = subprocess.run(
            ["gh", "repo", "view", f"github.com/{repository}", "--json", "isPrivate", "--jq", ".isPrivate"],
            capture_output=True, text=True,
        )
    except FileNotFoundError as exc:
        raise SyncError("Install the GitHub CLI and run gh auth login to verify private repository access.") from exc
    if result.returncode or result.stdout.strip() != "true":
        raise SyncError("Sync requires a private GitHub repository visible to your signed-in gh account.")


def _check_origin(vault, expected):
    # get-url expands insteadOf/pushInsteadOf as well as separate push URLs.
    for options in [[], ["--push"]]:
        urls = _git(vault, "remote", "get-url", *options, "--all", "origin").stdout.splitlines()
        if urls != [expected]:
            raise SyncError("The origin URL differs from the selected vault remote. Check the fetch and push destinations.")


def _allowed(name, *, transcripts):
    parts = PurePosixPath(name).parts
    roots = {"Notes", "Keynotes", "Remarks"}
    if transcripts:
        roots.add("Transcripts")
    return (
        len(parts) >= 2 and parts[0] in roots and name.endswith(".md")
        and all(not part.startswith(".") for part in parts)
    )


def _audit_tree(vault, revision, transcripts):
    rows = _git(vault, "ls-tree", "-rz", revision).stdout.split("\0")
    for row in filter(None, rows):
        header, name = row.split("\t", 1)
        mode, kind, _ = header.split()
        if kind != "blob" or mode not in {"100644", "100755"}:
            raise SyncError(f"Unexpected file type in vault history: {name}")
        if name != MARKER and not _allowed(name, transcripts=transcripts):
            raise SyncError(
                f"Path outside the selected notes in vault history: {name}. "
                "Transcripts require --include-transcripts on each syncing device."
            )
    marker = _git(vault, "show", f"{revision}:{MARKER}", check=False)
    if marker.returncode or marker.stdout != MARKER_TEXT:
        raise SyncError("Use an empty repository or a clone of a Lecture Asides vault.")


def _check_repo(vault):
    if (vault / ".git").is_symlink() or not (vault / ".git").is_dir():
        raise SyncError("Select the root of the dedicated vault and initialize sync there.")
    if _git(vault, "symbolic-ref", "--quiet", "--short", "HEAD", check=False).stdout.strip() != "main":
        raise SyncError("Check out the vault's main branch before syncing.")
    for flag in ["MERGE_HEAD", "rebase-apply", "rebase-merge", "CHERRY_PICK_HEAD", "REVERT_HEAD"]:
        if (vault / ".git" / flag).exists():
            raise SyncError("Finish or abort the ongoing Git operation before syncing.")


def init_sync(vault: Path, remote: str) -> None:
    """Bind the local vault to an explicit origin. This operation is local."""
    vault = Path(vault).resolve()
    _check_url(remote)
    vault.mkdir(parents=True, exist_ok=True)
    if not os.path.lexists(vault / ".git"):
        if _git(vault, "rev-parse", "--show-toplevel", check=False).returncode == 0:
            raise SyncError("Choose a dedicated vault outside the current Git repository.")
        _git(vault, "init", "-b", "main")
    _check_repo(vault)
    if _git(vault, "rev-parse", "--verify", "HEAD", check=False).returncode == 0:
        _audit_tree(vault, "HEAD", True)
    if "origin" not in _git(vault, "remote").stdout.splitlines():
        _git(vault, "remote", "add", "origin", remote)
    _check_origin(vault, remote)
    info = vault / ".git/info"
    exclude = info / "exclude"
    if info.is_symlink() or exclude.is_symlink():
        raise SyncError("The vault's Git info/exclude must be a local file.")
    info.mkdir(exist_ok=True)
    with exclude.open("a+", encoding="utf-8", errors="surrogateescape") as file:
        file.seek(0)
        existing = file.read().splitlines()
        patterns = [name for name in ["/Recordings/", "/Materials/", "/.lecture-asides/", "/.obsidian/"] if name not in existing]
        if patterns:
            file.write("\n" + "\n".join(patterns) + "\n")
    _git(vault, "config", "--local", "lectureasides.remote", remote)


def _audit_outgoing(vault, head, upstream, transcripts):
    # An intermediate snapshot still travels on push after a later commit removes a file.
    revisions = [head, "--not", upstream] if upstream else [head]
    for rev in _git(vault, "rev-list", *revisions).stdout.splitlines():
        _audit_tree(vault, rev, transcripts)


def _stage(vault, include_transcripts):
    marker = vault / MARKER
    if not os.path.lexists(marker):
        marker.write_text(MARKER_TEXT)
    if marker.is_symlink() or not marker.is_file() or marker.read_text() != MARKER_TEXT:
        raise SyncError(f"Unexpected content in {MARKER}.")
    roots = ["Notes", "Keynotes", "Remarks"]
    if include_transcripts:
        roots.append("Transcripts")
    files = _git(vault, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *roots)
    selected = [MARKER]
    for name in filter(None, files.stdout.split("\0")):
        if not _allowed(name, transcripts=include_transcripts):
            continue
        path = vault / name
        if path.is_symlink() or any(p.is_symlink() for p in path.parents if p.is_relative_to(vault)):
            raise SyncError(f"Move the Markdown file into the vault instead of using a symlink: {name}")
        if os.path.lexists(path) and not path.is_file():
            raise SyncError(f"Expected a regular Markdown file at {name}")
        selected.append(name)
    index_before = _git(vault, "write-tree").stdout.strip()
    try:
        _git(vault, "add", "--pathspec-from-file=-", "--pathspec-file-nul", input_text="\0".join(selected) + "\0")
        staged = _git(vault, "write-tree").stdout.strip()
        _audit_tree(vault, staged, include_transcripts)
        if staged != index_before:
            _git(vault, "commit", "-m", "Sync lecture notes")
    except SyncError:
        _git(vault, "read-tree", index_before)
        raise


def sync_vault(vault: Path, *, include_transcripts: bool = False) -> str:
    """Fetch, integrate and push the selected vault files without force pushes."""
    vault = Path(vault).resolve()
    _check_repo(vault)
    with (vault / ".git" / "lecture-asides-sync.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        remote = _git(vault, "config", "--local", "--get", "lectureasides.remote", check=False).stdout.strip()
        if not remote:
            raise SyncError("Initialize sync with the intended vault remote on this device first.")
        repo = _check_url(remote)
        _check_origin(vault, remote)
        _check_private(repo)
        if _git(vault, "diff", "--cached", "--quiet", check=False).returncode:
            raise SyncError("The vault has staged changes. Commit or unstage them before syncing.")

        refs = _git(vault, "ls-remote", "--refs", "origin").stdout.splitlines()
        have_remote = any(line.endswith("\trefs/heads/main") for line in refs)
        if refs and not have_remote:
            raise SyncError("The remote contains data but has no Lecture Asides main branch.")
        upstream = None
        if have_remote:
            _git(vault, "fetch", "--no-tags", "origin", "refs/heads/main")
            upstream = _git(vault, "rev-parse", "FETCH_HEAD").stdout.strip()
            _audit_tree(vault, upstream, include_transcripts)
        have_head = _git(vault, "rev-parse", "--verify", "HEAD", check=False).returncode == 0
        if have_head:
            _audit_tree(vault, "HEAD", include_transcripts)
        elif upstream:
            _git(vault, "merge", "--ff-only", "--no-overwrite-ignore", upstream)

        _stage(vault, include_transcripts)
        if upstream:
            merge = _git(vault, "merge", "--no-edit", "--no-overwrite-ignore", upstream, check=False)
            if merge.returncode:
                if (vault / ".git/MERGE_HEAD").is_file():
                    _git(vault, "merge", "--abort")
                raise SyncError("Changes could not merge automatically. Local notes are committed. "
                                "Inspect git status and git diff HEAD FETCH_HEAD, resolve the differences, then sync again.")
        head = _git(vault, "rev-parse", "HEAD").stdout.strip()
        _audit_outgoing(vault, head, upstream, include_transcripts)
        _check_origin(vault, remote)
        _git(vault, "-c", "remote.origin.mirror=false", "push", "--no-follow-tags", "origin", f"{head}:refs/heads/main")
    return "Vault synced on main."
