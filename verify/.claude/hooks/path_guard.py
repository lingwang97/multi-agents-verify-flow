#!/usr/bin/env python3
"""PreToolUse guard for the multi-agent verification flow (2026-11-17).

Enforces the rules from docs/ops/multi_agent_ops.md §1 (what the hook does: .claude/rules/hooks.md):

1. Write/Edit/MultiEdit/NotebookEdit may only touch files under the
   writable roots: verify/ (the project dir), deliver_bridge/, sim/.
2. Bash `git commit`:
   - inside a subagent: always blocked, even with COMMIT_APPROVED=1;
   - main session (leader): blocked unless the command carries
     COMMIT_APPROVED=1 (escape hatch after explicit user approval).
3. Tiered confirmation (2026-11-23): a subagent Write/Edit of a
   source-of-truth file, or the creation of a reference model, needs the
   user. In a prompting permission mode (default/plan) the hook returns
   permissionDecision "ask" - the prompt surfaces in the main session and
   the user's answer is the approval. In modes that resolve prompts without
   a human (auto, acceptEdits, bypassPermissions, dontAsk) "ask" is not a
   gate (verified live 2026-11-23: auto mode let it through), so the call
   is blocked instead. The main session is not affected.

4. RTL access (2026-11-24, ops §1): in doc mode (the intake's spec_dir is a
   real directory) a subagent Read/Grep/Glob of the design database -
   the design root, anything inside it, or a search rooted above it - is
   blocked unless the leader recorded a per-task grant for that agent and
   path in .claude/state/rtl_access.json (written via
   .claude/hooks/rtl_access.py after the user approved the request).
   Pre-research mode (spec_dir none/unset) reads freely. Bash reads stay
   advisory, like Bash writes.

5. Write scope per agent (AGENT_WRITE_SCOPE): review_agent and deliver_agent
   change no verification code; their Write/Edit outside the directories of
   their charter is blocked in every permission mode.

6. Simulation runs (2026-12-29): in a subagent's Bash command only debug_agent
   starts wsim / wsim_oeda, and its wsim runs that need the user's approval
   (.claude/skills/sim-flow/vcs.md) need a grant of the leader; grants
   themselves are never recorded by a subagent. Rules, command-line reading
   and its limits: .claude/hooks/vcs_access.py.

A call comes from a subagent when the hook input carries `agent_id`
(Claude Code common hook input field).

Exit codes: 0 = allow (or JSON decision on stdout), 2 = block (stderr is
shown as the reason). Input that is no JSON is allowed (exit 0). A crash of the
hook, a missing python3 or a timeout is decided by Claude Code: with
`"onFailure": "block"` on the hook in .claude/settings.json the call is blocked,
without it the call goes through (.claude/rules/hooks.md).

A `new_project.py check` command also leaves a mark (sim/.path_guard_seen): the check
reads it to tell "Claude Code runs this hook" from "the script works when called".
"""
import fnmatch
import json
import os
import re
import sys
import time

# Source-of-truth paths, relative to the project dir (verify/), "/" separators.
# Module-private filelists (uvm_blk_<mod>.f, tb_top_<mod>.f, uvm_subsys_<ss>.f, tb_top_<ss>.f)
# are excluded below; the system top's tb_top_<project>.f stays gated (sot_files).
SOT_PREFIXES = ("script/", ".claude/", "utils/", "docs/ops/",
                "docs/structure/baseline/")   # structure baseline: changed only by a user-approved re-baseline
# The project-derived names (seq/<project>_sequence_lib.sv, the system top
# tb_top/tb_top/tb_top_<project>.sv and its tb_top/filelist/tb_top_<project>.f) are built at runtime from the project
# name in script/new_project/answers.json - no literal to rewrite per project.
SOT_FILES_STATIC = {
    "CLAUDE.md",
    "docs/structure/accepted.json",   # user decisions on structure drift (leader writes them)
    "json/module.json",
    "env/top_env.sv",
    "env/top_vseqr.sv",
    "env/top_pkg.sv",
    "env/top_if.sv",
    "env/top_if_pc.sv",          # system-level user skeletons (generated once): system-level
    "env/top_scoreboard.sv",     # changes need a plan + user approval like the system top
    "env/top_coverage.sv",
    "seq/sys_init_seq.sv",
    "seq/exit_chk_seq.sv",
    "test/base_test.sv",
    "seq/base_seq.sv",
    "tb_top/macro/tb_define.sv",
    "tb_top/component/vif_declare.sv",
    "tb_top/component/dump_wave.sv",
    "tb_top/component/if_conn.sv",
    "tb_top/component/tb_sdf.sv",
}


