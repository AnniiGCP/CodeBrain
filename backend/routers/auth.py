"""
routers/auth.py
---------------
Authentication endpoints:
  - GET  /me               — Return current authenticated user profile
  - POST /logout           — Clear session cookie
  - POST /auth/dev-login   — Development / test helper to create/log into a user
"""
from __future__ import annotations

import logging
from typing import Optional
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import (
    GITHUB_OAUTH_AUTHORIZE_URL,
    GITHUB_OAUTH_TOKEN_URL,
    GITHUB_USER_API_URL,
    SESSION_COOKIE_NAME,
    create_session_token,
    get_current_user,
    set_user_github_token,
)
from database import get_db
from models import User

logger = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])

GITHUB_OAUTH_SCOPES = "repo,workflow"


# ── Response / Request Models ─────────────────────────────────────────────────

class UserProfileResponse(BaseModel):
    id: str
    github_id: str
    github_username: str
    github_avatar_url: Optional[str] = None
    created_at: str


class DevLoginRequest(BaseModel):
    github_id: str = Field(..., description="GitHub User ID (e.g. '123456')")
    github_username: str = Field(..., description="GitHub Username (e.g. 'octocat')")
    github_avatar_url: Optional[str] = None


class LoginResponse(BaseModel):
    user: UserProfileResponse
    token: str
    message: str


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/me", response_model=UserProfileResponse, summary="Get current user profile")
def get_me(current_user: User = Depends(get_current_user)):
    """Return profile metadata for the authenticated user."""
    return UserProfileResponse(
        id=current_user.id,
        github_id=current_user.github_id,
        github_username=current_user.github_username,
        github_avatar_url=current_user.github_avatar_url,
        created_at=current_user.created_at.isoformat() if current_user.created_at else "",
    )


@router.post("/logout", summary="Log out and clear session cookie")
def logout(response: Response):
    """Clear session cookie to log out."""
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
    )
    return {"status": "logged_out", "message": "Successfully logged out."}


@router.post("/auth/dev-login", response_model=LoginResponse, summary="Dev / Test login endpoint")
def dev_login(
    body: DevLoginRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    """
    Development and testing endpoint to create or retrieve a User and issue a session token.
    Sets httpOnly session_token cookie and returns the token in the response.
    """
    user = db.query(User).filter(User.github_id == body.github_id).first()
    if not user:
        user = User(
            github_id=body.github_id,
            github_username=body.github_username,
            github_avatar_url=body.github_avatar_url,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    else:
        # Update username/avatar if changed
        user.github_username = body.github_username
        if body.github_avatar_url:
            user.github_avatar_url = body.github_avatar_url
        db.commit()
        db.refresh(user)

    token = create_session_token(user.id)

    # Set httpOnly cookie
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        max_age=86400 * 30,
        samesite="lax",
        secure=False,  # Allow http on localhost development
        path="/",
    )

    return LoginResponse(
        user=UserProfileResponse(
            id=user.id,
            github_id=user.github_id,
            github_username=user.github_username,
            github_avatar_url=user.github_avatar_url,
            created_at=user.created_at.isoformat() if user.created_at else "",
        ),
        token=token,
        message="Session created successfully.",
    )


# ── GitHub OAuth Endpoints ───────────────────────────────────────────────────

@router.get("/auth/github/login", summary="Initiate GitHub OAuth Login")
def github_login(
    redirect_uri: Optional[str] = None,
    state: Optional[str] = None,
):
    """
    Redirect the browser to GitHub's OAuth authorization page.
    Requests scopes: 'repo,workflow'.
    """
    import os
    client_id = os.environ.get("GITHUB_OAUTH_CLIENT_ID", "").strip()
    if not client_id or client_id.startswith("your_"):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                "GitHub OAuth is not configured. Please configure GITHUB_OAUTH_CLIENT_ID "
                "and GITHUB_OAUTH_CLIENT_SECRET in backend/.env from https://github.com/settings/developers"
            ),
        )

    callback_url = redirect_uri or os.environ.get(
        "GITHUB_OAUTH_REDIRECT_URI", "http://localhost:8000/auth/github/callback"
    )

    params = {
        "client_id": client_id,
        "redirect_uri": callback_url,
        "scope": GITHUB_OAUTH_SCOPES,
    }
    if state:
        params["state"] = state

    authorize_url = f"{GITHUB_OAUTH_AUTHORIZE_URL}?{urlencode(params)}"
    return RedirectResponse(url=authorize_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)


@router.get("/auth/github/callback", summary="GitHub OAuth Callback")
def github_callback(
    code: str = Query(..., description="Authorization code from GitHub"),
    state: Optional[str] = Query(None, description="Optional CSRF state parameter"),
    db: Session = Depends(get_db),
):
    """
    Handle GitHub OAuth callback:
      1. Exchange authorization code for GitHub access token.
      2. Fetch user profile from GitHub API (GET /user).
      3. Create or update User in DB.
      4. Encrypt and store the GitHub access token at rest.
      5. Establish session (sets httpOnly cookie).
      6. Redirect to frontend with session cookie.
    """
    import os
    client_id = os.environ.get("GITHUB_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GITHUB_OAUTH_CLIENT_SECRET", "").strip()
    frontend_url = os.environ.get("FRONTEND_URL", "http://localhost:5173").rstrip("/")

    if not client_id or not client_secret or client_id.startswith("your_"):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="GitHub OAuth credentials (CLIENT_ID / CLIENT_SECRET) are missing or set to placeholders.",
        )

    # 1. Exchange code for access token
    token_payload = {
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
    }
    redirect_uri = os.environ.get("GITHUB_OAUTH_REDIRECT_URI")
    if redirect_uri:
        token_payload["redirect_uri"] = redirect_uri

    headers = {"Accept": "application/json"}
    with httpx.Client(timeout=20) as client:
        token_resp = client.post(GITHUB_OAUTH_TOKEN_URL, json=token_payload, headers=headers)

    if not token_resp.is_success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to exchange GitHub authorization code: {token_resp.text}",
        )

    token_data = token_resp.json()
    access_token = token_data.get("access_token")
    if not access_token:
        error_desc = token_data.get("error_description", token_data.get("error", "Unknown error"))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"GitHub OAuth error: {error_desc}",
        )

    # 2. Fetch user profile from GitHub API
    gh_headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    with httpx.Client(timeout=20) as client:
        user_resp = client.get(GITHUB_USER_API_URL, headers=gh_headers)

    if not user_resp.is_success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to fetch GitHub user profile: {user_resp.text}",
        )

    user_info = user_resp.json()
    github_id = str(user_info["id"])
    github_username = user_info.get("login", f"user_{github_id}")
    github_avatar_url = user_info.get("avatar_url")

    # 3. Create or update User row in DB
    user = db.query(User).filter(User.github_id == github_id).first()
    if not user:
        user = User(
            github_id=github_id,
            github_username=github_username,
            github_avatar_url=github_avatar_url,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    else:
        user.github_username = github_username
        user.github_avatar_url = github_avatar_url

    # 4. Encrypt and store access token at rest
    set_user_github_token(user, access_token)
    db.commit()
    db.refresh(user)

    # 5. Establish session
    session_token = create_session_token(user.id)

    # 6. Redirect to frontend with httpOnly session cookie
    redirect_resp = RedirectResponse(url=frontend_url, status_code=status.HTTP_302_FOUND)
    redirect_resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        httponly=True,
        max_age=86400 * 30,
        samesite="lax",
        secure=False,
        path="/",
    )
    return redirect_resp
