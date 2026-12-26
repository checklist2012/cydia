#!/usr/bin/env python3
"""Rebuild flat and legacy Cydia indexes, preserving per-package depictions."""
from pathlib import Path
from email.utils import formatdate
import bz2
import gzip
import hashlib
import re
import subprocess

ROOT = Path(__file__).resolve().parent
BASE = "https://checklist2012.github.io/cydia/"
DEP = {
    "ru.checklist2012." + app + suffix: BASE + "depictions/" + app + "/index.html"
    for app in ("chistocloud", "chistonet")
    for suffix in ("", ".armv7")
}
INDEXES = ("Packages", "Packages.gz", "Packages.bz2")
NESTED = ROOT / "dists/stable/main/binary-iphoneos-arm"

def fields(stanza):
    result = {}
    key = None
    for line in stanza.splitlines():
        if line.startswith((" ", "\t")) and key:
            result[key] += "\n" + line
        elif ":" in line:
            key, value = line.split(":", 1)
            if key in result:
                raise ValueError("Duplicate field: " + key)
            result[key] = value.strip()
    return result

def rows(raw):
    return [fields(x) for x in re.split(r"\n[ \t]*\n", raw.decode().strip()) if x]

def digest(path, algo):
    h = hashlib.new(algo)
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def validate(raw):
    seen = set()
    for row in rows(raw):
        package = row["Package"]
        if package in DEP:
            if package in seen or row.get("Depiction") != DEP[package]:
                raise ValueError("Duplicate or invalid depiction: " + package)
            seen.add(package)
            local = ROOT / DEP[package][len(BASE):]
            if not local.is_file():
                raise ValueError("Missing depiction: " + str(local))
        path = (ROOT / row["Filename"]).resolve()
        if ROOT / "debs" not in path.parents or not path.is_file():
            raise ValueError("Invalid DEB path: " + str(path))
        if path.stat().st_size != int(row["Size"]):
            raise ValueError("Invalid DEB size: " + str(path))
        for field, algo in (("MD5sum", "md5"), ("SHA1", "sha1"), ("SHA256", "sha256")):
            if field not in row or digest(path, algo) != row[field]:
                raise ValueError("Invalid " + field + ": " + str(path))
    if seen != set(DEP):
        raise ValueError("Missing packages: " + str(set(DEP) - seen))

def release_blob(path, blobs):
    header = re.split(r"(?m)^(?:MD5Sum|SHA1|SHA256|SHA512):", path.read_text(), maxsplit=1)[0]
    header = re.sub(r"(?m)^Date:.*\n?", "", header).strip()
    if not header:
        raise ValueError("Missing Release header: " + str(path))
    lines = [header, "Date: " + formatdate(usegmt=True)]
    for label, algo in (("MD5Sum", "md5"), ("SHA1", "sha1"), ("SHA256", "sha256")):
        lines.append(label + ":")
        for name, blob in blobs.items():
            lines.append(" %s %d %s" % (hashlib.new(algo, blob).hexdigest(), len(blob), name))
    return ("\n".join(lines) + "\n").encode()

def main():
    raw = subprocess.check_output(["dpkg-scanpackages", "--multiversion", "debs", "/dev/null"], cwd=ROOT)
    stanzas = []
    for stanza in re.split(r"\n[ \t]*\n", raw.decode().strip()):
        if not stanza:
            continue
        package = fields(stanza)["Package"]

        if package in (
            "ru.checklist2012.chistonet",
            "ru.checklist2012.chistonet.armv7",
        ):
            stanza = re.sub(
                r"(?m)^Author:.*$",
                "Author: sqmrak, checklist2012",
                stanza
            )

        if package in DEP:
            stanza = re.sub(r"(?m)^Depiction:.*\n?(?:[ \t].*\n?)*", "", stanza).rstrip()
            stanza += "\nDepiction: " + DEP[package]
        stanzas.append(stanza)
    raw = ("\n\n".join(stanzas) + "\n\n").encode()
    validate(raw)
    blobs = {"Packages": raw, "Packages.gz": gzip.compress(raw, compresslevel=9, mtime=0),
             "Packages.bz2": bz2.compress(raw, compresslevel=9)}
    assert gzip.decompress(blobs["Packages.gz"]) == raw
    assert bz2.decompress(blobs["Packages.bz2"]) == raw
    # Build Release data before touching the files.
    releases = {ROOT / "Release": release_blob(ROOT / "Release", blobs)}
    for directory in (ROOT / "dists/stable", NESTED):
        release = directory / "Release"
        if release.exists():
            rel = {str((NESTED / n).relative_to(directory)): b for n, b in blobs.items()}
            releases[release] = release_blob(release, rel)
    NESTED.mkdir(parents=True, exist_ok=True)
    for folder in (ROOT, NESTED):
        for name, data in blobs.items():
            (folder / name).write_bytes(data)
    for path, data in releases.items():
        path.write_bytes(data)
    (ROOT / ".nojekyll").touch()
    print("OK: all four depictions, package sizes and hashes; both index locations")
if __name__ == "__main__":
    main()
