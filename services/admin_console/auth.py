"""Server-side authentication & RBAC for the Admin Review Console (IAP, Identity Platform, or Demo)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal, Protocol


class AdminAuthError(PermissionError):
    """Raised when an Admin Console request lacks valid reviewer/admin authentication."""


@dataclass(frozen=True)
class ReviewerContext:
    """Server-verified internal reviewer/admin identity (never taken from request bodies)."""

    actor_id: str
    email: str
    role: Literal["reviewer", "admin"]
    allowed_vendor_ids: frozenset[str] | None = None

    def assert_vendor_access(self, vendor_id: str) -> None:
        if self.allowed_vendor_ids is not None and vendor_id not in self.allowed_vendor_ids:
            raise PermissionError(f"Reviewer '{self.actor_id}' is not authorized for vendor '{vendor_id}'.")


class AdminAuthenticator(Protocol):
    def authenticate(
        self,
        authorization_header: str | None,
        iap_jwt_header: str | None = None,
        iap_email_header: str | None = None,
    ) -> ReviewerContext: ...


def _extract_bearer(authorization_header: str | None) -> str:
    if not authorization_header:
        raise AdminAuthError("Missing Authorization Bearer token.")
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AdminAuthError("Authorization header must use Bearer token format.")
    return parts[1].strip()


class DemoAdminAuthenticator:
    """Demo-mode server-side token verifier for Free Trial dev (still enforces Bearer auth & scoped RBAC)."""

    DEFAULT_TOKENS: dict[str, ReviewerContext] = {
        "demo-admin-token": ReviewerContext(
            actor_id="admin-kate",
            email="kate@company.eu",
            role="admin",
            allowed_vendor_ids=None,
        ),
        "demo-reviewer-nordic-token": ReviewerContext(
            actor_id="reviewer-tom",
            email="tom@company.eu",
            role="reviewer",
            allowed_vendor_ids=frozenset({"11111111-1111-1111-1111-111111111111"}),
        ),
    }

    def __init__(self, tokens: dict[str, ReviewerContext] | None = None) -> None:
        self._tokens = dict(self.DEFAULT_TOKENS if tokens is None else tokens)

    @classmethod
    def from_env(cls) -> "DemoAdminAuthenticator":
        tokens: dict[str, ReviewerContext] = {}
        admin_tok = os.getenv("ADMIN_DEMO_TOKEN", "").strip()
        reviewer_tok = os.getenv("REVIEWER_NORDIC_DEMO_TOKEN", "").strip()
        if admin_tok:
            tokens[admin_tok] = cls.DEFAULT_TOKENS["demo-admin-token"]
        if reviewer_tok:
            tokens[reviewer_tok] = cls.DEFAULT_TOKENS["demo-reviewer-nordic-token"]
        # Fail closed on Cloud Run unless rotated env tokens are provided or static tokens are explicitly enabled.
        is_cloud_run = bool(os.getenv("K_SERVICE"))
        allow_static = os.getenv("ALLOW_STATIC_DEMO_TOKENS", "false").lower() == "true"
        if not tokens and (not is_cloud_run or allow_static):
            return cls(cls.DEFAULT_TOKENS)
        return cls(tokens)

    def authenticate(
        self,
        authorization_header: str | None,
        iap_jwt_header: str | None = None,
        iap_email_header: str | None = None,
    ) -> ReviewerContext:
        token = _extract_bearer(authorization_header)
        ctx = self._tokens.get(token)
        if ctx is None:
            raise AdminAuthError("Invalid or unauthorized admin bearer token.")
        return ctx


class IdentityPlatformAdminAuthenticator:
    """Production verifier using Firebase Admin / Google Cloud Identity Platform custom claims."""

    def __init__(self) -> None:
        import firebase_admin  # type: ignore[import-not-found]
        from firebase_admin import auth as fb_auth  # type: ignore[import-not-found]

        if not firebase_admin._apps:
            firebase_admin.initialize_app()
        self._fb_auth = fb_auth

    def authenticate(
        self,
        authorization_header: str | None,
        iap_jwt_header: str | None = None,
        iap_email_header: str | None = None,
    ) -> ReviewerContext:
        token = _extract_bearer(authorization_header)
        try:
            claims = self._fb_auth.verify_id_token(token, check_revoked=True)
        except Exception as exc:  # pragma: no cover - requires live GCP Identity Platform
            raise AdminAuthError(f"Invalid Identity Platform token: {exc}") from exc

        role = claims.get("role")
        if role not in {"reviewer", "admin"}:
            raise AdminAuthError("Token does not carry 'reviewer' or 'admin' role claim.")
        email = str(claims.get("email") or "")
        actor_id = str(claims.get("uid") or claims.get("sub") or email)
        allowed_raw = claims.get("allowed_vendor_ids")
        allowed = frozenset(allowed_raw) if isinstance(allowed_raw, list) else None
        return ReviewerContext(actor_id=actor_id, email=email, role=role, allowed_vendor_ids=allowed)


class IapAdminAuthenticator:
    """Enterprise verifier validating Google Cloud Identity-Aware Proxy (IAP) signed JWT assertions."""

    def __init__(self, iap_audience: str) -> None:
        if not iap_audience:
            raise ValueError("IAP_AUDIENCE is required when ADMIN_AUTH_MODE=iap.")
        self._audience = iap_audience

    def authenticate(
        self,
        authorization_header: str | None,
        iap_jwt_header: str | None = None,
        iap_email_header: str | None = None,
    ) -> ReviewerContext:
        if not iap_jwt_header:
            raise AdminAuthError("Missing X-Goog-IAP-JWT-Assertion header.")
        try:
            from google.auth.transport import requests as g_requests  # type: ignore[import-not-found]
            from google.oauth2 import id_token  # type: ignore[import-not-found]

            decoded = id_token.verify_token(
                iap_jwt_header,
                g_requests.Request(),
                audience=self._audience,
                certs_url="https://www.gstatic.com/iap/verify/public_key",
            )
        except Exception as exc:  # pragma: no cover - requires live IAP JWT
            raise AdminAuthError(f"IAP JWT verification failed: {exc}") from exc

        email = str(decoded.get("email") or "")
        sub = str(decoded.get("sub") or email)
        if not email:
            raise AdminAuthError("Verified IAP assertion missing email claim.")
        return ReviewerContext(actor_id=email, email=email, role="admin", allowed_vendor_ids=None)


def build_admin_authenticator() -> AdminAuthenticator:
    mode = os.getenv("ADMIN_AUTH_MODE", "demo").strip().lower()
    if mode == "iap":
        return IapAdminAuthenticator(os.getenv("IAP_AUDIENCE", ""))
    if mode == "identity_platform":
        return IdentityPlatformAdminAuthenticator()
    return DemoAdminAuthenticator.from_env()
