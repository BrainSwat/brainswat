"""A git server on this machine behind a slow line that can be cut, for the tests of long transfers.

`GitServer` serves the bare repositories of a folder with `git http-backend`, passing on what git writes as it comes.
`SlowLine` is a TCP proxy in front of it (or of any server): so many bytes a second towards the client, and a cut or a
silence after so many bytes."""

from __future__ import annotations

import os
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ma_git.git_http_gateway import find_git_http_backend


class GitServer:
    def __init__(self, root: Path) -> None:
        backend = find_git_http_backend()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def serve(self) -> None:
                path, _, query = self.path.partition("?")
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.headers.get("Transfer-Encoding") == "chunked":  # a push larger than git's buffer
                    while size := int(self.rfile.readline(), 16):
                        body += self.rfile.read(size)
                        self.rfile.readline()
                    self.rfile.readline()
                proc = subprocess.Popen([str(backend)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={
                    **os.environ, "GIT_PROJECT_ROOT": str(root), "GIT_HTTP_EXPORT_ALL": "1", "PATH_INFO": path,
                    "REQUEST_METHOD": self.command, "QUERY_STRING": query, "REMOTE_USER": "x", "REMOTE_ADDR": "127.0.0.1",
                    "CONTENT_TYPE": self.headers.get("Content-Type", ""), "CONTENT_LENGTH": str(len(body)),
                    "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
                })
                proc.stdin.write(body)
                proc.stdin.close()
                headers = {}
                while (line := proc.stdout.readline().strip()):
                    name, _, value = line.decode().partition(":")
                    headers[name] = value.strip()
                self.send_response(int(headers.pop("Status", "200").split()[0]))
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                try:
                    while chunk := proc.stdout.read1(65536):
                        self.wfile.write(chunk)
                except OSError:
                    proc.kill()
                proc.wait()
                proc.stdout.close()

            do_GET = do_POST = serve

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class SlowLine:
    """`rate`: bytes a second towards the client, None for all at once. `cut_after` and `hang_after`: once so many bytes
    went to clients, the connection is closed, or stays open and says nothing more; each once, unless set again.
    `upwards`: all of this for what the clients send instead."""

    def __init__(self, port: int, *, rate: int | None = None, upwards: bool = False) -> None:
        self._upwards = upwards
        self.rate, self.cut_after, self.hang_after = rate, None, None
        self.sent = self.connections = 0
        self._to, self._closed = port, False
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port = self._server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._server.accept()
            except OSError:
                return
            self.connections += 1
            server = socket.create_connection(("127.0.0.1", self._to))
            threading.Thread(target=self._copy, args=(client, server, self._upwards), daemon=True).start()
            threading.Thread(target=self._copy, args=(server, client, not self._upwards), daemon=True).start()

    def _copy(self, source: socket.socket, target: socket.socket, slowly: bool) -> None:
        try:
            while data := source.recv(max(1, min(65536, (self.rate or 655360) // 10)) if slowly else 65536):
                target.sendall(data)
                if not slowly:
                    continue
                self.sent += len(data)
                if self.cut_after is not None and self.sent >= self.cut_after:
                    self.cut_after = None
                    break
                if self.hang_after is not None and self.sent >= self.hang_after:
                    self.hang_after = None
                    while not self._closed:
                        time.sleep(0.05)
                    break
                if self.rate:
                    time.sleep(len(data) / self.rate)
        except OSError:
            pass
        for sock in (source, target):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def close(self) -> None:
        self._closed = True
        self._server.close()


def make_repository(path: Path, *, kilobytes: int, commits: int = 2) -> str:
    """A bare repository whose newest commit holds that much text nothing can compress; the commit. Branch `main`."""
    work = path.with_suffix(".work")
    subprocess.run(["git", "init", "-q", str(work)], check=True)

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(work), "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
            check=True, capture_output=True, text=True,
        ).stdout.strip()

    git("checkout", "-q", "-b", "main")
    for n in range(commits):
        for part in range(8):
            (work / f"part{part}.bin").write_bytes(os.urandom(kilobytes * 128))
        git("add", "-A")
        git("commit", "-q", "-m", f"commit {n}")
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(path)], check=True, capture_output=True)
    return git("rev-parse", "HEAD")
