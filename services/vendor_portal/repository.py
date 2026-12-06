"""Tenant-scoped data repository (PostgreSQL RLS + In-Memory reference store)."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from typing import Iterator, Protocol

from .models import DocumentRecord, FollowUpQuestion, Submission, Vendor


class NotFoundError(LookupError):
    """Raised when a resource does not exist within the caller's tenant boundary."""


class VendorRepository(Protocol):
    def get_vendor(self, tenant_id: str) -> Vendor: ...
    def list_submissions(self, tenant_id: str) -> list[Submission]: ...
    def get_submission(self, tenant_id: str, submission_id: str) -> Submission: ...
    def create_submission(self, tenant_id: str, submission_type: str, notes: str = "") -> Submission: ...
    def update_submission_status(self, tenant_id: str, submission_id: str, status: str) -> Submission: ...
    def create_document(
        self,
        tenant_id: str,
        submission_id: str,
        doc_id: str,
        original_filename: str,
        content_type: str,
        size_bytes: int,
        gcs_uri: str,
    ) -> DocumentRecord: ...
    def list_documents(self, tenant_id: str, submission_id: str) -> list[DocumentRecord]: ...
    def get_document(self, tenant_id: str, submission_id: str, doc_id: str) -> DocumentRecord: ...
    def update_document_scan(
        self,
        tenant_id: str,
        submission_id: str,
        doc_id: str,
        scan_status: str,
        scan_detail: str,
        ingest_status: str,
    ) -> DocumentRecord: ...
    def list_open_approved_follow_ups(self, tenant_id: str) -> list[FollowUpQuestion]: ...


class InMemoryVendorRepository:
    """In-memory repository mirroring PostgreSQL RLS rules for offline dev & unit tests."""

    def __init__(self) -> None:
        self.vendors: dict[str, Vendor] = {}
        self.submissions: dict[str, Submission] = {}
        self.documents: dict[str, DocumentRecord] = {}
        self.follow_ups: dict[str, FollowUpQuestion] = {}

    def seed_vendor(self, vendor: Vendor) -> None:
        self.vendors[vendor.id] = vendor

    def seed_follow_up(self, follow_up: FollowUpQuestion) -> None:
        self.follow_ups[follow_up.id] = follow_up

    def get_vendor(self, tenant_id: str) -> Vendor:
        vendor = self.vendors.get(tenant_id)
        if not vendor:
            raise NotFoundError("Vendor tenant not found.")
        return vendor

    def list_submissions(self, tenant_id: str) -> list[Submission]:
        return [s for s in self.submissions.values() if s.tenant_id == tenant_id]

    def get_submission(self, tenant_id: str, submission_id: str) -> Submission:
        sub = self.submissions.get(submission_id)
        # Return 404 (not 403) when owned by another tenant to prevent ID enumeration
        if not sub or sub.tenant_id != tenant_id:
            raise NotFoundError("Submission not found.")
        return sub

    def create_submission(self, tenant_id: str, submission_type: str, notes: str = "") -> Submission:
        self.get_vendor(tenant_id)
        existing = self.list_submissions(tenant_id)
        next_ver = max((s.version_number for s in existing), default=0) + 1
        sub = Submission(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            submission_type=submission_type,
            version_number=next_ver,
            notes=notes.strip(),
            status="UPLOADING",
        )
        self.submissions[sub.id] = sub
        return sub

    def update_submission_status(self, tenant_id: str, submission_id: str, status: str) -> Submission:
        sub = self.get_submission(tenant_id, submission_id)
        sub.status = status
        return sub

    def create_document(
        self,
        tenant_id: str,
        submission_id: str,
        doc_id: str,
        original_filename: str,
        content_type: str,
        size_bytes: int,
        gcs_uri: str,
    ) -> DocumentRecord:
        self.get_submission(tenant_id, submission_id)
        doc = DocumentRecord(
            id=doc_id,
            tenant_id=tenant_id,
            submission_id=submission_id,
            original_filename=original_filename,
            content_type=content_type,
            size_bytes=size_bytes,
            gcs_uri=gcs_uri,
        )
        self.documents[doc.id] = doc
        return doc

    def list_documents(self, tenant_id: str, submission_id: str) -> list[DocumentRecord]:
        self.get_submission(tenant_id, submission_id)
        return [
            d
            for d in self.documents.values()
            if d.tenant_id == tenant_id and d.submission_id == submission_id
        ]

    def get_document(self, tenant_id: str, submission_id: str, doc_id: str) -> DocumentRecord:
        doc = self.documents.get(doc_id)
        if not doc or doc.tenant_id != tenant_id or doc.submission_id != submission_id:
            raise NotFoundError("Document not found.")
        return doc

    def update_document_scan(
        self,
        tenant_id: str,
        submission_id: str,
        doc_id: str,
        scan_status: str,
        scan_detail: str,
        ingest_status: str,
    ) -> DocumentRecord:
        doc = self.get_document(tenant_id, submission_id, doc_id)
        doc.scan_status = scan_status
        doc.scan_detail = scan_detail
        doc.ingest_status = ingest_status
        return doc

    def list_open_approved_follow_ups(self, tenant_id: str) -> list[FollowUpQuestion]:
        """Mirrors RLS policy: ONLY returns tenant's own, human-approved, open follow-ups."""
        return [
            f
            for f in self.follow_ups.values()
            if f.tenant_id == tenant_id and f.approved_for_vendor and f.status == "OPEN"
        ]


@contextmanager
def rls_postgres_session(conn, tenant_id: str) -> Iterator[object]:
    """Helper for Cloud SQL psycopg connections: binds app.current_tenant_id inside a transaction.

    Usage in production PostgreSQL repository:
        with rls_postgres_session(conn, ctx.tenant_id) as cur:
            cur.execute("SELECT * FROM submissions ORDER BY created_at DESC")
    """
    with conn.cursor() as cur:
        cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant_id,))
        yield cur
    conn.commit()
