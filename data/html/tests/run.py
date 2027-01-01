"""Test a fresh HTML reader installation in debug and release builds."""
import argparse
import html.entities
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

PACKAGE = Path(__file__).resolve().parents[1]


def cases(exe):
    def run(*args):
        return subprocess.check_output([exe, *args], timeout=10)

    assert run() == b"html passed\n"
    entities = dict(html.entities.name2codepoint, apos=39)
    for name in ("amp", "lt", "gt", "quot", "copy", "reg"):
        entities[name.upper()] = entities[name]
    refs = "".join(f"&{name};" for name in entities)
    expected = "".join(map(chr, entities.values())).encode()
    assert run(refs) == expected
    assert run(f'<p a="{refs}">', "attr") == expected

    points = (1, 127, 160, 2047, 2048, 0xD7FF, 0xE000, 65535, 65536, 0x10FFFF)
    for fmt in ("&#{};", "&#x{:x};", "&#X{:X};"):
        assert run("".join(fmt.format(n) for n in points)) == "".join(map(chr, points)).encode()
    assert run("&#0;&#xD800;&#x110000;&#" + "9" * 3000 + ";&#128;") == "����€".encode()
    literal = "&aMp;&amp &#x; &#-1; &unknown; &; &#123 &#xzz; &ampersand;"
    assert run(literal) == literal.encode()
    assert run("&am<span>p;</span> &amp;lt;") == b"&amp; &lt;"
    assert run("\ufeff2 < 3<!-- fake > --> &gt; 1") == b"2 < 3 > 1"
    assert run("aa <!-- unterminated") == b"aa "
    assert run("bb <a name='unterminated") == b"bb "
    assert run("<SCRIPT>&amp;<p>") == b"&amp;<p>"
    assert run("<p a='1 > 2' a=3>", "attr") == b"1 > 2"
    for bad in (b"\xc0\x80", b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"\xff", b"\xe0\x83", b"\xf0\x90"):
        assert run(bad) == b"-4"

    # Every prefix of a tag, reference or raw closing tag must be safe at EOF.
    sample = "<!--x--><p disabled a='1 > 2' b=c>🌙&#x1f319;<script>1<2</script></p>"
    for stop in range(len(sample) + 1):
        run(sample[:stop]).decode()
    rng = random.Random(31)
    tokens = ["<", ">", "</", "'", '"', "=", " ", "a", "&#", "&", ";", "ไทย",
              "<!--", "-->", "<li>", "<td>", "<script>", "</table>", "</script>"]
    for _ in range(32):
        run("".join(rng.choices(tokens, k=256))).decode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        app = root / "consumer"

        def luma(*params):
            subprocess.run(["luma", *params], cwd=app, check=True, timeout=30)

        subprocess.run(["luma", "new", "consumer"], cwd=root, check=True, timeout=20)
        if args.catalog:
            import tomllib

            releases = tomllib.loads((PACKAGE.parents[1] / "catalog/html.toml").read_text())
            version = releases["latest"]
            luma("install", "html")
            lock = (app / "luma.lock").read_bytes()
            assert releases[version]["rev"].encode() in lock
            luma("install", f"html@{version}")
            assert (app / "luma.lock").read_bytes() == lock
            (app / ".luma").rename(root / "original-cache")
            luma("install", "--locked")
            luma("install", "--locked", "--offline")
        else:
            luma("install", "--path", str(PACKAGE))
        for source in ("tests/consumer.lm", "examples/table.lm"):
            shutil.copyfile(PACKAGE / source, app / "src/main.lm")
            for profile in ("debug", "release"):
                luma("build", *(["--release"] if profile == "release" else []))
                exe = app / "build" / profile / "consumer"
                if source == "examples/table.lm":
                    assert subprocess.check_output([exe], timeout=5) == b"09:30\nMon\na&b\n"
                else:
                    cases(exe)
                print(profile, source, "passed")


if __name__ == "__main__":
    main()
