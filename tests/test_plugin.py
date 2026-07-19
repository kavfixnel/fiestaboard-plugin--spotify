"""Tests for the Spotify Now Playing plugin."""

from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

from tests.conftest import make_response


@pytest.fixture
def mock_http(monkeypatch, plugin_module, token_response):
    """Patch requests.post/get on the plugin module; defaults to a happy token."""
    post = MagicMock(return_value=token_response)
    get = MagicMock()
    monkeypatch.setattr(plugin_module.requests, "post", post)
    monkeypatch.setattr(plugin_module.requests, "get", get)
    return post, get


class TestValidateConfig:
    def test_valid_config(self, plugin, sample_config):
        assert plugin.validate_config(sample_config) == []

    def test_missing_credentials(self, plugin):
        errors = plugin.validate_config({})
        assert "Spotify client ID is required" in errors
        assert "Spotify client secret is required" in errors
        assert "Spotify refresh token is required" in errors

    def test_env_var_fallback(self, plugin, monkeypatch):
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "env-id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "env-secret")
        monkeypatch.setenv("SPOTIFY_REFRESH_TOKEN", "env-token")
        assert plugin.validate_config({}) == []

    def test_refresh_seconds_too_low(self, plugin, sample_config):
        sample_config["refresh_seconds"] = 5
        assert "Refresh interval must be at least 10 seconds" in plugin.validate_config(
            sample_config
        )

    def test_refresh_seconds_wrong_type(self, plugin, sample_config):
        sample_config["refresh_seconds"] = "fast"
        assert plugin.validate_config(sample_config) != []


