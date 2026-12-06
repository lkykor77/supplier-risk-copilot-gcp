"""Sensitive Data Protection (Cloud DLP / SDP) hook with selective corporate-contact preservation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol

from .models import TransientIngestionError

# Functional security/privacy addresses required for ISO 27001 / GDPR controls (e.g. BUYER-01, Art. 37)
ALLOWED_CORPORATE_LOCAL_PARTS = frozenset(
    {"security", "infosec", "dpo", "privacy", "cert", "soc", "compliance", "abuse", "trust"}
)

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("API_KEY", re.compile(r"\b(?:sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z\-_]{35}|ghp_[A-Za-z0-9]{30,})\b")),
    ("CREDIT_CARD_NUMBER", re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")),
    ("IBAN_CODE", re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")),
    ("PHONE_NUMBER", re.compile(r"(?<!\w)(?:\+\d{1,3}[-\s]?)?(?:\(?\d{2,4}\)?[-\s]?){2,3}\d{3,4}(?!\w)")),
)
_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


@dataclass(frozen=True)
class SdpResult:
    text: str
    redacted: bool
    findings_by_type: dict[str, int] = field(default_factory=dict)


class SensitiveDataProtector(Protocol):
    def protect(self, text: str) -> SdpResult:
        ...


class LocalSensitiveDataProtector:
    """Offline/CI Sensitive Data Protection implementation mirroring our Cloud SDP policy.

    - Redacts API keys, credit cards, IBANs, phone numbers, and personal employee emails.
    - Preserves corporate functional security contacts (security@, dpo@, privacy@) so compliance
      controls like BUYER-01 and GDPR Art. 37 remain verifiable.
    """

    def __init__(self, mode: str = "REDACT") -> None:
        if mode not in {"REDACT", "DETECT_ONLY"}:
            raise ValueError("SDP mode must be 'REDACT' or 'DETECT_ONLY'.")
        self._mode = mode

    def protect(self, text: str) -> SdpResult:
        counts: dict[str, int] = {}
        out = text

        for info_type, pattern in _PATTERNS:
            matches = pattern.findall(out)
            if matches:
                counts[info_type] = counts.get(info_type, 0) + len(matches)
                if self._mode == "REDACT":
                    out = pattern.sub(f"[REDACTED:{info_type}]", out)

        def _handle_email(match: re.Match[str]) -> str:
            local = match.group(1).lower()
            if local in ALLOWED_CORPORATE_LOCAL_PARTS:
                return match.group(0)
            counts["PERSONAL_EMAIL"] = counts.get("PERSONAL_EMAIL", 0) + 1
            return "[REDACTED:PERSONAL_EMAIL]" if self._mode == "REDACT" else match.group(0)

        out = _EMAIL_RE.sub(_handle_email, out)
        redacted = self._mode == "REDACT" and bool(counts)
        return SdpResult(text=out, redacted=redacted, findings_by_type=counts)


class CloudSdpProtector:
    """Production Google Cloud Sensitive Data Protection (DLP) adapter pinned to EU."""

    def __init__(self, project_id: str, location: str = "europe-west4", mode: str = "REDACT") -> None:
        if not location.startswith("europe-"):
            raise ValueError(f"EU residency violation: SDP location must be EU, got '{location}'.")
        self._project_id = project_id
        self._location = location
        self._mode = mode

    def protect(self, text: str) -> SdpResult:  # pragma: no cover - live GCP
        try:
            from google.cloud import dlp_v2  # type: ignore[import-not-found]

            client = dlp_v2.DlpServiceClient()
            parent = f"projects/{self._project_id}/locations/{self._location}"
            inspect_config = {
                "info_types": [
                    {"name": "CREDIT_CARD_NUMBER"},
                    {"name": "IBAN_CODE"},
                    {"name": "PHONE_NUMBER"},
                    {"name": "POLAND_PESEL_NUMBER"},
                    {"name": "AUTH_TOKEN"},
                    {"name": "GCP_API_KEY"},
                ]
            }
            if self._mode == "DETECT_ONLY":
                resp = client.inspect_content(
                    request={"parent": parent, "inspect_config": inspect_config, "item": {"value": text}}
                )
                counts: dict[str, int] = {}
                for f in resp.result.findings:
                    counts[f.info_type.name] = counts.get(f.info_type.name, 0) + 1
                return SdpResult(text=text, redacted=False, findings_by_type=counts)

            deidentify_config = {
                "info_type_transformations": {
                    "transformations": [
                        {"primitive_transformation": {"replace_with_info_type_config": {}}}
                    ]
                }
            }
            resp = client.deidentify_content(
                request={
                    "parent": parent,
                    "inspect_config": inspect_config,
                    "deidentify_config": deidentify_config,
                    "item": {"value": text},
                }
            )
            counts = {}
            for summary in resp.overview.transformation_summaries:
                name = summary.info_type.name or "SENSITIVE"
                counts[name] = counts.get(name, 0) + sum(r.count for r in summary.results)
            return SdpResult(text=resp.item.value, redacted=bool(counts), findings_by_type=counts)
        except Exception as exc:
            raise TransientIngestionError(f"Cloud SDP request failed: {exc}") from exc
