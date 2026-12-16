import tempfile
import unittest
from pathlib import Path

from server import _looks_like_dxf, _warning_count


class ConverterOutputTests(unittest.TestCase):
    def test_accepts_dxf_with_entities_and_eof(self):
        self.assertTrue(_looks_like_dxf(b"0\nSECTION\n2\nHEADER\n0\nSECTION\n2\nENTITIES\n0\nLINE\n0\nENDSEC\n0\nEOF\n"))

    def test_rejects_non_dxf_output(self):
        self.assertFalse(_looks_like_dxf(b"not a DXF"))

    def test_counts_converter_warnings(self):
        with tempfile.TemporaryDirectory() as directory:
            stderr = Path(directory) / "stderr.txt"
            stderr.write_bytes(b"Warning: entity skipped\nSUCCESS\nWarning: hatch skipped\n")
            self.assertEqual(_warning_count(stderr), 2)


if __name__ == "__main__":
    unittest.main()
