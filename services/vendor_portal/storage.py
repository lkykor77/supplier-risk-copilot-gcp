"""Tenant-scoped Cloud Storage V4 Signed URL minting."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol
from urllib.parse import urlencode

from .models import MAX_UPLOAD_BYTES, ValidatedUpload

SIGNED_URL_TTL_MINUTES = 15


@dataclass(frozen=True)
class SignedUploadTarget:
    gcs_uri: str
    object_path: str
    upload_url: str
    method: str
    required_headers: dict[str, str]
    expires_in_seconds: int


def build_tenant_object_path(tenant_id: str, submission_id: str, doc_id: str, safe_filename: str) -> str:
    """Build canonical tenant-isolated GCS object path."""
    return f"tenants/{tenant_id}/submissions/{submission_id}/{doc_id}_{safe_filename}"


class SignedUrlSigner(Protocol):
    def create_upload_url(
        self,
        tenant_id: str,
        submission_id: str,
        doc_id: str,
        upload: ValidatedUpload,
    ) -> SignedUploadTarget:
        ...


class GcsSignedUrlSigner:
    """Production GCS V4 Signed URL signer using sa-vendor-portal IAM SignBlob."""

    def __init__(self, bucket_name: str, service_account_email: str | None = None) -> None:
        from google.cloud import storage  # type: ignore[import-not-found]

        self._bucket_name = bucket_name
        self._service_account_email = service_account_email
        self._client = storage.Client()

    def create_upload_url(
        self,
        tenant_id: str,
        submission_id: str,
        doc_id: str,
        upload: ValidatedUpload,
    ) -> SignedUploadTarget:
        object_path = build_tenant_object_path(tenant_id, submission_id, doc_id, upload.safe_filename)
        bucket = self._client.bucket(self._bucket_name)
        blob = bucket.blob(object_path)

        headers = {
            "Content-Type": upload.content_type,
            "x-goog-content-length-range": f"1,{MAX_UPLOAD_BYTES}",
            "x-goog-meta-tenant-id": tenant_id,
            "x-goog-meta-submission-id": submission_id,
            "x-goog-meta-document-id": doc_id,
        }

        kwargs: dict = {
            "version": "v4",
            "expiration": timedelta(minutes=SIGNED_URL_TTL_MINUTES),
            "method": "PUT",
            "content_type": upload.content_type,
            "headers": headers,
        }
        if self._service_account_email:
            kwargs["service_account_email"] = self._service_account_email

        url = blob.generate_signed_url(**kwargs)
        return SignedUploadTarget(
            gcs_uri=f"gs://{self._bucket_name}/{object_path}",
            object_path=object_path,
            upload_url=url,
            method="PUT",
            required_headers=headers,
            expires_in_seconds=SIGNED_URL_TTL_MINUTES * 60,
        )


class MockSignedUrlSigner:
    """Deterministic offline signer for local development and unit tests."""

    def __init__(self, bucket_name: str = "supplier-risk-raw-docs-eu-central2") -> None:
        self._bucket_name = bucket_name

    def create_upload_url(
        self,
        tenant_id: str,
        submission_id: str,
        doc_id: str,
        upload: ValidatedUpload,
    ) -> SignedUploadTarget:
        object_path = build_tenant_object_path(tenant_id, submission_id, doc_id, upload.safe_filename)
        headers = {
            "Content-Type": upload.content_type,
            "x-goog-content-length-range": f"1,{MAX_UPLOAD_BYTES}",
            "x-goog-meta-tenant-id": tenant_id,
            "x-goog-meta-submission-id": submission_id,
            "x-goog-meta-document-id": doc_id,
        }
        qs = urlencode({"X-Goog-Algorithm": "GOOG4-RSA-SHA256", "X-Goog-Expires": SIGNED_URL_TTL_MINUTES * 60})
        return SignedUploadTarget(
            gcs_uri=f"gs://{self._bucket_name}/{object_path}",
            object_path=object_path,
            upload_url=f"https://storage.googleapis.com/{self._bucket_name}/{object_path}?{qs}",
            method="PUT",
            required_headers=headers,
            expires_in_seconds=SIGNED_URL_TTL_MINUTES * 60,
        )
