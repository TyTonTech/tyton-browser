#!/usr/bin/env python3
"""Stands in for TyTon's VPN program in the tests: speaks the same way, but leads to the tests' own
website, whatever name is asked for. Writes down each request in the file VPN_LOG."""
import os
import socket
import socketserver
import sys
import threading

secret = sys.stdin.readline().strip()
how = os.environ.get("VPN_HOW", "")
if how == "broken":
    print("failed on purpose", flush=True)
    sys.exit(1)


class Handler(socketserver.StreamRequestHandler):
    def text(self):
        return self.rfile.read(self.rfile.read(1)[0]).decode()

    def handle(self):
        self.rfile.read(1)
        assert 2 in self.text().encode()
        self.wfile.write(b"\5\2")
        self.rfile.read(1)
        website, password = self.text(), self.text()
        self.wfile.write(b"\1" + (b"\0" if password == secret else b"\1"))
        assert password == secret
        _, command, _, kind = self.rfile.read(4)
        host = self.text() if kind == 3 else socket.inet_ntop(*((socket.AF_INET, self.rfile.read(4)) if kind == 1 else (socket.AF_INET6, self.rfile.read(16))))
        port = int.from_bytes(self.rfile.read(2), "big")
        with open(os.environ["VPN_LOG"], "a") as log:
            log.write(f"{website} {host} {port}\n")
        self.wfile.write(b"\5\0\0\1" + bytes(6))
        self.wfile.flush()
        far = socket.create_connection(("127.0.0.1", int(os.environ["VPN_TO"])))

        def pump(source, target):
            try:
                while data := source.recv(65536):
                    target.sendall(data)
                target.shutdown(socket.SHUT_WR)
            except OSError:
                pass

        there = threading.Thread(target=pump, args=(self.connection, far))
        there.start()
        pump(far, self.connection)
        there.join()


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True


server = Server(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
print(f"port {server.server_address[1]}", flush=True)
print("progress 40", flush=True)
if how != "slow":
    print("ready", flush=True)
sys.stdin.read()
os._exit(0)
