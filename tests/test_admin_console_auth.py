"""Unit tests for Admin Console server-side authentication, RBAC, and non-spoofable audit identity."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from services.admin_console.auth import (
    AdminAuthError,
    DemoAdminAuthenticator,
    IapAdminAuthenticator,
)

VENDOR_NORDIC = "11111111-1111-1111-1111-111111111111"
VENDOR_BALTIC = "22222222-2222-2222-2222-222222222222"


class AdminConsoleAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.auth = DemoAdminAuthenticator()

    def test_unauthenticated_and_invalid_tokens_are_rejected(self) -> None:
        with self.assertRaises(AdminAuthError):
            self.auth.authenticate(None)
        with self.assertRaises(AdminAuthError):
            self.auth.authenticate("Basic abc123")
        with self.assertRaises(AdminAuthError):
            self.auth.authenticate("Bearer demo-nordiccloud-token")  # Vendor token must NOT access Admin Console

    def test_admin_token_resolves_verified_server_identity(self) -> None:
        ctx = self.auth.authenticate("Bearer demo-admin-token")
        self.assertEqual(ctx.actor_id, "admin-kate")
        self.assertEqual(ctx.role, "admin")
        self.assertIsNone(ctx.allowed_vendor_ids)
        # Global admin can access both vendors
        ctx.assert_vendor_access(VENDOR_NORDIC)
        ctx.assert_vendor_access(VENDOR_BALTIC)

    def test_scoped_reviewer_cannot_access_unassigned_vendor(self) -> None:
        ctx = self.auth.authenticate("Bearer demo-reviewer-nordic-token")
        self.assertEqual(ctx.actor_id, "reviewer-tom")
        self.assertEqual(ctx.role, "reviewer")
        ctx.assert_vendor_access(VENDOR_NORDIC)
        with self.assertRaises(PermissionError):
            ctx.assert_vendor_access(VENDOR_BALTIC)

    def test_iap_authenticator_requires_audience_and_signed_assertion(self) -> None:
        with self.assertRaises(ValueError):
            IapAdminAuthenticator("")
        iap = IapAdminAuthenticator("/projects/123/global/backendServices/456")
        with self.assertRaises(AdminAuthError):
            iap.authenticate(None, iap_jwt_header=None)

    def test_cloud_run_rejects_static_demo_tokens_unless_rotated_via_env(self) -> None:
        with patch.dict(os.environ, {"K_SERVICE": "admin-console"}, clear=True):
            cloud_auth = DemoAdminAuthenticator.from_env()
            with self.assertRaises(AdminAuthError):
                cloud_auth.authenticate("Bearer demo-admin-token")

        with patch.dict(
            os.environ,
            {"K_SERVICE": "admin-console", "ADMIN_DEMO_TOKEN": "rotated-secret-tok-99"},
            clear=True,
        ):
            rotated_auth = DemoAdminAuthenticator.from_env()
            ctx = rotated_auth.authenticate("Bearer rotated-secret-tok-99")
            self.assertEqual(ctx.actor_id, "admin-kate")
            with self.assertRaises(AdminAuthError):
                rotated_auth.authenticate("Bearer demo-admin-token")


if __name__ == "__main__":
    unittest.main()
