"""Read-only PDF/SI asset vault, SHA256 lineage, text/caption/image-bbox slicing, and cropping."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

import pymupdf as fitz

CAPTION_RE = re.compile(r"^\s*(Fig\.|Figure|Scheme|Table)\s*\d+[A-Za-z0-9\-]*", re.IGNORECASE)
SYNTHESIS_KEYWORDS = ("synthesis", "general procedure", "1h nmr", "13c nmr", "yield", "phosphonic acid")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def doi_vault_slug(normalized_doi: str) -> str:
    return hashlib.sha256(normalized_doi.encode("utf-8")).hexdigest()[:12]


def _extract_pdf_slices(pdf_path: Path, source_label: str) -> dict[str, Any]:
    pages: list[dict[str, Any]] = []
    captions: list[dict[str, Any]] = []
    synthesis_excerpts: list[dict[str, Any]] = []
    image_bboxes: list[dict[str, Any]] = []

    with fitz.open(pdf_path) as doc:
        for idx, page in enumerate(doc, start=1):
            rect = page.rect
            pw = float(rect.width) or 1.0
            ph = float(rect.height) or 1.0
            text = page.get_text("text") or ""
            pages.append(
                {
                    "page": idx,
                    "width": round(pw, 2),
                    "height": round(ph, 2),
                    "char_count": len(text),
                    "text": text,
                }
            )
            for para in re.split(r"\n\s*\n", text):
                cleaned = " ".join(para.split())
                if not cleaned:
                    continue
                if CAPTION_RE.match(cleaned):
                    captions.append({"source": source_label, "page": idx, "text": cleaned[:800]})
                lowered = cleaned.lower()
                if any(kw in lowered for kw in SYNTHESIS_KEYWORDS):
                    synthesis_excerpts.append(
                        {"source": source_label, "page": idx, "text": cleaned[:1000]}
                    )

            # Extract embedded image bounding boxes (normalized ratios + PDF points)
            for img_info in page.get_image_info(xrefs=True):
                bbox = img_info.get("bbox")
                if not bbox or len(bbox) != 4:
                    continue
                x0, y0, x1, y1 = [float(v) for v in bbox]
                if (x1 - x0) < 20 or (y1 - y0) < 20:
                    continue
                image_bboxes.append(
                    {
                        "source": source_label,
                        "page": idx,
                        "bbox_norm": [
                            round(max(0.0, x0 / pw), 4),
                            round(max(0.0, y0 / ph), 4),
                            round(min(1.0, x1 / pw), 4),
                            round(min(1.0, y1 / ph), 4),
                        ],
                        "bbox_pts": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                    }
                )

    return {
        "page_count": len(pages),
        "pages": pages,
        "captions": captions,
        "synthesis_excerpts": synthesis_excerpts,
        "image_bboxes": image_bboxes,
    }


def ingest_pdf_assets(
    raw_vault_dir: Path,
    normalized_doi: str,
    main_pdf: Path,
    si_pdf: Path | None = None,
) -> dict[str, Any]:
    """Copy main/SI PDFs into `raw_vault/<doi_hash>/`, hash them, and slice `parsed_text.json`."""
    main_src = Path(main_pdf).resolve()
    if not main_src.is_file():
        raise FileNotFoundError(f"main_pdf not found: {main_src}")

    slug = doi_vault_slug(normalized_doi)
    vault_dir = raw_vault_dir / slug
    crops_dir = vault_dir / "crops"
    crops_dir.mkdir(parents=True, exist_ok=True)

    main_dst = vault_dir / "main.pdf"
    shutil.copy2(main_src, main_dst)
    main_sha = sha256_file(main_dst)

    parsed: dict[str, Any] = {
        "doi": normalized_doi,
        "vault_slug": slug,
        "main": _extract_pdf_slices(main_dst, "main"),
        "si": None,
    }

    si_sha: str | None = None
    if si_pdf is not None:
        si_src = Path(si_pdf).resolve()
        if not si_src.is_file():
            raise FileNotFoundError(f"si_pdf not found: {si_src}")
        si_dst = vault_dir / "si.pdf"
        shutil.copy2(si_src, si_dst)
        si_sha = sha256_file(si_dst)
        parsed["si"] = _extract_pdf_slices(si_dst, "si")

    parsed_path = vault_dir / "parsed_text.json"
    parsed_path.write_text(
        json.dumps(parsed, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return {
        "vault_slug": slug,
        "vault_dir": str(vault_dir),
        "main_pdf_sha256": main_sha,
        "si_pdf_sha256": si_sha,
        "parsed_text_path": str(parsed_path),
    }


def attach_si_pdf_asset(
    raw_vault_dir: Path,
    normalized_doi: str,
    si_pdf: Path,
) -> dict[str, Any]:
    """Attach or update `si.pdf` for an already-ingested paper without touching `main.pdf`."""
    si_src = Path(si_pdf).resolve()
    if not si_src.is_file():
        raise FileNotFoundError(f"si_pdf not found: {si_src}")

    slug = doi_vault_slug(normalized_doi)
    vault_dir = raw_vault_dir / slug
    if not vault_dir.is_dir():
        raise FileNotFoundError(f"Vault directory not found for DOI {normalized_doi}: {vault_dir}")

    si_dst = vault_dir / "si.pdf"
    shutil.copy2(si_src, si_dst)
    si_sha = sha256_file(si_dst)

    parsed_path = vault_dir / "parsed_text.json"
    if parsed_path.is_file():
        parsed = json.loads(parsed_path.read_text(encoding="utf-8"))
    else:
        parsed = {"doi": normalized_doi, "vault_slug": slug, "main": None, "si": None}
    parsed["si"] = _extract_pdf_slices(si_dst, "si")
    parsed_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "vault_slug": slug,
        "si_pdf_sha256": si_sha,
        "si_page_count": parsed["si"]["page_count"],
    }


def load_parsed_text(raw_vault_dir: Path, normalized_doi: str) -> dict[str, Any]:
    slug = doi_vault_slug(normalized_doi)
    parsed_path = raw_vault_dir / slug / "parsed_text.json"
    if not parsed_path.is_file():
        raise FileNotFoundError(f"parsed_text.json not found for DOI {normalized_doi}: {parsed_path}")
    return json.loads(parsed_path.read_text(encoding="utf-8"))


def render_pdf_page_png(
    pdf_path: Path,
    output_path: Path,
    page: int,
    dpi: int = 150,
) -> Path:
    """Render a full PDF page to PNG (e.g., for multimodal inspection prior to cropping)."""
    pdf_file = Path(pdf_path)
    if not pdf_file.is_file():
        raise FileNotFoundError(f"PDF not found for rendering: {pdf_file}")
    with fitz.open(pdf_file) as doc:
        if page < 1 or page > len(doc):
            raise ValueError(f"Page {page} out of range (1..{len(doc)}) for {pdf_file.name}")
        pix = doc[page - 1].get_pixmap(dpi=dpi)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(output_path))
    return output_path


def crop_pdf_region(
    pdf_path: Path,
    output_path: Path,
    page: int,
    bbox: list[float],
    dpi: int = 200,
) -> Path:
    """Crop a region from a PDF page into a PNG image.

    `page` is 1-indexed. `bbox` is `[x0, y0, x1, y1]`: if all values are in [0, 1],
    they are treated as normalized page ratios; otherwise as absolute PDF point coordinates.
    """
    if len(bbox) != 4:
        raise ValueError("crop_box.bbox must have exactly 4 numeric values [x0, y0, x1, y1].")
    x0, y0, x1, y1 = [float(v) for v in bbox]
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"Invalid crop_box bbox (must satisfy x1 > x0 and y1 > y0): {bbox}")

    pdf_file = Path(pdf_path)
    if not pdf_file.is_file():
        raise FileNotFoundError(f"PDF not found for cropping: {pdf_file}")

    with fitz.open(pdf_file) as doc:
        if page < 1 or page > len(doc):
            raise ValueError(f"Page {page} out of range (1..{len(doc)}) for {pdf_file.name}")
        pdf_page = doc[page - 1]
        rect_page = pdf_page.rect
        if all(0.0 <= v <= 1.0 for v in (x0, y0, x1, y1)):
            clip = fitz.Rect(
                x0 * rect_page.width,
                y0 * rect_page.height,
                x1 * rect_page.width,
                y1 * rect_page.height,
            )
        else:
            clip = fitz.Rect(x0, y0, x1, y1)
        pix = pdf_page.get_pixmap(clip=clip, dpi=dpi)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(output_path))
    return output_path
