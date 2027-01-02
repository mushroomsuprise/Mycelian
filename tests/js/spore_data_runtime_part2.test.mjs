// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// templates/_boilerplates/spore_data_runtime.js, part 2 (lines 1120-end): accent text, clocks,
// timers, lists, the prize wheel (SVG, spin, results, click scheduling), now playing, QR, embeds,
// stat cards, polls, confetti, widget init, Data feeds (filters, rules, modifiers, mapping,
// targets, binding) and value transforms.

import test from "node:test";
import assert from "node:assert/strict";
import { loadScript, plain, run, settle } from "./helpers/env.mjs";
import { setupRuntime as setup } from "./helpers/spore_runtime.mjs";

/* ------------------------------------------------------------------ text, clocks */

test("sporePad2 and accent markup", () => {
    const { I } = setup();
    assert.equal(I.sporePad2(4.9), "04");
    assert.equal(I.sporePad2(12), "12");
    assert.equal(I.sporeAccentHtml("Hi [[<b>you</b>]] & [[me]]"),
        '<span class="spore-accent-line">Hi <span class="spore-accent">&lt;b&gt;you&lt;/b&gt;</span> &amp; <span class="spore-accent">me</span></span>');
});

test("sporeSetTextContent: plain, accent, marquee copies and missing element", () => {
    const s = setup({ html: '<div id="t"></div><div id="m" class="spore-marquee"><span class="spore-marquee-text"></span><span class="spore-marquee-text"></span></div>' });
    const t = s.doc.getElementById("t");
    s.I.sporeSetTextContent(t, "<i>x</i>");
    assert.equal(t.textContent, "<i>x</i>");
    s.I.sporeSetTextContent(t, "a [[b]]");
    assert.ok(t.querySelector(".spore-accent"));
    s.I.sporeSetTextContent(t, null);
    assert.equal(t.textContent, "");
    s.I.sporeSetTextContent(t, "]] then [[");
    assert.equal(t.textContent, "]] then [[");
    const m = s.doc.getElementById("m");
    s.I.sporeSetTextContent(m, "scroll");
    assert.deepEqual(m.querySelectorAll(".spore-marquee-text").map((n) => n.textContent), ["scroll", "scroll"]);
    s.I.sporeSetTextContent(m, "[[hot]]");
    assert.equal(m.querySelectorAll(".spore-accent").length, 2);
    s.I.sporeSetTextContent(null, "x");
});

test("sporeAccentStaticText highlights server-rendered text once; sporePatchSetText installs a setter", () => {
    const s = setup({ html: '<div class="spore-element" data-spore-type="text">Go [[now]]</div><div class="spore-element" data-spore-type="text">plain</div>' });
    s.I.sporeAccentStaticText();
    const [a, b] = s.doc.querySelectorAll(".spore-element");
    assert.equal(a.innerHTML, '<span class="spore-accent-line">Go <span class="spore-accent">now</span></span>');
    assert.equal(b.innerHTML, "plain");
    s.win.sporePatchSetText();
    s.win.sporeSetText("missing", "x");
    b.id = "b";
    s.win.sporeSetText("b", "[[x]]");
    assert.ok(b.querySelector(".spore-accent"));
});

test("sporeInitClocks renders each clock every second and resets old intervals", () => {
    const s = setup({ html: '<span id="c"></span>' });
    s.win.__sporeClocks.push({ elementId: "c", format: "ss" }, { elementId: "missing" });
    s.win.sporeInitClocks();
    const first = s.doc.getElementById("c").textContent;
    s.clock.tick(1000);
    assert.notEqual(s.doc.getElementById("c").textContent, first);
    assert.equal(s.win.__sporeClockIntervals.length, 2);
    s.win.sporeInitClocks();
    assert.equal(s.clock.pending(), 2, "old intervals cleared");
    s.win.__sporeClocks = undefined;
    s.win.sporeInitClocks();
    assert.equal(s.clock.pending(), 0);
});

/* ------------------------------------------------------------------ timers */

test("timer formatting: count down/up and every token", () => {
    const { I } = setup();
    assert.equal(I.sporeTimerStartBound({ start_seconds: "90" }), 90);
    assert.equal(I.sporeTimerStartBound({ start_seconds: "", duration_seconds: 30 }), 30);
    assert.equal(I.sporeTimerStartBound(null), 0);
    assert.equal(I.sporeTimerShownSeconds({ duration_seconds: 60 }, 15.9), 45);
    assert.equal(I.sporeTimerShownSeconds({ duration_seconds: 10 }, 99), 0);
    assert.equal(I.sporeTimerShownSeconds({ mode: "count_up" }, 12.7), 12);
    assert.equal(I.sporeTimerShownSeconds(null, "x"), 0);
    const spec = { mode: "count_up", format: "{time}|{hh}|{h}|{mm}|{m}|{ss}|{s}|{total}" };
    assert.equal(I.sporeFormatTimerElapsed(spec, 3725), "01:02:05|01|1|02|2|05|5|3725");
    assert.equal(I.sporeFormatTimerElapsed({ duration_seconds: 65 }, 0), "01:05");
});

test("count-down timer: start, tick, pause, resume, finish with output", () => {
    const s = setup({ html: '<span id="t"></span>' });
    s.win.__sporeTemplateName = "tpl";
    s.win.__sporeTimers.t = { duration_seconds: 10 };
    s.win.sporeTimerStart("missing");
    s.win.sporeTimerStart("t");
    assert.equal(s.doc.getElementById("t").textContent, "00:10");
    s.clock.tick(3000);
    assert.equal(s.doc.getElementById("t").textContent, "00:07");
    s.win.sporeTimerPause("t");
    s.win.sporeTimerPause("missing");
    s.clock.tick(5000);
    assert.equal(s.win.__sporeTimers.t.elapsed, 3);
    s.win.sporeTimerStart("t");
    s.win.sporeTimerStart("t"); // already running: same interval
    s.clock.tick(7000);
    assert.equal(s.doc.getElementById("t").textContent, "00:00");
    assert.equal(s.win.__sporeTimers.t.running, false);
    assert.deepEqual(plain(s.socket.emitted.at(-1)), ["timer_finished", { mode: undefined, elapsed: 10, template: "tpl", elementId: "t" }].map((x) => plain(x)));
    assert.equal(s.clock.pending(), 0);
});

test("count-up timer stops at its limit; reset restarts auto-start timers", () => {
    const s = setup({ html: '<span id="u"></span>' });
    s.win.__sporeTimers.u = { mode: "count_up", limit_seconds: 2, format: "{s}", auto_start: true, elementId: "u" };
    s.win.sporeInitTimers();
    s.clock.tick(2000);
    assert.equal(s.doc.getElementById("u").textContent, "2");
    assert.equal(s.win.__sporeTimers.u.running, false);
    s.win.sporeTimerReset("u");
    assert.equal(s.win.__sporeTimers.u.running, true);
    s.clock.tick(1000);
    assert.equal(s.doc.getElementById("u").textContent, "1");
    s.win.__sporeTimers.u.auto_start = false;
    s.win.sporeTimerReset("u");
    assert.equal(s.doc.getElementById("u").textContent, "0");
    s.win.sporeTimerReset("missing");
    s.I.sporeTimerRender("missing");
    s.win.__sporeTimers.x = { duration_seconds: 5, elementId: "nope" };
    s.I.sporeTimerRender("x");
    s.I.sporeTimerTick("missing");
    s.win.__sporeTimers.y = { mode: "count_up", running: true };
    s.I.sporeTimerTick("y");
    assert.ok(s.win.__sporeTimers.y.started_at != null, "a running timer without a start time gets one");
    s.win.__sporeTimers = undefined;
    s.I.__eval("window.__sporeTimers = {}");
    s.win.sporeInitTimers();
});

/* ------------------------------------------------------------------ lists */

function listHtml(attrs = "") {
    return '<div id="l" data-spore-type="list" ' + attrs + '><div class="spore-list-rows"></div></div>';
}

test("sporeAttr and sporeFormatTokens", () => {
    const s = setup({ html: '<i id="a" data-x="" data-y="v"></i>' });
    const a = s.doc.getElementById("a");
    assert.equal(s.I.sporeAttr(a, "data-x", "fb"), "fb");
    assert.equal(s.I.sporeAttr(a, "data-y", "fb"), "v");
    assert.equal(s.I.sporeAttr(null, "data-y", "fb"), "fb");
    assert.equal(s.I.sporeFormatTokens("{username} gave {value}{missing}", { username: "A", value: null }), "A gave {missing}");
    assert.equal(s.I.sporeFormatTokens(null, null), "");
});

test("list rows: newest on top, cap, styling, add animations and lifetime", () => {
    const s = setup({ html: listHtml('data-spore-list-max="2" data-spore-list-gap="6" data-spore-list-row-bg="red" data-spore-list-row-pad="4" data-spore-list-row-radius="3" data-spore-list-lifetime="1" data-spore-list-add="slide"') });
    const el = s.doc.getElementById("l");
    s.win.sporeListAdd("l", { username: "a" });
    s.win.sporeListAdd("l", { username: "b" });
    s.win.sporeListAdd("l", { username: "c" });
    const rows = () => el.querySelectorAll(".spore-list-row");
    assert.deepEqual(rows().map((r) => r.textContent), ["c", "b", "a"]);
    assert.ok(rows()[2].classList.contains("spore-list-leaving"));
    const r = rows()[0];
    assert.ok(r.classList.contains("spore-list-in-slide"));
    assert.deepEqual([r.style.marginBottom, r.style.background, r.style.padding, r.style.borderRadius], ["6px", "red", "4px", "3px"]);
    s.clock.tick(320);
    assert.deepEqual(rows().map((x) => x.textContent), ["c", "b"]);
    s.clock.tick(1000);
    assert.equal(rows().length, 0, "rows expire after their lifetime");
    assert.equal(s.socket.emitted.filter((e) => e[0] === "list_row_added").length, 3);
    s.win.sporeListAdd("missing", {});
});

test("list: newest at the bottom, other add animations, instant removal, clear", () => {
    for (const [anim, cls] of [["slide side", "spore-list-in-side"], ["bounce", "spore-list-in-bounce"], ["fade", "spore-list-in-fade"], ["none", null]]) {
        const s = setup({ html: listHtml('data-spore-list-newest="bottom" data-spore-list-max="1" data-spore-list-remove="none" data-spore-list-add="' + anim + '"') });
        s.win.sporeListAdd("l", { username: "a" });
        s.win.sporeListAdd("l", { username: "b" });
        const rows = s.doc.querySelectorAll(".spore-list-row");
        assert.deepEqual(rows.map((r) => r.textContent), ["b"]);
        if (cls) { assert.ok(rows[0].classList.contains(cls), anim); } else { assert.equal(rows[0].className, "spore-list-row"); }
        s.win.sporeListClear("l");
        assert.equal(s.doc.querySelectorAll(".spore-list-row").length, 0);
        assert.equal(s.socket.emitted.at(-1)[0], "list_cleared");
    }
    const s = setup();
    s.win.sporeListClear("missing");
    s.I.sporeListPush(null, "x");
    s.I.sporeListDrop(null, null);
    s.I.sporeListReplace(null, []);
});

test("sporeListItem maps text/value keys, payload fields and templates", () => {
    const s = setup({ html: listHtml('data-spore-list-template="{username}: {value} ({tier})"') + '<div id="k" data-spore-list-text="name" data-spore-list-value="pts"></div>' });
    const el = s.doc.getElementById("l");
    assert.equal(s.I.sporeListItem(el, { username: "A", amount: 5, tier: 2 }, ""), "A: 5 (2)");
    assert.equal(s.I.sporeListItem(el, { message: "msg", amt_cheered: 100 }), "msg: 100 ({tier})", "unknown tokens stay as written");
    assert.equal(s.I.sporeListItem(el, { gift_qty: 3, tier: 1 }, "lit"), "lit: 3 (1)");
    assert.equal(s.I.sporeListItem(el, null, ""), ":  ({tier})");
    const k = s.doc.getElementById("k");
    assert.equal(s.I.sporeListItem(k, { name: "N", pts: 9 }), "N");
});

test("sporeListReplace rebuilds rows from entries without animations", () => {
    const s = setup({ html: listHtml('data-spore-list-max="2"') });
    const el = s.doc.getElementById("l");
    s.I.sporeListReplace(el, ["newest", { username: "older" }, "dropped"]);
    assert.deepEqual(el.querySelectorAll(".spore-list-row").map((r) => [r.textContent, r.className]), [["newest", "spore-list-row"], ["older", "spore-list-row"]]);
    s.I.sporeListReplace(el, null);
    assert.equal(el.querySelectorAll(".spore-list-row").length, 0);
    const b = setup({ html: listHtml('data-spore-list-newest="bottom"') });
    b.I.sporeListReplace(b.doc.getElementById("l"), ["first", "second"]);
    assert.deepEqual(b.doc.querySelectorAll(".spore-list-row").map((r) => r.textContent), ["first", "second"]);
});

test("legacy list binding listens to alerts, giveaways or a named event", () => {
    const s = setup({ html: listHtml('data-spore-list-alert-type="follow"') + '<div id="g" data-spore-list-source="giveaway"><div class="spore-list-rows"></div></div><div id="p" data-spore-list-source="payload" data-spore-list-event="custom"><div class="spore-list-rows"></div></div><div id="n" data-spore-list-source="payload"></div>' });
    for (const id of ["l", "g", "p", "n"]) { s.I.sporeBindList(s.doc.getElementById(id)); }
    s.I.sporeBindList(s.doc.getElementById("l"));
    s.I.sporeBindList(null);
    s.socket._recv("next_alert", { alert_type: "follow", username: "F" });
    s.socket._recv("next_alert", { alert_type: "raid", username: "R" });
    s.socket._recv("instant_alert", { alert_type: "follow", username: "X", is_replay: true });
    s.socket._recv("instant_alert", null);
    s.socket._recv("giveaway_winner", { winners: ["w1", "w2"] });
    s.socket._recv("giveaway_entry", { username: "e1" });
    s.socket._recv("custom", { username: "c1" });
    const texts = (id) => s.doc.getElementById(id).querySelectorAll(".spore-list-row").map((r) => r.textContent);
    assert.deepEqual(texts("l"), ["F"]);
    assert.deepEqual(texts("g"), ["e1", "w2", "w1"]);
    assert.deepEqual(texts("p"), ["c1"]);
    const noSock = setup({ socket: false, html: listHtml() });
    assert.doesNotThrow(() => noSock.I.sporeBindList(noSock.doc.getElementById("l")));
    const any = setup({ html: listHtml() });
    any.I.sporeBindList(any.doc.getElementById("l"));
    any.socket._recv("next_alert", { alert_type: "raid", username: "R" });
    assert.equal(any.doc.querySelectorAll(".spore-list-row").length, 1);
});

/* ------------------------------------------------------------------ wheel */

function wheelHtml(attrs = "") {
    return '<div id="w" data-spore-type="wheel" ' + attrs + '><div class="spore-wheel-rotor"></div><div class="spore-wheel-pointer"></div><div class="spore-wheel-label"></div></div>';
}

test("wheel segments, text colour and SVG", () => {
    const s = setup({ html: '<i id="a" data-spore-wheel-segments=\'[{"label":"X"}]\'></i><i id="b" data-spore-wheel-segments="{bad"></i><i id="c" data-spore-wheel-segments="[]"></i>' });
    assert.deepEqual(plain(s.I.sporeWheelSegments(s.doc.getElementById("a"))), [{ label: "X" }]);
    assert.equal(s.I.sporeWheelSegments(s.doc.getElementById("b")).length, 2);
    assert.equal(s.I.sporeWheelSegments(s.doc.getElementById("c"))[0].label, "One");
    assert.equal(s.I.sporeWheelTextColor("#fff"), "#111111");
    assert.equal(s.I.sporeWheelTextColor("#000000"), "#ffffff");
    assert.equal(s.I.sporeWheelTextColor("red"), "#ffffff");
    const one = s.I.sporeWheelSvg([{ label: "Only", color: "#fff" }]);
    assert.ok(one.includes('<circle r="100" fill="#fff"/>'));
    const many = s.I.sporeWheelSvg([{ label: "A very long label indeed", color: '#00"0' }, {}, null]);
    assert.equal((many.match(/<path /g) || []).length, 3);
    assert.ok(many.includes("A very long lab…"));
    assert.ok(many.includes('fill="#00&quot;0"'));
    assert.equal((many.match(/<text /g) || []).length, 1, "segments without labels get no text");
    const big = s.I.sporeWheelSvg([{ label: "a" }, { label: "b" }]);
    assert.ok(big.includes(" 0 1 "), "half-circle arcs use the small-arc flag");
});

test("sporeOn, sporeMod, cubic easing and rotation helpers", () => {
    const s = setup({ html: '<i id="a" data-on="TRUE" data-off="no" data-zero="0"></i>' });
    const a = s.doc.getElementById("a");
    assert.equal(s.I.sporeOn(a, "data-on", false), true);
    assert.equal(s.I.sporeOn(a, "data-off", true), false);
    assert.equal(s.I.sporeOn(a, "data-zero", true), false);
    assert.equal(s.I.sporeOn(a, "data-missing", true), true);
    assert.equal(s.I.sporeOn(a, "data-missing", false), false);
    assert.equal(s.I.sporeMod(-30), 330);
    assert.equal(s.I.sporeMod(725), 5);
    assert.equal(s.I.sporeEaseUnit("linear", -1), 0);
    assert.equal(s.I.sporeEaseUnit("linear", 2), 1);
    assert.equal(s.I.sporeEaseUnit("linear", 0.3), 0.3);
    for (const name of ["ease-in", "ease-in-out", "ease", "ease-out"]) {
        const v = s.I.sporeEaseUnit(name, 0.5);
        assert.ok(v > 0 && v < 1, name);
    }
    assert.ok(Math.abs(s.I.sporeEaseUnit("ease-in-out", 0.5) - 0.5) < 1e-6);
    assert.ok(s.I.sporeCubic(0, 0, 1, 1, 0.5) >= 0);
    assert.equal(s.I.sporeCubic(0.5, 0, 0.5, 1, 0), 0, "flat slope at 0 stops Newton early");
    assert.equal(s.I.sporeRotAt({ from: 0, to: 360, ms: 100, easing: "linear" }, -5), 0);
    assert.equal(s.I.sporeRotAt({ from: 0, to: 360, ms: 100, easing: "linear" }, 50), 180);
    assert.equal(s.I.sporeRotAt({ from: 0, to: 360, ms: 100, easing: "linear" }, 500), 360);
});

test("sporeBorderHits finds every segment border crossed", () => {
    const { I } = setup();
    assert.deepEqual(plain(I.sporeBorderHits(0, 10, 0)), []);
    assert.deepEqual(plain(I.sporeBorderHits(10, 10, 4)), []);
    assert.deepEqual(plain(I.sporeBorderHits(80, 280, 4)).map((h) => h.r), [90, 180, 270]);
    assert.deepEqual(plain(I.sporeBorderHits(350, 370, 4)).map((h) => h.key), ["1:0"]);
    assert.deepEqual(plain(I.sporeBorderHits(1, 360, 3, [0, 36, 324, 360])).map((h) => h.r), [36, 324, 360], "slices of different widths");
});

test("pointer placement and result label styles", () => {
    const s = setup({ html: wheelHtml('data-spore-wheel-result-place="center" data-spore-wheel-result-bold="1" data-spore-wheel-result-size="x"') });
    const p = s.doc.querySelector(".spore-wheel-pointer");
    for (const [pos, transform] of [["bottom", "translateX(-50%) rotate(180deg)"], ["left", "translateY(-50%) rotate(-90deg)"], ["right", "translateY(-50%) rotate(90deg)"], ["top", "translateX(-50%)"]]) {
        s.I.sporePlacePointer(p, pos);
        assert.equal(p.style.transform, transform, pos);
    }
    assert.ok(p.innerHTML.startsWith("<svg"));
    const el = s.doc.getElementById("w");
    const label = el.querySelector(".spore-wheel-label");
    s.I.sporeStyleWheelLabel(el, "Win", true);
    assert.deepEqual([label.textContent, label.style.display, label.style.top, label.style.fontWeight, label.style.fontSize], ["Win", "block", "50%", "700", "14px"]);
    for (const [place, prop, val] of [["top", "top", "28%"], ["above", "bottom", "100%"], ["below", "top", "100%"], ["bottom", "bottom", "8px"]]) {
        el.setAttribute("data-spore-wheel-result-place", place);
        s.I.sporeStyleWheelLabel(el, null, false);
        assert.equal(label.style[prop], val, place);
        assert.equal(label.style.display, "none");
    }
    el.setAttribute("data-spore-wheel-result", "false");
    s.I.sporeStyleWheelLabel(el, "x", true);
    assert.equal(label.textContent, "");
    label.remove();
    s.I.sporeStyleWheelLabel(el, "x", true);
});

