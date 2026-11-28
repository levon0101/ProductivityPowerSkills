"""Unit tests for shared/pps_shared/console.py.

Run from the repo root:
    python -m unittest discover -s shared/tests -v

Standard library only. The real stdout and stderr are swapped for test streams.
"""

import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pps_shared import console  # noqa: E402  (needs the path set above)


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


if __name__ == "__main__":
    unittest.main()
