from collections.abc import Generator
from contextlib import contextmanager
import gzip
from pathlib import Path
from typing import TextIO


@contextmanager
def open_reader(file_path: Path) -> Generator[TextIO, None, None]:
    """Context manager to open a text file for reading, handling gzip compression.

    Parameters
    ----------
    file_path : Path
        Path to the source file. If ending in .gz, it will be read with gzip
        decompression using UTF-8 encoding.

    Yields
    ------
    TextIO
        Open UTF-8 text file handle for reading from `file_path`.
    """
    if file_path.suffix == ".gz":
        with gzip.open(file_path, "rt", encoding="utf-8") as f:
            yield f
    else:
        with open(file_path, "r", encoding="utf-8") as f:
            yield f
