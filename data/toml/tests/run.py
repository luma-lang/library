"""Compare TOML parsing and quoting with Python tomllib in a fresh Luma project."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib

PACKAGE = Path(__file__).resolve().parents[1]
ROOT = PACKAGE.parents[1]
LUMA = os.environ.get("LUMA", "luma")


def consumer_binary(app: Path, profile: str) -> Path:
    exe = app / "build" / profile / ("consumer.exe" if os.name == "nt" else "consumer")
    if exe.exists():
        return exe
    return app / "build" / profile / "consumer"


def run_cmd(cmd: list[str], cwd: Path) -> str:
    out = subprocess.check_output(cmd, cwd=cwd, timeout=60)
    return out.decode("utf-8")


def invoke(binary: Path, tmpdir: Path, cmd: str, payload: str, *extra: str) -> str:
    in_file = tmpdir / "input.txt"
    in_file.write_bytes(payload.encode("utf-8"))
    out = run_cmd([str(binary), cmd, str(in_file), *extra], tmpdir)
    out = out.replace("\r\n", "\n")
    return out[:-1] if out.endswith("\n") else out


VALID_DOCS = [
    "",
    "# comment only\n",
    'title = "TOML Example"\n',
    '"" = "empty key"\n',
    'a.b.c = 42\na.b.d = true\n',
    "[a.b]\nx = 1\n[a]\ny = 2\n",
    "[[products]]\nname = \"Hammer\"\nsku = 738594937\n\n[[products]]\n\n[[products]]\nname = \"Nail\"\nsku = 284758393\ncolor = \"gray\"\n",
    'inline = { a = 1, b = { c = "hi" }, d = [1, 2, 3,] }\n',
    's1 = "escaped \\b\\t\\n\\f\\r\\"\\\\\\u0041\\U0001F319"\n',
    "s2 = 'literal \\n \\t path'\n",
    's3 = """\nline 1 \\\n   line 2 ""quoted"" """\n',
    "s4 = '''\nfirst\n''two''\n'''\n",
    "i1 = +99\ni2 = 0\ni3 = -0\ni4 = 1_000_000\ni5 = 0xdead_beef\ni6 = 0o755\ni7 = 0b1101_0110\n",
    "f1 = +1.0\nf2 = 3.1415\nf3 = -0.01\nf4 = 5e+22\nf5 = 1e06\nf6 = -2E-2\nf7 = 6.626e-34\nf8 = inf\nf9 = +inf\nf10 = -inf\nf11 = nan\nf12 = +nan\nf13 = -nan\n",
    "d1 = 1979-05-27T07:32:00Z\nd2 = 1979-05-27T00:32:00-07:00\nd3 = 1979-05-27 07:32:00.999999\nd4 = 2024-02-29\nd5 = 07:32:00.123456\n",
    "crlf = 1\r\n[tbl]\r\nk = 'v'\r\n",
]

INVALID_DOCS = [
    "a = 1\na = 2\n",
    "[a]\nx = 1\n[a]\ny = 2\n",
    "a.b = 1\n[a]\nc = 2\n",
    "[a.b]\nx = 1\n[a]\nb.y = 2\n",
    "a = { x = 1, }\n",
    "a = { x = 1\ny = 2 }\n",
    "a = { x = 1 }\na.y = 2\n",
    "a = [1]\n[[a]]\nx = 1\n",
    "a = 01\n",
    "a = 1__2\n",
    "a = _1\n",
    "a = 1_\n",
    "a = +0x10\n",
    "a = 1.\n",
    "a = .5\n",
    "d = 2023-02-29\n",
    "d = 2024-13-01\n",
    "t = 24:00:00\n",
    's = "\\uD800"\n',
    's = "\\x41"\n',
    "s = \"unterminated\n",
    "{ a = 1 }\n",
    "a = " + "[" * 66 + "]" * 66 + "\n",
]


def check_binary(binary: Path, tmpdir: Path) -> None:
    # 1. Self-test inside consumer
    out = run_cmd([str(binary), "selftest"], tmpdir).replace("\r\n", "\n").strip()
    assert out == "SELFTEST_OK", f"selftest failed: {out}"

    # 2. Valid corpus must agree with Python tomllib
    for idx, doc in enumerate(VALID_DOCS):
        parsed = tomllib.loads(doc)
        res = invoke(binary, tmpdir, "valid", doc).strip()
        assert res == "1", f"expected valid=1 for VALID_DOCS[{idx}], got {res!r}:\n{doc}"
        # Verify top-level scalar values match tomllib
        for key, expected in parsed.items():
            raw = invoke(binary, tmpdir, "get", doc, key)
            assert raw.startswith("OK:"), f"get({key!r}) failed on VALID_DOCS[{idx}]: {raw}"
            val = raw[3:]
            if isinstance(expected, bool):
                b = invoke(binary, tmpdir, "as_bool", val)
                assert b == f"OK:{'true' if expected else 'false'}", f"bool mismatch for {key}: {b} vs {expected}"
            elif isinstance(expected, int):
                i = invoke(binary, tmpdir, "as_int", val)
                assert i == f"OK:{expected}", f"int mismatch for {key}: {i} vs {expected}"
            elif isinstance(expected, str):
                s = invoke(binary, tmpdir, "as_string", val)
                assert s == f"OK:{expected}", f"string mismatch for {key}: {s!r} vs {expected!r}"
                rs = invoke(binary, tmpdir, "read_string", doc, key)
                assert rs == f"OK:{len(expected.encode('utf-8'))}", f"read_string len mismatch for {key}: {rs}"

    # 3. Invalid corpus must be rejected by both tomllib (except depth) and Luma
    for idx, doc in enumerate(INVALID_DOCS):
        if idx != len(INVALID_DOCS) - 1:
            try:
                tomllib.loads(doc)
                raise AssertionError(f"tomllib unexpectedly accepted INVALID_DOCS[{idx}]: {doc!r}")
            except tomllib.TOMLDecodeError:
                pass
        res = invoke(binary, tmpdir, "valid", doc).strip()
        assert res == "0", f"expected valid=0 for INVALID_DOCS[{idx}], got {res!r}:\n{doc}"

    # 4. NUL escape rejected (Luma strings are NUL-terminated)
    assert invoke(binary, tmpdir, "valid", 's = "\\u0000"\n').strip() == "0"

    # 5. Real repository TOML files (all luma.toml and catalog/*.toml)
    repo_tomls = sorted(
        list(ROOT.glob("*/*/luma.toml")) + list((ROOT / "catalog").glob("*.toml"))
    )
    assert len(repo_tomls) >= 5, f"expected repo toml files, found {len(repo_tomls)}"
    for path in repo_tomls:
        doc = path.read_text(encoding="utf-8")
        expected = tomllib.loads(doc)
        assert invoke(binary, tmpdir, "valid", doc).strip() == "1", f"failed valid on {path}"
        if "package" in expected and isinstance(expected["package"], dict):
            pkg_raw = invoke(binary, tmpdir, "get", doc, "package")
            assert pkg_raw.startswith("OK:"), f"get(package) failed on {path}"
            name_raw = invoke(binary, tmpdir, "get", pkg_raw[3:], "name")
            assert name_raw.startswith("OK:"), f"get(package.name) failed on {path}"
            name_dec = invoke(binary, tmpdir, "as_string", name_raw[3:])
            assert name_dec == f"OK:{expected['package']['name']}", f"name mismatch on {path}"
        if "latest" in expected and isinstance(expected["latest"], str):
            lat_raw = invoke(binary, tmpdir, "get", doc, "latest")
            assert lat_raw.startswith("OK:"), f"get(latest) failed on {path}"
            lat_dec = invoke(binary, tmpdir, "as_string", lat_raw[3:])
            assert lat_dec == f"OK:{expected['latest']}", f"latest mismatch on {path}"

    # 6. quote() round-trip through Python tomllib
    quote_samples = [
        "",
        "plain",
        'quote " and \\ slash',
        "line1\nline2\r\ntab\there\b\f",
        "emoji 🌙 ภาษาไทย",
        "\x01\x1f\x7f",
    ]
    for sample in quote_samples:
        quoted = invoke(binary, tmpdir, "quote", sample)
        parsed = tomllib.loads(f"v = {quoted}\n")
        assert parsed["v"] == sample, f"quote round-trip failed for {sample!r}: got {quoted!r}"

    # 7. Regression: implicit parent table + dotted keys (and explicit negative controls)
    implicit_doc = "[store.products.stock]\nx = 8\n\n[store]\nproducts.tax = 1\n"
    assert tomllib.loads(implicit_doc)["store"]["products"]["tax"] == 1
    assert invoke(binary, tmpdir, "valid", implicit_doc).strip() == "1"
    st = invoke(binary, tmpdir, "get", implicit_doc, "store")
    assert st.startswith("OK:")
    pr = invoke(binary, tmpdir, "get", st[3:], "products")
    assert pr.startswith("OK:")
    tx = invoke(binary, tmpdir, "get", pr[3:], "tax")
    assert tx.startswith("OK:") and invoke(binary, tmpdir, "as_int", tx[3:]) == "OK:1"
    assert invoke(binary, tmpdir, "valid", "[store.products]\nx = 8\n\n[store]\nproducts.tax = 1\n").strip() == "0"
    assert invoke(binary, tmpdir, "valid", "[store.products.stock]\nx = 8\n\n[store]\nproducts.tax = 1\n\n[store.products]\ny = 2\n").strip() == "0"

    # 8. Regression: chained lookup at 63/64 depth boundary under [pkg]
    doc63 = "[pkg]\nitems=" + "[" * 63 + "1" + "]" * 63 + "\n"
    assert invoke(binary, tmpdir, "valid", doc63).strip() == "1"
    p63 = invoke(binary, tmpdir, "get", doc63, "pkg")
    assert p63.startswith("OK:")
    it63 = invoke(binary, tmpdir, "get", p63[3:], "items")
    assert it63.startswith("OK:")
    doc64 = "[pkg]\nitems=" + "[" * 64 + "1" + "]" * 64 + "\n"
    assert invoke(binary, tmpdir, "valid", doc64).strip() == "0"
    assert invoke(binary, tmpdir, "get", doc64, "pkg") == "ERR:-1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", action="store_true")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="luma_toml_test_") as temp:
        root = Path(temp)
        app = root / "consumer"

        def luma(*params: str):
            subprocess.run([LUMA, *params], cwd=app, check=True, timeout=60)

        subprocess.run([LUMA, "new", "consumer"], cwd=root, check=True, timeout=30)
        shutil.copyfile(PACKAGE / "tests/consumer.lm", app / "src/main.lm")

        if args.catalog:
            catalog = PACKAGE.parents[1] / "catalog/toml.toml"
            releases = tomllib.loads(catalog.read_text(encoding="utf-8"))
            version = releases["latest"]
            luma("install", "toml")
            lock = (app / "luma.lock").read_bytes()
            assert releases[version]["rev"].encode() in lock
            luma("install", f"toml@{version}")
            assert (app / "luma.lock").read_bytes() == lock
            (app / ".luma").rename(root / "original-cache")
            luma("install", "--locked")
            luma("install", "--locked", "--offline")
        else:
            luma("install", "--path", str(PACKAGE))

        for profile in ("debug", "release"):
            luma("build", *(["--release"] if profile == "release" else []))
            check_binary(consumer_binary(app, profile), root)
            print(profile, "TOML passed")


if __name__ == "__main__":
    main()
