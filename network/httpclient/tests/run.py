"""Check the installed package against disposable loopback servers."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from select import select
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

    def do_POST(self):
        if self.path == "/upload":
            # Wait without reading the request body.
            time.sleep(3)
            self.close_connection = True
            return
        data = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/reuse":
            self.do_GET()
            return
        self.server.posts.append((self.path, self.headers, data))
        if self.path == "/drop":
            self.close_connection = True
            return
        if self.path in ("/trickle", "/oversize", "/short", "/large", "/stall"):
            self.do_GET()
            return
        status = {"/move": 307, "/challenge": 401, "/wrong": 421, "/empty": 204}.get(self.path, 201)
        self.send_response(status)
        if status == 307:
            self.send_header("Location", "/echo")
        if status == 401:
            self.send_header("WWW-Authenticate", 'Basic realm="example"')
        body = {201: data, 421: b"wrong"}.get(status, b"")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/reuse":
            ok = all(self.headers.get(name) == "x" * 4096 for name in ("X-A", "X-B", "X-C"))
            self.send_response(204 if ok else 400)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            return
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
        server.posts = []
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http{'s' if tls else ''}://127.0.0.1:{server.server_port}", server.posts
        finally:
            server.shutdown()
            thread.join()


def check(binary, url, expected, *options):
    run = subprocess.run([binary, url, *options], env=dict(os.environ, G_DEBUG="fatal-warnings"),
                         text=True, stdout=subprocess.PIPE, check=True, timeout=8)
    assert run.stdout.split() == expected.split(), (url, options, expected, run.stdout)


def check_post(binary, plain, secure, posts):
    mime = "application/octet-stream"
    form = b"name=Luma+Lang&n=42"
    for mode, content_type, payload in (("form", "application/x-www-form-urlencoded", form),
                                        ("empty", "text/plain; charset=utf-8", b""),
                                        ("binary", mime, PAYLOAD)):
        posts.clear()
        check(binary, plain + "/echo", f"201 {len(payload)}", mode, content_type)
        assert len(posts) == 1
        path, headers, data = posts[0]
        assert path == "/echo" and data == payload
        assert headers.get_all("Content-Type") == [content_type]
        assert headers.get_all("X-Token") == ["abc"]
        assert headers.get_all("Content-Length") == [str(len(payload))]
        assert "Transfer-Encoding" not in headers

    posts.clear()
    check(binary, plain + "/empty", "204 0", "alias", mime)
    assert len(posts) == 1 and posts[0][2] == PAYLOAD
    for path, result in (("/move", "307 0"), ("/challenge", "401 0"), ("/wrong", "421 5"),
                         ("/drop", "transport"), ("/oversize", "too_large"), ("/large", "too_large"),
                         ("/short", "truncated")):
        posts.clear()
        check(binary, plain + path, result, "binary", mime)
        assert len(posts) == 1, (path, len(posts))
        assert posts[0][0] == path and posts[0][2] == PAYLOAD

    posts.clear()
    for mode in ("invalid", "missing", "duplicate", "framing"):
        check(binary, plain + "/echo", "invalid", mode, mime)
    for value in ("", "json", "/json", "text/", "a b/c", "a/b/c", "a/b\r\nX: c", "a/" + "x" * 4095):
        check(binary, plain + "/echo", "invalid", "binary", value)
    assert not posts
    check(binary, secure + "/echo", "certificate", "binary", mime)
    for path, mode in (("/stall", "deadline"), ("/trickle", "deadline"), ("/upload", "upload")):
        start = time.monotonic()
        check(binary, plain + path, "timeout", mode, mime)
        elapsed = time.monotonic() - start
        assert 0.20 <= elapsed < 2.0, (path, elapsed)


def check_reuse(binary, plain, method):
    # Sample at the same point after each batch, with the client idle.
    samples = []
    with subprocess.Popen([binary, plain + "/reuse", method, "x" * 4096],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            status = Path(f"/proc/{proc.pid}/status")
            for batch in range(6):
                assert select([proc.stdout], [], [], 15)[0], "client stalled"
                assert proc.stdout.readline().strip() == str(batch)
                samples.append(int(status.read_text().split("VmRSS:")[1].split()[0]))
                proc.stdin.write("\n")
                proc.stdin.flush()
            assert proc.wait(timeout=5) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
    assert max(samples) - min(samples) < 3072, (method, samples)
    print(method, "RSS in KiB after each 96 requests", samples)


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
    test_post = True
    if "--catalog" in sys.argv:
        import tomllib

        catalog = tomllib.loads((PACKAGE.parents[1] / "catalog/httpclient.toml").read_text())
        version = catalog["latest"]
        test_post = tuple(map(int, version.split("."))) >= (0, 4, 0)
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
    with serve() as (plain, posts), serve(tls) as (secure, _):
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
            # The longest allowed name and value fill the native scratch buffer.
            check(binary, plain + "/headers", f"200 token=[] other=None host={host}",
                  "N" * 64, "v" * 4096)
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

        if test_post:
            shutil.copy(PACKAGE / "tests/post.lm", root / "src/main.lm")
            for mode, flags in MODES:
                subprocess.run(["luma", "build", *flags], cwd=root, check=True)
                check_post(root / "build" / mode / "fetch", plain, secure, posts)
                print("PASS", mode, "POST bytes, headers, single send, limits and deadlines")

            if Path("/proc/self/status").exists():
                shutil.copy(PACKAGE / "tests/reuse.lm", root / "src/main.lm")
                for mode, flags in MODES:
                    subprocess.run(["luma", "build", *flags], cwd=root, check=True)
                    for method in ("GET", "POST"):
                        check_reuse(root / "build" / mode / "fetch", plain, method)
