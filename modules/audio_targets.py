# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Audio devices and running apps for the connector "Change volume" action, per platform."""

import logging
import sys
from typing import Any, Callable, Dict, Optional, Tuple

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)


DEFAULT_DEVICE_KEYS = ("", "default")


def get_available_audio_devices() -> Dict[str, str]:
    """Audio devices on this system, always starting with ``""`` = the default output.

    Keys: ``playback:``/``recording:{endpoint id}`` (Windows), ``output:``/``input:{name}``
    (macOS), ``sink:``/``source:{index}`` (Linux). ``""`` (and the older ``"default"``)
    mean the current default output device.
    """
    found: Dict[str, str] = {}
    try:
        import platform

        system = platform.system().lower()

        if system == "windows":
            found = get_windows_audio_devices()
        elif system == "darwin":  # macOS
            found = get_macos_audio_devices()
        elif system == "linux":
            found = get_linux_audio_devices()
    except Exception as e:
        logger.error(f"Error getting audio devices: {e}")
    devices = {"": "Default device"}
    devices.update({k: v for k, v in (found or {}).items() if k not in DEFAULT_DEVICE_KEYS})
    return devices


def get_available_applications() -> Dict[str, str]:
    """Get available applications on the current system"""
    try:
        import platform

        system = platform.system().lower()

        if system == "windows":
            return get_windows_applications()
        elif system == "darwin":  # macOS
            return get_macos_applications()
        elif system == "linux":
            return get_linux_applications()
        else:
            return {"default": "Default Application"}
    except Exception as e:
        logger.error(f"Error getting applications: {e}")
        return {"default": "Default Application"}


def get_windows_audio_devices() -> Dict[str, str]:
    """Get Windows audio devices using pycaw with actual device names"""
    try:
        import warnings

        import comtypes
        from comtypes import CLSCTX_ALL
        from pycaw.constants import AudioDeviceState
        from pycaw.pycaw import AudioUtilities

        devices = {}
        seen_names = set()  # Track device names to avoid duplicates

        # Temporarily suppress pycaw warnings during device enumeration
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", module="pycaw.*", category=UserWarning)

            # Get all audio devices using the simpler AudioUtilities approach
            try:
                all_devices = AudioUtilities.GetAllDevices()

                for device in all_devices:
                    try:
                        # Only process enabled/active devices
                        if device.state != AudioDeviceState.Active:
                            continue

                        device_id = device.id

                        # Try to get friendly name, but don't fail if we can't
                        try:
                            friendly_name = device.FriendlyName
                            if not friendly_name:
                                continue
                        except Exception:
                            # Skip devices where we can't get the friendly name
                            continue

                        # Skip duplicates by name
                        if friendly_name in seen_names:
                            continue
                        seen_names.add(friendly_name)

                        # Determine if it's a playback or recording device based on name patterns
                        if any(
                            keyword in friendly_name.lower()
                            for keyword in [
                                "speaker",
                                "headphone",
                                "headset",
                                "hdmi",
                                "display",
                            ]
                        ):
                            devices[f"playback:{device_id}"] = f"[OUT] {friendly_name}"
                        elif any(
                            keyword in friendly_name.lower()
                            for keyword in ["microphone", "mic", "input", "line-in"]
                        ):
                            devices[f"recording:{device_id}"] = f"[MIC] {friendly_name}"

                    except Exception as e:
                        # Only log actual errors, not property access issues
                        if "COMError" not in str(e):
                            logger.warning(f"Error processing device: {e}")
                        continue

            except Exception as e:
                logger.warning(f"Error getting all devices: {e}")

        # If no devices found, provide fallback
        if not devices:
            devices = {"default": "Default Device"}

        return devices

    except ImportError:
        logger.warning("pycaw not available for Windows device enumeration")
        return {"default": "Default Device (pycaw not installed)"}
    except Exception as e:
        logger.error(f"Error getting Windows audio devices: {e}")
        return {"default": "Default Device (enumeration failed)"}


