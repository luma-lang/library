"""Check that a real SIGTERM drains an active request and closes idle sockets."""
from http.client import HTTPResponse
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

from run import HEALTH, HOST, JSON, PACKAGE, port_number


def connect(port):
    return socket.create_connection((HOST, port), timeout=3)


def exercise(exe):
    port = port_number()
    launcher = PACKAGE / "examples/graceful.py"
    with subprocess.Popen([sys.executable, launcher, exe, str(port)]) as proc:
        try:
            deadline = time.monotonic() + 5
            while True:
                try:
                    active = connect(port)
                    break
                except ConnectionRefusedError:
                    if proc.poll() is not None or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.02)
            with active:
                active.sendall(b"POST /echo HTTP/1.1\r\nHost: local\r\nContent-Length: 4\r\n\r\nab")
                # The next client can complete a request while the first waits.
                with connect(port) as idle:
                    idle.sendall(HEALTH)
                    with HTTPResponse(idle) as response:
                        response.begin()
                        assert response.status == 200 and response.read() == JSON
                        assert response.getheader("Connection") == "keep-alive"
                    proc.terminate()
                    assert idle.recv(1) == b""
                    assert proc.poll() is None
                    try:
                        with connect(port):
                            raise AssertionError("still listening after shutdown")
                    except ConnectionRefusedError:
                        pass
                active.sendall(b"cd")
                with HTTPResponse(active) as response:
                    response.begin()
                    assert response.status == 200 and response.read() == b"abcd"
                    assert response.getheader("Connection") == "close"
                assert active.recv(1) == b""
            assert proc.wait(timeout=5) == 0
        finally:
            if proc.poll() is None:
                proc.kill()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        for mode, flags in (("debug", []), ("release", ["--release"])):
            exe = Path(temp) / mode
            subprocess.run(["luma", "build", *flags, PACKAGE / "examples/graceful.lm", "-o", exe],
                           check=True, timeout=30)
            exercise(exe)
            print("PASS", mode, "graceful shutdown on SIGTERM")
