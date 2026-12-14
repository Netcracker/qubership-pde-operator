"""Validation of the post-login return path."""
from __future__ import annotations

from urllib.parse import unquote

UI_ROOT = "/ui"
UI_LOGIN_PATH = f"{UI_ROOT}/login"
DEFAULT_RETURN_PATH = "/ui/"


def sanitize_return_path(value: str | None) -> str:
    """Return value when it is a UI path the browser may be sent to, otherwise the UI root."""
    if not value or not value.startswith("/") or value.startswith("//"):
        return DEFAULT_RETURN_PATH
    path = value.split("?", 1)[0].split("#", 1)[0]
    decoded = unquote(path)
    if any(ch in decoded for ch in "\\\r\n\t") or ".." in decoded.split("/"):
        return DEFAULT_RETURN_PATH
    if path != UI_ROOT and not path.startswith(UI_ROOT + "/"):
        return DEFAULT_RETURN_PATH
    if path == UI_LOGIN_PATH or path.startswith(UI_LOGIN_PATH + "/"):
        return DEFAULT_RETURN_PATH
    return path
