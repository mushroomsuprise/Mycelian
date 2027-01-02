// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The Slideshow block (kit/slideshow.js) on a fake overlay with a fake clock: reading the slides,
// taking turns, "for a while, every few minutes", pictures that don't load, and the actions.

import test from "node:test";
import assert from "node:assert/strict";
import { loadScript, makeWindow, plain } from "./helpers/env.mjs";

const DIR = "assets/default_assets/spore_studio/kit/";
const MIN = 60000;

function show(attrs = {}, opts = {}) {
    const win = opts.win || makeWindow();
    if (!win.SporeKit) { for (const f of ["kit", "slideshow"]) { loadScript(win, DIR + f + ".js", { expose: false }); } }
    const el = win.document.createElement("div"), saved = opts.saved || [];
    el.setAttribute("data-spore-kit", "slideshow");
    for (const [k, v] of Object.entries(attrs)) { el.setAttribute("data-spore-" + k.replace(/_/g, "-"), String(v)); }
    win.document.body.appendChild(el);
    let made = null;
    win.SporeKit.mount(el, { el, socket: null, preview: false, helix() {}, drives: () => false, emit() {},
        load: (cb) => cb(opts.doc === undefined ? null : opts.doc), save: (d) => saved.push(plain(d)) }, (b) => { made = b; });
    const host = el.querySelector(".spore-kit-slideshow");
    return { win, el, host, made, saved, show: made.show, clock: win.__clock, S: win.SporeKit.slides,
        now: () => (made.show.visible ? made.show.node.textContent : null), act: (t, o) => made.action(t, {}, {}, o || {}) };
}

test("slides: three parts, short forms typed by hand, and back again", () => {
    const { S } = show();
    const read = (t) => plain(S.parse(t)).map((s) => [s.seconds, s.picture, s.text]);
    assert.deepEqual(read("8 | /assets/a/logo.png | Hello | there\\nline 2"), [["8", "/assets/a/logo.png", "Hello | there\nline 2"]]);
    assert.deepEqual(read("Just text\n\n12 | Twelve seconds\n/assets/x.webp\n5 | https://x.test/a b\npic.png | Hi\nThis | that\n50"), [
        ["", "", "Just text"], ["12", "", "Twelve seconds"], ["", "/assets/x.webp", ""], ["5", "https://x.test/a b", ""], ["", "pic.png", "Hi"], ["", "", "This | that"], ["", "", "50"]]);
    const slides = [{ seconds: "", picture: "", text: "a\nb | c" }, { seconds: "5", picture: "https://x.test/a|b c.png", text: "" }, { seconds: "", picture: "", text: "" }, { seconds: "", picture: "odd", text: "7 | x" }];
    const again = plain(S.parse(S.stringify(slides)));
    assert.equal(again.length, 4, "an empty slide keeps its place");
    assert.deepEqual(again[0], slides[0]);
    assert.equal(again[1].picture, "https://x.test/a%7Cb%20c.png");
    assert.deepEqual(again[3], slides[3]);
    assert.equal(S.parse(Array(500).fill("x").join("\n")).length, 100);
    assert.deepEqual(read(null), []);
});

test("takes turns with each slide's own time, and only two slides are ever on the page", () => {
    const b = show({ sld_slides: "one\n3 | two\n | | \nthree", sld_seconds: 10 });
    assert.equal(b.now(), "one");
    assert.ok(!b.el.classList.contains("spore-kit-away"));
    b.clock.tick(10000); assert.equal(b.now(), "two");
    assert.equal(b.host.children.length, 2, "the old one fades out");
    b.clock.tick(700); assert.equal(b.host.children.length, 1);
    b.clock.tick(2300); assert.equal(b.now(), "three");
    b.clock.tick(10000); assert.equal(b.now(), "one");
    b.clock.tick(8 * 60 * MIN);
    assert.ok(b.host.children.length <= 2);
});

test("transitions: none swaps at once, slide moves, one slide stays still", () => {
    const none = show({ sld_slides: "one\ntwo", sld_transition: "none" });
    none.clock.tick(8000);
    assert.equal(none.now(), "two"); assert.equal(none.host.children.length, 1);
    const slide = show({ sld_slides: "one\ntwo", sld_transition: "slide", sld_transition_ms: 2000 });
    assert.ok(slide.host.classList.contains("is-sliding"));
    slide.clock.tick(8000);
    assert.ok(slide.host.children[0].classList.contains("is-out"));
    const single = show({ sld_slides: "one" });
    const node = single.show.node;
    single.clock.tick(MIN);
    assert.equal(single.show.node, node);
});

test("shuffled: every slide once a round, never twice in a row", () => {
    const b = show({ sld_slides: "a\nb\nc\nd", sld_order: "shuffle", sld_seconds: 1, sld_transition: "none" });
    const seen = [];
    for (let i = 0; i < 400; i++) { seen.push(b.now()); b.clock.tick(1000); }
    for (let i = 1; i < seen.length; i++) { assert.notEqual(seen[i], seen[i - 1]); }
    for (let i = 0; i < 400; i += 4) { assert.equal(new Set(seen.slice(i, i + 4)).size, 4); }
});

