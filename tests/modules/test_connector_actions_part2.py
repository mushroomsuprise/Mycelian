# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""connector_actions.AudioControlAction and the audio_targets backends it uses: value
calculation, temporary changes (stacking, random reset, restore timing, failed applies),
problem reporting, and the Windows / macOS / Linux backends with fake pycaw, pulsectl
and osascript."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import asyncio
import subprocess
import types
from types import SimpleNamespace

import pytest

from modules import audio_targets as at
from modules import connector_actions as ca
from modules import connector_core as core
from modules.connector_actions import AudioChangeEntry, AudioControlAction, compute_audio_values
from modules.connector_core import ActionType

TRIGGER = {"trigger_id": "t1", "triggered_at": 1.0}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def fresh_registry(monkeypatch):
    monkeypatch.setattr(AudioControlAction, "_active_restoration_tasks", {})
    monkeypatch.setattr(AudioControlAction, "_audio_change_registry", {})


@pytest.fixture
def slot():
    data = {"connector_id": "cid", "connector_name": "Conn"}
    token = core._action_problem.set(data)
    yield data
    core._action_problem.reset(token)


class FakeDevice:
    """In-memory stand-in for the audio_targets read/write functions."""

    def __init__(self, volume=40.0, muted=False):
        self.values = {}
        self.default = {"volume": volume, "muted": muted}
        self.writes = []
        self.fail_write = None
        self.fail_read = None

    def read(self, target):
        if self.fail_read:
            raise self.fail_read
        return dict(self.values.get(target, self.default))

    def write(self, target, volume=None, muted=None):
        if self.fail_write:
            raise self.fail_write
        self.writes.append((target, volume, muted))
        cur = self.values.setdefault(target, dict(self.default))
        if volume is not None:
            cur["volume"] = volume
        if muted is not None:
            cur["muted"] = muted


@pytest.fixture
def dev(monkeypatch):
    fake = FakeDevice()

    async def direct(fn, *args):
        return fn(*args)

    monkeypatch.setattr(at, "run_audio_call", direct)
    monkeypatch.setattr(at, "read_device", fake.read)
    monkeypatch.setattr(at, "write_device", fake.write)
    monkeypatch.setattr(at, "read_app", fake.read)
    monkeypatch.setattr(at, "write_app", fake.write)
    return fake


def audio(**kw):
    return ca.create_action(ActionType.AUDIO_CONTROL, "aid", "n", **kw)


# --------------------------------------------------------------------------- values


@pytest.mark.parametrize(
    "mode,current,expected",
    [
        ("set", {"volume": 10}, {"volume": 70.0}),
        ("set_random", {"volume": 10}, {"volume": 70.0}),
        ("increase", {"volume": 95}, {"volume": 100.0}),
        ("decrease", {"volume": 5}, {"volume": 0.0}),
        ("mute", {"muted": False}, {"muted": True}),
        ("unmute", {"muted": True}, {"muted": False}),
        ("toggle_mute", {"muted": True}, {"muted": False}),
        ("dance", {}, {}),
    ],
)
def test_compute_audio_values(mode, current, expected):
    assert compute_audio_values(mode, current, 70, 10) == expected


def test_entry_stacking_and_reset():
    e = AudioChangeEntry(original_values={}, current_values={})
    e.extend(30, now=0.0)
    e.extend(30, now=20.0)
    assert e.restore_at == 60.0  # 10 s left + 30 s, not 30 + 30 from now
    e.reset(5, now=21.0)
    assert e.restore_at == 26.0


# --------------------------------------------------------------------------- execute


def test_set_uses_chosen_device(dev):
    assert run(audio(target_device="recording:{mic}", action_mode="set", volume_level=25).execute(
        TRIGGER, {"mic": "abc"}))
    assert dev.writes == [("recording:abc", 25.0, None)]


def test_default_device_and_device_name_fallback(dev):
    assert run(audio(action_mode="mute").execute(TRIGGER, {}))
    assert run(audio(device_name="Old Speakers", action_mode="unmute").execute(TRIGGER, {}))
    assert dev.writes == [("", None, True), ("Old Speakers", None, False)]


def test_random_volume_does_not_change_saved_level(dev, monkeypatch):
    monkeypatch.setattr(ca.random, "uniform", lambda a, b: 12.5)
    a = audio(action_mode="set_random", volume_level=50)
    assert run(a.execute(TRIGGER, {}))
    assert dev.writes == [("", 12.5, None)] and a.volume_level == 50


