"""One disposable process per attachment. Only the parent owns the index.

The supervisor also runs single-purpose local helpers. No shell, pickle, user
site imports, inherited SQLite handles or unbounded communicate() buffers.
"""
from __future__ import annotations

import ctypes
from dataclasses import asdict, dataclass
import errno
from functools import cache
import io
import json
import logging
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import threading
import time

from .extractors import ExtractedChunk, ExtractionOptions, ExtractionResult
from .extractors.common import MAX_RECOVERY_PAGES
from .progress import IndexDiagnostics, single_line

POLL_SECONDS = 0.025
REAP_SECONDS = 1
MAX_OUTPUT = 128 * 1024**2
MEMORY_EXIT = 71
SETUP_EXIT = 72


class WorkerFailure(Exception):
    def __init__(self, status: str, message: str):
        self.status = status
        super().__init__(message)


@dataclass(frozen=True)
class Output:
    stdout: bytes
    stderr: bytes
    peak_rss: int


@cache
def _proc_pidinfo():
    # Darwin proc_info.h: PROC_PIDTASKINFO starts with two uint64_t fields
    # (virtual_size, resident_size), 96 bytes on both supported architectures.
    return ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True).proc_pidinfo


def _resident_bytes(pid: int) -> int:
    if sys.platform == "darwin":
        info = (ctypes.c_uint64 * 12)()
        if _proc_pidinfo()(pid, 4, 0, info, ctypes.sizeof(info)) != ctypes.sizeof(info):
            raise OSError(ctypes.get_errno(), "Cannot inspect worker RSS")
        return info[1]
    if sys.platform == "linux":
        return int(Path(f"/proc/{pid}/statm").read_bytes().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    raise RuntimeError("Extraction workers require Linux or macOS")


def _limit_address_space(memory_mb: int) -> None:
    if sys.platform == "linux":
        import resource

        limit = memory_mb * 1024**2
        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = min(x for x in (limit, soft, hard) if x != resource.RLIM_INFINITY)
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def run_bounded(command: list[str], *, timeout: float, memory_mb: int,
                output_bytes: int, stdin=subprocess.DEVNULL) -> Output:
    """Bound a private process group, including startup and draining both pipes."""
    if sys.platform not in {"darwin", "linux"}:
        raise RuntimeError("Extraction workers require Linux or macOS")
    deadline = time.monotonic() + timeout
    peak = size = 0
    out, err = bytearray(), bytearray()
    process = None
    env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1",
           "MKL_NUM_THREADS": "1"}
    # A Ctrl+C during Popen must not lose the only reference to the new group.
    main = threading.current_thread() is threading.main_thread()
    previous = signal.getsignal(signal.SIGINT)
    defer = main and previous == signal.default_int_handler
    interrupted = False

    def interrupt(*_):
        nonlocal interrupted
        interrupted = True

    try:
        if defer:
            signal.signal(signal.SIGINT, interrupt)
        try:
            process = subprocess.Popen(command, stdin=stdin, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, start_new_session=True,
                                       close_fds=True, bufsize=0, env=env)
        except OSError as exc:
            raise RuntimeError("Could not start extraction worker") from exc
        if defer:
            signal.signal(signal.SIGINT, previous)
        if interrupted:
            raise KeyboardInterrupt
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ, out)
            selector.register(process.stderr, selectors.EVENT_READ, err)
            while selector.get_map() or process.poll() is None:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise WorkerFailure("timeout", f"Worker timeout ({timeout:g} s)")
                if process.returncode is None:
                    try:
                        peak = max(peak, _resident_bytes(process.pid))
                    except OSError as exc:
                        # Darwin can remove a PID from proc_pidinfo before
                        # waitpid observes the exit. Under load this gap can
                        # exceed one RSS poll. Only ESRCH merits a bounded
                        # reap wait. Other monitoring failures stay fail-closed.
                        gone = sys.platform == "darwin" and exc.errno == errno.ESRCH
                        grace = REAP_SECONDS if gone else POLL_SECONDS
                        remaining = deadline - time.monotonic()
                        try:
                            process.wait(timeout=max(0, min(remaining, grace)))
                        except subprocess.TimeoutExpired:
                            if gone and time.monotonic() >= deadline:
                                raise WorkerFailure("timeout", f"Worker timeout ({timeout:g} s)") from exc
                            raise RuntimeError("Worker memory monitoring unavailable") from exc
                        # Recompute the deadline before draining buffered data.
                        continue
                if peak > memory_mb * 1024**2:
                    raise WorkerFailure("resource-limit", f"Worker exceeded {memory_mb} MiB RSS")
                if not selector.get_map():
                    try:
                        process.wait(timeout=min(left, POLL_SECONDS))
                    except subprocess.TimeoutExpired:
                        pass
                    continue
                for key, _ in selector.select(min(left, POLL_SECONDS)):
                    data = os.read(key.fd, 65536)
                    if not data:
                        selector.unregister(key.fileobj)
                        continue
                    size += len(data)
                    if size > output_bytes:
                        raise WorkerFailure("resource-limit", "Worker output limit exceeded")
                    key.data.extend(data)
        if process.returncode == MEMORY_EXIT:
            raise WorkerFailure("resource-limit", "Worker memory allocation failed")
        if process.returncode == SETUP_EXIT:
            raise RuntimeError("Worker dependencies or resource controls unavailable")
        if process.returncode == 1 and b"No module named" in err:
            raise RuntimeError("Worker module unavailable in isolated Python")
        if process.returncode:
            raise WorkerFailure("error", f"Worker exited abnormally ({process.returncode})")
        return Output(bytes(out), bytes(err), peak)
    finally:
        if defer:
            signal.signal(signal.SIGINT, interrupt)
        try:
            if process is not None:
                if process.returncode is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    except PermissionError:
                        # Some restricted environments deny killpg on a task
                        # that is already exiting. Always reap the direct child.
                        process.kill()
                    process.wait(timeout=REAP_SECONDS)
                process.stdout.close()
                process.stderr.close()
        finally:
            if defer:
                signal.signal(signal.SIGINT, previous)
                if interrupted:
                    raise KeyboardInterrupt


