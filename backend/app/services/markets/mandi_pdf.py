"""File 20 step 5: read a rate-sheet PDF into a PREVIEW of price rows. Nothing is ever saved or published here.

How it stays safe:
- Only Super Admin / Admin may call it (the router enforces this); staff cannot.
- The file must really be a PDF (header bytes), at most 10 MB and 20 pages, and an admin may upload only a few a day.
- The PDF is processed in memory and never stored, so there is no file to leak. Only the preview rows are returned.
- The text is DATA. No language model reads it, so instructions written inside a PDF cannot do anything. Lines are
  only compared to the existing commodity list (English, Kannada and alias names); anything that does not match is
  listed as unmatched and is never turned into a price.
- Scanned (picture-only) PDFs have no text. Reading those needs an OCR/AI service with a key kept in server secrets;
  none is configured, so such a file is refused with a clear message instead of guessing.
The admin reviews and edits the preview, then sends the rows through the normal publish path (same warnings,
scope checks, rate limit and history as hand entry).
"""
from __future__ import annotations

import io
import re
import time
import unicodedata
from collections import defaultdict
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ...database.models import MandiCommodity, MandiCommodityAlias

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 20
MAX_PDFS_PER_DAY = 10
MAX_PREVIEW_ROWS = 400
_UPLOADS: Dict[str, List[float]] = defaultdict(list)

_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})*(?:\.\d+)?|\d+(?:\.\d+)?)(?![\w])")
_UNIT_WORDS = (("quintal", "quintal"), ("qtl", "quintal"), ("kg", "kg"), ("dozen", "dozen"), ("piece", "piece"), ("bunch", "bunch"))


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    return re.sub(r"[^\w\u0C80-\u0CFF]+", " ", s).strip()


def _check_daily_limit(actor_id: str) -> None:
    now = time.time()
    recent = [t for t in _UPLOADS[actor_id] if now - t < 86400]
    if len(recent) >= MAX_PDFS_PER_DAY:
        raise PermissionError(f"Daily PDF limit reached ({MAX_PDFS_PER_DAY}). Try again tomorrow or enter prices in the grid.")
    recent.append(now)
    _UPLOADS[actor_id] = recent


def _extract_text(content: bytes) -> List[str]:
    if not content or len(content) > MAX_BYTES:
        raise ValueError("The PDF must be 10 MB or smaller.")
    if not content.lstrip()[:5].startswith(b"%PDF-"):
        raise ValueError("This is not a real PDF file.")
    try:
        from pypdf import PdfReader
    except ImportError:  # pragma: no cover - dependency listed in requirements.txt
        raise ValueError("PDF reading is not installed on the server.")
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise ValueError("Password-protected PDFs cannot be read.")
        if len(reader.pages) > MAX_PAGES:
            raise ValueError(f"The PDF has more than {MAX_PAGES} pages.")
        lines: List[str] = []
        for page in reader.pages:
            text = page.extract_text() or ""
            lines.extend(l.strip() for l in text.splitlines() if l.strip())
    except ValueError:
        raise
    except Exception:
        raise ValueError("This PDF could not be read. It may be damaged.")
    if not lines:
        raise ValueError("This PDF has no readable text (it looks like a scan). Reading scans needs an OCR service that is not set up. Please enter the prices in the grid or upload a CSV.")
    return lines


def _name_index(db: Session) -> List[Dict[str, Any]]:
    comms = {c.id: c for c in db.query(MandiCommodity).filter(MandiCommodity.is_active == True).all()}  # noqa: E712
    idx: List[Dict[str, Any]] = []
    for c in comms.values():
        for n in (c.canonical_name, c.name_kn):
            if n and _fold(n):
                idx.append({"key": _fold(n), "c": c})
    for a in db.query(MandiCommodityAlias).all():
        c = comms.get(a.commodity_id)
        if c and _fold(a.alias_name):
            idx.append({"key": _fold(a.alias_name), "c": c})
    idx.sort(key=lambda e: -len(e["key"]))   # longest name first so "Green Chilli" beats "Chilli"
    return idx


def _to_num(s: str) -> float:
    return float(s.replace(",", ""))


def parse_pdf_preview(db: Session, content: bytes, *, actor_id: str) -> Dict[str, Any]:
    _check_daily_limit(actor_id)
    lines = _extract_text(content)
    index = _name_index(db)
    rows: List[Dict[str, Any]] = []
    unmatched: List[str] = []
    seen_commodities: Dict[str, int] = {}
    for n, line in enumerate(lines, start=1):
        folded = _fold(line)
        hit = next((e for e in index if re.search(rf"(?<![\w\u0C80-\u0CFF]){re.escape(e['key'])}(?![\w\u0C80-\u0CFF])", folded)), None)
        nums = [_to_num(m.group(1)) for m in _NUM.finditer(line)]
        if not hit:
            if len(nums) >= 2 and len(unmatched) < 100:
                unmatched.append(line[:160])
            continue
        if len(rows) >= MAX_PREVIEW_ROWS:
            break
        c: MandiCommodity = hit["c"]
        unit = c.default_unit
        low = line.lower()
        for word, u in _UNIT_WORDS:
            if re.search(rf"\b{word}\b", low):
                unit = u
                break
        notes: List[str] = []
        mn = md = mx = None
        if len(nums) >= 3:
            mn, md, mx = nums[-3], nums[-2], nums[-1]
        elif len(nums) == 1:
            md = nums[0]
            notes.append("Only one price found: fill min and max by hand.")
        else:
            notes.append("Could not find min, modal and max prices on this line.")
        if mn is not None and not (mn <= md <= mx):
            notes.append("Prices are not in min ≤ modal ≤ max order. Check this line.")
        if c.id in seen_commodities:
            notes.append(f"Also appears on line {seen_commodities[c.id]}. Keep only one.")
        seen_commodities.setdefault(c.id, n)
        rows.append({
            "line": n, "source_text": line[:200], "commodity_id": c.id, "commodity": c.canonical_name, "name_kn": c.name_kn,
            "unit": unit, "min_price": mn, "modal_price": md, "max_price": mx,
            "ready": bool(mn is not None and not notes), "notes": notes,
        })
    return {
        "rows": rows, "ready": sum(1 for r in rows if r["ready"]), "needs_review": sum(1 for r in rows if not r["ready"]),
        "unmatched_lines": unmatched, "lines_read": len(lines), "saved": False,
        "message": "Preview only. Nothing has been saved or published. Check each row, fix any notes, then publish with the grid's confirm step.",
    }
