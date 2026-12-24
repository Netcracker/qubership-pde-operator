from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from pde_operator.config import Settings
from pde_operator.schemas.repositories import RepositoryCheckResult
from pde_operator.services.repository_service import RepositoryRecord, ResolvedCredentials
from pde_operator.utils.git_url_utils import HEADS_PREFIX, is_ssh_url

_FIELD_SEPARATOR = "\x1f"
_LOG_FORMAT = f"%H{_FIELD_SEPARATOR}%B{_FIELD_SEPARATOR}%an{_FIELD_SEPARATOR}%aI"


@dataclass(frozen=True)
class GitCommandResult:
    returncode: int
    stdout: str
    stderr: str


GitCommandRunner = Callable[[list[str], Mapping[str, str], str | None], GitCommandResult]


class GitCheckError(Exception):
    pass


def _run_git(
    args: list[str],
    env: Mapping[str, str],
    cwd: str | None,
    *,
    timeout_seconds: float,
) -> GitCommandResult:
    completed = subprocess.run(
        args,
        env=dict(env),
        cwd=cwd,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        check=False,
    )
    return GitCommandResult(returncode=completed.returncode, stdout=completed.stdout, stderr=completed.stderr)


class GitCheckService:
    """Reads the latest commit of a connected repository from its configured branch.

    Each call clones nothing permanent: it resolves the branch, fetches one commit into a temporary
    directory, and removes the directory afterwards. Credentials are passed through the environment
    or temporary files and never appear on the git command line.
    """

    def __init__(self, settings: Settings, runner: GitCommandRunner | None = None) -> None:
        self._timeout_seconds = settings.git_check_timeout_seconds
        self._runner = runner or partial(_run_git, timeout_seconds=self._timeout_seconds)

    def check(self, repository: RepositoryRecord, credentials: ResolvedCredentials) -> RepositoryCheckResult:
        secret_values = [value.strip() for value in (credentials.password, credentials.ssh_private_key) if value and value.strip()]
        try:
            with tempfile.TemporaryDirectory(prefix="pde-git-check-") as temp_dir:
                return self._check(repository, credentials, Path(temp_dir))
        except GitCheckError as exc:
            return RepositoryCheckResult(ok=False, error=_redact(str(exc), secret_values))
        except subprocess.TimeoutExpired:
            return RepositoryCheckResult(ok=False, error=f"git command timed out after {self._timeout_seconds:g}s")
        except OSError as exc:
            return RepositoryCheckResult(ok=False, error=_redact(f"Could not run git: {exc}", secret_values))

    def _check(self, repository: RepositoryRecord, credentials: ResolvedCredentials, temp_dir: Path) -> RepositoryCheckResult:
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["LC_ALL"] = "C"
        _apply_auth(env, repository.url, credentials, temp_dir)
        branch, commit_sha = self._resolve_ref(repository, env)
        repo_dir = temp_dir / "repo"
        repo_dir.mkdir()
        self._run(env, ["git", "init", "-q"], cwd=repo_dir, what="initialize a temporary repository")
        fetch_ref = f"{HEADS_PREFIX}{branch}" if branch else "HEAD"
        self._run(
            env,
            ["git", "fetch", "--depth", "1", "--no-tags", "--quiet", "--", repository.url, fetch_ref],
            cwd=repo_dir,
            what="fetch the latest commit",
        )
        log = self._run(
            env,
            ["git", "log", "-1", f"--format={_LOG_FORMAT}", "FETCH_HEAD"],
            cwd=repo_dir,
            what="read the latest commit",
        )
        fields = log.stdout.split(_FIELD_SEPARATOR)
        if len(fields) != 4:
            raise GitCheckError("Could not read the latest commit: unexpected git log output")
        logged_sha, message, author, committed_at = fields
        return RepositoryCheckResult(
            ok=True,
            branch=branch or repository.ref,
            commit_sha=logged_sha.strip() or commit_sha,
            commit_message=message.strip(),
            author=author.strip(),
            committed_at=committed_at.strip(),
        )

    def _resolve_ref(self, repository: RepositoryRecord, env: dict[str, str]) -> tuple[str | None, str]:
        if repository.ref:
            expected = f"{HEADS_PREFIX}{repository.ref}"
            result = self._run(
                env,
                ["git", "ls-remote", "--", repository.url, expected],
                cwd=None,
                what=f"resolve branch '{repository.ref}'",
            )
            for line in result.stdout.splitlines():
                parsed = _split_ls_remote_line(line)
                if parsed and parsed[1] == expected:
                    return repository.ref, parsed[0]
            raise GitCheckError(f"Branch '{repository.ref}' not found")
        result = self._run(
            env,
            ["git", "ls-remote", "--symref", "--", repository.url, "HEAD"],
            cwd=None,
            what="resolve HEAD",
        )
        branch: str | None = None
        commit_sha: str | None = None
        for line in result.stdout.splitlines():
            if line.startswith("ref: ") and line.endswith("\tHEAD"):
                target = line[len("ref: "):-len("\tHEAD")].strip()
                if target.startswith(HEADS_PREFIX):
                    branch = target[len(HEADS_PREFIX):]
                continue
            parsed = _split_ls_remote_line(line)
            if parsed and parsed[1] == "HEAD":
                commit_sha = parsed[0]
        if not commit_sha:
            raise GitCheckError("Repository has no HEAD commit; the repository may be empty")
        return branch, commit_sha

    def _run(self, env: dict[str, str], args: list[str], *, cwd: Path | None, what: str) -> GitCommandResult:
        result = self._runner(args, env, str(cwd) if cwd is not None else None)
        if result.returncode != 0:
            detail = _error_detail(result.stderr, result.stdout)
            if not detail:
                detail = f"exit code {result.returncode}"
            raise GitCheckError(f"Could not {what}: {detail}")
        return result


def _apply_auth(env: dict[str, str], url: str, credentials: ResolvedCredentials, temp_dir: Path) -> None:
    if is_ssh_url(url):
        if not credentials.ssh_private_key:
            return
        key_path = temp_dir / "ssh_key"
        key_path.write_text(credentials.ssh_private_key.strip() + "\n", encoding="utf-8")
        key_path.chmod(0o600)
        quoted_key = shlex.quote(str(key_path))
        env["GIT_SSH_COMMAND"] = f"ssh -i {quoted_key} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
        return
    if not credentials.password:
        return
    askpass_path = temp_dir / "askpass.sh"
    askpass_path.write_text(
        "#!/bin/sh\n"
        'case "$1" in\n'
        "  *sername*) printf '%s\\n' \"$PDE_GIT_USERNAME\" ;;\n"
        "  *) printf '%s\\n' \"$PDE_GIT_PASSWORD\" ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    askpass_path.chmod(0o700)
    env["GIT_ASKPASS"] = str(askpass_path)
    env["PDE_GIT_USERNAME"] = credentials.username or ""
    env["PDE_GIT_PASSWORD"] = credentials.password


def _split_ls_remote_line(line: str) -> tuple[str, str] | None:
    parts = line.split("\t", 1)
    if len(parts) != 2:
        return None
    return parts[0].strip(), parts[1].strip()


def _error_detail(stderr: str, stdout: str) -> str:
    for text in (stderr, stdout):
        lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
        if not lines:
            continue
        fatal = next((line for line in lines if line.lower().startswith("fatal:")), None)
        return (fatal or lines[-1])[:300]
    return ""


def _redact(message: str, secrets: list[str]) -> str:
    redacted = message
    for secret in secrets:
        redacted = redacted.replace(secret, "***")
    return redacted
