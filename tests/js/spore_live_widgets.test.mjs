// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// templates/_boilerplates/spore_data_runtime.js: how the live widgets behave around reloads,
// cleared texts, small boxes, hidden games, and text that holds formatting tags.

import test from "node:test";
import assert from "node:assert/strict";
import { loadScript, plain } from "./helpers/env.mjs";
import { setupRuntime as setup } from "./helpers/spore_runtime.mjs";

const rule = (elementId, events, target, extra = {}) => Object.assign({
    v: 2, id: "f_" + elementId, elementId, enabled: true, filters: {},
    source: { kind: "event", events }, value: {}, actions: [{ target, options: {}, amount: "result" }],
}, extra);
const withRules = (html, feeds) => setup({ html, before: (win) => { win.__sporeFeeds = feeds; } });
const sent = (s, name) => s.socket.emitted.filter((e) => e[0] === name);
/* The fake page has no layout: give a node a height (and place) of its own. */
const box = (node, over) => { Object.keys(over).forEach((k) => Object.defineProperty(node, k, { configurable: true, get: () => (typeof over[k] === "function" ? over[k]() : over[k]) })); };

/* ------------------------------------------------------------------ giveaway wheel */

const WHEEL = '<div id="w" data-spore-type="wheel" data-spore-wheel-segments="[]"><div class="spore-wheel-rotor"></div>' +
    '<div class="spore-wheel-pointer"></div><div class="spore-wheel-label"></div></div>';
const slices = (el) => JSON.parse(el.getAttribute("data-spore-wheel-segments")).map((x) => x.label);

test("giveaway wheel: winners who left the pool get a slice, so the wheel can land on them", () => {
    const s = setup({ html: WHEEL });
    const el = s.doc.getElementById("w");
    const spins = [];
    s.win.sporeWheelSpin = (id, p) => spins.push(p.label);
    const spin = s.I.sporeFeedTargets.wheel_spin;
    const opt = { segments_field: "pool_entries", land_field: "winners" };
    spin({}, el, {}, { winners: ["Cleo"], pool_entries: ["Anna", "Bert"] }, opt);
    assert.deepEqual(slices(el).sort(), ["Anna", "Bert", "Cleo"]);
    spin({}, el, {}, { winners: ["Solo"], pool_entries: [] }, opt);
    assert.deepEqual(slices(el), ["Solo"], "the last one in the pool");
    spin({}, el, {}, { winners: ["Anna"], pool_entries: ["Anna", "Bert"] }, opt);
    assert.deepEqual(slices(el), ["Anna", "Bert"], "nobody twice");
    spin({}, el, {}, { winners: ["Zoe"] }, { land_field: "winners" });
    assert.deepEqual(slices(el), ["Anna", "Bert"], "own slices stay as they are");
});

/* ------------------------------------------------------------------ cleared texts */

test("a cleared text hides its line; only a missing setting falls back", () => {
    const s = setup({ html: '<div id="a" data-t=""></div><div id="b"></div><div id="c" data-t="x"></div>' });
    const read = (id) => s.I.sporeTextAttr(s.doc.getElementById(id), "data-t", "Queue");
    assert.deepEqual([read("a"), read("b"), read("c"), s.I.sporeTextAttr(null, "data-t", "Q")], ["", "Queue", "x", "Q"]);
});

