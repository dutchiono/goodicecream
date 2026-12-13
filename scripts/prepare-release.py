#!/usr/bin/env python3
"""Prepare a reviewed Good Ice Cream CI artifact in disposable scratch; never promote it."""

import argparse
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile


CAP = 64 * 1024 * 1024
HEX_COMMIT = re.compile(r"[a-f0-9]{40}")
HEX_DIGEST = re.compile(r"[a-f0-9]{64}")
COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def checked_bytes(path, maximum):
    require(stat.S_ISREG(path.lstat().st_mode), f"expected a regular bundle file: {path.name}")
    with path.open("rb") as file:
        result = file.read(maximum + 1)
    require(0 < len(result) <= maximum, f"file outside permitted size: {path.name}")
    return result


def verify_receipt(bundle, reviewed_sha, reviewed_digest):
    require(HEX_COMMIT.fullmatch(reviewed_sha), "expected an independent reviewed full commit SHA")
    require(HEX_DIGEST.fullmatch(reviewed_digest), "expected an independent reviewed archive SHA-256")
    require(checked_bytes(bundle / "REVISION", 41) == (reviewed_sha + "\n").encode(),
            "bundle revision does not match reviewed commit")
    require(checked_bytes(bundle / "SHA256SUMS", 100) == (reviewed_digest + "  dist.tar.gz\n").encode(),
            "bundle checksum receipt does not match reviewed archive")
    archive = checked_bytes(bundle / "dist.tar.gz", CAP)
    require(hashlib.sha256(archive).hexdigest() == reviewed_digest,
            "archive bytes do not match reviewed digest")
    return archive


def unpack_archive(payload, stage):
    seen = set()
    unpacked = 0
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        for index, member in enumerate(archive):
            require(index < 2000, "too many archive members")
            name = member.name
            if index == 0 and name == "." and member.isdir():
                continue
            name = name.removeprefix("./")
            parts = name.split("/")
            require(all(COMPONENT.fullmatch(p) and p != "node_modules" for p in parts),
                    "unsafe archive member path")
            require(name not in seen, "duplicate archive member")
            seen.add(name)
            out = stage.joinpath(*parts)
            if member.isdir():
                out.mkdir(parents=True, exist_ok=True)
            else:
                require(member.isfile() and not member.issparse(), "nonregular archive member")
                unpacked += member.size
                require(0 <= member.size and unpacked <= 2 * CAP, "archive expands beyond byte limit")
                out.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as data, out.open("xb") as file:
                    shutil.copyfileobj(data, file)


def prepare(bundle, scratch, rollback, revision, digest):
    require(os.geteuid() != 0, "run the preflight as a dedicated, unprivileged account")
    tmp = Path("/tmp").resolve(strict=True)
    require(scratch.is_absolute() and scratch.resolve(strict=True) == scratch and scratch.is_dir()
            and scratch != tmp and scratch.is_relative_to(tmp),
            "choose an existing real private scratch subdirectory under /tmp")
    require(scratch.stat().st_uid == os.geteuid() and not (scratch.stat().st_mode & 0o077),
            "scratch must be owned by the operator with no group or world access")
    require(rollback.is_absolute() and rollback.resolve(strict=True) == rollback and rollback.is_dir(),
            "choose an absolute real independent rollback tree")
    require(not scratch.is_relative_to(rollback) and not rollback.is_relative_to(scratch),
            "scratch and rollback must be separate trees")
    payload = verify_receipt(bundle, revision, digest)
    stage = Path(tempfile.mkdtemp(prefix="goodicecream-verified-", dir=scratch))
    try:
        unpack_archive(payload, stage)
        checker = Path(__file__).with_name("check-release.py")
        result = subprocess.run([sys.executable, "-B", str(checker), str(stage), "--rollback", str(rollback)],
                                check=False, capture_output=True, text=True, timeout=40)
        require(result.returncode == 0, result.stderr.strip() or "site or rollback smoke check failed")
    except BaseException:
        shutil.rmtree(stage)
        raise
    return stage


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--scratch-dir", required=True, type=Path)
    parser.add_argument("--rollback", required=True, type=Path)
    parser.add_argument("--expected-revision", required=True)
    parser.add_argument("--expected-sha256", required=True)
    args = parser.parse_args()
    try:
        stage = prepare(args.bundle, args.scratch_dir, args.rollback, args.expected_revision, args.expected_sha256)
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as err:
        parser.exit(1, f"Good Ice Cream recovery preflight rejected: {err}\n")
    print(stage)
