# Spotify Now Playing — Setup Guide

This plugin talks directly to the Spotify Web API, which requires a one-time
OAuth setup. You'll create a (free) Spotify app, authorize it against your
account once, and paste three values into FiestaBoard. Takes about 5 minutes.

## 1. Create a Spotify app

1. Go to the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard)
   and log in with your regular Spotify account (free or premium).
2. Click **Create app** and fill in:
   - **App name / description**: anything, e.g. "FiestaBoard"
   - **Redirect URI**: `http://127.0.0.1:8888/callback`
     (must be exactly this — Spotify requires the loopback IP `127.0.0.1`,
     not `localhost`)
   - **API/SDKs**: check **Web API**
3. Accept the terms and save.
4. On the app's page, open **Settings** and copy the **Client ID** and
   **Client secret** (click "View client secret").

## 2. Get a refresh token

On a machine with a web browser (your laptop, not the board's Pi), run:

```bash
python3 scripts/get_refresh_token.py
```

It will prompt for the client ID and secret, open the Spotify consent page in
your browser, and ask you to approve read access to your currently playing
track (`user-read-currently-playing` — the plugin can't see anything else or
control playback).

After you approve, the script prints the three values you need:

```
  Client ID     (SPOTIFY_CLIENT_ID):     ...
  Client secret (SPOTIFY_CLIENT_SECRET): ...
  Refresh token (SPOTIFY_REFRESH_TOKEN): ...
```

The refresh token is long-lived — you only need to do this once, unless you
revoke the app's access at [spotify.com/account/apps](https://www.spotify.com/account/apps/).

Troubleshooting:

- **"INVALID_CLIENT: Invalid redirect URI"** on the Spotify page — the
  redirect URI in your app settings doesn't exactly match
  `http://127.0.0.1:8888/callback`. Fix it in the dashboard and retry.
- **Port 8888 already in use** — run with `--port 9000` (or any free port)
  and add `http://127.0.0.1:9000/callback` as a redirect URI in the app
  settings first.
- **Headless/SSH session** — run with `--no-browser`, open the printed URL in
  any browser on the *same machine* the script is running on (the callback
  goes to 127.0.0.1).

## 3. Configure the plugin in FiestaBoard

1. In the FiestaBoard web UI, go to **Integrations** and install this plugin
   from its git URL (or pick it from the registry if listed).
2. Open the **Spotify Now Playing** settings and paste the **Client ID**,
   **Client secret**, and **Refresh token**.
3. Optionally adjust the refresh interval (default 30s) and album display.
4. Enable the plugin.

### Alternative: environment variables

Instead of the web UI you can supply the credentials via environment
variables — handy for docker-compose:

```yaml
services:
  fiestaboard:
    environment:
      SPOTIFY_CLIENT_ID: your-client-id
      SPOTIFY_CLIENT_SECRET: your-client-secret
      SPOTIFY_REFRESH_TOKEN: your-refresh-token
```

Values set in the web UI take precedence over environment variables.

## 4. Put it on the board

Add the plugin's variables to any board layout, e.g.:

```
{{spotify.title}}
{{spotify.artist}}
{{spotify.status}}
```

Available variables: `title`, `artist`, `album`, `status`
(`NOW PLAYING` / `PAUSED` / `NOT PLAYING`), `is_playing`, `progress`,
`duration`, `formatted`, `artwork_url`, `track_url`.

The plugin ships demo templates for both flagship (6×22) and Note (3×15)
boards — check the demo section when adding it to a layout.

When nothing is playing (Spotify returns no active session), all track fields
are empty and `status` is `NOT PLAYING`, so you can build layouts that fall
back gracefully.
