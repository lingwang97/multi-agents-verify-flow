#!/usr/bin/env python3
"""Activity log for the progress view (docs/ops/multi_agent_ops.md §2 "Progress view").

Registered for PreToolUse, PostToolUse, PostToolUseFailure, SubagentStart and
SubagentStop (all `async`). Appends one JSON line per event to
<repo>/sim/progress/activity.jsonl (untracked, local only), which
script/env_tools/progress.py reads to show what each sub-agent is doing now.
Without PreToolUse only finished actions are known, without PostToolUseFailure a
failed command counts as running until the next action.

What is recorded - and nothing else:
  tool      a sub-agent's tool call (the input carries `agent_id`): tool name and
            the file path it touched, relative to the repo (a path outside the
            repo is reduced to its file name)
            Bash: only a wsim / wsim_oeda command line or a script/ or skill
            script with its arguments (cut at 140 characters); any other command
            is reduced to its program name
            with the call id, the run time and whether it failed (not the error)
  begin     the same call when it starts (PreToolUse)
  dispatch  the leader's Agent call: sub-agent type, the short description and,
            once known, the id of the sub-agent
  start / stop   a sub-agent started / ended
Never recorded: file contents, tool output, prompts, search patterns, the
sub-agent's messages, the leader's own tool calls.

The file is cut to its newest half when it passes 2 MB. Every failure is silent
and the exit code is always 0 - this hook never blocks or delays a decision.
"""
import json
import os
import re
import sys
import time

MAX_BYTES = 2 * 1024 * 1024
FILE_TOOLS = ("write", "edit", "multiedit", "notebookedit", "read", "grep", "glob")
FLOW_RE = re.compile(r"(?:^|[\s;&|(/])((?:wsim_oeda|wsim)\b[^|;&<>\n]*)")
SCRIPT_RE = re.compile(r"python3?\s+(?:\S*/)?((?:script|\.claude/skills)/\S+\.py\b[^|;&<>\n]*)")


def repo_root():
    proj = os.environ.get("CLAUDE_PROJECT_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
    return os.path.normpath(os.path.join(proj, ".."))


def rel_path(path, root):
    if not path:
        return ""
    p = os.path.normpath(path if os.path.isabs(path) else os.path.join(os.getcwd(), path))
    try:
        r = os.path.relpath(p, root)
    except ValueError:                      # another drive
        r = ".."
    r = r.replace("\\", "/")
    return "(outside)/" + os.path.basename(p) if r.startswith("..") else r


def command_summary(cmd):
    cmd = cmd or ""
    m = FLOW_RE.search(cmd) or SCRIPT_RE.search(cmd)
    if m:
        return " ".join(m.group(1).split())[:140]
    words = cmd.strip().split()
    while words and re.match(r"^\w+=", words[0]):          # leading VAR=value
        words = words[1:]
    if not words:
        return ""
    prog = os.path.basename(words[0])
    return "%s %s" % (prog, words[1]) if prog == "git" and len(words) > 1 else prog


def record(data, root):
    event = data.get("hook_event_name") or ""
    aid, atype = data.get("agent_id") or "", data.get("agent_type") or ""
    rec = {"t": round(time.time(), 1), "aid": aid, "atype": atype}
    if event == "SubagentStart":
        rec["ev"] = "start"
    elif event == "SubagentStop":
        rec["ev"] = "stop"
    elif event in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
        ev = "begin" if event == "PreToolUse" else "tool"
        if data.get("tool_use_id"):
            rec["id"] = str(data["tool_use_id"])[-12:]
        if isinstance(data.get("duration_ms"), (int, float)):
            rec["ms"] = int(data["duration_ms"])
        if event == "PostToolUseFailure":
            rec["fail"] = 1
        tool = data.get("tool_name") or ""
        ti = data.get("tool_input") or {}
        if not isinstance(ti, dict):
            ti = {}
        if tool in ("Agent", "Task"):
            if aid:
                return None
            rec.update(ev="dispatch", atype=str(ti.get("subagent_type") or ""), what=str(ti.get("description") or "")[:80])
            resp = data.get("tool_response")
            if isinstance(resp, dict) and resp.get("agentId"):
                rec["agent"] = str(resp["agentId"])[:80]
        elif not aid:
            return None                     # the leader's own tool calls are not logged
        elif tool.lower() in FILE_TOOLS:
            rec.update(ev=ev, tool=tool, what=rel_path(ti.get("file_path") or ti.get("notebook_path") or ti.get("path") or "", root))
        elif tool == "Bash":
            rec.update(ev=ev, tool=tool, what=command_summary(ti.get("command")))
        elif tool == "Skill":
            rec.update(ev=ev, tool=tool, what=str(ti.get("skill") or "")[:60])
        else:
            rec.update(ev=ev, tool=tool, what="")
    else:
        return None
    return rec


def append(path, rec):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        if os.path.getsize(path) > MAX_BYTES:
            with open(path, "rb") as f:
                f.seek(-MAX_BYTES // 2, 2)
                tail = f.read()
            tail = tail[tail.find(b"\n") + 1:]
            tmp = path + ".tmp%d" % os.getpid()
            with open(tmp, "wb") as f:
                f.write(tail)
            os.replace(tmp, path)
    except OSError:
        pass
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")


def main():
    try:
        data = json.load(sys.stdin)
        root = repo_root()
        rec = record(data, root)
        if rec:
            append(os.environ.get("VERIFY_ACTIVITY_LOG") or os.path.join(root, "sim", "progress", "activity.jsonl"), rec)
    except Exception:                       # noqa: E722 - a logging hook must never fail a tool call
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