test("click sound helpers: URL, latency, graph, decoding and trimming", async () => {
    const created = [];
    class Ctx {
        constructor() { this.state = "suspended"; this.currentTime = 1; this.destination = {}; this.outputLatency = 0.01; this.baseLatency = 0.005; created.push(this); }
        createGain() { return { gain: { value: 0 }, connect() {} }; }
        resume() { this.state = "running"; }
        createBufferSource() { const src = { started: [], connect() {}, start(w, o) { src.started.push([w, o]); }, stop() { src.stopped = true; } }; return src; }
        decodeAudioData(buf, ok) { if (ok) { ok({ decoded: buf }); return undefined; } return undefined; }
    }
    const s = setup({ html: '<i id="a" data-spore-wheel-click-file="C:\\sounds\\tick one.mp3"></i><i id="b"></i>', extra: { AudioContext: Ctx } });
    assert.equal(s.I.sporeClickUrl(s.doc.getElementById("a")), "/assets/roulette/tick%20one.mp3");
    assert.equal(s.I.sporeClickUrl(s.doc.getElementById("b")), "/assets/roulette/click.mp3");
    assert.equal(s.I.sporeClickLatencySec(), 0.028, "no context yet");
    const ctx = s.I.sporeEnsureClickGraph(0.4);
    assert.equal(ctx.state, "running");
    assert.equal(s.I.sporeClickGain.gain.value, 0.4);
    assert.equal(s.I.sporeEnsureClickGraph(0.1), ctx);
    assert.equal(created.length, 1);
    assert.ok(Math.abs(s.I.sporeClickLatencySec() - 0.015) < 1e-9);
    ctx.outputLatency = 1;
    assert.equal(s.I.sporeClickLatencySec(), 0.028, "absurd latency falls back");
    const decoded = await s.I.sporeDecodeClick(ctx, "BUF");
    assert.deepEqual(plain(decoded), { decoded: "BUF" });
    const promiseCtx = { decodeAudioData: (b) => Promise.resolve("P" + b) };
    assert.equal(await s.I.sporeDecodeClick(promiseCtx, 1), "P1");
    const throwing = { calls: 0, decodeAudioData(b, ok) { this.calls++; if (!ok) { throw new Error("needs callbacks"); } ok("cb"); } };
    assert.equal(await s.I.sporeDecodeClick(throwing, 1), "cb");
    const data = new Float32Array([0, 0.001, 0.01, 0.5, 0.2]);
    s.I.sporeTrimClickOffset({ length: 5, sampleRate: 100, getChannelData: () => data });
    assert.equal(s.I.sporeClickBufferOffset, 0, "a 30ms lead-in is too long to be silence padding");
    s.I.sporeTrimClickOffset({ length: 5, sampleRate: 1000, getChannelData: () => data });
    assert.equal(s.I.sporeClickBufferOffset, 0.003);
    s.I.sporeTrimClickOffset({ length: 1, getChannelData() { throw new Error("x"); } });
    assert.equal(s.I.sporeClickBufferOffset, 0);
    s.I.sporeTrimClickOffset(null);
    const none = setup();
    assert.equal(none.I.sporeEnsureClickGraph(1), null);
    const broken = setup({ extra: { AudioContext: function () { throw new Error("blocked"); } } });
    assert.equal(broken.I.sporeEnsureClickGraph(1), null);
    const webkit = setup({ extra: { webkitAudioContext: Ctx } });
    assert.ok(webkit.I.sporeEnsureClickGraph(1));
});

test("click loading, scheduling via Web Audio and the HTML audio fallback", async () => {
    class Ctx {
        constructor() { this.state = "running"; this.currentTime = 2; this.destination = {}; }
        createGain() { return { gain: { value: 0 }, connect() {} }; }
        createBufferSource() { const src = { started: [], connect() {}, start(w, o) { src.started.push([w, o]); }, stop() { src.stopped = true; } }; Ctx.srcs.push(src); return src; }
        decodeAudioData() { return Promise.resolve({ length: 0 }); }
    }
    Ctx.srcs = [];
    const s = setup({ html: wheelHtml(), extra: { AudioContext: Ctx } });
    s.win.fetch.on("/assets/roulette/", { body: "x" });
    const el = s.doc.getElementById("w");
    s.I.sporeScheduleClick(0, 0.5, "w"); // no audio at all yet: nothing to play
    s.I.sporePrepareClick(el, 0.3);
    assert.equal(s.win.__audio.instances.at(-1).src, "/assets/roulette/click.mp3");
    assert.equal(s.win.__audio.instances.at(-1).volume, 0.3);
    // response without arrayBuffer() makes the chain fail: still falls back quietly
    await settle();
    s.I.__eval("sporeClickBuffer = { length: 0 }");
    s.I.sporeScheduleClick(100, 0.5, "w");
    const src = Ctx.srcs.at(-1);
    assert.ok(Math.abs(src.started[0][0] - (2 + 0.1 - 0.028)) < 1e-9);
    assert.equal(s.I.sporePendingClicks.length, 1);
    s.I.sporeScheduleClick(0, 0.5, "other");
    assert.equal(Ctx.srcs.at(-1).started[0][0], 2, "never in the past");
    s.I.sporeCancelFutureClicks("w");
    assert.equal(src.stopped, true);
    assert.equal(s.I.sporePendingClicks.length, 1);
    Ctx.srcs.at(-1).onended();
    assert.equal(s.I.sporePendingClicks.length, 0);
    s.I.sporePrepareClick(el, 0.3); // same URL: no reload
    s.I.__eval("sporeClickBuffer = null");
    const before = s.win.__audio.instances.length;
    s.I.sporeScheduleClick(5, 0.2, "w");
    assert.equal(s.win.__audio.instances.length, before, "fallback clones the prepared audio");
    s.I.sporeScheduleClick(500, 0.2, "w");
    s.clock.tick(500);
    s.I.__eval("sporeClickAudio = { cloneNode: function () { throw new Error('x'); } }");
    assert.doesNotThrow(() => s.I.sporePlayClickFallback(1));
    s.I.__eval("sporeClickAudio = null");
    s.I.sporePlayClickFallback(1);
});

test("sporeLoadClickBuffer decodes the fetched file and keeps it for the current URL", async () => {
    class Ctx {
        constructor() { this.state = "running"; this.currentTime = 0; this.destination = {}; }
        createGain() { return { gain: {}, connect() {} }; }
        decodeAudioData() { return Promise.resolve({ length: 2, sampleRate: 10, getChannelData: () => new Float32Array([0, 1]) }); }
    }
    const s = setup({ extra: { AudioContext: Ctx } });
    s.win.fetch = (url) => Promise.resolve({ ok: url.includes("good"), arrayBuffer: () => Promise.resolve(new ArrayBuffer(2)) });
    s.I.sporeLoadClickBuffer("/x");
    s.I.sporeEnsureClickGraph(1);
    s.I.__eval("sporeClickBufferUrl = '/good'");
    s.I.sporeLoadClickBuffer("/good");
    s.I.sporeLoadClickBuffer("/bad");
    await settle();
    assert.equal(s.I.sporeClickBuffer.length, 2);
});

test("sporeScheduleWheelClicks schedules one click per border within the look-ahead", () => {
    const s = setup();
    const scheduled = [];
    s.I.__eval("sporeScheduleClick = function (d, v, id) { window.__clicks.push([d, v, id]); }");
    s.win.__clicks = scheduled;
    const job = { id: "w", from: 0, to: 3600, ms: 1000, easing: "linear", n: 8, volume: 0.2, keys: {} };
    s.I.sporeScheduleWheelClicks(job, 0, 16);
    assert.ok(scheduled.length > 0);
    const count = scheduled.length;
    s.I.sporeScheduleWheelClicks(job, 0, 16);
    assert.equal(scheduled.length, count, "the same border is never scheduled twice");
    s.I.sporeScheduleWheelClicks(job, 1000, 16);
    s.I.sporeScheduleWheelClicks({ id: "s", from: 0, to: 0, ms: 100, easing: "linear", n: 4, volume: 1, keys: {} }, 0, 8);
});

