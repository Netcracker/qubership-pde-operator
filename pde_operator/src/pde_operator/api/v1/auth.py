from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from pde_operator.auth import passwords
from pde_operator.auth.oidc import (
    FLOW_COOKIE_NAME,
    OIDC_NOT_CONFIGURED_ERROR,
    OidcError,
    OidcFlow,
    build_redirect_uri,
    clear_flow_cookie,
    create_flow_token,
    login_error_redirect,
    oidc_login_failed_redirect,
    set_flow_cookie,
    verify_flow_token,
)
from pde_operator.auth.origin import require_same_origin
from pde_operator.auth.return_path import sanitize_return_path
from pde_operator.auth.sessions import (
    PROVIDER_LOCAL,
    PROVIDER_OIDC,
    clear_session_cookie,
    create_session_token,
    session_from_request,
    set_session_cookie,
)
from pde_operator.auth.state import state_from_request
from pde_operator.schemas.auth import CanWriteRequest, CanWriteResult, Identity, LoginRequest, LoginResult
from pde_operator.utils.auth_utils import AuthUtils
from pde_operator.utils.depend_utils import DependUtils

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=Identity)
async def auth_me(request: Request) -> Identity:
    """Return the session identity; a request without a valid session returns 401."""
    session = session_from_request(request)
    if session is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    return Identity(username=session.username, canWrite=session.can_write, provider=session.provider)


@router.post("/login", response_model=LoginResult)
async def auth_login(body: LoginRequest, request: Request, response: Response) -> LoginResult:
    """Verify the local admin credentials and set the session cookie."""
    state = state_from_request(request)
    username_matches = AuthUtils.tokens_equal(body.username, state.admin_username)
    password_hash = state.password_hash if username_matches else state.dummy_hash
    password_matches = await run_in_threadpool(passwords.verify_password, body.password, password_hash)
    if not (username_matches and password_matches):
        raise HTTPException(status_code=401, detail="invalid_credentials")
    token = create_session_token(state=state, username=state.admin_username, provider=PROVIDER_LOCAL, can_write=True)
    set_session_cookie(response, token=token, state=state)
    return LoginResult(
        username=state.admin_username,
        canWrite=True,
        provider=PROVIDER_LOCAL,
        returnTo=sanitize_return_path(body.returnTo),
    )


@router.post("/logout", status_code=204)
async def auth_logout(request: Request, response: Response) -> None:
    """Clear the session cookie; every request must pass the same-origin check."""
    state = state_from_request(request)
    require_same_origin(request, state.canonical_origin)
    clear_session_cookie(response)


@router.post("/can-write", response_model=CanWriteResult, dependencies=[Depends(DependUtils.require_principal)])
async def auth_can_write(body: CanWriteRequest, request: Request) -> CanWriteResult:
    """Return whether the username or one of the groups is on the writer allowlist."""
    state = state_from_request(request)
    username = body.username.strip()
    groups = tuple(group.strip() for group in body.groups if group.strip())
    return CanWriteResult(canWrite=state.can_write_for(username, groups))


@router.get("/login/oidc")
async def auth_login_oidc(request: Request) -> RedirectResponse:
    """Start the OIDC authorization code flow, or send the browser back with a not-configured error."""
    state = state_from_request(request)
    if not state.oidc_enabled:
        return login_error_redirect(OIDC_NOT_CONFIGURED_ERROR)
    flow = OidcFlow(
        state=secrets.token_urlsafe(32),
        nonce=secrets.token_urlsafe(32),
        code_verifier=secrets.token_urlsafe(48),
        return_to=sanitize_return_path(request.query_params.get("returnTo")),
    )
    api_prefix = request.app.state.settings.api_prefix
    try:
        url = await request.app.state.oidc.authorization_url(redirect_uri=build_redirect_uri(state, request, api_prefix), flow=flow)
    except OidcError:
        return oidc_login_failed_redirect(api_prefix)
    response = RedirectResponse(url=url, status_code=302)
    set_flow_cookie(response, token=create_flow_token(state, flow), state=state, api_prefix=api_prefix)
    return response


@router.get("/callback")
async def auth_callback(request: Request) -> RedirectResponse:
    """Complete the OIDC flow: validate the callback, mint the session cookie, and return to the UI."""
    state = state_from_request(request)
    api_prefix = request.app.state.settings.api_prefix
    flow = verify_flow_token(request.cookies.get(FLOW_COOKIE_NAME, ""), state)
    params = request.query_params
    if flow is None or not state.oidc_enabled or params.get("error") is not None:
        return oidc_login_failed_redirect(api_prefix)
    if not AuthUtils.tokens_equal(params.get("state", ""), flow.state):
        return oidc_login_failed_redirect(api_prefix)
    code = params.get("code")
    if not code:
        return oidc_login_failed_redirect(api_prefix)
    try:
        identity = await request.app.state.oidc.complete_login(
            code=code,
            nonce=flow.nonce,
            code_verifier=flow.code_verifier,
            redirect_uri=build_redirect_uri(state, request, api_prefix),
        )
    except OidcError:
        return oidc_login_failed_redirect(api_prefix)
    token = create_session_token(
        state=state,
        username=identity.username,
        provider=PROVIDER_OIDC,
        can_write=state.can_write_for(identity.username, identity.groups),
    )
    response = RedirectResponse(url=flow.return_to, status_code=303)
    set_session_cookie(response, token=token, state=state)
    clear_flow_cookie(response, api_prefix=api_prefix)
    return response
