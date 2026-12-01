from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import fitz  # PyMuPDF
import pymupdf4llm

logger = logging.getLogger(__name__)

_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)
_ALNUM_RE = re.compile(r"[A-Za-z0-9]")

OCRCallable = Callable[[bytes], str]


@dataclass
class ParsedPage:
    """Extracted markdown and metadata for a single 1-indexed PDF page."""

    page_number: int
    file_name: str
    subject: str
    markdown_text: str
    headings: list[str]
    primary_heading: str
    is_scanned: bool = False
    ocr_applied: bool = False
    is_empty: bool = False
    warning: Optional[str] = None


@dataclass
class ParsedDocument:
    """Result of parsing an entire PDF document page by page."""

    file_name: str
    subject: str
    page_count: int
    pages: list[ParsedPage] = field(default_factory=list)
    scanned_pages: list[int] = field(default_factory=list)
    ocr_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class PDFPageLimitError(ValueError):
    """Raised when an uploaded PDF exceeds the maximum permitted page count."""

    def __init__(self, page_count: int, max_pages: int) -> None:
        self.page_count = page_count
        self.max_pages = max_pages
        super().__init__(
            f"PDF has {page_count} pages. Maximum allowed is {max_pages} pages per file."
        )


class PDFParser:
    """Page-by-page PDF parser powered by PyMuPDF4LLM with fast large-PDF mode & OCR fallback."""

    def __init__(
        self,
        min_text_chars: int = 25,
        ocr_dpi: int = 200,
        ocr_fn: Optional[OCRCallable] = None,
        max_pages: int = 250,
        fast_extract_threshold: int = 60,
    ) -> None:
        self.min_text_chars = min_text_chars
        self.ocr_dpi = ocr_dpi
        self._custom_ocr_fn = ocr_fn
        self.max_pages = max_pages
        self.fast_extract_threshold = fast_extract_threshold
        self._rapidocr_engine = None
        self._rapidocr_checked = False

    def parse(
        self,
        pdf_path: Path | str,
        subject: str,
        file_name: Optional[str] = None,
    ) -> ParsedDocument:
        path = Path(pdf_path)
        resolved_name = file_name or path.name

        with fitz.open(str(path)) as doc:
            page_count = len(doc)
            if page_count > self.max_pages:
                raise PDFPageLimitError(page_count, self.max_pages)

            if page_count > self.fast_extract_threshold:
                raw_pages = self._extract_fast_blocks_pages(doc)
            else:
                raw_pages = self._extract_markdown_pages(doc)

            parsed_pages: list[ParsedPage] = []
            scanned_pages: list[int] = []
            ocr_pages: list[int] = []
            warnings: list[str] = []
            active_heading = "General"

            for idx in range(page_count):
                page_number = idx + 1  # Strict 1-indexed page number
                page = doc[idx]
                md_text = (raw_pages[idx] or "").strip()

                meaningful_chars = len(_ALNUM_RE.findall(md_text))
                has_images = len(page.get_images(full=True)) > 0
                has_drawings = len(page.get_drawings()) > 0
                looks_scanned_or_empty = meaningful_chars < self.min_text_chars

                is_scanned = False
                ocr_applied = False
                is_empty = False
                warning: Optional[str] = None

                if looks_scanned_or_empty:
                    if has_images or has_drawings:
                        is_scanned = True
                        scanned_pages.append(page_number)
                        ocr_text, ocr_ok, ocr_err = self._run_ocr(page)
                        if ocr_ok and len(_ALNUM_RE.findall(ocr_text)) >= self.min_text_chars:
                            md_text = ocr_text.strip()
                            ocr_applied = True
                            ocr_pages.append(page_number)
                        elif ocr_ok and ocr_text.strip():
                            md_text = ocr_text.strip()
                            ocr_applied = True
                            ocr_pages.append(page_number)
                        else:
                            warning = (
                                f"Page {page_number} appears scanned; "
                                f"{ocr_err or 'OCR extracted insufficient text.'}"
                            )
                            warnings.append(warning)
                    else:
                        is_empty = meaningful_chars == 0
                        if is_empty:
                            is_scanned = True
                            scanned_pages.append(page_number)
                            warning = f"Page {page_number} contains no extractable text."
                            warnings.append(warning)

                headings = self._extract_headings(md_text)
                if headings:
                    primary_heading = headings[0]
                    active_heading = headings[-1]
                else:
                    primary_heading = active_heading

                parsed_pages.append(
                    ParsedPage(
                        page_number=page_number,
                        file_name=resolved_name,
                        subject=subject,
                        markdown_text=md_text,
                        headings=headings if headings else [primary_heading],
                        primary_heading=primary_heading,
                        is_scanned=is_scanned,
                        ocr_applied=ocr_applied,
                        is_empty=is_empty,
                        warning=warning,
                    )
                )

        return ParsedDocument(
            file_name=resolved_name,
            subject=subject,
            page_count=page_count,
            pages=parsed_pages,
            scanned_pages=scanned_pages,
            ocr_pages=ocr_pages,
            warnings=warnings,
        )

    def _extract_markdown_pages(self, doc: fitz.Document) -> list[str]:
        """Extract markdown page-by-page using PyMuPDF4LLM, preserving exact page alignment."""
        try:
            chunks = pymupdf4llm.to_markdown(doc, page_chunks=True, show_progress=False)
            if isinstance(chunks, list) and len(chunks) == doc.page_count:
                return [
                    str(item.get("text", "") if isinstance(item, dict) else item)
                    for item in chunks
                ]
        except Exception as exc:
            logger.warning("pymupdf4llm page_chunks extraction failed, falling back per-page: %s", exc)

        pages_text: list[str] = []
        for idx in range(doc.page_count):
            try:
                page_md = pymupdf4llm.to_markdown(doc, pages=[idx], show_progress=False)
                pages_text.append(str(page_md or ""))
            except Exception as exc:
                logger.warning("pymupdf4llm failed on page %d, falling back to plain text: %s", idx + 1, exc)
                pages_text.append(doc[idx].get_text("text") or "")
        return pages_text

    @staticmethod
    def _extract_fast_blocks_pages(doc: fitz.Document) -> list[str]:
        """
        Fast page-by-page extraction using PyMuPDF `get_text("blocks")` for large PDFs
        (> 60 pages), formatting lightweight Markdown paragraphs & short headings.
        """
        pages_text: list[str] = []
        for idx in range(len(doc)):
            page = doc[idx]
            blocks = page.get_text("blocks") or []
            # Text blocks have block[6] == 0; sort top-to-bottom, left-to-right
            text_blocks = [
                b for b in blocks if len(b) >= 7 and b[6] == 0 and str(b[4]).strip()
            ]
            text_blocks.sort(key=lambda b: (round(float(b[1]), 1), float(b[0])))

            formatted: list[str] = []
            for b in text_blocks:
                raw = " ".join(
                    line.strip() for line in str(b[4]).splitlines() if line.strip()
                )
                if not raw:
                    continue
                if len(raw) <= 80 and not raw.endswith((".", ",", ";", ":")):
                    formatted.append(f"## {raw}")
                else:
                    formatted.append(raw)
            pages_text.append("\n\n".join(formatted))
        return pages_text

    def _run_ocr(self, page: fitz.Page) -> tuple[str, bool, Optional[str]]:
        """Render a PDF page to an image and run available OCR fallback."""
        try:
            pix = page.get_pixmap(dpi=self.ocr_dpi)
            img_bytes = pix.tobytes("png")
        except Exception as exc:
            return "", False, f"Failed to render page for OCR: {exc}"

        if self._custom_ocr_fn is not None:
            try:
                text = self._custom_ocr_fn(img_bytes)
                return text, bool(text and text.strip()), None
            except Exception as exc:
                return "", False, f"Custom OCR failed: {exc}"

        # Try RapidOCR (pure-Python / ONNX Runtime)
        engine = self._get_rapidocr_engine()
        if engine is not None:
            try:
                result, _ = engine(img_bytes)
                if result:
                    lines = [item[1] for item in result if len(item) >= 2 and item[1]]
                    text = "\n".join(lines).strip()
                    return text, bool(text), None
                return "", True, None
            except Exception as exc:
                logger.warning("RapidOCR failed on page %d: %s", page.number + 1, exc)

        # Try pytesseract fallback if system Tesseract is installed
        try:
            import io
            import pytesseract
            from PIL import Image

            image = Image.open(io.BytesIO(img_bytes))
            text = pytesseract.image_to_string(image).strip()
            return text, bool(text), None
        except Exception as exc:
            return "", False, f"OCR unavailable or failed ({exc})."

    def _get_rapidocr_engine(self):
        if self._rapidocr_checked:
            return self._rapidocr_engine
        self._rapidocr_checked = True
        try:
            from rapidocr_onnxruntime import RapidOCR

            self._rapidocr_engine = RapidOCR()
        except Exception as exc:
            logger.info("RapidOCR not available: %s", exc)
            self._rapidocr_engine = None
        return self._rapidocr_engine

    @staticmethod
    def _extract_headings(markdown_text: str) -> list[str]:
        headings: list[str] = []
        for match in _HEADING_RE.finditer(markdown_text):
            cleaned = match.group(1).strip().strip("*_").strip()
            if cleaned:
                headings.append(cleaned)
        return headings