test("viewer queue, song requests and Q&A leave out what was cleared", () => {
    const s = setup({ html:
        '<div id="vq" data-spore-type="viewer_queue" data-spore-vq-title="" data-spore-vq-closed="" data-spore-vq-empty=""><span class="spore-vq-title"></span>' +
        '<span class="spore-vq-count"></span><div class="spore-vq-playing"></div><div class="spore-vq-list"></div><div class="spore-vq-foot"></div></div>' +
        '<div id="sq" data-spore-type="song_queue" data-spore-sq-title="" data-spore-sq-by-format=""><div class="spore-sq-title"></div>' +
        '<div class="spore-sq-now"></div><div class="spore-sq-by"></div><div class="spore-sq-list"></div></div>' +
        '<div id="qa" data-spore-type="qa_card" data-spore-qa-name-format=""><div class="spore-qa-name"></div><div class="spore-qa-text"></div><div class="spore-qa-count"></div></div>' });
    const el = (id) => s.doc.getElementById(id);
    s.I.sporeViewerQueuePaint(el("vq"), { open: false, playing: [], waiting: [] });
    s.I.sporeSongQueuePaint(el("sq"), { playing: true, title: "T", artist: "A", username: "Ann", upcoming: [] });
    s.I.sporeQaPaint(el("qa"), { showing: true, question: "Why?", username: "Ann", queued: 0 });
    assert.equal(el("vq").querySelector(".spore-vq-title").textContent, "");
    assert.equal(el("vq").querySelector(".spore-vq-foot").textContent, "");
    assert.equal(el("sq").querySelector(".spore-sq-title").textContent, "");
    assert.equal(el("sq").querySelector(".spore-sq-by").textContent, "");
    assert.equal(el("qa").querySelector(".spore-qa-name").textContent, "");
});

/* ------------------------------------------------------------------ now playing */

test("now playing: nothing playing is one line without a picture; a song without a cover drops the old one", () => {
    const s = setup({ html: '<div id="np"><img class="spore-np-art"><div class="spore-np-title"></div><div class="spore-np-artist"></div>' +
        '<div class="spore-np-bar"><div class="spore-np-fill"></div></div></div>' });
    const el = s.doc.getElementById("np");
    const q = (c) => el.querySelector(".spore-np-" + c);
    s.I.sporePaintNowPlaying(el, { track_name: "Song", artist_name: "Band", album_image_url: "a.jpg", progress_percentage: 40 });
    assert.equal(q("art").getAttribute("src") || q("art").src, "a.jpg");
    s.I.sporePaintNowPlaying(el, { track_name: "Other", artist_name: "Band", album_image_url: "" });
    assert.equal(q("art").style.display, "none");
    assert.equal(q("art").getAttribute("src"), null);
    s.I.sporePaintNowPlaying(el, { track_name: "Nothing playing", artist_name: "Nothing playing", album_image_url: "a.jpg", progress_percentage: 40 });
    assert.deepEqual([q("title").textContent, q("artist").textContent, q("art").style.display, q("fill").style.width], ["Nothing playing", "", "none", "0%"]);
});

/* ------------------------------------------------------------------ hype train */

const TRAIN = '<div id="t" data-spore-type="train_meter" class="is-idle"><div class="spore-train-title"></div><div class="spore-train-level"></div>' +
    '<div class="spore-train-count"></div><div class="spore-train-time"></div><div class="spore-train-bar"><div class="spore-train-fill"></div></div>' +
    '<div class="spore-train-timer"><div class="spore-train-timer-fill"></div></div></div>';
const width = (s, sel) => parseFloat(s.doc.querySelector(sel).style.width);

test("hype train meter asks for the running train after a reload, and shows it without announcing a new one", () => {
    const s = withRules(TRAIN, [rule("t", ["hype_train_active"], "train_hype")]);
    const outs = [];
    s.win.sporeEmitOutput = (name) => outs.push(name);
    const el = s.doc.getElementById("t");
    s.I.sporeBindTrains([el]);
    s.clock.tick(1000);
    assert.ok(sent(s, "hype_train_request_state").length >= 1);
    s.socket._recv("hype_train_sync", { active: true, level: 3, progress: 50, goal: 100, seconds_left: 60, window_seconds: 240 });
    assert.equal(el.classList.contains("is-idle"), false);
    assert.equal(width(s, ".spore-train-fill"), 50);
    assert.ok(Math.abs(width(s, ".spore-train-timer-fill") - 25) < 1);
    assert.deepEqual(outs, []);
    s.socket._recv("hype_train_sync", { active: false, ended: false });
    assert.equal(s.I.sporeTrainState(el).active, true, "nobody knows: keep counting down");
    s.socket._recv("hype_train_sync", { active: false, ended: true });
    assert.equal(s.I.sporeTrainState(el).active, false);
});

