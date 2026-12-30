import argparse
import re
import subprocess
import sys
from pathlib import Path


TOKENS = re.compile(r"[A-Za-z0-9_]+|->|==|!=|>=|<=|\S", re.ASCII)
RESERVED = set("""
    abstract as async await become box break const continue crate do dyn else
    ensures enum extern false final fn for gen ghost if impl in let loop macro
    match mod move mut override priv pub ref requires return self static struct
    super trait true try type typeof unsafe unsized use virtual where while yield
""".split())
BITWISE = {"&": "and", "|": "or", "^": "xor"}
BRANCH_FALSE = {"<": "bgeu", ">=": "bltu", "==": "bne", "!=": "beq"}


class Compiler:
    def __init__(self, source):
        self.tokens = iter(TOKENS.findall(source))
        self.token = next(self.tokens, None)
        self.registers = {}
        self.code = []

    def take(self):
        token = self.token
        if token is None:
            raise ValueError("unexpected end of source")
        self.token = next(self.tokens, None)
        return token

    def expect(self, *tokens):
        for expected in tokens:
            if self.token != expected:
                raise ValueError(f"expected {expected!r}, found {self.token!r}")
            self.take()

    def identifier(self):
        name = self.take()
        if not re.fullmatch("[a-z][a-z0-9_]*", name) or name in RESERVED:
            raise ValueError(f"invalid identifier {name!r}")
        return name

    def parameter(self, register):
        name = self.identifier()
        if name in self.registers:
            raise ValueError(f"duplicate parameter {name!r}")
        self.expect(":", "u8")
        self.registers[name] = register

    def signature(self):
        self.expect("#", "[", "total", "]", "pub", "fn")
        symbol = "rattle_" + self.identifier()
        self.expect("(")
        self.parameter("a2")
        self.expect(",")
        self.parameter("a3")
        self.expect(")", "->", "u8")
        if self.token == "ensures":
            self.expect("ensures", "{", "result", "≡", "specs", ".")
            self.identifier()
            self.expect(*self.registers, "}")
        return symbol

    def operand(self, scratch):
        value = self.take()
        if value in self.registers:
            return self.registers[value]
        if not re.fullmatch("0|[1-9][0-9]{0,2}", value) or int(value) > 255:
            raise ValueError(f"expected parameter or u8 literal, found {value!r}")
        self.code.append(f"movi {scratch}, {value}")
        return scratch

    def condition(self):
        left = self.operand("a4")
        op = self.take()
        right = self.operand("a5")
        if op in (">", "<="):
            left, right = right, left
            op = "<" if op == ">" else ">="
        if op not in BRANCH_FALSE:
            raise ValueError(f"unsupported comparison {op!r}")
        self.code.append(f"{BRANCH_FALSE[op]} {left}, {right}, .Lelse")

    def result(self):
        left = self.operand("a4")
        if self.token in BITWISE:
            instruction = BITWISE[self.take()]
            right = self.operand("a5")
            self.code.append(f"{instruction} a2, {left}, {right}")
        elif left != "a2":
            self.code.append(f"mov.n a2, {left}")
        self.code.append("retw.n")

    def compile(self):
        symbol = self.signature()
        self.code.extend([
            f'.section .text.{symbol},"ax",@progbits',
            ".p2align 2",
            f".global {symbol}",
            f".type {symbol}, @function",
            f"{symbol}:",
            ".begin no-transform",
            "entry a1, 32",
            "extui a2, a2, 0, 8",
            "extui a3, a3, 0, 8",
        ])
        self.expect("{")
        if self.token == "if":
            self.take()
            self.condition()
            self.expect("{")
            self.result()
            self.expect("}", "else", "{")
            self.code.append(".Lelse:")
            self.result()
            self.expect("}")
        else:
            self.result()
        self.expect("}")
        if self.token is not None:
            raise ValueError(f"unexpected trailing token {self.token!r}")
        self.code.extend([".end no-transform", f".size {symbol}, .-{symbol}"])
        return "\n".join(self.code) + "\n"


def compile_source(source):
    return Compiler(source).compile()


def certify(programs):
    driver = Path(__file__).resolve().parent / "formal/lean/.lake/build/bin/certify"
    records = []
    for source, text in programs:
        if any(c in source or c in text for c in ("\0", "\x01")):
            raise ValueError("invalid control character in compiler input or output")
        records.append(source + "\x01" + text)
    result = subprocess.run([driver], input="\0".join(records),
                            encoding="utf-8", stdout=subprocess.PIPE)
    lines = result.stdout.splitlines()
    if result.returncode or len(lines) != len(records):
        raise ValueError(f"Lean rejected translation {len(lines) + 1}")
    return [bytes(map(int, line.split())) for line in lines]


def main():
    parser = argparse.ArgumentParser(description="Compile one Rattle u8 function to ESP32-S3 assembly")
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", type=Path, required=True)
    parser.add_argument("--checked", action="store_true", help="verify translation with Lean")
    args = parser.parse_args()
    try:
        source = args.source.read_text(encoding="utf-8")
        assembly = compile_source(source)
        if args.checked:
            script = Path(__file__).resolve().parent / "formal/verify.sh"
            subprocess.run(["sh", script], check=True)
            certify([(source, assembly)])
        args.o.write_text(assembly, encoding="ascii")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    mode = "Lean-checked translation" if args.checked else "unchecked translation"
    print(f"{args.source}: {mode}, AnTT contracts unchecked", file=sys.stderr)


if __name__ == "__main__":
    main()
