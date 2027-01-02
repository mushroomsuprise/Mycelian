// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// spore_data_runtime.js: rules that follow the stream, OBS, the channel's numbers and the user's
// variables, "Every few minutes", and the pictures an alert brings.

import test from "node:test";
import assert from "node:assert/strict";
import { setupRuntime } from "./helpers/spore_runtime.mjs";

const MIN = 60000;

function rig(html, feeds, opts = {}) {
    const s = setupRuntime(Object.assign({ html }, opts));
    s.win.__sporeAlertSystem = "instant";
    s.win.__sporeFeeds = feeds.map((f, i) => Object.assign({ id: "f" + i, v: 2, enabled: true, filters: {}, value: {}, timing: {} }, f));
    s.I.sporeInitFeeds();
    s.$ = (id) => s.doc.getElementById(id);
    s.sent = (name) => s.socket.emitted.filter((e) => e[0] === name).map((e) => ({ args: JSON.parse(JSON.stringify(e.slice(1))) }));
    s.state = (data) => s.socket._recv("stream_state", data);
    return s;
}

const live = (source, source_id) => ({ kind: "value", events: [], refresh_ms: 0, refresh_on: [], value: { kind: "data_source", source, source_id } });
const showWhile = [{ target: "show", when: "{value}" }, { target: "hide", when: "not {value}" }];
const hidden = (el) => el.getAttribute("data-spore-hidden") === "true";
const HIDDEN = '<div id="b" data-spore-hidden="true" style="display:none">x</div>';

test("show only while live: right after a reload, and when the stream starts and ends", () => {
    const s = rig(HIDDEN, [{ elementId: "b", source: live("channel.is_live"), actions: showWhile }]);
    assert.deepEqual(s.sent("stream_state_request").map((e) => e.args[0]), [{ inputs: [] }]);
    assert.ok(hidden(s.$("b")), "not known yet: stays hidden");
    s.state({ live: true, platforms: ["twitch"], started_at: 1, now: 100, obs: {} });
    assert.ok(!hidden(s.$("b")));
    s.state({ live: false, platforms: [], started_at: 0, obs: {} });
    s.clock.tick(3000);
    assert.ok(hidden(s.$("b")));
    s.socket._recv("connect");
    assert.equal(s.sent("stream_state_request").length, 2, "asked again after a reconnect");
});

test("one platform, one scene, a recording and a mute", () => {
    const html = ["p", "s", "r", "m"].map((id) => `<div id="${id}">-</div>`).join("");
    const text = [{ target: "set_text", text: "{value}" }];
    const s = rig(html, [
        { elementId: "p", source: live("channel.is_live", "kick"), actions: text },
        { elementId: "s", source: live("obs.in_scene", "Break"), actions: text },
        { elementId: "r", source: live("obs.recording"), actions: text },
        { elementId: "m", source: live("obs.muted", "Mic"), actions: text },
    ]);
    assert.deepEqual(s.sent("stream_state_request").at(-1).args[0], { inputs: ["Mic"] });
    s.state({ live: true, platforms: ["twitch"], started_at: 1, now: 2, obs: { scene: "Game", recording: true, muted: {} } });
    const all = () => ["p", "s", "r", "m"].map((id) => s.$(id).textContent);
    assert.deepEqual(all(), ["false", "false", "true", "-"], "an unknown audio source changes nothing");
    s.state({ live: true, platforms: ["twitch", "kick"], started_at: 1, now: 2, obs: { scene: "Break", recording: false, muted: { Mic: true } } });
    assert.deepEqual(all(), ["true", "true", "false", "true"]);
    s.state({ obs: { scene: "Game" } });
    assert.deepEqual(all(), ["true", "false", "false", "true"], "a preview button changes only what it names");
});

