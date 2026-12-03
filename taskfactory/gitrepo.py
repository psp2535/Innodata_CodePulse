"""Git operations: pinned clone, LF-only worktrees, patches."""

from __future__ import annotations

import shutil
from pathlib import Path

from taskfactory.config import Config
from taskfactory.util import log, run

# Force byte-exact LF checkouts regardless of the user's global git settings
# (core.autocrlf=true on Windows would otherwise produce CRLF patches).
GIT = ["git", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "-c", "advice.detachedHead=false"]


def git(repo: Path, *args: str, check: bool = True, input_text: str | None = None):
    return run([*GIT, "-C", str(repo), *args], check=check, input_text=input_text)


class Repo:
    """A local mirror of the upstream repository plus disposable worktrees."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.mirror = cfg.work_dir / "repos" / cfg.repo.name
        self.worktrees = cfg.work_dir / "worktrees"

    # -- setup ---------------------------------------------------------------
    def ensure_clone(self) -> None:
        if not (self.mirror / ".git").exists():
            self.mirror.parent.mkdir(parents=True, exist_ok=True)
            log.info("cloning %s -> %s", self.cfg.repo.url, self.mirror)
            run([*GIT, "clone", "-q", self.cfg.repo.url, str(self.mirror)])
            git(self.mirror, "config", "core.autocrlf", "false")
            git(self.mirror, "config", "core.eol", "lf")
        else:
            git(self.mirror, "fetch", "-q", "--tags", "origin", check=False)

    def verify_base_commit(self) -> dict:
        """The base ref must be a real upstream ref resolving to the recorded SHA."""
        r = self.cfg.repo
        sha = git(self.mirror, "rev-parse", f"{r.base_ref}^{{commit}}").stdout.strip()
        if sha != r.base_commit:
            raise RuntimeError(f"{r.base_ref} resolves to {sha}, config says {r.base_commit}")
        upstream = git(self.mirror, "rev-parse", r.upstream_ref).stdout.strip()
        is_ancestor = git(self.mirror, "merge-base", "--is-ancestor", sha, upstream, check=False)
        date = git(self.mirror, "log", "-1", "--format=%cI", sha).stdout.strip()
        ahead = git(self.mirror, "rev-list", "--count", f"{sha}..{upstream}").stdout.strip()
        info = {
            "base_ref": r.base_ref,
            "base_commit": sha,
            "commit_date": date,
            "upstream_ref": r.upstream_ref,
            "upstream_commit": upstream,
            "base_is_ancestor_of_upstream": is_ancestor.returncode == 0,
            "upstream_commits_after_base": int(ahead or 0),
        }
        log.info("base commit %s (%s, %s) verified", sha, r.base_ref, date)
        return info

    # -- worktrees ------------------------------------------------------------
    def worktree(self, name: str, ref: str | None = None) -> Path:
        """Create (or recreate) a detached worktree at ``ref`` (default: base commit)."""
        path = self.worktrees / name
        if path.exists():
            self.remove_worktree(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        git(self.mirror, "worktree", "add", "-q", "--detach", str(path), ref or self.cfg.repo.base_commit)
        return path

    def remove_worktree(self, path: Path) -> None:
        git(self.mirror, "worktree", "remove", "--force", str(path), check=False)
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
        git(self.mirror, "worktree", "prune", check=False)

    def show(self, ref: str, relpath: str) -> str | None:
        proc = git(self.mirror, "show", f"{ref}:{relpath}", check=False)
        return proc.stdout if proc.returncode == 0 else None

    def list_files(self, ref: str, prefix: str) -> list[str]:
        out = git(self.mirror, "ls-tree", "-r", "--name-only", ref, "--", prefix).stdout
        return [line for line in out.splitlines() if line]


def diff_against_base(worktree: Path, base_commit: str, exclude: list[str] | None = None) -> str:
    """Unified diff (including new files) of a worktree against the base commit."""
    git(worktree, "add", "-A")
    args = ["diff", "--cached", "--binary", "--no-color", "--no-ext-diff", base_commit, "--", "."]
    for pattern in exclude or []:
        args.append(f":(exclude){pattern}")
    out = git(worktree, *args).stdout
    git(worktree, "reset", "-q")
    return out


def apply_patch(worktree: Path, patch_file: Path, reverse: bool = False, check: bool = True):
    args = ["apply", "--whitespace=nowarn"]
    if reverse:
        args.append("-R")
    args.append(str(patch_file))
    return git(worktree, *args, check=check)


def reset_worktree(worktree: Path, base_commit: str) -> None:
    git(worktree, "reset", "-q", "--hard", base_commit)
    git(worktree, "clean", "-fdqx")