test("wheel spin animates to a forced label, shows the result and emits wheel_result", () => {
    const s = setup({ html: wheelHtml('data-spore-wheel-segments=\'[{"label":"A","color":"#ff0000"},{"label":"B"},{"label":"C"}]\' data-spore-wheel-ms="1000" data-spore-wheel-result-hold="2" data-spore-wheel-result-format="Winner: {label}" data-spore-wheel-click="off"'), random: 0.5 });
    s.win.__sporeTemplateName = "t";
    s.win.sporeWheelSpin("missing");
    s.win.sporeWheelSpin("w", { label: "B" });
    const el = s.doc.getElementById("w");
    const rotor = el.querySelector(".spore-wheel-rotor");
    assert.ok(rotor.innerHTML.includes("<svg"));
    s.clock.tick(500);
    assert.match(rotor.style.transform, /^rotate\(/);
    s.clock.tick(600);
    assert.equal(el.getAttribute("data-spore-wheel-last"), "1");
    const label = el.querySelector(".spore-wheel-label");
    assert.equal(label.textContent, "Winner: B");
    assert.deepEqual(plain(s.win.__sporeLastPayload.wheel), { elementId: "w", index: 1, label: "B" });
    assert.deepEqual(plain(s.socket.emitted.at(-1)), ["wheel_result", { elementId: "w", index: 1, label: "B", template: "t" }]);
    const rot = Number(el.getAttribute("data-spore-wheel-rot"));
    assert.equal(((360 - (rot % 360)) % 360 + 360) % 360 > 120 && ((360 - (rot % 360)) % 360) < 240, true, "lands inside segment B");
    s.clock.tick(2000);
    assert.equal(label.style.display, "none", "result hides after the hold time");
});

test("wheel spin avoids repeating the last winner and a respin cancels the old one", () => {
    const s = setup({ html: wheelHtml('data-spore-wheel-last="0" data-spore-wheel-ms="50" data-spore-wheel-easing="linear"'), random: 0 });
    class Ctx { constructor() { this.state = "running"; this.currentTime = 0; this.destination = {}; } createGain() { return { gain: {}, connect() {} }; } createBufferSource() { return { connect() {}, start() {}, stop() {} }; } }
    s.win.AudioContext = Ctx;
    s.win.sporeWheelSpin("w", { label: "" });
    s.clock.tick(16);
    s.win.sporeWheelSpin("w", {});
    s.clock.tick(400); // spins last at least 200ms
    assert.equal(s.doc.getElementById("w").getAttribute("data-spore-wheel-last"), "1", "random 0 picked index 0 = last, so it moved on");
    const v = setup({ html: wheelHtml('data-spore-wheel-variance="off" data-spore-wheel-ms="10" data-spore-wheel-result="off" data-spore-wheel-click-volume="x"'), random: 0.99 });
    v.win.sporeWheelSpin("w");
    v.clock.tick(300);
    assert.equal(v.doc.getElementById("w").getAttribute("data-spore-wheel-last"), "1");
    assert.equal(v.doc.querySelector(".spore-wheel-label").style.display, "none");
});

test("sporePaintWheel handles missing rotor/pointer and click volume", () => {
    const s = setup({ html: '<div id="a"></div><div id="b"><div class="spore-wheel-rotor"></div></div>' });
    s.I.sporePaintWheel(s.doc.getElementById("a"));
    s.doc.getElementById("b").setAttribute("data-spore-wheel-click-volume", "abc");
    s.I.sporePaintWheel(s.doc.getElementById("b"));
    assert.equal(s.win.__audio.instances.at(-1).volume, 0.2);
});

/* ------------------------------------------------------------------ now playing, qr, embed, stat cards */

test("now playing paints art, title, artist, progress and layout", () => {
    const s = setup({ html: '<div id="np" data-spore-np-artist="false" data-spore-np-layout="stack" data-spore-np-bar="#123"><img class="spore-np-art"><div class="spore-np-title"></div><div class="spore-np-artist"></div><div class="spore-np-bar"><div class="spore-np-fill"></div></div></div><div id="bare"></div>' });
    const el = s.doc.getElementById("np");
    s.I.sporePaintNowPlaying(el, { album_image_url: "a.jpg", track_name: "Song", artist_name: "Band", progress_percentage: "42" });
    assert.equal(el.querySelector(".spore-np-art").src, "a.jpg");
    assert.equal(el.querySelector(".spore-np-title").textContent, "Song");
    assert.equal(el.querySelector(".spore-np-artist").style.display, "none");
    assert.equal(el.querySelector(".spore-np-fill").style.width, "42%");
    assert.equal(el.querySelector(".spore-np-fill").style.background, "#123");
    assert.equal(el.style.flexDirection, "column");
    s.I.sporePaintNowPlaying(el, null);
    assert.equal(el.querySelector(".spore-np-title").textContent, "Not playing");
    s.I.sporePaintNowPlaying(s.doc.getElementById("bare"));
});

test("QR codes render as SVG with colours, or as text without the library", () => {
    const s = setup({ html: '<div id="q" data-spore-qr-text="https://x.y" data-spore-qr-fg="#ff0000" data-spore-qr-bg="#00ff00"><div class="spore-qr-host"></div></div><div id="nohost"></div>' });
    s.win.sporePaintQr(s.doc.getElementById("q"));
    assert.equal(s.doc.querySelector(".spore-qr-host").textContent, "https://x.y");
    loadScript(s.win, "assets/default_assets/spore_studio/qrcode.js", { expose: false });
    s.win.sporePaintQr(s.doc.getElementById("q"));
    const host = s.doc.querySelector(".spore-qr-host");
    const svg = host.querySelector("svg");
    assert.ok(svg);
    assert.equal(svg.style.width, "100%");
    assert.ok(host.innerHTML.includes('fill="#ff0000"'));
    assert.ok(host.innerHTML.includes('fill="#00ff00"'));
    s.doc.getElementById("q").removeAttribute("data-spore-qr-text");
    s.win.sporePaintQr(s.doc.getElementById("q"));
    s.win.qrcode = () => { throw new Error("too long"); };
    s.doc.getElementById("q").setAttribute("data-spore-qr-text", "fallback");
    s.win.sporePaintQr(s.doc.getElementById("q"));
    assert.equal(host.textContent, "fallback");
    s.win.sporePaintQr(s.doc.getElementById("nohost"));
});

test("embeds scale their frame and refresh with a cache-busting URL", () => {
    const s = setup({ html: '<div id="e" data-spore-embed-url="https://a.b/p?x=1" data-spore-embed-scale="0.5" data-spore-embed-refresh="10"><iframe class="spore-embed-frame"></iframe></div><div id="z" data-spore-embed-scale="-1"><iframe class="spore-embed-frame"></iframe></div><div id="none"></div>' });
    const el = s.doc.getElementById("e");
    s.I.sporePaintEmbed(el);
    const f = el.querySelector("iframe");
    assert.deepEqual([f.style.transform, f.style.width, f.getAttribute("src")], ["scale(0.5)", "200%", "https://a.b/p?x=1"]);
    s.I.sporePaintEmbed(el);
    assert.equal(s.clock.pending(), 1, "refresh timer started once");
    s.clock.tick(10000);
    assert.match(f.getAttribute("src"), /^https:\/\/a\.b\/p\?x=1&_spore=\d+$/);
    el.setAttribute("data-spore-embed-url", "https://c.d");
    s.clock.tick(10000);
    assert.match(f.getAttribute("src"), /^https:\/\/c\.d\?_spore=/);
    el.setAttribute("data-spore-embed-url", "");
    s.clock.tick(10000);
    s.I.sporePaintEmbed(s.doc.getElementById("z"));
    assert.equal(s.doc.querySelector("#z iframe").style.transform, "scale(1)");
    s.I.sporePaintEmbed(s.doc.getElementById("none"));
});

test("stat cards format and fall back to a dash", () => {
    const s = setup({ html: '<div id="sc" data-spore-stat-format="{value} subs" data-spore-stat-label="Subs" data-spore-stat-icon="★"><b class="spore-stat-label"></b><i class="spore-stat-value"></i><u class="spore-stat-icon"></u></div>' });
    const el = s.doc.getElementById("sc");
    s.I.sporeApplyStatCard(el, 5);
    assert.equal(el.querySelector(".spore-stat-value").textContent, "5 subs");
    assert.equal(el.querySelector(".spore-stat-label").textContent, "Subs");
    assert.equal(el.querySelector(".spore-stat-icon").textContent, "★");
    s.I.sporeApplyStatCard(el, null);
    assert.equal(el.querySelector(".spore-stat-value").textContent, "—");
    s.I.sporeApplyStatCard(el, 1, "custom");
    assert.equal(el.querySelector(".spore-stat-value").textContent, "custom");
    s.I.sporeApplyStatCard(s.doc.createElement("div"), 1);
    assert.equal(s.win.sporeRefreshStatCards, undefined, "the old __sporeStatCards path is gone");
});

test("stat cards paint label, icon and colours on load, before any feed fires", () => {
    const s = setup({ html: '<div id="sc" data-spore-type="stat_card" data-spore-stat-label="Bits" data-spore-stat-icon="★" data-spore-stat-label-color="#ff0000" data-spore-stat-value-color="#00ff00"><b class="spore-stat-label"></b><i class="spore-stat-value">—</i><u class="spore-stat-icon"></u></div>' });
    s.win.sporeInitWidgets();
    const el = s.doc.getElementById("sc");
    assert.equal(el.querySelector(".spore-stat-label").textContent, "Bits");
    assert.equal(el.querySelector(".spore-stat-icon").textContent, "★");
    assert.equal(el.querySelector(".spore-stat-value").textContent, "—");
    assert.equal(el.querySelector(".spore-stat-label").style.color, "#ff0000");
    assert.equal(el.querySelector(".spore-stat-value").style.color, "#00ff00");
});

/* ------------------------------------------------------------------ polls */

function pollHtml(attrs = "") {
    return '<div id="sporeRoot" data-mycelian-template="poll"></div><div id="pl" data-spore-type="poll" ' + attrs +
        '><div class="spore-poll-head"><span class="spore-poll-title"></span><span class="spore-poll-chip"></span></div>' +
        '<div class="spore-poll-timer"><i class="spore-poll-timer-fill"></i></div><div class="spore-poll-options"></div>' +
        '<div class="spore-poll-foot"><span class="spore-poll-foot-text"></span><span class="spore-poll-total"></span></div></div>';
}
const OPTS = [{ id: 1, name: "Red", keyword: "r", votes: 6, percent: 60 }, { id: 2, name: "Blue", votes: 4, percent: 40 }];

test("poll helpers: template name, clock skew, remaining time and clock text", () => {
    const s = setup({ html: pollHtml() });
    assert.equal(s.I.sporePollTemplateName(), "poll");
    s.win.__sporeTemplateName = "named";
    assert.equal(s.I.sporePollTemplateName(), "named");
    s.win.__sporeTemplateName = "";
    s.doc.getElementById("sporeRoot").remove();
    assert.equal(s.I.sporePollTemplateName(), "");
    const el = s.doc.getElementById("pl");
    const now = s.win.Date.now() / 1000;
    s.I.sporeNotePollClock(el, { server_now: now + 10 });
    assert.equal(el._sporePollSkew, 10);
    s.I.sporeNotePollClock(el, { server_now: now + 10 });
    s.I.sporeNotePollClock(el, null);
    s.I.sporeNotePollClock(null, {});
    assert.equal(s.I.sporePollRemaining(el, { status: "open", ends_at: now + 70, server_now: now + 10 }), 60);
    assert.equal(s.I.sporePollRemaining(el, { status: "open", permanent: true }), null);
    assert.equal(s.I.sporePollRemaining(el, null), null);
    assert.deepEqual([59.2, 61, 3725, -5].map(s.I.sporeFormatPollClock), ["01:00", "01:01", "1:02:05", "00:00"]);
    assert.equal(s.I.sporePollAnimClass("Slide Vertical"), "slide_vertical");
    assert.equal(s.I.sporePollAnimClass("vertical"), "slide_vertical");
    assert.equal(s.I.sporePollAnimClass("fade"), "fade");
    assert.equal(s.I.sporePollAnimClass("none"), "none");
    assert.equal(s.I.sporePollAnimClass(null), "slide_horizontal");
});

test("poll config, look, meta text and options", () => {
    const s = setup({ html: pollHtml('data-spore-poll-style="cards" data-spore-poll-bar-height="x" data-spore-poll-winner-fx="pulse" data-spore-poll-rank="1" data-spore-poll-title="Pick"') });
    const el = s.doc.getElementById("pl");
    const cfg = s.I.sporePollConfig(el);
    assert.equal(cfg.style, "cards");
    assert.equal(cfg.showBars, true);
    assert.equal(cfg.bar2, cfg.bar);
    s.I.sporePollApplyLook(el, cfg, "ended");
    assert.ok(el.classList.contains("is-style-cards"));
    assert.ok(el.classList.contains("fx-pulse"));
    assert.ok(el.classList.contains("is-ended"));
    assert.equal(el.style.getPropertyValue("--sp-barh"), "12px");
    assert.equal(el.querySelector(".spore-poll-title").textContent, "Pick");
    assert.equal(s.I.sporePollMeta(OPTS[0], cfg), "60%", "cards show only the share");
    assert.equal(s.I.sporePollMeta({ votes: 2 }, Object.assign({}, cfg, { style: "bars", showPercent: false })), "2");
    assert.equal(s.I.sporePollMeta(null, Object.assign({}, cfg, { style: "bars" })), "0 · 0%");
    const opt = s.I.sporePollMakeOption(OPTS[0], Object.assign({}, cfg, { style: "bars" }), 1);
    assert.ok(opt.querySelector(".spore-poll-rank"));
    s.I.sporePollUpdateOption(opt, OPTS[0], Object.assign({}, cfg, { style: "bars" }), 6, "open");
    assert.ok(opt.classList.contains("is-leader"));
    assert.equal(opt.querySelector(".spore-poll-kw").textContent, "r");
    assert.equal(opt.querySelector(".spore-poll-bar-fill").style.getPropertyValue("--sp-fill"), "100%");
    s.I.sporePollUpdateOption(opt, { winner: true }, Object.assign({}, cfg, { showCounts: false, showPercent: false }), 0, "ended");
    assert.ok(opt.classList.contains("is-winner"));
    assert.equal(opt.querySelector(".spore-poll-meta").hidden, true);
    const plainOpt = s.I.sporePollMakeOption({ name: "N" }, { showRank: false, showKeywords: false, showBars: false, style: "bars" }, 1);
    assert.equal(plainOpt.getAttribute("data-option-id"), "N");
    s.I.sporePollUpdateOption(plainOpt, null, { showCounts: true, showPercent: true }, 0, "idle");
    const textOnly = setup({ html: pollHtml('data-spore-poll-display="text" data-spore-poll-style="weird"') });
    assert.equal(textOnly.I.sporePollConfig(textOnly.doc.getElementById("pl")).showBars, false);
});

test("an open poll paints options, timer chip, bar and footer; votes update in place", () => {
    const s = setup({ html: pollHtml('data-spore-poll-foot-text="Type the keyword" data-spore-poll-font-size="20" data-spore-poll-color="red" data-spore-poll-weight="700" data-spore-poll-bg="black"') });
    const el = s.doc.getElementById("pl");
    el._rect = { width: 400, height: 300 };
    const now = s.win.Date.now() / 1000;
    s.win.sporeInitWidgets();
    assert.equal(el.style.display, "none", "idle polls are hidden");
    assert.deepEqual(plain(s.socket.emitted.find((e) => e[0] === "poll_request_state")), ["poll_request_state", { template: "poll" }]);
    s.socket._recv("poll_state", { template: "other", status: "open", options: OPTS });
    assert.equal(el.style.display, "none", "other templates' polls are ignored");
    const open = { template: "poll", status: "open", ends_at: now + 30, duration_seconds: 60, total_votes: 10, options: OPTS };
    s.socket._recv("poll_state", open);
    assert.equal(el.style.display, "");
    assert.equal(el.style.fontSize, "20px");
    assert.deepEqual(el.querySelectorAll(".spore-poll-name").map((n) => n.textContent), ["Red", "Blue"]);
    assert.equal(el.querySelector(".spore-poll-chip").textContent, "00:30");
    assert.equal(el.querySelector(".spore-poll-timer-fill").style.width, "50%");
    assert.equal(el.querySelector(".spore-poll-foot-text").textContent, "Type the keyword");
    assert.equal(el.querySelector(".spore-poll-total").textContent, "10 votes");
    const firstNode = el.querySelector(".spore-poll-option");
    s.socket._recv("poll_sync", Object.assign({}, open, { total_votes: 1, options: [{ id: 1, name: "Red", votes: 1, percent: 100 }, { id: 2, name: "Blue", votes: 0, percent: 0 }] }));
    assert.equal(el.querySelector(".spore-poll-option"), firstNode, "same options: nodes reused");
    assert.equal(el.querySelector(".spore-poll-total").textContent, "1 vote");
    s.clock.tick(1000);
    assert.equal(el.querySelector(".spore-poll-chip").textContent, "00:29");
    s.socket._recv("poll_state", Object.assign({}, open, { options: [{ id: 3, name: "Green", votes: 2 }] }));
    assert.deepEqual(el.querySelectorAll(".spore-poll-name").map((n) => n.textContent), ["Green"]);
});

test("a poll running on Twitch hides the #keywords and the footer note", () => {
    const s = setup({ html: pollHtml('data-spore-poll-foot-text="Type a keyword in chat to vote" data-spore-poll-total="false"') });
    const el = s.doc.getElementById("pl");
    el._rect = { width: 400, height: 300 };
    s.I.sporeBindPoll(el, false);
    const open = { template: "poll", status: "open", total_votes: 10, options: OPTS };
    s.socket._recv("poll_state", Object.assign({}, open, { twitch_poll: true }));
    assert.equal(el.querySelectorAll(".spore-poll-kw").length, 0);
    assert.equal(el.querySelector(".spore-poll-foot-text").textContent, "");
    assert.equal(el.querySelector(".spore-poll-foot").hidden, true);
    s.socket._recv("poll_state", open);
    assert.equal(el.querySelector(".spore-poll-kw").textContent, "r", "a chat poll shows them again");
    assert.equal(el.querySelector(".spore-poll-foot-text").textContent, "Type a keyword in chat to vote");
    assert.equal(el.querySelector(".spore-poll-foot").hidden, false);
});

test("ended polls: winner-only, chip text, autohide after the winner shows, poll_result output", () => {
    const s = setup({ html: pollHtml('data-spore-poll-winner-mode="winner_only" data-spore-poll-autohide="5"') });
    const el = s.doc.getElementById("pl");
    el._rect = { width: 400, height: 300 };
    s.I.sporeBindPoll(el, false);
    const now = s.win.Date.now() / 1000;
    s.socket._recv("poll_ended", { template: "poll", status: "ended", ended_at: now - 1, options: [{ id: 1, name: "Red", votes: 6, winner: true }, { id: 2, name: "Blue", votes: 4 }], winners: ["Red"], total_votes: 10 });
    assert.deepEqual(el.querySelectorAll(".spore-poll-name").map((n) => n.textContent), ["Red"]);
    assert.equal(el.querySelector(".spore-poll-chip").textContent, "Poll closed");
    assert.ok(el.querySelector(".spore-poll-option").classList.contains("is-winner"));
    assert.deepEqual(plain(s.socket.emitted.find((e) => e[0] === "poll_result"))[1].winners, ["Red"]);
    s.clock.tick(4000);
    assert.equal(el.style.display, "none", "hidden once the autohide time has passed");
    s.socket._recv("poll_state", { template: "poll", status: "ended", ended_at: now - 100, options: [] });
    assert.equal(el.style.display, "none", "an old result is not shown again");
    s.socket._recv("poll_state", { template: "poll", status: "ended", options: [] });
    s.socket._recv("poll_ended", { template: "other" });
    s.socket._recv("poll_ended", null);
    s.socket._recv("poll_state", { template: "poll", status: "open", options: OPTS, permanent: true });
    assert.equal(el.querySelector(".spore-poll-chip").textContent, "Live");
    assert.equal(el.querySelector(".spore-poll-timer").hidden, true);
});

test("feed-driven polls only announce results; start-hidden polls animate in and out", () => {
    const s = setup({ html: pollHtml('data-spore-hidden="true"') });
    const shown = [];
    s.win.sporeShow = (id) => { shown.push(["show", id]); s.doc.getElementById(id).removeAttribute("data-spore-hidden"); };
    s.win.sporeHide = (id) => { shown.push(["hide", id]); s.doc.getElementById(id).setAttribute("data-spore-hidden", "true"); };
    const el = s.doc.getElementById("pl");
    s.I.sporeBindPoll(el, true);
    s.I.sporeBindPoll(el, true);
    s.socket._recv("poll_state", { template: "poll", status: "open", options: OPTS });
    assert.deepEqual(shown, [], "feed-driven: poll_state is the feed's job");
    s.I.sporePaintPoll(el, { template: "poll", status: "open", options: OPTS });
    s.I.sporePaintPoll(el, { status: "idle" });
    assert.deepEqual(shown, [["show", "pl"], ["hide", "pl"]]);
    s.I.sporePaintPoll(null);
    s.I.sporePaintPoll(el);
    const noSock = setup({ socket: false, html: pollHtml() });
    noSock.I.sporeBindPoll(noSock.doc.getElementById("pl"), false);
});

test("poll pages: fitting, max per page, cards layout and the rotator", () => {
    const s = setup({ html: pollHtml('data-spore-poll-max="2" data-spore-poll-rotator="1" data-spore-poll-rotator-seconds="2" data-spore-poll-rotator-anim="fade" data-spore-poll-rank="1" data-spore-poll-gap="-3"') });
    const el = s.doc.getElementById("pl");
    el._rect = { width: 400, height: 300 };
    const many = [1, 2, 3, 4, 5].map((i) => ({ id: i, name: "O" + i, votes: i }));
    s.I.sporePaintPoll(el, { template: "poll", status: "open", options: many });
    assert.deepEqual(el.querySelectorAll(".spore-poll-page:not(.is-exiting) .spore-poll-name").map((n) => n.textContent), ["O1", "O2"]);
    s.clock.tick(2000);
    assert.deepEqual(el.querySelectorAll(".spore-poll-page:not(.is-exiting) .spore-poll-name").map((n) => n.textContent), ["O3", "O4"]);
    assert.ok(el.querySelector(".spore-poll-page.is-exiting.is-exit-fade"));
    assert.ok(el.querySelector(".spore-poll-page.is-fade"));
    assert.equal(el.querySelector(".spore-poll-page:not(.is-exiting) .spore-poll-rank").textContent, "3");
    s.clock.tick(500);
    assert.equal(el.querySelectorAll(".spore-poll-page").length, 1, "the old page is removed after its animation");
    s.clock.tick(4000);
    assert.deepEqual(el.querySelectorAll(".spore-poll-name").map((n) => n.textContent), ["O1", "O2"], "wraps around");
    s.I.sporePaintPoll(el, { template: "poll", status: "open", options: many.slice(0, 2) });
    assert.equal(el._sporePollRotKey, "", "rotator stops when everything fits");
    const c = setup({ html: pollHtml('data-spore-poll-style="cards" data-spore-poll-max="0" data-spore-poll-rotator-seconds="0" data-spore-poll-rotator-anim-ms="-1"') });
    const ce = c.doc.getElementById("pl");
    ce._rect = { width: 300, height: 100 };
    c.I.sporePaintPoll(ce, { template: "poll", status: "open", options: many });
    assert.ok(ce.querySelector(".spore-poll-page.is-horizontal"));
    assert.equal(c.I.sporePollFitCount(ce, ce.querySelector(".spore-poll-options"), c.doc.createElement("div"), 0, false, 0), 100, "1px rows in a 100px box");
    assert.equal(c.I.sporePollFitCount(c.doc.createElement("div"), ce.querySelector(".spore-poll-options"), c.doc.createElement("div"), 0, true, 0), 1, "never less than one");
    const nohost = setup({ html: '<div id="x"></div>' });
    nohost.I.sporePaintPoll(nohost.doc.getElementById("x"), { status: "open", options: [] });
    nohost.I.sporePollPaintFoot(nohost.doc.getElementById("x"), {}, {});
});

/* ------------------------------------------------------------------ confetti */

test("confetti config and pieces from each origin", () => {
    const s = setup({ html: '<div id="c" data-spore-confetti-count="99999" data-spore-confetti-colors="red, blue\ngreen" data-spore-confetti-size="x"></div>' });
    const cfg = plain(s.I.sporeConfettiConfig(s.doc.getElementById("c")));
    assert.equal(cfg.count, 2000);
    assert.equal(cfg.size, 10);
    assert.deepEqual(cfg.colors, ["red", "blue", "green"]);
    assert.equal(s.I.sporeConfettiConfig(s.doc.createElement("div")).colors.length, 6);
    for (const origin of ["top", "center", "sides"]) {
        const p = s.I.sporeConfettiPiece(Object.assign({}, cfg, { origin }), 100, 50, true);
        assert.ok(Number.isFinite(p.vx) && Number.isFinite(p.vy), origin);
    }
    assert.equal(s.I.sporeConfettiPiece(Object.assign({}, cfg, { origin: "sides" }), 100, 50, false).x, 0);
});

test("confetti bursts draw on the canvas until every piece is gone", () => {
    const s = setup({ html: '<div id="c" data-spore-confetti-count="20" data-spore-confetti-duration="0.5"><canvas class="spore-confetti-canvas"></canvas></div><div id="nocanvas"></div>' });
    const el = s.doc.getElementById("c");
    el._rect = { width: 200, height: 100 };
    s.win.sporeConfetti("c");
    s.win.sporeConfetti("c");
    s.win.sporeConfetti("missing");
    s.win.sporeConfetti("nocanvas");
    assert.equal(el._sporeConfetti.spawns.length, 2);
    s.clock.tick(200);
    assert.ok(el._sporeConfetti.pieces.length > 0);
    const canvas = el.querySelector("canvas");
    assert.equal(canvas.width, 200);
    s.clock.tick(10000);
    assert.equal(el._sporeConfetti.running, false);
    assert.equal(el._sporeConfetti.pieces.length, 0);
    s.doc.hidden = true;
    s.win.requestAnimationFrame = undefined;
    s.win.sporeConfetti("c");
    s.clock.tick(10000);
    assert.equal(el._sporeConfetti.running, false, "timer fallback when frames are paused");
});

/* ------------------------------------------------------------------ widget init */

test("sporeInitWidgets wires lists, wheels, now playing, QR, polls, embeds, stat cards and feeds", () => {
    const s = setup({ html:
        '<div class="spore-element" data-spore-type="text">a [[b]]</div>' + listHtml() +
        wheelHtml('data-spore-wheel-source="giveaway" data-spore-wheel-ms="10" data-spore-wheel-click="off"') +
        '<div id="np" data-spore-type="now_playing"><div class="spore-np-title"></div></div>' +
        '<div id="np2" data-spore-type="now_playing"><div class="spore-np-title"></div></div>' +
        '<div id="q" data-spore-type="qr"><div class="spore-qr-host"></div></div>' +
        '<div id="em" data-spore-type="embed" data-spore-embed-url="u"><iframe class="spore-embed-frame"></iframe></div>' });
    s.win.__sporeFeeds = [{ enabled: true, elementId: "np2", target: { id: "repaint" }, source: { kind: "event", events: [] } }];
    s.win.sporeInitWidgets();
    assert.ok(s.doc.querySelector(".spore-accent"));
    assert.equal(s.doc.getElementById("np").querySelector(".spore-np-title").textContent, "Not playing");
    s.socket._recv("spotify_data_update", { track_name: "Live" });
    assert.equal(s.doc.getElementById("np").querySelector(".spore-np-title").textContent, "Live");
    assert.equal(s.doc.getElementById("np2").querySelector(".spore-np-title").textContent, "Not playing", "feed-driven now playing is left alone");
    assert.equal(s.doc.querySelector("#em iframe").getAttribute("src"), "u");
    s.socket._recv("giveaway_winner", { pool_entries: ["a", "b", "c"], winners: ["b"] });
    s.clock.tick(500);
    assert.equal(s.doc.getElementById("w").getAttribute("data-spore-wheel-last"), "1");
    s.socket._recv("giveaway_winner", null);
    s.socket._recv("next_alert", { username: "listed" });
    assert.equal(s.doc.querySelector(".spore-list-row").textContent, "listed");
    const compiled = setup({ html: listHtml() + wheelHtml('data-spore-wheel-source="giveaway"') });
    compiled.win.__sporeFeedsCompiled = true;
    compiled.win.sporeInitWidgets();
    assert.equal(compiled.doc.getElementById("l").getAttribute("data-spore-list-bound"), null);
    const noSock = setup({ socket: false, html: '<div id="np" data-spore-type="now_playing"></div>' });
    noSock.win.sporeInitWidgets();
});

/* ------------------------------------------------------------------ feeds: rules and filters */

test("sporeFeedGet, sporeFeedText and sporeFeedList", () => {
    const { I } = setup();
    assert.equal(I.sporeFeedGet({ "a.b": 1, a: { b: 2 } }, "a.b"), 1);
    assert.equal(I.sporeFeedGet({ a: { b: [5, 6] } }, "a.b.1"), 6);
    assert.equal(I.sporeFeedGet({ a: null }, "a.b"), undefined);
    assert.equal(I.sporeFeedGet(null, "a"), undefined);
    assert.equal(I.sporeFeedGet({}, ""), undefined);
    assert.equal(I.sporeFeedText(null), "");
    assert.equal(I.sporeFeedText(["a", 1, null]), "a, 1, ");
    assert.equal(I.sporeFeedText([{ a: 1 }]), '[{"a":1}]');
    const cyc = {}; cyc.self = cyc;
    assert.equal(I.sporeFeedText(cyc), "[object Object]");
    assert.equal(I.sporeFeedText(5), "5");
    assert.deepEqual(plain(I.sporeFeedList(" A, b\n\n c ")), ["a", "b", "c"]);
    assert.deepEqual(plain(I.sporeFeedList(null)), []);
});

test("sporeFeedRule supports every operator", () => {
    const { I } = setup();
    const p = { n: 5, s: "Hello World", list: ["Alice", "Bob"], empty: [], blank: "" };
    const R = (field, op, value) => I.sporeFeedRule({ field, op, value }, p);
    assert.equal(R("n", "eq", "5.0"), true);
    assert.equal(R("s", undefined, "hello world"), true);
    assert.equal(R("n", "ne", 4), true);
    assert.equal(R("s", "ne", "hello world"), false);
    assert.equal(R("s", "contains", "WORLD"), true);
    assert.equal(R("list", "contains", "bob"), true);
    assert.equal(R("list", "not_contains", "carol"), true);
    assert.equal(R("s", "not_contains", "xyz"), true);
    assert.equal(R("s", "starts_with", "hel"), true);
    assert.equal(R("s", "ends_with", "WORLD"), true);
    assert.equal(R("s", "ends_with", ""), true);
    assert.equal(R("s", "regex", "^h.*d$"), true);
    assert.equal(R("s", "regex", "("), false);
    assert.equal(R("n", "gt", 4), true);
    assert.equal(R("n", "gte", 5), true);
    assert.equal(R("n", "lt", 6), true);
    assert.equal(R("n", "lte", 4), false);
    assert.equal(R("blank", "gt", 0), false);
    assert.equal(R("n", "between", "1,10"), true);
    assert.equal(R("n", "between", "6"), false);
    assert.equal(R("s", "between", "1,2"), false);
    assert.equal(R("s", "in_list", "a, hello world"), true);
    assert.equal(R("s", "not_in_list", "a"), true);
    assert.equal(R("empty", "empty"), true);
    assert.equal(R("missing", "empty"), true);
    assert.equal(R("n", "not_empty"), true);
    assert.equal(R("n", "unknown_op"), true);
    assert.equal(I.sporeFeedRule({ field: "n", op: "eq" }, p), false, "missing value compares to ''");
});

test("sporeFeedFilterPasses: type, tier, rules all/any, allow/block lists", () => {
    const { I } = setup();
    const F = I.sporeFeedFilterPasses;
    assert.equal(F(null, null, null), true);
    assert.equal(F({ alert_type: "bits" }, { alert_type: "sub" }), false);
    assert.equal(F({ alert_type: "Any" }, {}), true);
    assert.equal(F({ tier: "2" }, { tier: 1000 }), false);
    assert.equal(F({ tier: "any" }, {}), true);
    const rules = [{ field: "n", op: "gt", value: 5 }, { field: "s", op: "eq", value: "x" }];
    assert.equal(F({ rules }, { n: 9, s: "x" }), true);
    assert.equal(F({ rules }, { n: 9, s: "y" }), false);
    assert.equal(F({ rules, match: "any" }, { n: 9, s: "y" }), true);
    assert.equal(F({ rules, match: "any" }, { n: 1, s: "y" }), false);
    assert.equal(F({ users_allow: "ann, bob" }, { username: "Bob" }), true);
    assert.equal(F({ users_allow: "ann" }, { username: "Bob" }), false);
    assert.equal(F({ users_block: "bob" }, { username: "BOB" }), false);
    assert.equal(F({ users_allow: "x" }, {}), false);
});

test("sporeFeedFilterPasses rate limits: skip first, cooldown, max per minute, dedupe", () => {
    const s = setup();
    const F = s.I.sporeFeedFilterPasses;
    const st = {};
    assert.deepEqual([1, 2, 3].map(() => F({ skip_first: 2 }, {}, st)), [false, false, true]);
    const cd = {};
    assert.equal(F({ cooldown_ms: 1000 }, {}, cd), true);
    assert.equal(F({ cooldown_ms: 1000 }, {}, cd), false);
    s.clock.tick(1000);
    assert.equal(F({ cooldown_ms: 1000 }, {}, cd), true);
    const mpm = {};
    assert.deepEqual([1, 2, 3].map(() => F({ max_per_minute: 2 }, {}, mpm)), [true, true, false]);
    s.clock.tick(60000);
    assert.equal(F({ max_per_minute: 2 }, {}, mpm), true);
    const dd = {};
    assert.equal(F({ dedupe_ms: 500 }, { a: 1 }, dd), true);
    assert.equal(F({ dedupe_ms: 500 }, { a: 1 }, dd), false);
    assert.equal(F({ dedupe_ms: 500 }, { a: 2 }, dd), true);
    s.clock.tick(500);
    assert.equal(F({ dedupe_ms: 500 }, { a: 1 }, dd), true);
});

/* ------------------------------------------------------------------ feeds: modifiers, render, item */

test("sporeFeedMod formats numbers and text", () => {
    const { I } = setup();
    const M = I.sporeFeedMod;
    assert.equal(M(1234567, "number"), "1,234,567");
    assert.equal(M("x", "number"), "x");
    assert.equal(M("2.6", "int"), "3");
    assert.equal(M("x", "int"), "x");
    assert.equal(M(3.14159, "decimals:2"), "3.14");
    assert.equal(M(3.6, "decimals"), "4");
    assert.equal(M("x", "decimals:1"), "x");
    assert.equal(M(0.1234, "percent"), "12.3%");
    assert.equal(M("x", "percent"), "x");
    assert.deepEqual([999, 1500, 2000000, 3500000000, "x"].map((v) => M(v, "compact")), ["999", "1.5K", "2M", "3.5B", "x"]);
    assert.equal(M(125, "duration"), "2:05");
    assert.equal(M(-5, "duration"), "0:00");
    assert.equal(M("x", "duration"), "x");
    assert.deepEqual([1, 2, 3, 4, 11, 12, 13, 21, 102].map((v) => M(v, "ordinal")), ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "102nd"]);
    assert.equal(M("x", "ordinal"), "x");
    assert.equal(M("aBc", "upper"), "ABC");
    assert.equal(M("aBc", "lower"), "abc");
    assert.equal(M("hello big world", "title"), "Hello Big World");
    assert.equal(M("  t  ", "trim"), "t");
    assert.equal(M("abcdef", "truncate:4"), "abc…");
    assert.equal(M("abc", "truncate:4"), "abc");
    assert.equal(M("", "default:none"), "none");
    assert.equal(M("v", "default:none"), "v");
    assert.equal(M(["a", "b"], "join"), "a, b");
    assert.equal(M(["a", "b"], "join: / "), "a / b");
    assert.equal(M(["a", "b"], "count"), "2");
    assert.equal(M(["a", "b"], "upper"), "A, B");
    assert.equal(M("a,b,c", "count"), "3");
    assert.equal(M("", "count"), "0");
    assert.equal(M("s", "join"), "s");
    assert.equal(M(1, "plural:entry,entries"), "1 entry");
    assert.equal(M(5, "plural:entry,entries"), "5 entries");
    assert.equal(M(2, "plural:win"), "2 wins");
    assert.equal(M("x", "plural:a"), "x");
    assert.equal(M(null, "mystery"), "");
});

