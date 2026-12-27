"""Tests for the two checks that keep a wrong or broken APK out of a release."""

from __future__ import annotations

import os
import re
import struct
import sys
import types
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_android_apk as gate  # noqa: E402
import check_android_boot as boot  # noqa: E402

VERSION = open(os.path.join(ROOT, "version.txt"), encoding="utf-8").read().strip()  # noqa: SIM115
OTHER_CERTIFICATE = "0" * 64


def elf(*alignments: int) -> bytes:
    """A 64-bit library with one loadable part per alignment, after an unrelated one."""
    parts = [struct.pack("<IIQQQQQQ", kind, 5, 0, 0, 0, 64, 64, align)
             for kind, align in [(4, 4), *((1, align) for align in alignments)]]  # fmt: skip
    header = b"\x7fELF\x02\x01\x01".ljust(16, b"\0")
    header += struct.pack("<HHIQQQIHHHHHH", 3, 183, 1, 0, 64, 0, 0, 64, 56, len(parts), 64, 0, 0)
    return header + b"".join(parts)


def badging(**changed) -> str:
    fields = {
        "name": gate.PACKAGE,
        "code": gate.version_code(VERSION),
        "version": VERSION,
        "min_sdk": 30,
        "extra": "",
        **changed,
    }
    asked = "\n".join(f"uses-permission: name='{name}'" for name in sorted(gate.PERMISSIONS))
    return (
        f"package: name='{fields['name']}' versionCode='{fields['code']}' "
        f"versionName='{fields['version']}' platformBuildVersionName='17'\n"
        f"minSdkVersion:'{fields['min_sdk']}'\ntargetSdkVersion:'37'\n{asked}\n{fields['extra']}\n"
    )


@pytest.fixture
def shipped(tmp_path, monkeypatch):
    """Runs the gate on an APK whose contents and tool output a test can change."""

    def run(*args, libraries=None, info=None, signer=gate.CERTIFICATE, verified=True):
        apk = tmp_path / "Sunnify-Android.apk"
        with zipfile.ZipFile(apk, "w") as archive:
            archive.writestr("classes.dex", b"")
            for name, data in (libraries or good_libraries()).items():
                archive.writestr(f"lib/{name}", data)

        def tool(command, **_kwargs):
            if "badging" in command:
                return types.SimpleNamespace(stdout=info or badging(), stderr="", returncode=0)
            return types.SimpleNamespace(
                stdout=f"Signer #1 certificate SHA-256 digest: {signer}\n",
                stderr="" if verified else "DOES NOT VERIFY",
                returncode=0 if verified else 1,
            )

        monkeypatch.setattr(gate, "build_tool", lambda name: name)
        monkeypatch.setattr(gate.subprocess, "run", tool)
        return gate.main([str(apk), *args])

    return run


def good_libraries() -> dict[str, bytes]:
    return {f"{abi}/{tool}": elf(16384) for abi in gate.ABIS for tool in gate.TOOLS}


def test_the_right_apk_passes(shipped, capsys):
    assert shipped() == 0
    assert VERSION in capsys.readouterr().out


@pytest.mark.parametrize(
    ("info", "said"),
    [
        (badging(name="com.example.sunnify"), "package is"),
        (badging(version="0.0.1"), "version is"),
        (badging(code=1), "code is 1"),
        (badging(min_sdk=24), "min_sdk is 24"),
        (badging(extra="application-debuggable"), "debuggable"),
        (badging(extra="uses-permission: name='android.permission.CAMERA'"), "CAMERA"),
        (
            badging(extra="uses-permission-sdk-23: name='android.permission.READ_CONTACTS'"),
            "READ_CONTACTS",
        ),
    ],
)
def test_a_changed_identity_is_refused(shipped, capsys, info, said):
    assert shipped(info=info) == 1
    assert said in capsys.readouterr().err


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"x86_64/libffmpeg.so": elf(16384, 4096)}, "4096 byte pages"),
        ({"x86_64/libffmpeg.so": b"\x7fELF\x01" + bytes(60)}, "not a 64-bit ELF file"),
        ({"armeabi-v7a/libqjs.so": elf(16384)}, "built for"),
        ({"arm64-v8a/libqjs.so": None}, "arm64-v8a has no libqjs.so"),
    ],
)
def test_a_library_a_phone_cannot_run_is_refused(shipped, capsys, change, said):
    libraries = {name: data for name, data in {**good_libraries(), **change}.items() if data}
    assert shipped(libraries=libraries) == 1
    assert said in capsys.readouterr().err


