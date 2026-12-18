"""Fail when the release lock's yt-dlp is older than a release should ship.

A binary cannot update its own engine, and YouTube keeps breaking older ones,
so a release built on a stale pin ships broken downloads. The bar is the newest
yt-dlp that has been public for COOLDOWN_DAYS, the same cooldown Dependabot
applies; anything newer than that is reported but not required.

The lock's yt-dlp-ejs is held to the one that yt-dlp pins for itself: yt-dlp
refuses a challenge solver of another version, which breaks downloads with
YouTube cookies while everything else still passes.

Standard library only, so the release pipeline can run it before any build
minutes are spent, and so can anyone about to tag:

    python scripts/check_engine_freshness.py

Exit codes: 0 current, 1 behind or the wrong solver, 2 could not tell (PyPI
unreachable, pin missing).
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
PYPI_VERSION_URL = "https://pypi.org/pypi/yt-dlp/{version}/json"
COOLDOWN_DAYS = 7
COMPILE = "uv pip compile requirements-build.in --universal --generate-hashes"
# both, or the solver stays behind the yt-dlp that needs a newer one
REFRESH = (
    f"{COMPILE} --upgrade-package yt-dlp --upgrade-package yt-dlp-ejs -o requirements-build.txt"
)
PIN_SOLVER = f"{COMPILE} --upgrade-package yt-dlp-ejs=={{version}} -o requirements-build.txt"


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


def locked_solver(lock_text: str) -> str | None:
    match = re.search(r"^yt-dlp-ejs==([0-9.]+)", lock_text, flags=re.MULTILINE)
    return match.group(1) if match else None


def accepted_solver(requires_dist: list[str] | None) -> str | None:
    """The yt-dlp-ejs a yt-dlp release pins for itself, out of its PyPI metadata."""
    for requirement in requires_dist or []:
        match = re.match(r"yt-dlp-ejs\s*==\s*([0-9.]+)", requirement)
        if match:
            return match.group(1)
    return None


def solver_verdict(locked: str, solver: str | None, accepted: str | None) -> tuple[int, str]:
    """(exit code, one line saying why) for the lock's solver against the one yt-dlp accepts."""
    if accepted is None:
        return 0, f"yt-dlp {locked} names no solver, so there is nothing to hold yt-dlp-ejs to"
    if solver == accepted:
        return 0, f"yt-dlp-ejs {solver} is the solver yt-dlp {locked} accepts"
    found = f"pins yt-dlp-ejs {solver}" if solver else "has no yt-dlp-ejs pin"
    return 1, (
        f"the lock {found}, but yt-dlp {locked} only accepts {accepted}, and downloads with "
        f"YouTube cookies fail on any other. Pin it:\n  {PIN_SOLVER.format(version=accepted)}"
    )


def fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=20, context=tls_context()) as response:
        return json.load(response)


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

    lock_text = Path(args.lock).read_text(encoding="utf-8")
    locked = locked_version(lock_text)
    if not locked:
        print(f"no yt-dlp pin found in {args.lock}", file=sys.stderr)
        return 2
    try:
        releases = fetch_json(PYPI_URL)["releases"]
    except (OSError, ValueError, KeyError) as exc:
        print(f"could not read yt-dlp's releases from PyPI: {exc}", file=sys.stderr)
        return 2
    code, message = verdict(locked, releases, dt.datetime.now(dt.UTC))
    print(message, file=sys.stderr if code else sys.stdout)
    if code:
        return code  # a stale lock is regenerated, and the run after that checks its solver
    try:
        requires = fetch_json(PYPI_VERSION_URL.format(version=locked))["info"]["requires_dist"]
    except (OSError, ValueError, KeyError) as exc:
        print(f"could not read yt-dlp {locked}'s metadata from PyPI: {exc}", file=sys.stderr)
        return 2
    code, message = solver_verdict(locked, locked_solver(lock_text), accepted_solver(requires))
    print(message, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
