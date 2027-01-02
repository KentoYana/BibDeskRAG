"""Opt-in local Poppler recovery for specific missing pages of direct PDFs.

The indexer runs one helper at a time, after reaping the primary parser.
Only the primary parser can nominate a page. Never parse exception text
from SQLite, a ZIP member name or an attachment to decide what to execute.
"""
from __future__ import annotations

import os
from pathlib import Path
import stat
import sys
import time

from .extractors.common import ExtractedChunk, ExtractionOptions, ExtractionResult, split_text
from .worker import WorkerFailure, _limit_address_space, run_bounded

PAGE_SECONDS = 5
TOTAL_SECONDS = 30
PAGE_MEMORY_MB = 256
PAGE_OUTPUT = 1024**2
TOTAL_TEXT = 4 * 1024**2
TSV_HEADER = "level page_num par_num block_num line_num word_num left top width height conf text"


def _binary() -> Path | None:
    # Never resolve a command relative to cwd, a PDF path or an inherited PATH.
    for base in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        path = Path(base, "pdftotext")
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def _arguments(binary: Path, page: int) -> list[str]:
    return [str(binary), "-tsv", "-enc", "UTF-8", "-f", str(page), "-l", str(page), "-", "-"]


def _command(binary: Path, page: int, memory_mb: int) -> list[str]:
    if sys.platform == "linux":
        # Apply RLIMIT_AS before exec in an isolated process. The PID and
        # process group stay the same. No preexec_fn in a threaded parent.
        return [sys.executable, "-I", "-B", "-m", "bibdesk_rag.pdf_recovery",
                str(memory_mb), str(page)]
    return _arguments(binary, page)


def _text(data: bytes, page: int) -> str:
    """Accept one physical page with matching coordinates on every record."""
    lines = iter(data.decode("utf-8").split("\n"))
    if next(lines, "").split() != TSV_HEADER.split():
        raise ValueError("invalid or empty TSV")
    started = False
    words = []
    for line in lines:
        if not line:
            continue
        row = line.split("\t")
        if len(row) != 12 or row[1] != str(page):
            raise ValueError("page mismatch or malformed output")
        if row[0] == "1" and row[-1] == "###PAGE###" and not started:
            started = True
        elif not started or row[0] not in {"2", "3", "4", "5"}:
            raise ValueError("unexpected or duplicate page")
        elif row[0] == "5":
            if any(ord(c) < 32 for c in row[-1]):
                raise ValueError("invalid word")
            words.append(row[-1])
    text = " ".join(words).strip()
    if not text:
        raise ValueError("no words")
    return text


def _open_input(name, flags):
    # Do not block the supervisor on a FIFO or follow a final symlink if a
    # regular file is replaced between primary extraction and recovery.
    return os.open(name, flags | os.O_NONBLOCK | os.O_NOFOLLOW)


def recover(path: Path, options: ExtractionOptions, result: ExtractionResult,
            *, deadline: float, remaining_bytes: int) -> None:
    """Add complete pages only within the remaining primary chunk and time budgets."""
    deadline = min(deadline, time.monotonic() + TOTAL_SECONDS)
    remaining_bytes = min(remaining_bytes, TOTAL_TEXT)
    memory_mb = min(options.worker_memory_mb, PAGE_MEMORY_MB)
    binary = _binary()
    seen = {chunk.page_start for chunk in result.chunks}
    reports = []
    attempts = 0
    for number, reason in result.pdf_candidates:
        if number in seen:
            continue
        seen.add(number)
        label = f"Page {number}: pdftotext ({reason})"
        timeout = min(PAGE_SECONDS, deadline - time.monotonic())
        if binary is None:
            reports.append(f"{label} unavailable")
            continue
        if (attempts >= options.pdf_recovery_pages or timeout <= 0 or remaining_bytes <= 0
                or len(result.chunks) >= options.max_chunks):
            reports.append(f"{label} skipped (recovery budget)")
            continue
        attempts += 1
        try:
            with open(path, "rb", opener=_open_input) as source:
                info = os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > options.max_file_bytes:
                    raise ValueError("input limit")
                output = run_bounded(_command(binary, number, memory_mb), stdin=source,
                                     timeout=timeout, memory_mb=memory_mb, output_bytes=PAGE_OUTPUT)
            text = _text(output.stdout, number)
            additions = []
            cost = 0
            for part in split_text(text, options):
                cost += len(part.encode("utf-8"))
                if cost > remaining_bytes or len(result.chunks) + len(additions) >= options.max_chunks:
                    raise ValueError("text or chunk limit")
                additions.append(ExtractedChunk(part, "pdf-pdftotext", number, number))
        except WorkerFailure as exc:
            reports.append(f"{label} failed ({exc.status}, {exc})")
        except (OSError, RuntimeError):
            reports.append(f"{label} unavailable or could not run with limits")
        except UnicodeError:
            reports.append(f"{label} failed (invalid encoding)")
        except ValueError as exc:
            reports.append(f"{label} failed ({exc})")
        else:
            warning = "recovered, verify text and reading order"
            if output.stderr:
                warning += ", stderr warning"
            if "\ufffd" in text:
                warning += ", U+FFFD replacement"
            reports.append(f"{label} {warning}")
            result.chunks.extend(additions)
            remaining_bytes -= cost
    result.chunks.sort(key=lambda chunk: chunk.page_start)
    result.error = "; ".join([*reports, result.error or ""]).rstrip("; ")
    if result.chunks:
        result.status = "partial"


if __name__ == "__main__":
    # Only Linux needs this launcher. Resolve again from the fixed locations.
    memory, number = map(int, sys.argv[1:])
    binary = _binary()
    if not binary or not 1 <= memory <= PAGE_MEMORY_MB or not 1 <= number <= 1000000:
        sys.exit(1)
    _limit_address_space(memory)
    os.execv(binary, _arguments(binary, number))
