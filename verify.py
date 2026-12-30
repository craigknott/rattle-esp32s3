import os
import re
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path


PACKAGES = Path(".build/pio/packages")
TOOLS = PACKAGES / "toolchain-xtensa-esp32s3/bin"
BUILD = Path(".pio/build/s3")
IMAGE = Path(".build/s3.bin")


def tool(name, *args):
    binary = TOOLS / f"xtensa-esp32s3-elf-{name}"
    return subprocess.check_output([binary, *args], text=True)


def check_code():
    elf = BUILD / "firmware.elf"
    caller = tool("objdump", "-d", "--disassemble=_Z5setupv", elf)
    if "elf32-xtensa-le" not in caller:
        raise SystemExit(f"Expected little-endian Xtensa firmware at {elf}")
    for name in ("max", "mask"):
        obj = BUILD / f"src/{name}.S.o"
        symbol = f"rattle_{name}"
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
    check_code()
    compare(boot())
