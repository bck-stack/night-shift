#!/usr/bin/env bash
# Publish the generated status page (docs/status) to the gh-pages branch, served by GitHub Pages.
# Runs hourly from night-shift-status.timer. Uses a repo-scoped deploy key (ssh host alias
# "github-status"); the main branch is protected so this key can only update gh-pages.
set -euo pipefail

REPO_DIR="${NIGHT_SHIFT_REPO_DIR:-$HOME/night-shift}"
PAGES_DIR="${NIGHT_SHIFT_PAGES_DIR:-$HOME/night-shift-pages}"
REMOTE="${NIGHT_SHIFT_PAGES_REMOTE:-git@github-status:bck-stack/night-shift.git}"
SRC="$REPO_DIR/docs/status"

[ -f "$SRC/index.html" ] && [ -f "$SRC/status.json" ] || { echo "[publish-status] no status page yet in $SRC"; exit 0; }

if [ ! -d "$PAGES_DIR/.git" ]; then
  mkdir -p "$PAGES_DIR"
  git -C "$PAGES_DIR" init -q -b gh-pages
  git -C "$PAGES_DIR" remote add origin "$REMOTE"
fi
cd "$PAGES_DIR"
if git fetch -q origin gh-pages 2>/dev/null; then
  git reset -q --hard origin/gh-pages
fi

mkdir -p status
cp "$SRC/index.html" "$SRC/status.json" status/
[ -f index.html ] || printf '<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=status/"><a href="status/">Night Shift status</a>\n' > index.html
touch .nojekyll

git add -A
if git diff --cached --quiet; then
  echo "[publish-status] unchanged"
  exit 0
fi
git -c user.name="bck-stack" -c user.email="253707696+bck-stack@users.noreply.github.com" \
  commit -q -m "Update status page $(date -u +%Y-%m-%dT%H:%MZ)"
git push -q origin gh-pages
echo "[publish-status] published $(date -u +%Y-%m-%dT%H:%MZ)"
