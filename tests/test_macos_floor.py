"""Tests for the release gate that keeps a macOS floor from moving by accident."""

from __future__ import annotations

import contextlib
import os
import plistlib
import re
import struct
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_macos_floor as gate  # noqa: E402

ARM64, X86_64 = 0x0100000C, 0x01000007


def _packed(version: str) -> int:
    major, minor, patch = gate.as_version(version)
    return (major << 16) | (minor << 8) | patch


def macho(cpu: int = ARM64, *, minos: str | None = None, old: str | None = None, platform=1):
    """A 64-bit slice with the load commands that name a minimum system."""
    commands = []
    if minos:
        commands.append(struct.pack("<IIIIII", 0x32, 24, platform, _packed(minos), 0, 0))
    if old:
        commands.append(struct.pack("<IIII", 0x24, 16, _packed(old), 0))
    # one unrelated command first, as a real file has
    commands.insert(0, struct.pack("<II", 0x1B, 24) + bytes(16))
    body = b"".join(commands)
    return struct.pack("<IiiIIIII", 0xFEEDFACF, cpu, 0, 2, len(commands), len(body), 0, 0) + body


def universal(*slices: bytes, wide: bool = False) -> bytes:
    entry = 32 if wide else 20
    offset, table, body = 8 + entry * len(slices), b"", b""
    for data in slices:
        cpu = struct.unpack_from("<i", data, 4)[0]
        at = offset + len(body)
        if wide:
            table += struct.pack(">iiQQII", cpu, 0, at, len(data), 0, 0)
        else:
            table += struct.pack(">iiIII", cpu, 0, at, len(data), 0)
        body += data
    return struct.pack(">II", 0xCAFEBABF if wide else 0xCAFEBABE, len(slices)) + table + body


class TestFileFloors:
    def test_a_slice_names_its_floor(self):
        assert gate.file_floors(macho(minos="14.4")) == {ARM64: (14, 4, 0)}
        assert gate.file_floors(macho(X86_64, old="10.13.6")) == {X86_64: (10, 13, 6)}

    @pytest.mark.parametrize("wide", [False, True])
    def test_a_universal_file_names_one_per_architecture(self, wide):
        data = universal(macho(X86_64, minos="10.15"), macho(ARM64, minos="11.0"), wide=wide)
        assert gate.file_floors(data) == {X86_64: (10, 15, 0), ARM64: (11, 0, 0)}

    def test_another_platforms_floor_is_not_a_macos_one(self):
        assert gate.file_floors(macho(minos="17.0", platform=2)) == {}

    @pytest.mark.parametrize(
        "data",
        [
            b"",
            b"#!/bin/sh\necho hi\n",
            b"\xcf\xfa\xed\xfe",  # a header cut short
            macho(minos="14.4")[:40],  # load commands cut short
            b"\xca\xfe\xba\xbe\x00\x00\x00\x41" + bytes(64),  # a java class, same first bytes
        ],
    )
    def test_anything_else_names_none(self, data):
        assert gate.file_floors(data) == {}


def _bundle(tmp_path, declared: str | None = "14.4", qt: str = "14.4"):
    app = tmp_path / "Sunnify.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    libs = app / "Contents" / "Frameworks"
    libs.mkdir()
    plist = {"CFBundleExecutable": "Sunnify"}
    if declared:
        plist["LSMinimumSystemVersion"] = declared
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(plist))
    (app / "Contents" / "MacOS" / "Sunnify").write_bytes(macho(minos="11.0"))
    (libs / "QtCore").write_bytes(macho(minos=qt))
    (libs / "ffmpeg").write_bytes(macho(minos="12.0"))
    # the other architecture's slice is never loaded by this app
    (libs / "wheel.so").write_bytes(universal(macho(X86_64, minos="26.0"), macho(minos="11.0")))
    (libs / "notes.txt").write_text("not a library", encoding="utf-8")
    with contextlib.suppress(OSError):  # windows without the privilege to link
        (libs / "QtCore.link").symlink_to(libs / "QtCore")
    return app


