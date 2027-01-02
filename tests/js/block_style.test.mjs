// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/block_style.js: numbers, long texts, rotation and slides, as the
// overlay runtime and the editor's canvas use them. The attributes and number formats are compared
// with block_style.py in tests/modules/test_spore_studio__block_style.py.

import test from "node:test";
import assert from "node:assert/strict";
import { setupRuntime } from "./helpers/spore_runtime.mjs";
import { plain } from "./helpers/env.mjs";

const setup = (html, opts = {}) => { const r = setupRuntime(Object.assign({ html }, opts)); return Object.assign(r, { S: r.win.SporeBlockStyle }); };

// Gives a fit block a layout: 10 px per letter at full size, 20 px per line, in a box of w x h.
function layout(el, w, h) {
    Object.defineProperty(el, "clientWidth", { configurable: true, get: () => w });
    Object.defineProperty(el, "clientHeight", { configurable: true, get: () => h });
}
function layoutBox(box, el) {
    let reads = 0;
    const k = () => (parseFloat(box.style.fontSize) || 100) / 100;
    const width = () => el.clientWidth;
    const lines = () => box.classList.contains("is-one-line") ? 1 : Math.max(1, Math.ceil(box.textContent.length * 10 * k() / width()));
    Object.defineProperty(box, "offsetHeight", { configurable: true, get: () => { reads += 1; return lines() * 20 * k(); } });
    Object.defineProperty(box, "offsetWidth", { configurable: true, get: width });
    Object.defineProperty(box, "scrollWidth", { configurable: true, get: width });
    return () => reads;
}

test("numbers: decimals and separators; anything else stays as written", () => {
    const { S } = setup("");
    assert.equal(S.formatNumber(1234567.5, 2, "comma"), "1,234,567.50");
    assert.equal(S.formatNumber(1.005, 2, ""), "1.01");
    assert.equal(S.formatNumber("Ann", 2, "comma"), "Ann");
    assert.equal(S.formatNumber(null, 2, "comma"), "");
});

test("a counter shows its numbers in the block's format, and keeps them while they tick up", () => {
    const { win, I, doc, clock } = setup('<div id="c" data-spore-num-decimals="1" data-spore-num-separator="comma"></div>');
    win.__sporeCounterMeta.c = { elementId: "c", format: "{value} / {max}", max: 5000, initial_value: 0,
        value_animation: { enabled: true, type: "tick_up", duration_ms: 100, easing: "linear" } };
    win.__sporeCounters.c = 1000;
    I.sporeCounterRender("c", { skipAnimation: true });
    assert.equal(doc.getElementById("c").textContent, "1,000.0 / 5,000.0");
    win.__sporeCounters.c = 2000;
    const seen = new Set();
    I.sporeCounterRender("c");
    for (let i = 0; i < 20; i++) { clock.tick(16); seen.add(doc.getElementById("c").textContent); }
    assert.equal(doc.getElementById("c").textContent, "2,000.0 / 5,000.0");
    assert.ok([...seen].every((t) => /^\d,\d{3}\.\d \/ 5,000\.0$/.test(t)), [...seen].join("; "));
});

test("a data display formats its value, also inside a rule's own text", () => {
    const { win, I, doc } = setup('<div id="d" data-spore-num-separator="dot"></div>');
    win.__sporeDataDisplays.push({ elementId: "d", format: "{value} bits" });
    I.sporeApplyDataDisplay(0, 12500);
    assert.equal(doc.getElementById("d").textContent, "12.500 bits");
    I.sporeApplyDataDisplay(0, 12500, "Ann2 cheered 12500!");
    assert.equal(doc.getElementById("d").textContent, "Ann2 cheered 12.500!");
    I.sporeApplyDataDisplay(0, 5, "user15 and 2.5");
    assert.equal(doc.getElementById("d").textContent, "user15 and 2.5", "part of another number isn't the value");
});

test("without a number format nothing changes", () => {
    const { win, I, doc } = setup('<div id="d"></div>');
    win.__sporeDataDisplays.push({ elementId: "d", format: "{value}" });
    I.sporeApplyDataDisplay(0, 1234.56);
    assert.equal(doc.getElementById("d").textContent, "1234.56");
});

