"""Exercise both peers and a local TLS server. No external services."""

import asyncio
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile

import websockets

ORIGIN = "http://luma.invalid"
TEXT = "สวัสดี 🌙"
FIRST = bytes([0, 255, 0, 7])
FULL = bytes(range(256)) * 16
LARGE = bytes(range(256)) * 256
PACKAGE = Path(__file__).resolve().parents[1]
MODES = (("debug", []), ("release", ["--release"]))


def certificate(root, name="server"):
    cert = root / f"{name}.pem"
    key = root / f"{name}-key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-days", "1", "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", key, "-out", cert], stderr=subprocess.PIPE, check=True)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    return tls, cert


async def run(binary, *args, expected):
    proc = await asyncio.create_subprocess_exec(binary, *args, stdout=subprocess.PIPE,
                                                env=dict(os.environ, G_DEBUG="fatal-warnings"))
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
        assert proc.returncode == 0 and output.decode().strip() == expected, (args, output, proc.returncode)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return str(sock.getsockname()[1])


async def exercise(binary, tls, cert):
    for origin, expected in ((ORIGIN, "echo ok"), ("http://other.invalid", "rejected")):
        port = free_port()
        await run(binary, "local", port, f"ws://127.0.0.1:{port}/echo", origin, expected=expected)

    received = []

    async def peer(ws):
        received.append(await ws.recv())
        await ws.send(payload)
        await ws.wait_closed()

    for payload, expected in (([TEXT[:2], TEXT[2:]], "echo ok"), ("x\0y", "invalid"),
                              (b"binary", "invalid"), ("x" * 4097, "")):
        async with websockets.serve(peer, "127.0.0.1", 0, ssl=tls, compression=None) as server:
            port = str(server.sockets[0].getsockname()[1])
            args = ["remote", port, f"wss://127.0.0.1:{port}/echo", ORIGIN]
            if not received:
                await run(binary, *args, expected="rejected")
                assert not received
            await run(binary, *args, cert, expected=expected)
    assert received == [TEXT] * 4
    print("PASS", binary.parent.name, "loopback, origin, TLS trust, fragments and invalid payloads")


async def exercise_bytes(binary, tls, cert):
    full = f"binary {len(FULL)} {sum(FULL)}"
    port = free_port()
    await run(binary, "local", port, f"ws://127.0.0.1:{port}/echo", ORIGIN,
              expected=f"binary {len(FIRST)} {sum(FIRST)}\nbinary 0 0\n{full}")

    received = []

    async def peer(ws):
        received.append(await ws.recv())
        await ws.send(payload)
        await ws.wait_closed()

    for payload, expected in ((b"", "binary 0 0"), (FULL, full), (FULL + b"\0", ""), (TEXT, "text")):
        async with websockets.serve(peer, "127.0.0.1", 0, ssl=tls, compression=None) as server:
            port = str(server.sockets[0].getsockname()[1])
            await run(binary, "remote", port, f"wss://127.0.0.1:{port}/echo", ORIGIN, cert, expected=expected)
    assert received == [FIRST] * 4
    print("PASS", binary.parent.name, "binary echo, empty and full messages, size limit and text frames")


async def exercise_protocols(binary, tls, cert):
    chose = "client {0}\nserver {0}".format
    for listener, offered, expected in (("binary", "binary", chose("binary")),
                                        ("binary", "binary,Binary", chose("binary")),
                                        ("base64,binary", "binary,base64", chose("base64")),
                                        ("binary", "", chose("none")), ("", "binary", chose("none")),
                                        ("binary", "other", "rejected")):
        port = free_port()
        await run(binary, "local", port, f"ws://127.0.0.1:{port}/echo", listener, offered, expected=expected)

    async def peer(ws):
        await ws.send(f"server {ws.subprotocol or 'none'}")
        await ws.wait_closed()

    for supported, expected in ((["base64", "binary"], chose("binary")), (None, chose("none"))):
        async with websockets.serve(peer, "127.0.0.1", 0, ssl=tls, compression=None,
                                    subprotocols=supported) as server:
            port = str(server.sockets[0].getsockname()[1])
            await run(binary, "remote", port, f"wss://127.0.0.1:{port}/echo", "", "binary", cert, expected=expected)
    print("PASS", binary.parent.name, "subprotocol selection, listener order, no match and invalid lists")