def test_application_needs_a_name(dev, slot):
    assert not run(audio(control_type="application", target_application="").execute(TRIGGER, {}))
    assert slot["reason"] == "no app is chosen"


def test_unknown_control_type_and_mode(dev, slot):
    assert not run(audio(control_type="laser").execute(TRIGGER, {}))
    assert slot["reason"] == "its audio type isn't supported"
    assert not run(audio(action_mode="dance").execute(TRIGGER, {}))
    assert "isn't a volume change" in slot["reason"]


def test_backend_error_is_reported(dev, slot):
    dev.fail_read = at.AudioTargetError("the chosen audio device wasn't found", "Plug it in.", "x")
    assert not run(audio(target_device="sink:9").execute(TRIGGER, {}))
    assert slot["reason"] == "the chosen audio device wasn't found" and slot["hint"] == "Plug it in."


def test_unexpected_error_is_reported(dev, slot):
    dev.fail_read = RuntimeError("boom")
    assert not run(audio().execute(TRIGGER, {}))
    assert slot["reason"] == "the volume couldn't be changed (RuntimeError)"


def test_temporary_change_restores_after_duration(dev, monkeypatch):
    clock = {"t": 100.0}
    monkeypatch.setattr(ca, "time", SimpleNamespace(monotonic=lambda: clock["t"]), raising=False)
    import time as real_time

    monkeypatch.setattr(real_time, "monotonic", lambda: clock["t"])

    async def go():
        assert await audio(action_mode="set", volume_level=80, duration=30).execute(TRIGGER, {})
        entry = AudioControlAction._audio_change_registry["device:default"]
        assert entry.original_values["volume"] == 40.0 and entry.restore_at == 130.0
        clock["t"] = 120.0
        assert await audio(action_mode="mute", duration=30).execute(TRIGGER, {})
        assert entry.restore_at == 160.0 and entry.original_values == {"volume": 40.0, "muted": False}
        clock["t"] = 161.0
        await asyncio.wait_for(entry.restoration_task, 2)

    run(go())
    assert dev.writes[-1] == ("", 40.0, False)
    assert AudioControlAction._audio_change_registry == {}


def test_failed_temporary_change_leaves_no_baseline(dev):
    dev.fail_write = at.AudioTargetError("nope")
    assert not run(audio(action_mode="set", volume_level=80, duration=30).execute(TRIGGER, {}))
    assert AudioControlAction._audio_change_registry == {}


def test_permanent_change_cancels_pending_restore(dev):
    async def go():
        assert await audio(action_mode="set", volume_level=80, duration=300).execute(TRIGGER, {})
        task = AudioControlAction._audio_change_registry["device:default"].restoration_task
        assert await audio(action_mode="set", volume_level=20).execute(TRIGGER, {})
        await asyncio.sleep(0)
        assert task.cancelled() or task.done()

    run(go())
    assert AudioControlAction._audio_change_registry == {}
    assert dev.writes[-1] == ("", 20.0, None)


def test_class_cleanup_cancels_tasks(dev):
    async def go():
        await audio(action_mode="mute", duration=300).execute(TRIGGER, {})
        task = AudioControlAction._active_restoration_tasks["device:default"]
        AudioControlAction.cancel_all_restoration_tasks()
        AudioControlAction.cleanup_audio_change_registry()
        await asyncio.sleep(0)
        return task

    task = run(go())
    assert task.cancelled() or task.done()
    assert AudioControlAction._active_restoration_tasks == {} and AudioControlAction._audio_change_registry == {}


def test_source_keys():
    a = audio(control_type="application")
    assert a.get_audio_source_key("Game.EXE", "", "") == "app:game.exe"
    d = audio()
    assert d.get_audio_source_key("", "sink:1", "") == "device:sink:1"
    assert d.get_audio_source_key("", "", "") == "device:default"


# --------------------------------------------------------------------------- audio_targets


def test_device_list_always_starts_with_default(monkeypatch):
    monkeypatch.setattr(at, "get_linux_audio_devices", lambda: {"default": "Default Device", "sink:47": "[OUT] A"})
    monkeypatch.setattr("platform.system", lambda: "Linux")
    devices = at.get_available_audio_devices()
    assert list(devices) == ["", "sink:47"] and devices[""] == "Default device"


