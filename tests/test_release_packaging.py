"""Release archives are synthetic; no library, network or Homebrew is accessed."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tomllib
import zipfile

from packaging.version import Version
import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("release_checks", ROOT / "tools/check_release.py")
checks = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checks)


@pytest.mark.parametrize("name,minimum", [("pypdf", "7.4.2"), ("urllib3", "2.8.1")])
def test_security_pins_match_formula_and_notices(name, minimum):
    homebrew = ROOT / "packaging/homebrew"
    resources = json.loads((homebrew / "resources.json").read_text())["resources"]
    item, = [r for r in resources if r["name"] == name]
    version = item["version"]
    assert Version(version) >= Version(minimum)
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert f"{name}=={version}" in project["dependencies"]
    assert item["metadata_url"] == f"https://pypi.org/pypi/{name}/{version}/json"
    assert item["url"].endswith(f"/{name}-{version}.tar.gz")
    formula = (homebrew / "Formula/bibdesk-rag.rb").read_text()
    assert (
        f'  resource "{name}" do\n    url "{item["url"]}"\n'
        f'    sha256 "{item["sha256"]}"\n  end'
    ) in formula
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text()
    row = f'| [{name}](https://pypi.org/project/{name}/{version}/) | {version} | {item["license"]} |'
    assert notices.count(row) == 2  # English and Japanese


def write_tar(path, files):
    with tarfile.open(path, "w:gz") as archive:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))


def sdist_files(version="0.1.0"):
    root = f"bibdesk_rag-{version}"
    return {
        f"{root}/PKG-INFO": f"Name: bibdesk-rag\nVersion: {version}\n\n".encode(),
        f"{root}/pyproject.toml": f'[project]\nname = "bibdesk-rag"\nversion = "{version}"\n'.encode(),
        f"{root}/LICENSE": b"Synthetic MIT notice",
        f"{root}/THIRD_PARTY_NOTICES.md": b"Synthetic dependency notices",
        f"{root}/src/bibdesk_rag/__init__.py": f'__version__ = "{version}"\n'.encode(),
    }


def generate_formula(tmp_path, *, version="0.1.0", filename="bibdesk_rag-0.1.0.tar.gz"):
    source = tmp_path / filename
    write_tar(source, sdist_files())
    bundle = tmp_path / "backend.tar.gz"
    bundle.write_bytes(b"synthetic backend bundle")
    output = tmp_path / "formula.rb"
    result = subprocess.run([
        sys.executable, str(ROOT / "tools/generate_formula.py"),
        "--version", version, "--homepage", "https://example.invalid/local-test",
        "--local-sdist", str(source), "--local-build-wheels", str(bundle),
        "--output", str(output),
    ], capture_output=True, text=True, check=False)
    return result, source, output


def test_formula_rejects_requested_version_not_in_sdist_without_overwriting(tmp_path):
    output = tmp_path / "formula.rb"
    output.write_text("keep prior Formula")
    result, _, _ = generate_formula(tmp_path, version="0.2.0")
    assert result.returncode != 0 and "Expected bibdesk-rag 0.2.0" in result.stderr
    assert output.read_text() == "keep prior Formula"


def test_formula_keeps_explicit_version_for_misleading_archive_name(tmp_path):
    result, source, output = generate_formula(tmp_path, filename="bibdesk_rag-0.1.01.tar.gz")
    assert result.returncode == 0, result.stderr
    formula = output.read_text()
    assert '  version "0.1.0"' in formula
    assert hashlib.sha256(source.read_bytes()).hexdigest() in formula
    assert "@@" not in formula and "disable!" not in formula


@pytest.mark.parametrize("raw", [
    b'__version__ = "9.9.9"',
    b'__version__ = __import__("os").environ["NEVER_EXECUTE"]',
    b'__version__ = "0.1.0"\n__version__ = "9.9.9"',
])
def test_runtime_version_mismatch_is_rejected_without_executing(raw):
    with pytest.raises(ValueError, match="Runtime"):
        checks.check_runtime_version(raw, "0.1.0")


def test_tag_must_match_exact_release():
    checks.check_tag(None, "0.5.0")
    checks.check_tag("v0.5.0", "0.5.0")
    for tag in ("v0.4.1", "0.5.0", "v0.5.0-extra"):
        with pytest.raises(ValueError, match="tag"):
            checks.check_tag(tag, "0.5.0")


def test_sdist_runtime_version_must_match_metadata(tmp_path):
    path = tmp_path / "source.tar.gz"
    files = sdist_files()
    files["bibdesk_rag-0.1.0/src/bibdesk_rag/__init__.py"] = b'__version__ = "9.9.9"'
    write_tar(path, files)
    with path.open("rb") as stream, pytest.raises(ValueError, match="Runtime"):
        checks.check_sdist(stream, "0.1.0")


@pytest.mark.parametrize("name", [".local/config.toml", "data/index.sqlite3", "library.bib",
                                 "paper.DOCX", "slides.key", "document.pages", "table.numbers",
                                 "paper.doc", "slides.pptx", "source.tex",
                                 ".venv/bin/python", "../outside"])
def test_sdist_rejects_private_data_and_escaping_members(tmp_path, name):
    path = tmp_path / "source.tar.gz"
    files = sdist_files()
    files["bibdesk_rag-0.1.0/" + name] = b"synthetic private fixture"
    write_tar(path, files)
    with path.open("rb") as stream, pytest.raises(ValueError):
        checks.check_sdist(stream, "0.1.0")


@pytest.mark.parametrize("report", [
    {"reports": [{"source_sha256": {"/synthetic/example.bib": "abc"}}]},
    {"report": {"index": r"C:\synthetic\example.sqlite3"}},
])
def test_sdist_rejects_absolute_paths_in_evaluation_reports(tmp_path, report):
    path = tmp_path / "source.tar.gz"
    files = sdist_files()
    files["bibdesk_rag-0.1.0/docs/results.json"] = json.dumps(report).encode()
    write_tar(path, files)
    with path.open("rb") as stream, pytest.raises(ValueError, match="Absolute path") as exc:
        checks.check_sdist(stream, "0.1.0")
    assert "synthetic" not in str(exc.value)


def test_checked_in_reports_do_not_include_absolute_paths():
    for report in (ROOT / "docs").rglob("*.json"):
        checks.check_report_paths(json.loads(report.read_bytes()))


def test_sdist_requires_matching_pyproject_and_license_notices(tmp_path):
    path = tmp_path / "source.tar.gz"
    files = sdist_files()
    files["bibdesk_rag-0.1.0/pyproject.toml"] = b'[project]\nname="bibdesk-rag"\nversion="0.2.0"'
    write_tar(path, files)
    with path.open("rb") as stream, pytest.raises(ValueError, match="pyproject.toml"):
        checks.check_sdist(stream, "0.1.0")
    files = sdist_files()
    del files["bibdesk_rag-0.1.0/THIRD_PARTY_NOTICES.md"]
    write_tar(path, files)
    with path.open("rb") as stream, pytest.raises(ValueError, match="THIRD_PARTY_NOTICES"):
        checks.check_sdist(stream, "0.1.0")


def release_fixture(tmp_path, monkeypatch):
    # Synthetic v0.1.0 archives are independent of the outer CI release tag.
    # Explicit tag-inheritance tests set their own environment after this setup.
    monkeypatch.delenv("GITHUB_REF_TYPE", raising=False)
    monkeypatch.delenv("GITHUB_REF_NAME", raising=False)
    root = tmp_path / "project"
    notices = root / "packaging/homebrew/licenses"
    notices.mkdir(parents=True)
    (root / "pyproject.toml").write_text('[project]\nversion="0.1.0"\n')
    texts = {"backend.txt": b"synthetic MIT backend notice",
             "runtime.txt": b"synthetic BSD runtime notice"}
    sums = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                   for name, data in texts.items()).encode()
    notice_files = {**texts, "SHA256SUMS": sums}
    for name, data in notice_files.items():
        (notices / name).write_bytes(data)
    wheel_bytes = b"synthetic backend wheel bytes"
    lock = {"resources": [{"filename": "backend-1.0-py3-none-any.whl",
                           "sha256": hashlib.sha256(wheel_bytes).hexdigest()}]}
    lock_path = root / "packaging/homebrew/build-resources.json"
    lock_path.write_text(json.dumps(lock))
    monkeypatch.setattr(checks, "ROOT", root)
    dist = tmp_path / "release"
    dist.mkdir()
    source = sdist_files()
    source.update({f"bibdesk_rag-0.1.0/packaging/homebrew/licenses/{name}": data
                   for name, data in notice_files.items()})
    write_tar(dist / "bibdesk_rag-0.1.0.tar.gz", source)
    with zipfile.ZipFile(dist / "bibdesk_rag-0.1.0-py3-none-any.whl", "w") as archive:
        prefix = "bibdesk_rag-0.1.0.dist-info/"
        archive.writestr(prefix + "METADATA", "Name: bibdesk-rag\nVersion: 0.1.0\n\n")
        archive.writestr("bibdesk_rag/__init__.py", '__version__ = "0.1.0"\n')
        archive.writestr(prefix + "licenses/LICENSE", "synthetic MIT")
        archive.writestr(prefix + "licenses/THIRD_PARTY_NOTICES.md", "synthetic notices")
    write_tar(dist / "bibdesk-rag-build-wheels.tar.gz", {
        "build-wheels/manifest.json": lock_path.read_bytes(),
        "build-wheels/backend-1.0-py3-none-any.whl": wheel_bytes,
        **{f"build-wheels/licenses/{name}": data for name, data in notice_files.items()},
    })
    monkeypatch.setattr(sys, "argv", ["check_release.py", "--dist-dir", str(dist)])
    return dist


def test_release_check_writes_only_three_verified_checksums_and_preserves_inputs(tmp_path, monkeypatch):
    dist = release_fixture(tmp_path, monkeypatch)
    before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in dist.iterdir()}
    checks.main()
    lines = (dist / "SHA256SUMS").read_text().splitlines()
    assert len(lines) == 3
    assert {line.split("  ")[1]: line.split("  ")[0] for line in lines} == before
    assert all(hashlib.sha256((dist / name).read_bytes()).hexdigest() == digest
               for name, digest in before.items())


@pytest.mark.parametrize("stale", [False, True])
def test_tokenizers_notice_must_correspond_to_locked_wheel(tmp_path, monkeypatch, stale):
    dist = release_fixture(tmp_path, monkeypatch)
    packaging = checks.ROOT / "packaging/homebrew"
    lock_path = packaging / "build-resources.json"
    lock = json.loads(lock_path.read_text())
    lock["resources"][0].update(name="tokenizers", version="0.1.0")
    lock_path.write_text(json.dumps(lock))
    notices = checks.locked_notices()
    if stale:
        name = "tokenizers-0.1.0-components.txt"
        data = b"Synthetic inventory\nWheel SHA-256  " + b"0" * 64 + b"\n"
        (packaging / "licenses" / name).write_bytes(data)
        notices[name] = hashlib.sha256(data).hexdigest()
    with pytest.raises(ValueError, match="tokenizers"):
        checks.check_backend_bundle(dist / "bibdesk-rag-build-wheels.tar.gz", notices=notices)


@pytest.mark.parametrize("tag,accepted", [("v0.1.0", True), ("v0.5.1", False)])
def test_release_check_inherits_and_enforces_ci_tag(tmp_path, monkeypatch, tag, accepted):
    dist = release_fixture(tmp_path, monkeypatch)
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    monkeypatch.setenv("GITHUB_REF_NAME", tag)
    if accepted:
        checks.main()
        assert (dist / "SHA256SUMS").is_file()
    else:
        with pytest.raises(SystemExit):
            checks.main()
        assert not (dist / "SHA256SUMS").exists()


def test_stale_archive_is_rejected_without_replacing_existing_checksums(tmp_path, monkeypatch):
    dist = release_fixture(tmp_path, monkeypatch)
    (dist / "bibdesk_rag-0.0.1.tar.gz").write_bytes(b"stale archive")
    (dist / "SHA256SUMS").write_text("previous checksums")
    with pytest.raises(SystemExit):
        checks.main()
    assert (dist / "SHA256SUMS").read_text() == "previous checksums"


@pytest.mark.parametrize("change", ["missing", "extra", "changed", "empty", "linked", "nested"])
def test_notice_inventory_requires_exact_regular_files(tmp_path, monkeypatch, change):
    release_fixture(tmp_path, monkeypatch)
    directory = checks.ROOT / "packaging/homebrew/licenses"
    notice = directory / "runtime.txt"
    if change == "missing":
        notice.unlink()
    elif change == "extra":
        (directory / "extra.txt").write_bytes(b"unreviewed")
    elif change == "changed":
        notice.write_bytes(b"altered")
    elif change == "empty":
        notice.write_bytes(b"")
    elif change == "linked":
        target = tmp_path / "original"
        notice.rename(target)
        notice.symlink_to(target)
    else:
        (directory / "nested").mkdir()
        (directory / "nested/extra.txt").write_bytes(b"unreviewed")
    with pytest.raises(ValueError, match="notice"):
        checks.locked_notices()


@pytest.mark.parametrize("change", ["missing", "empty", "duplicate", "spacing", "uppercase", "path"])
def test_notice_checksum_manifest_must_be_complete_and_well_formed(tmp_path, monkeypatch, change):
    release_fixture(tmp_path, monkeypatch)
    sums = checks.ROOT / "packaging/homebrew/licenses/SHA256SUMS"
    raw = sums.read_text()
    if change == "missing":
        sums.unlink()
    elif change == "empty":
        sums.write_text("")
    elif change == "duplicate":
        sums.write_text(raw + raw.splitlines(keepends=True)[0])
    elif change == "spacing":
        sums.write_text(raw.replace("  ", " "))
    elif change == "uppercase":
        sums.write_text(raw[:64].upper() + raw[64:])
    else:
        sums.write_text(raw.replace("backend.txt", "../backend.txt"))
    with pytest.raises(ValueError, match="SHA256SUMS"):
        checks.locked_notices()


@pytest.mark.parametrize("filename,member,content", [
    ("bibdesk-rag-build-wheels.tar.gz", "build-wheels/backend-1.0-py3-none-any.whl", b"changed"),
    ("bibdesk-rag-build-wheels.tar.gz", "build-wheels/licenses/backend.txt", b"changed"),
    ("bibdesk-rag-build-wheels.tar.gz", "build-wheels/licenses/runtime.txt", None),
    ("bibdesk-rag-build-wheels.tar.gz", "build-wheels/licenses/SHA256SUMS", None),
    ("bibdesk-rag-build-wheels.tar.gz", "build-wheels/licenses/SHA256SUMS", b"changed"),
    ("bibdesk-rag-build-wheels.tar.gz", "build-wheels/licenses/other.txt", b"extra"),
    ("bibdesk_rag-0.1.0.tar.gz", "bibdesk_rag-0.1.0/packaging/homebrew/licenses/backend.txt", None),
    ("bibdesk_rag-0.1.0.tar.gz", "bibdesk_rag-0.1.0/packaging/homebrew/licenses/runtime.txt", b"changed"),
    ("bibdesk_rag-0.1.0.tar.gz", "bibdesk_rag-0.1.0/packaging/homebrew/licenses/SHA256SUMS", None),
    ("bibdesk_rag-0.1.0.tar.gz", "bibdesk_rag-0.1.0/packaging/homebrew/licenses/SHA256SUMS", b"changed"),
])
def test_archive_mismatch_prevents_checksum_publication(tmp_path, monkeypatch, filename, member, content):
    dist = release_fixture(tmp_path, monkeypatch)
    path = dist / filename
    with tarfile.open(path) as archive:
        files = {item.name: archive.extractfile(item).read() for item in archive}
    if content is None:
        del files[member]
    else:
        files[member] = content
    write_tar(path, files)
    with pytest.raises(SystemExit):
        checks.main()
    assert not (dist / "SHA256SUMS").exists()
