"""Console output that works on Windows, macOS and Linux.

Usage:
    from pps_shared.console import use_utf8_console
    use_utf8_console()    # once, before the first print
"""

import sys


def use_utf8_console() -> None:
    """Make stdout and stderr write UTF-8 and never fail on odd characters."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
