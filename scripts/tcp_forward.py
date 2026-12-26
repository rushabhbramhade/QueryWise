"""Minimal TCP forwarder.

Used to expose the API on a second preview port in the sandbox. It copies bytes between
sockets and terminates nothing, so TLS stays at the edge.
"""

from __future__ import annotations

import argparse
import socket
import threading


def _pump(source: socket.socket, target: socket.socket) -> None:
    try:
        while chunk := source.recv(65536):
            target.sendall(chunk)
    except OSError:
        pass
    finally:
        for sock in (source, target):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _handle(client: socket.socket, host: str, port: int) -> None:
    try:
        upstream = socket.create_connection((host, port), timeout=30)
    except OSError:
        client.close()
        return
    threading.Thread(target=_pump, args=(client, upstream), daemon=True).start()
    _pump(upstream, client)


def main() -> None:
    parser = argparse.ArgumentParser(description="Forward a local port to another local port.")
    parser.add_argument("--listen", type=int, required=True)
    parser.add_argument("--target", default="127.0.0.1:8000")
    args = parser.parse_args()
    host, port = args.target.rsplit(":", 1)

    with socket.create_server(("0.0.0.0", args.listen)) as server:
        print(f"forwarding 0.0.0.0:{args.listen} -> {host}:{port}", flush=True)
        while True:
            client, _ = server.accept()
            threading.Thread(target=_handle, args=(client, host, int(port)), daemon=True).start()


if __name__ == "__main__":
    main()
