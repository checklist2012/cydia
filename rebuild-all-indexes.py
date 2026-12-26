#!/usr/bin/env python3
from pathlib import Path
from email.utils import formatdate
import subprocess
import hashlib
import gzip
import bz2
import re

root = Path.cwd()

raw = subprocess.check_output([
    "dpkg-scanpackages", "--multiversion",
    "debs", "/dev/null"
])

for package in (
    "ru.checklist2012.chistocloud",
    "ru.checklist2012.chistocloud.armv7",
    "ru.checklist2012.chistonet",
    "ru.checklist2012.chistonet.armv7",
):
    assert f"Package: {package}\n".encode() in raw, package

blobs = {
    "Packages": raw,
    "Packages.gz": gzip.compress(raw, compresslevel=9, mtime=0),
    "Packages.bz2": bz2.compress(raw, compresslevel=9),
}

for folder in (
    root,
    root / "dists/stable/main/binary-iphoneos-arm",
):
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in blobs.items():
        (folder / name).write_bytes(data)

release = root / "Release"
header = re.split(
    r"(?m)^(MD5Sum|SHA1|SHA256|SHA512):",
    release.read_text(), maxsplit=1
)[0]

header = re.sub(r"(?m)^Date:.*\n?", "", header).strip()
lines = [header, "Date: " + formatdate(usegmt=True)]

for label, algo in (
    ("MD5Sum", "md5"),
    ("SHA1", "sha1"),
    ("SHA256", "sha256"),
):
    lines.append(label + ":")
    for name, data in blobs.items():
        digest = hashlib.new(algo, data).hexdigest()
        lines.append(f" {digest} {len(data)} {name}")

release.write_text("\n".join(lines) + "\n")
(root / ".nojekyll").touch()

print("OK: all four packages indexed")
