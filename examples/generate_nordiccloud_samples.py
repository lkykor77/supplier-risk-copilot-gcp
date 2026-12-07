"""Generate synthetic NordicCloud Sp. z o.o. PDF & JSON sample packets (< 5 KB) for Vendor Portal testing."""

from __future__ import annotations

import json
from pathlib import Path

from services.vendor_portal.malware import HeuristicMalwareScanner


def make_simple_pdf(pages_lines: list[list[str]]) -> bytes:
    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    content_ids: list[int] = []
    for lines in pages_lines:
        cmds = [b"BT", b"/F1 11 Tf", b"50 750 Td", b"16 TL"]
        for i, line in enumerate(lines):
            esc = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("latin-1", "replace")
            cmds.append((b"(" + esc + b") Tj") if i == 0 else (b"T* (" + esc + b") Tj"))
        cmds.append(b"ET")
        stream = b"\n".join(cmds)
        cid = add_obj(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
        content_ids.append(cid)

    pages_obj_num = len(objects) + len(content_ids) + 1
    page_ids: list[int] = []
    for cid in content_ids:
        pid = add_obj(
            f"<< /Type /Page /Parent {pages_obj_num} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {cid} 0 R >>".encode()
        )
        page_ids.append(pid)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    actual_pages_id = add_obj(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode())
    assert actual_pages_id == pages_obj_num
    catalog_id = add_obj(f"<< /Type /Catalog /Pages {actual_pages_id} 0 R >>".encode())

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode() + body + b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode())
    return bytes(out)


def main() -> None:
    examples_dir = Path(__file__).parent
    pages = [
        [
            "NORDICCLOUD SP. Z O.O. - INFORMATION SECURITY & GDPR POLICY (2026)",
            "Document ID: NC-SEC-2026-v1 | Classification: Confidential (Synthetic Demo)",
            "",
            "1.1 Security Contact & Vulnerability Disclosure (ISO 27001 A.5.6 / GDPR Art. 37)",
            "Dedicated security contact: security@nordiccloud.eu",
            "Data Protection Officer (DPO): dpo@nordiccloud.eu",
            "",
            "1.2 Administrator Multi-Factor Authentication (ISO 27001 A.8.5 / NIST PR.AA-03)",
            "All administrator accounts require hardware-backed multi-factor authentication (MFA)",
            "using FIDO2 YubiKeys. Password-only privileged access is technically blocked.",
        ],
        [
            "NORDICCLOUD SP. Z O.O. - PAGE 2",
            "",
            "1.3 Periodic User Access Reviews (ISO 27001 A.5.18 / NIST PR.AA-05)",
            "Privileged and standard user access reviews are conducted quarterly by system owners",
            "and audited annually with immutable entitlement logs.",
            "",
            "1.4 Incident Response & GDPR Art. 33 Breach Notification (ISO 27001 A.5.24)",
            "NordicCloud maintains a documented incident response plan tested semi-annually.",
            "Personal data breaches are reported to controllers within 48 hours (under GDPR 72h SLA).",
        ],
        [
            "NORDICCLOUD SP. Z O.O. - PAGE 3",
            "",
            "1.5 Backup Restoration Testing (ISO 27001 A.8.13 / NIST PR.DS-11)",
            "Encrypted backups use immutable snapshots in europe-central2 (Warsaw) and full",
            "backup restore tests are executed semi-annually with RPO <= 4 hours.",
            "",
            "1.6 Encryption & GDPR Article 28 DPA (ISO 27001 A.8.24 / GDPR Art. 28)",
            "Customer data is encrypted in transit via TLS 1.3 and at rest with AES-256-GCM.",
            "NordicCloud executes a GDPR Article 28 DPA and publishes sub-processors with 30-day notice.",
        ],
    ]

    pdf_path = examples_dir / "nordiccloud_security_packet_2026.pdf"
    pdf_bytes = make_simple_pdf(pages)
    pdf_path.write_bytes(pdf_bytes)

    json_path = examples_dir / "nordiccloud_questionnaire_2026.json"
    json_payload = json.dumps(
        {
            "supplier": "NordicCloud Sp. z o.o.",
            "submission_type": "annual",
            "year": 2026,
            "controls": {
                "security_contact": "security@nordiccloud.eu",
                "dpo_contact": "dpo@nordiccloud.eu",
                "admin_mfa": "Hardware FIDO2 YubiKeys enforced for 100% of admin accounts.",
                "access_review": "Quarterly privileged access reviews and annual audit.",
                "incident_response": "Documented IR plan; 48-hour GDPR Art. 33 breach notification SLA.",
                "backup_restore": "Semi-annual full restore tests from immutable Warsaw snapshots.",
                "encryption": "TLS 1.3 in transit, AES-256-GCM at rest.",
            },
        },
        indent=2,
    )
    json_path.write_text(json_payload, encoding="utf-8")

    scanner = HeuristicMalwareScanner()
    print(f"Created {pdf_path} ({len(pdf_bytes)} bytes) -> {scanner.scan_bytes(pdf_bytes, 'application/pdf', pdf_path.name)}")
    print(f"Created {json_path} ({json_path.stat().st_size} bytes) -> {scanner.scan_bytes(json_path.read_bytes(), 'application/json', json_path.name)}")


if __name__ == "__main__":
    main()
