"""Check a fresh Luma HTTP application through real loopback sockets."""
import argparse
from contextlib import ExitStack, contextmanager
from http.client import parse_headers
from io import BytesIO
import os
from pathlib import Path
from select import select
import shutil
import socket
import subprocess
import sys
import tempfile
import time

PACKAGE = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
HEALTH = b"GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n"
CLOSE = HEALTH[:-2] + b"Connection: close\r\n\r\n"
JSON = b'{"ok":true}\n'
# Methods listed in the Allow header of a 405 response.
METHODS = {"GET", "HEAD", "OPTIONS", "POST"}


def port_number():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


@contextmanager
def server(exe, port, *args, persistent=False, address=HOST):
    with subprocess.Popen([exe, *args]) as proc:
        try:
            deadline = time.monotonic() + 5
            while True:
                if proc.poll() is not None:
                    raise RuntimeError(f"server exited with {proc.returncode}")
                try:
                    request(port, CLOSE if persistent else HEALTH, expected=JSON, mime="application/json", address=address)
                    break
                except ConnectionRefusedError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.02)
            yield proc.pid
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)


def request(port, *parts, code=200, expected=None, mime=None, pause=0.02, sent=None, address=HOST):
    with socket.create_connection((address, port), timeout=4) as sock:
        for i, part in enumerate(parts):
            if i and select([sock], [], [], pause)[0]:
                break  # The server has already responded to a partial request.
            sock.sendall(part)
        with sock.makefile("rb") as stream:
            # Read until close, including any bytes incorrectly sent after a HEAD.
            raw = stream.read(100_000)
    line, _, rest = raw.partition(b"\r\n")
    assert line.startswith(f"HTTP/1.1 {code} ".encode()), (parts[0][:100], code, raw[:150])
    header, sep, body = rest.partition(b"\r\n\r\n")
    assert sep, raw[:150]
    fields = parse_headers(BytesIO(header + sep))
    assert fields.get_all("Connection") == ["close"], header
    assert "Transfer-Encoding" not in fields, header
    if parts[0].startswith(b"HEAD "):
        assert body == b"", body[:100]
    elif expected is not None:
        assert body == expected, (len(body), body[:100], expected[:100])
    length = len(expected) if expected is not None else len(body)
    assert fields.get_all("Content-Length") == [str(length)], header
    if mime:
        assert "Content-Type" in fields and fields.get_content_type() == mime, header
    if code == 405:
        assert {m.strip() for m in fields["Allow"].split(",")} == METHODS, header
    if sent is not None:
        # Exactly these headers besides the four that every response has.
        usual = {"connection", "content-type", "content-length", "allow"}
        extra = [(name, value) for name, value in fields.items() if name.lower() not in usual]
        assert extra == sent, (extra, sent)
        assert header.count(b"\r\n") == 2 + len(sent), header
    return body


def post(n):
    return f"POST /echo HTTP/1.1\r\nHost: localhost\r\nContent-Length: {n}\r\n\r\n".encode()


