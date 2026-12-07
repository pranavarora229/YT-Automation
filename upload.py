#!/usr/bin/env python3
"""Step 4 — upload a Short to YouTube. ALWAYS private; there is no option to change that.

Flip a video to public by hand in YouTube Studio after you've checked it.

Usage:
  python3 upload.py --whoami                  # which channel am I logged into?
  python3 upload.py --file Review/X.mp4 --title "..." \\
      --description "..." --tags "cars,drift,shorts" --hashtags "gt86,toyota,jdm"
  python3 upload.py --reset-auth              # forget the saved login

Login: first run (or after --reset-auth) opens a Google page in your browser.
You pick the channel and click Allow; the token is saved to $YT_TOKEN_FILE.
"""
import argparse
import http.server
import json
import re
import secrets
import sys
import threading
import urllib.parse
import webbrowser
from datetime import datetime
from pathlib import Path

import requests

import config

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly",
          # read-only channel analytics (views, retention, swipe-away); added 2026-12-06
          "https://www.googleapis.com/auth/yt-analytics.readonly"]
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
PRIVACY = "private"  # hard-coded on purpose
CATEGORY_AUTOS = "2"  # "Autos & Vehicles"

TOKEN_FILE = Path(config.get("YT_TOKEN_FILE"))


def load_client():
    raw = json.loads(Path(config.get("YT_CLIENT_FILE")).read_text())
    client = raw.get("installed") or raw.get("web")
    if not client or "client_secret" not in client:
        sys.exit("YT_CLIENT_FILE isn't a Google OAuth client JSON")
    return client


def login(client):
    """Loopback OAuth: open Google in the browser, catch the redirect on 127.0.0.1."""
    state = secrets.token_urlsafe(16)
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            ok = q.get("state", [None])[0] == state and "code" in q
            if ok:
                result["code"] = q["code"][0]
            else:
                result["error"] = q.get("error", ["invalid response"])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            msg = "Connected! You can close this tab." if ok else "Login failed. Close this tab and try again."
            self.wfile.write(f"<h2 style='font-family:sans-serif'>{msg}</h2>".encode())

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://127.0.0.1:{server.server_port}"
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent select_account",
        "state": state,
    })
    print("Opening Google login in your browser…\nIf it doesn't open, paste this link into your browser:\n" + url)
    webbrowser.open(url)
    t = threading.Thread(target=server.handle_request)
    t.start()
    t.join(timeout=300)
    server.server_close()
    if "code" not in result:
        sys.exit(f"Login didn't finish: {result.get('error', 'timed out after 5 minutes')}")

    r = requests.post(TOKEN_URL, data={
        "code": result["code"], "client_id": client["client_id"],
        "client_secret": client["client_secret"], "redirect_uri": redirect,
        "grant_type": "authorization_code"}, timeout=30)
    if not r.ok:
        sys.exit(f"Token exchange failed: {r.text[:300]}")
    token = r.json()
    save_token(token)
    return token["access_token"]


def save_token(token):
    TOKEN_FILE.write_text(json.dumps(token, indent=2))
    TOKEN_FILE.chmod(0o600)


def access_token():
    client = load_client()
    saved = json.loads(TOKEN_FILE.read_text()) if TOKEN_FILE.exists() else {}
    missing = [sc for sc in SCOPES if sc not in saved.get("scope", "").split()]
    if saved.get("refresh_token") and missing:
        print("Saved login is missing a newer permission (" + ", ".join(m.rsplit("/", 1)[-1] for m in missing)
              + ") — starting a fresh login.")
        return login(client)
    if saved.get("refresh_token"):
        r = requests.post(TOKEN_URL, data={
            "client_id": client["client_id"], "client_secret": client["client_secret"],
            "refresh_token": saved["refresh_token"], "grant_type": "refresh_token"}, timeout=30)
        if r.ok:
            save_token({**r.json(), "refresh_token": saved["refresh_token"]})
            return r.json()["access_token"]
        print("Saved login expired or was revoked — starting a fresh login.")
    return login(client)


def whoami(token):
    r = requests.get("https://www.googleapis.com/youtube/v3/channels",
                     params={"part": "snippet", "mine": "true"},
                     headers={"Authorization": f"Bearer {token}"}, timeout=30)
    if r.status_code == 403:
        return None  # old token without the readonly scope
    r.raise_for_status()
    items = r.json().get("items", [])
    return items[0]["snippet"]["title"] if items else "(no channel on this Google account)"


# Hashtags (user, 2026-12-04: "for future vids, add more hashtags").
# YouTube ignores ALL hashtags if a video has more than 60; the first 3 show above the title.
# Aim: 8-15 per video, the specific car/scene first, then broad channel tags.
BASE_HASHTAGS = ["shorts", "cars", "carsofyoutube", "carculture", "automotive", "carlovers",
                 "carcommunity", "fastlanefeed"]
