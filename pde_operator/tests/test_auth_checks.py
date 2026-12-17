from urllib.parse import urlsplit

import pytest
from starlette.requests import Request

from pde_operator.auth.origin import is_same_origin_request
from pde_operator.auth.return_path import DEFAULT_RETURN_PATH, sanitize_return_path


def _request(headers: list[tuple[str, str]], url: str = "http://testserver/api/v1/runs") -> Request:
    parts = urlsplit(url)
    default_port = 443 if parts.scheme == "https" else 80
    scope = {
        "type": "http",
        "method": "POST",
        "path": parts.path,
        "scheme": parts.scheme,
        "server": (parts.hostname, parts.port or default_port),
        "root_path": "",
        "query_string": b"",
        "headers": [(key.lower().encode("latin-1"), value.encode("latin-1")) for key, value in headers],
    }
    return Request(scope)


@pytest.mark.parametrize(
    "headers",
    [
        [("Origin", "http://testserver")],
        [("Origin", "http://testserver:80")],
        [("Origin", "http://testserver"), ("Sec-Fetch-Site", "same-origin")],
        [("Origin", "http://TESTSERVER")],
    ],
)
def test_matching_origin_is_accepted(headers: list[tuple[str, str]]) -> None:
    assert is_same_origin_request(_request(headers), None) is True


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [("Origin", "null")],
        [("Origin", "https://testserver")],
        [("Origin", "http://evil.example.com")],
        [("Origin", "http://testserver"), ("Origin", "http://testserver")],
        [("Origin", "http://testserver"), ("Sec-Fetch-Site", "cross-site")],
        [("Sec-Fetch-Site", "same-origin")],
    ],
)
def test_missing_or_mismatched_origin_is_rejected(headers: list[tuple[str, str]]) -> None:
    assert is_same_origin_request(_request(headers), None) is False


def test_public_url_overrides_request_origin() -> None:
    request = _request([("Origin", "https://pde.example.com")])
    assert is_same_origin_request(request, "https://pde.example.com") is True
    plain = _request([("Origin", "http://testserver")])
    assert is_same_origin_request(plain, "https://pde.example.com") is False


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, DEFAULT_RETURN_PATH),
        ("", DEFAULT_RETURN_PATH),
        ("/ui", "/ui"),
        ("/ui/", "/ui/"),
        ("/ui/runs/123/info", "/ui/runs/123/info"),
        ("/ui/catalog?tag=x#frag", "/ui/catalog"),
        ("/ui/runs?q=100%2f", "/ui/runs"),
        ("https://evil.example.com/ui/", DEFAULT_RETURN_PATH),
        ("//evil.example.com/ui/", DEFAULT_RETURN_PATH),
        ("/api/v1/runs", DEFAULT_RETURN_PATH),
        ("/ui2", DEFAULT_RETURN_PATH),
        ("/ui/login", DEFAULT_RETURN_PATH),
        ("/ui/login?error=oidc_not_configured", DEFAULT_RETURN_PATH),
        ("/ui/login/extra", DEFAULT_RETURN_PATH),
        ("/ui/../api/v1/runs", DEFAULT_RETURN_PATH),
        ("/ui/%2e%2e/api", DEFAULT_RETURN_PATH),
        ("/ui/%2f..%2fapi", DEFAULT_RETURN_PATH),
        ("/ui\\evil", DEFAULT_RETURN_PATH),
    ],
)
def test_return_path_validation(value: str | None, expected: str) -> None:
    assert sanitize_return_path(value) == expected
