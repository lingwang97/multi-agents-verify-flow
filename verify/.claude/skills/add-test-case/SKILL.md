---
name: add-test-case
description: Scaffold a new UVM test case (test class + sequence class + JSON case entry) for a module of this verify environment, system-level, block-level or subsystem-level. Use when asked to create, add, generate, or scaffold a test case for any module or subsystem listed in json/module.json.
---

# Add Test Case

Generates a new leaf test case for one module (or one subsystem, `--level subsys`), synchronizing the three places a test case lives: the `test/` class, the `seq/` class and the `json/case/<mod>.json` entry - following this repo's inheritance rules and naming convention. The valid modules are the keys of `json/module.json` (every `--guvc` merges new modules into it; subsystem case files join the same map), so this skill needs no change when modules or subsystems are added or removed. What level to choose, how the classes work and what the JSON keys mean: `.claude/skills/env-dev/test-case.md`.

Paths below are relative to `verify/` (the "verify root").

## Run this — the driver

```bash
python3 ${CLAUDE_SKILL_DIR}/add_test_case.py \
  --module <mod> \
  --function <short_scenario_name> \
  --level <system|block|subsys> \
  [--stage1 true|false] [--stage2 true|false] [--smoke true|false] [--full true|false] \
  [--iteration N] [--codecoverage true|false] \
  [--macro-opt "+EXTRA_DEFINE"] [--plusargs-opt "+EXTRA_PLUSARG"]
```

Examples:

```bash
# system-level
python3 ${CLAUDE_SKILL_DIR}/add_test_case.py \
  --module <mod> --function toggle_check --level system --stage1 true --smoke true

# block-level (the module needs its block base pair - see "What it writes")
python3 ${CLAUDE_SKILL_DIR}/add_test_case.py \
  --module <mod> --function reg_access --level block --stage2 true --iteration 4

# block-level with an extra compile define for this case only
python3 ${CLAUDE_SKILL_DIR}/add_test_case.py \
  --module <mod> --function wait_states_block --level block --macro-opt "+<EXTRA_DEFINE>"

# subsystem-level (<ss> is a 'subsystems' entry of the config; needs its subsys base pair)
python3 ${CLAUDE_SKILL_DIR}/add_test_case.py \
  --module <ss> --function ping_pong_subsys --level subsys --stage2 true
```

The script prepends `+<MOD>_BLOCK_TEST` to a block-level `VCS_MACRO_OPT` itself (`+<SS>_SUBSYS_TEST` for subsystem level), so `--macro-opt "+X"` gives `+<MOD>_BLOCK_TEST+X`.

## What it writes

| Level | Test class into | Sequence class into | Sequence starts on |
|---|---|---|---|
| system | `test/<mod>_test.sv` | `seq/<mod>_seq.sv` | `vseqr_h.<mod>_seqr_h` |
| block | `test/<mod>_block_base_test.sv` | `seq/<mod>_block_base_seq.sv` | `<mod>_env_h.vseqr_h` |
| subsys | `test/<ss>_subsys_base_test.sv` | `seq/<ss>_subsys_base_seq.sv` | the sequencer of the first member; change it by hand when the scenario needs another one |

- The classes are `<mod>_<function>_test` / `<mod>_<function>_seq`, derived from the base pair of the level, and the JSON key is the test class. The files exist and are compiled already: no new file, no filelist or include edit.
- Block and subsystem level need their base pair (config `has_tb_top: true`, or a `subsystems` entry); which modules have a block level: arch_memory §0.
- Existing classes or keys are never overwritten: a second run with the same names fails, and an error leaves all files unchanged.

## After running

`body()` of the new sequence is a `// TODO: real stimulus...` stub: fill it in, and whatever the case needs in the UVC (`.claude/skills/env-dev/SKILL.md`, with the definition of done). A case that runs clean proves nothing while the scoreboard compares nothing. In the agent flow the case then goes to debug_agent, which runs every simulation; by hand, from the repo-root `sim/`: `./wsim_oeda -c <mod>_<function>_test`.

## Gotchas

- **Follow the module's naming**: if its block tests are called `<mod>_<fp>_block_test`, pass `--function <fp>_block`; subsystem tests `--function <fp>_subsys`. Helpers and quirks of a module: `docs/modules/<mod>.md`.
- **`stage1` / `stage2` exclude each other by default**: if you pass one, the script sets the other to the opposite. Pass both to put a case into both groups.
- **The JSON file is rewritten** with 4-space indent: same content, other formatting.
- **Placement is always top level**: after the last class of the file, or just before the closing `` `endif `` of a file-level include guard. A class inside an `` `ifdef OPEN_EDA `` block or inside another class compiles but never registers with the factory (`BDTYP` / `INVTST` at run time).

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ERROR: --module must be a module of json/module.json` | module not in the generated index | check the name; a new module needs the config + `--guvc` first (json2env_agent) |
| `ERROR: Module '<mod>' has no block-level base yet` | `--level block` for a module without block support | regenerate with `has_tb_top: true` (json2env_agent), or use `--level system` |
| `ERROR: Subsystem '<ss>' has no subsys base yet` | `--level subsys` for a name that is a module, or a subsystem whose base pair is not generated yet | pass the subsystem's name from the config `subsystems` entry; regenerate with `--guvc` (json2env_agent) |
| `ERROR: Cannot find the member env-create lines in <file>` | the target name is a module, not a subsystem (its `<mod>_subsys_base_test.sv` was hand-created) | use the config `subsystems` entry's name, or `--level block`/`system` |
| `ERROR: Class <name> already exists in <file>` | re-ran with the same `--module`/`--function`/`--level` | pick a different `--function`, or edit the existing test |
| `ERROR: Test key <name> already exists in <json file>` | same, JSON side | same fix |
| `ERROR: --function must be an identifier fragment...` | spaces, hyphens, or a leading digit | use `snake_case`, e.g. `write_read` |
| `ERROR: Cannot place a new class at top level of <file>` | the file ends inside an open class or an open `` `ifdef `` (hand edit left it unbalanced) | close the open `endclass` / `` `endif `` in that file, then rerun - nothing was written |
| Test compiles but the run fails with `BDTYP` / `INVTST` | the class sits inside another class or an `` `ifdef `` branch (hand edit or an older scaffold) | move the class out to the end of the file, after the base class's `endclass` |
