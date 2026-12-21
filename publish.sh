#!/bin/bash
# Publish the generated site/ folder to GitHub Pages for ai-research-atlas-daily.
# The built site (site/index.html, about.html, days/, data/, lib/) becomes the
# root of the gh-pages branch, along with .nojekyll.
#
# Defaults target marlonbarrios/ai-research-atlas-daily → gh-pages and are
# published at https://marlonbarrios.github.io/ai-research-atlas-daily/.
# You can override settings in publish.conf (copied from publish.conf.example)
# or with environment variables:
#   ATLAS_PAGES_REPO    git remote URL (SSH or HTTPS)
#   ATLAS_PAGES_BRANCH  branch that GitHub Pages serves (default: gh-pages)
#   ATLAS_PAGES_URL     public URL shown in logs
#   ATLAS_PAGES_CACHE   sparse local checkout cache
#
# Exit codes: 0 published or already up to date, 2 not configured, 1 failure.
set -uo pipefail
cd "$(dirname "$0")"

# Load publish.conf if present (env vars still win below).
if [ -f publish.conf ]; then
  # shellcheck disable=SC1091
  . ./publish.conf
fi
ENV_REPO="${ATLAS_PAGES_REPO-}"
ENV_BRANCH="${ATLAS_PAGES_BRANCH-}"
ENV_URL="${ATLAS_PAGES_URL-}"
ENV_CACHE="${ATLAS_PAGES_CACHE-}"
[ -n "$ENV_REPO" ] && ATLAS_PAGES_REPO="$ENV_REPO"
[ -n "$ENV_BRANCH" ] && ATLAS_PAGES_BRANCH="$ENV_BRANCH"
[ -n "$ENV_URL" ] && ATLAS_PAGES_URL="$ENV_URL"
[ -n "$ENV_CACHE" ] && ATLAS_PAGES_CACHE="$ENV_CACHE"

REPO_URL="${ATLAS_PAGES_REPO:-git@github.com:marlonbarrios/ai-research-atlas-daily.git}"
BRANCH="${ATLAS_PAGES_BRANCH:-gh-pages}"
PAGES_URL="${ATLAS_PAGES_URL:-https://marlonbarrios.github.io/ai-research-atlas-daily/}"
CACHE="${ATLAS_PAGES_CACHE:-$HOME/Library/Caches/ai-research-atlas-gh-pages}"

if [ -z "$REPO_URL" ] || [ "$REPO_URL" = "none" ]; then
  echo "publish: online publishing is disabled (ATLAS_PAGES_REPO is empty); skipping."
  exit 2
fi
if [ -z "$BRANCH" ]; then
  echo "publish: ATLAS_PAGES_BRANCH must not be empty." >&2
  exit 1
fi

export GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh -o BatchMode=yes -o ConnectTimeout=15}"
export GIT_TERMINAL_PROMPT=0

if [ ! -d "site" ] || [ ! -f "site/index.html" ]; then
  echo "publish: site/index.html not found; run ./refresh.sh or build_graph.py first." >&2
  exit 1
fi

remote_branch_exists() {
  git ls-remote --exit-code --heads "$REPO_URL" "$BRANCH" >/dev/null 2>&1
}

prepare_checkout() {
  if remote_branch_exists; then
    if [ ! -d "$CACHE/.git" ]; then
      rm -rf "$CACHE"
      mkdir -p "$(dirname "$CACHE")" || return 1
      git clone --quiet --depth 1 --branch "$BRANCH" "$REPO_URL" "$CACHE" || return 1
    fi
    git -C "$CACHE" remote set-url origin "$REPO_URL" || return 1
    git -C "$CACHE" fetch --quiet --depth 1 origin "+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH" || return 1
    git -C "$CACHE" checkout --quiet -B "$BRANCH" "origin/$BRANCH" || return 1
  else
    # First publish: start an orphan branch with only the built site.
    rm -rf "$CACHE"
    mkdir -p "$(dirname "$CACHE")" || return 1
    git init --quiet -b "$BRANCH" "$CACHE" || return 1
    git -C "$CACHE" remote add origin "$REPO_URL" || return 1
  fi
  git -C "$CACHE" config user.name "${GIT_AUTHOR_NAME:-Marlon Barrios Solano}"
  git -C "$CACHE" config user.email "${GIT_AUTHOR_EMAIL:-marlon@dance-tech.net}"
}

replace_site() {
  # Wipe the checkout's working tree (never .git), then copy the built site.
  find "$CACHE" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} + || return 1
  cp -R site/. "$CACHE/" || return 1
  : > "$CACHE/.nojekyll"
  git -C "$CACHE" add -A || return 1
}

for attempt in 1 2 3; do
  if ! prepare_checkout; then
    echo "publish: could not prepare checkout of $REPO_URL ($BRANCH)" >&2
    continue
  fi
  if ! replace_site; then
    echo "publish: could not copy site/ into the checkout" >&2
    exit 1
  fi
  if git -C "$CACHE" diff --cached --quiet && [ -n "$(git -C "$CACHE" rev-list -n 1 --all 2>/dev/null)" ]; then
    echo "publish: online site already up to date ($PAGES_URL)"
    exit 0
  fi
  if ! git -C "$CACHE" commit --quiet -m "Publish AI Research Atlas snapshot $(date '+%Y-%m-%d %H:%M')"; then
    echo "publish: commit failed" >&2
    exit 1
  fi
  if git -C "$CACHE" push --quiet origin "$BRANCH"; then
    echo "publish: pushed $(git -C "$CACHE" rev-parse --short HEAD) to $BRANCH; $PAGES_URL updates in ~1 min"
    exit 0
  fi
  echo "publish: push attempt $attempt failed; refreshing remote state" >&2
  sleep 2
done

echo "publish: FAILED after 3 attempts" >&2
exit 1
