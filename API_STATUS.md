# External API Status

Sunnify v2.11.0 uses Spotify's embed page endpoints to fetch playlist, album, and
track metadata without requiring developer credentials. YouTube (via `yt-dlp`) is
used for audio downloads, with up to 4 tracks fetched in parallel.

## Current API Architecture

### Primary: Spotify Embed Page API

| Endpoint | Purpose | Notes |
| --- | --- | --- |
| `/embed/playlist/{id}` | Playlist metadata + up to 100 tracks | Extracts `__NEXT_DATA__` JSON blob |
| `/embed/album/{id}` | Album metadata + up to 100 tracks | Same JSON blob |
| `/embed/track/{id}` | Single track metadata | Used for individual track downloads |
| `/oembed?url=...` | Quick playlist validation | Fast existence check |

### Fallback: spclient API (for large playlists and albums)

For playlists with >100 tracks, Sunnify uses an anonymous access token extracted
from embed pages to query `spclient.wg.spotify.com/playlist/v2/playlist/{id}`
for the complete track URI list, then fetches individual track metadata via
embed pages. Albums with >100 tracks work the same way, with their list from
`spclient.wg.spotify.com/metadata/4/album/{hex id}`. When spclient stays
unavailable after three attempts, Sunnify keeps the 100 tracks the embed page
lists and says that the rest are missing.

### Audio Downloads: YouTube via yt-dlp

All audio is sourced from YouTube using `yt-dlp`'s `ytsearch5:` extractor, which
returns five results per search. A result is accepted only when its title, artist,
and length fit the Spotify track. The searches run in this order and stop at the
first accepted result:

1. `{title} {artists} audio`
2. The same without anything in brackets, when the title has brackets
3. `{title} {artists}`, because the word `audio` can push a little-played upload
   out of the results

### Lyrics (opt-in): LRCLIB

With **Embed lyrics** on (`--lyrics` on the CLI), each new file's title and lead
artist are looked up on [LRCLIB](https://lrclib.net/docs), which is open and
needs no key.

| Endpoint | Purpose | Notes |
| --- | --- | --- |
| `lrclib.net/api/search?track_name=...&artist_name=...` | Plain lyrics for one song | Only the title and lead artist are sent |

The client follows LRCLIB's published rules: it names itself in `User-Agent`
(`Sunnify vX.Y.Z (<repo url>)`), sends one request at a time with a 250 ms gap,
and waits out `Retry-After` on a 429 or 503, giving up on that song's lyrics
rather than stalling a download when the wait would pass 10 seconds. A real
13-track album runs at about 45 lookups a minute, half of the allowance LRCLIB
gives an identified client. Records that carry synced timing in their plain
text are cleaned before anything is written.

## Deprecated Endpoints (No Longer Used)

The following endpoints are **no longer functional** and have been removed:

- `api.spotifydown.com` - All mirrors are dead (403/blocked)
- `spotimate.io/api` - No longer responding
- `open.spotify.com/get_access_token` - Returns 403 for anonymous requests
- `api.spotify.com/v1/playlists/{id}` - Requires OAuth (anonymous blocked)

The `SPOTIFYDOWN_BASE_URLS` environment variable is no longer used.

## Running Diagnostics

`sunnify doctor` is the short version of this check, built into the CLI. From a
source checkout, verify all endpoints from your network:

```bash
# macOS/Linux
python3 scripts/check_api_status.py

# Windows PowerShell
python .\scripts\check_api_status.py
```

Example output:

```
============================================================
API STATUS SUMMARY
============================================================

spotify_embed_api: ✓ OK
  URL: https://open.spotify.com/embed/playlist/37i9dQZF1DXcBWIGoYBM5M
  Notes: Playlist 'Today's Top Hits' by Spotify. Sample tracks: ...

playlist_client: ✓ OK
  URL: PlaylistClient for 37i9dQZF1DXcBWIGoYBM5M
  Notes: Playlist 'Today's Top Hits' by Spotify. Sample tracks: ...

oembed_validation: ✓ OK
  URL: https://open.spotify.com/oembed?url=...
  Notes: Playlist validation successful

large_playlist_fallback: ✓ OK
  URL: spclient + individual embeds for 37i9dQZF1DX5Ejj0EkURtP
  Notes: Retrieved all 150 tracks (expected 150)

track_album_scrape: ✓ OK
  URL: https://open.spotify.com/track/{id}
  Notes: Album resolved from og:description: Whenever You Need Somebody

youtube_search: ✓ OK
  URL: ytsearch1:Never Gonna Give You Up Rick Astley
  Notes: 'Never Gonna Give You Up Rick Astley' finds ...

youtube_match_selector: ✓ OK
  URL: ytsearch5:Never Gonna Give You Up Rick Astley audio
  Notes: Track 'Never Gonna Give You Up' matched by real selector -> ...

youtube_real_download: ✓ OK
  URL: https://www.youtube.com/watch?v=dQw4w9WgXcQ
  Notes: probe.mp3, 5114348 bytes

youtube_retry_clients: ✓ OK
  URL: android,ios,ios_producer,tv,web_safari
  Notes: all 5 retry clients still shipped by yt-dlp, and they serve audio (format 140)

youtube_cookie_solver: ✓ OK
  URL: yt-dlp-ejs
  Notes: yt-dlp-ejs 0.9.0 matches the 0.9.0 yt-dlp expects

spotify_unavailable_detection: ✓ OK
  URL: https://open.spotify.com/embed/track/0000000000000000000000
  Notes: Error page raises ContentUnavailableError; healthy content unaffected

lrclib_lyrics: ✓ OK
  URL: https://lrclib.net/api/search
  Notes: found 1927 characters of plain lyrics for the probe song

============================================================
```

All entries should report `OK` before using the downloader. On a server the two that
fetch from YouTube can fail with nothing wrong in the app, because YouTube refuses
many server addresses; the notes give its reason. The weekly run asks from five
servers for main and five for the latest release, and only fails when none of the
five got through.

## Troubleshooting

- **Embed page fails**: Check if `open.spotify.com` is accessible from your network
- **Large playlist incomplete**: The spclient fallback requires a valid access token from embed pages
- **YouTube search fails**: Update Sunnify, or run `pip install -U -r req.txt` from source, and ensure YouTube is reachable
- **Link rejected**: Use a playlist, album, or track link (`https://open.spotify.com/album/{id}`) or its URI (`spotify:album:{id}`). Artist links are not supported