test("hype train meter: a rule's checks count for the restored train, and other trains don't ask", () => {
    const only = rule("t", ["hype_train_active"], "train_hype", { filters: { rules: [{ field: "level", op: "gte", value: "4" }], match: "all" } });
    const s = withRules(TRAIN, [only]);
    const el = s.doc.getElementById("t");
    s.I.sporeBindTrains([el]);
    s.socket._recv("hype_train_sync", { active: true, level: 2, seconds_left: 60 });
    assert.equal(s.I.sporeTrainState(el).active, false);
    s.socket._recv("hype_train_sync", { active: true, level: 4, seconds_left: 60 });
    assert.equal(s.I.sporeTrainState(el).active, true);
    const combo = withRules(TRAIN, [rule("t", ["instant_alert"], "train_add")]);
    combo.I.sporeBindTrains([combo.doc.getElementById("t")]);
    combo.clock.tick(1000);
    assert.equal(sent(combo, "hype_train_request_state").length, 0);
});

test("hype train meter: the time bar starts over only when the end time moves; idle is empty", () => {
    const s = setup({ html: TRAIN });
    const el = s.doc.getElementById("t");
    s.I.sporeTrainPaint(el);
    assert.equal(width(s, ".spore-train-fill"), 0, "no train yet: not full");
    const end = new Date(s.win.Date.now() + 300000).toISOString();
    s.I.sporeTrainHype(el, { active: true, level: 1, progress: 1, goal: 10, expires_at: end });
    s.clock.tick(150000);
    s.I.sporeTrainHype(el, { active: true, level: 1, progress: 2, goal: 10, expires_at: end });
    assert.ok(Math.abs(width(s, ".spore-train-timer-fill") - 50) < 1);
    s.I.sporeTrainHype(el, { active: true, level: 2, progress: 0, goal: 10, expires_at: new Date(s.win.Date.now() + 300000).toISOString() });
    assert.ok(width(s, ".spore-train-timer-fill") > 99);
});

/* ------------------------------------------------------------------ timer bars after a reload */

test("ad countdown: the bar knows the whole break, not the next ad's length", () => {
    const s = setup({ html: '<div id="ad" class="is-idle"><div class="spore-ad-text"></div><div class="spore-ad-bar"><i></i></div></div>' });
    const now = s.win.Date.now() / 1000;
    s.I.sporeAdPaint(s.doc.getElementById("ad"), { state: "break", server_now: now, break_ends_at: now + 15, break_seconds: 60, ad_seconds: 90 });
    assert.equal(Math.round(width(s, ".spore-ad-bar i")), 25);
});

test("mini-games: the bar counts from the start of the phase, and names the team command", () => {
    const s = setup({ html: '<div id="b" class="is-hidden" data-spore-type="bar_race"><span class="spore-mg-title"></span><span class="spore-mg-sub"></span><span class="spore-mg-left"></span>' +
        '<div class="spore-mg-timer"><i></i></div><div class="spore-bars"></div><div class="spore-mg-foot"></div></div>' });
    const now = s.win.Date.now() / 1000;
    const state = { kind: "bar_race", phase: "running", server_now: now, ends_at: now + 45, phase_started_at: now - 135,
        bar: { mode: "teams", command: "!crew", bars: [{ name: "Red", value: 1, members: 0 }] } };
    s.I.sporeBarRacePaint(s.doc.getElementById("b"), state);
    assert.equal(Math.round(width(s, ".spore-mg-timer i")), 25);
    assert.match(s.doc.getElementById("b").textContent, /Pick a team with !crew/);
});

