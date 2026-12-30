# Config keys of `script/uvm_env_config_template.json`

Home of the config keys. The generator enforces the rules (`config_errors` in `gen_uvm_env.py`); `python3 script/env_tools/config_view.py -c <cfg>` runs the same check and draws the levels. `gen_uvm_env.py --gcfg -o <dir>` writes an example config with one module per typical combination to `<dir>/script/`; it never replaces an existing config.

The config records a decision of the user: every change needs their approval first (`docs/framework/approvals.md`).

## Top level

| Key | Meaning and rules |
|---|---|
| `project_name` | names the system top and the sequence library; belongs to `/new-project`, never changed here |
| `seq_name`, `test_name`, `env_name` | fixed (`base`, `base`, `top`): other files and tools rely on these names |
| `has_top_if_cfg` | `true` generates the top interface `env/top_if.sv` and `env/top_if_pc.sv` (top signals, SVA, coverage). Without it a file added by hand is not compiled |
| `enable_ral` | one chip register model. `false` requires `enable_ral: false` and `adapter_type: ""` in every module. `true` anywhere needs the register-table CSV (`.claude/rules/ral.md`) |
| `ral_frontdoor` | the module whose UVC carries register access at system level: `top_env` wires its adapter and sequencer onto the chip map. It needs `adapter_type` and `is_active: true`. Empty = backdoor / hdl_path only |
| `ral_hdl_path_root` | backdoor root of the chip model (default `tb_top`), set at the system bring-up: the hierarchy the HdlPath entries of the register table are relative to - usually the DUT instance, or the path of a TB model that stands in for the register file |
| `subsystems` | list of subsystem entries, see below |
| `modules` | list of module entries, see below |

## Module entry

| Key | Default | Meaning and rules |
|---|---|---|
| `name` | required | lower-case identifier; prefix of all classes and files |
| `desc` | - | one line naming the main verification task; shown in the diagrams |
| `has_tb_top` | required | `true` = the module has a block level: base pair, block top, block filelist, block smoke case. Not for a module that has the project's name |
| `is_active` | required | the driver of the UVC at **system level** (`drv_is_active` in `top_env`): `true` drives, `false` monitors only. A block test always drives; a subsystem follows its `drive` list |
| `has_interface` | `true` | the base tests and sequences fetch the module's vif from the config db |
| `has_config` | `true` | `base_test` creates and randomizes the module's cfg object, the base sequence fetches it |
| `enable_ral` | `true` | the block-level files wire the register model; `false` leaves it out |
| `adapter_type` | `""` | non-empty (e.g. the bus name) generates the `reg2<bus>` adapter; requires `enable_ral: true` |

## Subsystem entry

| Key | Default | Meaning and rules |
|---|---|---|
| `name` | required | lower-case identifier, unique across subsystems, modules and the project name |
| `members` | required | modules of the config; a module belongs to one subsystem at most |
| `drive` | all members | the members that receive stimulus from outside; the others stay monitor-only. Members only |
| `ral_frontdoor` | the only member with an adapter if it drives, else none | the drive member whose adapter carries register access. Must be set when two or more members have an adapter; needs top-level `enable_ral` |
| `desc` | - | one line with the purpose |
