#!/usr/bin/env python3
"""Update one Chistocloud release and regenerate flat legacy Cydia indexes."""
import argparse
import bz2
from email.utils import formatdate
import gzip
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


PACKAGE = "ru.checklist2012.chistocloud"
INDEXES = ("Packages", "Packages.gz", "Packages.bz2")


def field(deb, name):
    return subprocess.check_output(
        ["dpkg-deb", "-f", str(deb), name], text=True
    ).strip()


def digest_file(path, algorithm):
    digest = hashlib.new(algorithm)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def paragraphs(data):
    for stanza in re.split(r"\n[ \t]*\n", data.decode("utf-8").strip()):
        fields = {}
        for line in stanza.splitlines():
            if line and not line[0].isspace() and ":" in line:
                key, value = line.split(":", 1)
                fields[key.lower()] = value.strip()
        if fields:
            yield fields


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deb", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    root = Path.cwd().resolve()
    release = root / "Release"
    debs = root / "debs"
    source = args.deb.expanduser().resolve()
    if not release.is_file() or not debs.is_dir():
        raise SystemExit("Run in the existing flat Cydia repository.")
    if source.is_relative_to(root):
        raise SystemExit("Supply the freshly built DEB from outside this repository.")
    if (field(source, "Package"), field(source, "Version"), field(source, "Section")) != (
        PACKAGE, args.version, "Multimedia"
    ):
        raise SystemExit("Unexpected package ID, version or section; nothing changed.")
    target = debs / f"chistocloud-v{args.version}.deb"
    old = []
    for path in sorted(debs.rglob("*.deb")):
        if field(path, "Package") != PACKAGE:
            if path == target:
                raise SystemExit("Target filename belongs to a different package.")
            continue
        version = field(path, "Version")
        if subprocess.run(["dpkg", "--compare-versions", version, "gt", args.version]).returncode == 0:
            raise SystemExit(f"Refusing to replace newer version {version}.")
        old.append(path)

    header = re.split(r"(?m)^(?:MD5Sum|SHA1|SHA256|SHA512):", release.read_text(), maxsplit=1)[0]
    header = re.sub(r"(?m)^Date:.*\n?", "", header).strip()
    if not header:
        raise SystemExit("Release header is missing.")

    # Keep recoverable backups until the new package and every index validate.
    with tempfile.TemporaryDirectory(prefix=".cydia-rebuild-", dir=root) as tmp:
        stage = Path(tmp)
        backup = stage / "backup"
        backup.mkdir()
        moved = []
        installed = False
        index_backups = {}
        try:
            for i, path in enumerate(old):
                saved = backup / str(i)
                path.rename(saved)
                moved.append((path, saved))
            installed = True
            shutil.copy2(source, target)

            raw = subprocess.check_output(["dpkg-scanpackages", "--multiversion", "debs", "/dev/null"])
            entries = list(paragraphs(raw))
            matches = [row for row in entries if row.get("package") == PACKAGE]
            if len(matches) != 1 or matches[0].get("version") != args.version:
                raise RuntimeError("The new version is not uniquely indexed.")
            if matches[0].get("section") != "Multimedia":
                raise RuntimeError("Package section is missing.")
            for row in entries:
                path = (root / row["filename"]).resolve()
                if not path.is_relative_to(debs.resolve()) or not path.is_file():
                    raise RuntimeError(f"Invalid index path: {path}")
                if path.stat().st_size != int(row["size"]):
                    raise RuntimeError(f"Size mismatch: {path}")
                for label, algo in (("md5sum", "md5"), ("sha1", "sha1"), ("sha256", "sha256")):
                    if label in row and digest_file(path, algo) != row[label]:
                        raise RuntimeError(f"{label} mismatch: {path}")

            blobs = {
                "Packages": raw,
                "Packages.gz": gzip.compress(raw, compresslevel=9, mtime=0),
                "Packages.bz2": bz2.compress(raw, compresslevel=9),
            }
            assert gzip.decompress(blobs["Packages.gz"]) == raw
            assert bz2.decompress(blobs["Packages.bz2"]) == raw
            lines = [header, "Date: " + formatdate(usegmt=True)]
            for label, algo in (("MD5Sum", "md5"), ("SHA1", "sha1"), ("SHA256", "sha256")):
                lines.append(label + ":")
                for name in INDEXES:
                    blob = blobs[name]
                    lines.append(f" {hashlib.new(algo, blob).hexdigest()} {len(blob)} {name}")
            blobs["Release"] = ("\n".join(lines) + "\n").encode()
            blobs[".nojekyll"] = b""

            for name, blob in blobs.items():
                destination = root / name
                index_backups[name] = destination.read_bytes() if destination.exists() else None
                staged = stage / name
                staged.write_bytes(blob)
                staged.replace(destination)
        except BaseException:
            for name, data in index_backups.items():
                destination = root / name
                if data is None:
                    destination.unlink(missing_ok=True)
                else:
                    destination.write_bytes(data)
            if installed:
                target.unlink(missing_ok=True)
            for path, saved in reversed(moved):
                saved.rename(path)
            raise

    print(f"OK: {PACKAGE} {args.version}, Section: Multimedia")
    print(f"OK: {len(entries)} package entries; all index sizes and hashes verified")
    print("OK: Packages, Packages.gz, Packages.bz2, Release, .nojekyll")


if __name__ == "__main__":
    main()
