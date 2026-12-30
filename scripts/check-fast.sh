#!/usr/bin/env bash
# Portable Tier-1 fast verification gate driven by harness/config.json.
# - Takes a <10s non-code fast path when only docs/harness files changed.
# - On code changes, runs diff-audit.py --strict + every command in tier1_commands.
# - Emits a clean-HEAD SHA receipt verified by .githooks/pre-push.
#
# Usage: ./scripts/check-fast.sh [--base <ref>] [--force-code]
set -euo pipefail

BASE="origin/main"
FORCE_CODE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --base) BASE="${2:?}"; shift 2 ;;
    --force-code) FORCE_CODE=1; shift ;;
    -h|--help)
      echo "usage: ./scripts/check-fast.sh [--base <ref>] [--force-code]"
      exit 0
      ;;
    *) echo "ERROR: unknown argument: $1" >&2; exit 2 ;;
  esac
done

ROOT="$(git rev-parse --show-toplevel)"
COMMON_DIR="$(git rev-parse --path-format=absolute --git-common-dir)"
cd "$ROOT"

# Fall back gracefully when remote origin/main doesn't exist yet (e.g. brand-new repo)
if ! git rev-parse --verify "${BASE}^{commit}" >/dev/null 2>&1; then
  if git rev-parse --verify "HEAD~1^{commit}" >/dev/null 2>&1; then
    BASE="HEAD~1"
  else
    BASE="HEAD"
  fi
fi

HEAD_SHA="$(git rev-parse HEAD 2>/dev/null || echo "")"
DIRTY="false"
if [[ -n "$(git status --porcelain)" ]]; then
  DIRTY="true"
fi

# Determine mode (code vs non-code) from harness/config.json
MODE="$(python3 - "$ROOT" "$BASE" "$FORCE_CODE" <<'PY'
import json, pathlib, re, subprocess, sys
root, base, force = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3] == "1"
if force:
    print("code")
    raise SystemExit(0)
cfg = json.loads((root / "harness" / "config.json").read_text(encoding="utf-8"))
code_re = re.compile(str(cfg.get("code_file_regex") or r".*"))
changed = set()
for cmd in (
    ["git", "diff", "--name-only", base],
    ["git", "ls-files", "--others", "--exclude-standard"],
):
    out = subprocess.run(cmd, capture_output=True, text=True, check=False).stdout
    changed.update(ln.strip() for ln in out.splitlines() if ln.strip())
print("code" if any(code_re.search(f) for f in changed) else "non-code")
PY
)"

echo "==> check-fast (mode=${MODE}, base=${BASE}, dirty=${DIRTY})"

# Always run fast harness contract checks (<1s)
python3 scripts/eval-routing.py
python3 harness/hooks/hooks_test.py
python3 scripts/qbox_test.py

if [[ "$MODE" == "code" ]]; then
  python3 scripts/diff-audit.py --base "$BASE" --strict
  # Run project-defined tier1_commands from harness/config.json
  python3 - "$ROOT" <<'PY'
import json, pathlib, subprocess, sys
root = pathlib.Path(sys.argv[1])
cfg = json.loads((root / "harness" / "config.json").read_text(encoding="utf-8"))
skip_already = {
    "python3 scripts/eval-routing.py",
    "python3 harness/hooks/hooks_test.py",
    "python3 scripts/qbox_test.py",
}
for cmd in cfg.get("tier1_commands") or []:
    c = str(cmd).strip()
    if not c or c in skip_already:
        continue
    print(f"==> tier1: {c}")
    res = subprocess.run(c, shell=True, cwd=str(root))
    if res.returncode != 0:
        sys.exit(res.returncode)
PY
fi

# Emit receipt for .githooks/pre-push
if [[ -n "$HEAD_SHA" ]]; then
  python3 - "$ROOT" "$COMMON_DIR" "$HEAD_SHA" "$DIRTY" "$MODE" "$BASE" <<'PY'
import datetime as dt, hashlib, json, os, pathlib, sys
root, common, sha, dirty_s, mode, base = sys.argv[1:7]
env_p = os.environ.get("CHECK_FAST_RECEIPT")
if env_p:
    out = pathlib.Path(env_p)
else:
    key = hashlib.sha256(str(pathlib.Path(root).resolve()).encode("utf-8")).hexdigest()[:12]
    out = pathlib.Path(common) / f"last-check-fast-{key}.json"
out.parent.mkdir(parents=True, exist_ok=True)
rec = {
    "commit": sha,
    "dirty": dirty_s == "true",
    "mode": mode,
    "base": base,
    "exit_code": 0,
    "ts": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
}
out.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
print(f"PASS: wrote check-fast receipt -> {out}")
PY
fi