async def exercise_limits(binary, tls, cert):
    def size(data):
        return f"binary {len(data)} {sum(data)}"

    # A 256 KiB echo exceeds the default total message limit of a libsoup 3.8 server.
    for limit, data in (("0", FULL), ("1", b"\0"), (str(len(LARGE)), LARGE), ("262144", LARGE * 4)):
        port = free_port()
        await run(binary, "local", port, f"ws://127.0.0.1:{port}/echo", limit,
                  expected=f"{size(data)}\ntext {len(data)}")

    received = []
    closed = []

    async def peer(ws):
        received.append(await ws.recv())
        if limit == "1":
            pong = await ws.ping(b"p" * 125)
            await asyncio.wait_for(pong, 5)
        await ws.send(payload)
        await ws.wait_closed()
        if limit == "1":
            closed.append(ws.close_code)

    half = LARGE[:40000]
    cases = (("1", b"x", size(b"x")), ("0", FULL, size(FULL)), ("0", FULL + b"\0", ""),
             ("0", [FULL[:4000], FULL[:4000]], ""),
             (str(len(LARGE)), LARGE, size(LARGE)), (str(len(LARGE)), LARGE + b"\0", ""),
             (str(len(LARGE)), [half, half], ""), (str(len(LARGE)), "x" * len(LARGE), f"text {len(LARGE)}"),
             (str(len(LARGE)), "x" * (len(LARGE) + 1), ""), (str(len(LARGE)), ["x" * 40000, "x" * 40000], ""))
    for limit, payload, expected in cases:
        async with websockets.serve(peer, "127.0.0.1", 0, ssl=tls, compression=None) as server:
            port = str(server.sockets[0].getsockname()[1])
            await run(binary, "remote", port, f"wss://127.0.0.1:{port}/echo", limit, cert, expected=expected)
    assert closed == [1000], closed
    assert received == [b"\x01"] * len(cases)
    print("PASS", binary.parent.name, "default and raised limits, large frames and fragmented messages")


async def exercise_trust(binary, tls, cert):
    received = []

    async def peer(ws):
        received.append(await ws.recv())
        await ws.send(TEXT)
        await ws.wait_closed()

    _, other = certificate(cert.parent, "other")
    for ca, expected in ((cert, "echo ok"), ("", "rejected"), (other, "rejected"),
                         (os.path.relpath(cert), "invalid")):
        async with websockets.serve(peer, "127.0.0.1", 0, ssl=tls, compression=None) as server:
            port = str(server.sockets[0].getsockname()[1])
            await run(binary, f"wss://127.0.0.1:{port}/echo", ca, expected=expected)
    assert received == [TEXT]
    print("PASS", binary.parent.name, "a private certificate file, system trust, another certificate and invalid paths")


async def exercise_closes(binary, tls, cert):
    closes = ((4000, "Session expired"), (1000, ""), (4999, "หมดเวลา 🌙"), (3000, "x" * 123))
    for code, reason in closes:
        port = free_port()
        await run(binary, "local", port, f"ws://127.0.0.1:{port}/echo", str(code), reason,
                  expected=f"closed {code} [{reason}]")

    seen = []

    async def peer(ws):
        if ours:
            await ws.close(code=ours[0], reason=ours[1])
        await ws.wait_closed()
        seen.append((ws.close_code, ws.close_reason))

    for ours, (code, reason) in [(None, close) for close in closes] + [((4001, "bye"), (0, ""))]:
        async with websockets.serve(peer, "127.0.0.1", 0, ssl=tls, compression=None) as server:
            port = str(server.sockets[0].getsockname()[1])
            shown = ours or (code, reason)
            await run(binary, "remote", port, f"wss://127.0.0.1:{port}/echo", str(code), reason, cert,
                      expected=f"closed {shown[0]} [{shown[1]}]")
    assert seen == list(closes) + [(4001, "bye")], seen
    print("PASS", binary.parent.name, "close codes and reasons sent and received, and invalid ones refused")


async def exercise_queries(binary, tls, cert):
    for sent, read in (("?token=abc%20d&x=1", "token=abc%20d&x=1"), ("", ""), ("?", ""), ("?a=b?c=/d", "a=b?c=/d"),
                       ("?q=%61%62%63%20d&x=%2f%2E%7E", "q=abc%20d&x=%2F.~"),
                       ("?q=%E0%B8%AA", "q=%E0%B8%AA"), ("?" + "k=v&" * 500, "k=v&" * 500)):
        port = free_port()
        await run(binary, port, f"ws://127.0.0.1:{port}/echo{sent}", expected=f"query [{read}]")
    print("PASS", binary.parent.name, "request queries with escapes, without a query and of 2000 bytes")


def handshake_headers(ws, side):
    # websockets 14 moved request_headers and response_headers onto HTTP objects.
    message = getattr(ws, side, None)
    return message.headers if message is not None else getattr(ws, side + "_headers")