def exercise(port):
    request(port, HEALTH[:-3], b"\n\r", b"\n", expected=JSON, mime="application/json")
    request(port, b"HEAD" + HEALTH[3:], expected=JSON, mime="application/json")
    request(port, b"GET /where?q=x%20y&a=3?4 HTTP/1.1\r\nhOsT: local\r\n\r\n",
            expected=b"GET /where q=x%20y&a=3?4", mime="text/plain")
    request(port, b"GET /health HTTP/1.0\r\n\r\n", expected=JSON)
    missing = request(port, b"GET /missing HTTP/1.1\r\nHost: local\r\n\r\n", code=404)
    request(port, b"HEAD /missing HTTP/1.1\r\nHost: local\r\n\r\n", code=404, expected=missing)
    for method in (b"PATCH", b"HEADER"):
        assert request(port, method + HEALTH[3:], code=405)
    message = "สวัสดี 🌙\r\nline two".encode()
    request(port, post(len(message)) + message[:1], message[1:6], message[6:],
            expected=message, mime="text/plain")
    request(port, post(0), expected=b"")
    request(port, post("0003\t") + b"abc", expected=b"abc")
    request(port, post(0).replace(b"/echo", b"/created"), code=201, expected=JSON, mime="application/json")
    request(port, post(65536) + b"x" * 65536, expected=b"x" * 65536)
    prefix = post(len(message))[:-2] + b"X-Pad: "
    for size in (4095, 4096, 4097, 8192):
        headers = prefix.ljust(size - 4, b"a") + b"\r\n\r\n"
        request(port, headers + message, expected=message)
    request(port, prefix.ljust(8192, b"a"), code=431)
    bad = request(port, b"GET /health HTTP/1.1\r\n\r\n", code=400)
    request(port, b"HEAD /health HTTP/1.1\r\n\r\n", code=400, expected=bad)
    for header in (b"GET /health HTTP/9\r\nHost: local",
                   b"GET bad HTTP/1.1\r\nHost: local", b"GET /health HTTP/1.1\r\nHost: lo\x00cal",
                   b"GET /health HTTP/1.1\r\nHost: "):
        request(port, header + b"\r\n\r\n", code=400)
    for extra in (b"Host: other", b"Content-Length: 1", b"Transfer-Encoding: chunked",
                  b"X: one\r\n two", b"Bad Name: value", b"Missing-Colon", b"Bad : x",
                  b"Content-Length: 0\r\ncontent-length: 0"):
        request(port, HEALTH[:-2] + extra + b"\r\n\r\n", code=400)
    for value in ("", "-1", "+1", "1.5", "5x", "3 4", "9" * 128 + "x"):
        request(port, post(value), code=400)
    request(port, post(65537), code=413)
    request(port, post("9" * 128), code=413)
    for body in (b"a\x00b", b"\xff", b"\xc0\x80", b"\xed\xa0\x80", b"\xf0\x9f"):
        request(port, post(len(body)) + body, code=400)
    request(port, b"POST /echo HTTP/1.1\r\nHost: local\r\n\r\n", code=411)
    request(port, post(10)[:-2] + b"Expect: 100-continue\r\n\r\n", code=417)
    request(port, HEALTH[:-1], code=408)
    request(port, post(5) + b"ab", code=408)
    # Each pause fits the 500 ms limit, but headers and body share one deadline.
    request(port, post(2)[:-1], b"\na", b"b", pause=0.33, code=408)
    request(port, HEALTH, expected=JSON)


def last_header(port):
    """Read the last field of the largest header block that the server accepts."""
    start = b"GET /header?x-last HTTP/1.1\r\nHost: local\r\nX-Pad: "
    end = b"\r\nX-Last: end\r\n\r\n"
    request(port, start.ljust(8192 - len(end), b"a") + end, expected=b"[end]")


def exercise_headers(port):
    def ask(name, *fields, expected, method=b"GET", body=b""):
        lines = b"".join(field + b"\r\n" for field in (b"Host: local", *fields))
        head = method + b" /header?" + name + b" HTTP/1.1\r\n" + lines + b"\r\n"
        request(port, head + body, expected=b"[" + expected + b"]", mime="text/plain")

    ask(b"x-token", b"X-Token: abc", expected=b"abc")
    ask(b"X-Token", b"x-TOKEN:abc", expected=b"abc")
    ask(b"x-token", b"X-Token: \t a b \t ", expected=b"a b")
    ask(b"x-token", b"X-Token:", expected=b"")
    ask(b"x-token", expected=b"")
    ask(b"", b"X-Token: abc", expected=b"")
    ask(b"host", expected=b"local")
    ask(b"authorization", b"Authorization: Bearer s3cret", b"Accept: */*", expected=b"Bearer s3cret")
    ask(b"accept", b"Accept: a", b"X-Token: abc", b"aCCept: b, c", expected=b"a, b, c")
    # A longer name, a shorter name and a name inside another value do not match.
    ask(b"x-token", b"X-Token-2: no", b"X-Tok: no", b"X-Other: x-token: no", expected=b"")
    ask(b"x-other", b"X-Other: x-token: no", expected=b"x-token: no")
    for value in ("café".encode(), b"\xff", b"ok\x80"):
        ask(b"x-token", b"X-Token: " + value, expected=b"")
        ask(b"x-token", b"X-Token: abc", b"X-Token: " + value, expected=b"")
    ask(b"content-length", b"Content-Length: 3", expected=b"3", method=b"POST", body=b"abc")
    last_header(port)

    secret = b"GET /secret HTTP/1.1\r\nHost: local\r\n"
    request(port, secret + b"authorization: Bearer s3cret\r\n\r\n", expected=b"yes\n")
    for fields in (b"", b"Authorization: Bearer other\r\n", b"Authorization: bearer s3cret\r\n",
                   b"Authorization: Bearer s3cret\r\nAuthorization: Bearer s3cret\r\n",
                   b"X-Authorization: Bearer s3cret\r\n"):
        request(port, secret + fields + b"\r\n", code=401, expected=b"no\n")


