"""Unit tests for the event-driven Ingestion & RAG Pipeline: chunking, metadata, SDP, idempotency, versioned re-indexing, and tenant isolation."""

from __future__ import annotations

import unittest

from services.ingestion_worker.chunker import chunk_pages
from services.ingestion_worker.embedder import LocalHashEmbedder
from services.ingestion_worker.models import (
    IndexConfig,
    IngestionEvent,
    ParsedPage,
    PermanentIngestionError,
)
from services.ingestion_worker.pipeline import IngestionPipeline
from services.ingestion_worker.sdp import LocalSensitiveDataProtector
from services.ingestion_worker.vector_store import InMemoryVersionedVectorStore

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"


class StubMultiPageParser:
    """Deterministic multi-page parser for testing chunking, OCR provenance, and SDP."""

    def __init__(self, pages_by_payload: dict[bytes, list[ParsedPage]]) -> None:
        self._pages_by_payload = pages_by_payload

    def parse(self, raw_bytes: bytes, content_type: str) -> list[ParsedPage]:
        if raw_bytes not in self._pages_by_payload:
            raise PermanentIngestionError("Unknown test payload.")
        return self._pages_by_payload[raw_bytes]


class IngestionPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.v1_config = IndexConfig(
            version_tag="v1",
            chunk_size_chars=180,
            chunk_overlap_chars=30,
            embedding_model="local-hash-v1",
            embedding_dim=64,
        )
        self.v2_config = IndexConfig(
            version_tag="v2",
            chunk_size_chars=120,
            chunk_overlap_chars=20,
            embedding_model="local-hash-v2",
            embedding_dim=64,
        )
        self.embedder = LocalHashEmbedder(dimension=64, model_name="local-hash-v1")
        self.store = InMemoryVersionedVectorStore()
        self.store.register_index_version(self.v1_config, activate=True)

    # --- 1. Chunking, Page Boundaries & Section Provenance Traceability ---
    def test_chunking_preserves_page_boundaries_section_inheritance_and_traceability(self) -> None:
        event = IngestionEvent(
            tenant_id=TENANT_A,
            submission_id="sub-001",
            document_id="doc-001",
            source_filename="nordiccloud_policy_2026.pdf",
            gcs_uri=f"gs://raw-docs/tenants/{TENANT_A}/submissions/sub-001/doc-001_nordiccloud_policy_2026.pdf",
            gcs_generation="170000001",
            content_type="application/pdf",
        )
        pages = [
            ParsedPage(
                page_number=1,
                extraction_method="pymupdf",
                text=(
                    "1.1 Access Control\n"
                    "All administrator accounts require hardware-backed multi-factor authentication.\n"
                    "Quarterly access reviews are performed by system owners.\n\n"
                    "1.2 Incident Response\n"
                    "Security incidents are triaged within 1 hour of detection."
                ),
            ),
            ParsedPage(
                page_number=2,
                extraction_method="document_ai_eu",
                text=(
                    "Personal data breaches are reported to supervisory authorities within 72 hours per GDPR Article 33.\n"
                    "Post-incident root cause analyses are archived for three years."
                ),
            ),
        ]

        chunks = chunk_pages(event, pages, self.v1_config)
        self.assertGreaterEqual(len(chunks), 3)

        # Page 1 chunks must have page_number == 1 and pymupdf provenance
        p1_chunks = [c for c in chunks if c.page_number == 1]
        p2_chunks = [c for c in chunks if c.page_number == 2]
        self.assertTrue(p1_chunks and p2_chunks)

        self.assertEqual(p1_chunks[0].section_heading, "1.1 Access Control")
        self.assertEqual(p1_chunks[-1].section_heading, "1.2 Incident Response")

        # Page 2 has no new heading, so it MUST inherit "1.2 Incident Response" from Page 1
        self.assertEqual(p2_chunks[0].section_heading, "1.2 Incident Response")
        self.assertEqual(p2_chunks[0].extraction_method, "document_ai_eu")

        # Every chunk traces back to exact file, GCS URI, generation, page, offsets, and sha256
        for c in chunks:
            self.assertEqual(c.tenant_id, TENANT_A)
            self.assertEqual(c.source_filename, "nordiccloud_policy_2026.pdf")
            self.assertEqual(c.gcs_uri, event.gcs_uri)
            self.assertEqual(c.gcs_generation, "170000001")
            self.assertEqual(c.index_version, self.v1_config.index_version)
            self.assertGreater(c.char_end, c.char_start)
            self.assertEqual(len(c.content_sha256), 64)

    # --- 2. Sensitive Data Protection (Selective Redaction) ---
    def test_sdp_redacts_secrets_and_personal_emails_but_preserves_security_contacts(self) -> None:
        sdp = LocalSensitiveDataProtector(mode="REDACT")
        sample = (
            "Security contact: security@nordiccloud.eu and DPO: dpo@nordiccloud.eu.\n"
            "Prepared by jan.kowalski@nordiccloud.eu (+48 22 555 0199).\n"
            "Leaked key: sk-1234567890abcdefghijklmnop and IBAN PL61109010140000071219812874."
        )
        res = sdp.protect(sample)
        self.assertTrue(res.redacted)
        # Corporate compliance contacts preserved
        self.assertIn("security@nordiccloud.eu", res.text)
        self.assertIn("dpo@nordiccloud.eu", res.text)
        # Personal email, phone, API key, IBAN redacted
        self.assertNotIn("jan.kowalski@nordiccloud.eu", res.text)
        self.assertNotIn("sk-1234567890abcdefghijklmnop", res.text)
        self.assertNotIn("PL61109010140000071219812874", res.text)
        self.assertIn("[REDACTED:PERSONAL_EMAIL]", res.text)
        self.assertIn("[REDACTED:API_KEY]", res.text)
        self.assertIn("[REDACTED:IBAN_CODE]", res.text)
        self.assertEqual(res.findings_by_type.get("API_KEY"), 1)
        self.assertEqual(res.findings_by_type.get("PERSONAL_EMAIL"), 1)

    # --- 3. Idempotency & Quarantined File Refusal ---
    def test_idempotent_redelivery_skips_duplicate_and_quarantined_fails_fast(self) -> None:
        payload = b"doc-payload-1"
        parser = StubMultiPageParser(
            {payload: [ParsedPage(page_number=1, text="1. Security\nMFA enforced for all admins.", extraction_method="pymupdf")]}
        )
        pipeline = IngestionPipeline(parser=parser, embedder=self.embedder, store=self.store)

        event = IngestionEvent(
            tenant_id=TENANT_A,
            submission_id="sub-1",
            document_id="doc-1",
            source_filename="policy.pdf",
            gcs_uri=f"gs://b/tenants/{TENANT_A}/submissions/sub-1/doc-1_policy.pdf",
            gcs_generation="gen-1",
            content_type="application/pdf",
            scan_status="CLEAN",
        )

        first = pipeline.ingest(event, payload, self.v1_config)
        self.assertEqual(first.status, "SUCCEEDED")
        initial_chunk_count = len(self.store.chunks)

        # Duplicate Eventarc delivery must skip cleanly with zero duplicate chunks
        second = pipeline.ingest(event, payload, self.v1_config)
        self.assertEqual(second.status, "SKIPPED_IDEMPOTENT")
        self.assertEqual(len(self.store.chunks), initial_chunk_count)

        # Quarantined document must fail closed with PermanentIngestionError
        bad_event = IngestionEvent(
            tenant_id=TENANT_A,
            submission_id="sub-1",
            document_id="doc-bad",
            source_filename="eicar.pdf",
            gcs_uri=f"gs://b/tenants/{TENANT_A}/submissions/sub-1/doc-bad_eicar.pdf",
            gcs_generation="gen-2",
            content_type="application/pdf",
            scan_status="QUARANTINED",
        )
        with self.assertRaises(PermanentIngestionError):
            pipeline.ingest(bad_event, payload, self.v1_config)

    # --- 4. Versioned Re-Indexing & Per-Vendor Retrieval Isolation ---
    def test_versioned_reindexing_and_strict_per_vendor_retrieval_filtering(self) -> None:
        payload_a = b"tenant-a-doc"
        payload_b = b"tenant-b-doc"
        parser = StubMultiPageParser(
            {
                payload_a: [
                    ParsedPage(
                        page_number=1,
                        text="Section 1: Backup Testing\nNordicCloud tests backup restores quarterly with immutable snapshots.",
                        extraction_method="pymupdf",
                    )
                ],
                payload_b: [
                    ParsedPage(
                        page_number=1,
                        text="Section 1: Incident Response\nBalticPay secret breach playbook alpha999 and 72 hour GDPR notice.",
                        extraction_method="document_ai_eu",
                    )
                ],
            }
        )
        pipeline = IngestionPipeline(parser=parser, embedder=self.embedder, store=self.store)

        ev_a = IngestionEvent(TENANT_A, "sub-a", "doc-a", "nordic.pdf", "gs://b/a", "g1", "application/pdf")
        ev_b = IngestionEvent(TENANT_B, "sub-b", "doc-b", "baltic.pdf", "gs://b/b", "g1", "application/pdf")

        pipeline.ingest(ev_a, payload_a, self.v1_config)
        pipeline.ingest(ev_b, payload_b, self.v1_config)

        # Retrieval for Tenant A querying Tenant B's exact secret phrase must NEVER return Tenant B's chunks
        query_vec = self.embedder.embed_texts(["BalticPay secret breach playbook alpha999"], task_type="RETRIEVAL_QUERY")[0]
        hits_a = self.store.search(tenant_id=TENANT_A, query_embedding=query_vec, top_k=5)
        self.assertTrue(hits_a)
        self.assertTrue(all(h.chunk.tenant_id == TENANT_A for h in hits_a))
        self.assertFalse(any("alpha999" in h.chunk.content for h in hits_a))

        # Blue/green re-indexing into v2 keeps v1 active until explicitly activated
        pipeline.reindex_documents([(ev_a, payload_a), (ev_b, payload_b)], self.v2_config, activate_on_success=False)
        self.assertEqual(self.store.get_active_index_version(), self.v1_config.index_version)

        # Explicitly querying v2 returns v2 chunks; activating v2 flips default retrieval
        hits_v2 = self.store.search(
            tenant_id=TENANT_B, query_embedding=query_vec, top_k=3, index_version=self.v2_config.index_version
        )
        self.assertTrue(hits_v2)
        self.assertEqual(hits_v2[0].chunk.index_version, self.v2_config.index_version)
        self.assertEqual(hits_v2[0].chunk.page_number, 1)
        self.assertEqual(hits_v2[0].chunk.source_filename, "baltic.pdf")

        self.store.activate_index_version(self.v2_config.index_version)
        self.assertEqual(self.store.get_active_index_version(), self.v2_config.index_version)


if __name__ == "__main__":
    unittest.main()
