#!/usr/bin/env python3
"""review_access.py - leader-side helper for the review grants (.claude/skills/lead-flow/SKILL.md "Review").

  list                                    the active grants
  grant --task T --scope S --reason R [--hours N]
                                          record a review the user approved (one dispatch only; S = module,
                                          subsystem or the named checks; expires after N hours, default 24)
  revoke --task T | --all                 remove grants (do it when the report is back)

Without an active grant path_guard.py blocks every tool call of review_agent it sees, so no report is written.
The scope is for the leader and the record; the hook does not compare it with what is read.
Grants live in .claude/state/review_access.json. Only the leader (main session) may run grant / revoke -
path_guard blocks them for sub-agents. Python 3.6+.
"""
import argparse
import datetime
import json
import os
import sys
import time


def state_file(proj):
    return os.path.join(proj, ".claude", "state", "review_access.json")


def load(proj):
    """The grants that have not expired."""
    try:
        with open(state_file(proj), encoding="utf-8") as f:
            return [g for g in json.load(f).get("grants") or [] if g.get("until", 0) > time.time()]
    except (OSError, ValueError):
        return []


def blocked(agent, proj):
    """The reason to block a tool call of this sub-agent, or ''."""
    if agent != "review_agent" or load(proj):
        return ""
    return ("review_agent has no approval for this review: every review is approved by the user first.\n"
            "Stop now, write no report, and tell the leader that the grant is missing "
            "(.claude/skills/lead-flow/SKILL.md \"Review\").")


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
    g.add_argument("--scope", required=True, help="module, subsystem or the named checks")
    g.add_argument("--reason", required=True)
    g.add_argument("--hours", type=float, default=24)
    r = sub.add_parser("revoke")
    r.add_argument("--task")
    r.add_argument("--all", action="store_true")
    a = ap.parse_args()
    grants = load(proj)
    if a.cmd == "list":
        for x in grants:
            print("%-10s until %s  %s | %s" % (x["task"], time.strftime("%Y-%m-%d %H:%M", time.localtime(x["until"])), x["scope"], x["reason"]))
        print("%d active grant(s)" % len(grants))
    elif a.cmd == "grant":
        grants.append({"task": a.task, "scope": a.scope, "reason": a.reason, "until": int(time.time() + a.hours * 3600),
                       "approved": datetime.date.today().isoformat()})
        _save(proj, grants)
        print("granted review for task %s: %s" % (a.task, a.scope))
    elif a.cmd == "revoke":
        keep = [] if a.all else [x for x in grants if x["task"] != a.task]
        _save(proj, keep)
        print("revoked %d grant(s)" % (len(grants) - len(keep)))
    else:
        ap.print_help()
        sys.exit(2)


if __name__ == "__main__":
    main()
