# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A stand-in for the PlayStation API, under the real ``psnawp`` library.

It answers at the HTTP level (a ``requests`` transport), so sign-in, paging and psnawp's own
classes all run. No request leaves this computer.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List
from urllib.parse import parse_qs, urlparse

import requests
from psnawp_api import PSNAWP
from psnawp_api.core import request_builder
from pyrate_limiter import Duration, Rate
from requests.adapters import BaseAdapter

from _service_payloads import payloads


class PsnServer(BaseAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.data: Dict[str, Any] = payloads("psn")
        self.requests: List[tuple] = []  # (path, query)
        self.fail: Dict[str, int] = {}  # path ending -> status
        self.npsso_expired = False

    def install(self, monkeypatch, tmp_path) -> "PsnServer":
        """Make modules/psnapi.py's library talk to this. The rate limit file is our own, not a running app's."""
        from modules import psnapi

        monkeypatch.setattr(request_builder, "get_temp_db_path", lambda: tmp_path / "psn_rate.sqlite")

        def connect(npsso: str) -> PSNAWP:
            api = PSNAWP(npsso, rate_limit=Rate(10_000, Duration.SECOND))
            api.authenticator.request_builder.session.mount("https://", self)
            return api

        monkeypatch.setattr(psnapi, "PSNAWP", connect)
        return self

    def paths(self, ending: str) -> List[Dict[str, str]]:
        """The queries of the requests whose path ends with *ending*."""
        return [query for path, query in self.requests if path.endswith(ending)]

    # -- the transport

    def close(self) -> None:
        pass

    def send(self, request: requests.PreparedRequest, **_kw: Any) -> requests.Response:
        url = urlparse(request.url)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.requests.append((url.path, query))
        response = requests.Response()
        response.request, response.url = request, request.url
        response.status_code = next((code for end, code in self.fail.items() if url.path.endswith(end)), 200)
        if url.path.endswith("/oauth/authorize"):
            response.status_code = 302
            response.headers["location"] = "com.scee.psxandroid.scecompcall://redirect?" + (
                "error=login_required&error_code=4165" if self.npsso_expired else "code=v3.abc")
            body: Any = {}
        elif response.status_code != 200:
            body = {"error": {"code": 0, "message": "refused"}}
        else:
            body = self._answer(url.path, query)
        response._content = json.dumps(body).encode()
        return response

    def _answer(self, path: str, query: Dict[str, str]) -> Any:
        if path.endswith("/oauth/token"):
            return {"access_token": "access", "refresh_token": "refresh", "id_token": "id", "token_type": "bearer",
                    "scope": "psn:mobile.v2.core psn:clientapp", "expires_in": 3599, "refresh_token_expires_in": 5183999}
        if path.endswith("/titles/trophyTitles"):
            wanted = [i for i in query["npTitleIds"].split(",") if i]
            known = {row["npTitleId"]: row for row in self.data["titles_for_title"]["titles"]}
            return {"titles": [known.get(i, {"npTitleId": i, "trophyTitles": []}) for i in wanted]}
        if path.endswith("/trophyTitles"):
            return self._page("trophyTitles", self.data["titles"], query, most=800)
        if path.endswith("/trophies"):
            return {**self.data["earned"], **self._page("trophies", self.data["earned"]["trophies"], query, most=1000)}
        for ending, key in (("/devices/accounts/me", "account"), ("/profiles", "profile"), ("/profile2", "legacy_profile"),
                            ("/basicPresences", "presence"), ("/trophySummary", "summary")):
            if path.endswith(ending):
                return self.data[key]
        if path.endswith("/trophyGroups"):
            return self.data["earned_groups" if "/users/" in path else "groups"]
        raise AssertionError(f"no answer for {path}")

    @staticmethod
    def _page(key: str, rows: List[Any], query: Dict[str, str], most: int) -> Dict[str, Any]:
        """One page; ``nextOffset`` is there only while more follow, as PSN does it."""
        start, size = int(query.get("offset", 0)), min(int(query.get("limit", most)), most)
        out = {key: rows[start:start + size], "totalItemCount": len(rows)}
        if start + size < len(rows):
            out["nextOffset"] = start + size
        return out
