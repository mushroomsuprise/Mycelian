# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/canvas_background.py: the picture behind the canvas and Preview."""

from __future__ import annotations

import base64
import io

import flask
import pytest

from modules import obs_service
from modules.spore_studio import canvas_background as cb, kept_files

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
JPG = b"\xff\xd8\xff" + b"0" * 20
API = "/api/spore-studio/backdrop"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(kept_files, "get_data_path", lambda rel: str(tmp_path / rel))

    class Engine:
        app = flask.Flask(__name__)

        @staticmethod
        def _run_off_hub(fn, *args):
            return fn(*args)

    cb.register(Engine)
    return Engine.app.test_client()


def _send(client, data, name="a.png"):
    return client.post(API + "/picture", data={"file": (io.BytesIO(data), name)})


def test_one_picture_that_the_next_one_replaces(client, tmp_path):
    assert client.get(API + "/picture").status_code == 404
    assert _send(client, PNG).status_code == 200
    shown = client.get(API + "/picture")
    assert shown.data == PNG and shown.headers["Content-Type"] == "image/png" and shown.headers["Cache-Control"] == "no-store"
    assert _send(client, JPG, "b.exe").status_code == 200, "what is in the file counts"
    assert client.get(API + "/picture").headers["Content-Type"] == "image/jpeg"
    assert [p.name for p in (tmp_path / "data" / "spore_studio" / "backdrop").iterdir()] == ["picture.jpg"]


@pytest.mark.parametrize("data", [b"", b"<svg onload='alert(1)'/>", b"<html>"])
def test_only_pictures_and_the_old_one_stays(client, data):
    _send(client, PNG)
    answer = _send(client, data, "x.svg")
    assert answer.status_code == 400 and "isn't a picture" in answer.get_json()["error"]
    assert client.get(API + "/picture").data == PNG


def test_too_large_or_missing(client, monkeypatch):
    assert client.post(API + "/picture").status_code == 400
    monkeypatch.setattr(cb, "MAX_BYTES", 10)
    assert "larger than" in _send(client, PNG).get_json()["error"]


class _Obs:
    def __init__(self, answer, connected=True):
        self.answer, self.connected = answer, connected

    def is_connected(self):
        return self.connected

    def program_screenshot_blocking(self):
        return self.answer


def test_the_scene_in_obs_for_this_computer_only(client, monkeypatch):
    monkeypatch.setattr(obs_service, "obs_service", _Obs((True, "data:image/jpg;base64," + base64.b64encode(JPG).decode())))
    shown = client.get(API + "/obs")
    assert shown.data == JPG and shown.headers["Content-Type"] == "image/jpeg"
    assert client.get(API + "/obs", environ_base={"REMOTE_ADDR": "192.168.1.20"}).status_code == 403


@pytest.mark.parametrize("obs, words", [
    (_Obs(None, connected=False), "isn't connected"),
    (_Obs((False, "boom")), "didn't send a picture"),
    (_Obs((True, "data:image/jpg;base64,***")), "didn't send a picture"),
    (_Obs((True, "")), "didn't send a picture"),
    (_Obs((True, "data:text/html;base64," + base64.b64encode(b"<html>").decode())), "didn't send a picture"),
])
def test_obs_without_a_picture_says_what_to_do(client, monkeypatch, obs, words):
    monkeypatch.setattr(obs_service, "obs_service", obs)
    answer = client.get(API + "/obs")
    assert answer.status_code == 400 and words in answer.get_json()["error"]