class TestFetchData:
    def test_missing_credentials(self, plugin):
        plugin.config = {}
        result = plugin.fetch_data()
        assert result.available is False
        assert "not configured" in result.error

    def test_missing_refresh_token(self, plugin, sample_config):
        sample_config["refresh_token"] = ""
        result = plugin.fetch_data()
        assert result.available is False
        assert "refresh token" in result.error

    def test_track_playing(self, plugin, mock_http, track_payload):
        post, get = mock_http
        get.return_value = make_response(200, track_payload)

        result = plugin.fetch_data()

        assert result.available is True
        assert result.data["title"] == "Bohemian Rhapsody"
        assert result.data["artist"] == "Queen"
        assert result.data["album"] == "A Night at the Opera"
        assert result.data["is_playing"] is True
        assert result.data["status"] == "NOW PLAYING"
        assert result.data["progress"] == "1:23"
        assert result.data["duration"] == "5:54"
        assert result.data["artwork_url"] == "https://i.scdn.co/image/large"
        assert result.data["track_url"] == "https://open.spotify.com/track/abc"
        assert result.data["formatted"] == "Bohemian Rhapsody by Queen"

        # Token exchange used the configured credentials
        assert post.call_args.kwargs["auth"] == ("test-client-id", "test-client-secret")
        assert post.call_args.kwargs["data"]["refresh_token"] == "test-refresh-token"
        # API call carried the bearer token
        assert (
            get.call_args.kwargs["headers"]["Authorization"]
            == "Bearer test-access-token"
        )

    def test_multiple_artists_joined(self, plugin, mock_http, track_payload):
        _, get = mock_http
        track_payload["item"]["artists"].append({"name": "David Bowie"})
        get.return_value = make_response(200, track_payload)

        result = plugin.fetch_data()
        assert result.data["artist"] == "Queen, David Bowie"

    def test_show_album_formatting(self, plugin, mock_http, track_payload, sample_config):
        _, get = mock_http
        sample_config["show_album"] = True
        get.return_value = make_response(200, track_payload)

        result = plugin.fetch_data()
        assert result.data["formatted"] == "Bohemian Rhapsody - Queen"

    def test_paused(self, plugin, mock_http, track_payload):
        _, get = mock_http
        track_payload["is_playing"] = False
        get.return_value = make_response(200, track_payload)

        result = plugin.fetch_data()
        assert result.data["is_playing"] is False
        assert result.data["status"] == "PAUSED"

    def test_episode(self, plugin, mock_http, episode_payload):
        _, get = mock_http
        get.return_value = make_response(200, episode_payload)

        result = plugin.fetch_data()
        assert result.data["title"] == "Episode 42"
        assert result.data["artist"] == "Some Podcast"
        assert result.data["album"] == "Some Network"
        assert result.data["duration"] == "30:00"

    def test_nothing_playing_204(self, plugin, mock_http):
        _, get = mock_http
        get.return_value = make_response(204)

        result = plugin.fetch_data()
        assert result.available is True
        assert result.data["title"] == ""
        assert result.data["is_playing"] is False
        assert result.data["status"] == "NOT PLAYING"

    def test_ad_playing(self, plugin, mock_http):
        _, get = mock_http
        get.return_value = make_response(
            200, {"is_playing": True, "currently_playing_type": "ad", "item": None}
        )

        result = plugin.fetch_data()
        assert result.available is True
        assert result.data["title"] == ""
        assert result.data["status"] == "NOT PLAYING"

    def test_env_var_credentials(self, plugin, mock_http, track_payload, monkeypatch):
        post, get = mock_http
        get.return_value = make_response(200, track_payload)
        plugin.config = {}
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "env-id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "env-secret")
        monkeypatch.setenv("SPOTIFY_REFRESH_TOKEN", "env-token")

        result = plugin.fetch_data()
        assert result.available is True
        assert post.call_args.kwargs["auth"] == ("env-id", "env-secret")

    def test_result_cache(self, plugin, mock_http, track_payload):
        _, get = mock_http
        get.return_value = make_response(200, track_payload)

        first = plugin.fetch_data()
        second = plugin.fetch_data()

        assert get.call_count == 1
        assert second.data == first.data

    def test_result_cache_expiry(self, plugin, mock_http, track_payload):
        _, get = mock_http
        get.return_value = make_response(200, track_payload)

        plugin.fetch_data()
        plugin._cache_time = datetime.now() - timedelta(seconds=60)
        plugin.fetch_data()

        assert get.call_count == 2

    def test_access_token_reused(self, plugin, mock_http, track_payload):
        post, get = mock_http
        get.return_value = make_response(200, track_payload)

        plugin.fetch_data()
        plugin._cache_time = datetime.now() - timedelta(seconds=60)
        plugin.fetch_data()

        assert get.call_count == 2
        assert post.call_count == 1  # token still valid, not re-fetched

    def test_401_refreshes_token_and_retries(
        self, plugin, mock_http, track_payload, token_response
    ):
        post, get = mock_http
        get.side_effect = [make_response(401), make_response(200, track_payload)]

        result = plugin.fetch_data()

        assert result.available is True
        assert result.data["title"] == "Bohemian Rhapsody"
        assert post.call_count == 2
        assert get.call_count == 2

    def test_token_refresh_failure(self, plugin, mock_http):
        post, _ = mock_http
        post.return_value = make_response(
            400, {"error": "invalid_grant", "error_description": "Refresh token revoked"}
        )

        result = plugin.fetch_data()
        assert result.available is False
        assert "Token refresh failed (400)" in result.error
        assert "Refresh token revoked" in result.error

    def test_token_response_missing_access_token(self, plugin, mock_http):
        post, _ = mock_http
        post.return_value = make_response(200, {"expires_in": 3600})

        result = plugin.fetch_data()
        assert result.available is False
        assert "missing access_token" in result.error

    def test_rotated_refresh_token_adopted(self, plugin, mock_http, track_payload):
        post, get = mock_http
        post.return_value = make_response(
            200,
            {
                "access_token": "test-access-token",
                "expires_in": 3600,
                "refresh_token": "rotated-token",
            },
        )
        get.return_value = make_response(200, track_payload)

        plugin.fetch_data()
        assert plugin._rotated_refresh_token == "rotated-token"

        # Force the next token refresh and confirm the rotated token is used
        plugin._cache_time = datetime.now() - timedelta(seconds=60)
        plugin._access_token_expires_at = 0.0
        plugin.fetch_data()
        assert post.call_args.kwargs["data"]["refresh_token"] == "rotated-token"

    def test_rate_limit_with_cache(self, plugin, mock_http, track_payload):
        _, get = mock_http
        get.return_value = make_response(200, track_payload)
        plugin.fetch_data()

        plugin._cache_time = datetime.now() - timedelta(seconds=60)
        get.return_value = make_response(429, headers={"Retry-After": "30"})

        result = plugin.fetch_data()
        assert result.available is True
        assert result.data["title"] == "Bohemian Rhapsody"

    def test_rate_limit_without_cache(self, plugin, mock_http):
        _, get = mock_http
        get.return_value = make_response(429, headers={"Retry-After": "30"})

        result = plugin.fetch_data()
        assert result.available is False
        assert "rate limit" in result.error
        assert "30" in result.error

    def test_api_error_status(self, plugin, mock_http):
        _, get = mock_http
        get.return_value = make_response(500)

        result = plugin.fetch_data()
        assert result.available is False
        assert "Spotify API error: 500" in result.error

    def test_timeout_with_cache(self, plugin, mock_http, track_payload, plugin_module):
        _, get = mock_http
        get.return_value = make_response(200, track_payload)
        plugin.fetch_data()

        plugin._cache_time = datetime.now() - timedelta(seconds=60)
        get.side_effect = plugin_module.requests.exceptions.Timeout()

        result = plugin.fetch_data()
        assert result.available is True
        assert result.data["title"] == "Bohemian Rhapsody"

    def test_timeout_without_cache(self, plugin, mock_http, plugin_module):
        _, get = mock_http
        get.side_effect = plugin_module.requests.exceptions.Timeout()

        result = plugin.fetch_data()
        assert result.available is False
        assert result.error == "Request timed out"

    def test_network_error_without_cache(self, plugin, mock_http, plugin_module):
        _, get = mock_http
        get.side_effect = plugin_module.requests.exceptions.ConnectionError("boom")

        result = plugin.fetch_data()
        assert result.available is False
        assert "Network error" in result.error

    def test_unexpected_error(self, plugin, mock_http):
        _, get = mock_http
        get.return_value = make_response(200, None)  # .json() raises ValueError

        result = plugin.fetch_data()
        assert result.available is False


