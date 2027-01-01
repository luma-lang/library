"""Run the Linux example with a pipe for shutdown notifications.

Send SIGTERM to this launcher. The Luma server observes EOF on its stdin,
closes the listener, finishes active requests and exits with its own status.
"""
import signal
import subprocess
import sys
import time


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: python3 graceful.py PATH_TO_SERVER PORT")

    stopping = False

    def stop(signum, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE, start_new_session=True) as server:
        while not stopping and server.poll() is None:
            time.sleep(0.05)
        server.stdin.close()
        return server.wait()


if __name__ == "__main__":
    sys.exit(main())
