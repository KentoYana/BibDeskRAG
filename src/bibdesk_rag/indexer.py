"""Incremental index updates; BibDesk and attachments are only ever read."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import time
import uuid

from .bibdesk import read_library
from .config import Config
from .database import connect, initialize
from .extractors import ExtractionOptions
from .extractors.formats import (
    EXCLUDED_FORMATS, EXTRACTION_REVISION, EXTRACTION_VERSIONS,
    LEGACY_EXTRACTION_VERSIONS, NEW_FORMATS, TABLE_FORMATS,
)
from .extractors.sources import is_iwork_directory, source_digest, source_stat
from .normalization import NORMALIZATION_REVISION, normalize_search
from .worker import extract_file


RETRY_STATUSES = frozenset({
    "ok", "partial", "unsupported", "empty", "encrypted", "error", "image_only", "no_text",
    "timeout", "resource-limit",
})


@dataclass(frozen=True)
class IndexProgress:
    """Completed work within an indexing phase; no source text or paths are exposed."""

    phase: str
    papers_done: int = 0
    papers_total: int = 0
    files_done: int = 0
    files_total: int = 0
    # Includes partial and reused attachments with saved issues, excluding skipped media.
    files_failed: int = 0


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def _paper_values(paper) -> dict:
    values = asdict(paper)
    values.pop("files")
    values["groups_json"] = json.dumps(values.pop("groups"), ensure_ascii=False)
    values["fields_json"] = json.dumps(values.pop("fields"), ensure_ascii=False, sort_keys=True)
    values["fingerprint"] = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
    for key in ("title", "abstract", "keywords"):
        values["search_" + key] = normalize_search(values[key])
    values["search_author"] = normalize_search(values["author"] + " " + values["editor"])
    values["search_other"] = normalize_search(
        " ".join(
            str(values[k])
            for k in ("citekey", "doi", "year", "journal", "booktitle", "groups_json")
        )
    )
    return values


def index_library(
    config: Config,
    *,
    rebuild: bool = False,
    verify_hashes: bool = False,
    progress: Callable[[IndexProgress], None] | None = None,
    config_path: Path | None = None,
    backend=None,
    retry_citekeys: list[str] | None = None,
    retry_attachment_ids: list[int] | None = None,
    retry_paths: list[str] | None = None,
    retry_statuses: list[str] | None = None,
) -> dict:
    retry_requested = any((retry_citekeys, retry_attachment_ids, retry_paths, retry_statuses))
    if rebuild and retry_requested:
        raise ValueError("Retry selectors require update, not rebuild")
    if retry_statuses and not set(retry_statuses) <= RETRY_STATUSES:
        raise ValueError("Invalid retry status; excluded media cannot be retried")
    if retry_attachment_ids and any(type(i) is not int or i < 1 for i in retry_attachment_ids):
        raise ValueError("Retry attachment IDs must be positive integers")
    papers_done = papers_total = files_done = files_total = 0

    def emit(phase: str, files_failed: int = 0) -> None:
        if progress is not None:
            progress(IndexProgress(phase, papers_done, papers_total, files_done, files_total,
                                   files_failed))

    emit("reading")
    bib_hash = digest(config.bib)
    papers = read_library(config.bib)
    if digest(config.bib) != bib_hash:
        raise RuntimeError("BibDesk library changed during parsing; retry update")
    config.protect_sources([Path(ref.path) for paper in papers for ref in paper.files], config_path)
    if config.semantic.enabled:
        from .semantic import SentenceTransformerBackend, protect

        protect(config, config_path, papers)
        # Preflight is offline, before opening SQLite for writes or migrating it.
        backend = backend or SentenceTransformerBackend(config.semantic)
    papers_total = len(papers)
    if progress is not None:
        files_total = len({str(Path(ref.path).resolve()) for paper in papers for ref in paper.files})
    emit("indexing")
    options_json = json.dumps(asdict(config.extraction), sort_keys=True)
    report = dict(
        papers_added=0,
        papers_changed=0,
        papers_deleted=0,
        papers_renamed=0,
        files_extracted=0,
        files_reused=0,
        files_hashed=0,
        errors=[],
    )
    db = connect(config.database, bib=config.bib, allow_unbound=True)
    try:
        with db:
            initialize(db, in_transaction=True)
            previous = dict(db.execute("SELECT key,value FROM settings"))
            before_issues = dict(db.execute(
                "SELECT path,extraction_status FROM attachments "
                "WHERE extraction_status NOT IN ('ok','excluded')"))
            retry_targets = _retry_targets(db, papers, retry_citekeys, retry_attachment_ids,
                                           retry_paths, retry_statuses) if retry_requested else set()
            report["retry"] = {"selected": len(retry_targets), "attempted": 0}

            previous_vectors = {row[0] for row in db.execute(
                "SELECT DISTINCT paper_id FROM embeddings WHERE paper_id IS NOT NULL")}
            previous_options = json.loads(previous.get("extraction_options", "null"))
            if isinstance(previous_options, dict):
                # New default header settings do not invalidate non-table parsers.
                defaults = ExtractionOptions()
                for name in ("table_header_start", "table_header_rows"):
                    previous_options.setdefault(name, getattr(defaults, name))
            header_keys = {"table_header_start", "table_header_rows"}
            current_options = asdict(config.extraction)
            header_policy_changed = isinstance(previous_options, dict) and any(
                previous_options[k] != current_options[k] for k in header_keys)
            # Budget changes, including an opt-in recovery cap, apply on
            # the next extraction. Permit retries without invalidating healthy files.
            ignored = header_keys | {"worker_timeout_seconds", "worker_memory_mb",
                                     "pdf_recovery_pages"}
            reextract = rebuild or not isinstance(previous_options, dict) or (
                {k: v for k, v in previous_options.items() if k not in ignored}
                != {k: v for k, v in current_options.items() if k not in ignored})
            policy_changed = previous.get("extraction_revision") != EXTRACTION_REVISION
            old_versions = json.loads(previous.get("extraction_versions", "null"))
            if old_versions is None:
                old_versions = dict(LEGACY_EXTRACTION_VERSIONS)
            if not isinstance(old_versions, dict) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in old_versions.items()
            ):
                raise ValueError("Invalid extraction version metadata; keep this index for inspection")
            changed_formats = {
                suffix for suffix in old_versions.keys() | EXTRACTION_VERSIONS.keys()
                if old_versions.get(suffix) != EXTRACTION_VERSIONS.get(suffix)
            }
            if header_policy_changed:
                changed_formats |= TABLE_FORMATS
            if policy_changed:
                changed_formats |= NEW_FORMATS | {".zip"}
            if changed_formats:
                changed_formats.add(".zip")
            normalize_changed = previous.get("normalization_revision") != NORMALIZATION_REVISION
            old = {
                row["citekey"]: dict(row)
                for row in db.execute("SELECT id,citekey,doi,fingerprint FROM papers")
            }
            new_keys = {paper.citekey for paper in papers}
            doi_counts = Counter(p.doi for p in papers if p.doi)
            old_doi_counts = Counter(p["doi"] for p in old.values() if p["doi"])
            deleted = {k: v for k, v in old.items() if k not in new_keys}
            incoming_paths = set()
            for paper in papers:
                values = _paper_values(paper)
                existing = old.get(paper.citekey)
                if (
                    not existing
                    and paper.doi
                    and doi_counts[paper.doi] == old_doi_counts[paper.doi] == 1
                ):
                    matches = [(k, v) for k, v in deleted.items() if v["doi"] == paper.doi]
                    if len(matches) == 1:
                        key, existing = matches[0]
                        deleted.pop(key)
                        report["papers_renamed"] += 1
                if existing:
                    paper_id = existing["id"]
                    if rebuild or normalize_changed or values["fingerprint"] != existing["fingerprint"]:
                        db.execute(
                            "UPDATE papers SET "
                            + ",".join(f"{k}=?" for k in values)
                            + " WHERE id=?",
                            [*values.values(), paper_id],
                        )
                        report["papers_changed"] += 1
                else:
                    paper_id = db.execute(
                        "INSERT INTO papers ("
                        + ",".join(values)
                        + ") VALUES ("
                        + ",".join("?" for _ in values)
                        + ")",
                        list(values.values()),
                    ).lastrowid
                    report["papers_added"] += 1
                db.execute("DELETE FROM paper_attachments WHERE paper_id=?", (paper_id,))
                for ref in paper.files:
                    path = str(Path(ref.path).resolve())
                    if path not in incoming_paths:
                        _index_attachment(
                            db, Path(path), ref.error, config,
                            reextract or Path(path).suffix.lower() in changed_formats
                            or path in retry_targets,
                            verify_hashes, report,
                        )
                        if path in retry_targets:
                            report["retry"]["attempted"] += 1
                        incoming_paths.add(path)
                        files_done += 1
                        emit("indexing")
                    attachment_id = db.execute(
                        "SELECT id FROM attachments WHERE path=?", (path,)
                    ).fetchone()[0]
                    db.execute(
                        "INSERT OR IGNORE INTO paper_attachments VALUES (?,?,?,?)",
                        (paper_id, attachment_id, ref.role, ref.original),
                    )
                papers_done += 1
                emit("indexing")
            for removed in deleted.values():
                db.execute("DELETE FROM papers WHERE id=?", (removed["id"],))
                report["papers_deleted"] += 1
            db.execute(
                "DELETE FROM attachments WHERE id NOT IN (SELECT attachment_id FROM paper_attachments)"
            )
            if normalize_changed or rebuild:
                last_id = 0
                while batch := db.execute(
                    "SELECT id,text FROM chunks WHERE id>? ORDER BY id LIMIT 256", (last_id,)
                ).fetchall():
                    for chunk in batch:
                        db.execute("UPDATE chunks SET search_text=? WHERE id=?",
                                   (normalize_search(chunk["text"]), chunk["id"]))
                    last_id = batch[-1]["id"]
            if config.semantic.enabled:
                from .semantic import update_vectors

                emit("embedding")
                report["semantic"] = update_vectors(
                    db, config, backend, rebuild=rebuild, previous_papers=previous_vectors,
                )
            else:
                report["semantic"] = {"enabled": False}
            emit("committing")
            if digest(config.bib) != bib_hash:
                raise RuntimeError(
                    "BibDesk library changed during indexing; transaction rolled back"
                )
            for key, value in {
                "bib_path": str(config.bib),
                "bib_hash": bib_hash,
                "last_indexed": str(time.time()),
                "index_generation": uuid.uuid4().hex,
                "extraction_options": options_json,
                "extraction_revision": EXTRACTION_REVISION,
                "extraction_versions": json.dumps(EXTRACTION_VERSIONS, sort_keys=True),
                "normalization_revision": NORMALIZATION_REVISION,
            }.items():
                db.execute(
                    "INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value),
                )
            after_states = dict(db.execute("SELECT path,extraction_status FROM attachments"))
            report["resolved_issues"] = sum(after_states.get(path) == "ok" for path in before_issues)
            report["new_issues"] = sum(state not in {"ok", "excluded"} and path not in before_issues
                                       for path, state in after_states.items())
            report["remaining_issues"] = dict(Counter(
                state for state in after_states.values() if state not in {"ok", "excluded"}))
    finally:
        db.close()
    emit("done", sum(report["remaining_issues"].values()))
    return report


def _retry_targets(db, papers, citekeys, attachment_ids, paths, statuses):
    """Identity selectors form a union, optionally filtered by saved extraction state.

    Resolve only current library links. Unknown identities abort the transaction;
    excluded images/videos are never force-extracted.
    """
    linked = {paper.citekey: {str(Path(ref.path).resolve()) for ref in paper.files}
              for paper in papers}
    current = set().union(*linked.values()) if linked else set()
    selected = set()
    for key in citekeys or []:
        if key not in linked:
            raise ValueError(f"Unknown retry citekey: {key}")
        selected.update(linked[key])
    for identifier in attachment_ids or []:
        row = db.execute("SELECT path FROM attachments WHERE id=?", (identifier,)).fetchone()
        if row is None or row[0] not in current:
            raise ValueError(f"Unknown or unlinked retry attachment: {identifier}")
        selected.add(row[0])
    for value in paths or []:
        path = str(Path(value).expanduser().resolve())
        if path not in current:
            raise ValueError(f"Retry path is not linked to this library: {path}")
        selected.add(path)
    if not any((citekeys, attachment_ids, paths)):
        selected = current
    saved = dict(db.execute("SELECT path,extraction_status FROM attachments"))
    return {path for path in selected
            if Path(path).suffix.lower() not in EXCLUDED_FORMATS
            and saved.get(path) != "excluded"
            and (not statuses or saved.get(path) in statuses)}


def _index_attachment(db, path, resolution_error, config, reextract, verify_hashes, report):
    old = db.execute("SELECT * FROM attachments WHERE path=?", (str(path),)).fetchone()
    if old is None:
        attachment_id = db.execute(
            "INSERT INTO attachments(path,file_type,extraction_status) VALUES (?,?,'pending')",
            (str(path), path.suffix.lower()),
        ).lastrowid
    else:
        attachment_id = old["id"]
    try:
        if resolution_error:
            # Failed locators may carry a diagnostic placeholder path. Never
            # mistake an existing file at that path for an authorized source.
            raise ValueError(resolution_error)
        stat = source_stat(path, config.extraction)
        if not path.is_file() and not is_iwork_directory(path):
            raise ValueError("Attachment is not a regular file")
        if path.suffix.lower() in EXCLUDED_FORMATS:
            if (old and old["extraction_status"] == "excluded"
                    and old["file_size"] == stat.st_size and old["mtime_ns"] == stat.st_mtime_ns):
                report["files_reused"] += 1
                return
            # Classification requires no reading/hashing of excluded media bytes.
            db.execute("DELETE FROM chunks WHERE attachment_id=?", (attachment_id,))
            db.execute(
                "UPDATE attachments SET file_size=?,mtime_ns=?,content_hash=NULL,"
                "extraction_status='excluded',error_message=?,members_json='[]' WHERE id=?",
                (stat.st_size, stat.st_mtime_ns, "Images and videos are explicitly excluded", attachment_id),
            )
            report["files_extracted"] += 1
            return
        if stat.st_size > config.extraction.max_file_bytes:
            raise ValueError("Attachment exceeds max_file_bytes")
        if (
            not reextract
            and not verify_hashes
            and old
            and old["file_size"] == stat.st_size
            and old["mtime_ns"] == stat.st_mtime_ns
            and old["extraction_status"] in RETRY_STATUSES
        ):
            report["files_reused"] += 1
            return
        content_hash = (source_digest(path, config.extraction) if is_iwork_directory(path)
                        else digest(path))
        report["files_hashed"] += 1
        if not reextract and old and old["content_hash"] == content_hash:
            db.execute(
                "UPDATE attachments SET file_size=?,mtime_ns=? WHERE id=?",
                (stat.st_size, stat.st_mtime_ns, attachment_id),
            )
            report["files_reused"] += 1
            return
        result = extract_file(path, config.extraction)
        report["files_extracted"] += 1
        after = source_stat(path, config.extraction)
        if (stat.st_size, stat.st_mtime_ns, stat.st_ino) != (
            after.st_size,
            after.st_mtime_ns,
            after.st_ino,
        ):
            raise RuntimeError(f"Attachment changed during extraction: {path}; retry update")
        db.execute("DELETE FROM chunks WHERE attachment_id=?", (attachment_id,))
        for order, chunk in enumerate(result.chunks):
            values = asdict(chunk)
            values.update(
                attachment_id=attachment_id,
                chunk_order=order,
                search_text=normalize_search(chunk.text),
            )
            db.execute(
                "INSERT INTO chunks ("
                + ",".join(values)
                + ") VALUES ("
                + ",".join("?" for _ in values)
                + ")",
                list(values.values()),
            )
        db.execute(
            "UPDATE attachments SET file_size=?,mtime_ns=?,content_hash=?,extraction_status=?,error_message=?,members_json=? WHERE id=?",
            (
                stat.st_size,
                stat.st_mtime_ns,
                content_hash,
                result.status,
                result.error,
                json.dumps(result.members, ensure_ascii=False),
                attachment_id,
            ),
        )
        if result.error:
            report["errors"].append({"path": str(path), "error": result.error})
    except (OSError, ValueError) as exc:
        # Stale extracted content must not remain searchable after a missing/invalid source.
        db.execute("DELETE FROM chunks WHERE attachment_id=?", (attachment_id,))
        error = resolution_error or str(exc)
        db.execute(
            "UPDATE attachments SET file_size=NULL,mtime_ns=NULL,content_hash=NULL,extraction_status='error',error_message=? WHERE id=?",
            (error, attachment_id),
        )
        report["errors"].append({"path": str(path), "error": error})
