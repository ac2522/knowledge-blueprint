// Thin Oh-My-Pi (OMP) extension adapter delegating all lifecycle hooks to the
// canonical Python hooks in harness/hooks/ so Claude Code, Codex, and OMP share
// one single source of truth with zero duplicated rules.
// @ts-nocheck

import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const EXTENSION_REPO_ROOT = path.resolve(HERE, "../..");

function findRepoRoot(startDir) {
  let cur = startDir ? path.resolve(startDir) : EXTENSION_REPO_ROOT;
  for (let i = 0; i < 16; i += 1) {
    if (fs.existsSync(path.join(cur, "harness", "hooks", "block-dangerous-cmds.py"))) {
      return cur;
    }
    const parent = path.dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  return EXTENSION_REPO_ROOT;
}

function runPythonHook(repoRoot, scriptRel, payload, cwd, failClosed) {
  const scriptPath = path.join(repoRoot, scriptRel);
  const res = spawnSync("python3", [scriptPath], {
    input: JSON.stringify(payload),
    cwd: cwd || repoRoot,
    env: { ...process.env, CLAUDE_PROJECT_DIR: repoRoot },
    encoding: "utf8",
    timeout: 8000,
    maxBuffer: 1024 * 1024,
  });
  if (res.error || res.status === null) {
    if (failClosed) {
      const detail = res.error ? res.error.message : "hook timed out or terminated";
      return { blocked: true, reason: `ERROR: ${path.basename(scriptRel)} failed (fail-closed): ${detail}`, stdout: "" };
    }
    return { blocked: false, reason: "", stdout: "" };
  }
  if (res.status !== 0) {
    const reason = (res.stderr || res.stdout || `Blocked by ${path.basename(scriptRel)}`).trim();
    return { blocked: true, reason, stdout: "" };
  }
  return { blocked: false, reason: "", stdout: (res.stdout || "").trim() };
}

function buildEditPayload(toolName, input, cwd) {
  const obj = input && typeof input === "object" ? input : {};
  const fp =
    typeof obj.path === "string" && obj.path
      ? obj.path
      : typeof obj.file_path === "string" && obj.file_path
        ? obj.file_path
        : "";
  if (toolName === "write") {
    return {
      tool_name: "Write",
      tool_input: {
        ...obj,
        file_path: fp,
        content: typeof obj.content === "string" ? obj.content : "",
      },
      cwd,
    };
  }
  if (toolName === "ast_edit") {
    return {
      tool_name: "ast_edit",
      tool_input: { ...obj },
      cwd,
    };
  }
  if (fp) {
    // Preserve ALL fields (rename, move, edits[], diff, patch, input) so
    // protect-paths.py inspects every OMP edit variant without stripping anything.
    return {
      tool_name: Array.isArray(obj.edits) ? "MultiEdit" : "Edit",
      tool_input: { ...obj, file_path: fp },
      cwd,
    };
  }
  const patchText =
    typeof obj.input === "string" && obj.input
      ? obj.input
      : typeof obj.patch === "string" && obj.patch
        ? obj.patch
        : typeof obj.diff === "string" && obj.diff
          ? obj.diff
          : "";
  if (patchText) {
    return {
      tool_name: "apply_patch",
      tool_input: { ...obj, input: patchText },
      cwd,
    };
  }
  // Never return null for edit tools: pass through raw input so protect-paths.py fails closed.
  return {
    tool_name: toolName === "edit" ? "Edit" : toolName,
    tool_input: obj,
    cwd,
  };
}

export default function harnessHooks(pi) {
  let statusInjected = false;

  function sessionKey(ctx) {
    try {
      const id = ctx?.sessionManager?.getSessionId?.();
      if (typeof id === "string" && id.length > 0) return `omp:${id}`;
    } catch {}
    return `omp:${process.pid}`;
  }

  function currentCwd(ctx) {
    try {
      const c = ctx?.cwd || ctx?.sessionManager?.getCwd?.();
      if (typeof c === "string" && c.length > 0) return c;
    } catch {}
    return process.cwd();
  }

  pi.on("before_agent_start", (_event, ctx) => {
    if (statusInjected) return;
    statusInjected = true;
    const cwd = currentCwd(ctx);
    const repoRoot = findRepoRoot(cwd);
    const scriptPath = path.join(repoRoot, "harness/hooks/render-status.py");
    const res = spawnSync("python3", [scriptPath, "--print"], {
      cwd,
      encoding: "utf8",
      timeout: 8000,
    });
    const out = (res.stdout || "").trim();
    if (res.status === 0 && out) {
      return {
        message: {
          customType: "workspace-status",
          content: out,
          display: false,
        },
      };
    }
  });

  pi.on("tool_call", (event, ctx) => {
    const toolName = String(event?.toolName || "");
    const input = event?.input && typeof event.input === "object" ? event.input : {};
    const cwd = currentCwd(ctx);
    const repoRoot = findRepoRoot(cwd);

    if (toolName === "bash") {
      const r = runPythonHook(
        repoRoot,
        "harness/hooks/block-dangerous-cmds.py",
        { tool_name: "Bash", tool_input: { command: String(input.command || "") }, cwd },
        cwd,
        true,
      );
      if (r.blocked) return { block: true, reason: r.reason };
      return;
    }

    if (toolName === "write" || toolName === "edit" || toolName === "ast_edit") {
      const payload = buildEditPayload(toolName, input, cwd);
      const prot = runPythonHook(repoRoot, "harness/hooks/protect-paths.py", payload, cwd, true);
      if (prot.blocked) return { block: true, reason: prot.reason };
    }
  });

  pi.on("tool_result", (event, ctx) => {
    const toolName = String(event?.toolName || "");
    if (toolName !== "read" && toolName !== "write" && toolName !== "edit") return;
    const input = event?.input && typeof event.input === "object" ? event.input : {};
    const cwd = currentCwd(ctx);
    const repoRoot = findRepoRoot(cwd);
    const payload =
      toolName === "read"
        ? {
            session_id: sessionKey(ctx),
            tool_name: "Read",
            tool_input: { file_path: String(input.path || "") },
            cwd,
          }
        : { ...(buildEditPayload(toolName, input, cwd) || {}), session_id: sessionKey(ctx) };
    if (!payload.tool_name) return;
    const res = runPythonHook(repoRoot, "harness/hooks/jit-context.py", payload, cwd, false);
    if (!res.stdout) return;
    try {
      const parsed = JSON.parse(res.stdout);
      const extra = parsed?.hookSpecificOutput?.additionalContext;
      if (typeof extra === "string" && extra.trim()) {
        return { additionalContext: extra };
      }
    } catch {}
  });

  pi.on("session_shutdown", (_event, ctx) => {
    try {
      const cwd = currentCwd(ctx);
      const repoRoot = findRepoRoot(cwd);
      const scriptPath = path.join(repoRoot, "harness/hooks/render-status.py");
      const child = spawn("python3", [scriptPath, "--sweep"], {
        cwd,
        stdio: "ignore",
        detached: true,
      });
      child.unref();
    } catch {}
  });
}
