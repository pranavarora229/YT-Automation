#!/bin/zsh
# Pull merged changes from GitHub into this folder. Pull-only, fast-forward only.
# Skips (and logs) if tracked files have local edits or the branches have diverged.
# Run at the start of the 8 AM task, or from launchd. Log: Work/sync.log
cd "${0:A:h}" || exit 1
LOG="Work/sync.log"
mkdir -p Work
log() { print -r -- "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"; print -r -- "$*"; }

[[ -d .git ]] || { log "SKIP: not a git repo"; exit 0; }
BRANCH=main
if [[ "$(git branch --show-current)" != "$BRANCH" ]]; then
  log "SKIP: on branch $(git branch --show-current), not $BRANCH"
  exit 0
fi
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  log "SKIP: local edits to tracked files, not pulling: $(git status --porcelain --untracked-files=no | tr '\n' ' ')"
  exit 0
fi
if ! git fetch --quiet origin "$BRANCH" 2>>"$LOG"; then
  log "SKIP: fetch failed (offline?)"
  exit 0
fi
if [[ "$(git rev-parse HEAD)" == "$(git rev-parse "origin/$BRANCH")" ]]; then
  log "OK: already up to date"
  exit 0
fi
if git merge --ff-only --quiet "origin/$BRANCH" 2>>"$LOG"; then
  log "OK: updated to $(git rev-parse --short HEAD) $(git log -1 --format=%s)"
else
  log "SKIP: cannot fast-forward (local commits differ from GitHub); fix by hand"
fi
exit 0
