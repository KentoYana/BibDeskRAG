"""Verify an installed keg and the generated package_smoke library on a CI runner."""

import argparse
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import subprocess
import sys
import tomllib


def runtime(prefix, baseline):
    import bibdesk_rag
    import pypdf
    import urllib3

    expected = {"bibdesk-rag": "0.7.1", "pypdf": "6.21.4", "urllib3": "2.8.0"}
    if not baseline:
        project = tomllib.loads(Path("pyproject.toml").read_text())["project"]
        expected = {"bibdesk-rag": project["version"], "pypdf": "7.4.2", "urllib3": "2.8.1"}
    assert Path(sys.prefix).resolve() == (prefix / "libexec").resolve()
    print(f"CPython {sys.version} from {sys.executable}, keg {prefix.resolve()}")
    assert sys.version_info[:2] == (3, 14) and sys.version_info >= (3, 14, 11)
    for name, module in zip(expected, (bibdesk_rag, pypdf, urllib3), strict=True):
        print(name, module.__version__, module.__file__)
        assert version(name) == module.__version__ == expected[name]
        assert Path(module.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    cli = subprocess.check_output([prefix / "bin/bibdesk-rag", "--version"], text=True)
    print(cli.strip())
    assert cli.splitlines()[0] == f"bibdesk-rag {expected['bibdesk-rag']}"


def snapshot(work):
    files = {str(p.relative_to(work)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in work.rglob("*") if p.is_file()}
    assert {"data/active-config.json", "data/index.sqlite3", "custom settings/config.toml",
            "refs.bib", "paper.pdf", "cff.pdf", "aes.pdf", "supplement.csv"} <= files.keys()
    return files


def check_data(prefix, stage):
    work = Path(os.environ["RUNNER_TEMP"]).resolve() / "brew-data"
    saved = work.parent / "brew-snapshot.json"
    before = snapshot(work)
    if stage == "save":
        saved.write_text(json.dumps(before, sort_keys=True))
        print("Saved SHA-256 for", len(before), "fixture and state files")
        return
    assert before == json.loads(saved.read_text()), f"Files changed during {stage}"
    env = dict(os.environ, BIBDESK_RAG_HOME=str(work / "data"))
    env.pop("BIBDESK_RAG_CONFIG", None)

    def cli(*args):
        return json.loads(subprocess.check_output(
            [prefix / "bin/bibdesk-rag", *args, "--format", "json"], env=env, timeout=90,
        ))

    selected = cli("--config", "path")
    assert Path(selected["config"]).resolve() == work / "custom settings/config.toml"
    hits = cli("--paper", "search", "RecQ", "--scope", "fulltext")
    assert any(hit["citekey"] == "Test2026" and hit["page_start"] == 2 for hit in hits)
    assert before == snapshot(work), "Reading the previous index changed files"
    print(stage, "preserved SHA-256 including the index before update and after search")
    report = cli("--index", "update")
    counts = report["files_extracted"], report["files_reused"]
    print(stage, "extracted/reused", counts, "errors", report["errors"])
    assert not report["errors"] and counts == ((3, 10) if stage == "upgrade" else (0, 13))
    assert cli("--index", "check")["ok"]
    after = snapshot(work)
    for files in (before, after):
        del files["data/index.sqlite3"]
    assert before == after, "Sources or configuration changed on update"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("baseline", "candidate", "save", "upgrade", "reinstall"))
    parser.add_argument("prefix", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Assertions must be enabled")
    if args.stage in ("baseline", "candidate"):
        runtime(args.prefix, args.stage == "baseline")
    else:
        check_data(args.prefix, args.stage)
