#!/usr/bin/env bash
# Deterministic fast-forward landing script for /build slices.
# Rebase onto origin/<main> -> 1x check-fast.sh (emits pre-push receipt) ->
# flock-serialized FF push -> mark QIDs applied & release claim in qbox.py ->
# release warm slot.
set -euo pipefail

COMMON_DIR="$(git rev-parse --path-format=absolute --git-common-dir)"
CANONICAL_REPO="$(dirname "$COMMON_DIR")"
LAND_LOCK="$COMMON_DIR/land-slice.lock"
MAIN_BRANCH="$(python3 -c 'import json,pathlib,sys; p=pathlib.Path(sys.argv[1])/"harness/config.json"; print((json.loads(p.read_text()) if p.is_file() else {}).get("main_branch","main"))' "$CANONICAL_REPO")"

WT=""
SLUG=""
SUMMARY=""
CLAIM_SLUG=""
RELEASE_SLOT=0
QIDS=()

print_usage() {
  echo "usage: scripts/land-slice.sh --worktree <path> --slug <id> --summary <text> [--qid <QID>...] [--claim <slug>] [--release-slot]"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help) print_usage; exit 0 ;;
    --worktree) WT="${2:?}"; shift 2 ;;
    --slug) SLUG="${2:?}"; shift 2 ;;
    --summary) SUMMARY="${2:?}"; shift 2 ;;
    --qid) QIDS+=("${2:?}"); shift 2 ;;
    --claim) CLAIM_SLUG="${2:?}"; shift 2 ;;
    --release-slot) RELEASE_SLOT=1; shift ;;
    *) print_usage >&2; exit 2 ;;
  esac
done

[[ -n "$WT" && -n "$SLUG" && -n "$SUMMARY" ]] || { print_usage >&2; exit 2; }
WT="$(cd "$WT" && pwd -P)"
[[ "$WT" != "$CANONICAL_REPO" ]] || { echo "ERROR: land-slice must run on a feature worktree, not root checkout" >&2; exit 2; }

if [[ -n "$(git -C "$WT" status --porcelain)" ]]; then
  echo "ERROR: worktree $WT has uncommitted changes; commit or discard before landing" >&2
  exit 1
fi

BRANCH="$(git -C "$WT" symbolic-ref --short HEAD 2>/dev/null || true)"
[[ -n "$BRANCH" && "$BRANCH" != "$MAIN_BRANCH" ]] || { echo "ERROR: worktree must be on a feature branch" >&2; exit 2; }

exec 9>"$LAND_LOCK"
flock -x 9

has_origin=0
if git -C "$WT" remote | grep -qx "origin"; then
  has_origin=1
  git -C "$WT" fetch origin "$MAIN_BRANCH"
  git -C "$WT" rebase "origin/$MAIN_BRANCH"
  BASE_REF="origin/$MAIN_BRANCH"
else
  git -C "$WT" rebase "$MAIN_BRANCH"
  BASE_REF="$MAIN_BRANCH"
fi

# Run Tier-1 gate once on rebased clean tip (emits pre-push SHA receipt)
(cd "$WT" && ./scripts/check-fast.sh --base "$BASE_REF")

SHA="$(git -C "$WT" rev-parse HEAD)"

if [[ "$has_origin" -eq 1 ]]; then
  git -C "$WT" push origin "HEAD:refs/heads/$MAIN_BRANCH"
  if [[ -z "$(git -C "$CANONICAL_REPO" status --porcelain)" ]]; then
    git -C "$CANONICAL_REPO" fetch origin "$MAIN_BRANCH" >/dev/null 2>&1 || true
    git -C "$CANONICAL_REPO" merge --ff-only "origin/$MAIN_BRANCH" >/dev/null 2>&1 || true
  fi
else
  # Local-only repo fallback: fast-forward root main directly
  git -C "$CANONICAL_REPO" merge --ff-only "$SHA"
fi

# Mark QIDs applied & release claim via qbox.py
for q in "${QIDS[@]}"; do
  python3 "$CANONICAL_REPO/scripts/qbox.py" applied "$q" || true
done
if [[ -n "$CLAIM_SLUG" ]]; then
  python3 "$CANONICAL_REPO/scripts/qbox.py" release "$CLAIM_SLUG" || true
fi

if [[ "$RELEASE_SLOT" -eq 1 && "$(basename "$WT")" == slot-* ]]; then
  bash "$CANONICAL_REPO/scripts/slot.sh" release "$WT"
fi

echo "LANDED ${SLUG} at ${SHA:0:9} (${SUMMARY})"
