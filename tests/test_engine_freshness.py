"""Tests for the release gate that keeps a stale yt-dlp out of a build."""

from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
)

import check_engine_freshness as gate  # noqa: E402

NOW = dt.datetime(2026, 11, 13, 17, 40, tzinfo=dt.UTC)


def _file(day: str, **extra):
    return {"upload_time_iso_8601": f"{day}T22:00:00.000000Z", **extra}


# pypi's shape for the four releases around v2.7.0, plus what must be ignored
RELEASES = {
    "2026.8.19": [_file("2026-08-19"), _file("2026-08-19")],
    "2026.10.21": [_file("2026-10-21")],
    "2026.10.26": [_file("2026-10-26")],
    "2026.11.9": [_file("2026-11-09")],  # four days old on NOW: inside the cooldown
    "2026.11.10.232021.dev0": [_file("2026-11-10")],  # a nightly
    "2026.11.12rc1": [_file("2026-11-12")],
    "2026.9.1": [_file("2026-09-01", yanked=True)],
    "2026.9.2": [],
}


class TestLockedVersion:
    def test_reads_the_pin_out_of_a_hash_lock(self):
        lock = "requests==2.34.2 \\\n    --hash=sha256:aa\nyt-dlp==2026.8.19 \\\n    --hash=sha256:bb\nyt-dlp-ejs==0.8.0 \\\n"
        assert gate.locked_version(lock) == "2026.8.19"

    def test_no_pin_is_none(self):
        assert gate.locked_version("requests==2.34.2\n") is None

    def test_the_repos_own_lock_has_a_pin(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "requirements-build.txt"), encoding="utf-8") as lock:
            assert gate.locked_version(lock.read())


class TestVerdict:
    def test_the_pin_v2_7_0_shipped_with_is_refused(self):
        """2026.8.19 on the day 2.7.0 was cut, with 2026.10.26 seventeen days old."""
        code, message = gate.verdict("2026.8.19", RELEASES, NOW)
        assert code == 1
        assert "2026.10.26 has been out for 17 days" in message
        assert gate.REFRESH in message

    def test_the_newest_settled_release_passes_and_names_what_is_cooling(self):
        code, message = gate.verdict("2026.10.26", RELEASES, NOW)
        assert code == 0
        assert "2026.11.9" in message and "cooldown" in message

    def test_a_release_still_cooling_is_allowed_too(self):
        assert gate.verdict("2026.11.9", RELEASES, NOW) == (
            0,
            "yt-dlp 2026.11.9 is the newest release",
        )

    def test_versions_compare_as_numbers(self):
        """2026.10.26 is newer than 2026.8.19, which a string compare gets wrong."""
        assert gate.as_tuple("2026.10.26") > gate.as_tuple("2026.8.19")
        assert gate.verdict("2026.10.21", RELEASES, NOW)[0] == 1

    def test_nightlies_prereleases_yanked_and_empty_releases_never_count(self):
        assert set(gate.stable_releases(RELEASES)) == {
            "2026.8.19",
            "2026.10.21",
            "2026.10.26",
            "2026.11.9",
        }

    def test_a_release_becomes_required_the_day_its_cooldown_ends(self):
        day_seven = dt.datetime(2026, 11, 16, 22, 0, tzinfo=dt.UTC)
        assert gate.verdict("2026.10.26", RELEASES, day_seven - dt.timedelta(minutes=1))[0] == 0
        assert gate.verdict("2026.10.26", RELEASES, day_seven)[0] == 1

    def test_an_empty_release_list_cannot_be_judged(self):
        assert gate.verdict("2026.8.19", {}, NOW)[0] == 2


class TestMain:
    def test_a_lock_without_the_pin_exits_two(self, tmp_path, capsys):
        lock = tmp_path / "lock.txt"
        lock.write_text("requests==2.34.2\n", encoding="utf-8")
        assert gate.main(["--lock", str(lock)]) == 2
        assert "no yt-dlp pin" in capsys.readouterr().err

    @pytest.mark.parametrize("error", [OSError("unreachable"), ValueError("not json")])
    def test_an_unreachable_pypi_exits_two_rather_than_passing(self, tmp_path, monkeypatch, error):
        lock = tmp_path / "lock.txt"
        lock.write_text("yt-dlp==2026.8.19\n", encoding="utf-8")

        def fail(*_a, **_k):
            raise error

        monkeypatch.setattr(gate.urllib.request, "urlopen", fail)
        assert gate.main(["--lock", str(lock)]) == 2
