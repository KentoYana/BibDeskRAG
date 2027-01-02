#!/usr/bin/env python3
"""Check the three release archives offline, then write their SHA256SUMS."""
from __future__ import annotations

import argparse
import ast
from email.parser import BytesParser
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import tarfile
import tomllib
from typing import BinaryIO
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NOTICES_DIR = "packaging/homebrew/licenses"
PRIVATE_PARTS = {
    ".git", ".local", ".codex", ".agents", ".build-wheels", ".brew-cache",
    "__pycache__", ".pytest_cache", ".ruff_cache", "config.toml",
}
SOURCE_SUFFIXES = {
    ".bib", ".pdf", ".csv", ".tsv", ".xlsx", ".xls", ".doc", ".docx", ".pptx",
    ".tex", ".key", ".pages", ".numbers",
}


def check_path(name: str) -> None:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name:
        raise ValueError(f"Unsafe archive member: {name}")
    if any(part in PRIVATE_PARTS or part.startswith(".venv") for part in path.parts):
        raise ValueError(f"Private/generated archive member: {name}")
    if path.suffix.lower() in SOURCE_SUFFIXES or ".sqlite" in path.name or ".db" in path.suffixes:
        raise ValueError(f"Library/index data must not be distributed: {name}")
    if path.name.endswith((".pyc", ".pyo", ".db-wal", ".db-shm", ".db-journal")):
        raise ValueError(f"Generated archive member: {name}")


def check_metadata(raw: bytes, version: str) -> None:
    if len(raw) > 1_000_000:
        raise ValueError("Package metadata exceeds the inspection limit")
    metadata = BytesParser().parsebytes(raw, headersonly=True)
    names = metadata.get_all("Name", [])
    versions = metadata.get_all("Version", [])
    if names not in (["bibdesk-rag"], ["bibdesk_rag"]) or versions != [version]:
        raise ValueError(f"Expected bibdesk-rag {version}; found Name={names}, Version={versions}")


def check_runtime_version(raw: bytes, version: str) -> None:
    """Inspect a literal assignment without importing/executing archive code."""
    tree = ast.parse(raw)
    values = [node.value.value for node in tree.body if isinstance(node, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets)
              and isinstance(node.value, ast.Constant)]
    if values != [version]:
        raise ValueError("Runtime __version__ does not match release metadata")


def check_tag(tag: str | None, version: str) -> None:
    if tag is not None and tag != f"v{version}":
        raise ValueError(f"Release tag must equal v{version}")


def tar_members(archive: tarfile.TarFile) -> dict[str, tarfile.TarInfo]:
    members = {}
    for member in archive:
        check_path(member.name)
        if member.name in members or not (member.isfile() or member.isdir()):
            raise ValueError(f"Duplicate, linked or special archive member: {member.name}")
        members[member.name] = member
        if len(members) > 10_000:
            raise ValueError("Too many archive members")
    return members


