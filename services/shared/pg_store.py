"""Cloud SQL PostgreSQL repository shared by Vendor Portal & Admin Console (with RLS support)."""

from __future__ import annotations

import json
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from services.assessment_worker.models import AssessmentRun, Citation, ControlFinding
from services.assessment_worker.scoring import compute_assessment_scores, score_control
from services.vendor_portal.models import DocumentRecord, FollowUpQuestion, Submission, Vendor
from services.vendor_portal.repository import NotFoundError

NORDIC_ID = "11111111-1111-1111-1111-111111111111"
BALTIC_ID = "22222222-2222-2222-2222-222222222222"


def is_postgres_configured() -> bool:
    return bool(os.getenv("CLOUD_SQL_CONNECTION_NAME") or os.getenv("DATABASE_URL"))


@contextmanager
def get_pg_conn() -> Iterator[Any]:
    import psycopg  # type: ignore[import-not-found]

    db_url = os.getenv("DATABASE_URL")
    if db_url:
        conn = psycopg.connect(db_url)
    else:
        conn_name = os.environ["CLOUD_SQL_CONNECTION_NAME"]
        conn = psycopg.connect(
            host=f"/cloudsql/{conn_name}",
            dbname=os.getenv("DB_NAME", "supplier_risk"),
            user=os.getenv("DB_USER", "postgres"),
            password=os.environ["DB_PASSWORD"],
        )
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_demo_vendors_seeded() -> None:
    """Idempotently seed NordicCloud and BalticPay in dev Cloud SQL."""
    with get_pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO vendors (id, name, contact_email, status)
                VALUES (%s, %s, %s, 'ACTIVE'), (%s, %s, %s, 'ACTIVE')
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    NORDIC_ID,
                    "NordicCloud Sp. z o.o.",
                    "ciso@nordiccloud.eu",
                    BALTIC_ID,
                    "BalticPay S.A.",
                    "sec@balticpay.eu",
                ),
            )


