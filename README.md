# FiestaBoard plugin: Spotify Now Playing

Display the track currently playing on your Spotify account on a
[FiestaBoard](https://github.com/Fiestaboard/FiestaBoard)-driven split-flap
display, straight from the Spotify Web API — no scrobbling middleman.

```
     NOW PLAYING
  Bohemian Rhapsody
        Queen
 A Night at the Opera
     1:23 / 5:54
```

## Features

- Currently playing **track or podcast episode** (title, artist/show, album,
  artwork URL, link)
- **Playing / paused / not playing** status, plus progress and duration
- Direct Spotify Web API OAuth — includes a one-time helper script to get a
  refresh token; tokens are refreshed automatically at runtime
- Credentials via the web UI or `SPOTIFY_*` environment variables
- Graceful degradation: cached data is served through timeouts, network
  blips, and rate limits

## Setup

See **[docs/SETUP.md](docs/SETUP.md)** for the full walkthrough. In short:

1. Create a Spotify app at
   [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard)
   with redirect URI `http://127.0.0.1:8888/callback`.
2. Run `python3 scripts/get_refresh_token.py` and approve access.
3. Install the plugin in FiestaBoard (Integrations → install from git URL)
   and paste the client ID, client secret, and refresh token.

## Template variables

| Variable | Description | Example |
|---|---|---|
| `{{spotify.title}}` | Track/episode title | `Bohemian Rhapsody` |
| `{{spotify.artist}}` | Artist(s), comma separated (show name for podcasts) | `Queen` |
| `{{spotify.album}}` | Album (publisher for podcasts) | `A Night at the Opera` |
| `{{spotify.status}}` | `NOW PLAYING` / `PAUSED` / `NOT PLAYING` | `NOW PLAYING` |
| `{{spotify.is_playing}}` | Boolean playback flag | `true` |
| `{{spotify.progress}}` | Position in track (m:ss) | `1:23` |
| `{{spotify.duration}}` | Track length (m:ss) | `5:54` |
| `{{spotify.formatted}}` | Pre-formatted one-liner | `Bohemian Rhapsody by Queen` |
| `{{spotify.artwork_url}}` | Album artwork URL | `https://i.scdn.co/image/…` |
| `{{spotify.track_url}}` | Link on open.spotify.com | `https://open.spotify.com/…` |

## Configuration

| Setting | Required | Default | Description |
|---|---|---|---|
| `client_id` | yes | — | Spotify app client ID |
| `client_secret` | yes | — | Spotify app client secret |
| `refresh_token` | yes | — | OAuth refresh token from the helper script |
| `refresh_seconds` | no | 30 | Poll interval (min 10) |
| `show_album` | no | false | Include album in `formatted` output |

Environment variable fallbacks: `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`,
`SPOTIFY_REFRESH_TOKEN`.

## How it works

The plugin exchanges the long-lived refresh token for a short-lived access
token (cached in memory, renewed ~60s before expiry) and polls
`GET /v1/me/player/currently-playing?additional_types=episode`. HTTP `204`
means no active session (`status: NOT PLAYING`); `401` triggers one forced
token refresh and retry; `429` and network errors fall back to the last
cached result when available. Only the `user-read-currently-playing` scope is
requested — the plugin cannot control playback or read anything else.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install pytest pytest-cov requests
.venv/bin/pytest tests/ -v --cov=. --cov-report=term-missing
```

Tests run standalone: `tests/conftest.py` stubs the FiestaBoard core's
`src.plugins.base` when it isn't importable, so the same suite works both in
this repo and inside a FiestaBoard checkout.

## License

MIT — see [LICENSE](LICENSE).
