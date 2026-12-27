"""Refuse an APK that is not the Sunnify app the release says it is.

Android ties an installed app to its package name and its signing certificate
for good: an update signed with another key does not install. The rest of what
this reads can change by accident in a dependency bump: a library can add a
permission, a build can lose a processor type, and a native library linked for
4 KB pages does not load on newer phones.

Standard library plus two tools from the Android SDK build-tools (aapt2 and
apksigner), found through ANDROID_HOME:

    python scripts/check_android_apk.py Sunnify-Android.apk

Exit codes: 0 the APK is right, 1 something in it is wrong, 2 could not tell.
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PACKAGE = "com.sunnypatel.sunnify"
# SHA-256 of the release certificate, also in SECURITY.md for users to compare
CERTIFICATE = (
    "138bcfe1c233485b554f7b8a07b146aea28a86a467683a8c46600a7ba7ae850b"  # pragma: allowlist secret
)
ABIS = {"arm64-v8a", "x86_64"}
MIN_SDK = 30
PERMISSIONS = {
    "android.permission.INTERNET",
    "android.permission.ACCESS_NETWORK_STATE",
    "android.permission.FOREGROUND_SERVICE",
    "android.permission.FOREGROUND_SERVICE_DATA_SYNC",
    "android.permission.POST_NOTIFICATIONS",
    "android.permission.WAKE_LOCK",
    # only asked for when the user picks a folder of their own, or after a reinstall
    "android.permission.MANAGE_EXTERNAL_STORAGE",
    # androidx declares it for its own broadcasts, and only this app can hold it
    f"{PACKAGE}.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION",
}
# run as programs, so a missing one only shows at the first download
TOOLS = {"libffmpeg.so", "libffprobe.so", "libqjs.so"}
PAGE = 16 * 1024
PT_LOAD = 1


def version_code(version: str) -> int:
    major, minor, patch = (int(part) for part in version.split("."))
    if minor > 99 or patch > 99:
        raise ValueError(
            f"{version} has no room in the version code, phones would refuse to update"
        )
    return major * 10_000 + minor * 100 + patch


def build_tool(name: str) -> str:
    """The newest installed copy of a build-tools program."""
    home = os.environ.get("ANDROID_HOME", "")
    found = sorted(
        Path(home).glob(f"build-tools/*/{name}"),
        key=lambda path: [int(n) for n in re.findall(r"\d+", path.parent.name)],
    )
    if not found:
        raise OSError(f"{name} not found under ANDROID_HOME ({home or 'not set'})")
    return str(found[-1])


def read_badging(text: str) -> dict:
    """What `aapt2 dump badging` says about an APK."""
    package = re.search(r"^package: (.*)$", text, re.MULTILINE)
    fields = dict(re.findall(r"(\w+)='([^']*)'", package.group(1))) if package else {}
    minimum = re.search(r"^(?:minSdk|sdk)Version:'(\d+)'", text, re.MULTILINE)
    return {
        "package": fields.get("name", ""),
        "version": fields.get("versionName", ""),
        "code": int(fields.get("versionCode") or 0),
        "min_sdk": int(minimum.group(1)) if minimum else 0,
        "permissions": set(
            re.findall(r"^uses-permission[^:]*: name='([^']+)'", text, re.MULTILINE)
        ),
        "debuggable": "application-debuggable" in text,
    }


def load_alignments(data: bytes) -> list[int]:
    """The alignment of every loadable part of a 64-bit ELF file."""
    if data[:5] != b"\x7fELF\x02":
        raise ValueError("not a 64-bit ELF file")
    table = struct.unpack_from("<Q", data, 32)[0]
    size, count = struct.unpack_from("<HH", data, 54)
    found = []
    for index in range(count):
        at = table + index * size
        if struct.unpack_from("<I", data, at)[0] == PT_LOAD:
            found.append(struct.unpack_from("<Q", data, at + 48)[0])
    return found


def library_problems(apk: Path) -> list[str]:
    problems, seen = [], {}
    with zipfile.ZipFile(apk) as archive:
        for name in archive.namelist():
            match = re.fullmatch(r"lib/([^/]+)/([^/]+\.so)", name)
            if not match:
                continue
            abi, library = match.groups()
            seen.setdefault(abi, set()).add(library)
            try:
                short = [size for size in load_alignments(archive.read(name)) if size % PAGE]
            except (ValueError, struct.error) as exc:
                problems.append(f"{name}: {exc}")
                continue
            if short:
                problems.append(f"{name} is linked for {min(short)} byte pages, not {PAGE}")
    if set(seen) != ABIS:
        problems.append(f"built for {sorted(seen)}, expected {sorted(ABIS)}")
    for abi, libraries in sorted(seen.items()):
        if missing := TOOLS - libraries:
            problems.append(f"{abi} has no {', '.join(sorted(missing))}")
    return problems


def badging_problems(info: dict, version: str) -> list[str]:
    problems = []
    for key, expected in (
        ("package", PACKAGE),
        ("version", version),
        ("code", version_code(version)),
        ("min_sdk", MIN_SDK),
    ):
        if info[key] != expected:
            problems.append(f"{key} is {info[key]!r}, expected {expected!r}")
    if info["debuggable"]:
        problems.append("it is debuggable, so any computer it is plugged into can read its data")
    if extra := info["permissions"] - PERMISSIONS:
        problems.append(f"it asks for {', '.join(sorted(extra))}, which nothing here uses")
    return problems


def certificates(text: str) -> list[str]:
    """SHA-256 of each signer in `apksigner verify --print-certs`."""
    return re.findall(r"certificate SHA-256 digest: ([0-9a-f]{64})", text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("apk", type=Path)
    parser.add_argument(
        "--any-signer", action="store_true", help="skip the certificate check, for a test build"
    )
    args = parser.parse_args(argv)
    try:
        version = (ROOT / "version.txt").read_text(encoding="utf-8").strip()
        badging = subprocess.run(
            [build_tool("aapt2"), "dump", "badging", str(args.apk)],
            capture_output=True, text=True, check=True,
        ).stdout  # fmt: skip
        problems = badging_problems(read_badging(badging), version) + library_problems(args.apk)
        signature = subprocess.run(
            [build_tool("apksigner"), "verify", "--verbose", "--print-certs", str(args.apk)],
            capture_output=True, text=True,
        )  # fmt: skip
    except (OSError, ValueError, subprocess.CalledProcessError, zipfile.BadZipFile) as exc:
        detail = getattr(exc, "stderr", "") or exc
        print(f"could not read {args.apk}: {detail}", file=sys.stderr)
        return 2
    signers = certificates(signature.stdout)
    if signature.returncode:
        problems.append(f"the signature does not verify: {signature.stderr.strip()[:300]}")
    elif not args.any_signer and set(signers) != {CERTIFICATE}:
        problems.append(
            f"signed by {signers}, not the release certificate {CERTIFICATE}: "
            "no installed copy could update to it"
        )
    if problems:
        print(f"{args.apk.name} is not fit to ship:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print(f"{args.apk.name}: {PACKAGE} {version}, {' + '.join(sorted(ABIS))}, 16 KB pages, signed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
