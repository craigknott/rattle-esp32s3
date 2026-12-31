# ESP32-S3 compiler verification

## Confirmed properties

On 2026-12-30 the user confirmed the following scope for the compiler at
[`f40fddb`](https://github.com/craigknott/rattle-esp32s3/tree/f40fddb15390e320c1637a2dd129c6bef41774af).

- **Safety** — Every function in the supported two-`u8` subset returns the
  source result as a zero-extended byte under the modeled Xtensa instructions.
  Both arguments range over all 256 byte values, with arbitrary high bits
  in their 32-bit registers and arbitrary initial scratch registers.
- **Termination** — Execution reaches a return for every such function and input.
  There are no concurrent actions or clock assumptions. The call frame and
  register window work, and no faults or interrupts intervene.
- **Connection to firmware** — Check the actual compiler output and the linked
  functions used by the Arduino C ABI harness. Treat the instruction semantics
  and their correspondence with the ESP32-S3 as assumptions.

This scope excludes upstream AnTT, the full Rattle language, the SDK and hardware
proofs. A syntactic contract is not an AnTT verdict.

The verification runner is an unmodified copy of the
[public formal-verification template](https://github.com/craigknott/agents/blob/91abba12e217f39e8ca5c80642bdd6e8e9867a2a/skills/formal-verification/assets/verify.sh).
The manifest selects only Lean. The project uses Lean 4.36.0 with no external
Lean packages.

## Checked model

Run `make formal` with elan on `PATH` or in `~/.elan/bin`. The pinned toolchain
is `leanprover/lean4:v4.36.0`. From the repository root the underlying build is
`(cd formal/lean && lake build --wfail)`. The runner also requires every theorem
to have a matching axiom report, rejects unchecked declarations and fails when
a project module is omitted. Only `propext`, `Classical.choice` and `Quot.sound`
are allowed. No Mathlib or native proof evaluation is used.

[Model.lean](lean/Model.lean) defines the source semantics and a small register
machine separately. The source has byte values, three bitwise operations and
six unsigned comparisons. The machine has 32-bit registers, explicit writes,
a fall-through and a taken branch, and a return. Each code path ends in
`retw.n`. A fuel-limited execution returns `none` when it runs out of steps.
The following locations refer to the compiler at the commit above.

| Source path | Lean definitions and checks |
| --- | --- |
| `rattle_s3.py:44–72` | `Arg` refers to either parameter or any byte literal. `Arg.reg`, `Arg.load` and `pair` choose input and temporary registers. |
| `rattle_s3.py:74–83` | `Test.holds` evaluates the source predicate. `branch_correct` covers inversion, exchanged operands and 32-bit unsigned comparison. |
| `rattle_s3.py:85–93` | `result_correct` proves the actual return value for every result form, including aliasing and two literals. |
| `rattle_s3.py:95–123` | `lower_correct` composes both arms. `compile_correct` includes both low-byte extractions and permits arbitrary high bits. |
| `rattle_s3.py:103–119` | `result_bound`, `compile_bound`, `within_depth` and `returns_in_ten` prove return with the correct value in at most ten modeled instructions. |
| `verify.py:82–84` | `max_spec` and `mask_spec` specialize the result to unsigned maximum and the conditional XOR or remainder operation. |

There is no sampling of programs or registers in these theorems. Inputs are
already in the callee's register window. `entry` counts as one step with no
effect on those four data registers and `retw.n` observes `a2`. The model
assumes stack space, correct register rotation, instruction semantics and a
working return address. It has no absolute PC, memory, exceptions, scheduling
or cycle costs. Ten instructions is a path length, not a runtime guarantee.

## Evidence against vacuity

The `longest` example loads two comparison literals and two result literals.
Nine steps give `none` and ten give 240. A maximum example passes
`0xffffff01` and 255 and returns 255. Removing the high bits matters.

In temporary copies, the following changes each failed the normal runner
and passed only when the manifest expected a violation.

| Fault | First failing proof |
| --- | --- |
| Lower `<` with `bltu` instead of `bgeu` to skip the first arm | `branch_correct` would require the two arms to agree when the first input is smaller. |
| Add a redundant third byte extraction in the prologue | `compile_bound` could no longer show ten steps, and the ten-step witness failed. |

The core theorem is about the typed `Body` and `Code` definitions. Relating
text, real assembly, object files and linked code to those definitions
requires additional validation.
