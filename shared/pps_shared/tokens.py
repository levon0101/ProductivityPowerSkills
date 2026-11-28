"""Read text files and estimate their tokens, offline.

Estimate: ASCII characters / CHARS_PER_TOKEN plus other characters /
NON_ASCII_CHARS_PER_TOKEN, rounded. A run of spaces or tabs counts as 1
character, and so does CRLF. Binary files are found by their extension or by
looking at their first bytes, and are not counted. This is an offline
estimate, not an exact tokenizer count. Files are only read, never changed.

When no token count is needed, file_kind tells text from binary without
reading the whole file: it looks at the extension and at most the first
SNIFF_BYTES bytes.

Usage:
    from pps_shared.tokens import check_file, file_kind
    status, tokens, size = check_file(path, rel, extension, excludes, chars_per_token)
    kind = file_kind(path, extension)   # "text", "binary" or "unreadable"
"""

import codecs
import re
from typing import Optional, Sequence, Tuple

from .files import is_excluded

# Token ratios. Last reviewed: 2026-11-26.
# Anthropic's long-standing rule of thumb is about 3.5 English characters per
# token. Claude's newer tokenizer (since Opus 4.7, including the current
# Opus 5.5 and Sonnet 5.5) makes about 1.0x to 1.35x as many tokens for the
# same text, so 3.0 is a fair middle. Other alphabets, CJK and emoji split
# into more tokens, so non-ASCII characters get their own, smaller ratio.
# No tokenizer library on purpose: OpenAI tokenizers (tiktoken) undercount
# Claude tokens by about 15-20%.
CHARS_PER_TOKEN = 3.0
NON_ASCII_CHARS_PER_TOKEN = 1.5

SNIFF_BYTES = 8 * 1024        # bytes read to decide whether a file is text
PRINTABLE_THRESHOLD = 0.95    # share of printable bytes a non-UTF-8 text file needs

# Bytes read at a time while counting. Each read makes a new buffer of this
# size. A 1 MB buffer was slow to get on Windows (about 0.5 ms per small
# file); 64 KB is fast and still keeps memory small.
CHUNK_BYTES = 64 * 1024

# Files with these extensions are skipped as binary without being read.
BINARY_EXTENSIONS = frozenset({
    # images
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".tif", ".tiff", ".psd", ".heic",
    # archives
    ".zip", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".tar", ".zst", ".jar", ".war", ".whl",
    # executables and libraries
    ".exe", ".dll", ".so", ".dylib", ".bin", ".o", ".a", ".lib", ".obj", ".class", ".pyc",
    ".pyo", ".wasm", ".pdb",
    # documents
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp",
    # fonts
    ".ttf", ".otf", ".woff", ".woff2", ".eot",
    # audio and video
    ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".mp4", ".mov", ".avi", ".mkv", ".webm",
    # databases and data dumps
    ".db", ".sqlite", ".sqlite3", ".mdb", ".pkl", ".npy", ".npz", ".parquet",
    # disk images and installers
    ".iso", ".dmg", ".msi", ".apk",
})

# Byte order marks and the codec that decodes them (the codec drops the mark).
# UTF-32 comes first: its little-endian mark starts with the UTF-16 one.
BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
    (codecs.BOM_UTF8, "utf-8-sig"),
)

# Bytes that are not printable: control bytes other than tab, LF, FF and CR, and DEL.
NON_PRINTABLE_BYTES = bytes(b for b in range(0x20) if b not in b"\t\n\x0c\r") + b"\x7f"

BLANKS = frozenset(" \t")
BLANK_RUN = re.compile(r"[ \t]{2,}")


def is_utf8(data: bytes) -> bool:
    """True when data is valid UTF-8. A character cut off at the end is fine."""
    try:
        codecs.getincrementaldecoder("utf-8")().decode(data, final=False)
    except UnicodeDecodeError:
        return False
    return True


def printable_share(data: bytes) -> float:
    """Share of bytes that are printable (bytes 0x80-0xFF count as printable)."""
    non_printable = len(data) - len(data.translate(None, NON_PRINTABLE_BYTES))
    return 1.0 - non_printable / len(data)