test("the channel's numbers: one request for all rules, added up or from one platform", () => {
    const html = ["a", "b", "c", "d", "e"].map((id) => `<div id="${id}">own</div>`).join("");
    const text = [{ target: "set_text", text: "{value|number}" }];
    const s = rig(html, [
        { elementId: "a", source: live("channel.followers"), actions: text },
        { elementId: "b", source: live("channel.followers", "youtube"), actions: text },
        { elementId: "c", source: live("channel.title"), actions: [{ target: "set_text" }] },
        { elementId: "d", source: live("channel.subs"), actions: text },
        { elementId: "e", source: live("channel.chat_messages"), actions: text },
    ]);
    const asks = () => s.sent("channel_numbers_request");
    assert.deepEqual(asks().map((e) => e.args[0].names.slice().sort()), [["chat_messages", "followers", "subs", "title"]]);
    s.socket._recv("channel_numbers", { platforms: { twitch: { followers: 1200, title: "" }, youtube: { followers: 34 }, kick: { title: "Hi" } }, chat_messages: null });
    assert.deepEqual(["a", "b", "c", "d", "e"].map((id) => s.$(id).textContent), ["1,234", "34", "Hi", "own", "own"]);
    s.socket._recv("channel_numbers", { platforms: { twitch: { followers: 1201 } }, chat_messages: 5 });
    assert.deepEqual(["a", "b", "e"].map((id) => s.$(id).textContent), ["1,201", "34", "5"], "a number that went away stays on screen");
    s.clock.tick(125000);
    assert.equal(asks().length, 3, "asked once a minute so the app keeps reading them");
});

test("adding runs when the total changes, not because the overlay loaded", () => {
    const s = rig('<div class="spore-list" id="l"><div class="spore-list-rows"></div></div>',
        [{ elementId: "l", source: live("channel.followers"), actions: [{ target: "list_add", text: "{value}" }] }]);
    const rows = () => s.$("l").querySelectorAll(".spore-list-row").length;
    for (const n of [10, 10]) { s.socket._recv("channel_numbers", { platforms: { twitch: { followers: n } } }); }
    assert.equal(rows(), 0);
    s.socket._recv("channel_numbers", { platforms: { twitch: { followers: 11 } } });
    assert.equal(rows(), 1);
});

test("variables: asked by name, shown at once when they change, gone when deleted", () => {
    const s = rig('<div id="v">own</div>', [{ elementId: "v", source: live("variable", "deaths"), actions: [{ target: "set_text", text: "Deaths: {value|default:0}" }] }]);
    assert.deepEqual(s.sent("overlay_variables_request").map((e) => e.args[0]), [{ names: ["deaths"] }]);
    assert.equal(s.$("v").textContent, "own");
    s.socket._recv("overlay_variables", { values: { deaths: 3 } });
    assert.equal(s.$("v").textContent, "Deaths: 3");
    s.socket._recv("overlay_variable", { name: "other", value: 9 });
    s.socket._recv("overlay_variable", { name: "deaths", value: 4 });
    assert.equal(s.$("v").textContent, "Deaths: 4");
    s.socket._recv("overlay_variable", { name: "deaths", value: null });
    assert.equal(s.$("v").textContent, "Deaths: 0");
});

test("uptime runs by itself, on this computer's clock", () => {
    const s = rig('<div id="u">-</div>', [{ elementId: "u", source: live("channel.uptime"), actions: [{ target: "set_text", text: "{value|duration}" }] }]);
    s.state({ live: true, platforms: ["twitch"], started_at: 5000, now: 5000 + 3725, obs: {} });
    assert.equal(s.$("u").textContent, "1:02:05");
    s.clock.tick(2000);
    assert.equal(s.$("u").textContent, "1:02:07");
    s.state({ live: false, platforms: [], started_at: 0, obs: {} });
    assert.equal(s.$("u").textContent, "0:00");
});

test("a page that shows none of this asks for nothing", () => {
    const s = rig('<div id="t">x</div>', [{ elementId: "t", source: { kind: "event", events: ["instant_alert"] }, actions: [{ target: "set_text" }] }]);
    for (const name of ["stream_state_request", "channel_numbers_request", "overlay_variables_request"]) { assert.equal(s.sent(name).length, 0); }
});

/* ------------------------------------------------------------------ every few minutes */

const timer = (t) => ({ elementId: "t", source: { kind: "event", events: ["timer_tick"], timer: t }, actions: [{ target: "set_text", text: "{count} {live}" }] });

test("every few minutes: from when the overlay opened", () => {
    const s = rig('<div id="t">-</div>', [timer({ minutes: 2, spread: 0, only_live: false })]);
    s.clock.tick(2 * MIN - 1000);
    assert.equal(s.$("t").textContent, "-");
    s.clock.tick(1000);
    assert.equal(s.$("t").textContent, "1 false");
    s.clock.tick(4 * MIN);
    assert.equal(s.$("t").textContent, "3 false");
    s.socket._recv("timer_tick", { count: 9, live: true });
    assert.equal(s.$("t").textContent, "9 true", "the preview's button");
});