def echo_body(port):
    body = b"a" * 8192
    request(port, post(len(body)) + body, expected=body)


def reply(port, name, value, count=1, ok=True):
    """Ask for a response header count times and check what the server sent."""
    body = name + b"\n" + value
    head = f"POST /reply?{count} HTTP/1.1\r\nHost: local\r\nContent-Length: {len(body)}\r\n\r\n".encode()
    if ok:
        pair = (name.decode(), value.decode().strip(" \t"))
        request(port, head + body, expected=b"ok\n", sent=[pair] * count)
    else:
        request(port, head + body, code=500, expected=b"500 Internal Server Error\n", sent=[])


def full_reply(port):
    """Eight lines of 1024 bytes fill the 8192 bytes that one response may add."""
    reply(port, b"X", b"v" * 1019, count=8)


def exercise_replies(port):
    refused = b"500 Internal Server Error\n"
    get = b"GET %s HTTP/1.1\r\nHost: local\r\n\r\n"
    cors = [("Access-Control-Allow-Origin", "http://luma.invalid"), ("Vary", "Origin")]
    request(port, get % b"/cors", expected=b"ok\n", mime="text/plain", sent=cors)
    request(port, get.replace(b"GET", b"HEAD") % b"/cors", expected=b"ok\n", sent=cors)
    request(port, get % b"/created", code=201, expected=b'{"id":1}\n', mime="application/json",
            sent=[("Location", "/items/1")])
    request(port, get % b"/health", expected=JSON, sent=[])
    request(port, get % b"/missing", code=404, sent=[])
    # A refused header stays refused through a later header and a later status.
    request(port, get % b"/stuck", code=500, expected=refused, sent=[])

    reply(port, b"X-Token", b"abc")
    reply(port, b"x", b"")
    reply(port, b"X-Note", b"a\tb ~!@#$%^&*()_+{}|:\"<>?,./;'[]\\=-`")
    reply(port, b"Set-Cookie", b"a=1", count=3)
    reply(port, b"N" * 64, b"v")
    reply(port, b"X-Long", b"v" * 4096)
    full_reply(port)
    reply(port, b"X", b"v" * 1020, count=8, ok=False)
    reply(port, b"X", b"v" * 1019, count=9, ok=False)
    reply(port, b"N" * 65, b"v", ok=False)
    reply(port, b"X-Long", b"v" * 4097, ok=False)
    for name in (b"", b"Bad Name", b"Bad:Name", b"X-Token:", b"X-Token\r", "X-Tokén".encode(), b"X-Token\t",
                 b"Connection", b"content-length", b"Content-Type", b"TRANSFER-ENCODING", b"Allow"):
        reply(port, name, b"v", ok=False)
    for value in (b"a\r\nInjected: yes", b"a\nInjected: yes", b"a\rb", b"a\x7fb", b"a\x01b", "é".encode()):
        reply(port, b"X-Token", value, ok=False)
    reply(port, b"X-Token", b"abc")


