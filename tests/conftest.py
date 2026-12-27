"""Shared fixtures for Sunnify tests."""

from __future__ import annotations

# Force the offscreen Qt platform BEFORE any test imports PyQt6. Tests that
# construct QApplication / QDialog without this hit the cocoa qFatal path on
# headless CI and the macOS pytest run alike; conftest.py is collected before
# the test modules so this env var is set in time.
# Hard-assign (not setdefault) because the developer's environment may have
# QT_QPA_PLATFORM exported for a different reason; tests need offscreen
# regardless.
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"
# offscreen on Windows reads fonts only from QT_QPA_FONTDIR and finds none without it,
# so every text measurement there was nonsense; point it at the system's fonts
_windows_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
if os.name == "nt" and os.path.isdir(_windows_fonts):
    os.environ.setdefault("QT_QPA_FONTDIR", _windows_fonts)

# Every per-user location (settings, logs, the default music folder) resolves
# under a throwaway home for the whole session, set before the app is imported.
# A test that forgets to stub one must never touch the developer's real files.
import atexit  # noqa: E402
import shutil  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402

_TEST_HOME = tempfile.mkdtemp(prefix="sunnify-tests-home-")
atexit.register(shutil.rmtree, _TEST_HOME, ignore_errors=True)
os.environ.update(
    HOME=_TEST_HOME,
    USERPROFILE=_TEST_HOME,
    APPDATA=os.path.join(_TEST_HOME, "AppData", "Roaming"),
    LOCALAPPDATA=os.path.join(_TEST_HOME, "AppData", "Local"),
    XDG_CONFIG_HOME=os.path.join(_TEST_HOME, ".config"),
    XDG_STATE_HOME=os.path.join(_TEST_HOME, ".local", "state"),
)

import pytest  # noqa: F401, E402


# Module-scoped QApplication so every Qt test in the session reuses one
# instance. PyQt6 + macOS gets unhappy if QApplication is constructed
# multiple times in the same process, and the cocoa platform's
# QWidgetPrivate constructor will qFatal on what looks like a half-shutdown
# Qt state. Providing a single managed instance side-steps that whole
# class of pytest-Qt interaction bugs.
@pytest.fixture(scope="session")
def qapp():
    from PyQt6.QtWidgets import QApplication

    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    yield instance
    # Don't quit() on teardown - Python is about to exit anyway and quitting
    # mid-test cleanup can race with widget destruction.


@pytest.fixture(autouse=True)
def nothing_left_on_screen():
    """Hide the windows a test leaves behind. A later test's processEvents() still painted
    them, and Qt crashes when the garbage collector frees a window that is being painted."""
    yield
    widgets = sys.modules.get("PyQt6.QtWidgets")
    if widgets and widgets.QApplication.instance():
        for window in widgets.QApplication.topLevelWidgets():
            window.hide()


@pytest.fixture
def hostile_palette(qapp):
    """Switch to an OS theme that is unmissable wherever text or a control takes its colour
    from it. Call the fixture to switch; the real palette is put back afterwards."""
    from PyQt6.QtGui import QColor, QPalette

    original = qapp.palette()
    loud = QPalette(original)
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
        QPalette.ColorRole.Base,
        QPalette.ColorRole.Button,
        QPalette.ColorRole.Highlight,
        QPalette.ColorRole.HighlightedText,
        QPalette.ColorRole.PlaceholderText,
    ):
        loud.setColor(role, QColor("#ff00ff"))

    def switch() -> None:
        qapp.setPalette(loud)
        qapp.processEvents()

    yield switch
    qapp.setPalette(original)
    qapp.processEvents()


# Sample Spotify embed page HTML with __NEXT_DATA__
SAMPLE_EMBED_HTML = """
<!DOCTYPE html>
<html>
<head><title>Spotify Embed</title></head>
<body>
<script id="__NEXT_DATA__" type="application/json">
{
  "props": {
    "pageProps": {
      "state": {
        "data": {
          "entity": {
            "name": "Test Playlist",
            "title": "Test Playlist",
            "subtitle": "Test User",
            "description": "A test playlist",
            "coverArt": {
              "sources": [
                {"url": "https://example.com/cover-small.jpg", "width": 64},
                {"url": "https://example.com/cover-large.jpg", "width": 300}
              ]
            },
            "trackList": [
              {
                "uri": "spotify:track:abc123",
                "title": "Test Song 1",
                "subtitle": "Artist 1",
                "duration": 180000,
                "audioPreview": {"url": "https://preview.example.com/1.mp3"},
                "album": {"name": "Test Album"}
              },
              {
                "uri": "spotify:track:def456",
                "title": "Test Song 2",
                "subtitle": "Artist 2",
                "duration": 200000,
                "audioPreview": {"url": "https://preview.example.com/2.mp3"},
                "album": {"name": "Test Album 2"}
              }
            ]
          }
        },
        "settings": {
          "session": {
            "accessToken": "test_token_12345",
            "accessTokenExpirationTimestampMs": 9999999999999
          }
        }
      }
    }
  }
}
</script>
</body>
</html>
"""

