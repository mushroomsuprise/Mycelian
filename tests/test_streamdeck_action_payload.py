#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Regression tests for Stream Deck template action payload merge and coercion."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from modules.web_engine import (  # noqa: E402
    WebEngine,
    _coerce_streamdeck_action_data,
    _merged_streamdeck_options_payload,
)


class TestCoerceStreamdeckActionData(unittest.TestCase):
    def test_none_and_empty(self):
        self.assertEqual(_coerce_streamdeck_action_data(None), {})
        self.assertEqual(_coerce_streamdeck_action_data({}), {})

    def test_dict_copy(self):
        d = {"x": 1}
        out = _coerce_streamdeck_action_data(d)
        self.assertEqual(out, d)
        out["x"] = 2
        self.assertEqual(d["x"], 1)

    def test_json_string_object(self):
        self.assertEqual(_coerce_streamdeck_action_data('{"b": 2}'), {"b": 2})

    def test_json_string_empty_object(self):
        self.assertEqual(_coerce_streamdeck_action_data("{}"), {})

    def test_invalid_string(self):
        self.assertEqual(_coerce_streamdeck_action_data("not json"), {})
        self.assertEqual(_coerce_streamdeck_action_data("[1,2]"), {})

    def test_non_dict_json(self):
        self.assertEqual(_coerce_streamdeck_action_data("42"), {})


class TestMergedStreamdeckOptionsPayload(unittest.TestCase):
    def test_default_only(self):
        cfg = {"default_data": {"a": 1}, "event": "ev"}
        self.assertEqual(_merged_streamdeck_options_payload(cfg, {}), {"a": 1})

    def test_client_overrides_default(self):
        cfg = {"default_data": {"a": 1, "b": 0}, "event": "ev"}
        self.assertEqual(
            _merged_streamdeck_options_payload(cfg, {"b": 2}),
            {"a": 1, "b": 2},
        )

    def test_string_action_data_parsed(self):
        cfg = {"default_data": {"a": 1}, "event": "ev"}
        self.assertEqual(
            _merged_streamdeck_options_payload(cfg, '{"b": 3}'),
            {"a": 1, "b": 3},
        )

    def test_non_dict_default_data_ignored(self):
        cfg = {"default_data": "oops", "event": "ev"}
        self.assertEqual(_merged_streamdeck_options_payload(cfg, {"x": 1}), {"x": 1})


class TestResolveStreamdeckOptionsAction(unittest.TestCase):
    def test_suffix_matches_socket_event(self):
        actions = {
            "action_1": {
                "name": "Show Test",
                "event": "show_test_1",
                "default_data": {"a": 1},
            }
        }
        spec, key = WebEngine._resolve_streamdeck_options_action(
            MagicMock(), actions, "test_1"
        )
        self.assertIsNotNone(spec)
        self.assertEqual(key, "action_1")
        self.assertEqual(spec.get("event"), "show_test_1")


class TestStreamdeckHttpDispatchEmits(unittest.TestCase):
    def test_merged_payload_and_named_emit(self):
        w = MagicMock()
        w.socketio = MagicMock()
        w.template_config_parser = MagicMock()
        w.template_config_parser.get_config_path.return_value = ""
        w._streamdeck_config_cache = {}
        w._load_streamdeck_template_config = (
            WebEngine._load_streamdeck_template_config.__get__(w, WebEngine)
        )
        w._emit_streamdeck_template_events = (
            WebEngine._emit_streamdeck_template_events.__get__(w, WebEngine)
        )
        w.safe_emit = w.socketio.emit
        w.template_config_parser.load_config.return_value = {
            "streamdeck_options": {
                "actions": {
                    "go": {
                        "name": "Go",
                        "event": "my_socket_event",
                        "default_data": {"a": 1},
                    }
                }
            }
        }
        w._resolve_streamdeck_options_action = (
            WebEngine._resolve_streamdeck_options_action.__get__(w, WebEngine)
        )
        w._execute_streamdeck_action = WebEngine._execute_streamdeck_action.__get__(
            w, WebEngine
        )

        compat_key, resolved = WebEngine._streamdeck_http_dispatch_emits(
            w, "T1", "go", "go", {}
        )
        self.assertEqual(compat_key, "go")
        self.assertEqual(resolved, "my_socket_event")

        emit_names = [c[0][0] for c in w.socketio.emit.call_args_list]
        self.assertIn("my_socket_event", emit_names)
        self.assertIn("streamdeck_template_action", emit_names)

        named_call = next(
            c for c in w.socketio.emit.call_args_list if c[0][0] == "my_socket_event"
        )
        self.assertEqual(named_call[0][1], {"a": 1})

        sdta_call = next(
            c
            for c in w.socketio.emit.call_args_list
            if c[0][0] == "streamdeck_template_action"
        )
        payload = sdta_call[0][1]
        self.assertEqual(payload["actionData"], {"a": 1})
        self.assertEqual(payload["eventName"], "my_socket_event")
        self.assertEqual(payload["actionName"], "go")

    def test_miskeyed_action_name_resolves_via_event_suffix(self):
        w = MagicMock()
        w.socketio = MagicMock()
        w.template_config_parser = MagicMock()
        w.template_config_parser.get_config_path.return_value = ""
        w._streamdeck_config_cache = {}
        w._load_streamdeck_template_config = (
            WebEngine._load_streamdeck_template_config.__get__(w, WebEngine)
        )
        w._emit_streamdeck_template_events = (
            WebEngine._emit_streamdeck_template_events.__get__(w, WebEngine)
        )
        w.safe_emit = w.socketio.emit
        w.template_config_parser.load_config.return_value = {
            "streamdeck_options": {
                "actions": {
                    "action_1": {
                        "name": "Show Test",
                        "event": "show_test_1",
                        "default_data": {"seconds": 5},
                    }
                }
            }
        }
        w._resolve_streamdeck_options_action = (
            WebEngine._resolve_streamdeck_options_action.__get__(w, WebEngine)
        )
        w._execute_streamdeck_action = WebEngine._execute_streamdeck_action.__get__(
            w, WebEngine
        )

        compat_key, resolved = WebEngine._streamdeck_http_dispatch_emits(
            w, "Test", "test_1", "test_1", {}
        )
        self.assertEqual(compat_key, "action_1")
        self.assertEqual(resolved, "show_test_1")
        sdta_call = next(
            c
            for c in w.socketio.emit.call_args_list
            if c[0][0] == "streamdeck_template_action"
        )
        self.assertEqual(sdta_call[0][1]["actionName"], "action_1")
        self.assertEqual(sdta_call[0][1]["eventName"], "show_test_1")
        self.assertEqual(sdta_call[0][1]["actionData"], {"seconds": 5})


if __name__ == "__main__":
    unittest.main()