def _project_name():
    proj = _project_dir()
    try:
        with open(os.path.join(proj, "script", "new_project", "answers.json"), encoding="utf-8") as f:
            a = json.load(f)
        name = ((a.get("applied") or {}).get("project_name")
                or (a.get("answers") or {}).get("project_name") or "").strip()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            return name
    except (OSError, ValueError):
        pass
    return "chip"


def sot_files():
    n = _project_name()
    return SOT_FILES_STATIC | {"seq/%s_sequence_lib.sv" % n, "tb_top/tb_top/tb_top_%s.sv" % n,
                               "tb_top/filelist/tb_top_%s.f" % n}   # checked before SOT_GLOB_EXCEPT
SOT_GLOBS = ("tb_top/filelist/*.f",)
SOT_GLOB_EXCEPT = ("tb_top/filelist/uvm_blk_*.f", "tb_top/filelist/uvm_subsys_*.f",
                   "tb_top/filelist/tb_top_*.f")
REF_MODEL_GLOB = "uvc/*/src/*_ref_model.sv"
# Agents that change no verification code: the only directories (repo-root relative) they may
# Write/Edit, and the ones inside them they may not. Agents not listed have no scope of their own.
AGENT_WRITE_SCOPE = {
    "review_agent": (("verify/docs/review/",), ()),
    "deliver_agent": (("deliver_bridge/", "verify/docs/memory/deliver/"),
                      ("deliver_bridge/design/",)),   # placed by the design side
}
# Permission modes that settle prompts without a human: "ask" would not gate.
NO_PROMPT_MODES = {"auto", "acceptEdits", "bypassPermissions", "dontAsk"}


def _winpath(p):
    # Git Bash / MSYS style /c/foo or /c/foo\bar -> C:\foo\bar
    m = re.match(r"^[/\\]([A-Za-z])[/\\](.+)", p)
    if m:
        return m.group(1).upper() + ":\\" + m.group(2).replace("/", "\\")
    return p


def _project_dir():
    return os.path.abspath(_winpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()))


def _abs(path, cwd):
    p = _winpath(path)
    if not os.path.isabs(p):
        p = os.path.join(cwd or os.getcwd(), p)
    return os.path.abspath(p)


def _roots():
    project_dir = _project_dir()
    repo_root = os.path.dirname(project_dir)
    cands = [
        project_dir,
        os.path.join(repo_root, "deliver_bridge"),
        os.path.join(repo_root, "sim"),
        _session_state(),
    ]
    return [os.path.normcase(p) for p in cands]


def _session_state():
    """Claude Code session/memory state (not user code; the config directory itself stays guarded)."""
    return os.path.join(os.path.abspath(_winpath(os.environ.get("CLAUDE_CONFIG_DIR")
                                                 or os.path.expanduser("~/.claude"))), "projects")


def _under_writable_root(abspath):
    p = os.path.normcase(abspath)
    for root in _roots():
        if p == root or p.startswith(root + os.sep):
            return True
    return False


def _rel_to_project(abspath):
    """Project-relative path with '/' separators, or None when outside verify/."""
    proj = _project_dir()
    p = os.path.normcase(abspath)
    root = os.path.normcase(proj)
    if not p.startswith(root + os.sep):
        return None
    return abspath[len(proj) + 1:].replace("\\", "/")


def _is_source_of_truth(rel):
    lrel = rel.lower()  # Windows paths are case-insensitive
    if lrel.startswith(SOT_PREFIXES) or lrel in {f.lower() for f in sot_files()}:
        return True
    if any(fnmatch.fnmatchcase(lrel, g) for g in SOT_GLOBS):
        return not any(fnmatch.fnmatchcase(lrel, g) for g in SOT_GLOB_EXCEPT)
    return False