def get_macos_audio_devices() -> Dict[str, str]:
    """Get macOS audio devices with improved parsing"""
    try:
        import subprocess

        devices = {}

        # Use system_profiler to get audio devices
        result = subprocess.run(
            ["system_profiler", "SPAudioDataType"],
            capture_output=True,
            text=True,
            timeout=10,
        )

        if result.returncode != 0:
            logger.warning("system_profiler failed, trying alternative method")
            return get_macos_audio_devices_fallback()

        # system_profiler prints each device as an indented "Name:" line followed by
        # deeper "Key: Value" lines (Input Channels, Output Channels, Default Output Device...).
        blocks = []  # [name, {key: value}, property indent]
        for raw in result.stdout.split("\n"):
            line = raw.strip()
            key, sep, value = line.partition(":")
            if not sep:
                continue
            indent = len(raw) - len(raw.lstrip())
            current = blocks[-1] if blocks else None
            if not value.strip() and (current is None or current[2] is None or indent < current[2]):
                blocks.append([key.strip(), {}, None])
            elif current is not None:
                current[1][key.strip()] = value.strip()
                if current[2] is None:
                    current[2] = indent

        for name, props, _indent in blocks:
            is_output = any(k in props for k in ("Output Channels", "Output Source", "Default Output Device"))
            is_input = any(k in props for k in ("Input Channels", "Input Source", "Default Input Device"))
            # Section headers ("Audio:", "Devices:") have no device properties.
            lowered = name.lower()
            if is_output:
                if "headphone" in lowered or "headset" in lowered:
                    icon = "[HEAD]"
                elif "speaker" in lowered:
                    icon = "[SPK]"
                elif "display" in lowered:
                    icon = "[DSP]"
                else:
                    icon = "[OUT]"
                label = f"{icon} {name}"
                if props.get("Default Output Device") == "Yes":
                    label += " (Default)"
                devices[f"output:{name}"] = label
            if is_input:
                label = f"[MIC] {name}"
                if props.get("Default Input Device") == "Yes":
                    label += " (Default)"
                devices[f"input:{name}"] = label

        # If we didn't find any devices, try fallback method
        if not devices:
            return get_macos_audio_devices_fallback()

        return devices

    except Exception as e:
        logger.error(f"Error getting macOS audio devices: {e}")
        return get_macos_audio_devices_fallback()


def get_macos_audio_devices_fallback() -> Dict[str, str]:
    """Fallback method for macOS audio device enumeration"""
    try:
        import subprocess

        devices = {"default": "Default Device"}

        # Try using audio device list command
        try:
            result = subprocess.run(
                ["audiodevice", "list"],
                capture_output=True,
                text=True,
                timeout=5,
            )

            if result.returncode == 0:
                lines = result.stdout.split("\n")
                for line in lines:
                    if "Device:" in line:
                        device_info = line.split("Device:", 1)[1].strip()
                        devices[device_info] = device_info

        except (subprocess.SubprocessError, FileNotFoundError):
            pass

        # Try using SwitchAudioSource if available
        try:
            result = subprocess.run(
                ["SwitchAudioSource", "-a"],
                capture_output=True,
                text=True,
                timeout=5,
            )

            if result.returncode == 0:
                lines = result.stdout.split("\n")
                for line in lines:
                    line = line.strip()
                    if line and not line.startswith("("):
                        # Extract device name (usually before the first parenthesis)
                        device_name = line.split("(")[0].strip()
                        if device_name:
                            devices[device_name] = device_name

        except (subprocess.SubprocessError, FileNotFoundError):
            pass

        return devices

    except Exception as e:
        logger.error(f"Error in macOS audio device fallback: {e}")
        return {"default": "Default Device"}


def get_linux_audio_devices() -> Dict[str, str]:
    """Get Linux audio devices using pulsectl with improved formatting"""
    try:
        import pulsectl

        devices = {}

        with pulsectl.Pulse("device-enumeration") as pulse:
            # Get output devices (speakers)
            for sink in pulse.sink_list():
                device_name = sink.description or f"Sink {sink.index}"
                # Add appropriate icon based on device type
                if (
                    "headphone" in device_name.lower()
                    or "headset" in device_name.lower()
                ):
                    icon = "[HEAD]"
                elif "speaker" in device_name.lower():
                    icon = "[SPK]"
                elif "hdmi" in device_name.lower() or "display" in device_name.lower():
                    icon = "[DSP]"
                else:
                    icon = "[OUT]"
                devices[f"sink:{sink.index}"] = f"{icon} {device_name}"

            # Get input devices (microphones)
            for source in pulse.source_list():
                if not source.name.endswith(".monitor"):  # Skip monitor sources
                    device_name = source.description or f"Source {source.index}"
                    # Add microphone icon
                    if (
                        "microphone" in device_name.lower()
                        or "mic" in device_name.lower()
                    ):
                        icon = "[MIC]"
                    elif "webcam" in device_name.lower():
                        icon = "[CAM]"
                    else:
                        icon = "[MIC]"
                    devices[f"source:{source.index}"] = f"{icon} {device_name}"

        return devices if devices else {"default": "Default Device"}
    except ImportError:
        logger.warning("pulsectl not available for Linux device enumeration")
        return {"default": "Default Device (pulsectl not installed)"}
    except Exception as e:
        logger.error(f"Error getting Linux audio devices: {e}")
        return {"default": "Default Device (enumeration failed)"}


