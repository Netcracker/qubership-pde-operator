import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from pde_operator.config import Settings
from pde_operator.services.git_check_service import (
    GitCheckService,
    GitCommandResult,
    _run_git,
)
from pde_operator.services.repository_service import RepositoryRecord, ResolvedCredentials

REPO_URL = "https://gitlab.example.com/team/pipelines.git"
SSH_URL = "git@gitlab.example.com:team/pipelines.git"
SSH_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----"
SHA = "3f2c1a9d8e7f6a5b4c3d2e1f0a9b8c7d6e5f4a3b"


def _ok(stdout: str = "") -> GitCommandResult:
    return GitCommandResult(returncode=0, stdout=stdout, stderr="")


def _head_results() -> list[GitCommandResult]:
    return [
        _ok(f"ref: refs/heads/main\tHEAD\n{SHA}\tHEAD\n"),
        _ok(),
        _ok(),
        _ok(f"{SHA}\x1fFix deploy pipeline\n\nBody line\n\x1fJane Doe\x1f2026-12-20T14:32:10+00:00\n"),
    ]


def _ref_results(ref: str = "release/2.1") -> list[GitCommandResult]:
    return [
        _ok(f"{SHA}\trefs/heads/{ref}\n"),
        _ok(),
        _ok(),
        _ok(f"{SHA}\x1fRelease 2.1\x1fJane Doe\x1f2026-12-20T14:32:10+00:00\n"),
    ]


class FakeRunner:
    def __init__(self, results: list[GitCommandResult | Exception]) -> None:
        self._results = list(results)
        self.calls: list[tuple[list[str], dict[str, str], str | None]] = []
        self.askpass_scripts: list[str] = []

    def __call__(
        self, args: list[str], env: Mapping[str, str], cwd: str | None
    ) -> GitCommandResult:
        self.calls.append((list(args), dict(env), cwd))
        if "GIT_ASKPASS" in env:
            self.askpass_scripts.append(Path(env["GIT_ASKPASS"]).read_text(encoding="utf-8"))
        if not self._results:
            raise AssertionError(f"unexpected git command: {args}")
        outcome = self._results.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _service(runner: FakeRunner | None = None, *, timeout_seconds: float = 30.0) -> GitCheckService:
    settings = Settings(k8s_job_creation_enabled=False, git_check_timeout_seconds=timeout_seconds)
    return GitCheckService(settings, runner=runner)


def test_check_resolves_head_and_reads_commit_metadata() -> None:
    runner = FakeRunner(_head_results())

    result = _service(runner).check(
        RepositoryRecord(id="repo-1", url=REPO_URL), ResolvedCredentials()
    )

    assert result.ok is True
    assert result.branch == "main"
    assert result.commit_sha == SHA
    assert result.commit_message == "Fix deploy pipeline\n\nBody line"
    assert result.author == "Jane Doe"
    assert result.committed_at == "2026-12-20T14:32:10+00:00"
    assert result.error is None
    commands = [args for args, _env, _cwd in runner.calls]
    assert commands[0] == ["git", "ls-remote", "--symref", "--", REPO_URL, "HEAD"]
    assert commands[1] == ["git", "init", "-q"]
    assert commands[2] == [
        "git", "fetch", "--depth", "1", "--no-tags", "--quiet", "--", REPO_URL, "refs/heads/main",
    ]
    assert commands[3][:2] == ["git", "log"]
    assert commands[3][-1] == "FETCH_HEAD"
    assert "GIT_ASKPASS" not in runner.calls[0][1]
    assert runner.calls[0][1]["GIT_TERMINAL_PROMPT"] == "0"
    repo_dir = Path(runner.calls[1][2])
    assert not repo_dir.parent.exists()


def test_check_uses_pinned_branch() -> None:
    runner = FakeRunner(_ref_results("release/2.1"))

    result = _service(runner).check(
        RepositoryRecord(id="repo-1", url=REPO_URL, ref="release/2.1"), ResolvedCredentials()
    )

    assert result.ok is True
    assert result.branch == "release/2.1"
    assert result.commit_message == "Release 2.1"
    assert runner.calls[0][0] == ["git", "ls-remote", "--", REPO_URL, "refs/heads/release/2.1"]
    assert runner.calls[2][0][-1] == "refs/heads/release/2.1"