def exercise_options(port):
    """A browser sends OPTIONS before a cross-origin request that has an Authorization header."""
    asked = (b"Host: local\r\nOrigin: http://luma.invalid\r\nAccess-Control-Request-Method: GET\r\n"
             b"Access-Control-Request-Headers: authorization\r\n\r\n")
    allowed = [("Access-Control-Allow-Origin", "http://luma.invalid"), ("Access-Control-Allow-Methods", "GET"),
               ("Access-Control-Allow-Headers", "Authorization")]
    request(port, b"OPTIONS /cors HTTP/1.1\r\n" + asked, expected=b"", sent=allowed)
    # The same path still answers GET, with the headers of that route.
    request(port, b"GET /cors HTTP/1.1\r\n" + asked, expected=b"ok\n",
            sent=[("Access-Control-Allow-Origin", "http://luma.invalid"), ("Vary", "Origin")])

    host = b" HTTP/1.1\r\nHost: local\r\n"
    request(port, b"OPTIONS /method?a=1" + host + b"\r\n", expected=b"OPTIONS /method a=1 []", sent=[])
    request(port, b"OPTIONS /method" + host + b"Content-Length: 0\r\n\r\n", expected=b"OPTIONS /method  []")
    request(port, b"OPTIONS /method HTTP/1.0\r\n\r\n", expected=b"OPTIONS /method  []")
    request(port, b"OPTIONS /missing" + host + b"\r\n", code=404)
    # Like GET and HEAD, OPTIONS takes no body, and the asterisk form has no path to route.
    request(port, b"OPTIONS /method" + host + b"Content-Length: 1\r\n\r\nx", code=400)
    request(port, b"OPTIONS *" + host + b"\r\n", code=400)
    request(port, b"OPTIONS /method" + host + b"Transfer-Encoding: chunked\r\n\r\n", code=400)
    request(port, b"OPTIONS /method" + host + b"Expect: 100-continue\r\n\r\n", code=417)
    request(port, b"OPTIONS /method" + host[:-2], code=408)
    for method in (b"OPTION", b"OPTIONSS", b"options", b"Options", b"PUT", b"DELETE", b"PATCH", b"TRACE", b"CONNECT"):
        assert request(port, method + b" /method" + host + b"\r\n", code=405)


def check_memory(port, pid, probe=echo_body):
    status = Path(f"/proc/{pid}/status")
    if not status.exists():
        return
    samples = []
    for _ in range(7):
        for _ in range(128):
            probe(port)
        samples.append(int(status.read_text().split("VmRSS:")[1].split()[0]))
    assert max(samples) - min(samples) < 4096, samples
    print("Server RSS in KiB after each 128 requests", samples)


def read_reply(stream, expected=None, code=200, *, close=False, head=False):
    """Keep one buffered stream across responses so read-ahead isn't lost."""
    status = stream.readline()
    assert status.startswith(f"HTTP/1.1 {code} ".encode()), (code, status)
    fields = parse_headers(stream)
    assert fields.get_all("Connection") == ["close" if close else "keep-alive"], fields
    size = int(fields["Content-Length"])
    if expected is not None:
        assert size == len(expected), (size, len(expected))
    if not head:
        data = stream.read(size)
        assert len(data) == size, (size, len(data))
        if expected is not None:
            assert data == expected, data[:100]
    if close:
        assert not stream.read(1)
    return fields


def connect(port, address=HOST):
    return socket.create_connection((address, port), timeout=4)