test("mini-games: text shrinks until the card holds it, and grows back", () => {
    const s = setup({ html: '<div id="b"><div class="spore-mg-foot"></div></div>' });
    const el = s.doc.getElementById("b");
    const size = () => Number(el.style.getPropertyValue("--spore-mg-fit"));
    let natural = 400;
    box(el, { clientHeight: 260 });
    box(el.querySelector(".spore-mg-foot"), { offsetHeight: 20, offsetTop: () => natural * size() });
    s.I.sporeMgFit(el);
    assert.equal(size(), 0.6);
    natural = 100;
    s.I.sporeMgFit(el);
    assert.equal(size(), 1);
    natural = 9000;
    s.I.sporeMgFit(el);
    assert.equal(size(), 0.4, "small, but still readable");
});

/* ------------------------------------------------------------------ polls and predictions */

test("poll: winner only shows every option when nobody voted", () => {
    const s = setup({ html: '<div id="p" data-spore-type="poll" data-spore-poll-winner-mode="winner_only"><div class="spore-poll-options"></div></div>' });
    const el = s.doc.getElementById("p");
    box(el, { clientHeight: 400 });
    const names = () => el.querySelectorAll(".spore-poll-name").map((n) => n.textContent);
    const opts = (won) => [{ id: "1", name: "A", votes: won ? 2 : 0, winner: won }, { id: "2", name: "B", votes: 0, winner: false }];
    s.I.sporePaintPoll(el, { template: "poll", status: "ended", options: opts(false) });
    assert.deepEqual(names(), ["A", "B"]);
    s.I.sporePaintPoll(el, { template: "poll", status: "ended", options: opts(true) });
    assert.deepEqual(names(), ["A"]);
});

const PRED = (attrs = "") => '<div id="pr" data-spore-type="prediction" ' + attrs + '><div class="spore-pred-head"><div class="spore-pred-title"></div><div class="spore-pred-chip"></div></div>' +
    '<div class="spore-pred-timer"><div class="spore-pred-timer-track"><div class="spore-pred-timer-fill"></div></div></div><div class="spore-pred-outcomes"></div>' +
    '<div class="spore-pred-foot"><span class="spore-pred-foot-text"></span><span class="spore-pred-total"></span></div></div>';
const ten = (won) => Array.from({ length: 10 }, (_, i) => ({ id: "o" + i, name: "Outcome " + i, points: 1, users: 1, percent: 10, winner: i === won }));

test("prediction: outcomes that don't fit take turns; the result starts with the winner", () => {
    const s = setup({ html: PRED() });
    const el = s.doc.getElementById("pr");
    const now = s.win.Date.now() / 1000;
    box(el, { clientHeight: 300 });
    const proto = Object.getPrototypeOf(el);
    const real = Object.getOwnPropertyDescriptor(proto, "offsetHeight") || Object.getOwnPropertyDescriptor(Object.getPrototypeOf(proto), "offsetHeight");
    box(proto, { offsetHeight: function () { return 60; } });
    try {
        const shown = () => el.querySelectorAll(".spore-pred-outcome").filter((r) => !r.hidden)
            .sort((a, b) => Number(a.style.order) - Number(b.style.order)).map((r) => r.querySelector(".spore-pred-name").textContent);
        const state = { prediction_id: "p", status: "active", outcomes: ten(), started_at: now - 90, locks_at: now + 30, server_now: now };
        s.I.sporePaintPrediction(el, state);
        const first = shown();
        assert.ok(first.length >= 1 && first.length < 10 && first[0] === "Outcome 0");
        assert.equal(Math.round(width(s, ".spore-pred-timer-fill")), 25, "counts from the start, also after a reload");
        s.clock.tick(6100);
        assert.equal(shown()[0], "Outcome " + first.length);
        s.I.sporePaintPrediction(el, Object.assign({}, state, { outcomes: ten() }));
        assert.equal(shown()[0], "Outcome " + first.length, "new votes don't turn the page back");
        s.I.sporePaintPrediction(el, { prediction_id: "p", status: "resolved", outcomes: ten(8), winning_outcome_id: "o8", ended_at: now, server_now: now });
        assert.equal(shown()[0], "Outcome 8");
        s.clock.tick(20000);
        assert.equal(shown()[0], "Outcome 8");
    } finally {
        delete proto.offsetHeight;
        if (real && !("offsetHeight" in proto)) { Object.defineProperty(proto, "offsetHeight", real); }
    }
});