def test_https_credentials_use_askpass_without_leaking_into_argv() -> None:
    runner = FakeRunner(_head_results())
    credentials = ResolvedCredentials(username="oauth2", password="glpat-secret-token", source="own")

    result = _service(runner).check(
        RepositoryRecord(id="repo-1", url=REPO_URL), credentials
    )

    assert result.ok is True
    for args, _env, _cwd in runner.calls:
        assert all("glpat-secret-token" not in arg for arg in args)
    env = runner.calls[0][1]
    assert env["PDE_GIT_USERNAME"] == "oauth2"
    assert env["PDE_GIT_PASSWORD"] == "glpat-secret-token"
    assert env["GIT_ASKPASS"].endswith("askpass.sh")
    assert len(runner.askpass_scripts) == 4
    assert "PDE_GIT_USERNAME" in runner.askpass_scripts[0]
    assert "PDE_GIT_PASSWORD" in runner.askpass_scripts[0]
    assert "glpat-secret-token" not in runner.askpass_scripts[0]


def test_ssh_credentials_use_key_file_via_git_ssh_command() -> None:
    runner = FakeRunner(_head_results())
    credentials = ResolvedCredentials(ssh_private_key=SSH_KEY, source="own")

    result = _service(runner).check(
        RepositoryRecord(id="repo-1", url=SSH_URL), credentials
    )

    assert result.ok is True
    for args, _env, _cwd in runner.calls:
        assert all(SSH_KEY not in arg for arg in args)
    env = runner.calls[0][1]
    ssh_command = env["GIT_SSH_COMMAND"]
    assert ssh_command.startswith("ssh -i ")
    assert "IdentitiesOnly=yes" in ssh_command
    assert "StrictHostKeyChecking=accept-new" in ssh_command
    assert "ssh_key" in ssh_command
    assert "GIT_ASKPASS" not in env


def test_check_reports_missing_branch() -> None:
    runner = FakeRunner([_ok("")])

    result = _service(runner).check(
        RepositoryRecord(id="repo-1", url=REPO_URL, ref="missing"), ResolvedCredentials()
    )

    assert result.ok is False
    assert result.error == "Branch 'missing' not found"
    assert len(runner.calls) == 1


def test_check_reports_empty_repository() -> None:
    runner = FakeRunner([_ok("")])

    result = _service(runner).check(
        RepositoryRecord(id="repo-1", url=REPO_URL), ResolvedCredentials()
    )

    assert result.ok is False
    assert "no HEAD commit" in (result.error or "")


def test_check_reports_fetch_error_and_redacts_password() -> None:
    secret = "glpat-secret-token"
    runner = FakeRunner([
        _head_results()[0],
        _ok(),
        GitCommandResult(
            returncode=128,
            stdout="",
            stderr=f"remote: HTTP Basic: Access denied (password {secret})\nfatal: Authentication failed\n",
        ),
    ])

    result = _service(runner).check(
        RepositoryRecord(id="repo-1", url=REPO_URL),
        ResolvedCredentials(username="oauth2", password=secret, source="own"),
    )

    assert result.ok is False
    assert result.error == "Could not fetch the latest commit: fatal: Authentication failed"
    assert secret not in (result.error or "")


def test_check_redacts_password_echoed_in_fatal_line() -> None:
    secret = "glpat-secret-token"
    runner = FakeRunner([
        GitCommandResult(returncode=128, stdout="", stderr=f"fatal: bad password {secret}\n"),
    ])

    result = _service(runner).check(
        RepositoryRecord(id="repo-1", url=REPO_URL),
        ResolvedCredentials(username="oauth2", password=secret, source="own"),
    )

    assert result.ok is False
    assert result.error == "Could not resolve HEAD: fatal: bad password ***"


def test_check_reports_timeout() -> None:
    runner = FakeRunner([subprocess.TimeoutExpired(cmd=["git", "ls-remote"], timeout=30)])

    result = _service(runner).check(
        RepositoryRecord(id="repo-1", url=REPO_URL), ResolvedCredentials()
    )

    assert result.ok is False
    assert result.error == "git command timed out after 30s"


def test_check_reports_configured_timeout() -> None:
    runner = FakeRunner([subprocess.TimeoutExpired(cmd=["git", "ls-remote"], timeout=12.5)])

    result = _service(runner, timeout_seconds=12.5).check(
        RepositoryRecord(id="repo-1", url=REPO_URL), ResolvedCredentials()
    )

    assert result.ok is False
    assert result.error == "git command timed out after 12.5s"


def test_check_reports_unexpected_log_output() -> None:
    runner = FakeRunner([_head_results()[0], _ok(), _ok(), _ok("not-a-formatted-log")])

    result = _service(runner).check(
        RepositoryRecord(id="repo-1", url=REPO_URL), ResolvedCredentials()
    )

    assert result.ok is False
    assert "unexpected git log output" in (result.error or "")


def test_run_git_replaces_invalid_utf8_output() -> None:
    result = _run_git(
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'caf\\xe9')"],
        dict(os.environ),
        None,
        timeout_seconds=30.0,
    )

    assert result.returncode == 0
    assert result.stdout == "caf�"
