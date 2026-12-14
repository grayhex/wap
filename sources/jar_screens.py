"""Build the bundled SHA-256 → display file from JARchive resolution-v1."""

import csv
import gzip
import hashlib
import itertools
import struct
import sys
from pathlib import Path

DIGEST = "e966ee3d51d615d286e3e7278fd242666346730cf3c519ca60aa86b8a0149508"


def build(path):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != DIGEST:
            raise ValueError("Expected jarchive-resolution-v5.3.csv.gz")
    entries = []
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            # Neither the drawing area nor the first of several alternatives
            # is necessarily the screen. Only use the upstream preferred value.
            if size := row["v5_preferred_display_candidate"]:
                w, h = map(int, size.split("x"))
                entries.append(
                    struct.pack(">32sHH", bytes.fromhex(row["sha256"]), w, h)
                )
    entries.sort()
    if len(entries) != 419480 or any(
        a[:32] == b[:32] for a, b in itertools.pairwise(entries)
    ):
        raise ValueError("Unexpected record count or duplicate SHA-256")
    with Path("seed/screens.bin").open("wb") as f:
        f.writelines(entries)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