test("sporeFeedRender fills {field|mod|mod} placeholders", () => {
    const { win } = setup();
    const R = win.sporeFeedRender;
    assert.equal(R("{user.name|upper} gave {amount|number} ({missing})", { user: { name: "ann" }, amount: 1500 }), "ANN gave 1,500 ()");
    assert.equal(R("{names} / {names|count} / {obj}", { names: ["a", "b"], obj: { x: 1 } }), 'a, b / 2 / {"x":1}');
    assert.equal(R("{v||default:z}", { v: "" }), "z");
    assert.equal(R(null, {}), "");
});

test("sporeFeedItem maps text and value fields, decimals, template, prefix/suffix and fallback", () => {
    const { win } = setup();
    const I = (mapping, payload, vk) => plain(win.sporeFeedItem({ mapping }, payload, vk));
    assert.equal(I({}, { username: "ann", amount: 5 }).text, "ann");
    assert.equal(I({}, { amount: 5 }).text, "5");
    assert.equal(I({}, { amount: 5 }, true).text, "5");
    assert.equal(I({}, {}, true).text, "");
    assert.equal(I({ text_field: "who.list", value_field: "pts", decimals: 1 }, { who: { list: ["a", "b"] }, pts: "2" }).text, "a, b");
    assert.equal(I({ value_field: "pts", decimals: "2" }, { pts: "2" }, true).text, "2.00");
    assert.equal(I({ decimals: "x" }, { value: "2.6" }, true).text, "3");
    assert.equal(I({ template: "{username} x{value}", prefix: "[", suffix: "]" }, { username: "a", value: 2 }).text, "[a x2]");
    assert.equal(I({ fallback: "nobody" }, {}).text, "nobody");
    assert.equal(I({ text_field: "nope", value_field: "nope" }, {}).username, "");
    assert.equal(win.sporeFeedItem({}, null).text, "");
});

/* ------------------------------------------------------------------ feeds: targets */

function feedSetup(html, feed) {
    const s = setup({ html });
    s.feed = Object.assign({ id: "f1", enabled: true, elementId: "e", source: { kind: "event", events: ["ev"] }, filters: {}, mapping: {}, target: { id: "set_text", options: {} } }, feed);
    s.fire = (payload, vk) => s.win.sporeFeedFire(s.feed, payload, vk);
    return s;
}

test("feed targets: list add/clear/replace and confetti", () => {
    const s = feedSetup(listHtml().replace('id="l"', 'id="e"'), { target: { id: "list_add" } });
    s.fire({ username: "a" });
    s.fire({});
    assert.equal(s.doc.querySelectorAll(".spore-list-row").length, 1);
    s.feed.target = { id: "list_replace", options: { items_field: "names" } };
    s.fire({ names: ["x", "y"] });
    assert.deepEqual(s.doc.querySelectorAll(".spore-list-row").map((r) => r.textContent), ["x", "y"]);
    s.feed.target = { id: "list_replace" };
    s.fire({ pool_entries: "not a list" });
    assert.equal(s.doc.querySelectorAll(".spore-list-row").length, 0);
    s.feed.target = { id: "list_clear" };
    s.fire({});
    s.feed.target = { id: "confetti_burst" };
    s.fire({});
});

test("feed targets: wheel spin with segments and landing, add segment", () => {
    const s = feedSetup(wheelHtml('data-spore-wheel-ms="10" data-spore-wheel-click="off"').replace('id="w"', 'id="e"'), { target: { id: "wheel_spin", options: { segments_field: "pool", land_field: "winners" } } });
    s.fire({ pool: ["a", "b", "c"], winners: ["c"] });
    s.clock.tick(400);
    const el = s.doc.getElementById("e");
    assert.equal(JSON.parse(el.getAttribute("data-spore-wheel-segments")).length, 3);
    assert.equal(el.getAttribute("data-spore-wheel-last"), "2");
    s.fire({ pool: [], winners: "" });
    s.clock.tick(400);
    s.feed.target = { id: "wheel_spin", options: {} };
    s.fire({});
    s.clock.tick(400);
    s.feed.target = { id: "wheel_add_segment", options: { color: "#123456" } };
    s.fire({ username: "new" });
    s.fire({});
    const segs = JSON.parse(el.getAttribute("data-spore-wheel-segments"));
    assert.deepEqual(segs.at(-1), { label: "new", color: "#123456" });
    s.feed.target = { id: "wheel_add_segment", options: {} };
    s.fire({ username: "auto" });
    assert.ok(JSON.parse(el.getAttribute("data-spore-wheel-segments")).at(-1).color.startsWith("#"));
});

test("feed targets: stat card and progress bar values, max overrides", () => {
    const s = feedSetup('<div id="e" data-spore-type="stat_card"><i class="spore-stat-value"></i></div><div id="bar"><i class="spore-progress-fill"></i></div>', { target: { id: "set_value" }, mapping: { template: "{value} pts" } });
    s.fire({ value: 7 });
    assert.equal(s.doc.querySelector(".spore-stat-value").textContent, "7 pts");
    s.feed.mapping = {};
    s.fire({ value: 8 });
    assert.equal(s.doc.querySelector(".spore-stat-value").textContent, "8");
    s.feed.elementId = "bar";
    s.fire({ value: 30 });
    assert.equal(s.win.__sporeProgressBars.length, 1, "bar registered on first override");
    assert.equal(s.doc.querySelector("#bar .spore-progress-fill").style.width, "30%");
    s.feed.target = { id: "set_max" };
    s.fire({ value: 60 });
    assert.equal(s.doc.querySelector("#bar .spore-progress-fill").style.width, "50%");
});

test("a bar with no counter uses its own max and effect, and its first value is where it starts", () => {
    const s = feedSetup('<div id="e"><i class="spore-progress-fill"></i></div>', { target: { id: "set_value" } });
    const fill = s.doc.querySelector(".spore-progress-fill");
    const reached = () => s.socket.emitted.filter((e) => e[0] === "goal_reached").length;
    const bar = () => ({ elementId: "e", counter_id: "", max_kind: "fixed", max: 500, near_goal_threshold: 80, near_goal_effect: "shimmer" });
    s.win.__sporeProgressBars = [bar()];
    s.I.sporeUpdateAllProgressBars();
    s.fire({ value: 100 });
    assert.equal(fill.style.width, "20%");
    assert.ok(!fill.classList.contains("spore-progress-near-shimmer"));
    s.fire({ value: 400 });
    assert.ok(fill.classList.contains("spore-progress-near-shimmer"));
    assert.equal(reached(), 0);
    s.fire({ value: 500 });
    assert.equal(reached(), 1);
    s.win.__sporeProgressBars = [bar()];
    s.I.sporeUpdateAllProgressBars();
    s.fire({ value: 500 });
    assert.equal(reached(), 1, "a full bar after a refresh isn't a new goal");
});

test("Set the timer shows that time, also above a countdown's start, and runs down from it", () => {
    const run = (spec, value) => {
        const s = feedSetup('<span id="e"></span>', { target: { id: "timer_set" } });
        s.win.__sporeTimers.e = Object.assign({ start_seconds: 300 }, spec);
        s.win.sporeTimerStart("e");
        s.fire({ value });
        s.text = () => s.doc.getElementById("e").textContent;
        s.finished = () => s.socket.emitted.filter((e) => e[0] === "timer_finished").length;
        return s;
    };
    const down = run({ mode: "count_down" }, 60);
    assert.equal(down.text(), "01:00");
    down.clock.tick(59000);
    assert.equal(down.text(), "00:01");
    assert.equal(down.finished(), 0);
    down.clock.tick(1250);
    assert.equal(down.text(), "00:00");
    assert.equal(down.finished(), 1);
    const more = run({ mode: "count_down" }, 600);
    assert.equal(more.text(), "10:00");
    more.clock.tick(1000);
    assert.equal(more.text(), "09:59");
    more.clock.tick(600000);
    assert.equal(more.finished(), 1);
    const zero = run({ mode: "count_down" }, 0);
    assert.equal(zero.text(), "00:00");
    zero.clock.tick(250);
    assert.equal(zero.finished(), 1);
    const up = run({ mode: "count_up", limit_seconds: 90 }, 60);
    assert.equal(up.text(), "01:00");
    up.clock.tick(31000);
    assert.equal(up.text(), "01:30");
    assert.equal(up.finished(), 1);
});

test("feed targets: counters (by element id or element mapping) with item value or explicit delta", () => {
    const s = feedSetup('<span id="e"></span>', { target: { id: "counter_increment" } });
    s.win.__sporeCounterMeta.c = { elementId: "e", initial_value: 0 };
    s.fire({ amount: 5 });
    assert.equal(s.win.__sporeCounters.c, 5);
    s.feed.target = { id: "counter_decrement", options: { delta: { kind: "fixed", value: 2 } } };
    s.fire({});
    assert.equal(s.win.__sporeCounters.c, 3);
    s.feed.target = { id: "counter_set" };
    s.fire({ value: 40 });
    assert.equal(s.win.__sporeCounters.c, 40);
    s.feed.target = { id: "counter_reset" };
    s.fire({});
    assert.equal(s.win.__sporeCounters.c, 0);
    s.feed.target = { id: "counter_increment" };
    s.fire({ value: "abc" });
    assert.equal(s.win.__sporeCounters.c, 1, "non-numeric values count as 1");
    s.win.__sporeCounterMeta = {};
    s.win.__sporeCounterMeta.e = { initial_value: 0 };
    s.fire({});
    assert.equal(s.win.__sporeCounters.e, 1, "falls back to the element id");
    s.I.sporeFeedCounterOp(null, "increment", {}, {});
    s.win.__sporeLastPayload.event = undefined;
    s.I.sporeFeedCounterOp(s.doc.getElementById("e"), "increment", { value: "" }, null);
});

test("feed targets: set_text through a feed-driven data display or plain text", () => {
    const s = feedSetup('<span id="e"></span><span id="d"></span>', { mapping: { template: "{username}!" } });
    s.fire({ username: "a" });
    assert.equal(s.doc.getElementById("e").textContent, "a!");
    s.win.sporeSetText = undefined;
    s.fire({ username: "b" });
    assert.equal(s.doc.getElementById("e").textContent, "b!");
    s.win.sporePatchSetText();
    s.win.__sporeDataDisplays.push({ elementId: "d", feed: true, format: "{value} k" });
    s.feed.elementId = "d";
    s.feed.mapping = {};
    s.fire({ value: 3 }, true);
    assert.equal(s.doc.getElementById("d").textContent, "3 k");
    s.fire({ value: "" }, true);
    s.feed.mapping = { template: "T{value}" };
    s.fire({ value: 4 }, true);
    assert.equal(s.doc.getElementById("d").textContent, "T4");
});

test("feed targets: timers, media, QR and embed", () => {
    const s = feedSetup('<span id="e"></span><img id="img"><video id="vid"><source></video><audio id="aud"></audio><div id="wrap"><img><video><source></video></div><div id="wrap2"><audio></audio></div>', { target: { id: "timer_start" } });
    s.win.__sporeTimers.e = { duration_seconds: 30 };
    s.fire({});
    assert.equal(s.win.__sporeTimers.e.running, true);
    s.feed.target = { id: "timer_pause" };
    s.fire({});
    assert.equal(s.win.__sporeTimers.e.running, false);
    s.feed.target = { id: "timer_set" };
    s.fire({ value: 12 });
    assert.equal(s.doc.getElementById("e").textContent, "00:12");
    s.win.__sporeTimers.e.running = true;
    s.fire({ value: 1 });
    assert.ok(s.win.__sporeTimers.e.started_at != null);
    s.feed.target = { id: "timer_reset" };
    s.fire({});
    s.feed.elementId = "img";
    s.feed.target = { id: "timer_set" };
    s.fire({ value: 1 });
    s.feed.target = { id: "set_src" };
    s.fire({ username: "a.png" });
    assert.equal(s.doc.getElementById("img").getAttribute("src"), "a.png");
    for (const id of ["vid", "aud", "wrap", "wrap2"]) { s.feed.elementId = id; s.fire({ username: id + ".mp4" }); }
    assert.equal(s.doc.querySelector("#vid source").getAttribute("src"), "vid.mp4");
    assert.equal(s.doc.getElementById("aud").getAttribute("src"), "aud.mp4");
    assert.equal(s.doc.querySelector("#wrap img").getAttribute("src"), "wrap.mp4");
    assert.equal(s.doc.querySelector("#wrap source").getAttribute("src"), "wrap.mp4");
    assert.equal(s.doc.querySelector("#wrap2 audio").getAttribute("src"), "wrap2.mp4");
    s.doc.getElementById("aud").load = () => { throw new Error("x"); };
    s.feed.elementId = "aud";
    s.fire({ username: "z" });
    s.I.sporeFeedSetMedia(null, "x");
    s.feed.target = { id: "play_media", options: { volume: 0.5 } };
    s.fire({});
    const played = [];
    s.win.sporePlayMediaAudio = (id, over) => played.push([id, plain(over)]);
    s.fire({});
    s.feed.target = { id: "play_media", options: { volume: "" } };
    s.fire({});
    assert.deepEqual(played, [["aud", { volume: 0.5 }], ["aud", {}]]);
    const q = feedSetup('<div id="e"><div class="spore-qr-host"></div></div>', { target: { id: "set_qr_text" } });
    q.fire({ username: "hello" });
    assert.equal(q.doc.getElementById("e").getAttribute("data-spore-qr-text"), "hello");
    const em = feedSetup('<div id="e"><iframe class="spore-embed-frame" src="old"></iframe></div>', { target: { id: "set_embed_url" } });
    em.fire({ username: "https://new" });
    assert.equal(em.doc.querySelector("iframe").getAttribute("src"), "https://new");
    em.fire({});
    assert.equal(em.doc.querySelector("iframe").getAttribute("src"), "https://new");
});

