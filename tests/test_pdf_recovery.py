"""Fail closed on ambiguous, missing or over-budget optional PDF helpers."""
import hashlib
from io import BytesIO
import os
from pathlib import Path
import sys
import time
import zipfile

import pypdf
import pytest

from bibdesk_rag import pdf_recovery as recovery, worker
from bibdesk_rag.extractors import ExtractionOptions, extract_file
from tools.pdf_recovery_fixtures import SMALL_LIMITS, recovery_pdf


def tsv(page, text):
    def row(level, word):
        return f"{level}\t{page}\t0\t0\t0\t0\t0\t0\t10\t10\t100\t{word}\n"
    return (recovery.TSV_HEADER.replace(" ", "\t") + "\n" + row(1, "###PAGE###")
            + (row(5, text) if text else "")).encode()


def run(source, options):
    with pypdf.apply_configuration(**SMALL_LIMITS):
        result = extract_file(source, options)
    recovery.recover(source, options, result, deadline=time.monotonic() + 10,
                     remaining_bytes=worker.MAX_OUTPUT)
    return result


@pytest.fixture
def mixed(tmp_path):
    path = tmp_path / "document.pdf"
    path.write_bytes(recovery_pdf("normal", "font", "token", "expansion", "empty", "normal"))
    before = hashlib.sha256(path.read_bytes()).digest()
    yield path
    assert hashlib.sha256(path.read_bytes()).digest() == before


def test_only_eligible_physical_pages_and_primary_text_survive(mixed, monkeypatch):
    attempts = []

    def helper(command, **kwargs):
        page = int(command[-1])
        attempts.append(page)
        assert kwargs["stdin"].read() == mixed.read_bytes()
        assert kwargs["memory_mb"] == 256 and kwargs["timeout"] <= 5
        assert kwargs["output_bytes"] == 1024**2
        return worker.Output(tsv(page, f"Recovered{page}"), b"", 1000)

    monkeypatch.setattr(recovery, "_binary", lambda: Path("/unused"))
    monkeypatch.setattr(recovery, "_command", lambda binary, page, mb: [str(page)])
    monkeypatch.setattr(recovery, "run_bounded", helper)
    options = ExtractionOptions(pdf_recovery_pages=2)
    result = run(mixed, options)
    assert attempts == [2, 3] and result.status == "partial"
    assert [(c.page_start, c.text) for c in result.chunks] == [
        (1, "NormalProof1"), (2, "Recovered2"), (3, "Recovered3"), (6, "NormalProof6")]
    assert "Page 4: LimitReachedError: Limit reached while decompressing" in result.error
    assert "Page 5: no extractable text" in result.error
    assert result.error.count("recovered, verify") == 2
    attempts.clear()
    result = run(mixed, ExtractionOptions(pdf_recovery_pages=1))
    assert attempts == [2] and "Page 3: pdftotext (token-limit) skipped" in result.error


def test_unavailable_or_no_eligible_pages_never_launch(mixed, monkeypatch, tmp_path):
    monkeypatch.setattr(recovery, "_binary", lambda: None)
    monkeypatch.setattr(recovery, "run_bounded", lambda *a, **kw: pytest.fail("unexpected helper"))
    options = ExtractionOptions(pdf_recovery_pages=8)
    result = run(mixed, options)
    assert result.error.count("unavailable") == 2
    assert [c.text for c in result.chunks] == ["NormalProof1", "NormalProof6"]
    missing = tmp_path / "all.pdf"
    missing.write_bytes(recovery_pdf("font", "replacement"))
    result = worker.extract_file(missing, options)
    assert result.status == "no_text" and not result.chunks
    assert result.error.count("unavailable") == 2
    monkeypatch.setattr(recovery, "_binary", lambda: pytest.fail("unnecessary discovery"))
    normal = tmp_path / "normal.pdf"
    normal.write_bytes(recovery_pdf("normal"))
    assert worker.extract_file(normal, options).status == "ok"
    assert worker.extract_file(missing, ExtractionOptions()).status == "no_text"
    archive = tmp_path / "mixed.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("in.pdf", recovery_pdf("normal", "font"))
    result = worker.extract_file(archive, options)
    assert result.status == "partial" and "font-conflict" in result.members[0]["error"]
    assert result.chunks[0].member_path == "in.pdf" and result.chunks[0].page_start == 1


