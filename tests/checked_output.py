import io
import shutil
import subprocess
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

    def test_no_cached_validator_after_failed_audit(self):
        command = ["sh", Path("formal/verify.sh").resolve()]
        failure = subprocess.CalledProcessError(1, command)
        with patch("rattle_s3.subprocess.run", side_effect=failure) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                certify([(self.source, self.text)])
            run.assert_called_once_with(command, check=True)

    def test_empty_batch(self):
        self.assertEqual(certify([]), [])

    def test_fixture_edits_invalidate_lean_witnesses(self):
        with tempfile.TemporaryDirectory(dir=".build") as tmp:
            root = Path(tmp)
            shutil.copytree("formal", root / "formal", ignore=shutil.ignore_patterns(".lake"))
            fixtures = [Path("examples/max.rt"), Path("tests/mask.rt")]
            for fixture in fixtures:
                (root / fixture.parent).mkdir(exist_ok=True)
                shutil.copyfile(fixture, root / fixture)
            for fixture in fixtures:
                with self.subTest(fixture=fixture):
                    command = ["sh", "formal/verify.sh"]
                    subprocess.run(command, cwd=root, check=True)
                    (root / fixture).write_text(self.source.replace("x < y", "x > y"),
                                                encoding="utf-8")
                    result = subprocess.run(command, cwd=root, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, text=True)
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertIn("error: Checked.lean:", result.stdout)
                    shutil.copyfile(fixture, root / fixture)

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