# ---------------------------------------------------------------------------
#  Reading and changing a device or app volume ("Change volume" connector action)
# ---------------------------------------------------------------------------
#
# Values are {"volume": 0-100 float, "muted": bool}. Every call is blocking (COM,
# osascript, PulseAudio); callers run them through ``run_audio_call`` so they never
# block the connector loop and Windows COM is set up once on its own thread.


class AudioTargetError(Exception):
    """The volume change can't be done; ``reason``/``hint`` are plain language."""

    def __init__(self, reason: str, hint: str = "", details: str = ""):
        super().__init__(reason)
        self.reason = reason
        self.hint = hint
        self.details = details


_AUDIO_EXECUTOR = None
_AUDIO_EXECUTOR_LOCK = HubSafeLock()


def _audio_thread_init() -> None:
    if sys.platform == "win32":
        try:
            import comtypes

            comtypes.CoInitialize()
        except Exception:
            logger.debug("COM initialisation for audio failed", exc_info=True)


def _audio_executor():
    global _AUDIO_EXECUTOR
    with _AUDIO_EXECUTOR_LOCK:
        if _AUDIO_EXECUTOR is None:
            from concurrent.futures import ThreadPoolExecutor

            _AUDIO_EXECUTOR = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="MycelianAudio", initializer=_audio_thread_init
            )
        return _AUDIO_EXECUTOR


async def run_audio_call(fn: Callable[..., Any], *args: Any) -> Any:
    """Run a blocking audio call on the single audio thread (COM-ready on Windows)."""
    import asyncio

    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_audio_executor(), lambda: fn(*args))


def parse_device_target(target: str) -> Tuple[str, str]:
    """("default" | "playback" | "recording" | "output" | "input" | "sink" | "source", id)."""
    text = str(target or "").strip()
    if text.lower() in DEFAULT_DEVICE_KEYS:
        return "default", ""
    kind, sep, ident = text.partition(":")
    if sep and kind.lower() in ("playback", "recording", "output", "input", "sink", "source"):
        return kind.lower(), ident
    return "named", text  # an older saved device name