test("prediction: a cleared result text leaves the chip out", () => {
    const s = setup({ html: PRED('data-spore-pred-won-text="" data-spore-pred-locked-text=""') });
    const el = s.doc.getElementById("pr");
    for (const status of ["locked", "resolved"]) {
        s.I.sporePaintPrediction(el, { prediction_id: "p", status, outcomes: ten(1).slice(0, 2), server_now: 1 });
        assert.equal(el.querySelector(".spore-pred-chip").textContent, "");
    }
});

/* ------------------------------------------------------------------ game panel, Archipelago, replay, leaderboard */

test("game panel: a game hidden in the tracker never shows as the current game", () => {
    const s = setup({ html: '<div id="g" data-spore-game-source="current"></div>',
        before: (win) => loadScript(win, "assets/default_assets/spore_studio/game_panel.js", { expose: false }) });
    const el = s.doc.getElementById("g");
    el._sporeGames = [{ key: "a", last_played: 5 }];
    s.I.sporeGamePanelUpdate(el, { key: "h", hidden: true, last_played: 9 });
    assert.equal(el._sporeGames[0].key, "a");
    assert.equal(sent(s, "game_tracker_request_games").length, 0);
    s.I.sporeGamePanelUpdate(el, { key: "a", hidden: true, last_played: 9 });
    assert.equal(sent(s, "game_tracker_request_games").length, 1, "the shown game was hidden: ask which one is next");
});

test("game panel: a rule on one panel doesn't stop the others from following the tracker", () => {
    const html = '<div id="a" data-spore-game-source="current"></div><div id="b" data-spore-game-source="current"></div>';
    const s = setup({ html, before: (win) => {
        loadScript(win, "assets/default_assets/spore_studio/game_panel.js", { expose: false });
        win.__sporeFeeds = [rule("a", ["game_tracker_game"], "repaint")];
    } });
    const [a, b] = ["a", "b"].map((id) => s.doc.getElementById(id));
    s.I.sporeBindGamePanels([a, b]);
    s.socket._recv("game_tracker_game", { key: "g1", title: "G", last_played: 5 });
    assert.equal(a._sporeGames, undefined, "its own rule updates this one");
    assert.equal(b._sporeGames[0].key, "g1");
});

test("archipelago feed: the lines after a reload pass the rule's checks too", () => {
    const filters = { rules: [{ field: "type", op: "eq", value: "chat" }], match: "all" };
    const s = setup({ html: '<div id="ap"><div class="spore-ap-title"></div><div class="spore-ap-rows"></div></div>', before: (win) => {
        loadScript(win, "assets/default_assets/spore_studio/archipelago_feed.js", { expose: false });
        win.__sporeFeeds = [rule("ap", ["archipelago_message"], "ap_add", { filters })];
    } });
    const filled = [];
    s.win.SporeArchipelagoFeed.fill = (_el, msgs) => filled.push(msgs.map((m) => m.id));
    s.I.sporeBindArchipelago([s.doc.getElementById("ap")]);
    s.socket._recv("archipelago_backlog", { messages: [{ id: 1, type: "item" }, { id: 2, type: "chat" }, { id: 3, type: "item" }] });
    assert.deepEqual(plain(filled), [[2]]);
});

test("instant replay: a test without a video shows the frame for a moment", () => {
    const s = setup({ html: '<div id="r" class="is-hidden" data-spore-replay-label=""><video class="spore-replay-video"></video><div class="spore-replay-label"></div></div>' });
    const el = s.doc.getElementById("r");
    s.I.sporeReplayPlay(el, {});
    assert.ok(el.classList.contains("is-hidden"));
    s.I.sporeReplayPlay(el, { preview: true });
    assert.equal(el.classList.contains("is-hidden"), false);
    assert.equal(el.querySelector(".spore-replay-sample").textContent, "Your replay plays here");
    assert.equal(el.querySelector(".spore-replay-label").textContent, "");
    s.clock.tick(5100);
    assert.ok(el.classList.contains("is-hidden"));
    assert.equal(el.querySelector(".spore-replay-sample"), null);
});