def test_another_certificate_is_refused(shipped, capsys):
    assert shipped(signer=OTHER_CERTIFICATE) == 1
    assert "no installed copy could update" in capsys.readouterr().err
    assert shipped("--any-signer", signer=OTHER_CERTIFICATE) == 0


def test_a_broken_signature_is_refused_whoever_signed(shipped):
    assert shipped("--any-signer", verified=False) == 1


def test_something_that_is_not_an_apk_is_not_called_wrong(tmp_path):
    assert gate.main([str(tmp_path / "missing.apk")]) == 2


def test_each_release_gets_a_higher_code():
    versions = ["9.8.7", "9.9.0", "9.9.10", "9.10.0", "10.0.0"]
    codes = [gate.version_code(version) for version in versions]
    assert codes == sorted(codes)
    assert codes[1] == 90900


def test_the_documented_certificate_is_the_one_checked():
    with open(os.path.join(ROOT, "SECURITY.md"), encoding="utf-8") as handle:
        documented = re.findall(r"\b(?:[0-9A-F]{2}:){31}[0-9A-F]{2}\b", handle.read())
    assert [value.replace(":", "").lower() for value in documented] == [gate.CERTIFICATE]


def test_a_version_that_would_sort_below_an_older_one_is_refused():
    assert gate.version_code("2.12.0") < gate.version_code("2.12.1") < gate.version_code("3.0.0")
    for version in ("2.100.0", "2.12.100"):
        with pytest.raises(ValueError, match="refuse to update"):
            gate.version_code(version)


# as Android describes the page: the state is on the box, the words and the button are inside it
SETTINGS_PAGE = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?><hierarchy rotation="0">
<node class="android.view.View" text="" content-desc="" checkable="false" checked="false" bounds="[0,0][1080,2400]">
<node class="android.view.View" text="" content-desc="" checkable="true" checked="true" bounds="[40,300][200,440]">
<node class="android.widget.TextView" text="mp3" content-desc="" checkable="false" checked="false" bounds="[60,320][180,420]" />
<node class="android.widget.RadioButton" text="" content-desc="" checkable="false" checked="false" bounds="[40,300][200,440]" /></node>
<node class="android.view.View" text="" content-desc="" checkable="true" checked="false" bounds="[220,300][380,440]">
<node class="android.widget.TextView" text="flac" content-desc="" checkable="false" checked="false" bounds="[240,320][360,420]" />
<node class="android.widget.RadioButton" text="" content-desc="" checkable="false" checked="false" bounds="[220,300][380,440]" /></node>
<node class="android.view.View" text="" content-desc="" checkable="true" checked="true" bounds="[0,500][1080,700]">
<node class="android.widget.TextView" text="Lyrics" content-desc="" checkable="false" checked="false" bounds="[40,520][500,600]" /></node>
</node></hierarchy>"""


def test_a_choice_on_screen_is_read_with_its_words_state_and_place():
    choices = [n for n in boot.read_screen(SETTINGS_PAGE) if n.choice]
    assert [(n.label, n.chosen, n.middle) for n in choices] == [
        ("mp3", True, (120, 370)),
        ("flac", False, (300, 370)),
    ]


@pytest.mark.parametrize(
    ("output", "problem"),
    [
        ("Time: 41.5\n\nOK (4 tests)\n", None),
        ("Time: 0\n\nOK (0 tests)\n", "no test ran"),
        ("Tests run: 4,  Failures: 1\n", "the instrumented tests failed"),
        ("INSTRUMENTATION_RESULT: shortMsg=Process crashed.\n", "the instrumented tests failed"),
        ("", "the instrumented tests failed"),
    ],
)
def test_only_tests_that_ran_and_passed_count(output, problem):
    assert boot.tests_problem(output) == problem
