#!/usr/bin/env python3
"""Check PDF/ZIP upgrades offline using two installs or one fresh disposable venv."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from package_smoke import synthetic_pdf


# Public v0.7.1 sdist digest from the released Homebrew Formula.
BASELINE_SHA256 = "8fefce5b234f49dfa973277fc6834c585fced3ec9b9d4cc7df0a60c93a56b7c6"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def disposable_install(root, env, offline_dir, candidate):
    """Only install inside a new child of this run's private temporary directory."""
    baseline = offline_dir / "baselines/bibdesk_rag-0.7.1.tar.gz"
    if digest(baseline) != BASELINE_SHA256:
        raise ValueError("Unexpected v0.7.1 source archive SHA-256")
    with tarfile.open(baseline) as archive:
        with archive.extractfile("bibdesk_rag-0.7.1/packaging/homebrew/resources.json") as data:
            baseline_lock = data.read()
    runtime_lock = Path(__file__).resolve().parents[1] / "packaging/homebrew/resources.json"
    venv = root / "venv"
    venv.mkdir(exist_ok=False)
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_NO_INDEX="1", PIP_NO_CACHE_DIR="1",
               PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_INPUT="1")
    subprocess.run([sys.executable, "-I", "-m", "venv", venv], env=env, cwd=root,
                   check=True, timeout=120)

    def pip(*args):
        command = [python, "-I", "-m", "pip", "--require-virtualenv", "--no-cache-dir", *args]
        return subprocess.run(command, env=env, cwd=root, check=True, timeout=240,
                              text=True, stdout=subprocess.PIPE).stdout.strip()

    def install(stage):
        prior = stage == "baseline"
        package = baseline if prior else candidate
        lock = baseline_lock if prior else runtime_lock.read_bytes()
        pins = [f"{r['name']}=={r['version']}" for r in json.loads(lock)["resources"]]
        # Accept exact pins only. Never interpret requirement-file URLs or pip directives.
        if (len({pin.partition("==")[0] for pin in pins}) != 35
                or not all(re.fullmatch(r"[a-zA-Z0-9][\w.-]*==[\w.+!]+", p) for p in pins)):
            raise ValueError("Expected all 35 exact runtime pins in the resource manifest")
        report = root / f"{stage}.json"
        flags = {"baseline": [], "upgrade": ["--upgrade"], "reinstall": ["--force-reinstall"]}
        # Let the candidate metadata drive a normal pip upgrade. Supplying either
        # security pin manually here could hide a missing runtime requirement.
        pip("install", "--no-index", "--find-links", offline_dir / "wheels",
            "--find-links", offline_dir / "deps", "--report", report,
            *flags[stage], package, *([] if stage == "upgrade" else pins))
        changed = json.loads(report.read_text())["install"]
        if not any(item["metadata"]["name"] == "bibdesk-rag" for item in changed):
            raise RuntimeError(f"{stage} did not install the application")
        return {"archive": package.name, "sha256": digest(package),
                "pins_supplied": 0 if stage == "upgrade" else len(pins),
                "installed_sha256": {
                    item["metadata"]["name"]: item["download_info"]["archive_info"]["hashes"]["sha256"]
                    for item in changed
                }, "pip_check": pip("check")}

    return python, install


def validate(old_python=None, app_python=None, *, candidate=None, offline_dir=None) -> dict:
    if not __debug__:
        raise RuntimeError("Run without -O so validation assertions are enabled")
    with TemporaryDirectory(prefix="bibdesk-pdf-upgrade-") as directory:
        root = Path(directory).resolve()
        home = root / "home"
        home.mkdir()
        env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT") if key in os.environ}
        env.update(HOME=str(home), USERPROFILE=str(home), BIBDESK_RAG_HOME=str(root / "data"),
                   HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TMPDIR=str(root))
        installs = {}
        if candidate:
            if not candidate.is_file() or candidate.name not in {
                "bibdesk_rag-0.7.2-py3-none-any.whl", "bibdesk_rag-0.7.2.tar.gz",
            }:
                raise ValueError("Expected a local bibdesk_rag 0.7.2 wheel or sdist")
            old_python, install = disposable_install(root, env, offline_dir, candidate)
            app_python = old_python
            installs["baseline"] = install("baseline")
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
            location = [] if candidate else ["--temp", config]
            return run(python, "-m", "bibdesk_rag.cli", *location, *args, "--format", "json")

        def versions(python):
            return run(python, "-c", "import json, importlib.metadata as m; "
                       "print(json.dumps({n:m.version(n) for n in ('bibdesk-rag','pypdf','urllib3')}))")

        def check_selection(python):
            assert cli(python, "--config", "path") == {"config": str(config), "source": "active"}
            assert all(digest(p) == h for p, h in sources.items())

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

        baseline = versions(old_python)
        assert baseline == {"bibdesk-rag": "0.7.1", "pypdf": "6.21.4", "urllib3": "2.8.0"}
        if candidate:
            cli(old_python, "--config", "use", config)
            selection = root / "data/active-config.json"
            sources[selection] = digest(selection)
            check_selection(old_python)
        first = update(old_python, 3, 0)
        old = evidence(old_python)
        previous = digest(index)
        if candidate:
            installs["upgrade"] = install("upgrade")
            check_selection(app_python)
        current = versions(app_python)
        assert current["pypdf"] == "7.4.2" and current["urllib3"] == "2.8.1"
        if candidate:
            assert current["bibdesk-rag"] == "0.7.2"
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
        if candidate:
            assert all(h["extraction_method"] == "pypdf" for h in new.values()
                       if h["source_type"] == "pdf")
            migrated = digest(index)
            installs["reinstall"] = install("reinstall")
            check_selection(app_python)
            assert versions(app_python) == current
            assert evidence(app_python) == new and digest(index) == migrated
        repeated = update(app_python, 0, 3)
        assert evidence(app_python) == new and cli(app_python, "--index", "check")["ok"]
        assert all(digest(p) == h for p, h in sources.items())
        result = {"baseline": baseline, "candidate": current,
                  "extracted_reused": [first, refreshed, repeated], "old_index_read_only": True,
                  "pdf_pages_preserved": 4, "csv_chunk_id": new[csv, None]["chunk_id"],
                  "sources_unchanged": True,
                  "new_pdf_fields": sorted(new[pdf, 2].keys() - old[pdf, 2])}
        if candidate:
            result.update(python=sys.version.split()[0], same_venv=True, installs=installs,
                          active_config_preserved=True, reinstalled_index_unchanged=True,
                          legacy_index_sha256=previous, migrated_index_sha256=migrated,
                          unchanged_sha256={p.name: h for p, h in sources.items()})
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-python", type=Path)
    parser.add_argument("--app-python", type=Path)
    parser.add_argument("--candidate", type=Path,
                        help="Upgrade and reinstall a local 0.7.2 wheel or sdist in a fresh venv")
    parser.add_argument("--offline-dir", type=Path,
                        help="Local baselines/, wheels/ and deps/ parent (default: project .local/)")
    args = parser.parse_args()
    if args.candidate and not (args.old_python or args.app_python):
        inputs = args.offline_dir or Path(__file__).resolve().parents[1] / ".local"
        result = validate(candidate=args.candidate.absolute(), offline_dir=inputs.resolve())
    elif args.old_python and args.app_python and not (args.candidate or args.offline_dir):
        result = validate(args.old_python.absolute(), args.app_python.absolute())
    else:
        parser.error("Specify either --old-python and --app-python, or --candidate [--offline-dir]")
    print(json.dumps(result, indent=2))