def _command(path: Path, options: ExtractionOptions) -> list[str]:
    return [sys.executable, "-I", "-B", "-m", "bibdesk_rag.worker",
            str(path), json.dumps(asdict(options))]


def _diagnostics(count, samples):
    # Preserve the exact count even when thousands of duplicate warnings were
    # collapsed in the child. Never replay untrusted records as format strings.
    logger = logging.getLogger("pypdf")
    for handler in logger.handlers:
        if isinstance(handler, IndexDiagnostics):
            for sample in samples:
                handler._record(single_line(sample))
            handler.count += count - len(samples)
            return
    for sample in samples:
        logger.warning("%s", single_line(sample))
    if count > len(samples):
        logger.warning("%d further parser diagnostics suppressed", count - len(samples))


def _decode(payload: bytes, options: ExtractionOptions) -> ExtractionResult:
    # One record per chunk avoids expanding a large JSON array of chunk dicts.
    stream = io.BytesIO(payload)
    status, error, members, count, samples, candidates = json.loads(stream.readline())
    if (status not in {"ok", "partial", "error", "excluded", "unsupported", "no_text",
                       "missing", "encrypted", "empty", "image_only"}
            or not isinstance(members, list) or len(members) > options.max_archive_members
            or (error is not None and not isinstance(error, str))
            or not isinstance(samples, list) or type(count) is not int
            or not len(samples) <= min(count, IndexDiagnostics.SAMPLE_LIMIT)):
        raise ValueError("Invalid worker header")
    result = ExtractionResult(status=status, error=error, members=members)
    if not isinstance(candidates, list) or len(candidates) > MAX_RECOVERY_PAGES:
        raise ValueError("Invalid PDF candidates")
    for page, reason in candidates:
        if (type(page) is not int or not 1 <= page <= 1000000
                or reason not in {"font-conflict", "token-limit"}):
            raise ValueError("Invalid PDF candidate")
        result.pdf_candidates.append((page, reason))
    for line in stream:
        chunk = ExtractedChunk(**json.loads(line))
        if len(result.chunks) >= options.max_chunks or len(chunk.text) > options.chunk_size:
            raise ValueError("Invalid worker chunk")
        result.chunks.append(chunk)
    _diagnostics(count, samples)
    return result


def extract_file(path: Path, options: ExtractionOptions) -> ExtractionResult:
    try:
        deadline = time.monotonic() + options.worker_timeout_seconds
        output = run_bounded(_command(path, options), timeout=options.worker_timeout_seconds,
                             memory_mb=options.worker_memory_mb, output_bytes=MAX_OUTPUT)
    except WorkerFailure as exc:
        return ExtractionResult(status=exc.status, error=str(exc))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Cannot supervise extraction worker safely") from exc
    try:
        result = _decode(output.stdout, options)
    except (TypeError, ValueError, KeyError, RecursionError) as exc:
        raise RuntimeError("Invalid extraction worker response") from exc
    if options.pdf_recovery_pages and result.pdf_candidates and path.suffix.lower() == ".pdf":
        from .pdf_recovery import recover

        recover(path, options, result, deadline=deadline,
                remaining_bytes=MAX_OUTPUT - len(output.stdout) - len(output.stderr))
    return result


def _main():
    from .extractors import extract_file as parse

    options = ExtractionOptions(**json.loads(sys.argv[2]))
    try:
        _limit_address_space(options.worker_memory_mb)
    except (ValueError, OSError):
        os._exit(SETUP_EXIT)
    with IndexDiagnostics(auto_report=False) as diagnostics:
        result = parse(Path(sys.argv[1]), options)
    stream = sys.stdout.buffer

    def emit(record):
        stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode())
        stream.write(b"\n")

    emit([result.status, result.error, result.members, diagnostics.count, diagnostics.samples,
          result.pdf_candidates])
    for chunk in result.chunks:
        emit(asdict(chunk))
    stream.flush()


if __name__ == "__main__":
    try:
        _main()
    except MemoryError:
        os._exit(MEMORY_EXIT)
    except ImportError:
        os._exit(SETUP_EXIT)
