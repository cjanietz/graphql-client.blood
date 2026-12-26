"""Loopback-only fault injection. Never forward a request or log its headers."""

import http.client
import json
import os
import socketserver
import threading
import time
from contextlib import contextmanager
from urllib.parse import parse_qsl, urlsplit

from checks import require
from reference import PROFILE, expected

HOST = "127.0.0.1"
CASES = {
    "malformed": "protocol", "framing": "unavailable", "chunked": "limit",
    "redirect": "redirect", "get-drop": "unavailable", "cancel": "cancelled",
    "slow": "timeout", "lost": "unavailable", "withheld": "timeout",
}
HEAD = (b"HTTP/1.1 200 OK\r\nContent-Type: application/graphql-response+json\r\n"
        b"Connection: close\r\n")


class Peer(socketserver.ThreadingTCPServer):
    """Keep accepting while a reply is held so a replay cannot go unnoticed."""

    def __init__(self, case, directory, token, target, caller):
        self.caller = caller
        self.case, self.directory, self.token, self.target = case, directory, token, target
        self.stop = threading.Event()
        self.attempts = self.requests = self.writes = 0
        self.chunks = []
        self.failure = False
        self.guard = threading.Lock()
        super().__init__((HOST, 0), Handler)
        self.port = self.server_address[1]

    def get_request(self):
        conn, addr = super().get_request()
        self.attempts += 1
        conn.settimeout(2)
        return conn, addr

    def handle_error(self, request, client_address):
        self.failure = True

    def commit(self):
        with self.guard:
            self.writes += 1
            with (self.directory / "writes").open("a") as log:
                log.write(f"{self.token} {self.writes}\n")
                log.flush()
                os.fsync(log.fileno())


def required_request(peer, write):
    if peer.caller and not write:
        return expected(PROFILE / "expected")[0]
    if peer.caller:
        if peer.caller == "combined-named":
            query = ('mutation UpdateUser($patch: Patch!, $note: String = "default", $notify: Boolean! = true) '
                     '{ updateUser(patch: $patch, note: $note, notify: $notify) { id nickname } }')
        else:
            query = ('mutation UpdateUser($note: String, $notify: Boolean!, $patch: Patch!) '
                     '{ updateUser(note: $note, notify: $notify, patch: $patch) { id nickname } }')
        return {"query": query, "operationName": "UpdateUser",
                "variables": {"patch": {"id": "42", "nickname": None}, "notify": False, "note": ""}}
    return {"query": "mutation Write { write }" if write else "query Probe { ok }",
            "operationName": "Write" if write else "Probe", "variables": {}}


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        peer = self.server
        if peer.case == "target":
            return
        method, target, _ = self.rfile.readline(8192).decode("ascii").split()
        headers = http.client.parse_headers(self.rfile)
        require(headers.get_all("Authorization") == ["Bearer synthetic"] and
                headers.get_all("X-Test-Run") == [peer.token], "wrong peer credentials or run")
        size = int(headers.get("Content-Length", "0"))
        require(0 <= size <= 8192, "wrong request size")
        body = self.rfile.read(size)
        if peer.case == "get-drop":
            url = urlsplit(target)
            require(method == "GET" and not body and url.path == "/graphql" and
                    headers.get("Apollo-Require-Preflight") == "1", "unexpected GET")
            request = dict(parse_qsl(url.query, strict_parsing=True))
            request["variables"] = json.loads(request["variables"])
        else:
            require(method == "POST" and target == "/graphql", "unexpected POST")
            request = json.loads(body)
        write = peer.case in ("lost", "withheld")
        require(request == required_request(peer, write), "unexpected operation")
        with peer.guard:
            peer.requests += 1
        if write:
            peer.commit()
        self.respond(peer)

    def respond(self, peer):
        send = self.connection.sendall
        if peer.case in ("lost", "get-drop"):
            return
        if peer.case == "withheld":
            peer.stop.wait(12)
        elif peer.case == "malformed":
            send(HEAD + b'Content-Length: 8\r\n\r\n{"data":')
        elif peer.case == "framing":
            # A complete-looking GraphQL document is still an incomplete HTTP body.
            send(HEAD + b'Content-Length: 64\r\n\r\n{"data":{}}')
        elif peer.case == "chunked":
            send(HEAD + b'Transfer-Encoding: chunked\r\n\r\n8\r\n{"data":\r\n3\r\n{}}\r\n0\r\n\r\n')
        elif peer.case == "redirect":
            location = f"http://{HOST}:{peer.target}/elsewhere".encode("ascii")
            send(b"HTTP/1.1 307 Temporary Redirect\r\nLocation: " + location +
                 b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        elif peer.case == "cancel":
            send(HEAD + b'Content-Length: 11\r\n\r\n{"data":')
            (peer.directory / "received").write_text(peer.token)
            peer.stop.wait(12)
        elif peer.case == "slow":
            send(HEAD + b"Transfer-Encoding: chunked\r\n\r\n")
            while not peer.stop.is_set():
                try:
                    send(b"1\r\n \r\n")
                except (BrokenPipeError, ConnectionResetError):
                    break
                peer.chunks.append(time.monotonic())
                peer.stop.wait(0.04)


@contextmanager
def peer(case, directory, token, target=None, caller=None):
    with Peer(case, directory, token, target, caller) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield server
        finally:
            server.stop.set()
            server.shutdown()
            thread.join(timeout=2)
            require(not thread.is_alive(), f"HTTP peer {case}: server thread leaked")
