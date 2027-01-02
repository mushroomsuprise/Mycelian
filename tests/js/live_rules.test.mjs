// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// Spore Studio live_rules.js in the rule window: live values that update themselves (channel
// numbers, OBS, variables), stream and OBS events with "Only for this scene", "Every few minutes",
// and the line that says what is missing.

import test from "node:test";
import assert from "node:assert/strict";
import { plain, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel, control, setValue } from "./helpers/editor_env.mjs";

const OFFERS = { followers: ["twitch", "youtube"], subs: ["twitch", "kick"], sub_points: ["twitch"], viewers: ["twitch", "youtube", "kick"],
    title: ["twitch", "kick"], category: ["twitch", "kick"], chat_messages: [] };
const INFO = {
    accounts: ["twitch"], offers: OFFERS, variables: [{ name: "deaths", value: "12" }],
    obs: { enabled: true, connected: true, scenes: ["Starting soon", "Gameplay"], inputs: ["Mic/Aux"] },
};
const NOTHING = { accounts: [], offers: OFFERS, variables: [], obs: { enabled: false, connected: false, scenes: [], inputs: [] } };

async function boot(info = INFO) {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz") }, routes: [["/api/spore-studio/live-info", () => info]] });
    s.L = s.win.SporeLiveRules;
    return s;
}
const dlg = (s) => s.doc.querySelector(".ss-fd");
const fd = (s, name) => dlg(s).querySelector('[data-fd="' + name + '"]');
const main = (s) => dlg(s).querySelector(".ss-fd__main");
const missing = (s) => { const m = fd(s, "missing"); return m && !m.hidden ? m.textContent : ""; };
const card = (s, name) => main(s).querySelector('.ss-fd__card[data-event="' + name + '"]');
async function tick(s, ms = 0) { s.clock.tick(ms); await settle(6); }
async function open(s, feed, type = "text") {
    const el = await s.add(type);
    el.data_feed = [s.E.normalizeFeed(Object.assign({ id: "f1", actions: [{ target: "show" }] }, feed))];
    s.E.openFeedDialog(el, "f1");
    main(s).dispatchEvent(new s.win.Event("noop"));
    await tick(s, 1);
    return el;
}
const value = (source, more = {}) => ({ source: { kind: "value", value: Object.assign({ kind: "data_source", source }, more) } });
const events = (...names) => ({ source: { kind: "event", events: names } });
const toSource = async (s) => { const b = dlg(s).querySelector('.ss-fd__step[data-step="source"]'); if (b) { b.click(); await tick(s, 1); } };

test("words: which platform, scene, variable, and how often", async () => {
    const { L } = await boot();
    assert.equal(L.owns("channel.followers") && L.owns("obs.in_scene") && L.owns("variable"), true);
    assert.equal(L.owns("variables") || L.owns("counter.a") || L.owns("alert.username") || L.owns(null), false);
    assert.equal(L.words({ source: "channel.viewers", source_id: "youtube" }), "YouTube");
    assert.equal(L.words({ source: "obs.in_scene", source_id: "Gameplay" }), "Gameplay");
    assert.equal(L.timerWords({ minutes: 1 }), "Every minute");
    assert.equal(L.timerWords({ minutes: 15, spread: 2.5, only_live: true }), "Every 15 minutes, give or take 2.5, while you are live");
    assert.match(L.problem({ source: "obs.in_scene" }).text, /No OBS scene is picked/);
    assert.match(L.problem({ source: "variable", source_id: "  " }).text, /No variable is picked/);
    assert.equal(L.problem({ source: "channel.followers" }), null);
});

test("a timer rule gets its settings filled in and kept within limits", async () => {
    const { E } = await boot();
    const t = (timer) => plain(E.normalizeFeed({ source: { kind: "event", events: ["timer_tick"], timer } }).source.timer);
    assert.deepEqual(t(undefined), { minutes: 15, spread: 0, only_live: false });
    assert.deepEqual(t({ minutes: 9999, spread: -2, only_live: 1 }), { minutes: 1440, spread: 0, only_live: true });
    assert.deepEqual(t({ minutes: 0.01, spread: 9 }), { minutes: 0.1, spread: 0.05, only_live: false });
    assert.equal("timer" in E.normalizeFeed(events("next_alert")).source, false, "other rules keep their shape");
});

test("the timer's rows change the rule; the summary says how often", async () => {
    const s = await boot();
    await open(s, events("timer_tick"));
    await toSource(s);
    setValue(s.win, fd(s, "timer-minutes"), "20");
    await tick(s, 1);
    setValue(s.win, fd(s, "timer-spread"), "50");
    await tick(s, 1);
    assert.equal(fd(s, "timer-spread").value, "10", "at most half the time");
    setValue(s.win, fd(s, "timer-live"), true, ["change"]);
    await tick(s, 1);
    assert.match(dlg(s).textContent, /Every 20 minutes, give or take 10, while you are live/);
    assert.equal(missing(s), "");
});