@pytest.mark.parametrize(
    "target,expected",
    [("", ("default", "")), ("default", ("default", "")), ("sink:47", ("sink", "47")),
     ("playback:{0.0.0}.{x}", ("playback", "{0.0.0}.{x}")), ("Speakers", ("named", "Speakers"))],
)
def test_parse_device_target(target, expected):
    assert at.parse_device_target(target) == expected


def test_run_audio_call_uses_worker_thread():
    import threading

    main = threading.get_ident()
    seen = run(at.run_audio_call(lambda x: (x, threading.get_ident()), 5))
    assert seen[0] == 5 and seen[1] != main


# -- Linux


class _Vol:
    def __init__(self, flat):
        self.value_flat = flat


class _PulseDev:
    def __init__(self, index, name, volume=0.5, mute=False, description=""):
        self.index, self.name, self.volume, self.mute, self.description = index, name, _Vol(volume), mute, description


class _Pulse:
    sinks = []
    sources = []
    calls = []

    def __init__(self, name):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def sink_list(self):
        return list(self.sinks)

    def source_list(self):
        return list(self.sources)

    def server_info(self):
        return SimpleNamespace(default_sink_name="b", default_source_name="mic")

    def volume_set_all_chans(self, dev, v):
        _Pulse.calls.append(("vol", dev.index, v))

    def mute(self, dev, m):
        _Pulse.calls.append(("mute", dev.index, m))


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(at.sys, "platform", "linux")
    _Pulse.sinks = [_PulseDev(3, "a"), _PulseDev(47, "b", volume=0.8, mute=True)]
    _Pulse.sources = [_PulseDev(9, "mic", volume=0.3)]
    _Pulse.calls = []
    monkeypatch.setitem(sys.modules, "pulsectl", SimpleNamespace(Pulse=_Pulse))


def test_linux_finds_sink_by_pulse_index_not_position(linux):
    assert at.read_device("sink:47") == {"volume": 80.0, "muted": True}
    at.write_device("sink:47", 25, False)
    assert _Pulse.calls == [("vol", 47, 0.25), ("mute", 47, False)]


def test_linux_default_and_source(linux):
    assert at.read_device("")["volume"] == 80.0  # default sink "b"
    at.write_device("source:9", None, True)
    assert _Pulse.calls == [("mute", 9, True)]


def test_linux_missing_device(linux):
    with pytest.raises(at.AudioTargetError) as info:
        at.read_device("sink:999")
    assert "wasn't found" in info.value.reason


def test_linux_without_pulsectl(monkeypatch):
    monkeypatch.setattr(at.sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "pulsectl", None)
    with pytest.raises(at.AudioTargetError):
        at.read_device("")


# -- macOS


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(at.sys, "platform", "darwin")
    state = {"output volume": 50, "input volume": 60, "output muted": "false", "scripts": []}

    def fake_run(cmd, capture_output, text, timeout):
        script = cmd[2]
        state["scripts"].append(script)
        if script == "get volume settings":
            out = (f"output volume:{state['output volume']}, input volume:{state['input volume']}, "
                   f"alert volume:100, output muted:{state['output muted']}")
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        parts = script.split()
        if script.startswith("set volume input volume"):
            state["input volume"] = int(parts[-1])
        elif script.startswith("set volume output volume"):
            state["output volume"] = int(parts[-1])
        elif script.startswith("set volume output muted"):
            state["output muted"] = parts[-1]
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(at, "get_macos_audio_devices", lambda: {
        "output:Speakers": "[SPK] Speakers (Default)", "output:HDMI": "[DSP] HDMI",
        "input:Mic": "[MIC] Mic (Default)"})
    at._MAC_INPUT_BEFORE_MUTE.clear()
    return state


def test_mac_output_volume_and_mute(mac):
    assert at.read_device("") == {"volume": 50.0, "muted": False}
    at.write_device("output:Speakers", 30, True)
    assert mac["output volume"] == 30 and mac["output muted"] == "true"


def test_mac_input_device_changes_input_volume(mac):
    assert at.read_device("input:Mic") == {"volume": 60.0, "muted": False}
    at.write_device("input:Mic", None, True)
    assert mac["input volume"] == 0
    at.write_device("input:Mic", None, False)
    assert mac["input volume"] == 60


def test_mac_non_default_output_is_explained(mac):
    with pytest.raises(at.AudioTargetError) as info:
        at.write_device("output:HDMI", 10, None)
    assert "current output device" in info.value.reason and "HDMI" in info.value.hint


