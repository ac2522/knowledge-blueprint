#!/usr/bin/env python3
"""Fast deterministic eval of context routing, skill triggers, reviewer contract,
and 3-CLI hook wiring (Claude Code, Codex, OMP) (<0.2s, zero LLM calls).
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
TRIGGER_RE = re.compile(r"Triggers:\s*(.+)$")
ALLOWED_REVIEWER_TOOLS = frozenset({"Read", "Grep", "Glob"})
CLAUDE_DIR_RE = re.compile(r"^\$(?:\{CLAUDE_PROJECT_DIR\}|CLAUDE_PROJECT_DIR)/(.+)$")
GIT_TOPLEVEL_RE = re.compile(r"^\$\(git rev-parse --show-toplevel\)/(.+)$")
OMP_HOOK_REF_RE = re.compile(r"['\"](harness/hooks/[A-Za-z0-9_.-]+\.py)['\"]")


def _strip_matching_quotes(v: str) -> str:
    s = v.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return s[1:-1]
    return s


def parse_frontmatter(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text
    fm: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            k, v = line.split(":", 1)
            fm[k.strip()] = _strip_matching_quotes(v)
    return fm, text[end + 5 :]


def check_agents_md(errors: list[str], root: Path = ROOT) -> None:
    p = root / "AGENTS.md"
    if not p.is_file():
        errors.append("missing AGENTS.md")
        return
    raw = p.read_bytes()
    lines = raw.decode("utf-8").splitlines()
    if len(lines) > 40:
        errors.append(f"AGENTS.md exceeds 40-line cap ({len(lines)} lines)")
    if len(raw) > 4096:
        errors.append(f"AGENTS.md exceeds 4096-byte cap ({len(raw)} bytes)")
    claude_md = root / "CLAUDE.md"
    if not claude_md.is_file():
        errors.append("missing CLAUDE.md (must symlink or mirror AGENTS.md)")
    elif claude_md.read_bytes() != raw:
        errors.append("CLAUDE.md has drifted from AGENTS.md (run scripts/setup-harness.py)")


def check_markdown_links(errors: list[str], root: Path = ROOT) -> None:
    root_res = root.resolve()
    docs = [root / "AGENTS.md", *sorted((root / "knowledge").glob("*.md"))]
    for doc in docs:
        if not doc.is_file():
            continue
        text = doc.read_text(encoding="utf-8")
        for m in MD_LINK_RE.finditer(text):
            target = m.group(1).strip()
            if target.startswith(("http://", "https://", "mailto:", "#", "file://")):
                continue
            rel = target.split("#", 1)[0].split("?", 1)[0]
            if not rel:
                continue
            resolved = (doc.parent / rel).resolve()
            if not resolved.is_relative_to(root_res):
                errors.append(f"link escapes repo root in {doc.relative_to(root)}: ({target})")
            elif not resolved.exists():
                errors.append(f"dead link in {doc.relative_to(root)}: ({target})")


def check_skills(errors: list[str], root: Path = ROOT) -> None:
    root_res = root.resolve()
    claude_skills = root / ".claude" / "skills"
    if not claude_skills.is_dir():
        errors.append("missing .claude/skills/")
        return

    seen_names: dict[str, str] = {}
    seen_triggers: dict[str, str] = {}
    for sk_md in sorted(claude_skills.glob("*/SKILL.md")):
        fm, _ = parse_frontmatter(sk_md)
        name = fm.get("name", "")
        desc = fm.get("description", "")
        rel = str(sk_md.relative_to(root_res))
        if not name or not desc:
            errors.append(f"{rel}: missing frontmatter name or description")
            continue
        if name in seen_names:
            errors.append(f"duplicate skill name '{name}': {seen_names[name]} vs {rel}")
        seen_names[name] = rel
        tm = TRIGGER_RE.search(desc)
        if tm:
            for trig in re.findall(r"'([^']+)'", tm.group(1)):
                key = trig.strip().lower()
                if key in seen_triggers and seen_triggers[key] != name:
                    errors.append(f"overlapping skill trigger {trig!r}: {seen_triggers[key]} vs {name}")
                seen_triggers[key] = name
    if "build" not in seen_names:
        errors.append("canonical '/build' skill not found in .claude/skills/build/SKILL.md")

    open_skills = root / ".agents" / "skills"
    if not open_skills.exists():
        errors.append("missing .agents/skills (required for Codex & OMP skills discovery)")
    else:
        open_res = open_skills.resolve()
        if not open_res.is_relative_to(root_res):
            errors.append(".agents/skills escapes repo root")
        elif not (open_res / "build" / "SKILL.md").is_file():
            errors.append(".agents/skills does not expose canonical build/SKILL.md")
        elif (open_res / "build" / "SKILL.md").read_bytes() != (claude_skills / "build" / "SKILL.md").read_bytes():
            errors.append(".agents/skills/build/SKILL.md drifted from .claude/skills/build/SKILL.md")


def check_roles_and_reviewer(errors: list[str], root: Path = ROOT) -> None:
    roles_dir = root / "knowledge" / "roles"
    agents_dir = root / ".claude" / "agents"
    rev = roles_dir / "reviewer.md"
    if not rev.is_file():
        errors.append("missing knowledge/roles/reviewer.md")
        return

    fm, body = parse_frontmatter(rev)
    if fm.get("model") and fm.get("model") != "inherit":
        errors.append(f"reviewer.md must stay model-agnostic (got model={fm.get('model')!r})")
    if fm.get("effort") != "high":
        errors.append(f"reviewer.md effort must be 'high' (got {fm.get('effort')!r})")
    tools = {t.strip() for t in (fm.get("tools") or "").split(",") if t.strip()}
    if not tools or (tools - ALLOWED_REVIEWER_TOOLS):
        errors.append(f"reviewer.md must declare read-only tools allowlist {sorted(ALLOWED_REVIEWER_TOOLS)} (got {sorted(tools)})")
    idx_receipts = body.find("receipts:")
    idx_verdict = body.rfind("VERDICT:")
    if idx_receipts == -1 or idx_verdict == -1 or idx_verdict < idx_receipts:
        errors.append("reviewer.md must place receipts BEFORE final VERDICT: line")
    if "docs/threat-model.md" not in body:
        errors.append("reviewer.md must reference docs/threat-model.md")

    for role_md in sorted(roles_dir.glob("*.md")):
        rfm, _ = parse_frontmatter(role_md)
        rmodel = rfm.get("model", "")
        if rmodel and rmodel != "inherit":
            errors.append(f"{role_md.relative_to(root)} hardcodes vendor model {rmodel!r}")
        mirror = agents_dir / role_md.name
        if not mirror.is_file():
            errors.append(f"missing .claude/agents/{role_md.name} (run scripts/setup-harness.py)")
        elif mirror.read_bytes() != role_md.read_bytes():
            errors.append(f".claude/agents/{role_md.name} drifted from knowledge/roles/{role_md.name}")


def _iter_command_strings(obj: object) -> list[str]:
    out: list[str] = []
    if isinstance(obj, dict):
        if isinstance(obj.get("command"), str):
            out.append(obj["command"])
        for v in obj.values():
            out.extend(_iter_command_strings(v))
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_iter_command_strings(item))
    return out


def _validate_hook_command(cmd: str, cfg_rel: str, root_res: Path, errors: list[str]) -> None:
    try:
        tokens = shlex.split(cmd)
    except ValueError as exc:
        errors.append(f"{cfg_rel}: unparseable hook command {cmd!r}: {exc}")
        return
    found = 0
    for tok in tokens:
        m = CLAUDE_DIR_RE.match(tok) or GIT_TOPLEVEL_RE.match(tok)
        if m:
            found += 1
            target = (root_res / m.group(1)).resolve()
        elif not tok.startswith("-") and tok.endswith((".py", ".sh")):
            found += 1
            target = (root_res / tok).resolve()
        else:
            continue
        if not target.is_relative_to(root_res):
            errors.append(f"{cfg_rel} hook target escapes repo root: {tok!r}")
        elif not target.is_file():
            errors.append(f"{cfg_rel} references missing hook: {tok!r}")
    if found == 0:
        errors.append(f"{cfg_rel} hook command references no verifiable repo script: {cmd!r}")


def check_config_and_hooks(errors: list[str], root: Path = ROOT) -> None:
    root_res = root.resolve()
    cfg_path = root / "harness" / "config.json"
    if not cfg_path.is_file():
        errors.append("missing harness/config.json")
    else:
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if not isinstance(cfg, dict):
                errors.append("harness/config.json must be a JSON object")
        except Exception as exc:
            errors.append(f"invalid harness/config.json: {exc}")

    for cfg_rel in (".claude/settings.json", ".codex/hooks.json"):
        p = root / cfg_rel
        if not p.is_file():
            errors.append(f"missing {cfg_rel}")
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"invalid {cfg_rel}: {exc}")
            continue
        cmds = _iter_command_strings(data.get("hooks") if isinstance(data, dict) else {})
        if not cmds:
            errors.append(f"{cfg_rel} defines no hook commands")
        for cmd in cmds:
            _validate_hook_command(cmd, cfg_rel, root_res, errors)

    omp_ext = root / ".omp" / "extensions" / "harness-hooks.ts"
    if not omp_ext.is_file():
        errors.append("missing .omp/extensions/harness-hooks.ts")
    else:
        refs = sorted(set(OMP_HOOK_REF_RE.findall(omp_ext.read_text(encoding="utf-8"))))
        if not refs:
            errors.append(".omp/extensions/harness-hooks.ts references no harness/hooks/*.py scripts")
        for rel in refs:
            target = (root_res / rel).resolve()
            if not target.is_relative_to(root_res) or not target.is_file():
                errors.append(f".omp/extensions/harness-hooks.ts references missing hook: {rel!r}")


def run_all(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    check_agents_md(errors, root)
    check_markdown_links(errors, root)
    check_skills(errors, root)
    check_roles_and_reviewer(errors, root)
    check_config_and_hooks(errors, root)
    return errors


def main() -> int:
    errs = run_all()
    if errs:
        print(f"FAIL: eval-routing ({len(errs)} error(s)):", file=sys.stderr)
        for e in errs:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("PASS: eval-routing (AGENTS.md caps, links, skills, model-agnostic roles, Claude/Codex/OMP hook wiring)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
