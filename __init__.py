"""Spotify Now Playing plugin for FiestaBoard.

Displays the track (or podcast episode) currently playing on the user's
Spotify account via the Spotify Web API. Requires a one-time OAuth setup
to obtain a refresh token — see docs/SETUP.md and scripts/get_refresh_token.py.
"""

import logging
import os
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

import requests

from src.plugins.base import PluginBase, PluginResult

logger = logging.getLogger(__name__)

TOKEN_URL = "https://accounts.spotify.com/api/token"
CURRENTLY_PLAYING_URL = "https://api.spotify.com/v1/me/player/currently-playing"

STATUS_PLAYING = "NOW PLAYING"
STATUS_PAUSED = "PAUSED"
STATUS_IDLE = "NOT PLAYING"

# Refresh the access token slightly before Spotify's stated expiry.
TOKEN_EXPIRY_MARGIN_SECONDS = 60


class SpotifyAuthError(Exception):
    """Raised when the Spotify token refresh fails."""


def _format_ms(ms: Optional[int]) -> str:
    """Format a millisecond duration as m:ss (empty string if unknown)."""
    if ms is None:
        return ""
    seconds = int(ms) // 1000
    return f"{seconds // 60}:{seconds % 60:02d}"


class SpotifyPlugin(PluginBase):
    """Spotify Now Playing plugin.

    Exchanges a long-lived OAuth refresh token for short-lived access
    tokens and polls the currently-playing endpoint.
    """

    def __init__(self, manifest: Dict[str, Any]):
        """Initialize the Spotify plugin."""
        super().__init__(manifest)
        self._cache: Optional[Dict[str, Any]] = None
        self._cache_time: Optional[datetime] = None
        self._access_token: Optional[str] = None
        self._access_token_expires_at: float = 0.0
        # Spotify occasionally rotates refresh tokens; keep the newest in
        # memory so we don't keep presenting a superseded one.
        self._rotated_refresh_token: Optional[str] = None

    @property
    def plugin_id(self) -> str:
        return "spotify"

    def validate_config(self, config: Dict[str, Any]) -> List[str]:
        """Validate Spotify configuration."""
        errors = []

        for key, env_var, label in (
            ("client_id", "SPOTIFY_CLIENT_ID", "Spotify client ID"),
            ("client_secret", "SPOTIFY_CLIENT_SECRET", "Spotify client secret"),
            ("refresh_token", "SPOTIFY_REFRESH_TOKEN", "Spotify refresh token"),
        ):
            value = (config.get(key) or "").strip() or os.getenv(env_var, "").strip()
            if not value:
                errors.append(f"{label} is required")

        refresh_seconds = config.get("refresh_seconds", 30)
        if not isinstance(refresh_seconds, int) or refresh_seconds < 10:
            errors.append("Refresh interval must be at least 10 seconds")

        return errors

    def _get_credential(self, key: str, env_var: str) -> str:
        """Get a credential from config, falling back to the environment."""
        return (self.config.get(key) or "").strip() or os.getenv(env_var, "").strip()

    def _get_access_token(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        force: bool = False,
    ) -> str:
        """Return a valid access token, refreshing it if needed."""
        if (
            not force
            and self._access_token
            and time.time() < self._access_token_expires_at
        ):
            return self._access_token

        response = requests.post(
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": self._rotated_refresh_token or refresh_token,
            },
            auth=(client_id, client_secret),
            timeout=10,
        )

        if response.status_code != 200:
            detail = ""
            try:
                body = response.json()
                detail = body.get("error_description") or body.get("error") or ""
            except ValueError:
                pass
            raise SpotifyAuthError(
                f"Token refresh failed ({response.status_code}): "
                f"{detail or 'check client ID, client secret, and refresh token'}"
            )

        payload = response.json()
        access_token = payload.get("access_token")
        if not access_token:
            raise SpotifyAuthError("Token refresh response missing access_token")

        self._access_token = access_token
        expires_in = int(payload.get("expires_in", 3600))
        self._access_token_expires_at = (
            time.time() + expires_in - TOKEN_EXPIRY_MARGIN_SECONDS
        )

        new_refresh_token = payload.get("refresh_token")
        if new_refresh_token and new_refresh_token != refresh_token:
            self._rotated_refresh_token = new_refresh_token
            logger.info(
                "Spotify issued a rotated refresh token; using it in memory. "
                "Update the stored refresh_token setting when convenient."
            )

        return access_token

    def _request_currently_playing(
        self, client_id: str, client_secret: str, refresh_token: str
    ) -> requests.Response:
        """Call the currently-playing endpoint, re-authing once on 401."""
        token = self._get_access_token(client_id, client_secret, refresh_token)
        response = requests.get(
            CURRENTLY_PLAYING_URL,
            params={"additional_types": "episode"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        if response.status_code == 401:
            logger.debug("Access token rejected; forcing a token refresh")
            token = self._get_access_token(
                client_id, client_secret, refresh_token, force=True
            )
            response = requests.get(
                CURRENTLY_PLAYING_URL,
                params={"additional_types": "episode"},
                headers={"Authorization": f"Bearer {token}"},
                timeout=10,
            )
        return response

    def fetch_data(self) -> PluginResult:
        """Fetch the currently playing track from Spotify."""
        client_id = self._get_credential("client_id", "SPOTIFY_CLIENT_ID")
        client_secret = self._get_credential("client_secret", "SPOTIFY_CLIENT_SECRET")
        refresh_token = self._get_credential("refresh_token", "SPOTIFY_REFRESH_TOKEN")

        if not client_id or not client_secret:
            return PluginResult(
                available=False,
                error="Spotify client ID/secret not configured",
            )
        if not refresh_token:
            return PluginResult(
                available=False,
                error=(
                    "Spotify refresh token not configured "
                    "(run scripts/get_refresh_token.py — see docs/SETUP.md)"
                ),
            )

        # Check cache
        refresh_seconds = self.config.get("refresh_seconds", 30)
        if self._cache and self._cache_time:
            cache_age = (datetime.now() - self._cache_time).total_seconds()
            if cache_age < refresh_seconds:
                logger.debug("Using cached data (age: %.0fs)", cache_age)
                return PluginResult(available=True, data=self._cache)

        try:
            response = self._request_currently_playing(
                client_id, client_secret, refresh_token
            )

            # 204 means no active playback session
            if response.status_code == 204:
                return self._store(self._empty_data())

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After", "?")
                logger.warning("Spotify rate limit hit (Retry-After: %ss)", retry_after)
                if self._cache:
                    return PluginResult(available=True, data=self._cache)
                return PluginResult(
                    available=False,
                    error=f"Spotify rate limit exceeded (retry after {retry_after}s)",
                )

            if response.status_code != 200:
                return PluginResult(
                    available=False,
                    error=f"Spotify API error: {response.status_code}",
                )

            return self._store(self._parse_playing(response.json()))

        except SpotifyAuthError as e:
            logger.warning("Spotify auth failure: %s", e)
            return PluginResult(available=False, error=str(e))
        except requests.exceptions.Timeout:
            logger.warning("Spotify API request timed out")
            if self._cache:
                return PluginResult(available=True, data=self._cache)
            return PluginResult(available=False, error="Request timed out")
        except requests.exceptions.RequestException as e:
            logger.exception("Error fetching Spotify data")
            if self._cache:
                return PluginResult(available=True, data=self._cache)
            return PluginResult(available=False, error=f"Network error: {str(e)}")
        except Exception as e:
            logger.exception("Unexpected error fetching Spotify data")
            if self._cache:
                return PluginResult(available=True, data=self._cache)
            return PluginResult(available=False, error=str(e))

    def _parse_playing(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Build the template data dict from a 200 currently-playing payload."""
        item = payload.get("item")
        playing_type = payload.get("currently_playing_type", "track")

        # Ads and "unknown" content have no meaningful item to show
        if not item or playing_type in ("ad", "unknown"):
            return self._empty_data()

        is_playing = bool(payload.get("is_playing"))
        title = item.get("name", "Unknown")

        if playing_type == "episode":
            show = item.get("show") or {}
            artist = show.get("name", "")
            album = show.get("publisher", "")
            images = item.get("images") or show.get("images") or []
        else:
            artist = ", ".join(
                a.get("name", "") for a in item.get("artists", []) if a.get("name")
            )
            album_obj = item.get("album") or {}
            album = album_obj.get("name", "")
            images = album_obj.get("images") or []

        # First image is the largest in Spotify responses
        artwork_url = images[0].get("url", "") if images else ""
        track_url = (item.get("external_urls") or {}).get("spotify", "")

        show_album = self.config.get("show_album", False)
        if show_album and album:
            formatted = f"{title} - {artist}"
        elif artist:
            formatted = f"{title} by {artist}"
        else:
            formatted = title

        return {
            "title": title,
            "artist": artist,
            "album": album,
            "is_playing": is_playing,
            "artwork_url": artwork_url,
            "track_url": track_url,
            "progress": _format_ms(payload.get("progress_ms")),
            "duration": _format_ms(item.get("duration_ms")),
            "formatted": formatted,
            "status": STATUS_PLAYING if is_playing else STATUS_PAUSED,
        }

    def _store(self, data: Dict[str, Any]) -> PluginResult:
        """Cache the parsed data and wrap it in a successful result."""
        self._cache = data
        self._cache_time = datetime.now()
        return PluginResult(available=True, data=data)

    def _empty_data(self, status: str = STATUS_IDLE) -> Dict[str, Any]:
        """Return empty data structure when nothing is playing."""
        return {
            "title": "",
            "artist": "",
            "album": "",
            "is_playing": False,
            "artwork_url": "",
            "track_url": "",
            "progress": "",
            "duration": "",
            "formatted": "",
            "status": status,
        }

    def get_formatted_display(self) -> Optional[List[str]]:
        """Return default formatted display for the board."""
        if not self._cache:
            result = self.fetch_data()
            if not result.available:
                return None

        data = self._cache
        if not data or not data.get("title"):
            return None

        lines = [
            data.get("status", STATUS_PLAYING).center(22),
            "",
            data.get("title", "")[:22].center(22),
            data.get("artist", "")[:22].center(22),
        ]

        album = data.get("album", "")
        if self.config.get("show_album", False) and album:
            lines.append(album[:22].center(22))
        else:
            lines.append("")

        while len(lines) < 6:
            lines.append("")

        return lines[:6]

    def cleanup(self) -> None:
        """Cleanup when plugin is disabled."""
        self._cache = None
        self._cache_time = None
        self._access_token = None
        self._access_token_expires_at = 0.0
        self._rotated_refresh_token = None
        logger.info("Plugin %s cleanup", self.plugin_id)


# Export the plugin class
Plugin = SpotifyPlugin
