#!/usr/bin/env python3
"""Step 2 — pull a music bed + engine SFX from Freesound (CC0 only) into a local library.

Freesound replaces Pixabay here: Pixabay has no public audio API. Only CC0
("no rights reserved") sounds are fetched, so no attribution is ever needed.
Anything already in the library is skipped, so every run brings in NEW sounds.

Usage:
  python3 freesound_fetch.py                  # 3 music beds + 3 engine SFX
  python3 freesound_fetch.py --music 5 --sfx 2
  python3 freesound_fetch.py --music-query "drift phonk"

Output: $WORK_DIR/audio/
  music/<id>.mp3, sfx/<id>.mp3
  library.json   metadata for every sound (name, tags, duration, source url, used_in),
                 plus a "rejected" list of ids never to download again
"""
import argparse
import json
import random
import re
import sys
from pathlib import Path

import requests

import config

API = "https://freesound.org/apiv2/search/text/"
FIELDS = "id,name,tags,duration,avg_rating,num_ratings,num_downloads,previews,url,username,license"

# Mood tags from the spec's sound brief (ambient heavy sub-bass)
MUSIC_QUERIES = ["phonk", "dark trap", "trap instrumental", "future garage",
                 "bass beat", "drift phonk", "808 beat", "dark hip hop beat"]
# Aggressive only — quiet interior/idle recordings sounded weak in review
SFX_QUERIES = ["v8 rev", "supercar exhaust", "exhaust rev", "race car fly by",
               "turbo blow off", "engine revving", "sports car acceleration", "car launch"]

KINDS = {
    # duration ranges: music must cover the full 16s bed.
    # `need`: the name/tags must contain one of these, so a search for "engine
    # rumble" can't return an ambient drone that happens to be tagged "drive".
    # `sort`: popular SFX are the cleanest recordings; music ranks well by rating.
    "music": {"queries": MUSIC_QUERIES, "duration": "[16 TO 300]", "sort": "rating_desc",
              "need": re.compile(r"(beat|instrumental|music|trap|phonk|drill|hip-?hop|808|garage|loop)", re.I)},
    "sfx": {"queries": SFX_QUERIES, "duration": "[3 TO 40]", "sort": "downloads_desc",
            "need": re.compile(r"\b(cars?|vehicle|automobile|exhaust|v8|v10|v12|supercar|sports-car|race-?car|racing)\b", re.I)},
}
SKIP_WORDS = re.compile(r"\b(vocal|vocals|voice|speech|talk|spoken|singing|rap|lyrics|"
                        r"commentat\w*|announcer|crowd|inside|interior|idle|idling|start|starting|laser|synth|sci-?fi|game|cartoon|"
                        r"brakes?|screech\w*|skid\w*)\b", re.I)


def search(query, kind, page):
    r = requests.get(API, timeout=30, params={
        "query": query,
        "filter": f'license:"Creative Commons 0" duration:{KINDS[kind]["duration"]} avg_rating:[3.5 TO *]',
        "sort": KINDS[kind]["sort"], "page_size": 40, "page": page,
        "fields": FIELDS, "token": config.get("FREESOUND_API_KEY"),
    })
    if r.status_code == 404:  # past the last page
        return []
    if r.status_code != 200:
        sys.exit(f"Freesound API error {r.status_code}: {r.text[:200]}")
    return r.json()["results"]


def download(url, dest):
    tmp = dest.with_suffix(".part")
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(tmp, "wb") as out:
            for chunk in r.iter_content(1 << 16):
                out.write(chunk)
    tmp.rename(dest)


def fetch(kind, count, queries, library, out_dir):
    """Download `count` sounds of `kind` that aren't in the library yet."""
    # `rejected`: ids thrown out after listening, so they never come back
    have = {s["id"] for s in library["sounds"]} | set(library.get("rejected", []))
    got = []
    queries = list(queries)
    random.shuffle(queries)  # rotate moods so the library stays varied
    per_query = -(-count // len(queries))  # spread picks across searches
    for q in queries:
        from_q = 0
        for page in (1, 2, 3):
            results = search(q, kind, page)
            if not results or from_q >= per_query:
                break
            for s in results:
                if len(got) >= count:
                    return got
                if from_q >= per_query:
                    break
                text = f"{s['name']} {' '.join(s['tags'])}"
                if s["id"] in have or SKIP_WORDS.search(text) or not KINDS[kind]["need"].search(text):
                    continue
                dest = out_dir / f"{s['id']}.mp3"
                print(f"  [{kind}] {s['id']}  {s['duration']:5.1f}s  ★{s['avg_rating']:.1f}  "
                      f"{s['name'][:55]}  (query: {q})")
                download(s["previews"]["preview-hq-mp3"], dest)
                have.add(s["id"])
                entry = {
                    "id": s["id"], "kind": kind, "file": str(dest.relative_to(out_dir.parent)),
                    "name": s["name"], "tags": s["tags"], "duration": s["duration"],
                    "rating": s["avg_rating"], "query": q, "license": s["license"],
                    "source_url": s["url"], "creator": s["username"], "used_in": [],
                }
                library["sounds"].append(entry)
                got.append(entry)
                from_q += 1
    return got


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--music", type=int, default=3, help="music beds to add (default 3)")
    ap.add_argument("--sfx", type=int, default=3, help="engine SFX to add (default 3)")
    ap.add_argument("--music-query", help="use this one search instead of the mood list")
    ap.add_argument("--sfx-query", help="use this one search instead of the engine list")
    args = ap.parse_args()

    root = Path(config.get("WORK_DIR")) / "audio"
    lib_path = root / "library.json"
    library = json.loads(lib_path.read_text()) if lib_path.exists() else {"sounds": []}

    for kind, count, override in (("music", args.music, args.music_query),
                                  ("sfx", args.sfx, args.sfx_query)):
        if count <= 0:
            continue
        out_dir = root / kind
        out_dir.mkdir(parents=True, exist_ok=True)
        got = fetch(kind, count, [override] if override else KINDS[kind]["queries"], library, out_dir)
        lib_path.write_text(json.dumps(library, indent=2))
        if len(got) < count:
            print(f"  only found {len(got)} new {kind} — try a different --{kind}-query")

    unused = {k: sum(1 for s in library["sounds"] if s["kind"] == k and not s["used_in"])
              for k in KINDS}
    print(f"\nLibrary: {root}\nUnused and ready: {unused['music']} music, {unused['sfx']} sfx")


if __name__ == "__main__":
    main()