test("feed targets: repaint polls/now playing, visibility, flash class and styles", () => {
    const s = feedSetup(pollHtml().replace('id="pl"', 'id="e"') + '<div id="np" data-spore-type="now_playing"><div class="spore-np-title"></div></div>', { target: { id: "repaint" } });
    s.doc.getElementById("e")._rect = { width: 400, height: 300 };
    s.fire({ template: "other", status: "open", options: OPTS });
    assert.equal(s.doc.querySelectorAll(".spore-poll-option").length, 0);
    s.fire({ template: "poll", status: "open", options: OPTS });
    assert.equal(s.doc.querySelectorAll(".spore-poll-option").length, 2);
    s.feed.elementId = "np";
    s.fire({ track_name: "T" });
    assert.equal(s.doc.querySelector(".spore-np-title").textContent, "T");
    s.feed.elementId = "e";
    s.doc.getElementById("e").setAttribute("data-spore-type", "other");
    s.fire({});
    for (const [target, hidden] of [["hide", true], ["show", false], ["toggle", true], ["toggle", false]]) {
        s.feed.target = { id: target };
        s.fire({});
        assert.equal(s.doc.getElementById("e").hasAttribute("data-spore-hidden"), hidden, target);
    }
    s.feed.target = { id: "show_for", options: { seconds: 2 } };
    s.fire({});
    s.fire({});
    s.clock.tick(2000);
    assert.equal(s.doc.getElementById("e").getAttribute("data-spore-hidden"), "true");
    const shown = [];
    s.win.sporeShow = (id) => shown.push(["show", id]);
    s.win.sporeHide = (id) => shown.push(["hide", id]);
    s.feed.target = { id: "show" };
    s.fire({});
    s.feed.target = { id: "hide" };
    s.fire({});
    assert.deepEqual(shown, [["show", "e"], ["hide", "e"]]);
    s.feed.target = { id: "flash_class", options: { class_name: "pop<x>", duration_ms: 100 } };
    s.fire({});
    assert.ok(s.doc.getElementById("e").classList.contains("popx"));
    s.clock.tick(100);
    assert.ok(!s.doc.getElementById("e").classList.contains("popx"));
    s.feed.target = { id: "flash_class", options: { class_name: "!!!" } };
    s.fire({});
    s.feed.target = { id: "flash_class", options: {} };
    s.fire({});
    assert.ok(s.doc.getElementById("e").classList.contains("sporePop"));
    const el = s.doc.getElementById("e");
    for (const [prop, val, key, want] of [["background_color", "red", "background", "red"], ["color", "blue", "color", "blue"], ["border_color", "green", "borderColor", "green"], ["opacity", "0.5", "opacity", "0.5"], ["font_size", "20", "fontSize", "20px"], ["font_size", "2em", "fontSize", "2em"]]) {
        s.feed.target = { id: "set_style", options: { property: prop, fixed: val } };
        s.fire({});
        assert.equal(el.style[key], want, prop);
    }
    s.feed.target = { id: "set_style", options: {} };
    s.fire({ username: "purple" });
    assert.equal(el.style.background, "purple");
    s.fire({});
    s.feed.target = { id: "set_style", options: { property: "unknown", fixed: "x" } };
    s.fire({});
});

test("feed fire: disabled, unknown target, missing element, handler errors, split rows and delay", () => {
    const s = feedSetup(listHtml().replace('id="l"', 'id="e"'), { target: { id: "list_add" }, mapping: { split_field: "names" }, timing: { delay_ms: 100 } });
    s.fire({ names: ["a", { username: "b" }] });
    assert.equal(s.doc.querySelectorAll(".spore-list-row").length, 0);
    s.clock.tick(100);
    assert.deepEqual(s.doc.querySelectorAll(".spore-list-row").map((r) => r.textContent), ["b", "a"]);
    s.feed.timing = {};
    s.fire({ names: "not a list", username: "c" });
    assert.equal(s.doc.querySelectorAll(".spore-list-row")[0].textContent, "c");
    s.feed.filters = { alert_type: "bits" };
    s.fire({ username: "d" });
    s.feed.enabled = false;
    s.fire({ username: "d" });
    s.feed.enabled = true;
    s.feed.filters = {};
    s.feed.target = { id: "nope" };
    s.fire({});
    s.feed.target = { id: "list_add" };
    s.feed.elementId = "missing";
    s.fire({});
    s.feed.elementId = "e";
    s.feed.target = { id: "timer_set" };
    s.win.__sporeTimers.e = { duration_seconds: 5 };
    s.I.__eval("sporeTimerRender = function () { throw new Error('boom'); }");
    s.fire({ value: 1 });
    assert.ok(s.win.__console.some(([k, a]) => k === "error" && a[0] === "[spore-studio] feed target error"));
    s.feed.target = {};
    s.fire({});
    const vk = feedSetup('<span id="e"></span>', { filters: { rules: [{ field: "value", op: "gt", value: 5 }] } });
    vk.fire({ value: 3 }, true);
    vk.fire({ value: 9 }, true);
    assert.equal(vk.doc.getElementById("e").textContent, "9");
});

/* ------------------------------------------------------------------ feeds: binding */

test("event feeds bind to socket events and skip replays", () => {
    const s = feedSetup('<span id="e"></span>', {});
    s.I.sporeFeedBind(s.feed);
    s.socket._recv("ev", { username: "a" });
    assert.equal(s.doc.getElementById("e").textContent, "a");
    s.socket._recv("ev", { username: "b", is_replay: true });
    s.socket._recv("ev", 42);
    assert.equal(s.doc.getElementById("e").textContent, "42");
    assert.deepEqual(plain(s.win.__sporeLastPayload.event), { value: 42 });
    const n = setup({ socket: false });
    n.I.sporeFeedBind({ source: { kind: "event", events: ["x"] } });
    n.I.sporeFeedBind({ source: { kind: "template_output" } });
    s.I.sporeFeedBind({ source: { kind: "event" } });
    s.I.sporeFeedBind({});
});

test("template_output feeds match event, template and data fields", () => {
    const s = feedSetup('<span id="e"></span>', { source: { kind: "template_output", template_output: { event: "wheel_result", template: "wheel", match: { label: "A" } } } });
    s.I.sporeFeedBind(s.feed);
    s.socket._recv("template_output", { event: "other" });
    s.socket._recv("template_output", { event: "wheel_result", template: "x", data: { label: "A" } });
    s.socket._recv("template_output", { event: "wheel_result", template: "wheel", data: { label: "B" } });
    assert.equal(s.doc.getElementById("e").textContent, "");
    s.socket._recv("template_output", { event: "wheel_result", data: { label: "A", username: "won" } });
    assert.equal(s.doc.getElementById("e").textContent, "won");
    s.socket._recv("template_output", null);
    const any = feedSetup('<span id="e"></span>', { source: { kind: "template_output" } });
    any.I.sporeFeedBind(any.feed);
    any.socket._recv("template_output", { data: "not an object" });
});

test("value feeds refresh on events and timers, only firing on change", () => {
    const s = feedSetup('<span id="e"></span>', { source: { kind: "value", value: { source: "alert.amount" }, refresh_on: ["next_alert"], refresh_ms: 50 } });
    s.I.sporeFeedBind(s.feed);
    assert.equal(s.doc.getElementById("e").textContent, "");
    s.socket._recv("next_alert", { amount: 5 });
    assert.equal(s.doc.getElementById("e").textContent, "5");
    s.win.__setText = [];
    s.clock.tick(100);
    assert.equal(s.win.__setText.length, 0, "unchanged values are not re-applied");
    s.socket._recv("next_alert", null);
    s.win.__sporeFeeds = [s.feed, { source: { kind: "value" }, enabled: false }, { source: { kind: "event" }, enabled: true }];
    s.win.__sporeLastPayload = { event: { amount: 6 } };
    s.I.sporeFeedRefreshAllValues();
    assert.equal(s.doc.getElementById("e").textContent, "6");
    s.win.__sporeFeeds = undefined;
    s.I.sporeFeedRefreshAllValues();
    const t = feedSetup('<span id="e"></span>', { source: { kind: "value", value: {} }, target: { id: "timer_start" } });
    t.win.__sporeTimers.e = { duration_seconds: 9 };
    t.I.sporeFeedRefreshValue(t.feed);
    t.I.sporeFeedRefreshValue(t.feed);
    assert.equal(t.win.__sporeTimers.e.running, true, "timer_start fires even with an unchanged value");
    const nosock = setup({ socket: false, html: '<span id="e"></span>' });
    nosock.I.sporeFeedBind({ id: "x", elementId: "e", enabled: true, source: { kind: "value", value: {} }, target: { id: "set_text" } });
});

test("sporeInitFeeds binds once, polls stats for stats feeds and asks giveaway state on load and reconnect", () => {
    const s = setup({ html: '<span id="e"></span>' });
    s.win.__sporeFeeds = [
        { id: "a", enabled: true, elementId: "e", source: { kind: "value", value: { source: "stats.followers" } }, target: { id: "set_text" } },
        { id: "b", enabled: true, elementId: "e", source: { kind: "event", events: ["giveaway_entry", "giveaway_winner", "next_alert"] }, target: { id: "set_text" } },
        { id: "c", enabled: false, source: { kind: "event", events: ["giveaway_x"] } },
    ];
    s.win.sporeInitFeeds();
    s.win.sporeInitFeeds();
    assert.equal(s.socket.emitted.filter((e) => e[0] === "giveaway_request_state").length, 1);
    assert.equal(s.socket.emitted.filter((e) => e[0] === "get_data").length, 1);
    s.socket._recv("connect");
    assert.equal(s.socket.emitted.filter((e) => e[0] === "giveaway_request_state").length, 2);
    s.clock.tick(15000);
    assert.equal(s.socket.emitted.filter((e) => e[0] === "get_data").length, 2);
    const n = setup({ socket: false });
    n.win.__sporeFeeds = undefined;
    n.win.sporeInitFeeds();
    n.I.sporeRequestFeedState([]);
});

test("Steam feeds ask Mycelian for the latest Steam data on load and on reconnect", () => {
    const s = setup({ html: '<span id="e"></span>' });
    s.I.sporeRequestFeedState([
        { enabled: true, source: { kind: "event", events: ["steam_data_update"] } },
        { enabled: true, source: { kind: "event", events: ["steam_achievement_unlocked"] } },
    ]);
    assert.equal(s.socket.emitted.filter((e) => e[0] === "get_steam_data").length, 1, "asked once for both feeds");
    s.socket._recv("connect");
    assert.equal(s.socket.emitted.filter((e) => e[0] === "get_steam_data").length, 2);
});

/* ------------------------------------------------------------------ transforms */

test("transform helpers: origins, mapping, first number", () => {
    const { I } = setup();
    assert.equal(I.sporeTransformOriginCss("top left"), "left top");
    assert.equal(I.sporeTransformOriginCss("bogus"), "center center");
    assert.equal(I.sporeMapTransform(50, { in_min: 0, in_max: 100, out_min: 1, out_max: 2 }), 1.5);
    assert.equal(I.sporeMapTransform(500, { in_min: 0, in_max: 100, out_min: 1, out_max: 2 }), 2);
    assert.equal(I.sporeMapTransform(-5, { in_min: 0, in_max: 100, out_min: 1, out_max: 2 }), 1);
    assert.equal(I.sporeMapTransform(5, { in_min: 3, in_max: 3 }), 0);
    assert.equal(I.sporeMapTransform("x", {}), 0);
    assert.equal(I.sporeFirstNumber(4), 4);
    assert.equal(I.sporeFirstNumber("7"), 7);
    assert.equal(I.sporeFirstNumber("x"), null);
    assert.equal(I.sporeFirstNumber(null), 0);
    assert.equal(I.sporeFirstNumber({ amount: "", count: "x", delta: 3 }), 3);
    assert.equal(I.sporeFirstNumber({ pts: 9, value: 1 }, "pts"), 9);
    assert.equal(I.sporeFirstNumber({ value: 1 }, "value"), 1);
    assert.equal(I.sporeFirstNumber({}), null);
});

test("transform inputs come from the last event number or a resolved value", () => {
    const s = setup();
    const I = s.I;
    assert.equal(I.sporeResolveTransformInput({ source: { kind: "event", value: { fallback: 4 } } }), 4);
    assert.equal(I.sporeResolveTransformInput({ source: { kind: "event" }, in_min: 2 }), 2);
    assert.equal(I.sporeResolveTransformInput({ source: { kind: "template_output" }, _lastNumber: 9 }), 9);
    s.win.__sporeLastPayload.event = { amount: 30 };
    assert.equal(I.sporeResolveTransformInput({ source: { kind: "value", value: { source: "alert.amount" } } }), 30);
    assert.equal(I.sporeResolveTransformInput({ source: { kind: "value", value: { source: "alert.nope", fallback: 7 } } }), 7);
    assert.equal(I.sporeResolveTransformInput({ source: { kind: "value", value: { source: "alert.nope" } }, in_min: 1 }), 1);
    s.win.__sporeLastPayload = {};
    assert.equal(I.sporeResolveTransformInput({}), undefined);
});

test("sporeComposeTransform combines rules in a fixed order", () => {
    const { I } = setup();
    assert.equal(I.sporeComposeTransform([]), null);
    assert.equal(I.sporeComposeTransform([null, { enabled: false }, { property: "nonsense" }]), null);
    const fixed = (property, n, extra = {}) => Object.assign({ property, source: { kind: "value", value: { kind: "fixed", value: n } }, in_min: 0, in_max: 1, out_min: 0, out_max: 1 }, extra);
    const c = plain(I.sporeComposeTransform([fixed("translate_x", 0.5, { out_max: 20 }), fixed("rotate", 1, { out_max: 90 }), fixed("skew_y", 1, { out_max: 5 }), fixed(undefined, 1, { out_max: 2, origin: "bottom right" })]));
    assert.deepEqual(c, { transform: "translate(10px, 0px) rotate(90deg) skew(0deg, 5deg) scale(2)", origin: "right bottom" });
    assert.deepEqual(plain(I.sporeComposeTransform([fixed("scale", 1)])), { transform: "", origin: "center center" });
});

test("sporeApplyTransforms writes and clears owned transforms on the root and elements", () => {
    const s = setup({ html: '<div id="sporeRoot"></div><div id="a" style="transform: rotate(1deg)"></div>' });
    s.win.sporeApplyTransforms();
    const rule = { property: "scale", source: { kind: "value", value: { source: "counter", source_id: "c" } }, in_min: 0, in_max: 10, out_min: 1, out_max: 2 };
    s.win.__sporeTransforms = { canvas: [rule], elements: { a: [Object.assign({}, rule, { property: "rotate", out_min: 0, out_max: 90 })], missing: [rule] } };
    s.win.__sporeCounters.c = 5;
    s.win.sporeApplyTransforms();
    const root = s.doc.getElementById("sporeRoot");
    assert.equal(root.style.transform, "scale(1.5)");
    assert.equal(root.getAttribute("data-spore-transform-owned"), "1");
    assert.equal(s.doc.getElementById("a").style.transform, "rotate(45deg)");
    s.win.__sporeTransforms = { canvas: [], elements: {} };
    s.win.sporeApplyTransforms();
    assert.equal(root.style.transform, "");
    assert.equal(root.hasAttribute("data-spore-transform-owned"), false);
    s.I.sporeWriteTransform(s.doc.getElementById("a"), null);
    s.I.sporeWriteTransform(null, null);
    s.win.__sporeTransforms = {};
    s.win.sporeApplyTransforms();
});

test("counter changes re-apply transforms", () => {
    const s = setup({ html: '<div id="sporeRoot"></div><span id="cnt"></span>' });
    s.win.__sporeCounterMeta.c = { elementId: "cnt", initial_value: 0 };
    s.win.__sporeTransforms = { canvas: [{ property: "rotate", source: { kind: "value", value: { source: "counter.c" } }, in_min: 0, in_max: 10, out_min: 0, out_max: 100 }] };
    s.win.sporeCounterAdjust("c", "increment", { kind: "fixed", value: 3 });
    assert.equal(s.doc.getElementById("sporeRoot").style.transform, "rotate(30deg)");
});

test("sporeInitTransforms binds event, template_output and value rules once", () => {
    const s = setup({ html: '<div id="sporeRoot"></div><div id="box"></div>' });
    const ev = { property: "scale", value_field: "pts", source: { kind: "event", events: ["bits"] }, in_min: 0, in_max: 100, out_min: 1, out_max: 2 };
    const to = { property: "rotate", source: { kind: "template_output", template_output: { event: "x", template: "t", match: { k: "v" } } }, in_min: 0, in_max: 10, out_min: 0, out_max: 10 };
    const val = { property: "translate_y", source: { kind: "value", value: { source: "stats.followers" }, refresh_on: ["next_alert"], refresh_ms: 50 }, in_min: 0, in_max: 10, out_min: 0, out_max: 10 };
    s.win.__sporeTransforms = { canvas: [ev], elements: { box: [to, val] } };
    s.win.sporeInitTransforms();
    s.win.sporeInitTransforms();
    const root = s.doc.getElementById("sporeRoot");
    s.socket._recv("bits", { pts: 50 });
    assert.match(root.style.transform, /scale\(1\.5\)/);
    s.socket._recv("bits", { is_replay: true, pts: 100 });
    s.socket._recv("bits", "nan");
    assert.match(root.style.transform, /scale\(1\.5\)/);
    s.socket._recv("bits", 100);
    assert.match(root.style.transform, /scale\(2\)/);
    s.socket._recv("template_output", { event: "y" });
    s.socket._recv("template_output", { event: "x", template: "u" });
    s.socket._recv("template_output", { event: "x", data: { k: "w" } });
    s.socket._recv("template_output", { event: "x", data: { k: "v", value: 5 } });
    const box = s.doc.getElementById("box");
    assert.match(box.style.transform, /rotate\(5deg\)/);
    s.socket._recv("template_output", { event: "x", data: { k: "v" } });
    s.socket._recv("template_output", null);
    s.win.__sporeStatsCache = { followers: 4 };
    s.socket._recv("next_alert", null);
    assert.match(box.style.transform, /translate\(0px, 4px\)/);
    s.clock.tick(15000);
    assert.ok(s.socket.emitted.filter((e) => e[0] === "get_data").length >= 2, "stats polled");
    const nosock = setup({ socket: false });
    nosock.win.__sporeTransforms = undefined;
    nosock.win.sporeInitTransforms();
    const anyOut = setup();
    anyOut.I.sporeBindTransformRule({ source: { kind: "template_output" } });
    anyOut.socket._recv("template_output", { data: "x" });
    anyOut.I.sporeBindTransformRule({ source: {} });
    assert.equal(anyOut.I.sporeTransformUsesStats(null), false);
    assert.equal(anyOut.I.sporeTransformUsesStats({ source: { kind: "value", value: { source: "stats" } } }), true);
});

/* ------------------------------------------------------------------ emote rain */

function emoteHtml(attrs = "") {
    return `<div id="e" data-spore-type="emote_rain" data-spore-emote-size="20" data-spore-emote-duration="1" ${attrs}></div>`;
}

test("emote rain drops each chat emote, capped per message, and clears when done", () => {
    const s = feedSetup(emoteHtml('data-spore-emote-per-message="2"'), { target: { id: "emote_rain_chat" } });
    s.fire({
        fragments: [
            { type: "text", text: "hi " },
            { type: "emote", emote_id: "25", text: "Kappa" },
            { type: "gif", url: "https://media.example/gif.gif" },
            { type: "emote", emote_id: "305954156", text: "PogChamp" },
        ],
    });
    const imgs = () => s.doc.querySelectorAll(".spore-emote");
    assert.equal(imgs().length, 2);
    assert.equal(imgs()[0].getAttribute("src") || imgs()[0].src,
        "https://static-cdn.jtvnw.net/emoticons/v2/25/default/dark/3.0");
    s.fire({ fragments: [{ type: "text", text: "no emotes" }] });
    assert.equal(imgs().length, 2);
    s.clock.tick(3000);
    assert.equal(imgs().length, 0);
});

test("emote rain reads the IRC emote string and bursts from its list with a cap", () => {
    const s = feedSetup(emoteHtml('data-spore-emote-max="5" data-spore-emote-burst="9" data-spore-emote-list="25\nhttps://x.test/a.png"'),
        { target: { id: "emote_rain_chat" } });
    s.fire({ emotes: "25:0-4,6-10/1902:12-16" });
    assert.equal(s.doc.querySelectorAll(".spore-emote").length, 3);
    s.feed.target = { id: "emote_rain_burst" };
    s.fire({});
    const srcs = s.doc.querySelectorAll(".spore-emote").map((i) => i.getAttribute("src") || i.src);
    assert.equal(srcs.length, 5);  // capped at Most on screen
    assert.ok(srcs.includes("https://x.test/a.png"));
    s.win.sporeEmoteRain("e");
    assert.equal(s.doc.querySelectorAll(".spore-emote").length, 5);
});

