"""Origin and Sec-Fetch-Site checks for cookie-authenticated unsafe requests."""
from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import HTTPException, Request


def normalize_origin(value: str, *, allow_path: bool = False) -> str | None:
    """Return scheme://host[:port] for value, or None unless value is an http(s) origin (or URL with allow_path)."""
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or parts.hostname is None or parts.username or parts.password:
        return None
    if not allow_path and (parts.path not in {"", "/"} or parts.query or parts.fragment):
        return None
    default_port = 443 if parts.scheme == "https" else 80
    host = parts.hostname.lower()
    if port is None or port == default_port:
        return f"{parts.scheme}://{host}"
    return f"{parts.scheme}://{host}:{port}"


def is_same_origin_request(request: Request, canonical_origin: str | None) -> bool:
    """Return whether an unsafe cookie-authenticated request comes from the operator's own origin."""
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None and fetch_site.strip() != "same-origin":
        return False
    provided = request.headers.getlist("origin")
    if len(provided) != 1:
        return False
    expected = canonical_origin or normalize_origin(str(request.base_url))
    candidate = normalize_origin(provided[0])
    return expected is not None and candidate == expected


def require_same_origin(request: Request, canonical_origin: str | None) -> None:
    """Raise 403 cross_origin_forbidden unless the request passes the same-origin check."""
    if not is_same_origin_request(request, canonical_origin):
        raise HTTPException(status_code=403, detail="cross_origin_forbidden")
