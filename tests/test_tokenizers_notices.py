"""Generated CycloneDX, Cargo and notice fixtures only. No downloads or builds."""
import hashlib
import io
import json
import tarfile
import zipfile

import pytest

from tools.tokenizers_notices import generate, headers


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_tar(path, root, files):
    with tarfile.open(path, "w:gz") as archive:
        for name, text in files.items():
            info = tarfile.TarInfo(f"{root}/{name}")
            if text is None:
                info.type = tarfile.SYMTYPE
                info.linkname = "Cargo.toml"
                archive.addfile(info)
            else:
                raw = text.encode()
                info.size = len(raw)
                archive.addfile(info, io.BytesIO(raw))


def packages(tmp_path, *, crate_license="MIT/Apache-2.0", local_license="Apache-2.0",
             notice="regular", bad_lock=False, duplicate=False):
    crates = tmp_path / "crates"
    crates.mkdir()
    components = [{
        "type": "library", "name": "tokenizers", "version": "0.23.2", "scope": "required",
        "licenses": [{"expression": "Apache-2.0"}],
    }]
    lock = ['version = 4', '[[package]]\nname = "tokenizers-python"\nversion = "0.23.3"',
            '[[package]]\nname = "tokenizers"\nversion = "0.23.2"']
    for version, scope, marker in [("1.2.3", "required", "Alpha"), ("2.1.0", "excluded", "Beta")]:
        root = f"example-crate-{version}"
        path = crates / f"{root}.crate"
        package = f'name = "example-crate"\nversion = "{version}"'
        files = {"Cargo.toml": f'[package]\n{package}\nlicense = "{crate_license}"\n'}
        if notice not in ("missing", "attribution-only"):
            files["LICENSE-MIT"] = f"Copyright © {marker}\n\n  Synthetic MIT terms.\n"
            files["LICENSE-APACHE"] = f"Synthetic Apache terms for {marker}.\n"
        if notice != "missing":
            files["NOTICE"] = None if notice == "symlink" else "Shared attribution.\n"
        write_tar(path, root, files)
        digest = sha(path)
        lock_digest = "0" * 64 if bad_lock else digest
        lock.append(f'[[package]]\n{package}\n'
                    'source = "registry+https://github.com/rust-lang/crates.io-index"\n'
                    f'checksum = "{lock_digest}"')
        components.append({
            "type": "library", "name": "example-crate", "version": version, "scope": scope,
            "hashes": [{"alg": "SHA-256", "content": digest}],
            "licenses": [{"expression": "MIT OR Apache-2.0"}],
        })
    if duplicate:
        components.append(components[-1])
    sbom = {
        "metadata": {"component": {"name": "tokenizers-python", "version": "0.23.3"}},
        "components": components,
    }
    wheel = tmp_path / "tokenizers-0.23.3-cp310-abi3-macosx_11_0_arm64.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("tokenizers-0.23.3.dist-info/sboms/tokenizers-python.cyclonedx.json",
                         json.dumps(sbom))
    sdist = tmp_path / "tokenizers-0.23.3.tar.gz"
    write_tar(sdist, "tokenizers-0.23.3", {
        "bindings/python/Cargo.lock": "\n\n".join(lock) + "\n",
        "tokenizers/Cargo.toml": ('[package]\nname = "tokenizers"\nversion = "0.23.2"\n'
                                  f'license = "{local_license}"\n'),
        "tokenizers/LICENSE": "Synthetic local Apache text.\n",
    })
    return wheel, sha(wheel), sdist, sha(sdist), crates


def test_notices_preserve_local_and_registry_texts_for_all_versions_and_scopes(tmp_path):
    args = packages(tmp_path)
    before = {p: sha(p) for p in tmp_path.rglob("*") if p.is_file()}
    output = generate(*args)
    assert output == generate(*args)
    assert before == {p: sha(p) for p in tmp_path.rglob("*") if p.is_file()}
    assert "tokenizers 0.23.2 | required | Apache-2.0" in output
    assert "Synthetic local Apache text." in output
    assert "example-crate 1.2.3 | required | MIT OR Apache-2.0" in output
    assert "example-crate 2.1.0 | excluded | MIT OR Apache-2.0" in output
    assert output.count("] NOTICE\n") == 2
    assert output.count("Shared attribution.") == 1
    for marker in ("Alpha", "Beta"):
        assert f"Copyright © {marker}\n\n  Synthetic MIT terms." in output
        assert f"Synthetic Apache terms for {marker}." in output


@pytest.mark.parametrize("package", ["wheel", "sdist", "crate"])
def test_notices_reject_changed_archive_even_if_it_still_opens(tmp_path, package):
    args = packages(tmp_path)
    path = {"wheel": args[0], "sdist": args[2], "crate": args[4] / "example-crate-2.1.0.crate"}
    with path[package].open("ab") as stream:
        stream.write(b"extra bytes beyond archive")
    with pytest.raises(ValueError):
        generate(*args)


@pytest.mark.parametrize("changes", [
    {"bad_lock": True},
    {"crate_license": "BSD-2-Clause"},
    {"local_license": "MIT"},
    {"notice": "missing"},
    {"notice": "attribution-only"},
    {"notice": "symlink"},
    {"duplicate": True},
])
def test_notices_reject_inconsistent_inputs_even_with_valid_archive_hashes(tmp_path, changes):
    args = packages(tmp_path, **changes)
    with pytest.raises(ValueError):
        generate(*args)


@pytest.mark.parametrize("path", [
    "src/esa.hxx", "src/sais.hxx", "oniguruma/src/sample.c", "oniguruma/src/sample.h",
    "src/mpsc/queue.rs", "src/libm.rs",
])
def test_embedded_notices_keep_separate_blocks_and_omit_code(path):
    first = b"/* Copyright (c) Synthetic A\nTerms A */"
    second = b"/* Copyright (c) Synthetic B\nTerms B */"
    data = first + b"\n/* ordinary comment */\nint example;\n" + second
    assert list(headers("synthetic-1.0.0", path, data)) == [first, second]