test("emote rain takes the other services' emotes only when they are switched on, from their own addresses", () => {
    const payload = {
        fragments: [{ type: "emote", emote_id: "25", text: "Kappa" }],
        emote_parts: [
            { text: "Kappa", url: "https://static-cdn.jtvnw.net/emoticons/v2/25/default/dark/2.0", service: "twitch" }, { text: " " },
            { text: "KEKW", url: "https://files.kick.com/emotes/1/fullsize", service: "kick" },
            { text: "a", url: "https://cdn.7tv.app/emote/x/2x.webp", service: "7tv" },
            { text: "b", url: "https://cdn.betterttv.net/emote/x/2x", service: "bttv" },
            { text: "c", url: "https://cdn.frankerfacez.com/emote/1/2", service: "ffz" },
            { text: "d", url: "https://evil.test/x.png", service: "7tv" },
            { text: "e", url: "https://cdn.7tv.app.evil.test/x.png", service: "7tv" }, null
        ]
    };
    const srcs = (attrs) => {
        const s = feedSetup(emoteHtml(attrs), { target: { id: "emote_rain_chat" } });
        s.fire(payload);
        return s.doc.querySelectorAll(".spore-emote").map((i) => i.getAttribute("src") || i.src);
    };
    const kappa = "https://static-cdn.jtvnw.net/emoticons/v2/25/default/dark/3.0";
    assert.deepEqual(srcs(""), [kappa], "a saved block rains what it always did");
    assert.deepEqual(srcs('data-spore-emote-7tv="true"'), [kappa, "https://cdn.7tv.app/emote/x/2x.webp"]);
    assert.deepEqual(srcs('data-spore-emote-kick="true" data-spore-emote-7tv="true" data-spore-emote-bttv="true" data-spore-emote-ffz="true"'),
        [kappa, ...payload.emote_parts.slice(2, 6).map((p) => p.url)]);
});

/* ------------------------------------------------------------------ train meter */

function trainHtml(attrs = "") {
    return `<div id="e" data-spore-type="train_meter" data-spore-train-window="10" data-spore-train-per-level="3" ${attrs}>` +
        '<span class="spore-train-level"></span><div class="spore-train-fill"></div>' +
        '<span class="spore-train-count"></span><span class="spore-train-time"></span><div class="spore-train-timer-fill"></div></div>';
}

test("train meter follows a hype train and celebrates when it ends", () => {
    const s = feedSetup(trainHtml(), { target: { id: "train_hype" } });
    const el = s.doc.getElementById("e");
    const expires = new Date(Date.now() + 90 * 1000).toISOString();
    s.fire({ event_type: "progress", active: true, level: 2, progress: 500, goal: 2000, expires_at: expires });
    assert.equal(el.querySelector(".spore-train-level").textContent, "Level 2");
    assert.equal(el.querySelector(".spore-train-count").textContent, "500 / 2000");
    assert.equal(el.querySelector(".spore-train-fill").style.width, "25%");
    assert.ok(!el.classList.contains("is-idle"));
    s.fire({ event_type: "end", active: false, level: 3 });
    assert.equal(el.querySelector(".spore-train-level").textContent, "Level 3 reached!");
    s.clock.tick(7000);
    assert.ok(el.classList.contains("is-idle"));
});

test("combo train adds per event, levels up and runs out", () => {
    const s = feedSetup(trainHtml(), { target: { id: "train_add", options: { amount_field: "gift_qty" } } });
    const el = s.doc.getElementById("e");
    s.fire({ gift_qty: 2 });
    s.fire({});
    assert.equal(el.querySelector(".spore-train-level").textContent, "Level 2");
    assert.equal(el.querySelector(".spore-train-count").textContent, "0 / 3");
    s.win.sporeTrainAdd("e", 1);
    assert.equal(el.querySelector(".spore-train-count").textContent, "1 / 3");
    s.clock.tick(11000);  // countdown runs out
    assert.equal(el.querySelector(".spore-train-level").textContent, "Level 2 reached!");
    s.feed.target = { id: "train_end" };
    s.fire({});
});

/* ------------------------------------------------------------------ leaderboard and credits */

function answerGetData(s, data, error) {
    const req = s.socket.emitted.filter((e) => e[0] === "get_data").at(-1);
    assert.ok(req, "get_data requested");
    const { path, request_id } = req[1];
    s.socket._recv("get_data", error ? { path, request_id, error } : { request_id, data });
    return path;
}

test("leaderboard asks for its metric and paints rows", () => {
    const s = feedSetup('<div id="e" data-spore-type="leaderboard" data-spore-lb-metric="gift_subs" data-spore-lb-period="week" ' +
        'data-spore-lb-rows="2" data-spore-lb-row-format="#{rank} {username}" data-spore-lb-value-format="{value} gifts">' +
        '<div class="spore-lb-rows"></div></div>', { target: { id: "leaderboard_refresh" } });
    s.fire({});
    const path = answerGetData(s, [{ rank: 1, username: "Ann", value: 10 }, { rank: 2, username: "Bo", value: 3 }, { rank: 3, username: "Cy", value: 1 }]);
    assert.equal(path, "statistics/leaderboard/gift_subs/week/2");
    const rows = s.doc.querySelectorAll(".spore-lb-row");
    assert.equal(rows.length, 2);
    assert.equal(rows[0].querySelector(".spore-lb-name").textContent, "#1 Ann");
    assert.equal(rows[0].querySelector(".spore-lb-value").textContent, "10 gifts");
    assert.ok(rows[0].classList.contains("is-first"));
    s.fire({});
    answerGetData(s, []);
    assert.equal(s.doc.querySelector(".spore-lb-empty").textContent, "No one yet");
});

test("credits build sections and roll until finished", () => {
    const s = feedSetup('<div id="e" data-spore-type="credits" data-spore-credits-title="Thanks!" data-spore-credits-end="Bye" ' +
        'data-spore-credits-speed="600"><div class="spore-credits-reel"></div></div>', { target: { id: "credits_roll" } });
    s.fire({});
    const path = answerGetData(s, { sections: [
        { heading: "Subscribers", names: ["Ann", "Bo"], amounts: [] },
        { heading: "Cheers", names: ["Cy"], amounts: [500] },
    ] });
    assert.equal(path, "statistics/credits/session");
    const texts = s.doc.querySelectorAll(".spore-credits-reel > div").map((d) => d.textContent);
    assert.deepEqual(texts, ["Thanks!", "Subscribers", "Ann", "Bo", "Cheers", "Cy · 500", "Bye"]);
    s.clock.tick(20000);
    s.fire({});
    answerGetData(s, { sections: [] });
    assert.ok(s.doc.querySelectorAll(".spore-credits-reel > div").map((d) => d.textContent).includes("Thanks to everyone who watched!"));
});

test("leaderboard and credits leave out names; the credits line without names can be changed or cleared", () => {
    const skip = 'data-spore-skip-names="My Bot, @Ann&amp;Bo" data-spore-skip-hidden="true"';
    const lb = feedSetup('<div id="e" data-spore-type="leaderboard" ' + skip + '><div class="spore-lb-rows"></div></div>', { target: { id: "leaderboard_refresh" } });
    lb.fire({});
    assert.equal(answerGetData(lb, []), "statistics/leaderboard/bits/session/5?without=My%20Bot%2C%20%40Ann%26Bo&hidden=1");
    const credits = (attrs) => {
        const s = feedSetup('<div id="e" data-spore-type="credits" data-spore-credits-title="T" ' + attrs + '><div class="spore-credits-reel"></div></div>', { target: { id: "credits_roll" } });
        s.fire({});
        s.path = answerGetData(s, { sections: [] });
        s.lines = s.doc.querySelectorAll(".spore-credits-reel > div").map((d) => d.textContent);
        return s;
    };
    const own = credits('data-spore-credits-empty="Danke!" data-spore-skip-hidden="true"');
    assert.equal(own.path, "statistics/credits/session?hidden=1");
    assert.deepEqual(own.lines, ["T", "Danke!"]);
    assert.deepEqual(credits('data-spore-credits-empty="" data-spore-skip-names="" data-spore-skip-hidden="false"').lines, ["T"]);
});

/* ------------------------------------------------------------------ subathon timer */

function subathonSetup(attrs = "") {
    const s = feedSetup(`<div id="e" data-spore-type="subathon_timer" data-spore-subathon-initial="600" ${attrs}>` +
        '<div class="spore-subathon-time"></div><div class="spore-subathon-added"></div></div>',
    { target: { id: "subathon_add", options: { seconds: 60, amount_field: "amt_cheered", per_amount: 0.6 } } });
    s.win.__sporeTemplateName = "tpl";
    s.el = s.doc.getElementById("e");
    s.text = () => s.el.querySelector(".spore-subathon-time").textContent;
    s.saved = () => s.socket.emitted.filter((e) => e[0] === "set_data").map((e) => e[1]);
    return s;
}

test("subathon hydrates, adds time from rules, saves and follows Start/Stop/Reset events", () => {
    const s = subathonSetup();
    s.win.sporeInitWidgets();
    answerGetData(s, null);  // nothing saved yet: starting time, not running
    assert.equal(s.text(), "0:10:00");
    s.fire({ amt_cheered: 100 });  // 60 + 100 * 0.6 = 120 s
    assert.equal(s.text(), "0:12:00");
    assert.equal(s.saved().at(-1).path, "tpl/subathon/e");
    assert.equal(s.saved().at(-1).data.remaining_s, 720);
    s.socket._recv("tpl_e_start");
    s.clock.tick(2000);
    assert.equal(s.text(), "0:11:58");
    assert.equal(s.saved().at(-1).data.running, true);
    s.socket._recv("tpl_e_pause");
    s.clock.tick(5000);
    assert.equal(s.text(), "0:11:58");
    s.socket._recv("tpl_e_reset");
    assert.equal(s.text(), "0:10:00");
});

test("subathon time added before the saved clock could be read is added to that clock", () => {
    const s = subathonSetup();
    s.win.sporeInitWidgets();
    answerGetData(s, null, "The saved data couldn't be read.");
    s.win.sporeSubathonAdd("e", 60);
    assert.deepEqual(s.saved(), [], "the starting time isn't saved over the real one");
    s.clock.tick(6000);  // it asks again
    answerGetData(s, { updated_at: 1, running: false, remaining_s: 3600 });
    assert.equal(s.text(), "1:01:00");
    assert.equal(s.saved().at(-1).data.remaining_s, 3660);
});

test("subathon resumes a running timer from the database and ends with a cap", () => {
    const s = subathonSetup('data-spore-subathon-cap="30" data-spore-subathon-ended="Done"');
    s.win.sporeInitWidgets();
    answerGetData(s, { updated_at: 1, running: true, ends_at: s.win.Date.now() + 20000, remaining_s: 0 });
    assert.equal(s.text(), "0:00:20");
    s.win.sporeSubathonAdd("e", 600);  // capped at 30 s
    assert.equal(s.text(), "0:00:30");
    s.clock.tick(31000);
    assert.equal(s.text(), "Done");
    assert.ok(s.el.classList.contains("is-ended"));
});

/* ------------------------------------------------------------------ shoutout card */

function shoutoutSetup(attrs = "") {
    const s = feedSetup(`<div id="e" class="is-hidden" data-spore-type="shoutout_card" data-spore-so-seconds="10" ${attrs}>` +
        '<div class="spore-so-head"><img class="spore-so-avatar"><div class="spore-so-text"><div class="spore-so-title"></div>' +
        '<div class="spore-so-sub"></div></div></div><div class="spore-so-clip"></div></div>',
    { target: { id: "shoutout_show", options: { show_for: "raids" } } });
    s.el = s.doc.getElementById("e");
    s.title = () => s.el.querySelector(".spore-so-title").textContent;
    s.sub = () => s.el.querySelector(".spore-so-sub").textContent;
    s.helix = () => s.socket.emitted.filter((e) => e[0] === "twitch-api-request").map((e) => e[1]);
    s.answer = (data, ok = true) => {
        const req = s.helix().at(-1);
        s.socket._recv("twitch-api-response", { success: ok, data, requestId: req.requestId });
        return req;
    };
    return s;
}

test("shoutout shows a raider with avatar, last game and a short clip, then hides", () => {
    const s = shoutoutSetup();
    s.fire({ alert_type: "follow", username: "Nope" });
    assert.ok(s.el.classList.contains("is-hidden"));  // raids only
    assert.equal(s.helix().length, 0);
    s.fire({ alert_type: "raid", username: "Big_Raider", raider_count: 42 });
    assert.ok(!s.el.classList.contains("is-hidden"));
    assert.equal(s.title(), "Big_Raider is here!");
    const users = s.answer({ data: [{ id: "77", display_name: "Big_Raider", profile_image_url: "https://img/a.png" }] });
    assert.equal(users.endpoint, "https://api.twitch.tv/helix/users");
    assert.deepEqual(plain(users.params), { login: "big_raider" });
    assert.equal(s.el.querySelector(".spore-so-avatar").getAttribute("src"), "https://img/a.png");
    const reqs = s.helix();
    const channels = reqs.find((r) => r.endpoint.endsWith("/channels"));
    const clips = reqs.find((r) => r.endpoint.endsWith("/clips"));
    s.socket._recv("twitch-api-response", { success: true, requestId: channels.requestId, data: { data: [{ game_name: "Celeste" }] } });
    assert.equal(s.sub(), "Last seen playing Celeste");
    s.socket._recv("twitch-api-response", { success: true, requestId: clips.requestId, data: { data: [
        { embed_url: "https://clips.twitch.tv/embed?clip=Long", duration: 90 },
        { embed_url: "https://clips.twitch.tv/embed?clip=Short", duration: 20 },
    ] } });
    const frame = s.el.querySelector(".spore-so-clip iframe");
    assert.ok(frame && frame.src.startsWith("https://clips.twitch.tv/embed?clip=Short&parent="));
    s.clock.tick(21000);  // clip length + a little, beats the 10 s card time
    assert.ok(!s.el.classList.contains("is-hidden"));
    s.clock.tick(2000);
    assert.ok(s.el.classList.contains("is-hidden"));
    assert.equal(s.el.querySelector(".spore-so-clip iframe"), null);
});

test("shoutout without Twitch keeps the name card and hides on time", () => {
    const s = shoutoutSetup('data-spore-so-clip="false"');
    s.feed.target.options.show_for = "any";
    s.fire({ username: "Someone" });
    assert.equal(s.title(), "Someone is here!");
    s.answer(null, false);  // lookup failed
    assert.equal(s.helix().length, 1);  // no channel/clip lookups after a failed user lookup
    assert.equal(s.sub(), "");
    s.clock.tick(10000);
    assert.ok(s.el.classList.contains("is-hidden"));
});

/* ------------------------------------------------------------------ more animations + chains */

function animSetup(attrs, text = "Hello world") {
    const s = setup({
        html: `<div id="e" data-spore-hidden="true" data-spore-anim-in-ms="300" data-spore-anim-out-ms="300" ${attrs}>${text}</div>`,
        before: (win) => loadScript(win, "templates/_boilerplates/spore_anim_runtime.js", { expose: false }),
    });
    s.el = s.doc.getElementById("e");
    s.has = (cls) => s.el.classList.contains(cls);
    return s;
}

test("new entrance types reach the template's show/hide runtime", () => {
    const s = animSetup('data-spore-anim-in="zoom" data-spore-anim-out="blur"');
    assert.equal(s.win.sporeAnimClassFor("spring", "in"), "spore-anim-spring-in");
    assert.equal(s.win.sporeAnimClassFor("typewriter", "out"), "spore-anim-type-out");
    assert.equal(s.win.SPORE_ANIM_CLASS_MAP.fade.in, "spore-anim-fade-in");  // existing types untouched
    s.win.sporeShow("e");
    assert.ok(s.has("spore-anim-zoom-in"));
    s.clock.tick(300);
    assert.ok(!s.has("spore-anim-zoom-in"));
    s.win.sporeHide("e");
    assert.ok(s.has("spore-anim-blur-out"));
    s.clock.tick(300);
    assert.equal(s.el.getAttribute("data-spore-hidden"), "true");
});

test("typewriter steps by the number of characters", () => {
    const s = animSetup('data-spore-anim-in="typewriter"', "Type me");
    s.win.sporeShow("e");
    assert.ok(s.has("spore-anim-type-in"));
    assert.equal(s.el.style.animationTimingFunction, "steps(7, end)");
});

test("then-play chain runs after the entrance, loops with a gap and stops on hide", () => {
    const s = animSetup('data-spore-anim-in="fade" data-spore-anim-out="fade" data-spore-anim-chain="pulse:200,bogus:5,bounce:400" ' +
        'data-spore-anim-chain-loop="true" data-spore-anim-chain-gap-ms="1000"');
    s.win.sporeShow("e");
    s.clock.tick(300);  // entrance done
    assert.ok(s.has("spore-emph-pulse"));
    assert.equal(s.el.style.animationDuration, "0.2s");
    s.clock.tick(200);
    assert.ok(!s.has("spore-emph-pulse") && s.has("spore-emph-bounce"));
    s.clock.tick(400);
    assert.ok(!s.has("spore-emph-bounce"));
    s.clock.tick(999);
    assert.ok(!s.has("spore-emph-pulse"));
    s.clock.tick(1);
    assert.ok(s.has("spore-emph-pulse"));  // looped after the gap
    s.win.sporeHide("e");
    assert.ok(!s.has("spore-emph-pulse") && s.has("spore-anim-fade-out"));
    s.clock.tick(5000);
    assert.ok(!s.has("spore-emph-bounce") && !s.has("spore-emph-pulse"));
});

test("a visible element with a chain starts it on load; one-time chains stop", () => {
    const s = animSetup('data-spore-anim-chain="tada:500"');
    s.el.removeAttribute("data-spore-hidden");
    s.win.sporeInitWidgets();
    assert.ok(s.has("spore-emph-tada"));
    s.clock.tick(500);
    assert.ok(!s.has("spore-emph-tada"));
    s.clock.tick(5000);
    assert.ok(!s.has("spore-emph-tada"));
});

/* ------------------------------------------------------------------ Q&A card */

test("Q&A card asks for the state on load, paints questions and the empty state", () => {
    const s = feedSetup('<div id="e" data-spore-type="qa_card" data-spore-qa-empty="Ask away" data-spore-qa-hide-empty="false">' +
        '<div class="spore-qa-name"></div><div class="spore-qa-text"></div><div class="spore-qa-count"></div></div>',
    { source: { kind: "event", events: ["qa_update"] }, target: { id: "qa_show" } });
    const el = s.doc.getElementById("e");
    const txt = (sel) => el.querySelector(sel).textContent;
    s.win.sporeInitWidgets();
    s.win.sporeInitWidgets();
    assert.equal(s.socket.emitted.filter((e) => e[0] === "qa_request_state").length, 1);
    assert.ok(el.classList.contains("is-empty"));
    assert.equal(txt(".spore-qa-text"), "Ask away");
    s.fire({ showing: true, id: "a1", username: "Ann", question: "Next game?", queued: 2 });
    assert.equal(txt(".spore-qa-name"), "Ann asks");
    assert.equal(txt(".spore-qa-text"), "Next game?");
    assert.equal(txt(".spore-qa-count"), "2 more waiting");
    assert.ok(!el.classList.contains("is-empty") && el.classList.contains("is-new"));
    s.fire({ showing: false, queued: 0 });
    assert.ok(el.classList.contains("is-empty"));
    assert.equal(txt(".spore-qa-name"), "");
    assert.equal(txt(".spore-qa-count"), "");
});

test("blocks ask for their state again after a reconnect, and keep showing theirs while it is down", () => {
    const html = pollHtml("") + '<div id="q" data-spore-type="qa_card"><i class="spore-qa-text"></i></div>' +
        '<div id="v" data-spore-type="viewer_queue"></div><div id="a" data-spore-type="ad_countdown"></div>' +
        '<div id="g" data-spore-type="song_queue"></div><div id="m" data-spore-type="trivia"></div>' +
        '<div id="p" data-spore-type="prediction"></div>';
    const s = setup({ html });
    const requests = ["poll_request_state", "prediction_request_state", "qa_request_state", "minigame_request_state",
        "viewer_queue_request_state", "song_requests_request_state", "ad_manager_request"];
    const asked = () => requests.map((r) => s.socket.emitted.filter((e) => e[0] === r).length);
    s.win.sporeInitWidgets();
    assert.deepEqual(asked(), requests.map(() => 1));
    const poll = s.doc.getElementById("pl");
    s.socket._recv("poll_state", { template: "poll", status: "open", options: OPTS });
    assert.equal(poll.style.display, "");
    s.socket.disconnect();
    s.clock.tick(5000);
    assert.equal(poll.style.display, "", "nothing clears while only the connection is down");
    s.socket.connect();
    assert.deepEqual(asked(), requests.map(() => 2));
    assert.equal(poll.style.display, "", "still there until Mycelian answers");
    s.socket._recv("poll_sync", { template: "poll", status: "idle", options: [] });
    assert.equal(poll.style.display, "none");
});

