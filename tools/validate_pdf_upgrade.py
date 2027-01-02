#!/usr/bin/env python3
"""Exercise a v0.7.1 PDF/ZIP index upgrade with two local Python installs, offline."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from package_smoke import synthetic_pdf


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(old_python: Path, app_python: Path) -> dict:
    with TemporaryDirectory(prefix="bibdesk-pdf-upgrade-") as directory:
        root = Path(directory).resolve()
        home = root / "home"
        home.mkdir()
        env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT") if key in os.environ}
        env.update(HOME=str(home), USERPROFILE=str(home), BIBDESK_RAG_HOME=str(root / "data"),
                   HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TMPDIR=str(root))
        bib, pdf, archive, csv, config, index = (
            root / n for n in ("refs.bib", "paper.pdf", "extra.zip", "data.csv",
                               "config.toml", "index.sqlite3"))
        config.write_text('bib = "refs.bib"\ndatabase = "index.sqlite3"\n')
        bib.write_text("@article{Upgrade,title={Generated},doi={10.1234/upgrade},"
                       "Bdsk-File-1={paper.pdf},Bdsk-File-2={extra.zip},Bdsk-File-3={data.csv}}")
        pdf.write_bytes(synthetic_pdf("Synthetic direct evidence."))
        with ZipFile(archive, "w") as output:
            output.writestr("appendix/member.pdf", synthetic_pdf("Synthetic member evidence."))
        csv.write_text("marker,value\nSynthetic,42\n")
        sources = {p: digest(p) for p in (bib, pdf, archive, csv, config)}

        def run(python, *args):
            result = subprocess.run([python, "-I", *args], env=env, cwd=root,
                                    check=True, capture_output=True, text=True, timeout=60)
            return json.loads(result.stdout)

        def cli(python, *args):
            return run(python, "-m", "bibdesk_rag.cli", "--temp", config, *args, "--format", "json")

        def update(python, extracted, reused):
            report = cli(python, "--index", "update")
            counts = [report["files_extracted"], report["files_reused"]]
            assert not report["errors"] and counts == [extracted, reused], report
            assert all(digest(p) == h for p, h in sources.items())
            return counts

        def evidence(python):
            hits = cli(python, "--paper", "search", "Synthetic", "--scope", "fulltext",
                       "--per-paper", "10")
            rows = {(Path(h["file_path"]), h["page_start"]): h for h in hits}
            assert len(hits) == len(rows) == 5
            for (path, page), hit in rows.items():
                assert hit["citekey"] == "Upgrade" and hit["doi"] == "10.1234/upgrade"
                assert hit["content_hash"] == sources[path] and hit["extraction_status"] == "ok"
                assert hit["member_path"] == ("appendix/member.pdf" if path == archive else None)
                assert not hit["snippet_truncated"] and hit["page_end"] == page
            for path, kind in ((pdf, "direct"), (archive, "member")):
                assert rows[path, 1]["snippet"] == "Synthetic introductory page."
                assert rows[path, 2]["snippet"] == f"Synthetic {kind} evidence."
            assert rows[csv, None]["row_start"] == rows[csv, None]["row_end"] == 2
            return rows

        versions = [run(py, "-c", "import json, importlib.metadata as m; "
                        "print(json.dumps({n:m.version(n) for n in ('bibdesk-rag','pypdf','urllib3')}))")
                    for py in (old_python, app_python)]
        assert versions[0] == {"bibdesk-rag": "0.7.1", "pypdf": "6.21.4", "urllib3": "2.8.0"}
        assert versions[1]["pypdf"] == "7.4.2" and versions[1]["urllib3"] == "2.8.1"
        first = update(old_python, 3, 0)
        old = evidence(old_python)
        previous = digest(index)
        legacy = evidence(app_python)
        assert previous == digest(index)
        refreshed = update(app_python, 2, 1)
        new = evidence(app_python)
        for key, original in old.items():
            for field, value in original.items():
                assert legacy[key][field] == value, field
                if field != "chunk_id":
                    assert new[key][field] == value, field
            assert (new[key]["chunk_id"] == original["chunk_id"]) == (key[0] == csv)
        repeated = update(app_python, 0, 3)
        assert evidence(app_python) == new and cli(app_python, "--index", "check")["ok"]
        assert all(digest(p) == h for p, h in sources.items())
        return {"baseline": versions[0], "candidate": versions[1],
                "extracted_reused": [first, refreshed, repeated], "old_index_read_only": True,
                "pdf_pages_preserved": 4, "csv_chunk_id": new[csv, None]["chunk_id"],
                "sources_unchanged": True, "new_pdf_fields": sorted(new[pdf, 2].keys() - old[pdf, 2])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-python", type=Path, required=True)
    parser.add_argument("--app-python", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(validate(args.old_python.absolute(), args.app_python.absolute()), indent=2))