class TestBundle:
    def test_the_floor_is_the_newest_demand_of_what_the_app_runs_as(self, tmp_path):
        assert gate.bundle_floor(_bundle(tmp_path)) == ((14, 4, 0), "Contents/Frameworks/QtCore")

    def test_a_bundle_that_runs_where_it_says_passes(self, tmp_path, capsys):
        assert gate.main([str(_bundle(tmp_path))]) == 0
        assert "says macOS 14.4" in capsys.readouterr().out

    def test_a_dependency_that_raised_its_floor_fails_the_build(self, tmp_path, capsys):
        """2.9.1: the bundle said nothing new and Qt 6.12 had moved from 13.0 to 14.4."""
        assert gate.main([str(_bundle(tmp_path, declared="13.0"))]) == 1
        said = capsys.readouterr().err
        assert "macOS 13.0" in said and "QtCore needs 14.4" in said and "Sunnify.spec" in said

    def test_a_bundle_that_states_no_floor_fails(self, tmp_path, capsys):
        assert gate.main([str(_bundle(tmp_path, declared=None))]) == 1
        assert "states no minimum macOS" in capsys.readouterr().err

    def test_stating_more_than_is_needed_passes(self, tmp_path):
        assert gate.main([str(_bundle(tmp_path, declared="15.0"))]) == 0

    def test_a_patch_level_counts(self, tmp_path):
        assert gate.main([str(_bundle(tmp_path, declared="14.4", qt="14.4.1"))]) == 1
        assert gate.main([str(_bundle(tmp_path / "b", declared="14", qt="14.0"))]) == 0

    def test_something_that_is_not_a_bundle_cannot_be_judged(self, tmp_path, capsys):
        assert gate.main([str(tmp_path / "missing.app")]) == 2
        empty = _bundle(tmp_path)
        for name in ("QtCore", "ffmpeg", "wheel.so"):
            (empty / "Contents" / "Frameworks" / name).unlink()
        (empty / "Contents" / "MacOS" / "Sunnify").write_bytes(b"#!/bin/sh\n")
        assert gate.main([str(empty)]) == 2

    def test_a_floor_that_is_not_a_version_fails(self, tmp_path, capsys):
        assert gate.main([str(_bundle(tmp_path, declared="sonoma"))]) == 1
        assert "not a version number" in capsys.readouterr().err


def test_the_release_build_runs_the_gate_before_it_attests():
    """The gate is only real while the pipeline runs it, on the bundle it is about to sign."""
    path = os.path.join(ROOT, ".github", "workflows", "release-build.yml")
    with open(path, encoding="utf-8") as handle:
        workflow = handle.read()
    built = workflow.index("pyinstaller Sunnify.spec")
    checked = workflow.index("python scripts/check_macos_floor.py dist/Sunnify.app")
    assert built < checked < workflow.index("codesign --force") < workflow.index("attest-build")


def _read(*parts: str) -> str:
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def _spec_floor() -> str:
    return re.search(r"'LSMinimumSystemVersion': '([\d.]+)'", _read("Sunnify.spec")).group(1)


def test_the_spec_states_the_floor_the_readme_gives():
    """The floor is written in two places a person reads; they move together."""
    # the Apple Silicon and Intel rows
    assert _read("README.md").count(f"macOS {_spec_floor()}+") == 2


# ref: https://github.com/Homebrew/brew/blob/main/Library/Homebrew/macos_version.rb
_HOMEBREW_NAMES = {"14": "sonoma", "15": "sequoia", "26": "tahoe", "27": "golden_gate"}


def test_the_cask_asks_for_the_release_the_spec_does():
    """Without it Homebrew replaces a working older version with one that cannot start."""
    named = _HOMEBREW_NAMES[_spec_floor().split(".")[0]]
    assert re.findall(r"^\s*depends_on macos: :(\w+)$", _read("Casks", "sunnify.rb"), re.M) == [
        named
    ]
