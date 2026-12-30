import unittest
from pathlib import Path

from rattle_s3 import compile_source


class CompilerTests(unittest.TestCase):
    def test_guide_and_mask(self):
        for path in ("examples/max.rt", "tests/mask.rt"):
            with self.subTest(path=path):
                code = compile_source(Path(path).read_text(encoding="utf-8"))
                self.assertIn(f".global rattle_{Path(path).stem}\n", code)

    def test_branch_selection(self):
        for op, branch in (
            ("<", "bgeu a2, a3"), (">=", "bltu a2, a3"),
            (">", "bgeu a3, a2"), ("<=", "bltu a3, a2"),
            ("==", "bne a2, a3"), ("!=", "beq a2, a3"),
        ):
            with self.subTest(op=op):
                source = ("#[total] pub fn select(a: u8, b: u8) -> u8 { "
                          f"if a {op} b {{ b | 16 }} else {{ 255 }} }}")
                code = compile_source(source)
                self.assertIn(f"{branch}, .Lelse", code)
                self.assertIn("or a2, a3, a5", code)
                self.assertIn("movi a4, 255", code)

    def test_no_partial_compilation(self):
        source = Path("examples/max.rt").read_text(encoding="utf-8")
        for old, new in (
            ("u8", "usize"), ("pub fn", "pub unsafe fn"),
            ("max", "max; bad"), ("x < y", "x < 256"), ("x < y", "x + y"),
            ("max", "requires"), ("max", "gen"),
            ("{ y }", "{ z }"), ("{ y }", "{ x.wrapping_add(y) }"),
            ("{ x }", "{ 0x10 }"), ("{ y }", "{ 1 + 2 }"),
            ("ensures", "requires"), ("≡", "="), ("larger x y", "larger x z"),
            ("#[total]", "#[unconfined]"), ("else", ""), ("{ x }", "{ x "),
        ):
            with self.subTest(change=new), self.assertRaises(ValueError):
                compile_source(source.replace(old, new))
        with self.assertRaises(ValueError):
            compile_source(source + source)

    def test_straight_line(self):
        source = "#[total] pub fn f(x: u8, y: u8) -> u8 { x }"
        self.assertIn("retw.n", compile_source(source))
        with self.assertRaisesRegex(ValueError, "duplicate parameter"):
            compile_source(source.replace("y: u8", "x: u8"))
        with self.assertRaisesRegex(ValueError, "u8 literal"):
            compile_source(source.replace("{ x }", "{ 01 }"))


if __name__ == "__main__":
    unittest.main()