def _check_scope(ap, agent, path):
    """Block a Write/Edit outside the agent's own directories (AGENT_WRITE_SCOPE)."""
    if agent not in AGENT_WRITE_SCOPE:
        return
    p = os.path.normcase(ap)
    if p.startswith(os.path.normcase(_session_state()) + os.sep):
        return
    # the project dir counts as verify/ whatever its real name is
    proj = _project_dir()
    dirs = lambda ds: [os.path.normcase(os.path.join(proj if d.startswith("verify/") else os.path.dirname(proj),
                                                     *(d[len("verify/"):] if d.startswith("verify/") else d).split("/")))
                       for d in ds]   # the trailing "/" leaves a closing separator
    allowed, denied = AGENT_WRITE_SCOPE[agent]
    if any(p.startswith(d) for d in dirs(allowed)) and not any(p.startswith(d) for d in dirs(denied)):
        return
    sys.stderr.write(
        "[path_guard] BLOCKED: %s may write only %s%s, not %s.\n"
        "Put the change into the report: the leader dispatches it to the agent that owns the file.\n"
        % (agent, ", ".join(allowed), " (except %s)" % ", ".join(denied) if denied else "", path))
    sys.exit(2)


def _gate(reason, data):
    mode = data.get("permission_mode")
    if mode in NO_PROMPT_MODES:
        sys.stderr.write(
            "%s\n[path_guard] BLOCKED: permission mode '%s' cannot guarantee a user prompt. "
            "Stop and report to the leader; the user switches to default mode (Shift+Tab) "
            "and the task is re-dispatched.\n" % (reason, mode))
        sys.exit(2)
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": reason}}))


def _check_write(path, data, tool):
    cwd = data.get("cwd")
    ap = _abs(path, cwd)
    if not _under_writable_root(ap):
        sys.stderr.write(
            "[path_guard] BLOCKED write outside writable roots: %s\n"
            "writable roots: verify/, deliver_bridge/, sim/\n"
            "sub-agents: present a change plan to the leader instead; "
            "source-of-truth edits need user approval.\n" % path)
        sys.exit(2)
    if not data.get("agent_id"):
        return  # main session (leader): tiered confirmation is not hook-enforced
    agent = data.get("agent_type") or "subagent"
    _check_scope(ap, agent, path)
    rel = _rel_to_project(ap)
    if rel is None:
        return  # deliver_bridge/, sim/, session state: direct-edit tier
    if _is_source_of_truth(rel):
        _gate("[path_guard] %s wants to edit the source-of-truth file %s. "
              "Per ops section 1 this needs a user-approved change plan - allow only if you approved it." % (agent, rel), data)
    elif tool == "write" and fnmatch.fnmatch(rel, REF_MODEL_GLOB) and not os.path.exists(ap):
        _gate("[path_guard] %s wants to create the reference model %s. "
              "Per the env-dev skill (Reference model) this needs a user-approved development plan." % (agent, rel), data)


def _rtl_context():
    """(doc_mode, design_root_abs) from script/new_project/answers.json."""
    proj = _project_dir()
    a = {}
    try:
        with open(os.path.join(proj, "script", "new_project", "answers.json"), encoding="utf-8") as f:
            a = json.load(f)
    except (OSError, ValueError):
        pass
    ans, app = a.get("answers") or {}, a.get("applied") or {}
    spec = (ans.get("spec_dir") or "").strip()
    droot = ans.get("design_root") or app.get("design_root") or "hdl"
    droot = _winpath(droot)
    if not os.path.isabs(droot):
        droot = os.path.join(os.path.dirname(proj), droot)
    return bool(spec) and spec.lower() != "none", os.path.abspath(droot)


def _rtl_grants():
    try:
        with open(os.path.join(_project_dir(), ".claude", "state", "rtl_access.json"), encoding="utf-8") as f:
            return json.load(f).get("grants") or []
    except (OSError, ValueError):
        return []