class PostgresVendorRepository:
    """Production/Dev Cloud SQL implementation of VendorRepository with RLS tenant binding."""

    def __init__(self) -> None:
        ensure_demo_vendors_seeded()

    def _set_tenant(self, cur: Any, tenant_id: str) -> None:
        cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant_id,))

    def get_vendor(self, tenant_id: str) -> Vendor:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id::text, name, contact_email, status FROM vendors WHERE id = %s",
                    (tenant_id,),
                )
                row = cur.fetchone()
                if not row:
                    raise NotFoundError("Vendor tenant not found.")
                return Vendor(id=row[0], name=row[1], contact_email=row[2], status=row[3])

    def list_submissions(self, tenant_id: str) -> list[Submission]:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                self._set_tenant(cur, tenant_id)
                cur.execute(
                    """
                    SELECT id::text, tenant_id::text, submission_type, version_number, notes, status, created_at
                    FROM submissions WHERE tenant_id = %s ORDER BY created_at DESC
                    """,
                    (tenant_id,),
                )
                return [
                    Submission(
                        id=r[0],
                        tenant_id=r[1],
                        submission_type=r[2],
                        version_number=r[3],
                        notes=r[4],
                        status=r[5],
                        created_at=r[6].isoformat(),
                    )
                    for r in cur.fetchall()
                ]

    def get_submission(self, tenant_id: str, submission_id: str) -> Submission:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                self._set_tenant(cur, tenant_id)
                cur.execute(
                    """
                    SELECT id::text, tenant_id::text, submission_type, version_number, notes, status, created_at
                    FROM submissions WHERE id = %s AND tenant_id = %s
                    """,
                    (submission_id, tenant_id),
                )
                r = cur.fetchone()
                if not r:
                    raise NotFoundError("Submission not found.")
                return Submission(
                    id=r[0],
                    tenant_id=r[1],
                    submission_type=r[2],
                    version_number=r[3],
                    notes=r[4],
                    status=r[5],
                    created_at=r[6].isoformat(),
                )

    def create_submission(self, tenant_id: str, submission_type: str, notes: str = "") -> Submission:
        self.get_vendor(tenant_id)
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                self._set_tenant(cur, tenant_id)
                cur.execute(
                    "SELECT COALESCE(MAX(version_number), 0) + 1 FROM submissions WHERE tenant_id = %s",
                    (tenant_id,),
                )
                next_ver = int(cur.fetchone()[0])
                sub_id = str(uuid.uuid4())
                cur.execute(
                    """
                    INSERT INTO submissions (id, tenant_id, submission_type, version_number, notes, status)
                    VALUES (%s, %s, %s, %s, %s, 'UPLOADING')
                    RETURNING created_at
                    """,
                    (sub_id, tenant_id, submission_type, next_ver, notes.strip()),
                )
                created_at = cur.fetchone()[0].isoformat()
                return Submission(
                    id=sub_id,
                    tenant_id=tenant_id,
                    submission_type=submission_type,
                    version_number=next_ver,
                    notes=notes.strip(),
                    status="UPLOADING",
                    created_at=created_at,
                )

    def update_submission_status(self, tenant_id: str, submission_id: str, status: str) -> Submission:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                self._set_tenant(cur, tenant_id)
                cur.execute(
                    """
                    UPDATE submissions SET status = %s, updated_at = NOW()
                    WHERE id = %s AND tenant_id = %s
                    """,
                    (status, submission_id, tenant_id),
                )
        return self.get_submission(tenant_id, submission_id)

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
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                self._set_tenant(cur, tenant_id)
                cur.execute(
                    """
                    INSERT INTO documents
                        (id, tenant_id, submission_id, original_filename, content_type, size_bytes, gcs_uri)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING created_at
                    """,
                    (doc_id, tenant_id, submission_id, original_filename, content_type, size_bytes, gcs_uri),
                )
                created_at = cur.fetchone()[0].isoformat()
                return DocumentRecord(
                    id=doc_id,
                    tenant_id=tenant_id,
                    submission_id=submission_id,
                    original_filename=original_filename,
                    content_type=content_type,
                    size_bytes=size_bytes,
                    gcs_uri=gcs_uri,
                    created_at=created_at,
                )

    def list_documents(self, tenant_id: str, submission_id: str) -> list[DocumentRecord]:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                self._set_tenant(cur, tenant_id)
                cur.execute(
                    """
                    SELECT id::text, tenant_id::text, submission_id::text, original_filename,
                           content_type, size_bytes, gcs_uri, scan_status, scan_detail, ingest_status, created_at
                    FROM documents WHERE tenant_id = %s AND submission_id = %s ORDER BY created_at DESC
                    """,
                    (tenant_id, submission_id),
                )
                return [
                    DocumentRecord(
                        id=r[0],
                        tenant_id=r[1],
                        submission_id=r[2],
                        original_filename=r[3],
                        content_type=r[4],
                        size_bytes=r[5],
                        gcs_uri=r[6],
                        scan_status=r[7],
                        scan_detail=r[8],
                        ingest_status=r[9],
                        created_at=r[10].isoformat(),
                    )
                    for r in cur.fetchall()
                ]

    def get_document(self, tenant_id: str, submission_id: str, doc_id: str) -> DocumentRecord:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                self._set_tenant(cur, tenant_id)
                cur.execute(
                    """
                    SELECT id::text, tenant_id::text, submission_id::text, original_filename,
                           content_type, size_bytes, gcs_uri, scan_status, scan_detail, ingest_status, created_at
                    FROM documents WHERE id = %s AND tenant_id = %s AND submission_id = %s
                    """,
                    (doc_id, tenant_id, submission_id),
                )
                r = cur.fetchone()
                if not r:
                    raise NotFoundError("Document not found.")
                return DocumentRecord(
                    id=r[0],
                    tenant_id=r[1],
                    submission_id=r[2],
                    original_filename=r[3],
                    content_type=r[4],
                    size_bytes=r[5],
                    gcs_uri=r[6],
                    scan_status=r[7],
                    scan_detail=r[8],
                    ingest_status=r[9],
                    created_at=r[10].isoformat(),
                )

    def update_document_scan(
        self,
        tenant_id: str,
        submission_id: str,
        doc_id: str,
        scan_status: str,
        scan_detail: str,
        ingest_status: str,
    ) -> DocumentRecord:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                self._set_tenant(cur, tenant_id)
                cur.execute(
                    """
                    UPDATE documents
                    SET scan_status = %s, scan_detail = %s, ingest_status = %s, updated_at = NOW()
                    WHERE id = %s AND tenant_id = %s AND submission_id = %s
                    """,
                    (scan_status, scan_detail, ingest_status, doc_id, tenant_id, submission_id),
                )
        return self.get_document(tenant_id, submission_id, doc_id)

    def list_open_approved_follow_ups(self, tenant_id: str) -> list[FollowUpQuestion]:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                self._set_tenant(cur, tenant_id)
                cur.execute(
                    """
                    SELECT id::text, tenant_id::text, submission_id::text, control_id,
                           question_text, priority, approved_for_vendor, status, created_at
                    FROM follow_ups
                    WHERE tenant_id = %s AND approved_for_vendor = TRUE AND status = 'OPEN'
                    ORDER BY created_at DESC
                    """,
                    (tenant_id,),
                )
                return [
                    FollowUpQuestion(
                        id=r[0],
                        tenant_id=r[1],
                        submission_id=r[2],
                        control_id=r[3],
                        question_text=r[4],
                        priority=r[5],
                        approved_for_vendor=r[6],
                        status=r[7],
                        created_at=r[8].isoformat(),
                    )
                    for r in cur.fetchall()
                ]