test("leaderboard: a refresh faster than five seconds runs every five; 0 never", () => {
    for (const [every, asks] of [["2", 2], ["0", 0]]) {
        const s = setup({ html: '<div id="l" data-spore-type="leaderboard" data-spore-lb-refresh="' + every + '"><div class="spore-lb-rows"></div></div>' });
        s.I.sporeLeaderboardInit(s.doc.getElementById("l"));
        const before = sent(s, "get_data").length;
        s.clock.tick(4000);
        assert.equal(sent(s, "get_data").length, before);
        s.clock.tick(6500);
        assert.equal(sent(s, "get_data").length - before, asks);
    }
});

/* ------------------------------------------------------------------ subathon, clock, text */

test("subathon: the limit never takes time away, and only what was added flashes", () => {
    const s = setup({ html: '<div id="e" data-spore-type="subathon_timer" data-spore-subathon-initial="3600" data-spore-subathon-cap="1800">' +
        '<div class="spore-subathon-label"></div><div class="spore-subathon-time"></div><div class="spore-subathon-added"></div></div>' });
    const el = s.doc.getElementById("e");
    const st = s.I.sporeSubathonState(el);
    const added = [];
    s.win.sporeEmitOutput = (name, _id, data) => added.push([name, data && data.seconds]);
    st.running = false; st.ready = true; st.loaded = true;
    st.remainingMs = 3600000;
    const start = s.I.sporeSubathonLeftMs(st);
    s.I.sporeSubathonAdd(el, 300);
    assert.equal(s.I.sporeSubathonLeftMs(st), start, "above the limit: unchanged");
    assert.equal(el.querySelector(".spore-subathon-added").textContent, "");
});

test("UTC clocks don't follow this computer's summer time", () => {
    const s = setup();
    s.win.Date.prototype.getHours = () => 99;  // whatever the computer's own zone says
    const at = new s.win.Date(s.win.Date.UTC(2027, 10, 7, 5, 30, 0));
    assert.equal(s.win.SporeTimeCore.clockText({ format: "HH:mm", timezone: "utc" }, at), "05:30");
});

test("text set by a rule: typed tags work, names and messages stay plain text", () => {
    const s = setup({ html: '<div id="x" data-spore-type="text"></div><div id="d" data-spore-type="data_display"></div>' });
    const html = (id) => s.doc.getElementById(id).innerHTML;
    const run = (id, payload, value, action = {}) => s.I.sporeFeedFire(rule(id, ["ev"], "set_text",
        { value, actions: [Object.assign({ target: "set_text", options: {}, amount: "result" }, action)] }), payload, false, false, "ev");
    const ev = { username: "<b>Ann</b>", message: "a & <img src=x>" };
    run("x", ev, { text: "<b>{username}</b> <3 [[{message}]]" });
    assert.equal(html("x"), '<span class="spore-accent-line"><b>&lt;b&gt;Ann&lt;/b&gt;</b> &lt;3 <span class="spore-accent">a &amp; &lt;img src=x&gt;</span></span>');
    run("x", ev, {});
    assert.equal(html("x"), "&lt;b&gt;Ann&lt;/b&gt;");
    run("x", ev, {}, { text: "<i>{message|upper}</i>" });
    assert.equal(html("x"), "<i>A &amp; &lt;IMG SRC=X&gt;</i>");
    run("x", {}, { text: "{username}", fallback: "<u>nobody</u>" });
    assert.equal(html("x"), "<u>nobody</u>");
    run("d", ev, { text: "<b>{username}</b>" });
    assert.equal(s.doc.getElementById("d").textContent, "<b><b>Ann</b></b>", "a data display has no formatting");
});
