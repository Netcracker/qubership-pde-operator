from __future__ import annotations

import re
from urllib.parse import urlsplit

HEADS_PREFIX = "refs/heads/"

_SCP_LIKE_SSH_RE = re.compile(r"^[^-@\s/:][^@\s/:]*@[^:\s/]+:\S+$")


def is_ssh_url(url: str) -> bool:
    return url.startswith("ssh://") or _SCP_LIKE_SSH_RE.match(url) is not None


def validate_repository_url(raw: str, *, require_path: bool = True) -> str:
    url = raw.strip()
    if not url:
        raise ValueError("url must not be empty")
    if url.startswith("-"):
        raise ValueError("url must not start with '-'")
    if _SCP_LIKE_SSH_RE.match(url):
        return url
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https", "ssh"}:
        raise ValueError("url must use http://, https://, ssh://, or the git@host:path form")
    if not parsed.hostname:
        raise ValueError("url must include a host")
    if scheme in {"http", "https"} and (parsed.username is not None or parsed.password is not None):
        raise ValueError("url must not embed credentials; use the username and password fields")
    if scheme == "ssh" and parsed.password is not None:
        raise ValueError("url must not embed a password")
    if require_path and not parsed.path.strip("/"):
        raise ValueError("url must include a repository path")
    return url


def normalize_ref(raw: str | None) -> str | None:
    if raw is None:
        return None
    ref = raw.strip()
    if not ref:
        return None
    if ref.startswith(HEADS_PREFIX):
        ref = ref[len(HEADS_PREFIX):]
        if not ref:
            raise ValueError("ref must name a branch")
    if any(ch.isspace() for ch in ref):
        raise ValueError("ref must be a branch name without whitespace")
    return ref


def validate_credential_fields(
    *,
    url: str,
    username: str | None,
    password: str | None,
    ssh_private_key: str | None,
    require_credentials: bool,
) -> None:
    if is_ssh_url(url):
        if username or password:
            raise ValueError("SSH URLs use ssh_private_key, not username and password")
        if require_credentials and not ssh_private_key:
            raise ValueError("ssh_private_key is required for an SSH URL")
        return
    if ssh_private_key:
        raise ValueError("HTTP(S) URLs use username and password, not ssh_private_key")
    if password and not username:
        raise ValueError("username is required when password is set")
    if username and not password:
        raise ValueError("password is required when username is set")
    if require_credentials and not password:
        raise ValueError("username and password are required for an HTTP(S) URL")