test("the text on a progress bar follows its value", () => {
    const { win, I, doc } = setup('<div id="b" data-spore-num-separator="comma" data-spore-bar-text="{value}/{max} {left} {percent}% {other}">' +
        '<div class="spore-progress-track"><div class="spore-progress-fill"></div></div><div class="spore-progress-text"></div></div>');
    win.__sporeProgressBars = [{ elementId: "b", counter_id: "", max_kind: "fixed", max: 2000, near_goal_threshold: 90, near_goal_effect: "none", override_value: 1999 }];
    I.sporeUpdateProgressBars(null);
    assert.equal(doc.querySelector(".spore-progress-text").textContent, "1,999/2,000 1 99% {other}", "100% only when it is reached");
    win.__sporeProgressBars[0].override_value = 3000;
    I.sporeUpdateProgressBars(null);
    assert.equal(doc.querySelector(".spore-progress-text").textContent, "3,000/2,000 0 150% {other}");
});

test("shrink: letters get smaller until the text fits, and grow back for a short one", () => {
    const { S, doc, I } = setup('<div id="t" data-spore-text-fit="shrink">Ann</div>');
    const el = doc.getElementById("t");
    layout(el, 100, 20);
    S.fitText(el);
    const box = el.querySelector(".spore-fit-text");
    assert.equal(box.textContent, "Ann");
    layoutBox(box, el);
    I.sporeSetTextContent(el, "A very long name that runs on");
    const size = parseFloat(box.style.fontSize);
    assert.ok(size > 45 && size < 55, "two lines at half the size: " + size);
    assert.equal(el.querySelectorAll(".spore-fit-text").length, 1, "the text goes into the same box");
    I.sporeSetTextContent(el, "Bo");
    assert.equal(box.style.fontSize, "");
});

test("cut off: one line, or as many as the block has room for", () => {
    const { S, doc, I } = setup('<div id="t" data-spore-text-fit="cut">x</div>');
    const el = doc.getElementById("t");
    layout(el, 100, 65);
    S.fitText(el);
    const box = el.querySelector(".spore-fit-text");
    layoutBox(box, el);
    I.sporeSetTextContent(el, "A very long name that runs on and on");
    assert.equal(box.style.getPropertyValue("--spore-fit-lines"), "3");
    assert.ok(box.classList.contains("is-cut") && !box.classList.contains("is-one-line"));
    layout(el, 100, 30);
    S.fitText(el);
    assert.ok(box.classList.contains("is-one-line"));
});

test("a number that ticks up is measured at the start and the end, not in every frame", () => {
    const { win, I, doc, clock, S } = setup('<div id="c" data-spore-text-fit="shrink">0</div>');
    const el = doc.getElementById("c");
    layout(el, 40, 20);
    S.fitText(el);
    const reads = layoutBox(el.querySelector(".spore-fit-text"), el);
    win.__sporeCounterMeta.c = { elementId: "c", format: "{value}", initial_value: 0, value_animation: { enabled: true, type: "tick_up", duration_ms: 1000 } };
    win.__sporeCounters.c = 12345678;
    I.sporeCounterRender("c");
    const atStart = reads();
    assert.ok(atStart > 0);
    for (let i = 0; i < 40; i++) { clock.tick(16); }
    assert.equal(reads(), atStart, "40 frames without measuring");
    for (let i = 0; i < 40; i++) { clock.tick(16); }
    assert.ok(reads() > atStart);
    assert.equal(el.textContent, "12345678");
});

test("a hidden block is left alone until it has a size", () => {
    const { S, doc } = setup('<div id="t" data-spore-text-fit="shrink">A very long name</div>');
    const el = doc.getElementById("t");
    layout(el, 0, 0);
    S.fitText(el);
    assert.equal(el.querySelector(".spore-fit-text").style.fontSize || "", "");
});

test("a text that wraps keeps its plain element", () => {
    const { S, doc } = setup('<div id="t" data-spore-text-fit="wrap">A</div><div id="u">B</div>');
    S.fitAll(doc);
    assert.equal(doc.querySelectorAll(".spore-fit-text").length, 0);
});

test("rotation stays on under a rule's transform, around the block's own middle", () => {
    const { S, doc, I } = setup('<div id="t" data-spore-rotate="15"></div><div id="u"></div>');
    const el = doc.getElementById("t");
    I.sporeSetOwnTransform(el, "scale(2)");
    assert.equal(el.style.transform, "scale(2) rotate(15deg)");
    assert.equal(el.style.getPropertyValue("--spore-tf"), "scale(2) rotate(15deg)");
    I.sporeSetOwnTransform(el, "");
    assert.equal(el.style.transform, "rotate(15deg)");
    assert.equal(S.withRotation(el, "scale(2)", "0% 100%"), "scale(2) translate(50%, -50%) rotate(15deg) translate(-50%, 50%)");
    assert.equal(S.withRotation(el, "scale(2)", "left top"), "scale(2) translate(50%, 50%) rotate(15deg) translate(-50%, -50%)");
    I.sporeSetOwnTransform(doc.getElementById("u"), "scale(2)");
    assert.equal(doc.getElementById("u").style.transform, "scale(2)");
});

