"""Page-bounded text extraction using pypdf, without OCR or remote services."""

from __future__ import annotations

from typing import BinaryIO

from pypdf import PdfReader, apply_configuration
from pypdf.errors import LimitReachedError, PdfReadError

from .common import (
    MAX_RECOVERY_PAGES, ExtractionOptions, ExtractionResult, ExtractedChunk, append_chunk, split_text,
)


# Text extraction must never auto-discover and launch an image decoder.
@apply_configuration(jbig2dec_binary=None)
def extract_pdf(source: BinaryIO, options: ExtractionOptions) -> ExtractionResult:
    chunks: list[ExtractedChunk] = []
    problems: list[str] = []
    candidates = []
    try:
        reader = PdfReader(source, strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            return ExtractionResult(
                status="encrypted", error="PDF requires a password; no text extracted"
            )
        for number, page in enumerate(reader.pages, 1):
            try:
                text = page.extract_text() or ""
            except MemoryError:
                raise
            except Exception as exc:
                # Match just the two pinned pypdf failures. Never retry
                # expansion limits, arbitrary errors, blank or successful pages.
                reason = None
                if (isinstance(exc, PdfReadError)
                        and str(exc).startswith("More than one /FontFile found in ")):
                    reason = "font-conflict"
                elif (isinstance(exc, LimitReachedError)
                      and str(exc) == "Reached maximum number of tokens per stream."):
                    reason = "token-limit"
                if reason:
                    if len(candidates) < MAX_RECOVERY_PAGES and number <= 1000000:
                        candidates.append((number, reason))
                        problems.append(f"Page {number}: pypdf {reason}")
                    else:
                        problems.append(f"Page {number}: pypdf {reason}, recovery budget exceeded")
                else:
                    problems.append(f"Page {number}: {type(exc).__name__}: {str(exc)[:500]}")
                continue
            if not text.strip():
                problems.append(
                    f"Page {number}: no extractable text (possibly image-only; OCR not enabled)"
                )
            for part in split_text(text, options):
                append_chunk(
                    chunks, ExtractedChunk(part, "pdf", page_start=number, page_end=number), options
                )
        if problems:
            return ExtractionResult(chunks, "partial" if chunks else "no_text", "; ".join(problems),
                                    pdf_candidates=candidates)
        if not chunks:
            return ExtractionResult(status="no_text", error="PDF has no extractable text pages")
        return ExtractionResult(chunks)
    except MemoryError:
        raise
    except Exception as exc:
        problems.append(f"{type(exc).__name__}: {str(exc)[:500]}")
        # A document-wide failure can make later page identity ambiguous.
        return ExtractionResult(chunks, "partial" if chunks else "error", "; ".join(problems))
