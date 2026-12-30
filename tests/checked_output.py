import io
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from elftools.elf.elffile import ELFFile

from rattle_s3 import certify, compile_source, main
from verify import BUILD, check_bytes


class CheckedOutputTests(unittest.TestCase):
    def setUp(self):
        self.source = Path("examples/max.rt").read_text(encoding="utf-8")
        self.text = compile_source(self.source)

    def test_source_and_assembly_must_agree(self):
        for source, text in (
            (self.source.replace("x < y", "x > y"), self.text),
            (self.source + self.source, self.text),
            (self.source, self.text.replace("bgeu", "bltu")),
            (self.source, self.text.replace("a3, 0, 8", "a3, 0, 7")),
            (self.source, self.text.replace("rattle_max", "rattle_other")),
            (self.source, self.text + "nop.n\n"),
        ):
            with self.subTest(source=source, text=text), self.assertRaisesRegex(
                ValueError, "Lean rejected translation"
            ):
                certify([(source, text)])

    def test_rejected_translation_preserves_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "max.S"
            path.write_bytes(b"unchanged")
            args = ["rattle_s3.py", "--checked", "examples/max.rt", "-o", str(path)]
            error = io.StringIO()
            with patch("sys.argv", args), redirect_stderr(error), patch(
                "rattle_s3.compile_source", return_value=self.text.replace("bgeu", "bltu")
            ), self.assertRaises(SystemExit):
                main()
            self.assertIn("Lean rejected translation", error.getvalue())
            self.assertEqual(path.read_bytes(), b"unchanged")

    def test_wrong_linked_displacement(self):
        expected, = certify([(self.source, self.text)])
        data = bytearray((BUILD / "firmware.elf").read_bytes())
        elf = ELFFile(io.BytesIO(data))
        symbol, = elf.get_section_by_name(".symtab").get_symbol_by_name("rattle_max")
        section = elf.get_section(symbol["st_shndx"])
        start = section["sh_offset"] + symbol["st_value"] - section["sh_addr"]
        check_bytes(elf, "rattle_max", expected)
        data[start + 11] ^= 1
        with self.assertRaisesRegex(SystemExit, "differ from Lean encoding"):
            check_bytes(ELFFile(io.BytesIO(data)), "rattle_max", expected)