@pytest.mark.parametrize("data,reason", [
    (b"", "empty TSV"),
    (tsv(2, ""), "no words"),
    (tsv(1, "wrong"), "page mismatch"),
    (tsv(2, "ok") + tsv(2, "duplicate").split(b"\n", 1)[1], "duplicate page"),
    (tsv(2, "ok") + tsv(3, "wrong").split(b"\n", 1)[1], "page mismatch"),
    (tsv(2, "ok") + b"\xff", "invalid encoding"),
])
def test_helper_rejection_preserves_normal_pages(mixed, monkeypatch, data, reason):
    monkeypatch.setattr(recovery, "_binary", lambda: Path("/unused"))
    monkeypatch.setattr(recovery, "run_bounded", lambda *a, **kw: worker.Output(data, b"", 0))
    result = run(mixed, ExtractionOptions(pdf_recovery_pages=1))
    assert result.status == "partial" and [c.page_start for c in result.chunks] == [1, 6]
    assert "Page 2: pdftotext (font-conflict) failed" in result.error and reason in result.error


@pytest.mark.parametrize("behavior,reason", [
    ("time.sleep(6)", "timeout"),
    ("block = bytearray(32 * 1024**2); time.sleep(6)", "resource-limit"),
    ("os.write(2, b'x' * 8192); time.sleep(6)", "output limit"),
    ("os._exit(29)", "abnormally (29)"),
])
def test_helper_failure_bounded_and_reaped(mixed, monkeypatch, tmp_path, behavior, reason):
    pid = tmp_path / "pid"
    calls = []

    def command(binary, page, memory_mb):
        calls.append(page)
        return [sys.executable, "-I", "-c",
                "import os,sys,pathlib,time; "
                "pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); " + behavior, str(pid)]

    monkeypatch.setattr(recovery, "_binary", lambda: Path("/unused"))
    monkeypatch.setattr(recovery, "_command", command)
    monkeypatch.setattr(recovery, "PAGE_SECONDS", 1)
    monkeypatch.setattr(recovery, "PAGE_MEMORY_MB", 32)
    monkeypatch.setattr(recovery, "PAGE_OUTPUT", 4096)
    start = time.monotonic()
    result = run(mixed, ExtractionOptions(pdf_recovery_pages=1))
    assert time.monotonic() - start < 1 + worker.REAP_SECONDS + 0.5
    assert calls == [2] and reason in result.error
    assert result.status == "partial" and [c.page_start for c in result.chunks] == [1, 6]
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


def test_no_partial_page_when_remaining_chunk_or_text_budget_exhausted(mixed, monkeypatch):
    monkeypatch.setattr(recovery, "_binary", lambda: Path("/unused"))
    monkeypatch.setattr(recovery, "run_bounded", lambda *a, **kw: worker.Output(tsv(2, "x"*50), b"", 0))
    result = run(mixed, ExtractionOptions(pdf_recovery_pages=1, max_chunks=3,
                                          chunk_size=40, chunk_overlap=20))
    assert "text or chunk limit" in result.error and [c.page_start for c in result.chunks] == [1, 6]
    monkeypatch.setattr(recovery, "TOTAL_TEXT", 30)
    result = run(mixed, ExtractionOptions(pdf_recovery_pages=1))
    assert "text or chunk limit" in result.error and [c.page_start for c in result.chunks] == [1, 6]


@pytest.mark.parametrize("value", [True, -1, 33, 0.5])
def test_explicit_bounded_opt_in_only(value):
    with pytest.raises(ValueError, match="pdf_recovery_pages"):
        ExtractionOptions(pdf_recovery_pages=value)


def test_pypdf_exception_message_alone_cannot_nominate_page(monkeypatch):
    from bibdesk_rag.extractors.pdf import extract_pdf

    def failure(self, *args, **kwargs):
        raise ValueError("Reached maximum number of tokens per stream.")

    monkeypatch.setattr(pypdf.PageObject, "extract_text", failure)
    result = extract_pdf(BytesIO(recovery_pdf("normal")), ExtractionOptions(pdf_recovery_pages=1))
    assert not result.pdf_candidates and result.status == "no_text"



def test_changed_source_cannot_redirect_helper_input(mixed, monkeypatch, tmp_path):
    options = ExtractionOptions(pdf_recovery_pages=1)
    result = extract_file(mixed, options)
    link = tmp_path / "changed.pdf"
    link.symlink_to(mixed)
    monkeypatch.setattr(recovery, "_binary", lambda: Path("/unused"))
    monkeypatch.setattr(recovery, "run_bounded", lambda *a, **kw: pytest.fail("followed symlink"))
    recovery.recover(link, options, result, deadline=time.monotonic() + 2, remaining_bytes=1000)
    assert "unavailable" in result.error


def test_helper_uses_only_requested_page_on_standard_input(monkeypatch):
    binary = Path("/usr/bin/pdftotext")
    assert recovery._arguments(binary, 3) == [
        str(binary), "-tsv", "-enc", "UTF-8", "-f", "3", "-l", "3", "-", "-",
    ]
    monkeypatch.setattr(sys, "platform", "linux")
    assert recovery._command(binary, 3, 128)[-3:] == ["bibdesk_rag.pdf_recovery", "128", "3"]