test("for a while, every few minutes: goes on with the next slide", () => {
    const b = show({ sld_slides: "a\nb\nc", sld_show: "every", sld_show_s: 20, sld_every_min: 5, sld_seconds: 8, sld_transition: "none" });
    assert.equal(b.now(), "a");
    b.clock.tick(16000); assert.equal(b.now(), "c");
    b.clock.tick(4000); assert.equal(b.now(), null);
    assert.ok(b.host.classList.contains("is-away"));
    b.clock.tick(1000); assert.ok(b.el.classList.contains("spore-kit-away"), "the block's own background goes too");
    b.clock.tick(5 * MIN - 21000 - 100); assert.equal(b.now(), null);
    b.clock.tick(200); assert.equal(b.now(), "a", "c was the last one");
    const always = show({ sld_slides: "a\nb", sld_show: "every", sld_show_s: 90, sld_every_min: 1 });
    always.clock.tick(10 * MIN);
    assert.ok(always.now(), "longer than the wait is all the time");
});

test("a refresh goes on where it was", () => {
    const attrs = { sld_slides: "a\nb\nc", sld_show: "every", sld_show_s: 20, sld_every_min: 5, sld_seconds: 30, sld_transition: "none" };
    const first = show(attrs), win = first.win;
    win.__clock.tick(5000);
    const during = show(attrs, { win, doc: first.saved.at(-1) });
    assert.equal(during.now(), "a");
    win.__clock.tick(14000); assert.equal(during.now(), "a");
    win.__clock.tick(1500); assert.equal(during.now(), null, "not its full time again");
    win.__clock.tick(MIN);
    const waiting = show(attrs, { win, doc: first.saved.at(-1) });
    assert.equal(waiting.now(), null);
    win.__clock.tick(4 * MIN - 10000); assert.equal(waiting.now(), "b");
    const late = show(attrs, { win, doc: { at: 5, next: 2 } });
    assert.equal(late.now(), "c");
    for (const doc of [{ at: Date.now() * 2, next: 1 }, { at: "x" }, {}]) { assert.ok(show(attrs, { win, doc }).now(), JSON.stringify(doc)); }
});

test("actions: next slide and one slide, also while it waits", () => {
    const b = show({ sld_slides: "a\n | | \nb\nc", sld_show: "every", sld_show_s: 10, sld_every_min: 5, sld_seconds: 60, sld_transition: "none" });
    b.act("slide_next"); assert.equal(b.now(), "b");
    b.clock.tick(10000); assert.equal(b.now(), null);
    b.act("slide_show", { slide: 4 }); assert.equal(b.now(), "c", "numbered as in the list, with the empty one");
    b.act("slide_show", { slide: 2 }); b.act("slide_show", { slide: 9 }); assert.equal(b.now(), "c");
    b.clock.tick(10000); assert.equal(b.now(), null);
    b.clock.tick(4 * MIN); assert.equal(b.now(), null, "the wait starts again");
    b.clock.tick(55000); assert.equal(b.now(), "a");
});

test("a picture that doesn't load: its text stays, a slide with nothing left is skipped", () => {
    const b = show({ sld_slides: "/assets/a.png | words\n/assets/gone.png\nlast", sld_transition: "none" });
    b.host.querySelector("img").onerror();
    assert.equal(b.now(), "words"); assert.equal(b.host.querySelectorAll("img").length, 0);
    b.show.loading.onerror();
    b.clock.tick(8000); assert.equal(b.now(), "last");
    const all = show({ sld_slides: "/assets/x.png\n/assets/y.png", sld_transition: "none" });
    for (let i = 0; i < 40; i++) {
        const img = all.host.querySelector("img");
        if (img) { img.onerror(); }
        if (all.show.loading) { all.show.loading.onerror(); }
        all.clock.tick(2000);
    }
    assert.ok(all.show.timer, "keeps trying");
});

test("text is text, no slides hide the block, and the editor shows the slide being edited", () => {
    const evil = '<img src=x onerror=alert(1)>';
    const b = show({ sld_slides: evil });
    assert.equal(b.now(), evil); assert.equal(b.host.querySelectorAll("img").length, 0);
    const none = show({ sld_slides: "" });
    assert.ok(none.el.classList.contains("spore-kit-away"));
    none.act("slide_next"); none.clock.tick(MIN);
    assert.equal(none.now(), null);
    const canvas = (props) => { const n = b.win.document.createElement("div"); b.win.SporeKit.preview(n, "slideshow", props, { w: 300, h: 200 }); return n.textContent; };
    assert.equal(canvas({ sld_slides: "a\nb" }), "a");
    b.S.focus = { value: b.S.stringify(b.S.parse("a\nb")), index: 1 };
    assert.equal(canvas({ sld_slides: "a\nb" }), "b");
    assert.equal(canvas({ sld_slides: "c\nd" }), "c", "another block's slides");
    assert.match(canvas({ sld_slides: "" }), /No slides yet/);
});
