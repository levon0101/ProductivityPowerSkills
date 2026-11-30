"""Console output and command line helpers that work on Windows, macOS and Linux.

Usage:
    from pps_shared.console import non_negative_int, print_report, use_utf8_console
    use_utf8_console()    # once, before the first print
    parser.add_argument("--top", type=non_negative_int)   # argparse checks the number
    if not print_report(text):    # the reader closed the pipe early, as "| head" does
        return 1
"""

import argparse
import errno
import os
import sys

WINDOWS = os.name == "nt"


def use_utf8_console() -> None:
    """Make stdout and stderr write UTF-8 and never fail on odd characters."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


# ---------------------------------------------------------------------------
# Printing to a pipe that may close early
# ---------------------------------------------------------------------------

def point_stdout_at_devnull() -> None:
    """Point the stdout file descriptor at os.devnull; do nothing if stdout has none."""
    try:
        target = sys.stdout.fileno()
        devnull = os.open(os.devnull, os.O_WRONLY)
    except (AttributeError, OSError, ValueError):
        return  # stdout is not a real file (for example in tests)
    try:
        os.dup2(devnull, target)
    except OSError:
        pass
    finally:
        os.close(devnull)


def is_closed_pipe(error: OSError) -> bool:
    """True when a write failed because the reader closed the pipe.

    Windows raises OSError EINVAL, not BrokenPipeError, when the reader was
    gone before the write (CPython's subprocess module checks the same).
    """
    return isinstance(error, BrokenPipeError) or (WINDOWS and error.errno == errno.EINVAL)


def print_report(text: str) -> bool:
    """Print and flush the text. Return False when the reader closed the pipe early.

    A reader such as "head -2" can close the pipe before all text is written.
    Then the rest of stdout goes to os.devnull, so the flush Python makes on
    exit does not fail again with an "Exception ignored" message.
    """
    try:
        print(text, flush=True)
    except OSError as error:
        if not is_closed_pipe(error):
            raise
        point_stdout_at_devnull()
        return False
    return True


# ---------------------------------------------------------------------------
# argparse types
# ---------------------------------------------------------------------------

def whole_number(text: str, minimum: int) -> int:
    """Parse a whole number of at least `minimum`, or raise an argparse error."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text}") from None
    if value < minimum:
        raise argparse.ArgumentTypeError(f"must be {minimum} or more: {text}")
    return value


def positive_int(text: str) -> int:
    """argparse type: a whole number of 1 or more."""
    return whole_number(text, 1)


def non_negative_int(text: str) -> int:
    """argparse type: a whole number of 0 or more."""
    return whole_number(text, 0)