def create_assessment_shell(
    tenant_id: str,
    submission_id: str,
    model_provider: str,
    model_name: str,
    prompt_version: str,
    index_version: str,
) -> str:
    """Create an assessment record immediately (status=PENDING_REVIEW) before streaming per-control findings."""
    assessment_id = str(uuid.uuid4())
    with get_pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant_id,))
            cur.execute(
                """
                INSERT INTO assessments
                    (id, tenant_id, submission_id, model_provider, model_name, prompt_version,
                     index_version, status, overall_risk_score, confirmed_gap_score, uncertainty_score)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'PENDING_REVIEW', 0, 0, 0)
                """,
                (assessment_id, tenant_id, submission_id, model_provider, model_name, prompt_version, index_version),
            )
    return assessment_id


def upsert_single_control_finding(assessment_id: str, tenant_id: str, finding: ControlFinding) -> dict[str, float]:
    """Persist one control finding to Cloud SQL and recompute assessment risk scores immediately."""
    with get_pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant_id,))
            cur.execute(
                """
                INSERT INTO control_findings
                    (id, assessment_id, tenant_id, control_id, iso_27001_ref, nist_csf_ref,
                     gdpr_ref, verdict, rationale, risk_score, confidence, citations_json,
                     suggested_follow_ups, review_status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
                ON CONFLICT (assessment_id, control_id) DO UPDATE SET
                    verdict = EXCLUDED.verdict,
                    rationale = EXCLUDED.rationale,
                    risk_score = EXCLUDED.risk_score,
                    confidence = EXCLUDED.confidence,
                    citations_json = EXCLUDED.citations_json,
                    suggested_follow_ups = EXCLUDED.suggested_follow_ups,
                    updated_at = NOW()
                """,
                (
                    finding.id,
                    assessment_id,
                    tenant_id,
                    finding.control_id,
                    finding.iso_27001,
                    finding.nist_csf,
                    finding.gdpr_article,
                    finding.verdict,
                    finding.rationale,
                    finding.risk_score,
                    finding.confidence,
                    json.dumps([{"document": c.document, "page": c.page, "quote": c.quote} for c in finding.citations]),
                    json.dumps(finding.suggested_follow_ups),
                    finding.review_status,
                ),
            )
            cur.execute("SELECT control_id, verdict FROM control_findings WHERE assessment_id = %s", (assessment_id,))
            all_rows = [
                ControlFinding(
                    id="",
                    control_id=r[0],
                    iso_27001="",
                    nist_csf="",
                    gdpr_article="",
                    weight=1.0,
                    verdict=r[1],
                    rationale="",
                    risk_score=score_control(r[1]),
                    citations=[],
                    confidence=1.0,
                    suggested_follow_ups=[],
                )
                for r in cur.fetchall()
            ]
            scores = compute_assessment_scores(all_rows)
            cur.execute(
                """
                UPDATE assessments
                SET overall_risk_score = %s, confirmed_gap_score = %s, uncertainty_score = %s
                WHERE id = %s
                """,
                (scores.overall_risk_score, scores.confirmed_gap_score, scores.uncertainty_score, assessment_id),
            )
            return {
                "overall_risk_score": scores.overall_risk_score,
                "confirmed_gap_score": scores.confirmed_gap_score,
                "uncertainty_score": scores.uncertainty_score,
            }


