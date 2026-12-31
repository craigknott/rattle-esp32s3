# Rattle on ESP32-S3

This experimental compiler reads one heap-free Rattle function and emits native
Xtensa LX7 assembly. The [input](examples/max.rt) is the unchanged `max` example
from [Anthropic's Rattle guide][guide]. The Arduino harness calls the assembled
function through the ESP32-S3 windowed C ABI. In Espressif's QEMU, both `max`
and a second [bit-mask function](tests/mask.rt) matched independent host
references for **all 65,536 input pairs each**.

**Scope** — This is a standalone compiler for a small source subset. It has its
own parser and code generator. It does not run the upstream compiler, translate
through C or Rust, or interpret source on the device. A [local Lean
proof](formal/README.md) covers the modeled instruction sequence for every
supported function body. Checked builds validate the source and assembly,
then compare the actual fixture bytes with Lean's encoding in `make verify`.
There is no upstream `rattle --target` integration or AnTT check. Only the
emulator has been tested.

## Verify

`make test` runs the compiler tests with Python's standard library.
`make firmware` builds the checked functions and Arduino ELF with two jobs.
It needs PlatformIO and Lean. `make formal` builds the validator and checks
the proofs and axiom reports with Lean 4.36.0.
`make verify` runs the tests, proof checks and firmware build, inspects the
objects and linked calls, then boots a local
8 MiB image in QEMU. No board, serial device or upload step is needed.

The commands below are for macOS on Apple Silicon. Have
[elan](https://github.com/leanprover/elan), the Xcode command line tools,
uv, curl, tar, shasum and the [QEMU host libraries][qemu-docs] installed.
Allow about 4 GiB for a fresh build in addition to Lean. PlatformIO installs
the pinned SDK packages under
`.build/pio`, including a RISC-V ULP toolchain that these functions never use.
An empty-cache build and a build using installed copies of the same packages
produced identical `firmware.bin` files on the test host.

```sh
elan toolchain install leanprover/lean4:v4.36.0
mkdir -p .build
export UV_CACHE_DIR="$PWD/.build/uv-cache"
uv venv --python 3.12 .build/venv
uv pip install --python .build/venv/bin/python platformio==6.1.19
curl -fLsS -o .build/qemu.tar.xz \
  https://github.com/espressif/qemu/releases/download/esp-develop-9.2.2-20260417/qemu-xtensa-softmmu-esp_develop_9.2.2_20260417-aarch64-apple-darwin.tar.xz
echo 'bb8c15810565d3df1665dc34962430885e11bc95575b228fb44698146be1e9d6  .build/qemu.tar.xz' | shasum -a 256 -c - &&
  tar -xf .build/qemu.tar.xz -C .build
export QEMU="$PWD/.build/qemu/bin/qemu-system-xtensa"
make verify PYTHON=.build/venv/bin/python
```

On another POSIX host use the matching [Espressif QEMU archive][qemu] and
set `QEMU` to its executable, or put `qemu-system-xtensa` on `PATH`.
Check that `"$QEMU" -machine help` lists `esp32s3`. Keep its ROM files alongside
the installation. Other hosts have not been tested.

The last line of a successful run is

```text
PASS ESP32-S3 QEMU: max and mask each matched all 65,536 u8 pairs
```

### What runs

1. [The compiler](rattle_s3.py) generates `harness/max.S` and `harness/mask.S`.
   With `--checked` it only writes the candidate after the Lean validator
   independently parses the input and accepts the exact assembly text.
   Each leaf uses a 32-byte frame, extracts the low bytes of `a2` and `a3`,
   returns a zero-extended byte in `a2` and executes `retw.n`. Neither function
   calls a runtime or allocates. The Arduino runtime itself uses a heap.
2. [PlatformIO](platformio.ini) assembles the functions and links
   [Arduino setup](harness/main.cpp) into `.pio/build/s3/firmware.elf`.
   The S3 compiler defaults to the windowed ABI. The caller passes arguments in
   `a10` and `a11` across `call8` and reads the result from `a10`.
3. [The verifier](verify.py) compares every byte of each generated function in
   its object and linked ELF with Lean's predicted encoding. It also assembles
   404 additional probes and checks their bytes. It checks `elf32-xtensa-le`,
   symbol exports, absence of external dependencies in each generated
   object, and the actual calls,
   entries and returns in the linked disassembly. It merges the bootloader,
   partitions, OTA data and application with esptool. The pinned DIO flash
   configuration matters. The board's default QIO build failed during ESP-IDF
   flash initialization in this emulator before reaching `setup()`.
4. The harness sends two result bytes as hex for each ordered pair over the
   emulated UART. The host checks the row order, lengths and completion marker,
   then compares each result to Python's `max(x, y)` and
   `x ^ y if y & 128 else x % 128`. The verifier stops QEMU after the marker
   and fails if output is incomplete after 30 seconds. Reversing the unsigned
   branch in the compiler caused a mismatch at `(0, 1)`.

### Compile one function

After installing the SDK with `make firmware`, these commands isolate code
generation and assembly from the Arduino build.

```sh
tools=.build/pio/packages/toolchain-xtensa-esp32s3/bin/xtensa-esp32s3-elf
python3 rattle_s3.py --checked examples/max.rt -o .build/max.S
"$tools-gcc" -c .build/max.S -o .build/max.o
"$tools-readelf" -h .build/max.o
"$tools-objdump" -dr .build/max.o
"$tools-objdump" -d --disassemble=rattle_max .pio/build/s3/firmware.elf
```

Without `--checked` the CLI remains a Python-only assembly generator.
That path does not check the translation. Neither mode checks AnTT contracts.
The tested `rattle_max` is 18 bytes. The unsigned `bgeu` skips the
`mov.n a2, a3` when the first byte is at least the second. The exported
symbol is always `rattle_<name>` with C type `uint8_t (uint8_t, uint8_t)`.
This naming convention belongs to this compiler.

### Accepted source

```rattle
#[total]
pub fn max(x: u8, y: u8) -> u8
    ensures { result ≡ specs.larger x y }
{
    if x < y { y } else { x }
}
```

- One function with the signature above, with distinct parameter names.
  Names start with a lowercase ASCII letter and contain lowercase letters,
  digits or underscores. Rattle keywords are excluded.
- The optional `ensures` clause accepts the shape shown, with any supported
  specification name and both parameters in declaration order. The compiler
  checks only that shape. It never resolves `specs`, checks for AnTT name
  conflicts such as a parameter named `result`, or proves `#[total]`.
- A value is a parameter or a decimal byte literal without leading zeros.
  A result is one value or two values joined by `&`, `|` or `^`. The body
  is one result or a single `if` / `else` choosing between results. Conditions
  compare two values with `<`, `<=`, `>`, `>=`, `==` or `!=`.
- No calls, arithmetic, comments, locals, nesting, pointers, other types,
  crates, standard library or general AnTT expressions. Unsupported syntax
  fails compilation. The subset parser is not an upstream validity checker.

## Proof boundary

The [local proof](formal/README.md) covers every supported typed function
body under explicit Xtensa instruction semantics. It proves a zero-extended
result equal to source evaluation within ten instructions, even when the
upper argument bits are arbitrary. A second theorem connects every accepted
source and assembly pair to that model. This is translation validation.
The independent Lean parser defines the accepted source semantics. The proofs
do not establish that Python accepts every valid input or that the processor
implements the instruction and encoding definitions. See the
[assumptions and mutation results](formal/README.md#translation-validation).

Upstream [checks contracts over MIR][rattle], its intermediate representation.
Source-to-MIR correctness is trusted. The [guide example][guide] comes from
a larger crate with a [specification][spec] and a [proof term][proof].
A successful upstream check would concern that crate's MIR under its target
assumptions. No such check was run here.

The [backend refinement theorem][refinement] connects eligible, verified MIR
to executions on a model of x86-64 Linux. It excludes foreign code. Even
upstream's [conditional foreign-code verdict][ffi] concerns MIR under axioms
and refuses `extern "C" fn` exports. It supplies **no guarantee** for this
parser, Xtensa instructions, ABI, link, firmware, emulator or hardware.
The exhaustive comparisons cover two compiled functions on this emulator.
They say nothing about arbitrary inputs to the compiler, timing or peripherals.

Extending that proof chain would require integrating a target-specific MIR
layout and lowering, modeling the Xtensa machine and execution environment,
and proving refinement through instruction encoding, linking and the ABI
boundary with explicit assumptions about the foreign runtime.

## Tested versions

| Component | Version |
| --- | --- |
| Rattle source and documentation | [`3237c1496bb7566637d2bacf51c67d8c984d4e56`][guide] |
| Host | macOS 27.0.1 arm64, Python 3.12.13, uv 0.13.13 |
| Proofs | Lean 4.36.0, no external Lean dependencies |
| PlatformIO | Core 6.1.19, pyelftools 0.33, Espressif 32 6.9.0, SCons package 4.40801.0 |
| SDK | Arduino-ESP32 2.0.17 (ESP-IDF 4.4.7), `esp32-s3-devkitc-1` |
| Cross tools | GCC 8.4.0 esp-2021r2-patch5, GNU binutils 2.35.1.20201223, esptool 4.5.1 |
| Emulator | Espressif QEMU 9.2.2 `esp_develop_9.2.2_20260417`, machine `esp32s3` |

The [upstream bootstrap][rattle] requires AVX2 x86-64 Linux and documents
32 GiB RAM and four to six hours on 12 cores. This standalone path avoids
that bootstrap on the arm64 host. See [the example notice](examples/NOTICE)
and [Apache license](examples/LICENSE) for the upstream excerpt.

[guide]: https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/GUIDE.md#L55-L60
[rattle]: https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/README.md
[spec]: https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/tests/programs/separate/a/specs/Lib.antt
[proof]: https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/tests/programs/separate/a/proofs/Lib.antt
[refinement]: https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/refinement/README.md
[ffi]: https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/abi/ffi/README.md#what-is-proved
[qemu]: https://github.com/espressif/qemu/releases/tag/esp-develop-9.2.2-20260417
[qemu-docs]: https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/api-guides/tools/qemu.html#prerequisites
