"""Technical PDF signals, read straight from the file bytes. No AI involved.

These are *signals*, never proof: a document produced by different software
than its siblings is worth a second look, nothing more. The report says so in
those words.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class PdfFingerprint:
    filename: str
    producer: str | None
    created_at: datetime | None
    image_codec: str | None


def _info(raw: bytes, key: str) -> str | None:
    # PDF literal strings escape their parentheses: (ReportLab \(opensource\))
    match = re.search(rb"/" + key.encode() + rb"\s*\(((?:\\.|[^\\)])*)\)", raw)
    return re.sub(r"\\(.)", r"\1", match.group(1).decode("latin-1")) if match else None


def _pdf_date(value: str | None) -> datetime | None:
    # PDF dates look like D:20261021203826+02'00'; the first 14 digits are enough here.
    match = re.match(r"D:(\d{14})", value or "")
    return datetime.strptime(match.group(1), "%Y%m%d%H%M%S") if match else None


def fingerprint(path: Path) -> PdfFingerprint:
    raw = path.read_bytes()
    codec = None
    if b"/DCTDecode" in raw:
        codec = "JPEG"
    elif b"/FlateDecode" in raw and b"/Image" in raw:
        codec = "PNG/Flate"
    return PdfFingerprint(path.name, _info(raw, "Producer"), _pdf_date(_info(raw, "CreationDate")), codec)


def outlier_signals(target: PdfFingerprint, peers: list[PdfFingerprint]) -> list[str]:
    """How ``target`` differs from the majority of the documents it was submitted with."""
    if not peers:
        return []
    signals = []

    def majority(attr: str):
        values = [getattr(p, attr) for p in peers]
        return max(set(values), key=values.count)

    producer = majority("producer")
    if target.producer != producer:
        signals.append(
            f"Logiciel producteur « {target.producer or 'absent'} » au lieu de « {producer} » pour les autres pièces"
        )
    codec = majority("image_codec")
    if target.image_codec != codec:
        signals.append(f"Image encodée en {target.image_codec}, les autres pièces en {codec}")
    peer_dates = [p.created_at for p in peers if p.created_at]
    if target.created_at and peer_dates:
        gap = min(abs((target.created_at - d).total_seconds()) for d in peer_dates)
        if gap > 3600:
            signals.append(f"Généré {gap / 3600:.1f} h après le lot des autres pièces")
    return signals
