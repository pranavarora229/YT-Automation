#!/bin/zsh
# Pull merged changes from GitHub, then copy the changed code into the live project folder on Drive.
# The git repo lives here (off Google Drive); the pipeline runs from the Drive folder, next to .env, Review/, Work/.
# Pull-only, fast-forward only. Never overwrites a Drive file that was edited there: skips it and logs.
# Log: sync.log next to this script (not tracked).
REPO="${YT_REPO_DIR:-${0:A:h}}"
# The live folder path is kept in live_dir.txt next to this script (not tracked; it holds a personal path).
LIVE="${YT_LIVE_DIR:-$(cat "$REPO/live_dir.txt" 2>/dev/null)}"
BRANCH=main
cd "$REPO" || exit 1
LOG="$REPO/sync.log"
log() { print -r -- "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"; print -r -- "$*"; }

[[ -n "$LIVE" && -d "$LIVE" ]] || { log "SKIP: live folder not found: $LIVE"; exit 0; }
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  log "SKIP: local edits in the repo, not pulling: $(git status --porcelain --untracked-files=no | tr '\n' ' ')"
  exit 0
fi
if ! git fetch --quiet origin 2>>"$LOG"; then
  log "SKIP: fetch failed (offline?)"; exit 0
fi
CUR="$(git branch --show-current)"
if [[ "$CUR" != "$BRANCH" ]]; then
  if git merge-base --is-ancestor HEAD "origin/$BRANCH" 2>/dev/null; then
    git checkout --quiet "$BRANCH" 2>/dev/null || git checkout --quiet -b "$BRANCH" "origin/$BRANCH"
    log "OK: $CUR is merged, switched to $BRANCH"
  else
    log "SKIP: on branch $CUR (not merged into $BRANCH yet)"; exit 0
  fi
fi
OLD="$(git rev-parse HEAD)"
if ! git merge --ff-only --quiet "origin/$BRANCH" 2>>"$LOG"; then
  log "SKIP: cannot fast-forward (local commits differ from GitHub); fix by hand"; exit 0
fi
NEW="$(git rev-parse HEAD)"

# Deploy: every tracked file whose Drive copy differs from the repo.
git ls-files | while IFS= read -r f; do
  case "$f" in .gitignore|README.md|sync.sh) continue;; esac
  dest="$LIVE/$f"
  [[ -f "$dest" ]] && cmp -s "$f" "$dest" && continue
  # Safe to overwrite only if Drive has no copy, or its copy equals what the repo had before this pull.
  if [[ ! -f "$dest" ]] || git show "$OLD:$f" 2>/dev/null | cmp -s - "$dest"; then
    mkdir -p "${dest:h}" && cp "$f" "$dest" && log "copied $f"
  else
    log "CONFLICT: $f was edited in the Drive folder; left it alone (repo version not copied)"
  fi
done
log "OK: at ${NEW:0:7} $(git log -1 --format=%s)"
exit 0
