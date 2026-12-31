"""Check the installed package against disposable loopback servers."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
from threading import Thread
import time

PACKAGE = Path(__file__).resolve().parents[1]
PAYLOAD = bytes(range(256)) * 32
MODES = (("debug", []), ("release", ["--release"]))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/stall":
            time.sleep(3)
            return
        if self.path == "/trickle":
            self.send_response(200)
            self.send_header("Content-Length", "60")
            self.end_headers()
            try:
                for _ in range(60):
                    self.wfile.write(b"x")
                    time.sleep(0.05)
            except (BrokenPipeError, ConnectionResetError):
                pass  # The client should have hit its total deadline.
            return
        if self.path == "/headers":
            token = self.headers.get_all("X-Token") or []
            body = f"token={token} other={self.headers.get('X-Other')} host={self.headers.get('Host')}".encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path in ("/chunked", "/oversize"):
            self.send_response(200)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for block in (PAYLOAD[:127], PAYLOAD[127:]):
                self.wfile.write(b"%x\r\n" % len(block) + block + b"\r\n")
            if self.path == "/oversize":
                self.wfile.write(b"1\r\nz\r\n")
            self.wfile.write(b"0\r\n\r\n")
            return
        status = {"/missing": 404, "/redirect": 302, "/empty": 204}.get(self.path, 200)
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/")
        size = 0 if status in (204, 302) else len(PAYLOAD)
        self.send_header("Content-Length", str(size + (self.path == "/large")))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.path != "/large":
            self.wfile.write(PAYLOAD[:17 if self.path == "/short" else size])


@contextmanager
def serve(tls=None):
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        if tls:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http{'s' if tls else ''}://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def check(binary, url, expected, *options):
    run = subprocess.run([binary, url, *options], env=dict(os.environ, G_DEBUG="fatal-warnings"),
                         text=True, stdout=subprocess.PIPE, check=True, timeout=8)
    assert run.stdout.split() == expected.split(), (url, options, expected, run.stdout)


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / "src").mkdir()
    shutil.copy(PACKAGE / "tests/client.lm", root / "src/main.lm")
    (root / "luma.toml").write_text("""[package]
name = "fetch"
version = "0.1.0"
edition = "2026"

