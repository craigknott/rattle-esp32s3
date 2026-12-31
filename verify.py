import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
from itertools import product
from pathlib import Path

from elftools.elf.elffile import ELFFile

from rattle_s3 import certify, compile_source


PACKAGES = Path(".build/pio/packages")
TOOLS = PACKAGES / "toolchain-xtensa-esp32s3/bin"
BUILD = Path(".pio/build/s3")
IMAGE = Path(".build/s3.bin")


def tool(name, *args):
    binary = TOOLS / f"xtensa-esp32s3-elf-{name}"
    return subprocess.check_output([binary, *args], text=True)


def check_bytes(elf, symbol, expected):
    symbols = elf.get_section_by_name(".symtab").get_symbol_by_name(symbol) or []
    if len(symbols) != 1 or symbols[0]["st_info"]["type"] != "STT_FUNC":
        raise SystemExit(f"Expected a unique function {symbol}")
    func = symbols[0]
    section = elf.get_section(func["st_shndx"])
    offset = func["st_value"] - section["sh_addr"]
    end = offset + func["st_size"]
    if not section["sh_flags"] & 4 or offset < 0 or end > section["sh_size"]:
        raise SystemExit(f"Invalid executable range for {symbol}")
    actual = section.data()[offset:end]
    if actual != expected:
        raise SystemExit(f"{symbol} bytes {actual.hex()} differ from Lean encoding {expected.hex()}")


def check_forms():
    values = ["x", "y", "0", "255"]
    arms = ["x", "y", "y | x", "255", "x & 127", "255 ^ 15"]
    comparisons = product(values, values, ["<", ">", "<=", ">=", "==", "!="])
    forms = [f"if {a} {op} {b} {{ {arms[i % len(arms)]} }} else {{ x }}"
             for i, (a, b, op) in enumerate(comparisons)]
    forms += values + [f"{a} {op} {b}" for a, b, op in product(values, values, ["&", "|", "^"])]
    forms += [f"if {i} < {255-i} {{ 255 ^ {i} }} else {{ y }}" for i in range(256)]
    sources = [f"#[total] pub fn probe{i}(x: u8, y: u8) -> u8 {{ {body} }}"
               for i, body in enumerate(forms)]
    texts = [compile_source(source) for source in sources]
    predictions = certify(zip(sources, texts))
    combined = "".join(t.replace(".Lelse", f".Lelse{i}") for i, t in enumerate(texts))
    with tempfile.TemporaryDirectory(dir=".build") as tmp:
        obj = Path(tmp) / "forms.o"
        subprocess.run([TOOLS / "xtensa-esp32s3-elf-gcc", "-x", "assembler", "-c",
                        "-", "-o", obj], input=combined, text=True, check=True)
        with obj.open("rb") as f:
            elf = ELFFile(f)
            for i, expected in enumerate(predictions):
                check_bytes(elf, f"rattle_probe{i}", expected)
    print(f"PASS {len(forms)} assembled probes match Lean encodings")


def check_code():
    elf = BUILD / "firmware.elf"
    caller = tool("objdump", "-d", "--disassemble=_Z5setupv", elf)
    if "elf32-xtensa-le" not in caller:
        raise SystemExit(f"Expected little-endian Xtensa firmware at {elf}")
    for source in (Path("examples/max.rt"), Path("tests/mask.rt")):
        name = source.stem
        obj = BUILD / f"src/{name}.S.o"
        symbol = f"rattle_{name}"
        assembly = Path(f"harness/{name}.S").read_bytes().decode("ascii")
        expected, = certify([(source.read_text(encoding="utf-8"), assembly)])
        for binary in (obj, elf):
            with binary.open("rb") as f:
                check_bytes(ELFFile(f), symbol, expected)
        if "elf32-xtensa-le" not in tool("objdump", "-f", obj):
            raise SystemExit(f"Wrong object format at {obj}")
        if not re.fullmatch(rf"[0-9a-f]+ T {symbol}\s*", tool("nm", "-g", obj)):
            raise SystemExit(f"Expected only {symbol} and no external references in {obj}")
        body = tool("objdump", "-d", f"--disassemble={symbol}", elf)
        call = re.search(rf"call8\s+\w+ <{symbol}>", caller)
        if not call or not re.search(r"\bentry\s+a1, 32\b", body) or "retw.n" not in body:
            raise SystemExit(f"Missing windowed ABI call or return for {symbol}")
        print(call.group(), body[body.index(f"<{symbol}>:"):].rstrip(), sep="\n")


def boot():
    qemu = os.environ.get("QEMU", "qemu-system-xtensa")
    if not shutil.which(qemu):
        raise SystemExit("Set QEMU to Espressif's qemu-system-xtensa executable")
    subprocess.run([
        sys.executable, PACKAGES / "tool-esptoolpy/esptool.py", "--chip", "esp32s3",
        "merge_bin", "--output", IMAGE, "--fill-flash-size", "8MB",
        "0", BUILD / "bootloader.bin", "0x8000", BUILD / "partitions.bin",
        "0xe000", PACKAGES / "framework-arduinoespressif32/tools/partitions/boot_app0.bin",
        "0x10000", BUILD / "firmware.bin",
    ], check=True)
    command = [qemu, "-machine", "esp32s3", "-nographic", "-nic", "none", "-no-reboot",
               "-drive", f"file={IMAGE},if=mtd,format=raw"]
    output = bytearray()
    deadline = time.monotonic() + 30
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as process:
        try:
            while len(output) <= 512 * 1024:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
                    break
                chunk = os.read(process.stdout.fileno(), 8192)
                if not chunk:
                    break
                output.extend(chunk)
                if output.endswith((b"RATTLE DONE\r\n", b"RATTLE DONE\n")):
                    return output.splitlines()
            raise SystemExit(f"Missing QEMU completion marker. Last UART bytes {output[-512:]!r}")
        finally:
            process.kill()


def compare(lines):
    rows = [line for line in lines if line.startswith(b"RATTLE ")]
    if len(rows) != 257 or rows[-1] != b"RATTLE DONE":
        raise SystemExit("Incomplete UART results")
    for x, line in enumerate(rows[:-1]):
        match = re.fullmatch(rb"RATTLE %d ([0-9a-f]{1024})" % x, line)
        if not match:
            raise SystemExit(f"Invalid or out-of-order row {x}")
        results = bytes.fromhex(match[1].decode("ascii"))
        for y in range(256):
            expected = (max(x, y), x ^ y if y & 128 else x % 128)
            actual = tuple(results[2 * y : 2 * y + 2])
            if actual != expected:
                raise SystemExit(f"(max, mask) for ({x}, {y}) returned {actual}, expected {expected}")
    print("PASS ESP32-S3 QEMU: max and mask each matched all 65,536 u8 pairs")


if __name__ == "__main__":
    check_forms()
    check_code()
    compare(boot())