MAX_HASHTAGS = 15


def _clean_tag(t):
    return re.sub(r"[^0-9A-Za-z_]", "", t.lstrip("#"))


def with_hashtags(title, description, extra):
    """Append hashtags to the description: --hashtags first, then base tags, max 15, no dupes."""
    have = {h.lower() for h in re.findall(r"#(\w+)", f"{title} {description}")}
    out = []
    for t in [*extra, *BASE_HASHTAGS]:
        t = _clean_tag(t)
        if t and t.lower() not in have and t.lower() not in {o.lower() for o in out}:
            out.append(t)
    room = MAX_HASHTAGS - len(have)
    out = out[:max(room, 0)]
    if not out:
        return description
    return (description.rstrip() + "\n\n" + " ".join(f"#{t}" for t in out)).strip()


def upload(token, path, title, description, tags, ai_content=False):
    meta = {
        "snippet": {"title": title[:100], "description": description[:5000],
                    "tags": tags, "categoryId": CATEGORY_AUTOS},
        "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False,
                   # YouTube's "altered or synthetic content" label, required for realistic AI video
                   "containsSyntheticMedia": bool(ai_content)},
    }
    size = path.stat().st_size
    start = requests.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"},
                          headers={"Authorization": f"Bearer {token}",
                                   "Content-Type": "application/json; charset=UTF-8",
                                   "X-Upload-Content-Length": str(size),
                                   "X-Upload-Content-Type": "video/mp4"},
                          data=json.dumps(meta), timeout=60)
    if not start.ok:
        sys.exit(f"Couldn't start upload: {start.text[:400]}")
    print(f"Uploading {path.name} ({size / 1e6:.1f} MB)…")
    with open(path, "rb") as f:
        done = requests.put(start.headers["Location"], data=f, timeout=600,
                            headers={"Content-Type": "video/mp4", "Content-Length": str(size)})
    if not done.ok:
        sys.exit(f"Upload failed: {done.text[:400]}")
    return done.json()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file")
    ap.add_argument("--title")
    ap.add_argument("--description", default="")
    ap.add_argument("--tags", default="", help="comma-separated")
    ap.add_argument("--hashtags", default="",
                    help="comma-separated, car/scene specific first (e.g. 'gt86,toyota,jdm,nightdrive'); "
                         "base tags like #shorts #cars are added after, 15 max in total")
    ap.add_argument("--no-hashtags", action="store_true", help="don't add any hashtags to the description")
    ap.add_argument("--ai-content", action="store_true",
                    help="video contains realistic AI-generated shots: sets YouTube's synthetic-content label")
    ap.add_argument("--whoami", action="store_true", help="show the logged-in channel and stop")
    ap.add_argument("--reset-auth", action="store_true", help="forget the saved login")
    args = ap.parse_args()

    if args.reset_auth:
        TOKEN_FILE.unlink(missing_ok=True)
        print("Saved YouTube login cleared. The next run will ask you to log in.")
        return

    token = access_token()
    channel = whoami(token)
    if channel is None:
        print("This saved login is from the old uploader and can't show the channel name.\n"
              "Run: python3 upload.py --reset-auth   then   python3 upload.py --whoami")
        if args.whoami:
            return
        sys.exit("Stopping so nothing goes to the wrong channel.")
    print(f"Logged in as channel: {channel}")
    if args.whoami:
        return

    if not args.file or not args.title:
        sys.exit("Need --file and --title")
    path = Path(args.file).expanduser()
    if not path.exists():
        sys.exit(f"File not found: {path}")
    tags = [t.strip() for t in args.tags.split(",") if t.strip()]
    description = args.description
    if not args.no_hashtags:
        description = with_hashtags(args.title, description,
                                    [t.strip() for t in args.hashtags.split(",") if t.strip()])

    video = upload(token, path, args.title, description, tags, args.ai_content)
    vid = video["id"]
    print(f"\nUploaded as PRIVATE ✅\nStudio: https://studio.youtube.com/video/{vid}/edit\nWatch:  https://youtu.be/{vid}")

    log = Path(config.get("WORK_DIR")) / "uploads.json"
    entries = json.loads(log.read_text()) if log.exists() else []
    entries.append({"id": vid, "file": str(path), "title": args.title, "channel": channel,
                    "privacy": PRIVACY, "ai_content": args.ai_content, "uploaded_at": datetime.now().isoformat(timespec="seconds")})
    log.write_text(json.dumps(entries, indent=2))


if __name__ == "__main__":
    main()
