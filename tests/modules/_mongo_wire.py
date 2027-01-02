# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A stand-in for a MongoDB server on this computer, reached through the real ``pymongo``.

It answers the few commands the app sends. Documents travel as BSON, so what MongoDB can't store fails here too.
"""

from __future__ import annotations

import re
import socketserver
import struct
import threading
from typing import Any, Dict, List

import bson

OP_QUERY, OP_REPLY, OP_MSG = 2004, 1, 2013


def _value(doc: Any, dotted: str) -> Any:
    for part in dotted.split("."):
        doc = doc.get(part) if isinstance(doc, dict) else None
    return doc


def _matches(doc: Dict[str, Any], query: Dict[str, Any]) -> bool:
    for field, wanted in query.items():
        found = _value(doc, field)
        if isinstance(wanted, dict) and any(k.startswith("$") for k in wanted):
            for op, arg in wanted.items():
                ok = {
                    "$in": lambda: found in arg,
                    "$regex": lambda: isinstance(found, str) and re.search(arg, found) is not None,
                    "$gt": lambda: found is not None and found > arg,
                    "$gte": lambda: found is not None and found >= arg,
                    "$lt": lambda: found is not None and found < arg,
                    "$options": lambda: True,
                }[op]()
                if not ok:
                    return False
        elif hasattr(wanted, "pattern"):
            if not isinstance(found, str) or not re.search(wanted.pattern, found):
                return False
        elif found != wanted:
            return False
    return True


class MongoServer:
    def __init__(self) -> None:
        self.collections: Dict[str, List[Dict[str, Any]]] = {}
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def _exactly(self, count: int) -> bytes:
                data = b""
                while len(data) < count:
                    chunk = self.request.recv(count - len(data))
                    if not chunk:
                        raise ConnectionError
                    data += chunk
                return data

            def handle(self) -> None:
                try:
                    while True:
                        size, request_id, _to, opcode = struct.unpack("<iiii", self._exactly(16))
                        body = self._exactly(size - 16)
                        if opcode == OP_QUERY:  # only the first hello
                            start = body.index(b"\0", 4) + 1 + 8
                            length = struct.unpack_from("<i", body, start)[0]
                            reply = bson.encode(outer.answer(bson.decode(body[start:start + length])))
                            payload, kind = struct.pack("<iqii", 8, 0, 0, 1) + reply, OP_REPLY
                        else:
                            reply = bson.encode(outer.answer(outer.command(body)))
                            payload, kind = struct.pack("<i", 0) + b"\0" + reply, OP_MSG
                        self.request.sendall(struct.pack("<iiii", 16 + len(payload), 1, request_id, kind) + payload)
                except (ConnectionError, OSError):
                    pass

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = daemon_threads = True

        self._server = Server(("127.0.0.1", 0), Handler)
        self.url = f"mongodb://127.0.0.1:{self._server.server_address[1]}/"
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()

    @staticmethod
    def command(body: bytes) -> Dict[str, Any]:
        flags = struct.unpack_from("<I", body)[0]
        end = len(body) - (4 if flags & 1 else 0)
        at, command = 4, {}
        while at < end:
            kind, at = body[at], at + 1
            size = struct.unpack_from("<i", body, at)[0]
            if kind == 0:
                command.update(bson.decode(body[at:at + size]))
            else:
                name_end = body.index(b"\0", at + 4)
                name, docs, inner = body[at + 4:name_end].decode(), [], name_end + 1
                while inner < at + size:
                    length = struct.unpack_from("<i", body, inner)[0]
                    docs.append(bson.decode(body[inner:inner + length]))
                    inner += length
                command[name] = docs
            at += size
        return command

    def answer(self, command: Dict[str, Any]) -> Dict[str, Any]:
        name = next(iter(command))
        docs = self.collections.setdefault(str(command[name]), []) if isinstance(command[name], str) else []
        if name.lower() in ("hello", "ismaster"):
            return {"ok": 1.0, "ismaster": True, "isWritablePrimary": True, "helloOk": True, "maxWireVersion": 21,
                    "minWireVersion": 0, "maxBsonObjectSize": 16 * 1024 * 1024, "maxMessageSizeBytes": 48000000,
                    "maxWriteBatchSize": 100000}
        if name in ("find", "aggregate"):
            query = command.get("filter") or {}
            for stage in command.get("pipeline") or []:
                query = stage.get("$match", query)
            found = [d for d in docs if _matches(d, query)]
            if name == "aggregate":  # count_documents
                found = [{"_id": 1, "n": len(found)}] if found else []
            for field, direction in reversed(list((command.get("sort") or {}).items())):
                found.sort(key=lambda d: _value(d, field) or 0, reverse=direction < 0)
            found = found[command.get("skip") or 0:]
            found = found[:command["limit"]] if command.get("limit") else found
            return {"ok": 1.0, "cursor": {"id": bson.Int64(0), "ns": f"db.{command[name]}", "firstBatch": found}}
        if name == "update":
            for change in command["updates"]:
                kept = [d for d in docs if not _matches(d, change["q"])]
                docs[:] = kept + [{"_id": bson.ObjectId(), **change["u"]}]
            return {"ok": 1.0, "n": 1, "nModified": 1}
        if name == "delete":
            count = len(docs)
            for change in command["deletes"]:
                docs[:] = [d for d in docs if not _matches(d, change["q"])]
            return {"ok": 1.0, "n": count - len(docs)}
        return {"ok": 1.0}

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