def exercise_concurrent(port):
    # Both a slow header and a slow body remain incomplete during a health check.
    with connect(port) as slow, connect(port) as upload:
        slow.sendall(HEALTH[:-1])
        upload.sendall(post(4) + b"a")
        time.sleep(0.05)
        request(port, CLOSE, expected=JSON)
        assert not select([slow, upload], [], [], 0)[0]
        slow.sendall(b"\n")
        upload.sendall(b"bcd")
        with slow.makefile("rb") as stream:
            read_reply(stream, JSON)
        with upload.makefile("rb") as stream:
            read_reply(stream, b"abcd")

    # A fragment, a complete pipelined request and a partial one in the
    # same read. The next header includes the final bytes of the first read.
    with connect(port) as sock, sock.makefile("rb") as stream:
        body = "สวัสดี 🌙".encode()
        sock.sendall(post(len(body)) + body[:1])
        time.sleep(0.02)
        sock.sendall(body[1:] + b"HEAD" + HEALTH[3:] + HEALTH[:-2])
        read_reply(stream, body)
        read_reply(stream, JSON, head=True)
        sock.sendall(b"Connection: keep-alive\r\ncOnNeCtIoN: other, ClOsE\r\n\r\n" + HEALTH)
        read_reply(stream, JSON, close=True)

    with connect(port) as sock, sock.makefile("rb") as stream:
        sock.sendall(b"GET /header?value HTTP/1.0\r\nX-V: yes\r\nConnection: keep-alive\r\n\r\n")
        assert read_reply(stream, b"value")["X-V"] == "yes"
        sock.sendall(b"GET /health HTTP/1.0\r\n\r\n")
        read_reply(stream, JSON, close=True)

    with connect(port) as sock, sock.makefile("rb") as stream:
        sock.sendall(HEALTH * 64)
        for i in range(64):
            read_reply(stream, JSON, close=i == 63)

    with connect(port) as sock, sock.makefile("rb") as stream:
        payload = b"x" * 65536
        start = post(len(payload))[:-2] + b"X: "
        sock.sendall(start.ljust(8188, b"a") + b"\r\n\r\n" + payload + CLOSE)
        read_reply(stream, payload)
        read_reply(stream, JSON, close=True)

    with connect(port) as sock, sock.makefile("rb") as stream:
        sock.sendall(HEALTH)
        read_reply(stream, JSON)
        assert not stream.read(1)  # quiet idle expiry
    request(port, HEALTH[:-1], code=408)
    request(port, post(2)[:-1], b"\na", b"b", pause=0.33, code=408)
    request(port, b"HEAD /health HTTP/1.1\r\n\r\n", code=400, expected=b"400 Bad Request\n")
    request(port, post(3) + b"a\x00b" + HEALTH, code=400)
    request(port, b"GET / HTTP/1.1\r\nX: ".ljust(8192, b"x"), code=431)
    for path in (b"oversize", b"fields"):
        request(port, HEALTH.replace(b"health", path), code=500)

    # Resume reading before the write deadline. Every queued suffix has
    # to arrive exactly once, in front of the next response.
    with socket.socket() as paused:
        paused.settimeout(4)
        paused.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        paused.connect((HOST, port))
        paused.sendall(HEALTH.replace(b"health", b"large") * 48 + CLOSE)
        time.sleep(0.1)
        with paused.makefile("rb") as stream:
            for _ in range(48):
                read_reply(stream, b"x" * 65536)
            read_reply(stream, JSON, close=True)

    # Queue enough large replies to fill a loopback send window. A
    # stalled receiver must not delay another client's response.
    with socket.socket() as stalled:
        stalled.settimeout(4)
        stalled.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        stalled.connect((HOST, port))
        stalled.sendall(HEALTH.replace(b"health", b"large") * 64)
        assert select([stalled], [], [], 1)[0]
        time.sleep(0.1)
        start = time.monotonic()
        request(port, CLOSE, expected=JSON)
        assert time.monotonic() - start < 0.4
        time.sleep(0.7)
        # After its write deadline the server closed without serving the
        # remaining requests. Drain the bytes already accepted by the OS.
        with stalled.makefile("rb") as stream:
            prefix = stream.read()
        assert 0 < prefix.count(b"HTTP/1.1 200") < 64, len(prefix)


def check_capacity(port, pid):
    fds = Path(f"/proc/{pid}/fd")
    if not fds.exists():
        return
    time.sleep(0.03)
    baseline = len(list(fds.iterdir()))
    with ExitStack() as stack:
        pending = [stack.enter_context(connect(port)) for _ in range(66)]
        for sock in pending:
            sock.sendall(b"G")
        time.sleep(0.05)
        assert len(list(fds.iterdir())) == baseline + 64
        pending[0].close()
        pending[1].close()
        pending[-1].sendall(CLOSE[1:])
        with pending[-1].makefile("rb") as stream:
            read_reply(stream, JSON, close=True)
    request(port, CLOSE, expected=JSON)


def check_fd_limit(exe, port):
    import resource

    with server(exe, port, HOST, str(port), "2000", persistent=True) as pid:
        time.sleep(0.05)
        limit = len(list(Path(f"/proc/{pid}/fd").iterdir())) + 4
        resource.prlimit(pid, resource.RLIMIT_NOFILE, (limit, limit))

        def cpu_ticks():
            return sum(map(int, Path(f"/proc/{pid}/stat").read_text().split()[13:15]))

        with ExitStack() as stack:
            clients = [stack.enter_context(connect(port)) for _ in range(5)]
            for sock in clients:
                sock.sendall(b"G")
            time.sleep(0.05)
            before = cpu_ticks()
            time.sleep(0.3)
            assert cpu_ticks() - before < os.sysconf("SC_CLK_TCK") * 0.15
            clients[0].close()
            clients[-1].sendall(CLOSE[1:])
            with clients[-1].makefile("rb") as stream:
                read_reply(stream, JSON, close=True)