# Sample track embed HTML
SAMPLE_TRACK_EMBED_HTML = """
<!DOCTYPE html>
<html>
<head><title>Spotify Track</title></head>
<body>
<script id="__NEXT_DATA__" type="application/json">
{
  "props": {
    "pageProps": {
      "state": {
        "data": {
          "entity": {
            "name": "Individual Track",
            "title": "Individual Track",
            "subtitle": "Solo Artist",
            "duration": 210000,
            "artists": [{"name": "Solo Artist"}],
            "visualIdentity": {
              "image": [
                {"url": "https://example.com/track-cover.jpg", "maxWidth": 300}
              ]
            },
            "releaseDate": {"isoString": "2024-01-15T00:00:00Z"},
            "audioPreview": {"url": "https://preview.example.com/track.mp3"}
          }
        },
        "settings": {
          "session": {
            "accessToken": "test_token_track",
            "accessTokenExpirationTimestampMs": 9999999999999
          }
        }
      }
    }
  }
}
</script>
</body>
</html>
"""

# Alternative structure: no "state" wrapper (Spotify A/B test variant)
SAMPLE_EMBED_HTML_NO_STATE = """
<!DOCTYPE html>
<html>
<head><title>Spotify Embed</title></head>
<body>
<script id="__NEXT_DATA__" type="application/json">
{
  "props": {
    "pageProps": {
      "data": {
        "entity": {
          "name": "Test Playlist",
          "subtitle": "Test User",
          "trackList": [
            {
              "uri": "spotify:track:abc123",
              "title": "Test Song 1",
              "subtitle": "Artist 1",
              "duration": 180000
            }
          ]
        }
      },
      "settings": {
        "session": {
          "accessToken": "token_no_state",
          "accessTokenExpirationTimestampMs": 9999999999999
        }
      }
    }
  }
}
</script>
</body>
</html>
"""

# Alternative structure: entity directly under pageProps (flat)
SAMPLE_EMBED_HTML_FLAT = """
<!DOCTYPE html>
<html>
<head><title>Spotify Embed</title></head>
<body>
<script id="__NEXT_DATA__" type="application/json">
{
  "props": {
    "pageProps": {
      "entity": {
        "name": "Flat Playlist",
        "subtitle": "Flat User",
        "trackList": [
          {
            "uri": "spotify:track:flat001",
            "title": "Flat Song",
            "subtitle": "Flat Artist",
            "duration": 200000
          }
        ]
      },
      "session": {
        "accessToken": "token_flat",
        "accessTokenExpirationTimestampMs": 9999999999999
      }
    }
  }
}
</script>
</body>
</html>
"""

# Sample spclient response for large playlists
SAMPLE_SPCLIENT_RESPONSE = {
    "length": 150,
    "contents": {
        "items": [
            {"uri": "spotify:track:abc123"},
            {"uri": "spotify:track:def456"},
            {"uri": "spotify:track:ghi789"},
            {"uri": "spotify:track:jkl012"},
        ]
    },
}

# Sample track metadata dict
SAMPLE_TRACK_META = {
    "title": "Test Song",
    "artists": "Test Artist",
    "album": "Test Album",
    "releaseDate": "2024-01-01",
    "cover": "https://example.com/cover.jpg",
    "file": "/tmp/test.mp3",
}


@pytest.fixture
def sample_embed_html():
    """Return sample Spotify embed HTML."""
    return SAMPLE_EMBED_HTML


@pytest.fixture
def sample_track_embed_html():
    """Return sample Spotify track embed HTML."""
    return SAMPLE_TRACK_EMBED_HTML


@pytest.fixture
def sample_spclient_response():
    """Return sample spclient API response."""
    return SAMPLE_SPCLIENT_RESPONSE


@pytest.fixture
def sample_track_meta():
    """Return sample track metadata dict."""
    return dict(SAMPLE_TRACK_META)


@pytest.fixture
def sample_embed_html_no_state():
    """Return sample embed HTML without 'state' wrapper."""
    return SAMPLE_EMBED_HTML_NO_STATE


@pytest.fixture
def sample_embed_html_flat():
    """Return sample embed HTML with flat entity structure."""
    return SAMPLE_EMBED_HTML_FLAT


@pytest.fixture
def mock_session(mocker):
    """Create a mock requests session."""
    return mocker.MagicMock()