test("only while live: counted from the start of the stream, quiet while offline", () => {
    const s = rig('<div id="t">-</div>', [timer({ minutes: 10, spread: 0, only_live: true })]);
    s.clock.tick(30 * MIN);
    assert.equal(s.$("t").textContent, "-");
    s.state({ live: true, platforms: ["twitch"], started_at: 1000, now: 1000 + 14 * 60, obs: {} });
    s.clock.tick(5 * MIN);
    assert.equal(s.$("t").textContent, "-");
    s.clock.tick(1 * MIN);
    assert.equal(s.$("t").textContent, "2 true", "20 minutes into the stream, also after a reload");
    s.state({ live: true, platforms: ["twitch", "kick"], started_at: 1000, now: 1000 + 20 * 60 + 0.4, obs: {} });
    s.clock.tick(10 * MIN);
    assert.equal(s.$("t").textContent, "3 true", "another platform changes nothing");
    s.state({ live: false, platforms: [], started_at: 0, obs: {} });
    s.clock.tick(40 * MIN);
    assert.equal(s.$("t").textContent, "3 true");
});

test("a random spread keeps the pace and never runs twice for one turn", () => {
    for (const r of [0, 0.5, 0.999]) {
        const s = rig('<div id="t">-</div>', [timer({ minutes: 10, spread: 4, only_live: false })], { random: r });
        s.clock.tick(95 * MIN);
        const count = Number(s.$("t").textContent.split(" ")[0]);
        assert.ok(count === 9, `${r}: ${count}`);
    }
});

/* ------------------------------------------------------------------ pictures */

const AV = (n) => `https://cdn.example/${n}.png`;
const picture = (extra = {}) => Object.assign({ elementId: "i", source: { kind: "event", events: ["instant_alert"] },
    value: { text: "{images.avatar}" }, actions: [{ target: "set_src" }] }, extra);

test("the viewer's picture; without one the block's own, never the last viewer's", () => {
    const s = rig('<img id="i" src="own.png">', [picture()]);
    const src = () => s.$("i").getAttribute("src");
    s.socket._recv("instant_alert", { alert_type: "follow", username: "Ann", alert_id: "a1", images: { avatar: AV("ann") } });
    assert.equal(src(), AV("ann"));
    s.socket._recv("instant_alert", { alert_type: "follow", username: "Bob", alert_id: "b1" });
    assert.equal(src(), "own.png");
    s.socket._recv("alert_images", { alert_id: "a1", images: { avatar: AV("late-ann") } });
    assert.equal(src(), "own.png", "Ann's alert is over");
    s.socket._recv("alert_images", { alert_id: "b1", images: { avatar: AV("bob") } });
    assert.equal(src(), AV("bob"));
});

test("pictures: the rule's fallback, a broken link, and one that overtakes its alert", () => {
    const s = rig('<img id="i" src="own.png">', [picture({ value: { text: "{images.avatar}", fallback: "other.png" } })]);
    const img = s.$("i"), src = () => img.getAttribute("src");
    s.socket._recv("instant_alert", { alert_type: "follow", username: "Ann", alert_id: "a1" });
    assert.equal(src(), "other.png");
    s.socket._recv("alert_images", { alert_id: "c1", images: { avatar: AV("cleo") } });
    assert.equal(src(), "other.png");
    s.socket._recv("instant_alert", { alert_type: "follow", username: "Cleo", alert_id: "c1" });
    assert.equal(src(), AV("cleo"));
    img.dispatchEvent(new s.win.Event("error"));
    assert.equal(src(), "other.png");
    img.dispatchEvent(new s.win.Event("error"));
    assert.equal(src(), "own.png");
    img.dispatchEvent(new s.win.Event("error"));
    assert.equal(src(), "own.png");
});

test("other pictures work as before: an empty one changes nothing, and nobody listens for late ones", () => {
    const s = rig('<img id="i" src="own.png">', [picture({ value: { text: "{message}" } })]);
    s.socket._recv("instant_alert", { alert_type: "sub", username: "Ann", message: "x.png", alert_id: "a" });
    s.socket._recv("instant_alert", { alert_type: "sub", username: "Ann", message: "", alert_id: "b" });
    assert.equal(s.$("i").getAttribute("src"), "x.png");
    assert.equal((s.socket.handlers || {}).alert_images, undefined);
});
