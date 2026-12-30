#!/usr/bin/env bash
# Fixed warm worktree slot manager (.worktrees/slot-0 .. slot-(N-1)).
# Reuses dependency/build caches across parallel /build sessions without
# unbounded worktree disk explosion, enforcing a free-disk floor and TTL leases.
#
# Usage:
#   scripts/slot.sh acquire <branch|origin/<branch>> [--area <label>] [--provider <claude|codex|omp>] [--ttl <min>]
#   scripts/slot.sh release <slot-path|slot-N> [--force]
#   scripts/slot.sh status
set -euo pipefail

COMMON_DIR="$(git rev-parse --path-format=absolute --git-common-dir)"
CANONICAL_REPO="$(dirname "$COMMON_DIR")"
SLOTS_LOCK="$COMMON_DIR/warm-slots.lock"

read -r SLOT_COUNT MIN_FREE_GIB MAIN_BRANCH < <(python3 - "$CANONICAL_REPO" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1]) / "harness" / "config.json"
cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
print(int(cfg.get("slot_count", 4)), int(cfg.get("min_free_gib", 20)), str(cfg.get("main_branch", "main")))
PY
)
SLOT_COUNT="${SLOT_COUNT_OVERRIDE:-$SLOT_COUNT}"
MIN_FREE_GIB="${SLOT_MIN_FREE_GIB:-$MIN_FREE_GIB}"

free_gib() {
  df -Pk "$CANONICAL_REPO" 2>/dev/null | awk 'NR==2 { printf "%d\n", int($4 / 1048576) }'
}

usage() {
  echo "usage: scripts/slot.sh acquire <branch|origin/<branch>> [--area <label>] [--provider <claude|codex|omp>] [--ttl <min>]" >&2
  echo "       scripts/slot.sh release <slot-path|slot-N> [--force]" >&2
  echo "       scripts/slot.sh status" >&2
  exit 2
}

cmd="${1:-}"
[[ -n "$cmd" ]] || usage
shift

is_slot_busy() {
  local sdir="$1"
  local hb="$sdir/.agent.json"
  [[ -d "$sdir" ]] || return 1
  if [[ -n "$(git -C "$sdir" status --porcelain 2>/dev/null || true)" ]]; then
    return 0
  fi
  [[ -f "$hb" ]] || return 1
  python3 - "$hb" <<'PY'
import json, sys, time
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(1)
exp = float(d.get("expires_epoch") or 0)
sys.exit(0 if exp > time.time() else 1)
PY
}

case "$cmd" in
  status)
    echo "Disk free: $(free_gib) GiB (min floor: ${MIN_FREE_GIB} GiB)"
    for ((i=0; i<SLOT_COUNT; i++)); do
      sdir="$CANONICAL_REPO/.worktrees/slot-$i"
      if [[ ! -d "$sdir" ]]; then
        echo "  slot-$i: UNINITIALIZED"
      elif is_slot_busy "$sdir"; then
        br="$(git -C "$sdir" symbolic-ref --short HEAD 2>/dev/null || echo detached)"
        area="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("area",""))' "$sdir/.agent.json" 2>/dev/null || true)"
        echo "  slot-$i: BUSY branch=$br area=$area"
      else
        echo "  slot-$i: FREE ($sdir)"
      fi
    done
    ;;

  acquire)
    branch="${1:-}"
    [[ -n "$branch" ]] || usage
    shift
    area=""
    provider=""
    ttl=180
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --area) area="${2:?}"; shift 2 ;;
        --provider) provider="${2:?}"; shift 2 ;;
        --ttl) ttl="${2:?}"; shift 2 ;;
        *) usage ;;
      esac
    done

    fg="$(free_gib)"
    if [[ -n "$fg" && "$fg" -lt "$MIN_FREE_GIB" ]]; then
      echo "ERROR: low disk (${fg} GiB free < ${MIN_FREE_GIB} GiB floor). Clean unused worktrees/caches first." >&2
      exit 1
    fi

    exec 9>"$SLOTS_LOCK"
    flock -x 9

    mkdir -p "$CANONICAL_REPO/.worktrees"
    chosen=""
    for ((i=0; i<SLOT_COUNT; i++)); do
      sdir="$CANONICAL_REPO/.worktrees/slot-$i"
      if ! is_slot_busy "$sdir"; then
        chosen="$sdir"
        break
      fi
    done
    if [[ -z "$chosen" ]]; then
      echo "ERROR: all $SLOT_COUNT warm slots are busy (check scripts/slot.sh status)" >&2
      exit 1
    fi

    base_ref="origin/$MAIN_BRANCH"
    git -C "$CANONICAL_REPO" rev-parse --verify "${base_ref}^{commit}" >/dev/null 2>&1 || base_ref="$MAIN_BRANCH"

    if [[ ! -d "$chosen" ]]; then
      git -C "$CANONICAL_REPO" worktree add --detach "$chosen" "$base_ref" >/dev/null
    else
      git -C "$chosen" checkout --detach "$base_ref" >/dev/null 2>&1 || true
    fi

    if [[ "$branch" == origin/* ]]; then
      local_br="${branch#origin/}"
      git -C "$chosen" checkout -B "$local_br" "$branch" >/dev/null
    elif git -C "$chosen" rev-parse --verify "refs/heads/$branch" >/dev/null 2>&1; then
      git -C "$chosen" checkout "$branch" >/dev/null
    else
      git -C "$chosen" checkout -b "$branch" "$base_ref" >/dev/null
    fi

    python3 - "$chosen/.agent.json" "$branch" "$area" "$provider" "$ttl" <<'PY'
import json, os, sys, time
out, br, area, prov, ttl = sys.argv[1:6]
now = int(time.time())
doc = {
    "branch": br,
    "area": area,
    "provider": prov,
    "pid": os.getppid(),
    "acquired_epoch": now,
    "expires_epoch": now + int(ttl) * 60,
}
open(out, "w", encoding="utf-8").write(json.dumps(doc, indent=2) + "\n")
PY
    echo "$chosen"
    ;;

  release)
    target="${1:-}"
    [[ -n "$target" ]] || usage
    shift
    force=0
    [[ "${1:-}" == "--force" ]] && force=1
    if [[ "$target" == slot-* ]]; then
      sdir="$CANONICAL_REPO/.worktrees/$target"
    else
      sdir="$(cd "$target" && pwd -P)"
    fi
    [[ -d "$sdir" ]] || { echo "ERROR: slot not found: $sdir" >&2; exit 1; }
    if [[ "$force" -eq 0 && -n "$(git -C "$sdir" status --porcelain)" ]]; then
      echo "ERROR: slot $sdir has uncommitted changes (commit/park or pass --force)" >&2
      exit 1
    fi
    rm -f "$sdir/.agent.json"
    base_ref="origin/$MAIN_BRANCH"
    git -C "$CANONICAL_REPO" rev-parse --verify "${base_ref}^{commit}" >/dev/null 2>&1 || base_ref="$MAIN_BRANCH"
    git -C "$sdir" checkout --detach "$base_ref" >/dev/null 2>&1 || true
    echo "Released $sdir"
    ;;

  *)
    usage
    ;;
esac
