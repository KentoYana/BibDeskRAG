#!/usr/bin/env python3
"""Reproduce the reviewed tokenizers 0.23.3 component notices offline, on stdout."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import tarfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SDIST = "tokenizers-0.23.3"
SDIST_SHA = "cded33237c77caeef62944d32aa9a7ef42bdce2b3497e18d137e072a8c4be438"
NOTICE = re.compile(r"^(?:licen[cs]e|unlicense|notice|copying|copyright|authors|patents|third.party)"
                    r"(?:[._-].*)?$", re.I)
# The parser crate omits both files. Its .cargo_vcs_info.json identifies this exact tree.
# The two files in defmt 1.1.1 match the upstream root blobs byte for byte.
DEFMT = "https://github.com/knurling-rs/defmt/blob/4a8cdb44891ed57b8ff5a023b6bec7137c48708f/"
DEFMT_TEXTS = {
    "LICENSE-MIT": "2710a622a896bba67356913d4d0492cab5465f61b2ecce6d880aeb483834fb50",
    "LICENSE-APACHE": "8173d5c29b4f956d532781d2b86e4e30f83e6b7878dce18c919451d6ba707c90",
}


def verified(path: Path, expected: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch for {path.name}")
    return data


def headers(root: str, path: str, content: bytes):
    """Additional attributions identified during review of this specific wheel."""
    if path in {"src/esa.hxx", "src/sais.hxx", "src/mpsc/queue.rs", "src/libm.rs"} or (
        path.startswith("oniguruma/src/") and path.endswith((".c", ".h"))
    ):
        for block in re.findall(rb"/\*.*?\*/", content, re.S):
            if b"Copyright" in block or b"public domain" in block:
                yield block
    if path.endswith(".rs"):
        # Preserve the separate PyO3 buffer and SciPy example licenses in full.
        ranges = {("pyo3", "src/buffer.rs"): (4, 20),
                  ("ndarray", "src/doc/ndarray_for_numpy_users/rk_step.rs"): (177, 206)}
        key = (root.rsplit("-", 1)[0], path)
        if key in ranges:
            start, end = ranges[key]
            block = b"\n".join(content.splitlines()[start - 1:end])
            if b"Copyright" not in block:
                raise ValueError(f"Recheck license header in {path}")
            yield block
        else:
            for line in content.splitlines():
                if re.match(rb"^//[!/ ]*Copyright (?:\(c\)|[12]|\xc2\xa9)", line, re.I):
                    yield line


def read_source(data: bytes, root: str) -> tuple[dict, dict[str, bytes]]:
    """Read selected regular members in memory. Never unpack or build dependencies."""
    files, notices = {}, {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            if member.isdir():
                continue
            path = member.name.removeprefix(root + "/")
            if (not member.isfile() or path == member.name or ".." in path.split("/")
                    or path.startswith("/") or "\\" in path or member.size > 16_000_000):
                raise ValueError(f"Invalid source member {member.name}")
            if path in files:
                raise ValueError(f"Repeated source member {path}")
            files[path] = None
            if path in {"Cargo.toml", "bindings/python/Cargo.lock", "tokenizers/Cargo.toml"}:
                files[path] = tomllib.loads(archive.extractfile(member).read().decode())
            elif NOTICE.fullmatch(path.split("/")[-1]):
                notices[path] = archive.extractfile(member).read()
            elif path.endswith((".c", ".h", ".hxx", ".rs")):
                for i, block in enumerate(headers(root, path, archive.extractfile(member).read()), 1):
                    notices[f"{path} (attribution {i})"] = block
    return files, notices


def normalized(expression: str) -> str:
    # Legacy Cargo dual-license syntax.
    return " ".join(expression.replace("/", " OR ").split())


def generate(wheel: Path, wheel_sha: str, sdist: Path, sdist_sha: str, crates: Path) -> str:
    with zipfile.ZipFile(io.BytesIO(verified(wheel, wheel_sha))) as archive:
        paths = [n for n in archive.namelist()
                 if n.endswith(".dist-info/sboms/tokenizers-python.cyclonedx.json")]
        if len(paths) != 1:
            raise ValueError("Expected one tokenizers CycloneDX inventory")
        raw = archive.read(paths[0])
    sbom = json.loads(raw)
    root = sbom["metadata"]["component"]
    if (root["name"], root["version"]) != ("tokenizers-python", "0.23.3"):
        raise ValueError("Unexpected tokenizers Python release")
    sources, path_notices = read_source(verified(sdist, sdist_sha), SDIST)
    lock = sources["bindings/python/Cargo.lock"]["package"]
    locked = {(p["name"], p["version"]): p.get("checksum") for p in lock}
    if len(locked) != len(lock):
        raise ValueError("Ambiguous Cargo.lock entries")
    output = [
        "tokenizers 0.23.3 for macOS arm64 | component licenses and notices",
        f"Wheel SHA-256  {wheel_sha}", f"SBOM SHA-256   {hashlib.sha256(raw).hexdigest()}",
        f"Source SHA-256 {sdist_sha}  ({SDIST}.tar.gz)",
        "Includes all CycloneDX components, even excluded build inputs. Scope is as reported",
        "by the wheel and does not establish which code was linked into the binary.",
        "Registry checksums cover the exact name-version.crate files on static.crates.io.",
        "Text IDs below refer to the collected notices. Identical texts are printed once.",
        "Line endings and trailing spaces are normalized. Original archives remain intact.", "",
    ]
    seen, texts = set(), {}
    for item in sorted(sbom["components"], key=lambda c: (c["name"], c["version"])):
        name, version = item["name"], item["version"]
        key = (name, version)
        if (key in seen or key not in locked or not re.fullmatch(r"[\w-]+", name, re.ASCII)
                or not re.fullmatch(r"\d+\.\d+\.\d+", version)):
            raise ValueError(f"Unexpected or repeated component {key}")
        seen.add(key)
        stem = f"{name}-{version}"
        if key == ("tokenizers", "0.23.2"):
            if locked[key] is not None or item.get("hashes"):
                raise ValueError("Unexpected path dependency checksum")
            package = sources["tokenizers/Cargo.toml"]["package"]
            notices = path_notices
            origin = f"{SDIST}.tar.gz (path dependency)"
        else:
            hashes = [h["content"] for h in item.get("hashes", []) if h["alg"] == "SHA-256"]
            if not locked[key] or hashes != [locked[key]]:
                raise ValueError(f"Cargo.lock checksum mismatch for {stem}")
            files, notices = read_source(verified(crates / (stem + ".crate"), locked[key]), stem)
            package = files["Cargo.toml"]["package"]
            origin = f"https://static.crates.io/crates/{name}/{stem}.crate  {locked[key]}"
        expression = item["licenses"][0]["expression"]
        if ((package["name"], package["version"]) != key or len(item["licenses"]) != 1
                or normalized(package["license"]) != normalized(expression)):
            raise ValueError(f"Cargo metadata mismatch for {stem}")
        if stem == "defmt-parser-1.0.0":
            for filename, digest in DEFMT_TEXTS.items():
                notices[DEFMT + filename] = verified_notice(texts, digest)
        if not any(re.match(r"^(?:licen[cs]e|unlicense|copying)", f.split("/")[-1], re.I)
                   for f in notices):
            raise ValueError(f"No license files for {stem}")
        output.extend([f"{name} {version} | {item['scope']} | {expression}", f"  {origin}"])
        for path, content in sorted(notices.items()):
            if not content.strip():
                raise ValueError(f"Empty notice {stem}/{path}")
            number = texts.setdefault(content, len(texts) + 1)
            output.append(f"  [{number:03d}] {path}")
        output.append("")
    if ("tokenizers", "0.23.2") not in seen:
        raise ValueError("Missing tokenizers path dependency")
    for content, number in texts.items():
        output.append(f"--- [{number:03d}] ---")
        output.extend(line.rstrip() for line in content.decode().splitlines())
        output.append("")
    return "\n".join(output).rstrip() + "\n"


def verified_notice(texts: dict[bytes, int], digest: str) -> bytes:
    for content in texts:
        if hashlib.sha256(content).hexdigest() == digest:
            return content
    raise ValueError("Missing verified upstream defmt-parser license")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True,
                        help="Directory containing tokenizers-0.23.3.tar.gz and crates/*.crate")
    parser.add_argument("--cache", type=Path, default=ROOT / ".build-wheels")
    args = parser.parse_args()
    lock = json.loads((ROOT / "packaging/homebrew/build-resources.json").read_bytes())
    item, = [r for r in lock["resources"] if r["name"] == "tokenizers"]
    result = generate(args.cache / item["filename"], item["sha256"],
                      args.sources / (SDIST + ".tar.gz"), SDIST_SHA, args.sources / "crates")
    sys.stdout.buffer.write(result.encode())


if __name__ == "__main__":
    main()
