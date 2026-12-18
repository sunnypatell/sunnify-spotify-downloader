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

    def test_the_solver_pin_is_read_apart_from_the_engines(self):
        lock = "yt-dlp==2026.12.6 \\\n    --hash=sha256:aa\nyt-dlp-ejs==0.9.0 \\\n    --hash=sha256:bb\n"
        assert gate.locked_version(lock) == "2026.12.6"
        assert gate.locked_solver(lock) == "0.9.0"
        assert gate.locked_solver("yt-dlp==2026.12.6\n") is None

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


# pypi's requires_dist for a yt-dlp release: the solver sits under two extras
REQUIRES = [
    "brotli; implementation_name == 'cpython' and extra == 'default'",
    'yt-dlp-ejs==0.9.0; extra == "default"',
    'yt-dlp-ejs==0.9.0; extra == "pin"',
]


class TestSolver:
    """yt-dlp refuses a challenge solver of another version, and only downloads
    with cookies run it, so a lock with the engine moved and the solver left
    behind passed everything and shipped that path broken."""

    def test_the_solver_a_release_accepts_is_read_from_its_metadata(self):
        assert gate.accepted_solver(REQUIRES) == "0.9.0"
        assert gate.accepted_solver(["requests<3,>=2.32.2"]) is None
        assert gate.accepted_solver(None) is None

    def test_the_accepted_solver_passes(self):
        code, why = gate.solver_verdict("2026.12.6", "0.9.0", "0.9.0")
        assert code == 0 and "0.9.0" in why

    @pytest.mark.parametrize("solver", ["0.8.0", "0.9.1", "0.10.0", None])
    def test_any_other_solver_is_refused_with_the_pin_that_fixes_it(self, solver):
        code, why = gate.solver_verdict("2026.12.6", solver, "0.9.0")
        assert code == 1
        assert "only accepts 0.9.0" in why
        assert "--upgrade-package yt-dlp-ejs==0.9.0" in why

    def test_a_release_that_names_no_solver_holds_the_lock_to_nothing(self):
        assert gate.solver_verdict("2025.1.1", None, None)[0] == 0

    def test_a_stale_lock_is_told_to_move_both(self):
        """The hint moved yt-dlp alone, which is how the pair came apart."""
        _, why = gate.verdict("2026.8.19", RELEASES, NOW)
        assert "--upgrade-package yt-dlp --upgrade-package yt-dlp-ejs" in why


class TestMain:
    @staticmethod
    def _pypi(monkeypatch, requires=REQUIRES, metadata_error=None):
        """Serve a release list where 2026.12.6 is the newest, and that release's metadata."""

        def fetch(url):
            if url == gate.PYPI_URL:
                return {"releases": {"2026.12.6": [_file("2026-12-06")]}}
            assert url == gate.PYPI_VERSION_URL.format(version="2026.12.6")
            if metadata_error:
                raise metadata_error
            return {"info": {"requires_dist": requires}}

        monkeypatch.setattr(gate, "fetch_json", fetch)

    @staticmethod
    def _lock(tmp_path, solver="yt-dlp-ejs==0.9.0\n"):
        lock = tmp_path / "lock.txt"
        lock.write_text(f"yt-dlp==2026.12.6\n{solver}", encoding="utf-8")
        return str(lock)

    def test_a_current_engine_with_its_solver_passes(self, tmp_path, monkeypatch, capsys):
        self._pypi(monkeypatch)
        assert gate.main(["--lock", self._lock(tmp_path)]) == 0
        assert "yt-dlp-ejs 0.9.0 is the solver yt-dlp 2026.12.6 accepts" in capsys.readouterr().out

    @pytest.mark.parametrize("solver", ["yt-dlp-ejs==0.8.0\n", ""])
    def test_a_current_engine_with_another_solver_is_refused(
        self, tmp_path, monkeypatch, capsys, solver
    ):
        self._pypi(monkeypatch)
        assert gate.main(["--lock", self._lock(tmp_path, solver)]) == 1
        assert "only accepts 0.9.0" in capsys.readouterr().err

    def test_a_release_without_a_solver_passes(self, tmp_path, monkeypatch):
        self._pypi(monkeypatch, requires=None)
        assert gate.main(["--lock", self._lock(tmp_path, "")]) == 0

    @pytest.mark.parametrize("error", [OSError("unreachable"), KeyError("info")])
    def test_unreadable_metadata_exits_two_rather_than_passing(self, tmp_path, monkeypatch, error):
        self._pypi(monkeypatch, metadata_error=error)
        assert gate.main(["--lock", self._lock(tmp_path)]) == 2

    def test_the_repos_own_lock_pins_a_solver(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "requirements-build.txt"), encoding="utf-8") as handle:
            assert gate.locked_solver(handle.read())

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
