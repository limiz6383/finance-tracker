import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from fintrack import pdfimport


class ReadStatementTests(unittest.TestCase):
    def run_read(self, answer, code=0):
        with tempfile.TemporaryDirectory() as d:
            stub = Path(d) / "claude"
            stub.write_text("#!/bin/sh\ncat > \"$0.stdin\"\necho \"$@\" > \"$0.args\"\n"
                            f"printf '%s' '{json.dumps(answer)}'\nexit {code}\n")
            stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
            pdf = Path(d) / "s.pdf"
            pdf.write_bytes(b"%PDF-1.4")
            os.environ["CLAUDE_BIN"] = str(stub)
            try:
                try:
                    out = pdfimport.read_statement(pdf)
                except pdfimport.PdfError as e:
                    out = e
                return out, Path(str(stub) + ".stdin").read_text(), Path(str(stub) + ".args").read_text(), str(pdf.resolve())
            finally:
                del os.environ["CLAUDE_BIN"]

    def test_reads_rows_limits_tools_and_flips_signs(self):
        inner = {"transactions": [{"date": "2026-09-05", "description": "COFFEE", "amount": 4.5},
                                  {"date": "2026-09-20", "description": "PAYMENT", "amount": -50}]}
        out, stdin, args, path = self.run_read({"is_error": False, "result": json.dumps(inner)})
        self.assertEqual([r.amount_cents for r in out["rows"]], [-450, 5000])   # charge = money out
        self.assertIn(path, stdin)
        self.assertIn(f"Read({path})", args)
        self.assertIn("--disallowedTools Bash Write Edit WebFetch WebSearch", args)

    def test_bad_lines_are_skipped_and_garbage_is_an_error(self):
        inner = {"transactions": [{"date": "09/05", "description": "X", "amount": 1},
                                  {"date": "2026-09-05", "description": "OK", "amount": 2}]}
        out, *_ = self.run_read({"is_error": False, "result": json.dumps(inner)})
        self.assertEqual(len(out["rows"]), 1)
        self.assertTrue(out["warnings"])
        out, *_ = self.run_read({"is_error": False, "result": "no idea"})
        self.assertIsInstance(out, pdfimport.PdfError)
        out, *_ = self.run_read({"is_error": True, "result": "Not logged in"})
        self.assertIsInstance(out, pdfimport.PdfError)


if __name__ == "__main__":
    unittest.main()
