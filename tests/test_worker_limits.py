"""Exercise bounded disposable workers with small generated inputs only."""
from contextlib import closing
from dataclasses import replace
import errno
import hashlib
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

import pytest

from bibdesk_rag import worker
from bibdesk_rag.config import Config
from bibdesk_rag.database import connect, doctor
from bibdesk_rag.extractors import ExtractionOptions
from bibdesk_rag.indexer import index_library
from bibdesk_rag.search import SQLiteSearch


@pytest.mark.parametrize("key, value", [
    ("worker_timeout_seconds", v) for v in (0, 86401, 1.5, True)
] + [
    ("worker_memory_mb", v) for v in (-1, 65537, False, "1024")
])
def test_invalid_limit(key, value):
    with pytest.raises(ValueError, match=key):
        ExtractionOptions(**{key: value})


@pytest.mark.parametrize("status", ["timeout", "resource-limit"])
def test_real_limits_retry_and_retention(tmp_path, monkeypatch, status):
    slow, good = tmp_path / "test.csv", tmp_path / "good.csv"
    slow.write_text("gene\nRetryProof\n")
    good.write_text("gene\nHealthyProof\n")
    bib = tmp_path / "refs.bib"
    bib.write_text("@article{A,title={Mock},Bdsk-File-1={test.csv},Bdsk-File-2={good.csv}}")
    before = {p: hashlib.sha256(p.read_bytes()).digest() for p in (slow, good, bib)}
    config = Config(bib, tmp_path / "derived/index.sqlite3",
                    ExtractionOptions(worker_timeout_seconds=1, worker_memory_mb=64))
    command = worker._command
    marker = tmp_path / "pid"
    allocation = "block = bytearray(60 * 1024**2)" if status == "resource-limit" else "pass"

    def simulate(path, options):
        if path == slow:
            return [sys.executable, "-I", "-c",
                    "import os, time, sys, pathlib; "
                    "pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); "
                    + allocation + "; time.sleep(8)", str(marker)]
        return command(path, options)

    events = []
    with monkeypatch.context() as patch:
        patch.setattr(worker, "_command", simulate)
        start = time.monotonic()
        result = index_library(config, progress=events.append)
        assert time.monotonic() - start < 1 + worker.REAP_SECONDS + 0.5
        assert result["remaining_issues"] == {status: 1}, result
        assert events[-1].files_failed == 1
        with pytest.raises(ProcessLookupError):
            os.kill(int(marker.read_text()), 0)
        with closing(connect(config.database, readonly=True)) as db:
            assert doctor(db)["ok"]
            search = SQLiteSearch(db)
            assert not search.search_fulltext("RetryProof")
            saved, = search.search_fulltext("HealthyProof")
        assert index_library(config)["files_hashed"] == 0
        assert index_library(config, verify_hashes=True)["files_reused"] == 2
    config.extraction = replace(config.extraction, worker_memory_mb=256, worker_timeout_seconds=10)
    report = index_library(config, retry_citekeys=["A"], retry_statuses=[status])
    assert report["retry"] == {"selected": 1, "attempted": 1}
    assert report["files_reused"] == report["resolved_issues"] == 1
    with closing(connect(config.database, readonly=True)) as db:
        search = SQLiteSearch(db)
        assert search.search_fulltext("HealthyProof") == [saved]
        assert len(search.search_fulltext("RetryProof")) == 1
    assert all(hashlib.sha256(p.read_bytes()).digest() == digest for p, digest in before.items())


@pytest.mark.parametrize("fd", [1, 2])
def test_pipe_output_limit_without_waiting_for_exit(fd):
    with pytest.raises(worker.WorkerFailure, match="output limit") as exc:
        worker.run_bounded([sys.executable, "-I", "-c",
                            f"import os,time;os.write({fd},b'x'*8192);time.sleep(5)"],
                           timeout=2, memory_mb=128, output_bytes=1024)
    assert exc.value.status == "resource-limit"


def test_worker_memory_error_and_import_failure(tmp_path, monkeypatch):
    def simulate(exception):
        return lambda path, options: [
            sys.executable, "-I", "-c",
            "import runpy,sys,bibdesk_rag.extractors as e\n"
            f"def fail(*a): raise {exception}\n"
            "e.extract_file=fail\n"
            "sys.argv = ['worker', 'unused.csv', '{}']\n"
            "runpy.run_module('bibdesk_rag.worker',run_name='__main__')",
        ]
    monkeypatch.setattr(worker, "_command", simulate("MemoryError"))
    assert worker.extract_file(tmp_path, ExtractionOptions()).status == "resource-limit"
    monkeypatch.setattr(worker, "_command", simulate("ImportError"))
    with pytest.raises(RuntimeError, match="dependencies"):
        worker.extract_file(tmp_path, ExtractionOptions())


