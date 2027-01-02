"""Generated PDFs through the indexing worker, CLI and read-only MCP."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from bibdesk_rag import cli, worker
from bibdesk_rag.mcp_server import MCPServer
from test_mcp import initialize, tool
from tools.pdf_recovery_fixtures import SMALL_LIMITS, recovery_pdf


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def library(tmp_path, monkeypatch, capsys, request):
    # Trigger pypdf's real exceptions in the isolated interpreter without a
    # huge PDF, relaxing a production limit or adding a test hook to the app.
    command = worker._command

    def tiny_stream_limits(path, options):
        args = command(path, options)
        index = args.index("-m")
        script = (
            "import pypdf, runpy\n"
            f"with pypdf.apply_configuration(**{SMALL_LIMITS!r}):\n"
            f"    runpy.run_module({args[index + 1]!r}, run_name='__main__')"
        )
        return [*args[:index], "-c", script, *args[index + 2:]]

    monkeypatch.setattr(worker, "_command", tiny_stream_limits)
    pdfs = {
        "Mixed": ("normal", "font", "token", "expansion", "empty", "normal"),
        "Conflict": ("font", "replacement"),
        "Healthy": ("normal",),
    }
    bib = tmp_path / "generated.bib"
    bib.write_text("".join(
        f"@article{{{key},title={{Fixture}},doi={{10.1234/{key.lower()}}},"
        f"Bdsk-File-1={{{key}.pdf}}}}\n" for key in pdfs
    ))
    sources = {}
    for key, kinds in pdfs.items():
        path = tmp_path / f"{key}.pdf"
        path.write_bytes(recovery_pdf(*kinds))
        sources[key] = path.resolve()
    config = tmp_path / "settings.toml"
    config.write_text('bib = "generated.bib"\ndatabase = "derived/index.sqlite3"\n'
                      + ('[extraction]\npdf_recovery_pages = 8\n' if request.param else ''))
    before = {p: _hash(p) for p in (config, bib, *sources.values())}

    def run(*args):
        assert cli.main(["--temp", str(config), *args, "--format", "json"]) == 0
        return json.loads(capsys.readouterr().out)

    report = run("--index", "update")
    assert report["files_extracted"] == 3
    server = MCPServer(config)
    initialize(server)
    for key in pdfs:
        doi = f"10.1234/{key.lower()}"
        paper, = run("--paper", "search", doi, "--scope", "metadata")
        assert paper["citekey"] == key
        assert tool(server, "search_papers", query=doi)[0]["citekey"] == key
    yield run, server, sources
    assert {p: _hash(p) for p in before} == before


def _lookup(run, server, key, word):
    results = run("--paper", "search", word, "--scope", "fulltext", "--citekey", key)
    assert tool(server, "search_fulltext", query=word, citekeys=[key]) == results
    return results


def _check_primary(run, server, path):
    for page in (1, 6):
        word = f"NormalProof{page}"
        hit, = _lookup(run, server, "Mixed", word)
        assert hit["snippet"] == word and hit["extraction_method"] == "pypdf"
        assert hit["page_start"] == hit["page_end"] == page
        assert hit["file_path"] == str(path) and hit["content_hash"] == _hash(path)
    assert not _lookup(run, server, "Mixed", "ExpansionProof4")


@pytest.mark.parametrize("library", [False], indirect=True)
def test_default_keeps_primary_pages_without_recovery(library):
    run, server, sources = library
    assert tool(server, "get_index_status")["counts"]["chunks"] == 3
    _check_primary(run, server, sources["Mixed"])
    for word in ("GlyphProof2", "TokenProof3"):
        assert not _lookup(run, server, "Mixed", word)


def _check_recovered(run, server, path, page, word, reason):
    key = path.stem
    hit, = _lookup(run, server, key, word)
    chunk = tool(server, "get_chunk", chunk_id=hit["chunk_id"])
    assert chunk["text"] == hit["snippet"] and chunk["text"].count(word) == 1
    citation, = chunk["citations"]
    assert citation["citekey"] == key and citation["doi"] == hit["doi"]
    context = run("--paper", "context", word, "--scope", "fulltext", "--citekey", key)
    mcp = tool(server, "build_context", query=word, scope="fulltext", citekeys=[key])
    assert context["context"] == mcp["context"]
    assert word in context["context"]
    cli_ref, = context["results"]
    mcp_ref, = mcp["results"]
    for record in (hit, cli_ref, mcp_ref):
        assert record["citekey"] == key and record["doi"] == citation["doi"]
    for record in (hit, chunk, cli_ref, mcp_ref):
        assert record["source_type"] == "pdf" and record["extraction_method"] == "pdftotext"
        assert record["extraction_status"] == "partial"
        assert record["file_path"] == str(path) and record["content_hash"] == _hash(path)
        assert record["chunk_id"] == hit["chunk_id"]
        assert record["page_start"] == record["page_end"] == page
        warning = record["extraction_warning"]
        assert reason in warning and "pdftotext" in warning
    if reason == "font-conflict":
        text = "".join(chunk["text"].split())
        assert "ColumnBeta" in text and "1+2=3" in text and "x±y" in text
        assert "stderr" in hit["extraction_warning"]
    return chunk


POPPLER_PATHS = [Path(base, "pdftotext") for base in (
    "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"
)]


@pytest.mark.skipif(
    not any(p.is_file() and os.access(p, os.X_OK) for p in POPPLER_PATHS),
    reason="Optional local Poppler pdftotext is not installed",
)
@pytest.mark.parametrize("library", [True], indirect=True)
def test_poppler_page_citations_and_selective_retry(library, tmp_path):
    run, server, sources = library
    database = tmp_path / "derived/index.sqlite3"
    healthy, = _lookup(run, server, "Healthy", "NormalProof1")
    for attempt in range(2):
        if attempt:
            report = run("--index", "update", "--retry-status", "partial")
            assert report["retry"] == {"selected": 2, "attempted": 2}
            assert report["files_extracted"] == 2 and report["files_reused"] == 1
        before = _hash(database)
        status = tool(server, "get_index_status")
        assert status["extraction_status"] == {"partial": 2, "ok": 1}
        assert status["counts"]["chunks"] == 7
        assert _lookup(run, server, "Healthy", "NormalProof1") == [healthy]
        _check_primary(run, server, sources["Mixed"])
        _check_recovered(run, server, sources["Mixed"], 2, "GlyphProof2", "font-conflict")
        _check_recovered(run, server, sources["Mixed"], 3, "TokenProof3", "token-limit")
        _check_recovered(run, server, sources["Conflict"], 1, "GlyphProof1", "font-conflict")
        damaged = _check_recovered(
            run, server, sources["Conflict"], 2, "GlyphProof2", "font-conflict"
        )
        assert "\ufffd" in damaged["text"] and "U+FFFD" in damaged["extraction_warning"]
        assert _hash(database) == before
    assert run("--index", "update", "--verify-hashes")["files_reused"] == 3
