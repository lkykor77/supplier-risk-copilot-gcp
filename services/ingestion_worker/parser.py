"""Hybrid Document Parser: local PyMuPDF / JSON fast-path + Document AI EU OCR for scans."""

from __future__ import annotations

import json
from typing import Protocol

from .models import ParsedPage, PermanentIngestionError, TransientIngestionError

MIN_DIGITAL_PAGE_CHARS = 40  # Below this threshold, treat PDF page as scanned -> Document AI EU


class OcrBackend(Protocol):
    def ocr_pdf_page(self, page_pdf_bytes: bytes, page_number: int) -> str:
        ...


class DocumentAiEuOcrBackend:
    """Production Google Cloud Document AI Enterprise OCR adapter pinned to the `eu` endpoint."""

    def __init__(self, project_id: str, processor_id: str, location: str = "eu") -> None:
        if location != "eu" and not location.startswith("europe-"):
            raise ValueError(f"EU residency violation: Document AI location must be EU, got '{location}'.")
        self._project_id = project_id
        self._processor_id = processor_id
        self._location = location

    def ocr_pdf_page(self, page_pdf_bytes: bytes, page_number: int) -> str:  # pragma: no cover - live GCP
        try:
            from google.api_core.client_options import ClientOptions  # type: ignore[import-not-found]
            from google.cloud import documentai  # type: ignore[import-not-found]

            opts = ClientOptions(api_endpoint=f"{self._location}-documentai.googleapis.com")
            client = documentai.DocumentProcessorServiceClient(client_options=opts)
            name = client.processor_path(self._project_id, self._location, self._processor_id)
            raw_document = documentai.RawDocument(content=page_pdf_bytes, mime_type="application/pdf")
            result = client.process_document(request=documentai.ProcessRequest(name=name, raw_document=raw_document))
            return (result.document.text or "").strip()
        except Exception as exc:
            raise TransientIngestionError(f"Document AI EU OCR failed on page {page_number}: {exc}") from exc


class DocumentParser(Protocol):
    def parse(self, raw_bytes: bytes, content_type: str) -> list[ParsedPage]:
        ...


class HybridDocumentParser:
    """Parses JSON questionnaires locally, digital PDFs via PyMuPDF, and scanned pages via Document AI EU."""

    def __init__(self, ocr_backend: OcrBackend | None = None) -> None:
        self._ocr_backend = ocr_backend

    def parse(self, raw_bytes: bytes, content_type: str) -> list[ParsedPage]:
        if not raw_bytes:
            raise PermanentIngestionError("Empty document payload.")

        if content_type == "application/json":
            return self._parse_json(raw_bytes)
        if content_type == "application/pdf":
            return self._parse_pdf(raw_bytes)
        raise PermanentIngestionError(f"Unsupported content_type '{content_type}'.")

    def _parse_json(self, raw_bytes: bytes) -> list[ParsedPage]:
        try:
            data = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PermanentIngestionError(f"Invalid JSON document: {exc}") from exc

        # Flatten questionnaire objects into clean section-headed page text
        lines: list[str] = ["# Supplier Security Questionnaire"]
        if isinstance(data, dict):
            for key, value in data.items():
                lines.append(f"## {key}")
                lines.append(json.dumps(value, ensure_ascii=False, indent=2) if isinstance(value, (dict, list)) else str(value))
        elif isinstance(data, list):
            for idx, item in enumerate(data, start=1):
                lines.append(f"## Item {idx}")
                lines.append(json.dumps(item, ensure_ascii=False, indent=2) if isinstance(item, (dict, list)) else str(item))
        else:
            lines.append(str(data))

        return [ParsedPage(page_number=1, text="\n".join(lines), extraction_method="json_parser")]

    def _parse_pdf(self, raw_bytes: bytes) -> list[ParsedPage]:
        if not raw_bytes.startswith(b"%PDF-"):
            raise PermanentIngestionError("Invalid PDF header: missing %PDF- magic bytes.")

        try:
            import fitz  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - local env without PyMuPDF
            raise PermanentIngestionError("PyMuPDF (fitz) is required to parse PDF bytes.") from exc

        try:
            doc = fitz.open(stream=raw_bytes, filetype="pdf")
        except Exception as exc:
            raise PermanentIngestionError(f"Corrupted or encrypted PDF: {exc}") from exc

        pages: list[ParsedPage] = []
        with doc:
            for idx in range(len(doc)):
                page_num = idx + 1
                page = doc[idx]
                digital_text = (page.get_text("text") or "").strip()
                if len(digital_text) >= MIN_DIGITAL_PAGE_CHARS:
                    pages.append(ParsedPage(page_number=page_num, text=digital_text, extraction_method="pymupdf"))
                elif self._ocr_backend is not None:
                    single_page_doc = fitz.open()
                    single_page_doc.insert_pdf(doc, from_page=idx, to_page=idx)
                    ocr_text = self._ocr_backend.ocr_pdf_page(single_page_doc.tobytes(), page_num)
                    single_page_doc.close()
                    pages.append(ParsedPage(page_number=page_num, text=ocr_text, extraction_method="document_ai_eu"))
                else:
                    pages.append(ParsedPage(page_number=page_num, text=digital_text, extraction_method="pymupdf"))
        return pages
