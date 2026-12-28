"""Use the phone app on an emulator the way a person does, and refuse a broken one.

What ships is not what the tests run: a release has its code shrunk and is signed
on another machine. So this installs the finished APK, opens it, shares something
to it, changes a setting and reads its About page, which only knows the versions
of FFmpeg and QuickJS when those start on the phone.

    python scripts/check_android_boot.py Sunnify-Android.apk

--update-from OLD.apk starts with an older release and installs the new one over
it, the way users update: that has to work and has to keep their settings.
--tests APP.apk TESTS.apk runs the instrumented tests first.

Standard library plus adb and aapt2 (through ANDROID_HOME), on the one attached
device or on $ANDROID_SERIAL. The app is removed at the end, so a device that
already has Sunnify is refused.

Exit codes: 0 the app works, 1 it does not, 2 could not tell.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from check_android_apk import build_tool

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = "com.sunnypatel.sunnify"
SCREEN = "/data/local/tmp/sunnify-screen.xml"
ABOUT = ("FFmpeg", "QuickJS", "Python", "yt-dlp")
NOT_A_LINK = "check-android-boot"
# the app's own words by name, so a reworded button does not fail this
TEXT: dict[str, str] = {}


class Broken(Exception):
    """Something a user would run into."""


@dataclass
class Node:
    label: str
    choice: bool
    chosen: bool
    box: tuple[int, int, int, int]

    @property
    def middle(self) -> tuple[int, int]:
        left, top, right, bottom = self.box
        return (left + right) // 2, (top + bottom) // 2


def read_screen(xml: str) -> list[Node]:
    """Everything on screen that has words, with the words of what it contains."""
    found = []
    for element in ET.fromstring(xml).iter("node"):
        parts = list(element.iter("node"))
        words = [part.get("text") or part.get("content-desc") for part in parts]
        own = element.get("text") or element.get("content-desc")
        label = own or " ".join(word for word in words if word)
        if label:
            found.append(
                Node(
                    label=label,
                    # compose puts the button itself, without words or state, inside what is tapped
                    choice=element.get("checkable") == "true"
                    and any(part.get("class", "").endswith(".RadioButton") for part in parts),
                    chosen=element.get("checked") == "true",
                    box=tuple(int(n) for n in re.findall(r"-?\d+", element.get("bounds", ""))),
                )
            )
    # the innermost first: a page's own label is every word on it
    return sorted(found, key=lambda node: len(node.label))


def tests_problem(output: str) -> str | None:
    """Why `am instrument` output is no pass. It exits 0 whatever happens."""
    passed = re.search(r"^OK \((\d+) tests?\)", output, re.MULTILINE)
    if passed and int(passed.group(1)):
        return None
    return "no test ran" if passed else "the instrumented tests failed"


def adb(*args: str, timeout: int = 180) -> str:
    done = subprocess.run(["adb", *args], capture_output=True, text=True, timeout=timeout)
    if done.returncode:
        raise Broken(f"adb {args[0]} failed: {(done.stderr or done.stdout).strip()[-600:]}")
    return done.stdout


def shell(command: str, timeout: int = 180) -> str:
    return adb("shell", command, timeout=timeout)


def screen() -> list[Node]:
    # a dump is refused while something moves, so the callers ask again
    try:
        xml = shell(f"rm -f {SCREEN}; uiautomator dump {SCREEN} >/dev/null && cat {SCREEN}", 60)
        return read_screen(xml)
    except (Broken, ET.ParseError):
        return []


def wait_for(wanted: str, seconds: int = 60, scroll: bool = False) -> Node:
    """The smallest thing on screen that says `wanted`, looking further down if asked to."""
    until = time.monotonic() + seconds
    seen: list[Node] = []
    while time.monotonic() < until:
        seen = screen() or seen
        for node in seen:
            if wanted in node.label:
                return node
        if any(TEXT["fatal_title"] in node.label for node in seen):
            break
        if scroll and seen:
            middle = max(node.box[2] for node in seen) // 2
            bottom = max(node.box[3] for node in seen)
            shell(f"input swipe {middle} {bottom * 3 // 4} {middle} {bottom // 3} 400")
        time.sleep(1)
    raise Broken(f"never showed {wanted!r}. On screen: {seen[-1].label if seen else 'nothing'}")


def tap(node: Node) -> None:
    shell("input tap {} {}".format(*node.middle))


def words(apk: Path) -> dict[str, str]:
    """The app's own words by name, as this APK has them: an older release may say it differently."""
    dump = subprocess.run(
        [build_tool("aapt2"), "dump", "resources", str(apk)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return dict(re.findall(r'string/(\w+)\n +\(\) "(.*)"', dump))


def install(apk: Path) -> None:
    TEXT.update(words(apk))
    adb("install", "-r", "-g", str(apk), timeout=300)


def open_app() -> None:
    began = time.monotonic()
    shell(f"am start -W -n {PACKAGE}/.MainActivity")
    wait_for(TEXT["idle_title"], 120)
    print(f"  ready {time.monotonic() - began:.0f} s after the tap")


def open_settings() -> None:
    tap(wait_for(TEXT["settings"]))
    wait_for(TEXT["back"])


def change_a_setting() -> str:
    """Picks the first choice that is not in use, and says which one that was."""
    open_settings()
    for _ in range(10):
        if choice := next((n for n in screen() if n.choice and not n.chosen), None):
            break
        time.sleep(1)
    else:
        raise Broken("the settings page offers nothing to choose")
    tap(choice)
    expect_chosen(choice.label)
    return choice.label


def expect_chosen(label: str) -> None:
    until = time.monotonic() + 30
    while time.monotonic() < until:
        if any(n.choice and n.chosen and n.label == label for n in screen()):
            return
        time.sleep(1)
    raise Broken(f"the setting {label!r} was not kept")


def run_tests(app: Path, tests: Path) -> None:
    for apk in (app, tests):
        install(apk)
    try:
        listed = shell("pm list instrumentation")
        runner = re.search(rf"instrumentation:({re.escape(PACKAGE)}\S+)", listed)
        if not runner:
            raise Broken(f"the tests did not install: {listed}")
        output = shell(f"am instrument -w {runner.group(1)}", timeout=900)
        print(output.strip())
        if problem := tests_problem(output):
            raise Broken(problem)
    finally:
        for package in re.findall(
            rf"package:({re.escape(PACKAGE)}\.\S+)", shell("pm list packages")
        ):
            adb("uninstall", package)


def check_update(old: Path, new: Path) -> None:
    print(f"update from {old.name}")
    install(old)
    open_app()
    setting = change_a_setting()
    install(new)
    open_app()
    open_settings()
    expect_chosen(setting)
    print(f"  updated in place, {setting!r} is still chosen")
    adb("uninstall", PACKAGE)


def check_first_use(apk: Path, version: str) -> None:
    print("first install")
    install(apk)
    open_app()
    process = shell(f"pidof {PACKAGE}").strip()

    shell(
        f"am start -W -a android.intent.action.SEND -t text/plain "
        f"-n {PACKAGE}/.MainActivity --es android.intent.extra.TEXT {NOT_A_LINK}"
    )
    print(f"  shared text is read: {wait_for(NOT_A_LINK).label!r}")

    open_settings()
    wait_for(f"{TEXT['app_name']} {version}", 120, scroll=True)
    about = wait_for(ABOUT[0], 60, scroll=True).label
    if missing := [name for name in ABOUT if name not in about]:
        raise Broken(f"{', '.join(missing)} did not start on the phone, About says {about!r}")
    print("  about: " + ", ".join([version, *about.splitlines()]))

    if shell(f"pidof {PACKAGE} || true").strip() != process:
        raise Broken("the app was restarted while it was being used")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("apk", type=Path)
    parser.add_argument("--update-from", type=Path, metavar="OLD.apk")
    parser.add_argument("--tests", type=Path, nargs=2, metavar=("APP.apk", "TESTS.apk"))
    args = parser.parse_args(argv)
    version = (ROOT / "version.txt").read_text(encoding="utf-8").strip()
    try:
        adb("wait-for-device")
        if re.search(rf"^package:{re.escape(PACKAGE)}$", shell("pm list packages"), re.MULTILINE):
            print("Sunnify is installed here, and this check would remove it", file=sys.stderr)
            return 2
        # a slow emulator's own notices would cover the app
        shell("settings put global hide_error_dialogs 1; input keyevent KEYCODE_WAKEUP")
        shell("wm dismiss-keyguard; logcat -b all -c || true")
    except (Broken, OSError, subprocess.TimeoutExpired) as exc:
        print(f"no device to try the app on: {exc}", file=sys.stderr)
        return 2
    try:
        if args.tests:
            run_tests(*args.tests)
        if args.update_from:
            check_update(args.update_from, args.apk)
        check_first_use(args.apk, version)
        if crashes := [
            line for line in shell("logcat -d -b crash").splitlines() if PACKAGE in line
        ]:
            raise Broken("it crashed: " + " / ".join(crashes[:5]))
    except (Broken, OSError, subprocess.SubprocessError) as exc:
        print(shell("logcat -d -t 300 '*:W'"), file=sys.stderr)
        print(f"{args.apk.name} is broken: {exc}", file=sys.stderr)
        return 1
    finally:
        # tidying up must not hide what went wrong
        subprocess.run(["adb", "uninstall", PACKAGE], capture_output=True)
        subprocess.run(
            ["adb", "shell", "settings delete global hide_error_dialogs"], capture_output=True
        )
    print(f"{args.apk.name} {version} works")
    return 0


if __name__ == "__main__":
    sys.exit(main())
