"""Unit tests for shared/pps_shared/console.py.

Run from the repo root:
    python -m unittest discover -s shared/tests -v

Standard library only. The real stdout and stderr are swapped for test streams.
The closed-pipe tests came from dir-tree's tests when print_report moved here.
"""

import argparse
import errno
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pps_shared import console  # noqa: E402  (needs the path set above)


class ClosedPipe(io.StringIO):
    """A stdout whose reader went away: write() or flush() raises OSError.

    The default errno, EPIPE, makes Python raise BrokenPipeError.
    """

    def __init__(self, fails_on, error=errno.EPIPE):
        super().__init__()
        self.fails_on = fails_on   # "write" or "flush"
        self.error = error

    def fail(self, step):
        if self.fails_on == step:
            raise OSError(self.error, os.strerror(self.error))

    def write(self, text):
        self.fail("write")
        return super().write(text)

    def flush(self):
        self.fail("flush")
        super().flush()


class ConsoleTests(unittest.TestCase):
    """use_utf8_console."""

    def test_streams_write_utf8_and_replace_odd_characters(self):
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            console.use_utf8_console()
        for stream in (out, err):
            self.assertEqual((stream.encoding, stream.errors), ("utf-8", "replace"))
        out.write("файл \udcff")  # a lone surrogate cannot be encoded, so it is replaced
        out.flush()
        self.assertEqual(out.buffer.getvalue(), "файл ?".encode("utf-8"))

    def test_streams_that_cannot_change_are_left_alone(self):
        no_reconfigure = io.StringIO()
        refuses = mock.Mock()
        refuses.reconfigure.side_effect = ValueError("cannot change the encoding now")
        with mock.patch.object(sys, "stdout", no_reconfigure), \
                mock.patch.object(sys, "stderr", refuses):
            console.use_utf8_console()  # must not raise
        refuses.reconfigure.assert_called_once_with(encoding="utf-8", errors="replace")


class PrintReportTests(unittest.TestCase):
    """The reader closes the pipe early, as "| head -2" does: print_report returns False."""

    TEXT = "proj/ (1 file)\n  a.txt"

    def print_closed(self, fails_on, error=errno.EPIPE):
        """Call print_report with a failing stdout. Returns (result, stdout, devnull mock)."""
        out = ClosedPipe(fails_on, error)
        with mock.patch.object(console, "point_stdout_at_devnull") as devnull, \
                mock.patch.object(sys, "stdout", out):
            result = console.print_report(self.TEXT)
        return result, out.getvalue(), devnull

    def test_text_is_printed_and_flushed(self):
        out = io.StringIO()
        with mock.patch.object(console, "point_stdout_at_devnull") as devnull, \
                mock.patch.object(sys, "stdout", out):
            self.assertTrue(console.print_report(self.TEXT))
        self.assertEqual(out.getvalue(), self.TEXT + "\n")
        devnull.assert_not_called()

    def test_print_fails(self):
        result, out, devnull = self.print_closed("write")
        self.assertEqual((result, out), (False, ""))
        devnull.assert_called_once_with()

    def test_flush_fails(self):
        result, out, devnull = self.print_closed("flush")
        self.assertFalse(result)
        self.assertEqual(out, self.TEXT + "\n")
        devnull.assert_called_once_with()

    def test_einval_is_a_closed_pipe_on_windows_only(self):
        with mock.patch.object(console, "WINDOWS", True):
            result, _, devnull = self.print_closed("flush", errno.EINVAL)
        self.assertFalse(result)
        devnull.assert_called_once_with()
        with mock.patch.object(console, "WINDOWS", False), self.assertRaises(OSError):
            self.print_closed("flush", errno.EINVAL)

    def test_other_write_errors_are_not_hidden(self):
        for windows in (True, False):
            with self.subTest(windows=windows), mock.patch.object(console, "WINDOWS", windows):
                with self.assertRaises(OSError) as caught:
                    self.print_closed("write", errno.ENOSPC)
                self.assertEqual(caught.exception.errno, errno.ENOSPC)

    def test_stdout_is_pointed_at_devnull(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "out.txt")
            with open(path, "w", encoding="utf-8") as stream:
                with mock.patch.object(sys, "stdout", stream):
                    console.point_stdout_at_devnull()
                stream.write("lost\n")  # goes to os.devnull, also when the file is closed
            self.assertEqual(path.read_bytes(), b"")

    def test_stdout_without_a_file_descriptor_is_left_alone(self):
        for stdout in (io.StringIO(), None):
            with self.subTest(stdout=stdout), mock.patch.object(sys, "stdout", stdout):
                console.point_stdout_at_devnull()  # no error


class NumberTypeTests(unittest.TestCase):
    """The argparse types for whole numbers."""

    def test_good_numbers(self):
        self.assertEqual(console.positive_int("1"), 1)
        self.assertEqual(console.positive_int(" 12 "), 12)
        self.assertEqual(console.non_negative_int("0"), 0)
        self.assertEqual(console.whole_number("7", 5), 7)

    def test_bad_numbers_give_the_message_argparse_prints(self):
        examples = (
            (console.positive_int, "0", "must be 1 or more: 0"),
            (console.positive_int, "-3", "must be 1 or more: -3"),
            (console.positive_int, "x", "not a whole number: x"),
            (console.non_negative_int, "-1", "must be 0 or more: -1"),
            (console.non_negative_int, "1.5", "not a whole number: 1.5"),
            (console.non_negative_int, "", "not a whole number: "),
        )
        for parse, text, message in examples:
            with self.subTest(parse=parse.__name__, text=text):
                with self.assertRaises(argparse.ArgumentTypeError) as caught:
                    parse(text)
                self.assertEqual(str(caught.exception), message)


if __name__ == "__main__":
    unittest.main()
