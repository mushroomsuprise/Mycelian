# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Smart lights: the saved list, effects that go back, and the Set lights connector action."""

import asyncio
import threading
import time

import pytest

from modules import connector_actions as ca
from modules import smart_lights as sl
from modules.smart_light_drivers import LightError


class Lamp:
    """A driver whose light remembers what it shows."""

    def __init__(self):
        self.now = {"on": True, "look": "sunset"}
        self.log, self.fail, self.reads = [], [], 0

    def read(self, light):
        self.reads += 1
        self._maybe_fail("read")
        return dict(self.now)

    def _maybe_fail(self, what):
        if what in self.fail:
            self.fail.remove(what)
            raise LightError(f"{what} failed")

    def apply(self, light, color, brightness, fade_s, before):
        self._maybe_fail("apply")
        self.now = {"on": True, "look": color or self.now["look"], "bri": brightness}
        self.log.append((color, brightness))

    def power(self, light, on):
        self.now["on"] = on
        self.log.append(on)

    def restore(self, light, state):
        self._maybe_fail("restore")
        self.now = dict(state)
        self.log.append("back")

    def scan(self):
        return [light("govee:1", "Bar", "govee")]


def light(lid, name, kind="wled", **more):
    return {"id": lid, "name": name, "kind": kind, "host": "h", **more}


@pytest.fixture
def saved(monkeypatch):
    from modules import database_manager, encryption_utils

    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), path in store))
    monkeypatch.setattr(encryption_utils, "ensure_encrypted", lambda v: "enc:" + v)
    monkeypatch.setattr(encryption_utils, "ensure_decrypted", lambda v: v.removeprefix("enc:"))
    monkeypatch.setattr(sl, "FLASH_STEP_S", 0.01)
    monkeypatch.setattr(sl, "RETRY_S", 0.01)
    return store


@pytest.fixture
def one(saved):
    lamp = Lamp()
    service = sl.SmartLights({"wled": lamp, "govee": lamp, "hue": lamp})
    service.add([light("wled:1", "Shelf")])
    return service, lamp


RED, BLUE, BEFORE = (255, 0, 0), (0, 0, 255), {"on": True, "look": "sunset"}


def test_colors():
    assert sl.parse_color("Hot Pink") == (255, 105, 180) and sl.parse_color("8b5cf6") == (139, 92, 246) == sl.parse_color("#8B5CF6")
    assert sl.parse_color("random") in sl._RANDOM_COLORS
    assert sl.parse_color("hello chat") is None and sl.parse_color("") is None and sl.parse_color(None) is None


def test_the_list_is_kept_and_names_stay_unique(saved):
    service = sl.SmartLights({})
    assert service.lights() == []
    assert service.add([light("wled:1", "WLED"), light("wled:2", "WLED")]) == 2
    assert [x["name"] for x in service.lights()] == ["WLED", "WLED 2"]
    assert service.rename("wled:2", " Desk ") and not service.rename("wled:2", " ") and not service.rename("gone", "x")
    assert service.add([light("wled:2", "WLED", host="new")]) == 0, "found again"
    again = sl.SmartLights({})
    desk = next(x for x in again.lights() if x["name"] == "Desk")
    assert desk["host"] == "new"
    assert [x["id"] for x in again.pick(["desk"])] == ["wled:2"] and len(again.pick([])) == 2 and again.pick(["gone"]) == []
    assert again.remove("wled:2") and [x["id"] for x in sl.SmartLights({}).lights()] == ["wled:1"]


def test_a_bridge_key_is_encrypted_and_goes_with_its_last_light(saved):
    class Hue:
        bridges = None

        def set_bridges(self, bridges):
            self.bridges = bridges

    hue = Hue()
    service = sl.SmartLights({"hue": hue})
    bridge = {"id": "b1", "host": "h", "key": "secret", "fingerprint": "f", "name": "Living room"}
    service.add([light("hue:1", "Desk", "hue", bridge="b1")], bridge)
    assert saved[sl.DB_PATH]["bridges"][0]["key"] == "enc:secret" and hue.bridges == [bridge]
    fresh = sl.SmartLights({"hue": Hue()})
    assert fresh.bridges() == [{"id": "b1", "host": "h", "name": "Living room"}] and fresh.drivers["hue"].bridges == [bridge]
    service.remove("hue:1")
    assert service.bridges() == [] and hue.bridges == []


def test_a_color_goes_back_after_a_while(one):
    service, lamp = one
    assert service.run(sl.Effect("color", RED, 80, seconds=0.05)) == 1
    service.wait()
    assert lamp.log == [(RED, 80), "back"] and lamp.now == BEFORE


