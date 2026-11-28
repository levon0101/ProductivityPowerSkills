"""Unit tests for shared/pps_shared/tokens.py: reading text and the estimate.

Run from the repo root:
    python -m unittest discover -s shared/tests -v

Standard library only. All fixtures live in temp folders, never in this repo.
"""

import codecs
import os
import re
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pps_shared import tokens  # noqa: E402  (needs the path set above)

REAL_OPEN = open


def reference_counts(text):
    """Slow, simple version of the counting rules, used to check the fast one."""
    counted = re.sub(r"[ \t]{2,}", " ", text).replace("\r\n", "\n")
    other = sum(1 for char in counted if ord(char) >= 128)
    return len(counted) - other, other


class CountingFile:
    """An open file that adds the bytes each read() returns to counts[key]."""

    def __init__(self, stream, counts, key):
        self.stream, self.counts, self.key = stream, counts, key

    def read(self, size=-1):
        data = self.stream.read(size)
        self.counts[self.key] += len(data)
        return data

    def seek(self, *args):
        return self.stream.seek(*args)

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.stream.close()


class TempFolderTest(unittest.TestCase):
    """Gives each test an empty temp folder in self.root."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)


class EstimateTests(TempFolderTest):
    """The character rules and the token formula."""

    def test_chunk_size_does_not_change_the_count(self):
        line = "def f():\r\n\t    return '日本語 ✓ 😀'   \r\n  x\t\ty  z\r\n"
        text = line * 300 + "end  \r"
        expected = reference_counts(text)
        for encoding in ("utf-8", "utf-16"):
            path = self.root / f"chunks-{encoding}.txt"
            data = text.encode(encoding)
            path.write_bytes(data)
            self.assertGreater(len(data), tokens.SNIFF_BYTES)
            for chunk_size in (1, 7, tokens.CHUNK_BYTES):
                with self.subTest(encoding=encoding, chunk_size=chunk_size):
                    measured = tokens.measure_file(str(path), chunk_size=chunk_size)
                    self.assertEqual(measured, expected + (len(data),))

    def test_counter_joins_runs_and_crlf_split_between_pieces(self):
        counter = tokens.CharCounter()
        for piece in ["a ", " ", "  b\r", "\n", "c\t", "\td"]:
            counter.add(piece)
        whole = tokens.CharCounter()
        whole.add("a    b\r\nc\t\td")
        self.assertEqual(counter.chars, whole.chars)
        self.assertEqual(counter.chars, 7)  # a, run, b, CRLF, c, run, d

    def test_rounding(self):
        self.assertEqual(tokens.estimate_tokens(0, 0), 0)
        self.assertEqual(tokens.estimate_tokens(1, 0), 1)       # at least 1
        self.assertEqual(tokens.estimate_tokens(4, 0), 1)       # 1.33
        self.assertEqual(tokens.estimate_tokens(5, 0), 2)       # 1.67
        self.assertEqual(tokens.estimate_tokens(0, 3), 2)       # 3 / 1.5
        self.assertEqual(tokens.estimate_tokens(15, 0, 6.0), 3)  # 2.5 rounds up


class DetectionTests(TempFolderTest):
    """Text or binary, and which encoding."""

    def test_utf32_and_utf8_bom(self):
        # The UTF-32 LE mark starts with the UTF-16 LE mark, so UTF-32 must be checked first.
        self.assertEqual(tokens.sniff_encoding(codecs.BOM_UTF32_LE + b"h\0\0\0"), "utf-32")
        wide = self.root / "wide32.txt"
        wide.write_bytes("hello world\n".encode("utf-32"))
        self.assertEqual(tokens.measure_file(str(wide))[:2], (12, 0))
        path = self.root / "bom.txt"
        path.write_bytes(codecs.BOM_UTF8 + b"hello world\n")
        self.assertEqual(tokens.measure_file(str(path))[:2], (12, 0))  # the BOM is not counted

    def test_utf8_cut_at_the_sniff_edge_is_text(self):
        data = ("a" * (tokens.SNIFF_BYTES - 1) + "日本").encode("utf-8")
        self.assertEqual(tokens.sniff_encoding(data[:tokens.SNIFF_BYTES]), "utf-8")
        path = self.root / "edge.txt"
        path.write_bytes(data)
        self.assertEqual(tokens.measure_file(str(path)), (tokens.SNIFF_BYTES - 1, 2, len(data)))

    def test_cp1252_text_is_text(self):
        data = "café résumé naïve\n".encode("cp1252")
        self.assertEqual(tokens.sniff_encoding(data), "latin-1")
        path = self.root / "old.txt"
        path.write_bytes(data)
        self.assertEqual(tokens.measure_file(str(path)), (14, 4, len(data)))

    def test_valid_utf8_wins_over_the_printable_check(self):
        # A colored terminal log has many ESC bytes but is still text.
        data = ("\x1b[31mERROR\x1b[0m ok\n" * 100).encode("utf-8")
        self.assertLess(tokens.printable_share(data), 0.95)
        self.assertEqual(tokens.sniff_encoding(data), "utf-8")


class CheckFileTests(TempFolderTest):
    """check_file: the status, tokens and size of one file."""

    def write(self, rel, data):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return str(path)

    def test_text_file(self):
        path = self.write("a.txt", b"hello world\n")
        self.assertEqual(tokens.check_file(path, "a.txt", ".txt", [], 3.0), ("text", 4, 12))
        self.assertEqual(tokens.check_file(path, "a.txt", ".txt", [], 6.0), ("text", 2, 12))

    def test_excluded_and_binary_extension_files_are_not_read(self):
        notes = self.write("docs/notes.md", b"# Notes\n")
        logo = self.write("logo.png", b"only text in here")
        opened = []

        def spy_open(file, *args, **kwargs):
            opened.append(os.path.basename(os.fspath(file)))
            return REAL_OPEN(file, *args, **kwargs)

        with mock.patch.object(tokens, "open", spy_open, create=True):
            self.assertEqual(tokens.check_file(notes, "docs/notes.md", ".md", ["docs"], 3.0),
                             ("excluded", 0, 0))
            self.assertEqual(tokens.check_file(logo, "logo.png", ".png", [], 3.0),
                             ("binary", 0, 0))
        self.assertEqual(opened, [])

    def test_nul_byte_means_binary(self):
        path = self.write("data.xyz", b"abc\x00def")
        self.assertEqual(tokens.check_file(path, "data.xyz", ".xyz", [], 3.0), ("binary", 0, 0))

    def test_missing_file_is_unreadable(self):
        path = str(self.root / "gone.txt")
        self.assertEqual(tokens.check_file(path, "gone.txt", ".txt", [], 3.0),
                         ("unreadable", 0, 0))


class FileKindTests(TempFolderTest):
    """file_kind: text, binary or unreadable, from the first bytes only."""

    FIXTURES = {   # name: (content, the status check_file gives)
        "ascii.txt": (b"hello world\n", "text"),
        "utf8.md": ("привет мир, 日本語 ✓\n".encode("utf-8"), "text"),
        "utf16.txt": ("hello world\n".encode("utf-16"), "text"),   # starts with a BOM
        "old.txt": ("café résumé naïve\n".encode("cp1252"), "text"),
        "empty.txt": (b"", "text"),
        "nul.dat": (b"abc\x00def", "binary"),
        "logo.png": (b"\x89PNG\r\n\x1a\n", "binary"),
    }

    def write(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return str(path)

    def test_same_answer_as_check_file(self):
        for name, (data, status) in self.FIXTURES.items():
            path = self.write(name, data)
            extension = os.path.splitext(name)[1]
            with self.subTest(name=name):
                self.assertEqual(tokens.check_file(path, name, extension, [], 3.0)[0], status)
                self.assertEqual(tokens.file_kind(path, extension), status)

    def test_reads_no_further_than_sniff_bytes(self):
        big_text = self.write("big.txt", b"x = 1\n" * (10 * tokens.SNIFF_BYTES))
        big_binary = self.write("big.dat", b"\0" * (10 * tokens.SNIFF_BYTES))
        logo = self.write("logo.png", b"only text in here")
        opened, read = [], Counter()

        def counting_open(file, *args, **kwargs):
            name = os.path.basename(os.fspath(file))
            opened.append(name)
            return CountingFile(REAL_OPEN(file, *args, **kwargs), read, name)

        with mock.patch.object(tokens, "open", counting_open, create=True):
            self.assertEqual(tokens.file_kind(big_text, ".txt"), "text")
            self.assertEqual(tokens.file_kind(big_binary, ".dat"), "binary")
            self.assertEqual(tokens.file_kind(logo, ".png"), "binary")
            self.assertEqual(opened, ["big.txt", "big.dat"])   # the .png is not opened
            self.assertEqual(read, {"big.txt": tokens.SNIFF_BYTES, "big.dat": tokens.SNIFF_BYTES})
            # check_file sniffs, then reads the whole file, and the counter sees it.
            read.clear()
            tokens.check_file(big_text, "big.txt", ".txt", [], 3.0)
        self.assertEqual(read["big.txt"], tokens.SNIFF_BYTES + os.path.getsize(big_text))

    def test_file_that_cannot_be_opened_is_unreadable(self):
        locked = self.write("locked.txt", b"secret\n")

        def fake_open(file, *args, **kwargs):
            raise PermissionError(13, "Permission denied", os.fspath(file))

        with mock.patch.object(tokens, "open", fake_open, create=True):
            self.assertEqual(tokens.file_kind(locked, ".txt"), "unreadable")
        self.assertEqual(tokens.file_kind(str(self.root / "gone.txt"), ".txt"), "unreadable")
        self.assertEqual(tokens.file_kind(str(self.root), ""), "unreadable")   # a folder


if __name__ == "__main__":
    unittest.main()
