"""Fail when the release lock's yt-dlp is older than a release should ship.

A binary cannot update its own engine, and YouTube keeps breaking older ones,
so a release built on a stale pin ships broken downloads. The bar is the newest
yt-dlp that has been public for COOLDOWN_DAYS, the same cooldown Dependabot
applies; anything newer than that is reported but not required.

Standard library only, so the release pipeline can run it before any build
minutes are spent, and so can anyone about to tag:

    python scripts/check_engine_freshness.py

Exit codes: 0 current, 1 behind, 2 could not tell (PyPI unreachable, pin missing).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import ssl
import sys
import urllib.request
from pathlib import Path

PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"
COOLDOWN_DAYS = 7
REFRESH = (
    "uv pip compile requirements-build.in --universal --generate-hashes "
    "--upgrade-package yt-dlp -o requirements-build.txt"
)


def tls_context() -> ssl.SSLContext:
    """certifi's roots when it is installed: python.org's macOS builds have no CA store."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def as_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def locked_version(lock_text: str) -> str | None:
    match = re.search(r"^yt-dlp==([0-9.]+)", lock_text, flags=re.MULTILINE)
    return match.group(1) if match else None


def stable_releases(releases: dict) -> dict[str, dt.datetime]:
    """{version: first upload time} for final releases with a file that isn't yanked."""
    out = {}
    for version, files in releases.items():
        if not re.fullmatch(r"\d+(\.\d+)*", version):
            continue  # nightlies and pre-releases carry letters
        live = [f for f in files if not f.get("yanked")]
        if live:
            first = min(f["upload_time_iso_8601"] for f in live)
            out[version] = dt.datetime.fromisoformat(first.replace("Z", "+00:00"))
    return out


def verdict(locked: str, releases: dict, now: dt.datetime) -> tuple[int, str]:
    """(exit code, one line saying why) for a locked version against PyPI's release list."""
    stable = stable_releases(releases)
    if not stable:
        return 2, "PyPI listed no stable yt-dlp release"
    newest = max(stable, key=as_tuple)
    settled = [v for v, at in stable.items() if now - at >= dt.timedelta(days=COOLDOWN_DAYS)]
    required = max(settled, key=as_tuple) if settled else None
    if required and as_tuple(locked) < as_tuple(required):
        age = (now - stable[required]).days
        return 1, (
            f"the lock pins yt-dlp {locked}, but {required} has been out for {age} days. "
            f"Refresh the lock before releasing:\n  {REFRESH}"
        )
    if as_tuple(locked) < as_tuple(newest):
        age = (now - stable[newest]).days
        return 0, (
            f"yt-dlp {locked} is current; {newest} is {age} days old, inside the "
            f"{COOLDOWN_DAYS}-day cooldown, so it is not required yet"
        )
    return 0, f"yt-dlp {locked} is the newest release"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lock", default="requirements-build.txt", help="the hash lock to check")
    args = parser.parse_args(argv)

    locked = locked_version(Path(args.lock).read_text(encoding="utf-8"))
    if not locked:
        print(f"no yt-dlp pin found in {args.lock}", file=sys.stderr)
        return 2
    try:
        with urllib.request.urlopen(PYPI_URL, timeout=20, context=tls_context()) as response:
            releases = json.load(response)["releases"]
    except (OSError, ValueError, KeyError) as exc:
        print(f"could not read yt-dlp's releases from PyPI: {exc}", file=sys.stderr)
        return 2
    code, message = verdict(locked, releases, dt.datetime.now(dt.UTC))
    print(message, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
