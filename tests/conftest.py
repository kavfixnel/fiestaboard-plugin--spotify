"""Shared fixtures for the Spotify plugin tests.

When the FiestaBoard core is not importable (i.e. this repo is checked out
standalone), a minimal stub of ``src.plugins.base`` is installed so the
plugin module can be imported and tested with plain pytest. Inside the
FiestaBoard tree the real base classes win.
"""

import importlib.util
import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _install_plugin_base_stub() -> None:
    try:
        import src.plugins.base  # noqa: F401
        return
    except ImportError:
        pass

    from dataclasses import dataclass
    from typing import Any, Dict, List, Optional

    base = types.ModuleType("src.plugins.base")

    @dataclass
    class PluginResult:
        available: bool
        data: Optional[Dict[str, Any]] = None
        error: Optional[str] = None
        formatted_lines: Optional[List[str]] = None

    class PluginBase:
        def __init__(self, manifest: Dict[str, Any]):
            self.manifest = manifest
            self._config: Dict[str, Any] = {}

        @property
        def config(self) -> Dict[str, Any]:
            return self._config

        @config.setter
        def config(self, value: Dict[str, Any]) -> None:
            self._config = value

        @property
        def enabled(self) -> bool:
            return bool(self._config.get("enabled", False))

        def validate_config(self, config: Dict[str, Any]) -> List[str]:
            return []

        def cleanup(self) -> None:
            pass

    base.PluginBase = PluginBase
    base.PluginResult = PluginResult

    src_pkg = types.ModuleType("src")
    src_pkg.__path__ = []
    plugins_pkg = types.ModuleType("src.plugins")
    plugins_pkg.__path__ = []
    src_pkg.plugins = plugins_pkg
    plugins_pkg.base = base
    sys.modules.setdefault("src", src_pkg)
    sys.modules.setdefault("src.plugins", plugins_pkg)
    sys.modules["src.plugins.base"] = base


_install_plugin_base_stub()


@pytest.fixture(scope="session")
def plugin_module():
    """Import the plugin package root regardless of the directory name."""
    spec = importlib.util.spec_from_file_location(
        "spotify_plugin", REPO_ROOT / "__init__.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["spotify_plugin"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def sample_manifest():
    return json.loads((REPO_ROOT / "manifest.json").read_text())


@pytest.fixture
def sample_config():
    return {
        "client_id": "test-client-id",
        "client_secret": "test-client-secret",
        "refresh_token": "test-refresh-token",
        "refresh_seconds": 30,
        "show_album": False,
        "enabled": True,
    }


@pytest.fixture
def plugin(plugin_module, sample_manifest, sample_config):
    instance = plugin_module.SpotifyPlugin(sample_manifest)
    instance.config = sample_config
    return instance


def make_response(status_code=200, json_data=None, headers=None):
    """Build a mock requests.Response."""
    response = MagicMock()
    response.status_code = status_code
    response.headers = headers or {}
    if json_data is None:
        response.json.side_effect = ValueError("no JSON body")
    else:
        response.json.return_value = json_data
    return response


@pytest.fixture
def token_response():
    return make_response(200, {"access_token": "test-access-token", "expires_in": 3600})


@pytest.fixture
def track_payload():
    return {
        "is_playing": True,
        "progress_ms": 83000,
        "currently_playing_type": "track",
        "item": {
            "name": "Bohemian Rhapsody",
            "duration_ms": 354000,
            "artists": [{"name": "Queen"}],
            "album": {
                "name": "A Night at the Opera",
                "images": [
                    {"url": "https://i.scdn.co/image/large"},
                    {"url": "https://i.scdn.co/image/small"},
                ],
            },
            "external_urls": {"spotify": "https://open.spotify.com/track/abc"},
        },
    }


@pytest.fixture
def episode_payload():
    return {
        "is_playing": True,
        "progress_ms": 61000,
        "currently_playing_type": "episode",
        "item": {
            "name": "Episode 42",
            "duration_ms": 1800000,
            "images": [{"url": "https://i.scdn.co/image/episode"}],
            "show": {"name": "Some Podcast", "publisher": "Some Network"},
            "external_urls": {"spotify": "https://open.spotify.com/episode/xyz"},
        },
    }