async def exercise_plain(binary, tls, cert):
    """Both peers here offer compression. A 4097-byte text shrinks to a few bytes with it.

    libsoup drops the transport on a frame over the limit, with or without a 1009 close frame.
    """
    dropped = (1006, 1009)
    env = dict(os.environ, G_DEBUG="fatal-warnings")
    port = free_port()
    proc = await asyncio.create_subprocess_exec(binary, "listen", port, stdout=subprocess.PIPE, env=env)
    try:
        assert (await asyncio.wait_for(proc.stdout.readline(), 5)).strip() == b"listening"
        async with websockets.connect(f"ws://127.0.0.1:{port}/echo", origin=ORIGIN) as client:
            assert "Sec-WebSocket-Extensions" in handshake_headers(client, "request")
            assert "Sec-WebSocket-Extensions" not in handshake_headers(client, "response")
            await client.send("x" * 4097)
            await asyncio.wait_for(client.wait_closed(), 5)
            assert client.close_code in dropped, client.close_code
        output, _ = await asyncio.wait_for(proc.communicate(), 5)
        assert proc.returncode == 0 and output == b"", (output, proc.returncode)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()

    received = []

    async def peer(ws):
        assert "Sec-WebSocket-Extensions" not in handshake_headers(ws, "request")
        received.append(await ws.recv())
        await ws.send("x" * 4097)
        await ws.wait_closed()
        received.append(ws.close_code)

    async with websockets.serve(peer, "127.0.0.1", 0, ssl=tls) as server:
        port = str(server.sockets[0].getsockname()[1])
        await run(binary, "connect", f"wss://127.0.0.1:{port}/echo", cert, expected="")
    assert received[0] == "ready" and received[1] in dropped, received
    print("PASS", binary.parent.name, "no compression with peers that offer it, as listener and as client")


def outside_address():
    """Return an IPv4 address of this host other than loopback, if it has one."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))  # Selects a route. Sends nothing.
        except OSError:
            return None
        return sock.getsockname()[0]


def has_ipv6():
    try:
        with socket.socket(socket.AF_INET6) as sock:
            sock.bind(("::1", 0))
    except OSError:
        return False
    return True


async def exercise_listeners(binary, tls, cert):
    cases = [("127.0.0.1", "127.0.0.1", "echo ok"), ("127.0.0.2", "127.0.0.2", "echo ok"),
             ("127.0.0.2", "127.0.0.1", "rejected")]
    if has_ipv6():
        cases += [("::1", "[::1]", "echo ok"), ("::1", "127.0.0.1", "rejected")]
    outside = None
    if "--external-listeners" in sys.argv:
        cases.append(("0.0.0.0", "127.0.0.1", "echo ok"))
        outside = outside_address()
    if outside:
        cases += [(outside, outside, "echo ok"), ("0.0.0.0", outside, "echo ok"), ("127.0.0.1", outside, "rejected")]
    for listen, connect, expected in cases:
        port = free_port()
        await run(binary, listen, port, f"ws://{connect}:{port}/echo", expected=expected)
    print("PASS", binary.parent.name, "listen addresses, invalid addresses and a port in use,",
          "with" if has_ipv6() else "without", "IPv6,", "with" if outside else "without",
          "an address other than loopback")


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / "src").mkdir()
    shutil.copy(PACKAGE / "tests/echo.lm", root / "src/main.lm")
    (root / "luma.toml").write_text('''[package]
name = "echo"
version = "0.1.0"
edition = "2026"

[dependencies.native]
libs = ["soup-3.0", "gio-2.0", "gobject-2.0", "glib-2.0"]
''')
    if "--catalog" in sys.argv:
        import tomllib

        catalog = tomllib.loads((PACKAGE.parents[1] / "catalog/websocket.toml").read_text())
        version = catalog["latest"]
        subprocess.run(["luma", "install", "websocket"], cwd=root, check=True)
        pins = (root / "luma.lock").read_bytes()
        assert catalog[version]["rev"].encode() in pins
        subprocess.run(["luma", "install", f"websocket@{version}"], cwd=root, check=True)
        assert (root / "luma.lock").read_bytes() == pins
        (root / ".luma").rename(root / "original-cache")
        subprocess.run(["luma", "install", "--locked"], cwd=root, check=True)
        subprocess.run(["luma", "install", "--locked", "--offline"], cwd=root, check=True)
    else:
        subprocess.run(["luma", "install", "--path", PACKAGE], cwd=root, check=True)
    tls, cert = certificate(root)
    for mode, flags in MODES:
        subprocess.run(["luma", "build", *flags], cwd=root, check=True)
        asyncio.run(exercise(root / "build" / mode / "echo", tls, cert))
    for source, scenario in (("binary.lm", exercise_bytes), ("protocol.lm", exercise_protocols),
                             ("limit.lm", exercise_limits), ("listen.lm", exercise_listeners),
                             ("trust.lm", exercise_trust), ("close.lm", exercise_closes),
                             ("query.lm", exercise_queries), ("plain.lm", exercise_plain)):
        shutil.copy(PACKAGE / "tests" / source, root / "src/main.lm")
        for mode, flags in MODES:
            subprocess.run(["luma", "build", *flags], cwd=root, check=True)
            asyncio.run(scenario(root / "build" / mode / "echo", tls, cert))