test("Only for this scene is one ordinary check; clearing it takes the check away", async () => {
    const s = await boot();
    await open(s, events("obs_scene_changed"));
    await toSource(s);
    const pick = () => control(main(s), "Only for this scene");
    assert.deepEqual(pick().parentNode.querySelectorAll("datalist option").map((o) => o.value), ["Starting soon", "Gameplay"]);
    setValue(s.win, pick(), "Gameplay");
    await tick(s, 1);
    assert.match(dlg(s).textContent, /OBS scene changes: Gameplay/);
    dlg(s).querySelector('.ss-fd__step[data-step="filter"]').click();
    await tick(s, 1);
    assert.match(main(s).textContent, /Scene/);
    await toSource(s);
    assert.equal(pick().value, "Gameplay");
    setValue(s.win, pick(), "");
    await tick(s, 1);
    assert.doesNotMatch(dlg(s).textContent, /OBS scene changes: Gameplay/);
});

test("a scene check next to other events says they no longer run", async () => {
    const s = await boot();
    await open(s, Object.assign(events("obs_scene_changed", "stream_started"), { filters: { rules: [{ field: "scene", op: "eq", value: "Gameplay" }] } }));
    await toSource(s);
    assert.match(main(s).textContent, /The other events have no scene/);
});

test("nothing connected: the window says what is missing, and the line goes once it is there", async () => {
    let info = NOTHING;
    const s = await boot();
    s.fetch.on("/api/spore-studio/live-info", () => info);
    await open(s, events("obs_scene_changed", "stream_started"));
    await toSource(s);
    assert.match(missing(s), /No Twitch, YouTube or Kick account is connected/);
    assert.match(missing(s), /OBS isn't set up in Mycelian yet/);
    assert.equal(fd(s, "missing").getAttribute("role"), "status");
    info = INFO;
    await tick(s, 11000);
    await tick(s, 1);
    assert.equal(missing(s), "");
});

test("a failed question claims nothing", async () => {
    const s = await boot();
    s.fetch.on("/api/spore-studio/live-info", () => ({ status: 500, body: {} }));
    await open(s, events("stream_started"));
    await toSource(s);
    assert.equal(missing(s), "");
    assert.equal(s.L.info(), null);
});

test("what is missing for each live value", async () => {
    const s = await boot();
    await s.L.ask();
    const m = (source, id) => s.L.missingForValue({ source, source_id: id });
    assert.equal(m("channel.followers"), "");
    assert.match(m("channel.viewers", "kick"), /^Kick isn't connected/);
    assert.equal(m("obs.in_scene", "Gameplay"), "");
    assert.match(m("obs.in_scene", "Gone"), /no scene called “Gone”/);
    assert.match(m("obs.muted", "Desk"), /no audio source called “Desk”/);
    assert.equal(m("variable", "Deaths"), "", "names don't care about capitals");
    assert.match(m("variable", "wins"), /no variable called “wins” yet/);
});

test("only a platform that isn't connected offers the number", async () => {
    const s = await boot(Object.assign({}, INFO, { accounts: ["kick"] }));
    await s.L.ask();
    assert.match(s.L.missingForValue({ source: "channel.followers" }), /^Only Twitch or YouTube can tell this/);
    assert.match(s.L.missingForValue({ source: "channel.sub_points" }), /^Only Twitch can tell this/);
    assert.equal(s.L.missingForValue({ source: "channel.subs" }), "");
});

test("picking a live value that updates itself drops the re-reads and hides their rows", async () => {
    const s = await boot();
    const el = await s.add("data_display");
    s.E.openFeedDialog(el, null);
    dlg(s).querySelector('.ss-fd__tab[data-tab="value"]').click();
    await tick(s, 1);
    setValue(s.win, control(main(s), "Live value"), "channel.followers", ["change"]);
    await tick(s, 1);
    assert.ok(fd(s, "updates-itself"));
    assert.equal(control(main(s), "Re-read every"), null);
    assert.deepEqual(fd(s, "live-from").options.map((o) => o.textContent), ["All my accounts together", "Twitch", "YouTube"]);
    setValue(s.win, fd(s, "live-from"), "youtube", ["change"]);
    await tick(s, 1);
    assert.match(dlg(s).textContent, /Followers: YouTube/);
    assert.match(missing(s), /YouTube isn't connected/);
    setValue(s.win, control(main(s), "Live value"), "stats", ["change"]);
    await tick(s, 1);
    assert.ok(control(main(s), "Re-read every"), "another live value has its re-reads back");
});

test("a variable: {global.name} can be pasted; its value is the sample", async () => {
    const s = await boot();
    const el = await open(s, value("variable"), "data_display");
    await toSource(s);
    setValue(s.win, control(main(s), "Variable"), "{global.deaths}");
    await tick(s, 1);
    assert.equal(control(main(s), "Variable").value, "deaths");
    assert.match(dlg(s).textContent, /My variable: deaths/);
    assert.equal(s.L.sample({ source: "variable", source_id: "deaths" }), "12");
    assert.ok(el);
});

test("samples: yes for states, a real scene name, pictures an overlay can load", async () => {
    const s = await boot();
    await s.L.ask();
    const of = (source, more) => s.E.feedSamplePayload(s.E.normalizeFeed(Object.assign({ actions: [] }, value(source, more))), { id: "a", type: "text" }).value;
    assert.equal(of("channel.is_live"), true);
    assert.equal(of("obs.scene"), "Starting soon");
    assert.equal(of("channel.followers"), 842);
    assert.equal(of("channel.category"), "Just Chatting");
    const alert = s.E.feedSamplePayload(s.E.normalizeFeed({ source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["follow"] }, actions: [] }), { id: "a", type: "image" });
    assert.match(alert.images.avatar, /^\/assets\/default_assets\//);
});
