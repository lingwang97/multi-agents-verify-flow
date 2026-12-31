#!/usr/bin/env python3
"""vcs_access.py - which simulation runs a sub-agent may start, and the leader's grants.

  list                                    the active grants
  grant --task T --run "<command>" --reason R [--hours N]
                                          record a VCS run the user approved, for one dispatch, e.g.
                                          --run "wsim -m <mod> -cm -cm_merge modules" (default: 24 hours)
  revoke --task T | --all                 remove grants (do it when the task's report is back)

path_guard.py calls blocked() for the Bash command of a sub-agent:
  - only debug_agent starts wsim / wsim_oeda (-h is free);
  - its wsim runs of the tiers "proposed" and "confirm" (.claude/skills/sim-flow/vcs.md) need a
    grant: -m, a regression group, -cm, -l gate|post, -dpo, a -c list of more than half of a module.
A grant names the target, the level, -cm with its merge mode and -dpo; the other options (-j, -timeout,
-tag, -fsdb ...) are free. It also covers -c runs of cases of its target: the rerun of failures.
Not counted: how often a granted run is started.

The command line is read, not executed: a run started inside a script file or through a variable
(`$CMD -m x`) is not seen. Grants live in .claude/state/vcs_access.json; only the leader (main
session) may run grant / revoke - path_guard blocks them for sub-agents. Python 3.6+.
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys
import time

FLOWS = ("wsim", "wsim_oeda")
SHELLS = ("bash", "sh", "csh", "tcsh", "zsh", "ksh", "dash")
KEYWORDS = ("if", "then", "elif", "else", "while", "until", "do", "!", "{", "time")
WRAPPERS = ("nohup", "setsid", "exec", "command", "env", "nice", "ionice", "timeout", "stdbuf", "xargs", "source", ".")
# what may stand between a wrapper and the program it starts: options, numbers, signals, VAR=value
WRAPPER_ARG = re.compile(r"^(-.*|\d+(\.\d+)?[smhd]?|(SIG)?(KILL|TERM|INT|HUP)|\{\}|\w+=.*)$", re.S)
GROUPS = ("-smoke", "-stage1", "-stage2", "-full")
# options of wsim that take a value (test_path_guard.py compares the list with the script)
VALUE_OPTS = ("-c", "--case", "-l", "--level", "-dpo", "-simv_opt", "-q", "--queue", "-cm_merge", "-m", "--module",
              "-std", "--stepdebug", "-seed", "--seed", "-CC", "-define", "-verbose", "-corner", "-mtm", "-profile",
              "-tag", "-try_all_host", "-j", "-timeout", "-iter", "-host", "-upf")


# ---------------------------------------------------------------- the shell command line

def _heredocs(text):
    """The text without here-document bodies; a body that a shell reads stays."""
    out, end = [], None
    for line in text.split("\n"):
        if end:
            if (line.lstrip("\t") if end[1] else line) == end[0]:
                end = None
            elif end[2]:
                out.append(line)
            continue
        out.append(line)
        m = re.search(r"(?<!<)<<(-?)\s*(['\"]?)([\w.]+)\2", line)
        if m:
            end = (m.group(3), bool(m.group(1)),
                   bool(re.search(r"(^|[\s;&|/])(%s)\b[^;&|]*$" % "|".join(SHELLS), line[:m.start()])))
    return "\n".join(out)


def _closing(text, i):
    """Index of the ')' that closes a '$(' whose content starts at i."""
    depth, quote = 1, ""
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'":
            i += 1
        elif quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c in "()":
            depth += 1 if c == "(" else -1
            if not depth:
                return i
        i += 1
    return len(text)


def _simple_commands(text):
    """[[word, ...], ...] of every simple command, the ones in $( ) and ` ` included."""
    cmds, words, word, skip, i, n = [], [], None, False, 0, len(text)

    def end_word():
        nonlocal word, skip
        if word is not None:
            if not skip:
                words.append(word)
            word, skip = None, False

    def end_command():
        nonlocal words, skip
        end_word()
        if words:
            cmds.append(words)
        words, skip = [], False

    quoted = False
    while i < n:
        c = text[i]
        if c == "\\":
            if text[i + 1:i + 2] != "\n":
                word = (word or "") + text[i + 1:i + 2]
            i += 2
        elif c == "'" and not quoted:
            j = text.find("'", i + 1)
            j = n if j < 0 else j
            word, i = (word or "") + text[i + 1:j], j + 1
        elif c == '"':
            quoted, word, i = not quoted, word or "", i + 1
        elif c == "$" and text[i + 1:i + 2] == "(":
            j = _closing(text, i + 2)
            cmds += _simple_commands(text[i + 2:j])
            word, i = (word or "") + "$()", j + 1
        elif c == "`":
            j = text.find("`", i + 1)
            j = n if j < 0 else j
            cmds += _simple_commands(text[i + 1:j])
            word, i = (word or "") + "$()", j + 1
        elif quoted:
            word, i = (word or "") + c, i + 1
        elif c == "#" and word is None:
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c in "<>" or (c == "&" and text[i + 1:i + 2] == ">"):      # a redirection: drop it with its target
            if c in "<>" and word is not None and word.isdigit():
                word = None
            end_word()
            while text[i:i + 1] and text[i] in "<>&|":
                i += 1
            skip = True
        elif c in ";&|()\n":
            end_command()
            i += 1
        elif c.isspace():
            end_word()
            i += 1
        else:
            word, i = (word or "") + c, i + 1
    end_command()
    return cmds


def _programs(text):
    """(program name, arguments) of every command the text starts, looking through wrappers and shells."""
    for words in _simple_commands(_heredocs(text)):
        w = list(words)
        while w and (w[0] in KEYWORDS or re.match(r"^\w+\+?=", w[0])):
            w.pop(0)
        while w and os.path.basename(w[0]) in WRAPPERS:
            w.pop(0)
            while w and WRAPPER_ARG.match(w[0]):
                w.pop(0)
        if not w:
            continue
        name = os.path.basename(w[0].replace("\\", "/"))
        if name == "eval":
            for x in _programs(" ".join(w[1:])):
                yield x
        elif name in SHELLS:
            w.pop(0)
            inline = False
            while w and w[0].startswith(("-", "+")):
                inline = inline or bool(re.match(r"^-[a-z]*c[a-z]*$", w[0]))
                w.pop(0)
            if w and inline:
                for x in _programs(w[0]):
                    yield x
            elif w:
                yield os.path.basename(w[0]), w[1:]
        else:
            yield name, w[1:]


def flow_runs(text):
    """The wsim / wsim_oeda calls of a command line that can start a simulation: [(flow, args)]."""
    return [(p, a) for p, a in _programs(text) if p in FLOWS and not {"-h", "-help", "--help"} & set(a)]


# ---------------------------------------------------------------- the tier of a wsim run

def parse_run(args):
    """What decides the tier of a wsim command line."""
    r = {"cases": [], "target": "", "level": "rtl", "cm": False, "merge": "", "dpo": "", "unclear": ""}
    i = 0
    while i < len(args):
        a, v = args[i], ""
        if a in VALUE_OPTS:
            i += 1
            v = args[i] if i < len(args) else ""
        if a in ("-c", "--case"):
            r["cases"] = [c for c in v.replace(" ", "").split(",") if c]
        elif a in ("-m", "--module"):
            r["target"] = "-m " + v
        elif a in GROUPS:
            r["target"] = a
        elif a in ("-cm", "--codecov"):
            r["cm"] = True
        elif a in ("-l", "--level"):
            r["level"] = v.lower()
        elif a == "-cm_merge":
            r["merge"] = v
        elif a == "-dpo":
            r["dpo"] = "" if v == "null" else v
        elif not a.startswith(("-", "+")) and "$" in a:
            r["unclear"] = a
        if "$" in v and a in ("-m", "--module", "-l", "--level", "-cm_merge", "-dpo"):
            r["unclear"] = "%s %s" % (a, v)
        i += 1
    return r


def _module_cases(proj, mod=None):
    """{module: cases that a regression selects at RTL}, or every case name of one module."""
    out = {}
    for p in glob.glob(os.path.join(proj, "json", "case", "*.json")):
        name = os.path.basename(p)[:-5]
        if mod and name != mod:
            continue
        try:
            with open(p, encoding="utf-8") as f:
                tests = json.load(f).get("tests") or {}
            out[name] = {t for t, e in tests.items()
                         if mod or ("#" not in t and str(e.get("gate_only", "")).lower() != "true")}
        except (OSError, ValueError, AttributeError):
            pass
    return out


def needs_approval(run, proj):
    """Why the run is not in the tier "auto": [] = debug_agent may start it on its own."""
    if run["merge"] == "list":              # compiles and runs nothing
        return []
    why = []
    if run["unclear"]:
        why.append("'%s' is not written out" % run["unclear"])
    if run["target"]:
        why.append("regression %s" % run["target"])
    if run["cm"]:
        why.append("coverage -cm")
    if run["level"] != "rtl":
        why.append("level %s" % run["level"])
    if run["dpo"]:
        why.append("-dpo %s" % run["dpo"])
    if not run["target"]:
        cases = set(run["cases"])
        for mod, known in sorted(_module_cases(proj).items()):
            hit = cases & known
            if len(hit) > 1 and 2 * len(hit) > len(known):
                why.append("%d of the %d cases of %s" % (len(hit), len(known), mod))
    return why


def covers(grant, run, proj):
    """The approved run g covers the run: the same target or cases of it, nothing beyond the approval."""
    g = grant
    if run["unclear"] or run["level"] != g["level"] or run["dpo"] != g["dpo"] or (run["cm"] and not g["cm"]) \
            or (run["merge"] and run["merge"] != g["merge"]):
        return False
    if run["target"]:
        return run["target"] == g["target"]
    if not g["target"]:
        return set(run["cases"]) <= set(g["cases"])
    if g["target"].startswith("-m "):
        mod = g["target"][3:]
        return set(run["cases"]) <= _module_cases(proj, mod).get(mod, set())
    return True


def state_file(proj):
    return os.path.join(proj, ".claude", "state", "vcs_access.json")


def load(proj):
    """The grants that have not expired."""
    try:
        with open(state_file(proj), encoding="utf-8") as f:
            return [g for g in json.load(f).get("grants") or [] if g.get("until", 0) > time.time()]
    except (OSError, ValueError, AttributeError):
        return []


def granted_run(grant):
    calls = flow_runs(grant.get("run") or "")
    return parse_run(calls[0][1]) if calls else None


def blocked(cmd, agent, proj):
    """The reason to block this Bash command of a sub-agent, or ''."""
    for prog, args in _programs(cmd):
        if re.match(r"^python[\d.]*$", prog) and args:
            args = [a for a in args if not a.startswith("-")] or [""]
            prog, args = os.path.basename(args[0]), args[1:]
        if prog in ("vcs_access.py", "rtl_access.py", "review_access.py") and {"grant", "revoke"} & set(args):
            return "%s: grants are recorded by the leader after the user approved, never by a sub-agent (%s)." % (prog, agent)
    for flow, args in flow_runs(cmd):
        if agent != "debug_agent":
            return ("%s may not start %s: debug_agent runs every simulation, oEDA and VCS.\n"
                    "End with the handover in your report: cases, what each must show, what changed." % (agent, flow))
        if flow != "wsim":
            continue
        run = parse_run(args)
        why = needs_approval(run, proj)
        if not why:
            continue
        grants = load(proj)
        if any(covers(g, run, proj) for g in map(granted_run, grants) if g):
            continue
        return ("this wsim run needs the user's approval (%s) and no grant covers it.\nactive grants: %s\n"
                "Do not split it into single cases. Put the run into the report as a proposal with the content "
                ".claude/skills/sim-flow/vcs.md \"Who may start what\" asks for; the leader asks the user."
                % ("; ".join(why), " | ".join("%s: %s" % (g["task"], g["run"]) for g in grants) or "none"))
    return ""


# ---------------------------------------------------------------- the leader's commands

def _save(proj, grants):
    os.makedirs(os.path.dirname(state_file(proj)), exist_ok=True)
    with open(state_file(proj), "w", encoding="utf-8") as f:
        json.dump({"grants": grants}, f, indent=2, ensure_ascii=False)
        f.write("\n")


def main():
    proj = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # verify/
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("list")
    g = sub.add_parser("grant")
    g.add_argument("--task", required=True, help="dispatch id, also used to revoke")
    g.add_argument("--run", required=True, help='the approved command, e.g. "wsim -m <mod>"')
    g.add_argument("--reason", required=True)
    g.add_argument("--hours", type=float, default=24)
    r = sub.add_parser("revoke")
    r.add_argument("--task")
    r.add_argument("--all", action="store_true")
    a = ap.parse_args()
    grants = load(proj)
    if a.cmd == "list":
        for x in grants:
            print("%-10s until %s  %s | %s" % (x["task"], time.strftime("%Y-%m-%d %H:%M", time.localtime(x["until"])), x["run"], x["reason"]))
        print("%d active grant(s)" % len(grants))
    elif a.cmd == "grant":
        calls = [args for flow, args in flow_runs(a.run) if flow == "wsim"]
        if len(calls) != 1:
            sys.exit('ERROR: --run must be one wsim command line, e.g. "wsim -m <mod>"')
        run = parse_run(calls[0])
        if run["unclear"]:
            sys.exit("ERROR: --run: write '%s' out" % run["unclear"])
        if not needs_approval(run, proj):
            sys.exit("no grant needed: debug_agent may start this run on its own")
        if run["target"].startswith("-m ") and run["target"][3:] not in _module_cases(proj, run["target"][3:]):
            sys.exit("ERROR: --run: no json/case/%s.json" % run["target"][3:])
        grants.append({"task": a.task, "run": a.run, "reason": a.reason, "until": int(time.time() + a.hours * 3600),
                       "approved": datetime.date.today().isoformat()})
        _save(proj, grants)
        print("granted for task %s: %s" % (a.task, a.run))
        if run["cm"] and run["target"] and not run["merge"]:
            print("note: no -cm_merge mode - wsim stops when the cases have several compile configurations (vcs.md \"Merge mode\")")
    elif a.cmd == "revoke":
        keep = [] if a.all else [x for x in grants if x["task"] != a.task]
        _save(proj, keep)
        print("revoked %d grant(s)" % (len(grants) - len(keep)))
    else:
        ap.print_help()
        sys.exit(2)


if __name__ == "__main__":
    main()