def concurrent_server(exe):
    port = port_number()
    for address in ("", "localhost", "127.0.0", "127.0.0.1.", "127.0.0.256", "127.0.0.1x", "01.0.0.1"):
        assert subprocess.run([exe, address, str(port), "500"], timeout=3).returncode == 2
    for p, ms in ((0, 1), (65536, 1), (port, 0), (port, 2147483648)):
        assert subprocess.run([exe, HOST, str(p), str(ms)], timeout=3).returncode == 2
    with server(exe, port, HOST, str(port), "500", persistent=True) as pid:
        with socket.socket() as other:
            other.bind(("127.0.0.2", port))  # the listener did not bind all interfaces
        exercise_concurrent(port)
        check_capacity(port, pid)
        body = b"a" * 8192
        packet = post(len(body))[:-2] + b"Connection: close\r\n\r\n" + body
        check_memory(port, pid, lambda p: request(p, packet, expected=body))

    if Path("/proc/self/fd").exists():
        check_fd_limit(exe, port_number())

    # A separate loopback address must actually be reachable.
    with server(exe, port, "127.0.0.2", str(port), "500", persistent=True, address="127.0.0.2"):
        with connect(port, "127.0.0.2") as sock, sock.makefile("rb") as stream:
            sock.sendall(CLOSE)
            read_reply(stream, JSON, close=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        app = root / "consumer"

        def luma(*params):
            subprocess.run(["luma", *params], cwd=app, check=True, timeout=30)

        subprocess.run(["luma", "new", "consumer"], cwd=root, check=True, timeout=15)
        shutil.copyfile(PACKAGE / "tests/server.lm", app / "src/main.lm")
        if args.catalog:
            import tomllib

            catalog = tomllib.loads((PACKAGE.parents[1] / "catalog/http.toml").read_text())
            version = catalog["latest"]
            luma("install", "http")
            pins = (app / "luma.lock").read_bytes()
            assert catalog[version]["rev"].encode() in pins
            luma("install", f"http@{version}")
            assert pins == (app / "luma.lock").read_bytes()
            (app / ".luma").rename(root / "original-cache")
            luma("install", "--locked")
            luma("install", "--locked", "--offline")
        else:
            luma("install", "--path", PACKAGE)
        name = "consumer.exe" if os.name == "nt" else "consumer"
        for mode, flags in (("debug", []), ("release", ["--release"])):
            luma("build", *flags)
            port = port_number()
            exe = app / "build" / mode / name
            for invalid in ("0", "65536"):
                assert subprocess.run([exe, invalid], timeout=3).returncode == 2
            with server(exe, port, str(port)) as pid:
                exercise(port)
                check_memory(port, pid)
            print("PASS", mode, "HTTP routing, fragmented requests, size limits and deadlines")

        shutil.copyfile(PACKAGE / "tests/headers.lm", app / "src/main.lm")
        for mode, flags in (("debug", []), ("release", ["--release"])):
            luma("build", *flags)
            port = port_number()
            with server(app / "build" / mode / name, port, str(port)) as pid:
                exercise_headers(port)
                exercise_replies(port)
                exercise_options(port)
                check_memory(port, pid, last_header)
                check_memory(port, pid, full_reply)
            print("PASS", mode, "request headers by name, repeated, trimmed and absent")
            print("PASS", mode, "response headers added, repeated, kept with a status and refused")
            print("PASS", mode, "OPTIONS passed to the handler, without a body, and other methods refused")

        if sys.platform == "linux" and (not args.catalog or tuple(map(int, version.split("."))) >= (0, 3, 0)):
            shutil.copyfile(PACKAGE / "tests/concurrent.lm", app / "src/main.lm")
            for mode, flags in (("debug", []), ("release", ["--release"])):
                luma("build", *flags)
                concurrent_server(app / "build" / mode / name)
                print("PASS", mode, "chosen address, concurrent clients, persistence, quotas and deadlines")

        # Run the example with the installed package on a port chosen for this test.
        port = port_number()
        sample = (PACKAGE / "examples/server.lm").read_text()
        assert "8080" in sample
        (app / "src/main.lm").write_text(sample.replace('"../src/main"', '"http"').replace("8080", str(port)))
        luma("build")
        exe = app / "build" / "debug" / name
        with server(exe, port):
            request(port, b"GET / HTTP/1.1\r\nHost: local\r\n\r\n", expected=b"Hello, Luma!\n", mime="text/plain")
            second = subprocess.run([exe], capture_output=True, timeout=5)
            assert second.returncode == 1 and second.stdout + second.stderr, second
        print("PASS HTTP server example")


if __name__ == "__main__":
    main()
