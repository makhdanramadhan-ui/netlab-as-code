import os
import socket
import sys

import uvicorn


def _check_port_available(host: str, port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, port))


def main() -> int:
    host = os.environ.get("NETLAB_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port_raw = os.environ.get("NETLAB_PORT", "8080").strip() or "8080"
    try:
        port = int(port_raw)
    except ValueError:
        print(f"Invalid NETLAB_PORT '{port_raw}': must be an integer 1..65535.", file=sys.stderr)
        return 1
    if not (1 <= port <= 65535):
        print(f"Invalid NETLAB_PORT '{port}': must be between 1 and 65535.", file=sys.stderr)
        return 1

    try:
        _check_port_available(host, port)
    except OSError:
        print(
            f"Port {port} is already in use by another program. "
            f"Start on another port: make dashboard PORT={port + 1}",
            file=sys.stderr,
        )
        return 1

    print(f"netlab dashboard: http://{host}:{port}", flush=True)
    uvicorn.run("netlab.dashboard.app:app", host=host, port=port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