test("Q&A control actions go to the server", () => {
    const s = setup();
    for (const a of ["qa_next", "qa_hide", "qa_approve_next"]) { s.I.sporeDispatchControlAction(a, {}, "tpl"); }
    assert.deepEqual(s.socket.emitted.filter((e) => e[0] === "qa_control").map((e) => plain(e[1]).op), ["next", "hide", "approve_next"]);
});

/* ------------------------------------------------------------------ mini-games */

function mgSetup(type, inner, target, attrs = "") {
    const s = feedSetup(`<div id="e" class="is-hidden" data-spore-type="${type}" ${attrs}><div class="spore-mg-head"><span class="spore-mg-title"></span>` +
        '<span class="spore-mg-sub"></span><span class="spore-mg-left"></span></div><div class="spore-mg-timer"><i></i></div>' +
        inner + '<div class="spore-mg-foot"></div></div>',
    { source: { kind: "event", events: ["minigame_update"] }, target: { id: target } });
    s.el = s.doc.getElementById("e");
    s.txt = (sel) => s.el.querySelector(sel).textContent;
    s.now = () => s.win.Date.now() / 1000;
    return s;
}

test("trivia block: shows only its game, choices, reveal, results and the finished output", () => {
    const s = mgSetup("trivia", '<div class="spore-trivia-q"></div><div class="spore-trivia-choices"></div>', "trivia_show");
    s.win.sporeInitWidgets();
    assert.equal(s.socket.emitted.filter((e) => e[0] === "minigame_request_state").length, 1);
    s.fire({ kind: "bar_race", phase: "running", server_now: s.now(), ends_at: s.now() + 60 });
    assert.ok(s.el.classList.contains("is-hidden"));
    const q = { index: 1, total: 3, question: "2+2?", choices: ["3", "4"], answer: -1, answered: 4, correct: [], leaderboard: [] };
    s.fire({ kind: "trivia", phase: "question", title: "Trivia", server_now: s.now(), ends_at: s.now() + 20, trivia: q });
    assert.ok(!s.el.classList.contains("is-hidden"));
    assert.equal(s.txt(".spore-mg-title"), "Trivia");
    assert.equal(s.txt(".spore-mg-sub"), "Question 1 of 3");
    assert.equal(s.txt(".spore-mg-left"), "20s");
    assert.deepEqual(s.el.querySelectorAll(".spore-trivia-choice").map((c) => c.textContent), ["A3", "B4"]);
    assert.equal(s.txt(".spore-mg-foot"), "4 answered");
    s.clock.tick(5000);
    assert.equal(s.txt(".spore-mg-left"), "15s");
    s.fire({ kind: "trivia", phase: "reveal", server_now: s.now(), ends_at: s.now() + 6,
        trivia: Object.assign({}, q, { answer: 1, correct: ["Ann"] }) });
    const rows = s.el.querySelectorAll(".spore-trivia-choice");
    assert.ok(rows[1].classList.contains("is-right") && rows[0].classList.contains("is-wrong"));
    assert.equal(s.txt(".spore-mg-foot"), "First right: Ann");
    s.fire({ kind: "trivia", phase: "results", message: "Ann wins trivia!", winners: ["Ann"], server_now: s.now(), ends_at: s.now() + 15,
        trivia: Object.assign({}, q, { leaderboard: [{ name: "Ann", score: 3 }] }) });
    assert.equal(s.txt(".spore-trivia-q"), "Ann wins trivia!");
    assert.equal(s.txt(".spore-trivia-choices"), "1Ann · 3");
    s.fire({ kind: "", phase: "idle" });
    assert.ok(s.el.classList.contains("is-hidden"));
});

test("marble race: progress from checkpoint times, deterministic track, join and results text", () => {
    const s = mgSetup("marble_race", '<canvas class="spore-marble-canvas"></canvas>', "marble_show");
    assert.equal(s.win.sporeMarbleProgress([1, 2, 4, 8], 0.5), 0.125);
    assert.equal(s.win.sporeMarbleProgress([1, 2, 4, 8], 3), 0.625);
    assert.equal(s.win.sporeMarbleProgress([1, 2, 4, 8], 9), 1);
    assert.equal(s.win.sporeMarbleProgress([], 9), 0);
    const a = s.win.sporeMarbleTrack(42, 600, 300), b = s.win.sporeMarbleTrack(42, 600, 300);
    assert.equal(JSON.stringify(a.pts), JSON.stringify(b.pts));
    assert.notEqual(JSON.stringify(s.win.sporeMarbleTrack(43, 600, 300).pts), JSON.stringify(a.pts));
    assert.ok(a.total > 500 && a.pts[0].x < a.pts.at(-1).x);
    const players = [{ name: "Ann", color: "#f00", boosts: 0 }, { name: "Bo", color: "#0f0", boosts: 1 }];
    s.fire({ kind: "marble_race", phase: "joining", server_now: s.now(), ends_at: s.now() + 30, marble: { track_seed: 42, players, race: [] } });
    assert.equal(s.txt(".spore-mg-sub"), "2 marbles");
    assert.equal(s.txt(".spore-mg-foot"), "Type !join to enter");
    const race = [{ name: "Bo", place: 1, times: [1, 2], finish: 2 }, { name: "Ann", place: 2, times: [1, 3], finish: 3 }];
    s.fire({ kind: "marble_race", phase: "racing", server_now: s.now(), ends_at: s.now() + 4, marble: { track_seed: 42, players, race, race_started_at: s.now() } });
    s.clock.tick(500);
    s.fire({ kind: "marble_race", phase: "results", server_now: s.now(), ends_at: s.now() + 15, winners: ["Bo"], marble: { track_seed: 42, players, race } });
    assert.equal(s.txt(".spore-mg-foot"), "1. Bo   2. Ann");
});

test("bits race bars scale to the leader and mark the winner", () => {
    const s = mgSetup("bar_race", '<div class="spore-bars"></div>', "bar_race_show", 'data-spore-bar-format="{value} pts"');
    s.fire({ kind: "bar_race", phase: "running", server_now: s.now(), ends_at: s.now() + 60,
        bar: { mode: "viewers", max: 200, bars: [{ name: "Ann", value: 50, color: "#f00" }, { name: "Bo", value: 200, color: "#0f0" }] } });
    const rows = () => s.el.querySelectorAll(".spore-bar-row");
    assert.deepEqual(rows().map((r) => r.querySelector(".spore-bar-name").textContent), ["Bo", "Ann"]);
    assert.equal(rows()[1].querySelector("i").style.width, "25%");
    assert.equal(rows()[0].querySelector(".spore-bar-value").textContent, "200 pts");
    s.fire({ kind: "bar_race", phase: "results", winners: ["Bo"], message: "Bo wins bits race!", server_now: s.now(), ends_at: s.now() + 15,
        bar: { mode: "viewers", max: 200, bars: [{ name: "Bo", value: 200 }] } });
    assert.ok(rows()[0].classList.contains("is-winner"));
    assert.equal(s.txt(".spore-mg-foot"), "Bo wins bits race!");
});

test("plinko: ball path follows the server's bounces into its slot, sub and foot text", () => {
    const s = mgSetup("plinko", '<canvas class="spore-plinko-canvas"></canvas>', "plinko_show");
    const g = s.win.sporePlinkoGeom(4, 500, 500);
    const path = [1, 1, 0, 1];
    const start = s.win.sporePlinkoBall(g, path, 0, 5);
    assert.ok(Math.abs(start.x - g.cx) < 1e-6 && start.y < g.top);
    // Each of the rows + 1 segments takes 1 s; at 2 s the ball sits on row 1's peg, index path[0] = 1.
    const onRow1 = s.win.sporePlinkoBall(g, path, 2, 5);
    assert.ok(Math.abs(onRow1.x - (g.cx + (1 - 0.5) * g.sp)) < 1e-6);
    const nearEnd = s.win.sporePlinkoBall(g, path, 4.999, 5);
    assert.ok(Math.abs(nearEnd.x - (g.cx + (3 - 2) * g.sp)) < 0.1, "ends over slot 3");
    assert.equal(s.win.sporePlinkoBall(g, path, 5, 5), null, "landed");
    const p = { rows: 4, slots: [10, 2, 1, 2, 10], ball_seconds: 2, command: "!plink", drops: [], drops_total: 0, leaderboard: [] };
    s.fire({ kind: "plinko", phase: "running", title: "Plinko", server_now: s.now(), ends_at: s.now() + 60, plinko: p });
    assert.ok(!s.el.classList.contains("is-hidden"));
    assert.equal(s.txt(".spore-mg-sub"), "0 balls");
    assert.equal(s.txt(".spore-mg-foot"), "Type !plink to play");
    const drops = [{ id: 1, name: "Ann", color: "#f00", path: [0, 0, 0, 0], slot: 0, points: 10, at: s.now() }];
    s.fire({ kind: "plinko", phase: "running", server_now: s.now(), ends_at: s.now() + 50,
        plinko: Object.assign({}, p, { drops, drops_total: 1, leaderboard: [{ name: "Ann", score: 10 }] }) });
    assert.equal(s.txt(".spore-mg-sub"), "1 ball");
    assert.equal(s.txt(".spore-mg-foot"), "1. Ann 10");
    s.fire({ kind: "plinko", phase: "landing", server_now: s.now(), ends_at: s.now() + 2, plinko: Object.assign({}, p, { drops }) });
    assert.equal(s.txt(".spore-mg-sub"), "Last balls landing");
    s.fire({ kind: "plinko", phase: "results", winners: ["Ann"], message: "Ann wins Plinko with 10 points!", server_now: s.now(),
        ends_at: s.now() + 15, plinko: p });
    assert.equal(s.txt(".spore-mg-foot"), "Ann wins Plinko with 10 points!");
});

test("mini-game control actions go to the server", () => {
    const s = setup();
    for (const a of ["minigame_trivia", "minigame_skip", "minigame_stop"]) { s.I.sporeDispatchControlAction(a, {}, "tpl"); }
    assert.deepEqual(s.socket.emitted.filter((e) => e[0] === "minigame_control").map((e) => plain(e[1]).op), ["trivia", "skip", "stop"]);
});

/* ------------------------------------------------------------------ countdown -> OBS scene */

test("a countdown with an OBS scene asks Mycelian to switch scenes once it hits zero", () => {
    const s = setup({ html: '<span id="t" data-spore-timer-end-scene=" Live "></span><span id="u" data-spore-timer-end-scene="Live"></span>' });
    s.win.__sporeTimers.t = { duration_seconds: 2 };
    s.win.__sporeTimers.u = { mode: "count_up", limit_seconds: 1, elementId: "u" };
    s.win.sporeTimerStart("t");
    s.win.sporeTimerStart("u");
    s.clock.tick(1500);
    assert.equal(s.socket.emitted.filter((e) => e[0] === "obs_switch_scene").length, 0);  // count-up never switches
    s.clock.tick(1000);
    assert.deepEqual(s.socket.emitted.filter((e) => e[0] === "obs_switch_scene").map((e) => plain(e[1])), [{ scene: "Live" }]);
});

/* ------------------------------------------------------------------ instant replay */

test("instant replay plays the served file, then hides and reports finished", async () => {
    const s = feedSetup('<div id="e" class="is-hidden" data-spore-type="instant_replay" data-spore-replay-volume="50" ' +
        'data-spore-replay-rate="9" data-spore-replay-max="3" data-spore-replay-label="Replay!">' +
        '<video class="spore-replay-video"></video><div class="spore-replay-label"></div></div>',
    { target: { id: "replay_play" } });
    const el = s.doc.getElementById("e");
    const v = el.querySelector(".spore-replay-video");
    s.fire({ file_name: "x.mp4" });  // no url: ignored
    assert.ok(el.classList.contains("is-hidden"));
    s.fire({ url: "/replay/tok", file_name: "Replay 1.mp4" });
    assert.ok(!el.classList.contains("is-hidden"));
    assert.equal(v.getAttribute("src") || v.src, "/replay/tok");
    assert.equal(v.volume, 0.5);
    assert.equal(v.playbackRate, 2);  // clamped
    assert.equal(el.querySelector(".spore-replay-label").textContent, "Replay!");
    const outs = () => s.socket.emitted.map((e) => e[0]).filter((e) => e.indexOf("replay_") === 0);
    assert.deepEqual(outs(), ["replay_started"]);
    s.clock.tick(3000);  // Stop after 3 s
    assert.ok(el.classList.contains("is-hidden"));
    assert.equal(v.getAttribute("src"), null);
    assert.deepEqual(outs(), ["replay_started", "replay_finished"]);
    s.fire({ url: "/replay/two", file_name: "b.mp4" });
    v.onended();
    assert.ok(el.classList.contains("is-hidden"));
    s.feed.target = { id: "replay_stop" };
    s.fire({});
    assert.equal(outs().filter((e) => e === "replay_finished").length, 2);  // stop on a hidden block reports nothing
});

test("instant replay control actions ask the server", () => {
    const s = setup({ html: "<div></div>" });
    s.I.sporeDispatchControlAction("instant_replay", {}, "tpl");
    s.I.sporeDispatchControlAction("instant_replay_last", {}, "tpl");
    const sent = s.socket.emitted.filter((e) => e[0] === "instant_replay_request").map((e) => e[1].mode);
    assert.deepEqual(sent, ["save", "last"]);
});

/* ------------------------------------------------------------------ song requests */

test("song requests block paints the request playing and the next ones", () => {
    const s = feedSetup('<div id="e" class="is-empty" data-spore-type="song_queue" data-spore-sq-rows="1" ' +
        'data-spore-sq-empty="Request with !sr">' +
        '<div class="spore-sq-title"></div><div class="spore-sq-now"></div><div class="spore-sq-by"></div><div class="spore-sq-list"></div></div>',
    { target: { id: "song_queue_show" } });
    const el = s.doc.getElementById("e");
    const q = (sel) => el.querySelector(sel).textContent;
    s.fire({});
    assert.equal(q(".spore-sq-now"), "Request with !sr");
    assert.ok(el.classList.contains("is-empty"));
    assert.equal(q(".spore-sq-title"), "Song requests");
    s.fire({ playing: true, title: "Dreams", artist: "Fleetwood Mac", username: "Ann",
        upcoming: [{ title: "Heat Waves", artist: "Glass Animals", username: "Bo" }, { title: "X" }] });
    assert.equal(q(".spore-sq-now"), "Dreams · Fleetwood Mac");
    assert.equal(q(".spore-sq-by"), "requested by Ann");
    assert.equal(el.querySelectorAll(".spore-sq-row").length, 1);
    assert.equal(q(".spore-sq-list"), "1. Heat Waves · Glass Animals  (Bo)");
    assert.ok(!el.classList.contains("is-empty"));
    s.fire({ playing: false, upcoming: [{ title: "Y", artist: "Z" }] });
    assert.equal(q(".spore-sq-now"), "");
    assert.ok(!el.classList.contains("is-empty"));
});

test("spotify and song request control actions ask the server", () => {
    const s = setup({ html: "<div></div>" });
    for (const a of ["spotify_toggle", "spotify_next", "sr_skip", "sr_clear"]) { s.I.sporeDispatchControlAction(a, {}, "tpl"); }
    const sent = s.socket.emitted.filter((e) => e[0] === "spotify_control").map((e) => e[1].op);
    assert.deepEqual(sent, ["toggle", "next", "sr_skip", "sr_clear"]);
});

/* ------------------------------------------------------------------ live chart and cam frame */

test("live chart: plots feed numbers over its window, value text, min/max and clear", () => {
    const s = feedSetup('<div id="e" data-spore-type="live_chart" data-spore-chart-style="area" data-spore-chart-window="60" ' +
        'data-spore-chart-format="{value} bpm (avg {avg})" data-spore-chart-ymin="" data-spore-chart-ymax="">' +
        '<div class="spore-chart-head"><span class="spore-chart-title"></span><span class="spore-chart-value"></span></div>' +
        '<svg class="spore-chart-svg"><path class="spore-chart-area" d=""></path><path class="spore-chart-line" d=""></path></svg>' +
        '<div class="spore-chart-foot"><span class="spore-chart-min"></span><span class="spore-chart-max"></span></div></div>',
    { source: { kind: "event", events: ["heart_rate_update"] }, mapping: { value_field: "bpm" }, target: { id: "chart_add" } });
    const el = s.doc.getElementById("e");
    const q = (sel) => el.querySelector(sel);
    s.fire({ bpm: 80 });
    s.clock.tick(10000);
    s.fire({ bpm: 100 });
    s.fire({ bpm: "" });  // no reading: ignored
    assert.equal(q(".spore-chart-value").textContent, "100 bpm (avg 90)");
    assert.equal(q(".spore-chart-min").textContent, "min 80");
    assert.equal(q(".spore-chart-max").textContent, "max 100");
    assert.match(q(".spore-chart-line").getAttribute("d"), /^M[\d.]+ [\d.]+L[\d.]+ [\d.]+L100 [\d.]+$/);
    assert.match(q(".spore-chart-area").getAttribute("d"), /L100 40L[\d.]+ 40Z$/);
    // Points older than the window drop out (the one just before the window edge stays).
    s.clock.tick(120000);
    s.fire({ bpm: 90 });
    assert.equal(q(".spore-chart-min").textContent, "min 90");
    el.setAttribute("data-spore-chart-style", "bars");
    s.fire({ bpm: 95 });
    assert.equal(q(".spore-chart-line").getAttribute("d"), "");
    assert.equal((q(".spore-chart-area").getAttribute("d").match(/Z/g) || []).length, 3);
    s.win.sporeChartAdd("e", 70);
    assert.equal(q(".spore-chart-value").textContent.split(" ")[0], "70");
    s.feed.target = { id: "chart_clear" };
    s.fire({});
    assert.equal(q(".spore-chart-value").textContent, "");
    assert.equal(q(".spore-chart-line").getAttribute("d"), "");
});

test("cam frame: pulse, glow, heartbeat and color targets", () => {
    const html = '<div id="e" data-spore-type="cam_frame" data-spore-frame-style="neon"><div class="spore-frame-ring" ' +
        'style="--frame-react:#facc15;--frame-pulse-ms:800ms"></div><div class="spore-frame-label">Me</div></div>';
    const s = feedSetup(html, { source: { kind: "event", events: ["next_alert"] }, target: { id: "frame_pulse", options: {} } });
    const el = s.doc.getElementById("e");
    const ring = el.querySelector(".spore-frame-ring");
    s.fire({ alert_type: "follow" });
    assert.ok(el.classList.contains("is-pulse"));
    assert.equal(ring.style.getPropertyValue("--frame-flash"), "#facc15");
    s.clock.tick(800);
    assert.ok(!el.classList.contains("is-pulse"));
    s.feed.target = { id: "frame_pulse", options: { color: "#ff0000", duration_ms: 300 } };
    s.fire({});
    assert.equal(ring.style.getPropertyValue("--frame-flash"), "#ff0000");
    assert.equal(ring.style.getPropertyValue("--frame-pulse-ms"), "300ms");
    s.feed.target = { id: "frame_glow_on" };
    s.fire({});
    assert.ok(el.classList.contains("is-glow"));
    s.feed.target = { id: "frame_glow_off" };
    s.fire({});
    assert.ok(!el.classList.contains("is-glow"));
    s.feed.target = { id: "frame_heartbeat" };
    s.feed.mapping = { value_field: "bpm" };
    s.fire({ bpm: 120 });
    assert.ok(el.classList.contains("is-beat"));
    assert.equal(ring.style.getPropertyValue("--frame-beat-ms"), "500ms");
    s.fire({ bpm: 0 });
    assert.ok(!el.classList.contains("is-beat"));
    s.feed.target = { id: "frame_color" };
    s.feed.mapping = { text_field: "color" };
    s.fire({ color: "#22c55e" });
    assert.equal(ring.style.getPropertyValue("--frame-color"), "#22c55e");
});

/* ------------------------------------------------------------------ viewer queue and ad countdown */