def _clamp_volume(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 50.0
    if number != number:
        return 50.0
    return max(0.0, min(100.0, number))


def read_device(target: str) -> Dict[str, Any]:
    """Current volume and mute state of *target* (see ``parse_device_target``)."""
    system = sys.platform
    if system == "win32":
        return _win_read(_win_endpoint(target))
    if system == "darwin":
        return _mac_read(target)
    if system.startswith("linux"):
        return _pulse_call(target, None, None)
    raise AudioTargetError("volume control isn't supported on this system")


def write_device(target: str, volume: Optional[float] = None, muted: Optional[bool] = None) -> None:
    """Set the volume (0-100) and/or mute state of *target*; None leaves it as it is."""
    system = sys.platform
    if system == "win32":
        _win_write(_win_endpoint(target), volume, muted)
    elif system == "darwin":
        _mac_write(target, volume, muted)
    elif system.startswith("linux"):
        _pulse_call(target, volume, muted)
    else:
        raise AudioTargetError("volume control isn't supported on this system")


def read_app(app_name: str) -> Dict[str, Any]:
    ctl = _win_app_volume(app_name)
    return {"volume": _clamp_volume(ctl.GetMasterVolume() * 100.0), "muted": bool(ctl.GetMute())}


def write_app(app_name: str, volume: Optional[float] = None, muted: Optional[bool] = None) -> None:
    ctl = _win_app_volume(app_name)
    if volume is not None:
        ctl.SetMasterVolume(_clamp_volume(volume) / 100.0, None)
    if muted is not None:
        ctl.SetMute(1 if muted else 0, None)


# -- Windows (pycaw) -------------------------------------------------------------


def _win_import():
    try:
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    except ImportError as e:
        raise AudioTargetError(
            "the Windows audio component is missing", "Reinstall Mycelian.", f"{type(e).__name__}: {e}"
        ) from e
    return AudioUtilities, IAudioEndpointVolume, CLSCTX_ALL


def _win_endpoint_volume(device: Any) -> Any:
    """IAudioEndpointVolume for a pycaw AudioDevice or raw IMMDevice."""
    _utils, IAudioEndpointVolume, CLSCTX_ALL = _win_import()
    ready = getattr(device, "EndpointVolume", None)
    if ready is not None:
        return ready
    raw = getattr(device, "_dev", device)
    interface = raw.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return interface.QueryInterface(IAudioEndpointVolume)


def _win_endpoint(target: str) -> Any:
    AudioUtilities, _iface, _ctx = _win_import()
    kind, ident = parse_device_target(target)
    if kind == "default" or (kind == "playback" and not ident):
        return _win_endpoint_volume(AudioUtilities.GetSpeakers())
    if kind == "recording" and not ident:
        return _win_endpoint_volume(AudioUtilities.GetMicrophone())
    wanted = ident.casefold()
    for device in AudioUtilities.GetAllDevices() or []:
        try:
            dev_id = str(getattr(device, "id", "") or "")
            name = str(getattr(device, "FriendlyName", "") or "")
        except Exception:
            continue
        if dev_id.casefold() == wanted or (kind == "named" and name.casefold() == wanted):
            return _win_endpoint_volume(device)
    raise AudioTargetError(
        "the chosen audio device wasn't found (it may be unplugged)",
        "Plug it back in, or pick the device again in the connector.",
        f"target={target!r}",
    )


def _win_read(volume: Any) -> Dict[str, Any]:
    return {"volume": _clamp_volume(volume.GetMasterVolumeLevelScalar() * 100.0), "muted": bool(volume.GetMute())}


def _win_write(volume: Any, level: Optional[float], muted: Optional[bool]) -> None:
    if level is not None:
        volume.SetMasterVolumeLevelScalar(_clamp_volume(level) / 100.0, None)
    if muted is not None:
        volume.SetMute(1 if muted else 0, None)


def _win_app_volume(app_name: str) -> Any:
    if sys.platform != "win32":
        raise AudioTargetError(
            "changing one app's volume only works on Windows",
            "Change an audio device's volume instead.",
        )
    try:
        from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume
    except ImportError as e:
        raise AudioTargetError("the Windows audio component is missing", "Reinstall Mycelian.") from e
    wanted = str(app_name or "").strip().casefold()
    for session in AudioUtilities.GetAllSessions() or []:
        try:
            process = session.Process
            if process is not None and process.name().casefold() == wanted:
                ready = getattr(session, "SimpleAudioVolume", None)
                return ready if ready is not None else session._ctl.QueryInterface(ISimpleAudioVolume)
        except Exception:
            continue
    raise AudioTargetError(
        f"“{app_name}” isn't playing any sound right now",
        "Start the app (and some sound in it), then try again.",
    )


# -- macOS (osascript) -----------------------------------------------------------

_MAC_INPUT_BEFORE_MUTE: Dict[str, float] = {}


def _osascript(script: str) -> str:
    import subprocess

    try:
        result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        raise AudioTargetError("macOS didn't respond to the volume change", details=str(e)) from e
    if result.returncode != 0:
        err = (result.stderr or "").strip()
        if "not allowed" in err.lower() or "denied" in err.lower():
            raise AudioTargetError(
                "macOS didn't allow the audio change",
                "Allow Mycelian in System Settings → Privacy & Security → Automation, then try again.",
                err,
            )
        raise AudioTargetError("macOS couldn't change the volume", details=err)
    return result.stdout.strip()


def _mac_settings() -> Dict[str, str]:
    # "output volume:50, input volume:75, alert volume:100, output muted:false"
    out = {}
    for part in _osascript("get volume settings").split(","):
        key, _sep, value = part.strip().partition(":")
        out[key.strip()] = value.strip()
    return out


def _mac_side(target: str) -> str:
    """"output" or "input"; only the current default device of each can be changed."""
    kind, ident = parse_device_target(target)
    if kind == "default":
        return "output"
    side = "input" if kind in ("input", "recording", "source") else "output"
    if kind in ("output", "input") and ident:
        label = get_macos_audio_devices().get(f"{side}:{ident}", "")
        if label and not label.endswith("(Default)"):
            raise AudioTargetError(
                f"macOS can only change the volume of the current {side} device, and “{ident}” isn't it",
                f"Make “{ident}” the {side} device in System Settings → Sound, or pick the default device.",
            )
    return side


def _mac_read(target: str) -> Dict[str, Any]:
    side = _mac_side(target)
    settings = _mac_settings()
    if side == "input":
        volume = _clamp_volume(settings.get("input volume", 0))
        return {"volume": volume, "muted": volume == 0}
    return {
        "volume": _clamp_volume(settings.get("output volume", 0)),
        "muted": settings.get("output muted", "false").lower() == "true",
    }


def _mac_write(target: str, volume: Optional[float], muted: Optional[bool]) -> None:
    side = _mac_side(target)
    if side == "input":
        # macOS has no microphone mute here: muting sets the input volume to 0 and
        # unmuting puts back the level it had before.
        if muted is True:
            current = _clamp_volume(_mac_settings().get("input volume", 0))
            if current > 0:
                _MAC_INPUT_BEFORE_MUTE["input"] = current
            volume = 0.0
        elif muted is False and volume is None:
            current = _clamp_volume(_mac_settings().get("input volume", 0))
            if current == 0:
                volume = _MAC_INPUT_BEFORE_MUTE.pop("input", 50.0)
        if volume is not None:
            _osascript(f"set volume input volume {int(round(_clamp_volume(volume)))}")
        return
    if volume is not None:
        _osascript(f"set volume output volume {int(round(_clamp_volume(volume)))}")
    if muted is not None:
        _osascript(f"set volume output muted {'true' if muted else 'false'}")


# -- Linux (PulseAudio / PipeWire via pulsectl) ----------------------------------


def _pulse_call(target: str, volume: Optional[float], muted: Optional[bool]) -> Dict[str, Any]:
    """Read (and, when given, change) a sink or source; returns its values before the change."""
    try:
        import pulsectl
    except ImportError as e:
        raise AudioTargetError(
            "the Linux audio component is missing",
            "Install PulseAudio or PipeWire's pulse server, then reinstall Mycelian.",
            f"{type(e).__name__}: {e}",
        ) from e
    kind, ident = parse_device_target(target)
    try:
        with pulsectl.Pulse("mycelian-volume") as pulse:
            device = _pulse_device(pulse, kind, ident)
            before = {"volume": _clamp_volume(device.volume.value_flat * 100.0), "muted": bool(device.mute)}
            if volume is not None:
                pulse.volume_set_all_chans(device, _clamp_volume(volume) / 100.0)
            if muted is not None:
                pulse.mute(device, bool(muted))
            return before
    except AudioTargetError:
        raise
    except Exception as e:
        raise AudioTargetError(
            "the sound server didn't accept the change", "Check that PulseAudio or PipeWire is running.", str(e)
        ) from e


def _pulse_device(pulse: Any, kind: str, ident: str) -> Any:
    sources = kind in ("source", "input", "recording")
    devices = list(pulse.source_list() if sources else pulse.sink_list())
    if kind == "default" or not ident:
        info = pulse.server_info()
        wanted_name = info.default_source_name if sources else info.default_sink_name
        for device in devices:
            if device.name == wanted_name:
                return device
        if devices:
            return devices[0]
    else:
        for device in devices:
            # Device keys hold PulseAudio's index (not the position in the list).
            if str(device.index) == ident or device.name == ident or (device.description or "") == ident:
                return device
    raise AudioTargetError(
        "the chosen audio device wasn't found (it may be unplugged)",
        "Plug it back in, or pick the device again in the connector.",
        f"{kind}:{ident}",
    )


def get_windows_applications() -> Dict[str, str]:
    """Get Windows applications using psutil"""
    try:
        import psutil

        applications = {}

        for proc in psutil.process_iter(["pid", "name"]):
            try:
                if proc.info["name"]:
                    app_name = proc.info["name"]
                    # Filter out system processes
                    if not any(
                        sys_proc in app_name.lower()
                        for sys_proc in [
                            "svchost",
                            "system",
                            "winlogon",
                            "csrss",
                            "smss",
                        ]
                    ):
                        applications[app_name] = app_name
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        # Sort alphabetically and limit to first 50 to avoid UI clutter
        sorted_apps = dict(sorted(applications.items())[:50])
        return sorted_apps
    except ImportError:
        logger.warning("psutil not available for Windows application enumeration")
        return {"default": "Default Application"}
    except Exception as e:
        logger.error(f"Error getting Windows applications: {e}")
        return {"default": "Default Application"}


def get_macos_applications() -> Dict[str, str]:
    """Get macOS applications using psutil"""
    try:
        import psutil

        applications = {}

        for proc in psutil.process_iter(["pid", "name"]):
            try:
                if proc.info["name"]:
                    app_name = proc.info["name"]
                    # Filter out system processes
                    if not any(
                        sys_proc in app_name.lower()
                        for sys_proc in ["kernel", "launchd", "system", "windowserver"]
                    ):
                        applications[app_name] = app_name
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        # Sort alphabetically and limit to first 50 to avoid UI clutter
        sorted_apps = dict(sorted(applications.items())[:50])
        return sorted_apps
    except ImportError:
        logger.warning("psutil not available for macOS application enumeration")
        return {"default": "Default Application"}
    except Exception as e:
        logger.error(f"Error getting macOS applications: {e}")
        return {"default": "Default Application"}


def get_linux_applications() -> Dict[str, str]:
    """Get Linux applications using psutil"""
    try:
        import psutil

        applications = {}

        for proc in psutil.process_iter(["pid", "name"]):
            try:
                if proc.info["name"]:
                    app_name = proc.info["name"]
                    # Filter out system processes
                    if not any(
                        sys_proc in app_name.lower()
                        for sys_proc in [
                            "systemd",
                            "init",
                            "kthreadd",
                            "ksoftirqd",
                            "migration",
                        ]
                    ):
                        applications[app_name] = app_name
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        # Sort alphabetically and limit to first 50 to avoid UI clutter
        sorted_apps = dict(sorted(applications.items())[:50])
        return sorted_apps
    except ImportError:
        logger.warning("psutil not available for Linux application enumeration")
        return {"default": "Default Application"}
    except Exception as e:
        logger.error(f"Error getting Linux applications: {e}")
        return {"default": "Default Application"}


def check_audio_permissions() -> Dict[str, Any]:
    """Check audio permissions for the current operating system"""
    try:
        import platform

        system = platform.system().lower()

        if system == "darwin":  # macOS
            return check_macos_audio_permissions()
        elif system == "windows":
            return check_windows_audio_permissions()
        elif system == "linux":
            return check_linux_audio_permissions()
        else:
            return {
                "has_permissions": True,
                "message": "Unknown operating system",
                "can_request": False,
            }
    except Exception as e:
        logger.error(f"Error checking audio permissions: {e}")
        return {
            "has_permissions": False,
            "message": f"Error checking permissions: {e}",
            "can_request": False,
        }


def check_macos_audio_permissions() -> Dict[str, Any]:
    """Check macOS microphone and audio permissions"""
    try:
        # Check if we can access microphone using system_profiler
        import subprocess

        result = subprocess.run(
            ["system_profiler", "SPMicrophoneDataType"],
            capture_output=True,
            text=True,
            timeout=5,
        )

        if result.returncode == 0 and "No microphone" not in result.stdout:
            return {
                "has_permissions": True,
                "message": "Microphone access available",
                "can_request": False,  # Permissions are granted automatically when first requested
            }
        else:
            return {
                "has_permissions": False,
                "message": "Microphone access may be restricted. Check System Preferences > Security & Privacy > Microphone",
                "can_request": False,
            }
    except Exception as e:
        logger.error(f"Error checking macOS audio permissions: {e}")
        return {
            "has_permissions": False,
            "message": "Unable to check microphone permissions",
            "can_request": False,
        }


def check_windows_audio_permissions() -> Dict[str, Any]:
    """Check Windows audio permissions and administrator status"""
    try:
        import ctypes

        # Check if running as administrator
        is_admin = ctypes.windll.shell32.IsUserAnAdmin() != 0

        if is_admin:
            return {
                "has_permissions": True,
                "message": "Running as administrator - full audio control available",
                "can_request": False,
                "is_admin": True,
            }
        else:
            return {
                "has_permissions": False,
                "message": "Not running as administrator. Some audio operations may be restricted.",
                "can_request": True,
                "is_admin": False,
                "request_message": "Restart the application as administrator to enable full audio control",
            }
    except Exception as e:
        logger.error(f"Error checking Windows audio permissions: {e}")
        return {
            "has_permissions": False,
            "message": "Unable to check administrator status",
            "can_request": False,
        }


def check_linux_audio_permissions() -> Dict[str, Any]:
    """Check Linux audio permissions"""
    try:
        import grp
        import os
        import pwd

        # Get current user
        current_user = pwd.getpwuid(os.getuid()).pw_name

        # Check if user is in audio group
        try:
            audio_group = grp.getgrnam("audio")
            user_in_audio_group = current_user in audio_group.gr_mem
        except KeyError:
            # Audio group doesn't exist
            user_in_audio_group = False

        if user_in_audio_group:
            return {
                "has_permissions": True,
                "message": "User is in audio group - audio access available",
                "can_request": False,
            }
        else:
            return {
                "has_permissions": False,
                "message": "User is not in the 'audio' group. Audio device access may be restricted.",
                "can_request": True,
                "request_message": f"Add user to audio group: 'sudo usermod -a -G audio {current_user}' then restart the application",
            }
    except Exception as e:
        logger.error(f"Error checking Linux audio permissions: {e}")
        return {
            "has_permissions": False,
            "message": "Unable to check audio group membership",
            "can_request": False,
        }


def request_audio_permissions() -> bool:
    """Request audio permissions for the current operating system"""
    try:
        import platform

        system = platform.system().lower()

        if system == "darwin":  # macOS
            return request_macos_audio_permissions()
        elif system == "windows":
            return request_windows_audio_permissions()
        elif system == "linux":
            return request_linux_audio_permissions()
        else:
            logger.warning(f"Permission request not supported on {system}")
            return False
    except Exception as e:
        logger.error(f"Error requesting audio permissions: {e}")
        return False


def request_macos_audio_permissions() -> bool:
    """Request macOS audio permissions - opens System Preferences"""
    try:
        import subprocess

        # Try to open System Preferences to Microphone pane
        script = """
        tell application "System Preferences"
            activate
            reveal anchor "Privacy_Microphone" of pane id "com.apple.preference.security"
        end tell
        """

        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
        )

        if result.returncode == 0:
            logger.info("Opened macOS System Preferences for microphone permissions")
            return True
        else:
            logger.error(f"Failed to open System Preferences: {result.stderr}")
            return False
    except Exception as e:
        logger.error(f"Error requesting macOS permissions: {e}")
        return False