def test_monitor_lost_during_exit_or_running_child(monkeypatch):
    def unavailable(pid):
        raise ProcessLookupError

    with monkeypatch.context() as patch:
        patch.setattr(worker, "_resident_bytes", unavailable)
        with pytest.raises(RuntimeError, match="monitoring unavailable"):
            worker.run_bounded([sys.executable, "-I", "-c", "import time;time.sleep(5)"],
                               timeout=1, memory_mb=64, output_bytes=200)
        result = worker.run_bounded(["/usr/bin/true"], timeout=1, memory_mb=64, output_bytes=200)
        assert result.stdout == b""


def test_darwin_pid_gone_before_waitpid_drains_buffered_output(monkeypatch):
    original_wait = subprocess.Popen.wait
    seen = []

    def gone(pid):
        raise ProcessLookupError(errno.ESRCH, "exiting")

    def delayed_wait(process, timeout=None):
        if timeout is not None and process.returncode is None:
            seen.append(timeout)
            # Emulate an exit visible to waitpid only after one RSS poll.
            if timeout <= worker.POLL_SECONDS:
                raise subprocess.TimeoutExpired(process.args, timeout)
        return original_wait(process, timeout)

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(worker, "_resident_bytes", gone)
    monkeypatch.setattr(subprocess.Popen, "wait", delayed_wait)
    result = worker.run_bounded(["/bin/echo", "done"], timeout=5, memory_mb=64, output_bytes=16)
    assert result.stdout == b"done\n"
    assert seen == [worker.REAP_SECONDS]


def test_darwin_missing_pid_cannot_extend_worker_deadline(monkeypatch):
    pids = []

    def gone(pid):
        pids.append(pid)
        raise ProcessLookupError(errno.ESRCH, "exiting")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(worker, "_resident_bytes", gone)
    with pytest.raises(worker.WorkerFailure) as exc:
        worker.run_bounded(["/bin/sleep", "5"], timeout=0.2, memory_mb=64, output_bytes=16)
    assert exc.value.status == "timeout"
    with pytest.raises(ProcessLookupError):
        os.kill(pids[0], 0)


def test_darwin_rss_and_linux_address_space_policy(monkeypatch):
    assert worker._resident_bytes(os.getpid()) > 0
    calls = []
    monkeypatch.setattr(resource, "setrlimit", lambda *args: calls.append(args))
    monkeypatch.setattr(resource, "getrlimit", lambda kind: (64 << 20, resource.RLIM_INFINITY))
    monkeypatch.setattr(sys, "platform", "darwin")
    worker._limit_address_space(128)
    assert not calls
    monkeypatch.setattr(sys, "platform", "linux")
    worker._limit_address_space(128)
    worker._limit_address_space(32)
    assert calls == [(resource.RLIMIT_AS, (v << 20, v << 20)) for v in (64, 32)]
    monkeypatch.setattr(sys, "platform", "unknown")
    with pytest.raises(RuntimeError, match="Linux or macOS"):
        worker.run_bounded([], timeout=1, memory_mb=128, output_bytes=200)


@pytest.mark.skipif(sys.platform != "linux", reason="Requires the Linux virtual memory limit")
def test_kernel_address_space_limit_in_disposable_child():
    subprocess.run([sys.executable, "-I", "-c",
                    "import resource\nfrom bibdesk_rag.worker import _limit_address_space\n"
                    "_limit_address_space(64)\n"
                    "assert resource.getrlimit(resource.RLIMIT_AS) == (64 << 20, 64 << 20)\n"
                    "try: bytearray(64 << 20)\n"
                    "except MemoryError: pass\nelse: raise AssertionError"],
                   timeout=5, check=True)


def test_worker_protocol_rejects_oversize_chunks_and_non_json(monkeypatch):
    for payload in (b"not-json", b'["ok",null,[],0,[],[]]\n{"text":"way too long","source_type":"pdf"}'):
        monkeypatch.setattr(worker, "run_bounded", lambda *a, **kw: worker.Output(payload, b"", 0))
        with pytest.raises(RuntimeError, match="Invalid extraction worker response"):
            worker.extract_file(Path("test.pdf"), ExtractionOptions(chunk_size=5, chunk_overlap=0))



def test_linux_rss_unit_conversion(monkeypatch):
    def read(path):
        assert str(path) == "/proc/1234/statm"
        return b"123 17 9 1 0 10 0"

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(Path, "read_bytes", read)
    monkeypatch.setattr(os, "sysconf", lambda key: 4096)
    assert worker._resident_bytes(1234) == 17 * 4096
