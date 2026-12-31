# Fault injection: simulate the fault instead of reading

Reading shows most false passes. For a check that reading cannot settle, let `wsim_oeda` give the testbench a wrong value and see whether a `UVM_ERROR` comes. The DUT is not touched. Part of the approved review stage only, and oEDA only: `wsim` refuses the option.

```bash
./wsim_oeda -c <case> +UVM_INJECT=<mod>.mon:field:all:<field>:<hex> +UVM_INJECT=<mod>.mon:drop:2 [...]
```

One case per call, any number of faults: the case runs once without a fault and once per fault, all with the same seed and one build (`-j` for more at a time). The result is `sim/inject_scratch_<case>_<timestamp>/inject.txt`; no passrate, coverage or progress tool reads that directory.

| Fault | What happens | Who should notice |
|---|---|---|
| `<mod>.mon:field:<n>:<field>:<hex>` | the item the monitor sends has a wrong value | scoreboard, reference model, scoreboards of the subsystem or system |
| `<mod>.mon:drop:<n>` | the item is not sent | a check for missing transfers, leftover queue entries |
| `<mod>.mon:dup:<n>` | the item is sent twice | a check for extra transfers |
| `<mod>.rsp:field:<n>:<field>:<hex>` | the driver returns a wrong value to the sequence | a check inside a sequence (direct test), register reads through the front door |

`<n>` counts from 1 per monitor or driver, or is `all`. A field is named as in the item class, also `q[0]`.

## Choosing the faults (review_agent)

- Start from the feature point: the fault that violates it, at the side where its check sits. A check in the scoreboard: `mon`. A check in a sequence: `rsp`. One fault per row of the matrix is normally enough.
- `field` with `all` first: it shows whether the check reacts at all. Take a value that is never right, for a one-bit field the opposite of what the case expects.
- One `drop` per scoreboard that has to notice missing transfers.
- `dup` only where the specification asks for exactly one transfer: a scoreboard that compares a repeated read again and finds it right has no gap.
- Take the shortest passing case that covers the point.

## Reading the result

| `verdict` | Meaning |
|---|---|
| `caught` | the run failed. It counts for the row only when `by` names the check of that row; another line means another check noticed it |
| `not caught` | a false pass, if the fault really violates the feature point: P0 |
| `not applied` | says nothing about the check: `<n>` is larger than the number of items, the field has no `` `uvm_field_* `` line or already had the value, or the module lacks the two injection lines (below) |
| `no verdict` | the case fails without a fault too, or does not build |

A verdict belongs to the feature point, not to the case: a direct test need not notice what the scoreboard checks, and the other way round.

## Running them (debug_agent, `mode: inject`)

- Run the list of the task as it is, change no file of the environment and no check. Correct only a fault that was `not applied` (another `<n>`, the right field name) and say so.
- A dropped item can make a case wait forever: `timeout 600 ./wsim_oeda ...`.
- Return the content of every `inject.txt` with its path. The judgement is review_agent's.

## Limits

- It shows that a deviation is reported, not that the expected value fits the specification: that stays with the reader.
- Not reached: assertions, a monitor that samples wrongly, checks on `vif` signals, waiting for an interrupt, timeouts, back-door reads, transfers that come too late. Such a row stays `open` when reading cannot settle it.
- The module needs the generated lines `fault_port #(<mod>_item)::make(...)` in its monitor and `fault_inject::rsp(...)` between `do_drive` and `item_done` in its driver.