[dependencies.native]
libs = ["soup-3.0", "gio-2.0", "gobject-2.0", "glib-2.0"]
""")
    if "--catalog" in sys.argv:
        import tomllib

        catalog = tomllib.loads((PACKAGE.parents[1] / "catalog/httpclient.toml").read_text())
        version = catalog["latest"]
        subprocess.run(["luma", "install", "httpclient"], cwd=root, check=True)
        pins = (root / "luma.lock").read_bytes()
        assert catalog[version]["rev"].encode() in pins
        subprocess.run(["luma", "install", f"httpclient@{version}"], cwd=root, check=True)
        assert (root / "luma.lock").read_bytes() == pins
        (root / ".luma").rename(root / "original-cache")
        subprocess.run(["luma", "install", "--locked"], cwd=root, check=True)
        subprocess.run(["luma", "install", "--locked", "--offline"], cwd=root, check=True)
    else:
        subprocess.run(["luma", "install", "--path", PACKAGE], cwd=root, check=True)
    cert, key = root / "server.pem", root / "server.key"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-days", "1", "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", key, "-out", cert], stderr=subprocess.PIPE, check=True)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    with serve() as plain, serve(tls) as secure:
        for mode, flags in MODES:
            subprocess.run(["luma", "build", *flags], cwd=root, check=True)
            binary = root / "build" / mode / "fetch"
            body = f"{len(PAYLOAD)} {sum(PAYLOAD)}"
            for path, expected in (("/", "200 " + body), ("/chunked", "200 " + body),
                                   ("/missing", "404 " + body), ("/empty", "204 0 0"),
                                   ("/redirect", "302 0 0"), ("/oversize", "too_large"),
                                   ("/large", "too_large"), ("/short", "truncated"),
                                   ("/stall", "timeout")):
                check(binary, plain + path, expected)
            check(binary, "file:///tmp", "invalid")
            check(binary, plain + "/", "cancelled", "cancel")
            check(binary, plain + "/stall", "cancelled", "interrupt")
            check(binary, secure + "/", "certificate")
            check(binary, secure + "/", "200 8192", cert)
            print("PASS", mode, "HTTP and TLS, limits, timeout, cancellation and status handling")

        shutil.copy(PACKAGE / "tests/deadline.lm", root / "src/main.lm")
        for mode, flags in MODES:
            subprocess.run(["luma", "build", *flags], cwd=root, check=True)
            binary = root / "build" / mode / "fetch"
            for ms in ("-1", "0", "3600001", "9223372036854775807"):
                check(binary, plain + "/", "invalid", ms, "2")
            for seconds in ("0", "3601"):
                check(binary, plain + "/", "invalid", "5000", seconds)
            check(binary, plain + "/large", "too_large", "5000", "2")
            check(binary, secure + "/", "certificate", "5000", "2")
            start = time.monotonic()
            check(binary, plain + "/", "200 8192", "3600000", "2")
            assert time.monotonic() - start < 1.5, "timer delayed a fast response"
            for path in ("/stall", "/trickle"):
                start = time.monotonic()
                check(binary, plain + path, "timeout", "250", "2")
                elapsed = time.monotonic() - start
                assert 0.20 <= elapsed < 1.5, (path, elapsed)
            print("PASS", mode, "total deadline on stalled headers and a trickling body")

        shutil.copy(PACKAGE / "tests/headers.lm", root / "src/main.lm")
        for mode, flags in MODES:
            subprocess.run(["luma", "build", *flags], cwd=root, check=True)
            binary = root / "build" / mode / "fetch"
            host = plain.removeprefix("http://")
            for sent, token, other in (((), [], None), (("X-Token", "abc 123"), ["abc 123"], None),
                                       (("x-token", "one", "X-Other", "", "X-Token", "two"), ["two"], ""),
                                       (("X-Other", "a\tb", "X-Token", "~!#$%&'*+-.^_`|"), ["~!#$%&'*+-.^_`|"], "a\tb")):
                check(binary, plain + "/headers", f"200 token={token} other={other} host={host}", *sent)
            # Replacing a field frees its full size, including when the case changes.
            repeated = ("X-Token", "a" * 4096) * 4
            check(binary, plain + "/headers", f"200 token=['last'] other=keep host={host}",
                  "X-Other", "keep", *repeated, "x-token", "last")

            # Names, values and two separator bytes per field use exactly 16 KiB.
            names = ("X-A", "X-B", "X-C", "X-D")
            full = tuple(part for name in names for part in (name, "a" * (4096 - len(name) - 2)))
            expected = f"200 token=[] other=None host={host}"
            check(binary, plain + "/headers", expected, *full)
            check(binary, plain + "/headers", expected, *full, "x-a", full[1])
            check(binary, plain + "/headers", "invalid", *full, "x-a", full[1] + "b")
            check(binary, plain + "/headers", "invalid", *full[:-1], full[-1] + "b")
            check(binary, plain + "/headers", "invalid", *full, "X-E", "", "x-a", "")
            # A caller can change the stored fields directly.
            for fields in ("X-Token\n", "X-Token\nvalue", "Host\nother.invalid\n", "X-Token\nvalue\r\n"):
                check(binary, plain + "/headers", "invalid", fields)
            check(binary, secure + "/headers", "certificate", "X-Token", "abc")
            for name, value in (("", "v"), ("X Token", "v"), ("X-Token:", "v"), ("X-Token", "a\r\nX-Other: b"),
                                ("X-Token", "a\nb"), ("X-Token", "caf\u00e9"), ("X-Token", "v" * 4097),
                                ("N" * 65, "v"), ("Host", "other.invalid"), ("connection", "keep-alive"),
                                ("Content-Length", "5"), ("Transfer-Encoding", "chunked")):
                check(binary, plain + "/headers", "invalid", "X-Other", "kept", name, value)
                check(binary, plain + "/headers", "invalid", name, value, "X-Other", "added later")
            print("PASS", mode, "request headers sent, replaced and refused when invalid")
