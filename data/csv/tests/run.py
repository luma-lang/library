"""Compare CSV parsing and quoting with Python in a fresh Luma project."""

import argparse
import csv
import io
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

PACKAGE = Path(__file__).resolve().parents[1]
LUMA = os.environ.get("LUMA", "luma")


def py_quote_field(value: str) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=",", quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow([value, "x"])
    row = buf.getvalue()
    assert row.endswith(",x\r\n")
    return row[:-4]


def py_encode_rows(rows: list[list[str]], lineterminator: str = "\r\n") -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=",", quoting=csv.QUOTE_MINIMAL, lineterminator=lineterminator)
    writer.writerows(rows)
    return buf.getvalue()


def consumer_binary(app: Path, profile: str) -> Path:
    exe = app / "build" / profile / ("consumer.exe" if os.name == "nt" else "consumer")
    if exe.exists():
        return exe
    return app / "build" / profile / "consumer"


def cases(exe: Path):
    def run(*args: str) -> bytes:
        out = subprocess.check_output([str(exe), *args], timeout=10)
        return out.replace(b"\r\n", b"\n")

    assert run() == b"csv passed\n"

    # Valid RFC 4180 documents
    for valid in [
        "",
        "a,b,c",
        "a,b\n1,2\n",
        "a,b\r\n1,2\r\n",
        '"a,b","say ""hi"""\r\n"line1\nline2",',
        ',,""',
        "\n",
        "a,b\n\nc,d",
        "\ufeffid,name\n1,Alice",
    ]:
        assert run(valid) == b"true\n", repr(valid)

    # Malformed RFC 4180 documents
    for bad in [
        '"',
        '"""',
        '"unclosed',
        'a,b\n"unclosed\nc,d',
        'ab"cd,ef',
        'a, "b"',
        '"b" ,c',
        '"abc"xyz,def',
    ]:
        assert run(bad) == b"false\n", repr(bad)

    # Row/col counts & header lookups
    assert run("a,b\n1,2\n", "rows") == b"2\n"
    assert run("a,b\n1,2\n", "cols", "0") == b"2\n"
    assert run("a,b\n1,2\n", "cols", "2") == b"-1\n"
    assert run("a,b\n\nc,d", "rows") == b"3\n"
    assert run("a,b\n\nc,d", "cols", "1") == b"1\n"
    assert run("\ufeffid,\"full,name\"\n1,Alice", "header", "id") == b"0\n"
    assert run("\ufeffid,\"full,name\"\n1,Alice", "header", "full,name") == b"1\n"
    assert run("\ufeffid,\"full,name\"\n1,Alice", "header", "missing") == b"-1\n"

    # Preserve a literal BOM at the start of a field while still accepting
    # the optional document BOM. Exercise adjacent escapes in both writers.
    assert run("\ufeffid", "quote", '"\ufeffid"') == b"ok\n"
    dense = '"' * 4096
    assert run(dense, "quote", py_quote_field(dense)) == b"ok\n"

    # Randomized comparison against Python's csv module (ASCII + quotes + commas + newlines)
    randomizer = random.Random(42)
    alphabet = 'abcXYZ0123 ,;"\'\t\r\n-_'
    if os.name != "nt":
        alphabet += "ไทยé日本🌙"

    for size in [0, 1, 5, 32, 128]:
        value = "".join(randomizer.choices(alphabet, k=size))
        expected_quoted = py_quote_field(value)
        assert run(value, "quote", expected_quoted) == b"ok\n", repr(value)

    for trial in range(12):
        num_rows = randomizer.randint(1, 5)
        num_cols = randomizer.randint(1, 4)
        rows = [
            ["".join(randomizer.choices(alphabet, k=randomizer.randint(0, 16))) for _ in range(num_cols)]
            for _ in range(num_rows)
        ]
        eol = "\r\n" if trial % 2 == 0 else "\n"
        # Older Python writers leave CR unquoted if the terminator is LF.
        if any("\r" in cell for row in rows for cell in row):
            eol = "\r\n"
        encoded = py_encode_rows(rows, lineterminator=eol)
        if trial % 3 == 0:
            encoded = "\ufeff" + encoded

        assert run(encoded) == b"true\n"
        assert run(encoded, "rows") == f"{num_rows}\n".encode()
        assert run(encoded, "cols", str(num_rows)) == b"-1\n"

        for r_idx, row in enumerate(rows):
            assert run(encoded, "cols", str(r_idx)) == f"{len(row)}\n".encode()
            for c_idx, cell in enumerate(row):
                assert run(encoded, "cell", str(r_idx), str(c_idx), cell) == b"ok\n", (r_idx, c_idx, cell)
            assert run(encoded, "cell", str(r_idx), str(len(row)), "") == b"none\n"
        assert run(encoded, "cell", str(num_rows), "0", "") == b"none\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", action="store_true")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        app = root / "consumer"

        def luma(*params: str):
            subprocess.run([LUMA, *params], cwd=app, check=True, timeout=60)

        subprocess.run([LUMA, "new", "consumer"], cwd=root, check=True, timeout=30)
        shutil.copyfile(PACKAGE / "tests/consumer.lm", app / "src/main.lm")

        if args.catalog:
            import tomllib

            catalog = PACKAGE.parents[1] / "catalog/csv.toml"
            releases = tomllib.loads(catalog.read_text(encoding="utf-8"))
            version = releases["latest"]
            luma("install", "csv")
            lock = (app / "luma.lock").read_bytes()
            assert releases[version]["rev"].encode() in lock
            luma("install", f"csv@{version}")
            assert (app / "luma.lock").read_bytes() == lock
            (app / ".luma").rename(root / "original-cache")
            luma("install", "--locked")
            luma("install", "--locked", "--offline")
        else:
            luma("install", "--path", str(PACKAGE))

        for profile in ("debug", "release"):
            luma("build", *(["--release"] if profile == "release" else []))
            cases(consumer_binary(app, profile))
            print(profile, "CSV passed")


if __name__ == "__main__":
    main()
