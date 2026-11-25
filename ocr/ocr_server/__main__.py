"""Run the server on several addresses: ``python -m ocr_server [--port 8889] HOST...``.

``make dev-ocr`` listens on 127.0.0.1 (the browser, and a backend run on the host) and on the
Docker bridge (KIRA containers reach the host as host.docker.internal), without opening the port
to the rest of the network as 0.0.0.0 would.
"""

import argparse
import socket

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m ocr_server")
    parser.add_argument("--port", type=int, default=8889)
    parser.add_argument("hosts", nargs="*", default=["127.0.0.1"])
    args = parser.parse_args()

    sockets = []
    for host in args.hosts:
        try:
            sockets.append(socket.create_server((host, args.port), reuse_port=False))
        except OSError as exc:  # e.g. no Docker bridge on this machine
            print(f"Not listening on {host}:{args.port}: {exc}")
    if not sockets:
        raise SystemExit("No address to listen on")
    for sock in sockets:
        host, port = sock.getsockname()[:2]
        print(f"OCR server on http://{host}:{port}")
    config = uvicorn.Config("ocr_server.main:create_app", factory=True, port=args.port)
    uvicorn.Server(config).run(sockets=sockets)


if __name__ == "__main__":
    main()