def request_windows_audio_permissions() -> bool:
    """Request Windows audio permissions by attempting to run as admin"""
    try:
        import sys

        # Try to relaunch as administrator
        script = f"""
        If (-NOT ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {{
            $arguments = "& '{sys.executable}'"
            foreach ($arg in $args) {{
                $arguments += " '$arg'"
            }}
            Start-Process powershell -Verb runAs -ArgumentList $arguments
            Exit
        }}
        """

        # For now, just show a message
        logger.info(
            "To run as administrator, right-click the application and select 'Run as administrator'"
        )
        return True
    except Exception as e:
        logger.error(f"Error requesting Windows permissions: {e}")
        return False


def request_linux_audio_permissions() -> bool:
    """Request Linux audio permissions by showing instructions"""
    try:
        import os
        import pwd

        current_user = pwd.getpwuid(os.getuid()).pw_name
        command = f"sudo usermod -a -G audio {current_user}"

        logger.info(f"To add audio permissions, run: {command}")
        logger.info("Then restart the application")

        # Try to run the command if we have sudo access
        import subprocess

        result = subprocess.run(
            ["sudo", "usermod", "-a", "-G", "audio", current_user],
            capture_output=True,
            text=True,
        )

        if result.returncode == 0:
            logger.info("Successfully added user to audio group")
            return True
        else:
            logger.warning(f"Failed to add user to audio group: {result.stderr}")
            return False
    except Exception as e:
        logger.error(f"Error requesting Linux permissions: {e}")
        return False
