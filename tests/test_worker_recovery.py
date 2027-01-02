"""Process and transaction recovery against a generated, explicitly selected library."""

from contextlib import closing
import hashlib
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

import pytest

from bibdesk_rag import cli, worker
from bibdesk_rag.config import load_config
from bibdesk_rag.database import connect, index_state
from bibdesk_rag.indexer import index_library
from bibdesk_rag.search import SQLiteSearch


def hashes(paths):
    return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


@pytest.fixture
def library(tmp_path):
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    first.write_text("term,value\nfirsttoken,1\n")
    second.write_text("term,value\nsecondtoken,2\n")
    bib = tmp_path / "generated.bib"
    bib.write_text("@article{Mock,title={Generated},Bdsk-File-1={first.csv},"
                   "Bdsk-File-2={second.csv}}\n")
    settings = tmp_path / "generated.toml"
    settings.write_text('bib = "generated.bib"\ndatabase = "derived/index.sqlite3"\n'
                        '[extraction]\nworker_timeout_seconds = 20\n')
    before = hashes((settings, bib, first, second))
    config = load_config(settings)
    assert not index_library(config, config_path=settings)["errors"]
    yield config, settings
    assert hashes(before) == before


def snapshot(config):
    with closing(connect(config.database, readonly=True, bib=config.bib)) as db:
        assert db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        search = SQLiteSearch(db)
        return (index_state(db), search.search_fulltext("firsttoken"),
                search.search_fulltext("secondtoken"))


def test_worker_exit_continues_and_retry_replaces_only_failed_attachment(
    library, tmp_path, monkeypatch
):
    config, settings = library
    command = worker._command
    calls = []
    marker = tmp_path / "crashed.pid"

    def crash_first(path, options):
        calls.append(path.name)
        if path.name == "first.csv":
            return [
                sys.executable, "-I", "-c",
                "import os, pathlib, sys; pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); "
                "os._exit(37)", str(marker),
            ]
        return command(path, options)

    with monkeypatch.context() as patch:
        patch.setattr(worker, "_command", crash_first)
        report = index_library(config, config_path=settings, rebuild=True)
    assert calls == ["first.csv", "second.csv"]
    if os.name == "posix":
        with pytest.raises(ProcessLookupError):
            os.kill(int(marker.read_text()), 0)
    assert report["remaining_issues"] == {"error": 1}
    assert len(report["errors"]) == 1
    assert Path(report["errors"][0]["path"]).name == "first.csv"
    state, missing, healthy = snapshot(config)
    assert state["extraction_status"] == {"ok": 1, "error": 1}
    assert not missing and len(healthy) == 1  # No stale hit from the previous index.
    retried = index_library(config, config_path=settings, retry_statuses=["error"])
    assert retried["retry"] == {"selected": 1, "attempted": 1}
    assert retried["files_extracted"] == retried["files_reused"] == 1
    assert retried["resolved_issues"] == 1 and not retried["remaining_issues"]
    after, recovered, reused = snapshot(config)
    assert after["counts"]["chunks"] == 2 and len(recovered) == 1
    assert recovered[0]["citekey"] == "Mock" and recovered[0]["row_start"] == 2
    assert reused[0]["chunk_id"] == healthy[0]["chunk_id"]
    assert index_library(config, config_path=settings)["files_extracted"] == 0


def test_worker_launch_failure_rolls_back_previous_attachment(library, monkeypatch):
    config, settings = library
    before = snapshot(config)
    command = worker._command
    calls = []

    def fail_second(path, options):
        calls.append(path.name)
        if path.name == "second.csv":
            return [str(settings.parent / "nonexistent-worker")]
        return command(path, options)

    with monkeypatch.context() as patch:
        patch.setattr(worker, "_command", fail_second)
        with pytest.raises(RuntimeError, match="Could not start extraction worker"):
            index_library(config, config_path=settings, rebuild=True)
    assert calls == ["first.csv", "second.csv"]
    assert snapshot(config) == before
    assert index_library(config, config_path=settings)["files_reused"] == 2


# The child publishes its own PID only after the first extraction has completed
# in the CLI's still-uncommitted transaction. No timing assumptions about startup.
BLOCK_SECOND = r"""
import sys
from bibdesk_rag import cli, worker

command = worker._command
def block_second(path, options):
    if path.name == "second.csv":
        return [sys.executable, "-I", "-c",
                "import os, pathlib, sys, time; "
                "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()) + '\\n'); "
                "time.sleep(15)", sys.argv[2]]
    return command(path, options)

worker._command = block_second
raise SystemExit(cli.main(["--temp", sys.argv[1], "--index", "rebuild", "--format", "json"]))
"""


@pytest.mark.skipif(os.name != "posix", reason="POSIX SIGINT and PID liveness checks")
def test_cli_sigint_reaps_worker_rejects_concurrent_writer_and_restores_index(
    library, tmp_path, monkeypatch, capsys
):
    config, settings = library
    before = snapshot(config)
    marker = tmp_path / "blocked.pid"
    process = subprocess.Popen(
        [sys.executable, "-I", "-c", BLOCK_SECOND, str(settings), str(marker)],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 10
        while not marker.exists() or not marker.read_text().endswith("\n"):
            if process.poll() is not None:
                pytest.fail(f"CLI exited before worker startup: {process.communicate(timeout=2)}")
            if time.monotonic() >= deadline:
                pytest.fail("Generated worker did not signal readiness")
            time.sleep(0.01)
        pid = int(marker.read_text())
        os.kill(pid, 0)
        assert snapshot(config) == before

        # Use SQLite's real writer lock, shortening its busy wait for this contender.
        sql_connect = sqlite3.connect

        def impatient(*args, **kwargs):
            kwargs["timeout"] = 0.1
            return sql_connect(*args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(sqlite3, "connect", impatient)
            assert cli.main(["--temp", str(settings), "--index", "update"]) == 1
            assert "locked" in capsys.readouterr().err.lower()
        process.send_signal(signal.SIGINT)
        stdout, stderr = process.communicate(timeout=5)
        assert process.returncode == 130 and "interrupted" in stderr
        assert not stdout
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:
                process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=3)

    assert snapshot(config) == before
    assert index_library(config, config_path=settings)["files_reused"] == 2
    assert snapshot(config)[0]["index_generation"] != before[0]["index_generation"]