test("viewer queue block: rows with notes, playing line, closed and empty text", () => {
    const s = feedSetup('<div id="e" class="is-closed" data-spore-type="viewer_queue" data-spore-vq-rows="2" data-spore-vq-notes="true" ' +
        'data-spore-vq-closed="Closed!" data-spore-vq-empty="Type {command}"><div class="spore-vq-head"><span class="spore-vq-title"></span>' +
        '<span class="spore-vq-count"></span></div><div class="spore-vq-playing"></div><div class="spore-vq-list"></div><div class="spore-vq-foot"></div></div>',
    { source: { kind: "event", events: ["viewer_queue_update"] }, target: { id: "viewer_queue_show" } });
    const el = s.doc.getElementById("e");
    const q = (sel) => el.querySelector(sel).textContent;
    s.win.sporeInitWidgets();
    assert.equal(s.socket.emitted.filter((e) => e[0] === "viewer_queue_request_state").length, 1);
    assert.equal(q(".spore-vq-foot"), "Closed!");
    s.fire({ open: true, max: 10, command: "!hop", entries: [], playing: [] });
    assert.ok(!el.classList.contains("is-closed"));
    assert.equal(q(".spore-vq-foot"), "Type !hop");
    s.fire({ open: true, max: 10, entries: [{ position: 1, name: "Ann", note: "ann#1" }, { position: 2, name: "Bo" }, { position: 3, name: "Cy" }],
        playing: [{ name: "Di", note: "di.gg" }] });
    assert.equal(q(".spore-vq-count"), "3 / 10");
    assert.equal(q(".spore-vq-playing"), "Di (di.gg)");
    assert.deepEqual(el.querySelectorAll(".spore-vq-row").map((r) => r.textContent), ["1. Ann  ann#1", "2. Bo", "+1 more"]);
    assert.equal(q(".spore-vq-foot"), "");
});

test("ad countdown block: warning, break and idle", () => {
    const s = feedSetup('<div id="e" class="is-idle" data-spore-type="ad_countdown" data-spore-ad-warn="Ads in {time}" ' +
        'data-spore-ad-break="Back in {seconds}s"><div class="spore-ad-text"></div><div class="spore-ad-bar"><i></i></div></div>',
    { source: { kind: "event", events: ["ad_schedule_update"] }, target: { id: "ad_countdown_show" } });
    const el = s.doc.getElementById("e");
    const now = () => s.win.Date.now() / 1000;
    s.win.sporeInitWidgets();
    assert.equal(s.socket.emitted.filter((e) => e[0] === "ad_manager_request").length, 1);
    s.fire({ state: "warning", server_now: now(), next_ad_at: now() + 65, warn_seconds: 60 });
    assert.ok(!el.classList.contains("is-idle"));
    assert.equal(el.querySelector(".spore-ad-text").textContent, "Ads in 1:05");
    s.clock.tick(6000);
    assert.equal(el.querySelector(".spore-ad-text").textContent, "Ads in 0:59");
    s.fire({ state: "break", server_now: now(), break_ends_at: now() + 30, ad_seconds: 60 });
    assert.equal(el.getAttribute("data-state"), "break");
    assert.equal(el.querySelector(".spore-ad-text").textContent, "Back in 30s");
    assert.equal(el.querySelector(".spore-ad-bar i").style.width, "50%");
    s.clock.tick(31000);
    assert.ok(el.classList.contains("is-idle"));
    s.fire({ state: "idle", server_now: now() });
    assert.ok(el.classList.contains("is-idle"));
});

test("queue and ad control actions go to the server", () => {
    const s = setup();
    for (const a of ["queue_next", "queue_open", "ad_snooze", "ad_run_90"]) { s.I.sporeDispatchControlAction(a, {}, "tpl"); }
    assert.deepEqual(s.socket.emitted.filter((e) => e[0] === "viewer_queue_control").map((e) => plain(e[1]).op), ["next", "open"]);
    assert.deepEqual(s.socket.emitted.filter((e) => e[0] === "ad_manager_control").map((e) => plain(e[1])),
        [{ op: "snooze" }, { op: "run", length: 90 }]);
});

test("a feed on both alert events runs once per alert: the event this overlay's alert system gets", () => {
    for (const [system, heard] of [["queue", "next_alert"], ["instant", "instant_alert"]]) {
        const s = setup({ html: '<span id="e"></span>' });
        s.win.__sporeAlertSystem = system;
        const feed = { id: "a", v: 2, enabled: true, elementId: "e", source: { kind: "event", events: ["instant_alert", "next_alert"] },
            filters: { alert_types: ["bit"] }, value: { number: "{amt_cheered}" }, actions: [{ target: "set_text" }] };
        s.I.sporeFeedBind(feed);
        s.socket._recv(heard === "next_alert" ? "instant_alert" : "next_alert", { type: "cheer", amt_cheered: 1 });
        assert.equal(s.doc.getElementById("e").textContent, "", system + " ignores the other alert event");
        s.socket._recv(heard, { type: "cheer", amt_cheered: 500 });
        assert.equal(s.doc.getElementById("e").textContent, "500", system + " hears " + heard + " (a Twitch cheer is a bit alert)");
    }
    const s = setup();
    assert.deepEqual(plain(s.I.sporeFeedEvents(["instant_alert", "next_alert", "x"])), ["instant_alert", "next_alert", "x"], "unknown system keeps both");
    assert.deepEqual(plain(s.I.sporeFeedEvents(undefined)), []);
});

test("subathon: any sub adds time by quantity, including a nested if with missing fields", () => {
    for (const number of ["if({gift_qty} > 0, {gift_qty}, 1)", "if({gift_qty} > 0, {gift_qty}, if({cumulative_months} > 0, 1, 1))"]) {
        const s = subathonSetup('data-spore-subathon-initial="0"');
        s.win.__sporeAlertSystem = "queue";
        s.win.sporeInitWidgets();
        answerGetData(s, null);
        s.feed = { id: "f", v: 2, enabled: true, elementId: "e", source: { kind: "event", events: ["next_alert", "instant_alert"] },
            filters: { alert_types: ["sub", "resub", "giftsub"] }, value: { number }, actions: [{ target: "subathon_add", unit: "min" }] };
        s.I.sporeFeedBind(s.feed);
        const add = (ev, p) => { s.socket._recv(ev, p); return s.text(); };
        assert.equal(add("next_alert", { alert_type: "sub", tier: 1 }), "0:01:00", "a new sub has neither field and still adds 1");
        assert.equal(add("next_alert", { type: "sub", tier: "1000" }), "0:02:00");
        assert.equal(add("next_alert", { alert_type: "resub", cumulative_months: 7 }), "0:03:00");
        assert.equal(add("next_alert", { alert_type: "giftsub", gift_qty: 5 }), "0:08:00", "a gift of 5 adds 5");
        assert.equal(add("next_alert", { alert_type: "giftsub", gift_qty: "3" }), "0:11:00");
        assert.equal(add("next_alert", { alert_type: "giftsub" }), "0:12:00");
        assert.equal(add("next_alert", { alert_type: "follow" }), "0:12:00", "other alerts are ignored");
        assert.equal(add("instant_alert", { type: "sub" }), "0:12:00", "a queued overlay ignores the instant copy");
    }
});

test("a formula that is just one missing field gives no value; anything more counts it as 0", () => {
    const s = setup();
    const I = (number, payload) => plain(s.win.sporeFeedItem({ v: 2, value: { number }, actions: [] }, payload));
    assert.equal(I("{bpm}", { bpm: "" }).value, "");
    assert.equal(I("{ bpm }", {}).value, "");
    assert.equal(I("{bpm}", { bpm: 80 }).value, 80);
    assert.equal(I("{bpm} + 1", {}).value, 1);
    assert.equal(I("if({gift_qty} > 0, {gift_qty}, 1)", {}).value, 1);
});

/* ------------------------------------------------------------------ Archipelago feed */

const AP_LIB = "assets/default_assets/spore_studio/archipelago_feed.js";
const AP_HTML = '<div id="ap" data-spore-type="archipelago_feed" data-spore-ap-max-lines="3" data-spore-ap-newest="bottom" ' +
    'data-spore-ap-self-color="#123456"><div class="spore-ap-rows"></div></div>';
const apMsg = (id, extra) => Object.assign({ id, type: "ItemSend", category: "item", sender: "Mossling", receiver: "Brightcap",
    item: "Item " + id, item_class: "filler", location: "Chest" }, extra || {});

test("archipelago feed: asks for the backlog, fills it, then adds live lines once", () => {
    const s = setup({ html: AP_HTML, before: (win) => loadScript(win, AP_LIB, { expose: false }) });
    const el = s.doc.getElementById("ap");
    s.I.sporeBindArchipelago([el]);
    assert.deepEqual(s.socket.emitted.filter((e) => e[0] === "archipelago_request_backlog").length, 1);
    assert.equal(el.style.getPropertyValue("--ap-self"), "#123456");
    s.socket._recv("archipelago_backlog", { messages: [apMsg(1), apMsg(2)], status: {} });
    assert.equal(el.querySelectorAll(".spore-ap-row").length, 2);
    s.socket._recv("archipelago_message", apMsg(2));
    assert.equal(el.querySelectorAll(".spore-ap-row").length, 2, "a line the backlog drew isn't added again");
    s.socket._recv("archipelago_message", apMsg(3));
    s.socket._recv("archipelago_message", apMsg(4, { category: "chat" }));
    assert.deepEqual(el.querySelectorAll(".spore-ap-row").map((r) => r.textContent),
        ["Mossling sent Item 1 to Brightcap (Chest)", "Mossling sent Item 2 to Brightcap (Chest)", "Mossling sent Item 3 to Brightcap (Chest)"]);
    s.socket._recv("connect");
    assert.equal(s.socket.emitted.filter((e) => e[0] === "archipelago_request_backlog").length, 2, "asks again after a reconnect");
    s.socket._recv("archipelago_backlog", { messages: [] }); // the app restarted: ids start over
    s.socket._recv("archipelago_message", apMsg(1));
    assert.equal(el.querySelectorAll(".spore-ap-row").length, 1);
    s.socket._recv("archipelago_backlog", null);
    assert.equal(el.querySelectorAll(".spore-ap-row").length, 0);
});

test("archipelago feed: a rule drives it through Add a line; Clear the console empties it", () => {
    const s = setup({ html: AP_HTML, before: (win) => {
        loadScript(win, AP_LIB, { expose: false });
        win.__sporeFeeds = [{ id: "f1", elementId: "ap", enabled: true, actions: [{ target: "ap_add" }] }];
    } });
    const el = s.doc.getElementById("ap");
    s.I.sporeBindArchipelago([el]);
    s.socket._recv("archipelago_message", apMsg(1));
    assert.equal(el.querySelectorAll(".spore-ap-row").length, 0, "no built-in listener when a rule adds lines");
    s.I.sporeFeedTargets.ap_add({}, el, {}, apMsg(1));
    s.I.sporeFeedTargets.ap_add({}, el, {}, null);
    assert.equal(el.querySelectorAll(".spore-ap-row").length, 1);
    s.I.sporeFeedTargets.ap_clear({}, el);
    assert.equal(el.querySelectorAll(".spore-ap-row").length, 0);
    s.I.sporeBindArchipelago([]);
});

test("archipelago feed: loads its script on first use and replays what waited", () => {
    const s = setup({ html: AP_HTML });
    const el = s.doc.getElementById("ap");
    s.I.sporeArchipelagoAdd(el, apMsg(1));
    s.I.sporeArchipelagoAdd(el, apMsg(2));
    const tags = s.doc.querySelectorAll('script[src$="archipelago_feed.js"]');
    assert.equal(tags.length, 1);
    loadScript(s.win, AP_LIB, { expose: false });
    tags[0].onload();
    assert.equal(el.querySelectorAll(".spore-ap-row").length, 2);
});

/* ------------------------------------------------------------------ Hype Cup */

const HC_LIB = "assets/default_assets/spore_studio/hype_cup.js";
const HC_HTML = '<div id="cup" data-spore-type="hype_cup" style="width: 480px; height: 630px"></div>';
const marbles = (el) => el._sporeCup.sim.marbles.concat(el._sporeCup.sim.queue);

test("hype cup: without a rule it listens on its own; late pictures and months reach it", () => {
    const s = setup({ html: HC_HTML, before: (win) => loadScript(win, HC_LIB, { expose: false }) });
    const el = s.doc.getElementById("cup");
    s.I.sporeBindHypeCups([el]);
    s.socket._recv("instant_alert", { type: "follow", username: "Ann", alert_id: "f", platform: "twitch" });
    s.socket._recv("instant_alert", { type: "giftsub", gift_qty: 2, tier: 1, alert_id: "g" });
    assert.equal(marbles(el).length, 3);
    s.socket._recv("alert_images", { alert_id: "f", images: { avatar: "https://cdn.example/ann.png" } });
    assert.equal(marbles(el)[0].art[0].u, "https://cdn.example/ann.png");
    const r = marbles(el)[1].r;
    s.socket._recv("giftsub_duration_update", { alert_id: "g", duration_months: 6 });
    assert.ok(marbles(el)[1].r > r);
    for (const event of ["alert_images", "giftsub_duration_update", "instant_alert"]) { s.socket._recv(event, null); }
    assert.equal(s.socket.emitted.filter((e) => /twitch|streamer/.test(e[0])).length, 0, "asks Twitch for nothing");
    s.socket._recv("hype_cup_preview", { action: "fill", count: 9 });
    assert.equal(marbles(el).length, 3, "preview buttons only work in the preview");
    s.I.sporeBindHypeCups([]);
});

test("hype cup: rules drive it (drop, fill, empty, shake, break), and then it doesn't listen twice", () => {
    const s = setup({ html: HC_HTML, before: (win) => {
        loadScript(win, HC_LIB, { expose: false });
        win.__sporeFeeds = [{ id: "f1", elementId: "cup", enabled: true, actions: [{ target: "cup_drop" }] }];
    } });
    const el = s.doc.getElementById("cup"), T = s.I.sporeFeedTargets;
    s.I.sporeBindHypeCups([el]);
    const alert = { type: "donation", donation_amount: 5, alert_id: "t" };
    s.socket._recv("instant_alert", alert);
    assert.equal(marbles(el).length, 0);
    T.cup_drop({}, el, {}, alert);
    T.cup_drop({}, el, {}, null);
    assert.equal(marbles(el).length, 1);
    T.cup_fill({}, el, {}, null, { count: 4 });
    assert.equal(marbles(el).length, 5);
    T.cup_shake({}, el, {}, null);
    T.cup_empty({}, el, {}, null);
    T.cup_break({}, el, {}, null);
    assert.equal(marbles(el).filter((m) => m.force).length, 1);
});

test("hype cup: rules smash, quake, launch, float and slow it; preview buttons smash it", () => {
    const s = setup({ html: HC_HTML, before: (win) => {
        loadScript(win, HC_LIB, { expose: false });
        Object.defineProperty(win, "location", { value: { search: "?__preview_token=tok" }, configurable: true });
    } });
    const el = s.doc.getElementById("cup"), T = s.I.sporeFeedTargets;
    s.I.sporeBindHypeCups([el]);
    const cup = el._sporeCup, sim = cup.sim;
    T.cup_break({}, el, {}, null, { style: "hammer" });
    assert.equal(sim.state, "smash");
    assert.equal(sim.sm.style, "hammer");
    assert.equal(marbles(el).filter((m) => m.force).length, 0, "a smash, not the coin");
    T.cup_quake({}, el, {}, null, { seconds: 2 });
    assert.equal(sim.quakeT, 120);
    T.cup_float({}, el, {}, null, { seconds: 4 });
    assert.ok(sim.gScale < 1 && sim.gTimer === 240);
    const before = cup.slowUntil || 0;
    T.cup_slowmo({}, el, {}, null, { seconds: 3 });
    assert.ok(cup.slowUntil > before);
    T.cup_launch({}, el, {}, null, { power: 100 });
    s.socket._recv("hype_cup_preview", { action: "smash", style: "lightning", username: "Ann" });
    assert.deepEqual(plain(sim.waiting.map((w) => w[0])), ["lightning"], "waits for the hammer");
});

test("hype cup: loads its scripts on first use, modifiers first, and replays what waited", () => {
    const s = setup({ html: HC_HTML });
    const el = s.doc.getElementById("cup");
    s.I.sporeBindHypeCups([el]);
    s.socket._recv("instant_alert", { type: "follow", username: "Ann", alert_id: "f" });
    const mods = s.doc.querySelectorAll('script[src$="hype_cup_mods.js"]');
    assert.equal(mods.length, 1);
    assert.equal(s.doc.querySelectorAll('script[src$="hype_cup.js"]').length, 0, "one after the other");
    mods[0].onerror();  // the cup works without its modifiers
    const tags = s.doc.querySelectorAll('script[src$="hype_cup.js"]');
    assert.equal(tags.length, 1);
    loadScript(s.win, HC_LIB, { expose: false });
    tags[0].onload();
    assert.equal(marbles(el).length, 1);
});

test("hype cup: a preview Modifiers button drops one marble with that modifier", () => {
    const mods = JSON.stringify([{ name: "Glow", when: [{ if: "chance", n: 0 }], then: [{ at: "drop", do: "glow", c: "#ff0000" }] }]);
    const html = '<div id="cup" data-spore-type="hype_cup" data-spore-hc-mods="' + mods.replace(/"/g, "&quot;") + '" style="width: 480px; height: 630px"></div>';
    const s = setup({ html, before: (win) => {
        loadScript(win, "assets/default_assets/spore_studio/hype_cup_mods.js", { expose: false });
        loadScript(win, HC_LIB, { expose: false });
        Object.defineProperty(win, "location", { value: { search: "?__preview_token=tok" }, configurable: true });
    } });
    const el = s.doc.getElementById("cup");
    s.I.sporeBindHypeCups([el]);
    s.socket._recv("hype_cup_preview", { action: "mod_test", index: 0 });
    s.win.__clock.tick(500);
    assert.equal(marbles(el).length, 1);
    assert.equal(marbles(el)[0].look.glow, "#ff0000");
});

test("hype cup: preview Durability buttons and the damage / repair rule targets", () => {
    const html = '<div id="cup" data-spore-type="hype_cup" data-spore-hc-break-by="hp" style="width: 480px; height: 630px"></div>';
    const s = setup({ html, before: (win) => {
        loadScript(win, HC_LIB, { expose: false });
        Object.defineProperty(win, "location", { value: { search: "?__preview_token=tok" }, configurable: true });
    } });
    const el = s.doc.getElementById("cup");
    s.I.sporeBindHypeCups([el]);
    const sim = () => el._sporeCup.sim;
    s.socket._recv("hype_cup_preview", { action: "damage", percent: 25, style: "coin" });
    assert.equal(sim().damage, 0.25);
    s.socket._recv("hype_cup_preview", { action: "repair", percent: 100 });
    assert.equal(sim().damage, 0);
});

test("join hints fill in {command} for Q&A, song requests and the marble race; older texts stay (LIVEW-GAP-3)", () => {
    const hint = (type, attr, inner, target, sel, data) => {
        const s = feedSetup(`<div id="e" data-spore-type="${type}" ${attr}>${inner}</div>`,
            { source: { kind: "event", events: ["x"] }, target: { id: target } });
        s.win.sporeInitWidgets();
        s.fire(data);
        return s.doc.getElementById("e").querySelector(sel).textContent;
    };
    const qa = '<div class="spore-qa-name"></div><div class="spore-qa-text"></div><div class="spore-qa-count"></div>';
    const sq = '<div class="spore-sq-title"></div><div class="spore-sq-now"></div><div class="spore-sq-by"></div><div class="spore-sq-list"></div>';
    const ask = (text, data) => hint("qa_card", `data-spore-qa-empty="${text}"`, qa, "qa_show", ".spore-qa-text", data);
    assert.equal(ask("Ask with {command}", { showing: false, command: "!vraag" }), "Ask with !vraag");
    assert.equal(ask("Ask with {command}", { showing: false }), "Ask with !ask");
    assert.equal(ask("Ask with !ask", { showing: false, command: "!vraag" }), "Ask with !ask");
    assert.equal(hint("song_queue", 'data-spore-sq-empty="Use {command}"', sq, "song_queue_show", ".spore-sq-now", { playing: false, upcoming: [], command: "liedje" }), "Use !liedje");
    const s = mgSetup("marble_race", '<canvas class="spore-marble-canvas"></canvas>', "marble_show");
    s.el.setAttribute("data-spore-marble-join", "Type {command}");
    s.fire({ kind: "marble_race", phase: "joining", server_now: s.now(), ends_at: s.now() + 30, marble: { track_seed: 42, players: [], race: [], command: "!in" } });
    assert.equal(s.txt(".spore-mg-foot"), "Type !in");
});