def read_member(archive: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    if not member.isfile() or member.size > 1_000_000:
        raise ValueError(f"Invalid package metadata member: {member.name}")
    with archive.extractfile(member) as stream:
        return stream.read()


def locked_notices() -> dict[str, str]:
    """Match the actual flat notice directory to the reviewed SHA256SUMS."""
    directory = ROOT / NOTICES_DIR
    sums = directory / "SHA256SUMS"
    if directory.is_symlink() or sums.is_symlink() or not sums.is_file():
        raise ValueError("Expected a regular notice SHA256SUMS file")
    digests = {}
    for path in directory.rglob("*.txt"):
        if (path.parent != directory or path.is_symlink() or not path.is_file()
                or path.stat().st_size == 0):
            raise ValueError(f"Expected a regular, nonempty notice file: {path}")
        with path.open("rb") as stream:
            digests[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    # Derive the expected lines from local files, never from paths supplied by the manifest.
    expected = sorted(f"{digest}  {name}" for name, digest in digests.items())
    raw = sums.read_bytes()
    if not expected or sorted(raw.decode("utf-8").splitlines()) != expected:
        raise ValueError("Homebrew notices differ from the reviewed SHA256SUMS")
    digests[sums.name] = hashlib.sha256(raw).hexdigest()
    return digests


def check_tar_hashes(archive: tarfile.TarFile, members: dict[str, tarfile.TarInfo],
                     expected: dict[str, str], label: str) -> None:
    if set(members) != set(expected):
        raise ValueError(f"{label} members differ from the expected files")
    # Follow tar order to avoid rewinding the compressed wheel bundle for each notice.
    for name, member in members.items():
        if not member.isfile():
            raise ValueError(f"Expected a regular file: {name}")
        with archive.extractfile(member) as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected[name]:
                raise ValueError(f"{label} SHA-256 mismatch: {name}")


def check_report_paths(value: object) -> None:
    """Inspect both JSON keys and values without disclosing a private path in CI."""
    if isinstance(value, dict):
        for key, child in value.items():
            check_report_paths(key)
            check_report_paths(child)
    elif isinstance(value, list):
        for child in value:
            check_report_paths(child)
    elif isinstance(value, str) and (
        PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute()
    ):
        raise ValueError("Absolute path in a packaged JSON report")


def check_sdist(stream: BinaryIO, version: str, *, notices: dict[str, str] | None = None) -> None:
    """Inspect names, release metadata and notices without extracting any files."""
    stream.seek(0)
    with tarfile.open(fileobj=stream, mode="r:*") as archive:
        members = tar_members(archive)
        metadata = [name for name in members
                    if len(PurePosixPath(name).parts) == 2 and name.endswith("/PKG-INFO")]
        if len(metadata) != 1:
            raise ValueError("sdist must contain exactly one top-level PKG-INFO")
        root = metadata[0].rsplit("/", 1)[0]
        if any(PurePosixPath(name).parts[0] != root for name in members):
            raise ValueError("sdist must have a single package root")
        check_metadata(read_member(archive, members[metadata[0]]), version)
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "pyproject.toml"):
            key = f"{root}/{name}"
            if key not in members or not members[key].isfile():
                raise ValueError(f"sdist is missing {name}")
        project = tomllib.loads(read_member(archive, members[f"{root}/pyproject.toml"]).decode())
        if project["project"]["name"] != "bibdesk-rag" or project["project"]["version"] != version:
            raise ValueError("sdist pyproject.toml does not match the requested release")
        runtime = f"{root}/src/bibdesk_rag/__init__.py"
        check_runtime_version(read_member(archive, members[runtime]), version)
        for name, member in members.items():
            if name.startswith(f"{root}/docs/") and name.endswith(".json"):
                check_report_paths(json.loads(read_member(archive, member)))
        # Formula generation can inspect older releases independently of this checkout.
        if notices is not None:
            prefix = f"{root}/{NOTICES_DIR}/"
            files = {name.removeprefix(prefix): member for name, member in members.items()
                     if name.startswith(prefix) and name.endswith((".txt", "/SHA256SUMS"))}
            check_tar_hashes(archive, files, notices, "sdist notices")


def check_wheel(path: Path, version: str) -> None:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Wheel contains duplicate members")
        for name in names:
            check_path(name)
        prefix = f"bibdesk_rag-{version}.dist-info/"
        check_metadata(archive.read(prefix + "METADATA"), version)
        check_runtime_version(archive.read("bibdesk_rag/__init__.py"), version)
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            if prefix + "licenses/" + name not in names:
                raise ValueError(f"Wheel is missing {name}")


def check_backend_bundle(path: Path, *, notices: dict[str, str] | None = None) -> None:
    lock_path = ROOT / "packaging/homebrew/build-resources.json"
    locked = json.loads(lock_path.read_text())
    expected = {"build-wheels/manifest.json": hashlib.sha256(lock_path.read_bytes()).hexdigest()}
    expected.update({"build-wheels/" + item["filename"]: item["sha256"]
                     for item in locked["resources"]})
    if notices is None:
        notices = locked_notices()
    for item in locked["resources"]:
        if item.get("name") == "tokenizers":
            notice = f"tokenizers-{item['version']}-components.txt"
            if notice not in notices:
                raise ValueError("Missing tokenizers component notices for this version")
            lines = (ROOT / NOTICES_DIR / notice).read_text(encoding="utf-8").splitlines()
            if lines[1:2] != [f"Wheel SHA-256  {item['sha256']}"]:
                raise ValueError("Recheck component notices for the locked tokenizers wheel")
    expected.update({"build-wheels/licenses/" + name: digest for name, digest in notices.items()})
    with tarfile.open(path) as archive:
        check_tar_hashes(archive, tar_members(archive), expected, "Backend bundle")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist-dir", type=Path, required=True, help="Fresh release output directory")
    parser.add_argument("--tag", default=os.environ.get("GITHUB_REF_NAME")
                        if os.environ.get("GITHUB_REF_TYPE") == "tag" else None)
    args = parser.parse_args()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    names = [f"bibdesk_rag-{version}.tar.gz", f"bibdesk_rag-{version}-py3-none-any.whl",
             "bibdesk-rag-build-wheels.tar.gz"]
    try:
        check_tag(args.tag, version)
        present = {path.name for path in args.dist_dir.iterdir()}
        if present - {"SHA256SUMS"} != set(names):
            raise ValueError("Use a fresh directory containing only this version's sdist, wheel and backend bundle")
        for name in names:
            path = args.dist_dir / name
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Expected a regular release file: {name}")
        notices = locked_notices()
        with (args.dist_dir / names[0]).open("rb") as stream:
            check_sdist(stream, version, notices=notices)
        check_wheel(args.dist_dir / names[1], version)
        check_backend_bundle(args.dist_dir / names[2], notices=notices)
        lines = []
        for name in sorted(names):
            with (args.dist_dir / name).open("rb") as stream:
                lines.append(f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {name}\n")
        output = args.dist_dir / "SHA256SUMS"
        if output.is_symlink():
            raise ValueError("Refusing to overwrite a symlinked checksum file")
        output.write_text("".join(lines))
    except (OSError, ValueError, KeyError, tarfile.TarError, zipfile.BadZipFile) as error:
        parser.error(str(error))
    print(f"Verified bibdesk-rag {version}: 3 archives; wrote {output}")


if __name__ == "__main__":
    main()