def test_a_color_without_an_end_stays(one):
    service, lamp = one
    service.run(sl.Effect("color", RED, 80))
    service.wait()
    assert lamp.log == [(RED, 80)] and service._before == {}


def test_a_flash_always_goes_back(one):
    service, lamp = one
    service.run(sl.Effect("flash", BLUE, 100, 2))
    service.wait()
    assert lamp.log == [(BLUE, 100), (None, sl.FLASH_DIM)] * 2 + ["back"] and lamp.now == BEFORE


def test_the_newest_effect_wins_and_the_first_look_comes_back(one):
    service, lamp = one
    service.run(sl.Effect("color", RED, 80, seconds=30))
    for _ in range(200):
        if lamp.log:
            break
        time.sleep(0.01)
    service.run(sl.Effect("color", BLUE, 80, seconds=0.05), ["Shelf"])
    service.wait()
    assert lamp.log == [(RED, 80), (BLUE, 80), "back"] and lamp.now == BEFORE and lamp.reads == 1


def test_a_lost_message_is_tried_again_and_a_dead_light_reported(one):
    service, lamp = one
    lamp.fail = ["restore"]
    service.run(sl.Effect("off", seconds=0.01))
    service.wait()
    assert lamp.now == BEFORE and service.problems == {}
    lamp.fail = ["read"]
    service.run(sl.Effect("color", RED))
    service.wait()
    assert service.problems == {"wled:1": "read failed"}
    service.run(sl.Effect("on"))
    service.wait()
    assert service.problems == {}


def test_closing_puts_lights_back(one):
    service, lamp = one
    service.run(sl.Effect("color", RED, 80, seconds=600))
    for _ in range(200):
        if lamp.log:
            break
        time.sleep(0.01)
    service.stop(1.0)
    assert lamp.now == BEFORE and threading.active_count() < 50


def test_finding_govee(one):
    service, lamp = one
    assert service.find_govee() == 1 and len(service.lights()) == 2
    lamp.scan = lambda: []
    with pytest.raises(LightError):
        service.find_govee()
    with pytest.raises(LightError):
        service.connect_hue("not an address!")


def test_the_connector_action(one, monkeypatch):
    service, lamp = one
    problems, out = [], {}
    monkeypatch.setattr(sl, "get_smart_lights", lambda: service)
    monkeypatch.setattr(ca, "report_action_problem", lambda *a, **k: problems.append(a[0]))
    monkeypatch.setattr(ca, "_store_outputs", lambda trigger, values: out.update(values))

    def run(event=None, **config):
        action = ca.create_action(ca.ActionType.SET_LIGHTS, "a", "n", **config)
        done = asyncio.run(action.execute(event or {}, event or {}))
        service.wait()
        return done

    assert run({"message": "red"}, color="{message}", seconds=0) and out == {"color": "#ff0000"} and lamp.log == [(RED, 100)]
    assert not run({"message": "banana split"}, color="{message}") and "banana split" in problems[-1]
    assert run(operation="off", color="nonsense", seconds=0) and lamp.now["on"] is False
    assert not run(lights=["gone"], seconds=0) and problems[-1] == "there is no light to set"


def test_a_lost_message_in_the_middle_of_a_flash_does_not_leave_the_light_in_it(one):
    service, lamp = one
    real = lamp.apply

    def third_is_lost(*args):
        if len(lamp.log) == 2:
            lamp.log.append("lost")
            raise LightError("no answer")
        real(*args)

    lamp.apply = third_is_lost
    service.run(sl.Effect("flash", (255, 0, 0), flashes=3))
    service.wait()
    assert lamp.now == {"on": True, "look": "sunset"} and service.problems == {"wled:1": "no answer"}


def test_a_light_that_could_not_be_put_back_is_by_the_next_effect(one, monkeypatch):
    service, lamp = one
    lamp.fail = ["restore", "restore"]
    service.run(sl.Effect("flash", (255, 0, 0), flashes=1))
    service.wait()
    assert lamp.now["look"] == (255, 0, 0)
    service.run(sl.Effect("flash", (0, 255, 0), flashes=1))
    service.wait()
    assert lamp.now == {"on": True, "look": "sunset"} and lamp.reads == 1

    # Much later it's the user's own setting that counts.
    lamp.fail = ["restore", "restore"]
    service.run(sl.Effect("flash", (255, 0, 0), flashes=1))
    service.wait()
    monkeypatch.setattr(sl, "STUCK_S", -1)
    lamp.now = {"on": True, "look": "reading"}
    service.run(sl.Effect("flash", (0, 255, 0), flashes=1))
    service.wait()
    assert lamp.now == {"on": True, "look": "reading"}
