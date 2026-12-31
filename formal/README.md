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
The table maps the current [compiler](../rattle_s3.py) and [ELF and host
checks](../verify.py) to the proofs. The [checked emitter](https://github.com/craigknott/rattle-esp32s3/tree/a857d5b8ce28c01d58b78bcdbd9bd34c84452199)
uses explicit `mov.n` and no-transform directives. The earlier, unvalidated
assembly at the scope confirmation commit will fail the current text check.

| Source path | Lean definitions and checks |
| --- | --- |
| `rattle_s3.py:45–73` | `Arg` refers to either parameter or any byte literal. `Arg.reg`, `Arg.load` and `pair` choose input and temporary registers. |
| `rattle_s3.py:75–84` | `Test.holds` evaluates the source predicate. `branch_correct` covers inversion, exchanged operands and 32-bit unsigned comparison. |
| `rattle_s3.py:86–94` | `result_correct` proves the actual return value for every result form, including aliasing and two literals. |
| `rattle_s3.py:96–125` | `lower_correct` composes both arms. `compile_correct` includes both low-byte extractions and permits arbitrary high bits. |
| `rattle_s3.py:104–120` | `result_bound`, `compile_bound`, `within_depth` and `returns_in_ten` prove return with the correct value in at most ten modeled instructions. |
| `verify.py:124–137` | `max_spec` and `mask_spec` specialize the result to unsigned maximum and the conditional XOR or remainder operation. |
| `rattle_s3.py:132–148` | [Main.lean](lean/Main.lean) passes each source and candidate to [Checked.lean](lean/Checked.lean). The `certified` theorem connects `parse`, `assembly` and `encode` to `returns_in_ten`. |
| `verify.py:28–89` | `check_bytes`, `check_forms` and `check_code` compare actual ELF bytes to `encode`. The `displacement` theorem bounds the offset of each branch. |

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

## Translation validation

`python3 rattle_s3.py --checked examples/max.rt -o .build/max.S` runs the
proof audit and the [Lean validator](lean/Main.lean) before writing assembly.
Create `.build` first if needed. `make firmware` uses checked mode for both
functions. `make verify` additionally requires the SDK and emulator.
Every nonempty `certify` batch runs `sh formal/verify.sh` before invoking
the validator. This includes direct invocations of `verify.py`. A failed
audit stops the batch even when a previously built validator exists.
The plain CLI and the Python `compile_source` function remain unchecked.

[Checked.lean](lean/Checked.lean) parses raw source independently of Python.
Its `parse` function is the executable definition of the supported grammar.
It resolves the two parameter names to typed arguments and recognizes the
optional clause syntactically. `assembly` renders the instruction tree,
including symbol names, register choices, branches, labels and directives.

`certified` proves that if `certify source text = some bytes`, then there is
a parsed name and body for that source, the complete assembly equals the
rendering of the compiled body, the bytes equal its modeled encoding, and
the compiled body returns the source result for **all** initial register
values within ten steps. This checks each successful translation. It does
not prove completeness of the Python parser, equivalence of the two parsers
on rejected inputs, or agreement with all upstream Rattle semantics.

The instruction and byte definitions are assumptions about Xtensa, based
on the [S3 opcode tables][tables] and [instruction semantics][semantics] in
Espressif's emulator. The model uses 16-bit `mov.n` and `retw.n` and 24-bit
forms for the other operations. The compiler brackets the code with
`.begin no-transform` and `.end no-transform` to prevent assembler rewrites.
For instance the assembler can replace `or a2, a2, a2` with `nop.n`.
`displacement` proves that the modeled branch offset fits a positive signed
byte and lands immediately after the fall-through arm. The base is the
branch address plus four and the branch itself occupies three bytes.

The build-time `#guard` examples exercise parsing of the actual fixture files,
the mapping to `maxBody` and `maskBody`, and acceptance of the maximum
function. These are executable witnesses. They are separate from the
kernel-checked theorems. Both fixture files are declared as inputs to the
`Checked` library in [lakefile.toml](lean/lakefile.toml). Changing either
file forces Lake to recheck the witnesses even on an incremental build.

[verify.py](../verify.py) compares the entire symbol range with Lean's
encoding in both relocatable and linked ELF files for the two fixtures.
It also checks 404 relocatable functions spanning the operators, operand
placements and every literal value. Only the batched probes rename local
labels to avoid collisions. The linked fixtures run in QEMU on all input
pairs. The probes have no execution or hardware claim.

| Additional injected fault | Observation |
| --- | --- |
| Replace the source-to-assembly equality test with an always-true condition | The `certified` proof failed. |
| Use an offset one byte too large for arms longer than four bytes | The `displacement` proof failed even though the maximum fixture was unchanged. |
| Change the condition, remove a high-bit mask, rename the export or append assembly | The translation checker rejected the mismatches. |
| Flip a branch displacement bit in a memory copy of the linked ELF | The byte comparison rejected it. |

The trust boundary includes the source semantics, rendering and encoding
definitions, Lean's kernel and executable toolchain, build and file handling,
ELF extraction and the correspondence of modeled operations with hardware.
No theorem decodes arbitrary machine code, proves the linker, or extends
through the caller, interrupts, bootloader or SDK. A full Rattle proof would
also need an upstream-compatible frontend, MIR lowering and target refinement.

[tables]: https://github.com/espressif/qemu/blob/esp-develop-9.2.2-20260417/target/xtensa/core-esp32s3/xtensa-modules.inc.c
[semantics]: https://github.com/espressif/qemu/blob/esp-develop-9.2.2-20260417/target/xtensa/translate.c