def test_mac_osascript_refused(mac, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1, stdout="", stderr="Not allowed"))
    with pytest.raises(at.AudioTargetError) as info:
        at.read_device("")
    assert info.value.reason == "macOS didn't allow the audio change"


def test_app_volume_is_windows_only(monkeypatch):
    monkeypatch.setattr(at.sys, "platform", "darwin")
    with pytest.raises(at.AudioTargetError) as info:
        at.read_app("Spotify")
    assert "only works on Windows" in info.value.reason


# -- Windows


class _EndpointVolume:
    def __init__(self, level=0.5, mute=0):
        self.level, self.mute, self.calls = level, mute, []

    def GetMasterVolumeLevelScalar(self):
        return self.level

    def GetMute(self):
        return self.mute

    def SetMasterVolumeLevelScalar(self, v, ctx):
        self.calls.append(("vol", v))

    def SetMute(self, m, ctx):
        self.calls.append(("mute", m))


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(at.sys, "platform", "win32")
    speakers = SimpleNamespace(EndpointVolume=_EndpointVolume(0.4))
    mic_dev = SimpleNamespace(id="{mic-id}", FriendlyName="Microphone", EndpointVolume=_EndpointVolume(0.9))
    hdmi = SimpleNamespace(id="{hdmi-id}", FriendlyName="HDMI Display", EndpointVolume=_EndpointVolume(0.2, 1))
    session_vol = _EndpointVolume()
    session_vol.GetMasterVolume = lambda: 0.3
    session_vol.SetMasterVolume = lambda v, c: session_vol.calls.append(("app_vol", v))
    session = SimpleNamespace(Process=SimpleNamespace(name=lambda: "Game.exe"), SimpleAudioVolume=session_vol)
    utils = SimpleNamespace(GetSpeakers=lambda: speakers, GetMicrophone=lambda: mic_dev,
                            GetAllDevices=lambda: [hdmi, mic_dev], GetAllSessions=lambda: [session])
    pycaw = types.ModuleType("pycaw.pycaw")
    pycaw.AudioUtilities, pycaw.IAudioEndpointVolume, pycaw.ISimpleAudioVolume = utils, object, object
    pkg = types.ModuleType("pycaw")
    pkg.pycaw = pycaw
    comtypes = types.ModuleType("comtypes")
    comtypes.CLSCTX_ALL = 23
    monkeypatch.setitem(sys.modules, "pycaw", pkg)
    monkeypatch.setitem(sys.modules, "pycaw.pycaw", pycaw)
    monkeypatch.setitem(sys.modules, "comtypes", comtypes)
    return SimpleNamespace(speakers=speakers, mic=mic_dev, hdmi=hdmi, session=session_vol)


def test_windows_default_speakers(windows):
    assert at.read_device("") == {"volume": 40.0, "muted": False}
    at.write_device("", 70, True)
    assert windows.speakers.EndpointVolume.calls == [("vol", 0.7), ("mute", 1)]


def test_windows_specific_device_by_endpoint_id(windows):
    assert at.read_device("playback:{hdmi-id}") == {"volume": 20.0, "muted": True}
    at.write_device("recording:{mic-id}", None, True)
    assert windows.mic.EndpointVolume.calls == [("mute", 1)]
    assert windows.speakers.EndpointVolume.calls == []  # not the default speakers


def test_windows_missing_device(windows):
    with pytest.raises(at.AudioTargetError):
        at.read_device("playback:{gone}")


def test_windows_raw_immdevice_is_activated(windows, monkeypatch):
    vol = _EndpointVolume(0.6)
    raw = SimpleNamespace(Activate=lambda iid, ctx, p: SimpleNamespace(QueryInterface=lambda iface: vol))
    sys.modules["pycaw.pycaw"].AudioUtilities.GetSpeakers = lambda: raw
    sys.modules["pycaw.pycaw"].IAudioEndpointVolume = SimpleNamespace(_iid_="iid")
    assert at.read_device("")["volume"] == 60.0


def test_windows_app_volume(windows):
    assert at.read_app("game.EXE")["volume"] == 30.0
    at.write_app("Game.exe", 50, True)
    assert windows.session.calls == [("app_vol", 0.5), ("mute", 1)]
    with pytest.raises(at.AudioTargetError) as info:
        at.read_app("Other.exe")
    assert "isn't playing any sound" in info.value.reason
