#!/usr/bin/env python3
"""Self-test of activity_log.py: python3 .claude/hooks/test_activity_log.py  (prints FAILS: <n>)"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.normpath(os.path.join(HERE, "..", ".."))
REPO = os.path.normpath(os.path.join(PROJ, ".."))
SUB = {"agent_id": "a1", "agent_type": "dev_agent"}
fails = 0


def run(log, data):
    env = dict(os.environ, VERIFY_ACTIVITY_LOG=log, CLAUDE_PROJECT_DIR=PROJ)
    p = subprocess.run([sys.executable, os.path.join(HERE, "activity_log.py")], input=json.dumps(data) if data is not None else "{broken",
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=env)
    lines = []
    if os.path.isfile(log):
        with open(log, encoding="utf-8") as f:
            lines = [json.loads(l) for l in f]
    return p.returncode, lines


def check(name, cond):
    global fails
    if not cond:
        fails += 1
    print("%-4s %s" % ("ok" if cond else "FAIL", name))


def tool(name, ti, sub=True):
    d = {"hook_event_name": "PostToolUse", "tool_name": name, "tool_input": ti, "tool_response": {"secret": "RESPONSE"}}
    d.update(SUB if sub else {})
    return d


with tempfile.TemporaryDirectory() as tmp:
    log = os.path.join(tmp, "p", "activity.jsonl")
    rc, ls = run(log, tool("Edit", {"file_path": os.path.join(PROJ, "uvc", "m", "src", "m_driver.sv"), "new_string": "CONTENT"}))
    check("edit: repo-relative path", rc == 0 and ls[-1]["what"] == "verify/uvc/m/src/m_driver.sv" and ls[-1]["atype"] == "dev_agent")
    rc, ls = run(log, tool("Read", {"file_path": os.path.join(os.path.dirname(REPO), "elsewhere", "private", "notes.txt")}))
    check("read outside the repo: file name only", ls[-1]["what"] == "(outside)/notes.txt")
    rc, ls = run(log, tool("Bash", {"command": "cd ../sim && ./wsim_oeda -m m -covrpt > run.log 2>&1; echo done"}))
    check("bash: wsim_oeda command line kept", ls[-1]["what"] == "wsim_oeda -m m -covrpt")
    rc, ls = run(log, tool("Bash", {"command": "python3 script/env_tools/cov_gaps.py -t m | head"}))
    check("bash: tool script kept", ls[-1]["what"] == "script/env_tools/cov_gaps.py -t m")
    rc, ls = run(log, tool("Bash", {"command": "TOKEN=abc123 curl -H 'Authorization: xyz' https://example.invalid/x"}))
    check("bash: other command reduced to its program name", ls[-1]["what"] == "curl")
    rc, ls = run(log, tool("Grep", {"pattern": "PATTERN-TEXT", "path": PROJ}))
    check("grep: path only", ls[-1]["what"] == "verify")
    n = len(ls)
    rc, ls = run(log, tool("Edit", {"file_path": os.path.join(PROJ, "CLAUDE.md")}, sub=False))
    check("leader tool call: not logged", len(ls) == n)
    rc, ls = run(log, tool("Agent", {"subagent_type": "debug_agent", "description": "debug m", "prompt": "PROMPT-TEXT"}, sub=False))
    check("leader dispatch: type + description", ls[-1]["ev"] == "dispatch" and ls[-1]["atype"] == "debug_agent" and ls[-1]["what"] == "debug m")
    d = tool("Bash", {"command": "./wsim_oeda -m m"})
    rc, ls = run(log, dict(d, hook_event_name="PreToolUse", tool_use_id="toolu_0123456789abcdef"))
    check("begin of a call, with its id", ls[-1]["ev"] == "begin" and ls[-1]["id"] == "456789abcdef" and ls[-1]["what"] == "wsim_oeda -m m")
    rc, ls = run(log, dict(d, hook_event_name="PostToolUseFailure", tool_use_id="toolu_0123456789abcdef", duration_ms=4187, error="ERROR-TEXT"))
    check("failed call: same id, run time, no error text", ls[-1]["ev"] == "tool" and ls[-1]["fail"] == 1 and ls[-1]["ms"] == 4187 and ls[-1]["id"] == ls[-2]["id"])
    n = len(ls)
    rc, ls = run(log, dict(tool("Bash", {"command": "ls"}, sub=False), hook_event_name="PreToolUse"))
    check("leader call before it runs: not logged", len(ls) == n)
    d = dict(tool("Agent", {"subagent_type": "dev_agent", "description": "develop m", "prompt": "PROMPT-TEXT"}, sub=False), tool_use_id="toolu_x1")
    rc, ls = run(log, dict(d, tool_response={"status": "async_launched", "agentId": "a77", "prompt": "PROMPT-TEXT"}))
    check("dispatch names its sub-agent", ls[-1]["ev"] == "dispatch" and ls[-1]["agent"] == "a77" and "fail" not in ls[-1])
    rc, ls = run(log, dict(SUB, hook_event_name="SubagentStop", last_assistant_message="MESSAGE-TEXT"))
    check("stop event", ls[-1]["ev"] == "stop" and ls[-1]["aid"] == "a1")
    rc, ls = run(log, dict(SUB, hook_event_name="SubagentStart"))
    check("start event", ls[-1]["ev"] == "start")
    with open(log, encoding="utf-8") as f:
        text = f.read()
    check("no content, response, prompt, pattern, message or token in the log",
          not any(w in text for w in ("CONTENT", "RESPONSE", "ERROR-TEXT", "PROMPT-TEXT", "PATTERN-TEXT", "MESSAGE-TEXT", "abc123", "Authorization")))
    n = len(ls)
    rc, ls = run(log, None)
    check("malformed input: exit 0, nothing written", rc == 0 and len(ls) == n)
    with open(log, "a", encoding="utf-8") as f:
        f.write((json.dumps({"pad": "x" * 185}) + "\n") * 11000)
    rc, ls = run(log, dict(SUB, hook_event_name="SubagentStart"))
    check("rotation: file cut below the limit, last line intact", os.path.getsize(log) < 1200000 and ls[-1].get("ev") == "start")
print("FAILS: %d" % fails)
sys.exit(1 if fails else 0)
