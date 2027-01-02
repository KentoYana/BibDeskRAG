"""Measure real local workers on three generated PDFs, without an index or library.

Run with .venv/bin/python tools/measure_pdf_recovery.py. RSS samples can miss
short-lived peaks. The separate OS high-water mark is the largest child, not
simultaneous or summed usage. All times are a single run, including startup.
"""

import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import pypdf

from bibdesk_rag import pdf_recovery, worker
from bibdesk_rag.extractors import ExtractionOptions

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.pdf_recovery_fixtures import SMALL_LIMITS, recovery_pdf


CASES = {
    "normal": ("normal",),
    "mixed": ("normal", "font", "token", "expansion", "empty", "normal"),
    "all_conflicts": ("font", "replacement"),
}
REASONS = {"font": "font-conflict", "replacement": "font-conflict", "token": "token-limit"}


def measure(path, kinds, options):
    path.write_bytes(recovery_pdf(*kinds))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    command = worker._command
    bounded = worker.run_bounded
    primary, helpers = [], []

    def tiny_limits(path, options):
        # Lower only the isolated test reader's budgets. Use the real worker
        # entry point and supervisor for both extraction stages.
        args = command(path, options)
        i = args.index("-m")
        script = (
            "import pypdf, runpy\n"
            f"with pypdf.apply_configuration(**{SMALL_LIMITS!r}):\n"
            f"    runpy.run_module({args[i + 1]!r}, run_name='__main__')"
        )
        return [*args[:i], "-c", script, *args[i + 2:]]

    def observe(records):
        def run(*args, **kwargs):
            start = perf_counter()
            output = bounded(*args, **kwargs)
            records.append({"ms": round(1000 * (perf_counter() - start), 3),
                            "sampled_peak_rss_bytes": output.peak_rss})
            return output
        return run

    with (
        patch.object(worker, "_command", tiny_limits),
        patch.object(worker, "run_bounded", observe(primary)),
        patch.object(pdf_recovery, "run_bounded", observe(helpers)),
    ):
        start = perf_counter()
        result = worker.extract_file(path, options)
        elapsed = perf_counter() - start

    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    targets = [(n, REASONS[k]) for n, k in enumerate(kinds, 1) if k in REASONS]
    assert result.pdf_candidates == targets, result.error
    assert result.status == ("partial" if targets else "ok"), result.error
    assert len(primary) == 1 and len(helpers) == len(targets), result.error
    expected = [n for n, k in enumerate(kinds, 1) if k not in {"empty", "expansion"}]
    assert [c.page_start for c in result.chunks] == expected, result.error
    recovered = []
    for chunk in result.chunks:
        page = chunk.page_start
        assert page == chunk.page_end
        kind = kinds[page - 1]
        if kind == "normal":
            assert chunk.source_type == "pdf" and chunk.text == f"NormalProof{page}"
            continue
        assert chunk.source_type == "pdf-pdftotext"
        recovered.append(page)
        if kind == "token":
            assert chunk.text == f"TokenProof{page}"
        else:
            text = "".join(chunk.text.split())
            assert all(s in text for s in (f"GlyphProof{page}", "ColumnBeta", "1+2=3", "x±y"))
            assert ("\ufffd" in text) == (kind == "replacement")
    assert recovered == [n for n, _ in targets]
    return {
        "sha256": digest, "source_unchanged": True, "status": result.status,
        "pages": len(kinds), "primary_pages": len(result.chunks) - len(recovered),
        "target_pages": len(targets), "recovered_pages": len(recovered),
        "unrecovered_targets": len(targets) - len(recovered),
        "ineligible_missing_pages": len(kinds) - len(expected),
        "elapsed_ms": round(1000 * elapsed, 3), "pypdf": primary[0],
        "pdftotext": [dict(page=n, **sample) for n, sample in zip(recovered, helpers, strict=True)],
    }


def main():
    binary = pdf_recovery._binary()
    if binary is None:
        raise SystemExit("This measurement requires local Poppler pdftotext.")
    options = ExtractionOptions(pdf_recovery_pages=8)
    with TemporaryDirectory(prefix="bibdesk-pdf-measure-") as directory:
        root = Path(directory)
        with patch.dict(os.environ, HOME=directory, XDG_CACHE_HOME=directory, TMPDIR=directory):
            cases = {name: measure(root / f"{name}.pdf", kinds, options)
                     for name, kinds in CASES.items()}
    high_water = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    rows = list(cases.values())
    totals = {k: sum(row[k] for row in rows) for k in (
        "pages", "primary_pages", "target_pages", "recovered_pages",
        "unrecovered_targets", "ineligible_missing_pages",
    )}
    totals.update(
        attachments=len(rows), targeted_attachments=sum(bool(r["target_pages"]) for r in rows),
        attachments_with_recovery=sum(bool(r["recovered_pages"]) for r in rows),
        attachments_with_unrecovered_targets=sum(bool(r["unrecovered_targets"]) for r in rows),
        newly_searchable_attachments=sum(
            not r["primary_pages"] and bool(r["recovered_pages"]) for r in rows
        ),
    )
    print(json.dumps({
        "os": sys.platform, "machine": platform.machine(), "python": platform.python_version(),
        "pypdf": pypdf.__version__, "pdftotext": Path(binary).name, "test_limits": SMALL_LIMITS,
        "poll_seconds": worker.POLL_SECONDS, "cases": cases, "totals": totals,
        "largest_child_maxrss_bytes": high_water * (1 if sys.platform == "darwin" else 1024),
    }, indent=2))


if __name__ == "__main__":
    main()
