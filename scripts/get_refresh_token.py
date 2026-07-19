#!/usr/bin/env python3
"""One-time helper to obtain a Spotify refresh token for the FiestaBoard Spotify plugin.

Runs the OAuth authorization-code flow: opens the Spotify consent page in
your browser, catches the redirect on a local HTTP server, and exchanges
the authorization code for a refresh token you paste into the plugin config.

Prerequisite: a Spotify app (developer.spotify.com/dashboard) with the
redirect URI http://127.0.0.1:8888/callback added to its settings
(adjust the port to match --port if you change it).

Usage:
    python3 scripts/get_refresh_token.py
    python3 scripts/get_refresh_token.py --client-id abc123 --port 9000

Uses only the Python standard library.
"""

import argparse
import base64
import getpass
import json
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
SCOPE = "user-read-currently-playing"

SUCCESS_PAGE = b"""<!doctype html>
<html><body style="font-family: sans-serif; text-align: center; margin-top: 4em;">
<h1>&#9989; Authorization received</h1>
<p>You can close this tab and return to your terminal.</p>
</body></html>"""

ERROR_PAGE = b"""<!doctype html>
<html><body style="font-family: sans-serif; text-align: center; margin-top: 4em;">
<h1>&#10060; Authorization failed</h1>
<p>Return to your terminal for details.</p>
</body></html>"""


def wait_for_callback(port: int) -> dict:
    """Serve http://127.0.0.1:<port>/callback until Spotify redirects back."""
    result = {}

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            query = urllib.parse.parse_qs(parsed.query)
            result["code"] = query.get("code", [None])[0]
            result["state"] = query.get("state", [None])[0]
            result["error"] = query.get("error", [None])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(ERROR_PAGE if result["error"] else SUCCESS_PAGE)

        def log_message(self, format, *args):
            pass

    try:
        server = HTTPServer(("127.0.0.1", port), CallbackHandler)
    except OSError as e:
        sys.exit(
            f"Could not listen on 127.0.0.1:{port} ({e}). "
            f"Is another process using the port? Try --port with a different number "
            f"(remember to update the redirect URI in your Spotify app settings)."
        )

    with server:
        while "code" not in result and result.get("error") is None:
            server.handle_request()
    return result


def exchange_code(client_id: str, client_secret: str, code: str, redirect_uri: str) -> dict:
    """Exchange the authorization code for tokens at the Spotify token endpoint."""
    body = urllib.parse.urlencode(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        }
    ).encode()
    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    request = urllib.request.Request(
        TOKEN_URL,
        data=body,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        try:
            detail = json.load(e)
        except (ValueError, TypeError):
            detail = {}
        error = detail.get("error", "")
        description = detail.get("error_description", "")
        hints = {
            "invalid_client": "Check your client ID and client secret.",
            "invalid_grant": (
                "The code was rejected — usually the redirect URI here does not "
                "exactly match the one in your Spotify app settings. Add "
                f"{redirect_uri} on the app's settings page and try again."
            ),
        }
        sys.exit(
            f"Token exchange failed ({e.code} {error}): {description}\n"
            f"{hints.get(error, '')}".strip()
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Obtain a Spotify refresh token for the FiestaBoard Spotify plugin.",
        epilog="Full walkthrough: docs/SETUP.md",
    )
    parser.add_argument("--client-id", help="Spotify app client ID (prompted if omitted)")
    parser.add_argument(
        "--client-secret", help="Spotify app client secret (prompted if omitted)"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8888,
        help="Local callback port; must match the redirect URI in your Spotify "
        "app settings (default: 8888)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Don't open a browser automatically; just print the URL",
    )
    args = parser.parse_args()

    client_id = args.client_id or input("Spotify client ID: ").strip()
    client_secret = args.client_secret or getpass.getpass("Spotify client secret: ").strip()
    if not client_id or not client_secret:
        sys.exit("Both a client ID and a client secret are required.")

    redirect_uri = f"http://127.0.0.1:{args.port}/callback"
    state = secrets.token_urlsafe(16)
    auth_url = AUTH_URL + "?" + urllib.parse.urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "scope": SCOPE,
            "state": state,
        }
    )

    print(f"\nListening on {redirect_uri}")
    print("Opening the Spotify consent page. If your browser doesn't open, visit:\n")
    print(f"  {auth_url}\n")
    if not args.no_browser:
        webbrowser.open(auth_url)

    result = wait_for_callback(args.port)

    if result.get("error"):
        if result["error"] == "access_denied":
            sys.exit("You declined the authorization request. Run the script again to retry.")
        sys.exit(f"Spotify returned an error: {result['error']}")
    if result.get("state") != state:
        sys.exit("State mismatch in the callback — possible tampering. Run the script again.")

    tokens = exchange_code(client_id, client_secret, result["code"], redirect_uri)
    refresh_token = tokens.get("refresh_token")
    if not refresh_token:
        sys.exit(f"Spotify did not return a refresh token. Response keys: {sorted(tokens)}")

    print("Success! Enter these values in the FiestaBoard web UI")
    print("(Integrations -> Spotify Now Playing), or set them as env vars:\n")
    print(f"  Client ID     (SPOTIFY_CLIENT_ID):     {client_id}")
    print(f"  Client secret (SPOTIFY_CLIENT_SECRET): {client_secret}")
    print(f"  Refresh token (SPOTIFY_REFRESH_TOKEN): {refresh_token}\n")
    print("Keep the client secret and refresh token private — together they")
    print("grant read access to your Spotify playback state.")


if __name__ == "__main__":
    main()
