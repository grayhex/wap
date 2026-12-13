"""Run inside a one-off app container with the portal stopped."""

import hashlib
import sqlite3
import sys
import tarfile
from pathlib import Path

root = Path("/data")


def restore(stream):
    if any(root.iterdir()):
        sys.exit("Том content не пуст. Выберите новый том для восстановления.")
    # All stored paths are regular files in the volume root, including SQLite WAL.
    with tarfile.open(fileobj=stream, mode="r|gz") as archive:
        for member in archive:
            if member.isdir() and member.name in (".", "./"):
                continue
            path = Path(member.name)
            if (
                not member.isfile()
                or path.parent != Path(".")
                or path.name in ("", "..")
            ):
                sys.exit("Недопустимый путь или тип файла в архиве")
            with (
                archive.extractfile(member) as src,
                (root / path.name).open("xb") as dst,
            ):
                while data := src.read(1024 * 1024):
                    dst.write(data)


def check(full):
    with sqlite3.connect((root / "signal.db").as_uri() + "?mode=rw", uri=True) as db:
        if db.execute("pragma quick_check").fetchone() != ("ok",):
            sys.exit("Ошибка проверки SQLite")
        if db.execute("pragma foreign_key_check").fetchone():
            sys.exit("Нарушена целостность ссылок SQLite")
        for digest, size, preview in db.execute("select hash,bytes,preview from files"):
            if len(digest) != 64 or not all(c in "0123456789abcdef" for c in digest):
                sys.exit("Ошибка идентификатора файла")
            blob = root / digest
            if blob.stat().st_size != size or (
                preview and not blob.with_suffix(".png").is_file()
            ):
                sys.exit(f"Проверьте файл и миниатюру {digest}")
            if full:
                with blob.open("rb") as src:
                    if hashlib.file_digest(src, "sha256").hexdigest() != digest:
                        sys.exit(f"Неверная контрольная сумма {digest}")


if __name__ == "__main__":
    if sys.argv[1] == "restore":
        restore(sys.stdin.buffer)
    check(full=sys.argv[1] != "backup")
