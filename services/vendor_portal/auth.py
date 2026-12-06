"""Authentication & Tenant Context extraction (Google Cloud Identity Platform)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class AuthError(PermissionError):
    """Raised when an auth token is missing, invalid, or lacks vendor tenant claims."""


@dataclass(frozen=True)
class TenantContext:
    """Verified identity extracted strictly from the server-validated JWT."""

    user_id: str
    email: str
    tenant_id: str
    role: str = "vendor"


class TokenVerifier(Protocol):
    def verify_bearer_token(self, authorization_header: str | None) -> TenantContext:
        ...


def _extract_bearer(authorization_header: str | None) -> str:
    if not authorization_header:
        raise AuthError("Missing Authorization header.")
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthError("Authorization header must use Bearer token format.")
    return parts[1].strip()


def _build_context_from_claims(claims: dict) -> TenantContext:
    role = claims.get("role")
    tenant_id = claims.get("tenant_id")
    uid = claims.get("uid") or claims.get("sub")
    email = claims.get("email", "")

    if role != "vendor":
        raise AuthError("Token does not carry required 'vendor' role claim.")
    if not tenant_id or not isinstance(tenant_id, str):
        raise AuthError("Token is missing required 'tenant_id' claim.")
    if not uid or not isinstance(uid, str):
        raise AuthError("Token is missing subject/uid claim.")

    return TenantContext(user_id=uid, email=email, tenant_id=tenant_id, role=role)


class IdentityPlatformVerifier:
    """Production verifier backed by Firebase Admin / GCP Identity Platform."""

    def __init__(self) -> None:
        import firebase_admin  # type: ignore[import-not-found]
        from firebase_admin import auth as fb_auth  # type: ignore[import-not-found]

        if not firebase_admin._apps:
            firebase_admin.initialize_app()
        self._fb_auth = fb_auth

    def verify_bearer_token(self, authorization_header: str | None) -> TenantContext:
        token = _extract_bearer(authorization_header)
        try:
            decoded = self._fb_auth.verify_id_token(token, check_revoked=True)
        except Exception as exc:  # pragma: no cover - requires live GCP Identity Platform
            raise AuthError(f"Invalid or revoked Identity Platform token: {exc}") from exc
        return _build_context_from_claims(decoded)


class LocalDemoTokenVerifier:
    """Offline demo/test verifier mapping static demo tokens to verified TenantContext."""

    def __init__(self, token_claims: dict[str, dict]) -> None:
        self._token_claims = dict(token_claims)

    def verify_bearer_token(self, authorization_header: str | None) -> TenantContext:
        token = _extract_bearer(authorization_header)
        claims = self._token_claims.get(token)
        if claims is None:
            raise AuthError("Unrecognized demo bearer token.")
        return _build_context_from_claims(claims)
