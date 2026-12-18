"""Fail when the macOS app needs a newer macOS than it says it does.

Every library in the bundle records the oldest macOS it loads on, and a
dependency can raise that in a minor release: Qt 6.12 moved from macOS 13 to
14.4, and 2.9.1 shipped it without anyone deciding to drop macOS 13. The bundle
states its own floor in LSMinimumSystemVersion (Sunnify.spec), which is also
what makes macOS refuse an older system with a sentence instead of a crash, so
a build whose libraries need more than that is a floor moved by accident.

Standard library only, so the release build can run it on the bundle it just
made, on any runner:

    python scripts/check_macos_floor.py dist/Sunnify.app

Exit codes: 0 the bundle runs where it says, 1 it needs a newer macOS or states
no floor, 2 could not tell (not a bundle, nothing to read).
"""

from __future__ import annotations

import argparse
import plistlib
import struct
import sys
from pathlib import Path

MH_MAGIC_64 = 0xFEEDFACF
FAT_MAGIC, FAT_MAGIC_64 = 0xCAFEBABE, 0xCAFEBABF
# the first four bytes on disk of a 64-bit slice and of the two universal headers
MACH_O_STARTS = {b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"}
LC_VERSION_MIN_MACOSX, LC_BUILD_VERSION = 0x24, 0x32
PLATFORM_MACOS = 1
HEADER_SIZE = 32

Version = tuple[int, int, int]


def as_version(text: str) -> Version:
    major, minor, patch, *_ = [int(part) for part in text.strip().split(".")] + [0, 0]
    return major, minor, patch


def shown(version: Version) -> str:
    return ".".join(str(part) for part in (version if version[2] else version[:2]))


def _unpacked(packed: int) -> Version:
    return packed >> 16, (packed >> 8) & 0xFF, packed & 0xFF


def _slice_floor(data: bytes, offset: int) -> tuple[int, Version] | None:
    """(cpu type, oldest macOS) of one 64-bit slice, or None when it names none."""
    if struct.unpack_from("<I", data, offset)[0] != MH_MAGIC_64:
        return None
    cpu, _subtype, _filetype, count = struct.unpack_from("<iiII", data, offset + 4)
    position, floor = offset + HEADER_SIZE, None
    for _ in range(count):
        command, size = struct.unpack_from("<II", data, position)
        if command == LC_BUILD_VERSION:
            platform, minos = struct.unpack_from("<II", data, position + 8)
            if platform == PLATFORM_MACOS:
                floor = _unpacked(minos)
        elif command == LC_VERSION_MIN_MACOSX:
            floor = _unpacked(struct.unpack_from("<I", data, position + 8)[0])
        if size <= 0:
            break
        position += size
    return (cpu, floor) if floor else None


def file_floors(data: bytes) -> dict[int, Version]:
    """Oldest macOS each architecture of a Mach-O file loads on; empty for anything else."""
    try:
        magic = struct.unpack_from(">I", data, 0)[0]
        if magic in (FAT_MAGIC, FAT_MAGIC_64):
            count = struct.unpack_from(">I", data, 4)[0]
            wide = magic == FAT_MAGIC_64
            entry, field = (32, ">Q") if wide else (20, ">I")
            offsets = [struct.unpack_from(field, data, 16 + i * entry)[0] for i in range(count)]
        else:
            offsets = [0]
        found = [_slice_floor(data, offset) for offset in offsets]
    except struct.error:
        return {}
    return dict(item for item in found if item)


def bundle_floor(app: Path) -> tuple[Version, str] | None:
    """The newest macOS any library demands for the architectures the app runs as."""
    plist = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    executable = app / "Contents" / "MacOS" / plist["CFBundleExecutable"]
    shipped = set(file_floors(executable.read_bytes()))
    worst: tuple[Version, str] | None = None
    for path in sorted(app.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as handle:
            head = handle.read(4)
            if head not in MACH_O_STARTS:
                continue
            data = head + handle.read()
        for cpu, floor in file_floors(data).items():
            if cpu in shipped and (worst is None or floor > worst[0]):
                worst = (floor, path.relative_to(app).as_posix())
    return worst


def verdict(declared: str | None, needed: Version, culprit: str) -> tuple[int, str]:
    if not declared:
        return 1, (
            f"Sunnify.app states no minimum macOS, and {culprit} needs {shown(needed)}.\n"
            f"Set LSMinimumSystemVersion to {shown(needed)} in Sunnify.spec."
        )
    if needed > as_version(declared):
        return 1, (
            f"Sunnify.app says it runs on macOS {declared}, but {culprit} needs "
            f"{shown(needed)}.\nA dependency raised its floor. Either pin it back, or drop "
            f"the older macOS on purpose: set LSMinimumSystemVersion to {shown(needed)} in "
            "Sunnify.spec and say so in the README and the release notes."
        )
    return 0, f"Sunnify.app says macOS {declared}; nothing in it needs newer ({shown(needed)})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("app", type=Path, help="path to the built Sunnify.app")
    args = parser.parse_args(argv)
    try:
        plist = plistlib.loads((args.app / "Contents" / "Info.plist").read_bytes())
        worst = bundle_floor(args.app)
    except (OSError, KeyError, plistlib.InvalidFileException) as exc:
        print(f"could not read {args.app} as an app bundle: {exc}", file=sys.stderr)
        return 2
    if worst is None:
        print(f"no Mach-O file in {args.app} names a macOS version", file=sys.stderr)
        return 2
    try:
        code, message = verdict(plist.get("LSMinimumSystemVersion"), *worst)
    except ValueError:
        code, message = 1, "LSMinimumSystemVersion in Sunnify.spec is not a version number"
    print(message, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