def _check_rtl_read(target, data):
    """Block a subagent's read of the design database in doc mode without a grant."""
    if not data.get("agent_id") or not target:
        return
    doc_mode, droot = _rtl_context()
    if not doc_mode:
        return
    ap = os.path.normcase(_abs(target, data.get("cwd")))
    dr = os.path.normcase(droot)
    inside = ap == dr or ap.startswith(dr + os.sep)
    above = dr.startswith(ap + os.sep)
    if not (inside or above):
        return
    agent = data.get("agent_type") or "subagent"
    repo = os.path.dirname(_project_dir())
    rel = os.path.relpath(_abs(target, data.get("cwd")), repo).replace("\\", "/")
    for g in _rtl_grants():
        if g.get("agent") not in (agent, "*"):
            continue
        for pat in g.get("paths") or []:
            pat = pat.replace("\\", "/").rstrip("/")
            if fnmatch.fnmatch(rel, pat) or rel == pat or rel.startswith(pat + "/") \
                    or (pat.endswith("/**") and (rel == pat[:-3] or rel.startswith(pat[:-2]))):
                return
    sys.stderr.write(
        "[path_guard] BLOCKED: %s reading the design database (%s) - doc mode, no RTL-access grant.\n"
        "Stop and put an RTL ACCESS REQUEST in your report (ops §1): category (spec ambiguity / "
        "suspected issue / gray-box), the exact question, the smallest file/module scope, how the answer "
        "is used, and the no-RTL alternative (ask the design side). The leader asks the user.%s\n"
        % (agent, rel, " A search rooted above the design root also needs a grant - narrow the path to verify/." if above else ""))
    sys.exit(2)


def _check_runs(cmd, data):
    """Simulation runs and grants in a subagent's Bash command (rule 6)."""
    if "wsim" not in cmd and "_access.py" not in cmd:
        return
    sys.dont_write_bytecode = True
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import vcs_access
    reason = vcs_access.blocked(cmd, data.get("agent_type") or "subagent", _project_dir())
    if reason:
        sys.stderr.write("[path_guard] BLOCKED: %s\n" % reason)
        sys.exit(2)


def _mark_seen():
    """Tell `new_project.py check` that Claude Code itself called this hook."""
    try:
        sim = os.path.join(os.path.dirname(_project_dir()), "sim")
        os.makedirs(sim, exist_ok=True)
        with open(os.path.join(sim, ".path_guard_seen"), "w") as f:
            f.write("%d\n" % time.time())
    except OSError:
        pass


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    tool = (data.get("tool_name") or "").lower()
    ti = data.get("tool_input") or {}

    if tool == "read":
        _check_rtl_read(ti.get("file_path") or "", data)
        return
    if tool in ("grep", "glob"):
        _check_rtl_read(ti.get("path") or data.get("cwd") or os.getcwd(), data)
        pat = ti.get("pattern") if tool == "glob" else None
        if pat and (os.path.isabs(_winpath(pat)) or pat.startswith("..")):
            _check_rtl_read(pat.split("*")[0] or pat, data)
        return

    if tool in ("write", "edit", "multiedit"):
        path = ti.get("file_path") or ti.get("path") or ""
        if path:
            _check_write(path, data, tool)
        return
    if tool == "notebookedit":
        path = ti.get("notebook_path") or ""
        if path:
            _check_write(path, data, tool)
        return
    if tool == "bash":
        cmd = ti.get("command") or ""
        if re.search(r"new_project\.py\b[^|;&]*\scheck\b", cmd):
            _mark_seen()
        if data.get("agent_id"):
            _check_runs(cmd, data)
        if not re.search(r"\bgit\b[^|;&]{0,80}\bcommit\b", cmd):
            return
        if data.get("agent_id"):
            sys.stderr.write(
                "[path_guard] BLOCKED git commit from a sub-agent (%s).\n"
                "sub-agents never commit, COMMIT_APPROVED=1 is leader-only - "
                "report the proposed commit to the leader.\n" % (data.get("agent_type") or "subagent"))
            sys.exit(2)
        if "COMMIT_APPROVED=1" not in cmd:
            sys.stderr.write(
                "[path_guard] BLOCKED git commit without approval.\n"
                "leader: only after the user approves, prefix the command with COMMIT_APPROVED=1.\n")
            sys.exit(2)


if __name__ == "__main__":
    main()
