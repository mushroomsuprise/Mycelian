// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The editor's own controls for kit blocks (kit_controls.js): the Slideshow's list of slides,
// in the real editor.

import test from "node:test";
import assert from "node:assert/strict";
import { fire } from "./helpers/env.mjs";
import { bootEditor, blankModel, setValue } from "./helpers/editor_env.mjs";

async function slides(value) {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz") } });
    s.win.SporeStudioEditor.addBlock("slideshow", { x: 0, y: 0 });
    if (value != null) { s.win.SporeStudioEditor.setElementProp(s.E.selectedElement().id, "sld_slides", value); s.win.SporeStudioEditor.refreshInspector(); }
    const cards = () => s.$("#ss-pane-properties").querySelectorAll(".ss-slides__card");
    return {
        s, cards,
        value: () => s.E.selectedElement().props.sld_slides,
        press(i, what) { fire(s.win, cards()[i].querySelector('[data-do="' + what + '"]'), "click"); },
        texts: () => cards().map((c) => c.querySelector("textarea").value),
        canvas: () => s.$(".spore-kit-slideshow").textContent
    };
}

test("one card per slide with named controls; typing, a picture and seconds are saved", async () => {
    const b = await slides("one\ntwo");
    assert.equal(b.cards().length, 2);
    for (const button of b.cards()[1].querySelectorAll("button")) { assert.match(button.getAttribute("aria-label"), /: slide 2$/); }
    assert.ok([...b.cards()[1].querySelectorAll("button")].some((x) => x.getAttribute("aria-label") === "Upload a picture: slide 2"), "a slide's picture can be uploaded here");
    setValue(b.s.win, b.cards()[1].querySelector("textarea"), "two\nlines | here");
    assert.equal(b.value(), " |  | one\n |  | two\\nlines | here");
    assert.equal(b.canvas(), "two\nlines | here", "the canvas follows the slide being edited");
    setValue(b.s.win, b.cards()[0].querySelector('input[type="number"]'), "0.2");
    assert.match(b.value(), /^1 \|  \| one/);
    const pic = b.cards()[0].querySelector('input[type="text"]');
    assert.equal(pic.getAttribute("aria-label"), "Picture of slide 1, web address");
    setValue(b.s.win, pic, "https://x.test/a.png");
    assert.match(b.value(), /^1 \| https:\/\/x\.test\/a\.png \| one/);
});

test("add, move, duplicate and remove, each one undo step", async () => {
    const b = await slides("one\ntwo\nthree");
    b.press(2, "up");
    assert.deepEqual(b.texts(), ["one", "three", "two"]);
    assert.equal(b.cards()[0].querySelector('[data-do="up"]').disabled, true);
    assert.equal(b.cards()[2].querySelector('[data-do="down"]').disabled, true);
    b.press(0, "copy");
    assert.deepEqual(b.texts(), ["one", "one", "three", "two"]);
    b.s.E.undo(); assert.deepEqual(b.texts(), ["one", "three", "two"]);
    b.s.E.undo(); assert.deepEqual(b.texts(), ["one", "two", "three"]);
    b.s.E.redo(); b.s.E.redo();
    b.press(0, "remove"); b.press(0, "remove");
    assert.deepEqual(b.texts(), ["three", "two"]);
    fire(b.s.win, b.s.$("#ss-pane-properties").querySelector(".ss-slides__add"), "click");
    assert.deepEqual(b.texts(), ["three", "two", ""]);
    assert.equal(b.value().split("\n").length, 3);
    b.press(0, "remove"); b.press(0, "remove"); b.press(0, "remove");
    assert.equal(b.value(), "");
    assert.match(b.s.$("#ss-pane-properties").querySelector(".ss-slides").textContent, /No slides yet/);
});

test("looking at another slide shows it on the canvas without changing anything", async () => {
    const b = await slides("one\ntwo");
    const before = b.value();
    fire(b.s.win, b.cards()[1].querySelector("textarea"), "focusin");
    assert.equal(b.canvas(), "two");
    assert.equal(b.value(), before);
});