def sniff_encoding(head: bytes) -> Optional[str]:
    """Decide from the first bytes of a file how to decode it. None means binary."""
    if not head:
        return "utf-8"  # an empty file is text with 0 tokens
    for bom, encoding in BOMS:
        if head.startswith(bom):
            return encoding
    if b"\0" in head:
        return None
    if is_utf8(head):
        return "utf-8"
    if printable_share(head) >= PRINTABLE_THRESHOLD:
        return "latin-1"  # an old code page such as cp1252: one character per byte
    return None


class CharCounter:
    """Count characters with the estimate rules, one piece of text at a time.

    A run of spaces and tabs counts as 1 character and CRLF counts as 1,
    also when the run or the CRLF is split between two pieces.
    """

    def __init__(self) -> None:
        self.chars = 0
        self.other_chars = 0   # characters outside ASCII
        self._last = ""        # last character of the previous piece

    def add(self, text: str) -> None:
        """Count one piece of decoded text."""
        if not text:
            return
        collapsed = BLANK_RUN.sub(" ", text)
        count = len(collapsed) - collapsed.count("\r\n")
        first = text[0]
        if (first in BLANKS and self._last in BLANKS) or (first == "\n" and self._last == "\r"):
            count -= 1  # continues a run or a CRLF from the previous piece
        self.chars += count
        if not text.isascii():
            self.other_chars += len(text) - len(text.encode("ascii", "ignore"))
        self._last = text[-1]

    @property
    def ascii_chars(self) -> int:
        """Counted characters inside ASCII."""
        return self.chars - self.other_chars


def measure_file(path: str, chunk_size: int = CHUNK_BYTES) -> Optional[Tuple[int, int, int]]:
    """Count the characters of a text file, reading it in chunks.

    Returns (ascii_chars, other_chars, size_in_bytes), or None when the file
    looks binary. Raises OSError when the file cannot be read.
    """
    with open(path, "rb") as stream:
        encoding = sniff_encoding(stream.read(SNIFF_BYTES))
        if encoding is None:
            return None
        stream.seek(0)
        decoder = codecs.getincrementaldecoder(encoding)(errors="replace")
        counter = CharCounter()
        size = 0
        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break
            size += len(chunk)
            counter.add(decoder.decode(chunk))
        counter.add(decoder.decode(b"", final=True))
    return counter.ascii_chars, counter.other_chars, size


def estimate_tokens(ascii_chars: int, other_chars: int,
                    chars_per_token: float = CHARS_PER_TOKEN) -> int:
    """Turn character counts into whole tokens. Text with any character is at least 1."""
    raw = ascii_chars / chars_per_token + other_chars / NON_ASCII_CHARS_PER_TOKEN
    tokens = int(raw + 0.5)  # round half up
    if tokens == 0 and (ascii_chars or other_chars):
        return 1
    return tokens


def check_file(path: str, rel: str, extension: str, excludes: Sequence[str],
               chars_per_token: float) -> Tuple[str, int, int]:
    """Return (status, tokens, size). Status: text, excluded, binary or unreadable."""
    if excludes and is_excluded(rel, excludes):
        return "excluded", 0, 0
    if extension in BINARY_EXTENSIONS:
        return "binary", 0, 0
    try:
        measured = measure_file(path)
    except OSError:
        return "unreadable", 0, 0
    if measured is None:
        return "binary", 0, 0
    ascii_chars, other_chars, size = measured
    return "text", estimate_tokens(ascii_chars, other_chars, chars_per_token), size


def file_kind(path: str, extension: str) -> str:
    """Return "text", "binary" or "unreadable", reading at most SNIFF_BYTES bytes.

    The same answer as check_file's status (without excludes), but a file
    with a binary extension is not opened, and any other file is judged by
    its first bytes only. So a read error after those bytes is not seen: such
    a file is "text" here and "unreadable" in check_file.
    """
    if extension in BINARY_EXTENSIONS:
        return "binary"
    try:
        with open(path, "rb") as stream:
            head = stream.read(SNIFF_BYTES)
    except OSError:
        return "unreadable"
    return "binary" if sniff_encoding(head) is None else "text"