def persist_assessment_run(run: AssessmentRun) -> None:
    """Save an AssessmentRun and all its ControlFindings into Cloud SQL."""
    with get_pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (run.tenant_id,))
            cur.execute(
                """
                INSERT INTO assessments
                    (id, tenant_id, submission_id, model_provider, model_name, prompt_version,
                     index_version, status, overall_risk_score, confirmed_gap_score, uncertainty_score)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    run.id,
                    run.tenant_id,
                    run.submission_id,
                    run.model_provider,
                    run.model_name,
                    run.prompt_version,
                    run.index_version,
                    run.status,
                    run.overall_risk_score,
                    run.confirmed_gap_score,
                    run.uncertainty_score,
                ),
            )
            for f in run.findings:
                cur.execute(
                    """
                    INSERT INTO control_findings
                        (id, assessment_id, tenant_id, control_id, iso_27001_ref, nist_csf_ref,
                         gdpr_ref, verdict, rationale, risk_score, confidence, citations_json,
                         suggested_follow_ups, review_status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
                    """,
                    (
                        f.id,
                        run.id,
                        run.tenant_id,
                        f.control_id,
                        f.iso_27001,
                        f.nist_csf,
                        f.gdpr_article,
                        f.verdict,
                        f.rationale,
                        f.risk_score,
                        f.confidence,
                        json.dumps([{"document": c.document, "page": c.page, "quote": c.quote} for c in f.citations]),
                        json.dumps(f.suggested_follow_ups),
                        f.review_status,
                    ),
                )


class PostgresAdminStore:
    """Admin Console data store reading/reviewing vendors, assessments, findings & audit logs."""

    def __init__(self) -> None:
        ensure_demo_vendors_seeded()

    def list_vendors_with_latest_assessment(self) -> list[dict[str, Any]]:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id::text, name, contact_email, status FROM vendors ORDER BY name")
                vendors = cur.fetchall()
                results: list[dict[str, Any]] = []
                for vid, name, email, status in vendors:
                    cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (vid,))
                    cur.execute(
                        """
                        SELECT id::text, submission_id::text, model_provider, model_name, status,
                               overall_risk_score, confirmed_gap_score, uncertainty_score, created_at
                        FROM assessments WHERE tenant_id = %s ORDER BY created_at DESC LIMIT 1
                        """,
                        (vid,),
                    )
                    a = cur.fetchone()
                    results.append(
                        {
                            "id": vid,
                            "name": name,
                            "contact_email": email,
                            "status": status,
                            "latest_assessment": (
                                {
                                    "id": a[0],
                                    "submission_id": a[1],
                                    "model_provider": a[2],
                                    "model_name": a[3],
                                    "status": a[4],
                                    "overall_risk_score": float(a[5]),
                                    "confirmed_gap_score": float(a[6]),
                                    "uncertainty_score": float(a[7]),
                                    "created_at": a[8].isoformat(),
                                }
                                if a
                                else None
                            ),
                        }
                    )
                return results

    def get_vendor_detail(self, tenant_id: str) -> dict[str, Any]:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id::text, name, contact_email, status FROM vendors WHERE id = %s", (tenant_id,))
                v = cur.fetchone()
                if not v:
                    raise NotFoundError("Vendor not found.")
                cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant_id,))
                cur.execute(
                    """
                    SELECT id::text, submission_id::text, model_provider, model_name, prompt_version,
                           status, overall_risk_score, confirmed_gap_score, uncertainty_score,
                           finalized_by, finalized_at, created_at
                    FROM assessments WHERE tenant_id = %s ORDER BY created_at DESC LIMIT 1
                    """,
                    (tenant_id,),
                )
                a = cur.fetchone()
                assessment = None
                findings: list[dict[str, Any]] = []
                audit_log: list[dict[str, Any]] = []
                if a:
                    assessment = {
                        "id": a[0],
                        "submission_id": a[1],
                        "model_provider": a[2],
                        "model_name": a[3],
                        "prompt_version": a[4],
                        "status": a[5],
                        "overall_risk_score": float(a[6]),
                        "confirmed_gap_score": float(a[7]),
                        "uncertainty_score": float(a[8]),
                        "finalized_by": a[9],
                        "finalized_at": a[10].isoformat() if a[10] else None,
                        "created_at": a[11].isoformat(),
                    }
                    cur.execute(
                        """
                        SELECT id::text, control_id, iso_27001_ref, nist_csf_ref, gdpr_ref,
                               verdict, rationale, risk_score, confidence, citations_json,
                               suggested_follow_ups, review_status, reviewed_by, reviewer_note
                        FROM control_findings WHERE assessment_id = %s ORDER BY control_id
                        """,
                        (a[0],),
                    )
                    for f in cur.fetchall():
                        findings.append(
                            {
                                "id": f[0],
                                "control_id": f[1],
                                "iso_27001": f[2],
                                "nist_csf": f[3],
                                "gdpr_article": f[4],
                                "verdict": f[5],
                                "rationale": f[6],
                                "risk_score": float(f[7]),
                                "confidence": float(f[8]),
                                "citations": f[9] or [],
                                "suggested_follow_ups": f[10] or [],
                                "review_status": f[11],
                                "reviewed_by": f[12],
                                "reviewer_note": f[13],
                            }
                        )
                    cur.execute(
                        """
                        SELECT id::text, actor_id, action, reason, after_state, created_at
                        FROM review_audit_log WHERE assessment_id = %s ORDER BY created_at DESC LIMIT 20
                        """,
                        (a[0],),
                    )
                    for log in cur.fetchall():
                        audit_log.append(
                            {
                                "id": log[0],
                                "actor_id": log[1],
                                "action": log[2],
                                "reason": log[3],
                                "after_state": log[4],
                                "created_at": log[5].isoformat(),
                            }
                        )
                return {
                    "vendor": {"id": v[0], "name": v[1], "contact_email": v[2], "status": v[3]},
                    "assessment": assessment,
                    "findings": findings,
                    "audit_log": audit_log,
                }

    def review_finding(
        self,
        tenant_id: str,
        assessment_id: str,
        finding_id: str,
        action: str,
        reviewer_id: str,
        note: str = "",
        new_verdict: str | None = None,
    ) -> dict[str, Any]:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant_id,))
                cur.execute(
                    "SELECT verdict, review_status, risk_score FROM control_findings WHERE id = %s AND assessment_id = %s",
                    (finding_id, assessment_id),
                )
                row = cur.fetchone()
                if not row:
                    raise NotFoundError("Finding not found.")
                old_verdict, old_status, old_score = row[0], row[1], float(row[2])

                if action == "approve":
                    target_verdict, target_status, audit_action = old_verdict, "APPROVED", "APPROVE_FINDING"
                elif action == "reject":
                    target_verdict, target_status, audit_action = old_verdict, "REJECTED", "REJECT_FINDING"
                elif action == "edit":
                    if not new_verdict or not note.strip():
                        raise ValueError("Editing requires new_verdict and non-empty note.")
                    target_verdict, target_status, audit_action = new_verdict, "EDITED", "EDIT_FINDING"
                else:
                    raise ValueError(f"Unknown review action '{action}'.")

                new_score = score_control(target_verdict)  # type: ignore[arg-type]
                cur.execute(
                    """
                    UPDATE control_findings
                    SET verdict = %s, risk_score = %s, review_status = %s,
                        reviewed_by = %s, reviewer_note = %s, updated_at = NOW()
                    WHERE id = %s
                    """,
                    (target_verdict, new_score, target_status, reviewer_id, note.strip(), finding_id),
                )
                cur.execute(
                    """
                    INSERT INTO review_audit_log
                        (tenant_id, assessment_id, finding_id, actor_id, action, before_state, after_state, reason)
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
                    """,
                    (
                        tenant_id,
                        assessment_id,
                        finding_id,
                        reviewer_id,
                        audit_action,
                        json.dumps({"verdict": old_verdict, "review_status": old_status, "risk_score": old_score}),
                        json.dumps({"verdict": target_verdict, "review_status": target_status, "risk_score": new_score}),
                        note.strip(),
                    ),
                )
                self._recompute_assessment_scores(cur, assessment_id)
        return self.get_vendor_detail(tenant_id)

    def _recompute_assessment_scores(self, cur: Any, assessment_id: str) -> None:
        cur.execute("SELECT control_id, verdict FROM control_findings WHERE assessment_id = %s", (assessment_id,))
        dummy_findings = [
            ControlFinding(
                id="",
                control_id=r[0],
                iso_27001="",
                nist_csf="",
                gdpr_article="",
                weight=1.0,
                verdict=r[1],
                rationale="",
                risk_score=score_control(r[1]),
                citations=[],
                confidence=1.0,
                suggested_follow_ups=[],
            )
            for r in cur.fetchall()
        ]
        scores = compute_assessment_scores(dummy_findings)
        cur.execute(
            """
            UPDATE assessments
            SET overall_risk_score = %s, confirmed_gap_score = %s, uncertainty_score = %s
            WHERE id = %s
            """,
            (scores.overall_risk_score, scores.confirmed_gap_score, scores.uncertainty_score, assessment_id),
        )

    def finalize_assessment(self, tenant_id: str, assessment_id: str, reviewer_id: str, note: str = "") -> dict[str, Any]:
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant_id,))
                cur.execute(
                    "SELECT control_id, verdict, review_status, suggested_follow_ups FROM control_findings WHERE assessment_id = %s",
                    (assessment_id,),
                )
                rows = cur.fetchall()
                unresolved = [r[0] for r in rows if r[2] not in {"APPROVED", "EDITED"}]
                if unresolved:
                    raise ValueError(f"Cannot finalize until all findings are APPROVED/EDITED. Remaining: {unresolved}")

                cur.execute("SELECT submission_id::text FROM assessments WHERE id = %s", (assessment_id,))
                sub_id = cur.fetchone()[0]

                released = 0
                for ctl_id, verdict, _, follow_ups in rows:
                    if verdict != "met" and follow_ups:
                        for q in follow_ups:
                            cur.execute(
                                """
                                INSERT INTO follow_ups
                                    (tenant_id, submission_id, control_id, question_text, priority, approved_for_vendor, status)
                                VALUES (%s, %s, %s, %s, 'HIGH', TRUE, 'OPEN')
                                """,
                                (tenant_id, sub_id, ctl_id, q),
                            )
                            released += 1

                cur.execute(
                    """
                    UPDATE assessments
                    SET status = 'FINALIZED', finalized_by = %s, finalized_at = NOW()
                    WHERE id = %s
                    """,
                    (reviewer_id, assessment_id),
                )
                cur.execute(
                    "UPDATE submissions SET status = 'APPROVED', updated_at = NOW() WHERE id = %s AND tenant_id = %s",
                    (sub_id, tenant_id),
                )
                cur.execute(
                    """
                    INSERT INTO review_audit_log
                        (tenant_id, assessment_id, actor_id, action, before_state, after_state, reason)
                    VALUES (%s, %s, %s, 'FINALIZE_ASSESSMENT', '{"status":"PENDING_REVIEW"}'::jsonb, %s::jsonb, %s)
                    """,
                    (
                        tenant_id,
                        assessment_id,
                        reviewer_id,
                        json.dumps({"status": "FINALIZED", "released_follow_ups": released}),
                        note.strip(),
                    ),
                )
        return self.get_vendor_detail(tenant_id)