test("slides: the usual one needs nothing, another side or distance sets where it goes", () => {
    const { S, doc } = setup('<div id="sporeRoot"><div id="t"></div></div>');
    const el = doc.getElementById("t");
    S.slide(el, "in", "slideIn", "", "");
    S.slide(el, "in", "fade", "top", "long");
    assert.equal(el.classList.contains("spore-slide-in"), false);
    assert.equal(doc.getElementById("spore-slide-css"), null);
    S.slide(el, "in", "slideIn", "top", "");
    assert.ok(el.classList.contains("spore-slide-in"));
    assert.equal(el.style.getPropertyValue("--spore-sl-y"), "-30px");
    assert.ok(doc.getElementById("spore-slide-css"));
    S.slide(el, "out", "bounce", "", "long");
    assert.equal(el.style.getPropertyValue("--spore-sl-y"), "200px");
    S.slide(el, "in", "slideIn", "", "");
    assert.equal(el.classList.contains("spore-slide-in"), false, "the next usual slide is the usual one again");
});

test("off the canvas: as far as the block needs to be gone, without fading", () => {
    const { S, doc } = setup('<div id="sporeRoot"><div id="t"></div></div>');
    const el = doc.getElementById("t"), root = doc.getElementById("sporeRoot");
    root._rect = { left: 0, top: 0, width: 800, height: 400 };
    el._rect = { left: 100, top: 50, width: 200, height: 40 };
    S.slide(el, "in", "slideIn", "left", "off");
    assert.equal(el.style.getPropertyValue("--spore-sl-x"), "-330px");
    assert.equal(el.style.getPropertyValue("--spore-sl-o"), "var(--spore-op, 1)");
    S.slide(el, "out", "slideOut", "bottom", "off");
    assert.equal(el.style.getPropertyValue("--spore-sl-y"), "380px");
});

test("a rule's own slide wins over the Motion tab; Same as Motion tab follows it", () => {
    const { I, doc } = setup('<div id="t" data-spore-anim-in="slideIn" data-spore-slide-in="top long"></div>');
    const el = doc.getElementById("t");
    I.sporeSlideTiming(el, null, "in");
    assert.equal(el.style.getPropertyValue("--spore-sl-y"), "-150px");
    I.sporeSlideTiming(el, I.sporeFeedAnimOverride({ anim_in: "slideIn" }), "in");
    assert.equal(el.classList.contains("spore-slide-in"), false);
    assert.deepEqual(plain(I.sporeFeedAnimOverride({ anim_in: "slideIn", anim_in_side: "right" })), { animIn: "slideIn", slideIn: { side: "right" } });
    I.sporeSlideTiming(el, I.sporeFeedAnimOverride({ anim_in: "slideIn", anim_in_side: "right" }), "in");
    assert.equal(el.style.getPropertyValue("--spore-sl-x"), "30px");
});

test("effects with a direction", () => {
    const { I, doc } = setup('<div id="t" data-spore-anim-chain="bounce:200:left:long,shake:200::long,pulse:100"></div>');
    const el = doc.getElementById("t");
    I.sporeRunAnimChain(el);
    assert.ok(el.classList.contains("spore-slide-effect"));
    assert.equal(el.style.getPropertyValue("--spore-sl-x"), "-60px");
});

test("a picture that follows a counter keeps its turn, border and fit when it gets a wrapper", () => {
    const { I, doc } = setup('<div><img id="p" data-spore-rotate="10" style="width: 50px; border-style: solid; --spore-tf: rotate(10deg); transform: rotate(10deg);"></div>');
    const host = I.sporeEnsureCounterImageHost(doc.getElementById("p"));
    assert.equal(host.id, "p");
    assert.equal(host.style.borderStyle, "solid");
    assert.equal(host.style.transform, "rotate(10deg)");
    assert.equal(host.style.getPropertyValue("--spore-tf"), "rotate(10deg)");
    assert.equal(host.getAttribute("data-spore-rotate"), "10");
});