class TestFormattedDisplay:
    def test_display_lines(self, plugin, mock_http, track_payload):
        _, get = mock_http
        get.return_value = make_response(200, track_payload)

        lines = plugin.get_formatted_display()
        assert len(lines) == 6
        assert lines[0].strip() == "NOW PLAYING"
        assert lines[2].strip() == "Bohemian Rhapsody"
        assert lines[3].strip() == "Queen"
        assert lines[4] == ""

    def test_display_with_album(self, plugin, mock_http, track_payload, sample_config):
        _, get = mock_http
        sample_config["show_album"] = True
        get.return_value = make_response(200, track_payload)

        lines = plugin.get_formatted_display()
        assert lines[4].strip() == "A Night at the Opera"

    def test_display_nothing_playing(self, plugin, mock_http):
        _, get = mock_http
        get.return_value = make_response(204)

        assert plugin.get_formatted_display() is None

    def test_display_fetch_fails(self, plugin):
        plugin.config = {}
        assert plugin.get_formatted_display() is None


class TestMisc:
    def test_plugin_id_matches_manifest(self, plugin, sample_manifest):
        assert plugin.plugin_id == sample_manifest["id"]

    def test_plugin_export(self, plugin_module):
        assert plugin_module.Plugin is plugin_module.SpotifyPlugin

    def test_format_ms(self, plugin_module):
        assert plugin_module._format_ms(None) == ""
        assert plugin_module._format_ms(0) == "0:00"
        assert plugin_module._format_ms(59999) == "0:59"
        assert plugin_module._format_ms(354000) == "5:54"

    def test_cleanup(self, plugin, mock_http, track_payload):
        _, get = mock_http
        get.return_value = make_response(200, track_payload)
        plugin.fetch_data()

        plugin.cleanup()
        assert plugin._cache is None
        assert plugin._cache_time is None
        assert plugin._access_token is None
        assert plugin._rotated_refresh_token is None
