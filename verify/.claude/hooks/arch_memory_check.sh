#!/bin/bash
# PreToolUse(Bash) hook. Reminds Claude to evaluate the module-state documents when
# module-defining files change. The main session edits only after the user confirms; the two
# agents that own the state documents sync them inside their approved dispatch.
# Fires once per distinct state and recipient (hash kept in .git/), not on every command.
# Module NAMES appear in no instruction file (maintenance.md R1: the add-test-case skill
# reads json/module.json), so only the state documents need a matching update.

# verify/ root = two levels above this script, so it works wherever Claude was launched
VERIFY="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
FILES="script/uvm_env_config_template.json json/module.json script/env_tools/gen_uvm_env.py"
GITDIR=$(git -C "$VERIFY" rev-parse --absolute-git-dir 2>/dev/null)
BASE="${GITDIR:-$VERIFY}/arch_memory_hook"
STATE="$BASE.state"

# Who runs the command: a call with agent_id comes from a sub-agent (same test as path_guard).
# Quotes inside the command text are escaped in the JSON, so they never match.
INPUT=""
[ -t 0 ] || INPUT=$(cat)
AGENT=""
if printf '%s' "$INPUT" | grep -Eq '[{,][[:space:]]*"agent_id"[[:space:]]*:[[:space:]]*"[^"]'; then
  AGENT=$(printf '%s' "$INPUT" | grep -Eo '[{,][[:space:]]*"agent_type"[[:space:]]*:[[:space:]]*"[A-Za-z0-9_-]+"' | head -1 | sed 's/.*"\([A-Za-z0-9_-]*\)"$/\1/')
  case "$AGENT" in
    json2env_agent|spec2json_agent) STATE="$BASE.$AGENT.state" ;;
    *) exit 0 ;;    # not their documents; the reminder stays for the main session
  esac
fi

# No commit yet, or verify/ not tracked: there is nothing to compare with. Say so once instead
# of staying silent.
if [ -n "$GITDIR" ] && [ -z "$AGENT" ] && ! git -C "$VERIFY" cat-file -e "HEAD:./CLAUDE.md" 2>/dev/null; then
  [ "$(cat "$STATE" 2>/dev/null)" = "no-commit" ] && exit 0
  echo "no-commit" > "$STATE"
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","additionalContext":"%s"}}\n' "verify/ is not committed to git yet: a regeneration cannot be taken back and the module-state reminder (maintenance.md R2) cannot compare. Tell the user once and propose the first commit; do not commit without approval."
  exit 0
fi

# uncommitted changes to the module-defining files (vs HEAD)
diff=""
[ -n "$GITDIR" ] && diff=$(git -C "$VERIFY" diff HEAD -- $FILES 2>/dev/null)

if [ -z "$diff" ]; then
  rm -f "$BASE.state" "$BASE".*.state
  exit 0
fi

cur=$(printf '%s' "$diff" | cksum | cut -d' ' -f1,2)
[ "$(cat "$STATE" 2>/dev/null)" = "$cur" ] && exit 0
echo "$cur" > "$STATE"

changed=$(git -C "$VERIFY" diff HEAD --name-only -- $FILES | tr '\n' ' ')
msg="Architecture sync reminder: uncommitted changes in module-defining files: ${changed}. If modules were added or removed, evaluate whether these need a matching update (paths relative to verify/): (1) docs/memory/arch_memory.md - the §0 module table and the §2 open-gap list; (2) docs/modules/<mod>.md for added/removed modules (maintenance.md R2). Instruction files (add-test-case skill, CLAUDE.md, rules) carry no module names (maintenance.md R1) and need no change. "
if [ -n "$AGENT" ]; then
  msg="${msg}Sync the rows your dispatch covers within the same change and list them in your report; anything beyond the dispatch goes into the report only. If no change is needed, say why in the report."
else
  msg="${msg}Present the evaluation to the user first and get confirmation before editing any file; if no change is needed, briefly state why."
fi
printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","additionalContext":"%s"}}\n' "$msg"
