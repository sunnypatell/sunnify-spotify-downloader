"""Spotify and YouTube answered on the device itself, so the rest of the engine runs for real."""

import http.server
import threading

import spotifydown_api as api
import sunnify_engine as engine

COVER = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108020000009077"
    "53de0000000c4944415478da63606060000000040001f61738550000000049454e44ae426082"  # pragma: allowlist secret
)


class Upstream(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body, kind = (COVER, "image/png") if self.path == "/cover" else (tone, "audio/webm")  # noqa: F821
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(body)

    do_HEAD = do_GET  # noqa: N815

    def log_message(self, *_):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
threading.Thread(target=server.serve_forever, daemon=True).start()
HERE = f"http://127.0.0.1:{server.server_port}"


class Spotify:
    def get_playlist_metadata(self, *_, **__):
        return api.PlaylistInfo("Sunnify self test", "Nobody", "", f"{HERE}/cover", 2)

    def iter_playlist_tracks(self, *_, skip_ids=(), on_total=None, **__):
        missing = [n for n in (1, 2) if f"track{n}" not in skip_ids]
        on_total(len(missing))
        for n in missing:
            yield api.TrackInfo(
                f"track{n}", f"Tone {n}", "Sunnify", "Self test", "2026-01-02", f"{HERE}/cover",
                2000, None, {}, n,
            )  # fmt: skip


engine.MusicScraper.ensure_spotifydown_api = lambda *_: Spotify()
engine.MusicScraper._select_youtube_match = lambda *_, **__: f"{HERE}/tone.webm"
