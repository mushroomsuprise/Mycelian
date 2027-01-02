// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/style_fields.js, through the real editor: the fields for text
// effect, box, fit, long texts, numbers and slides, the template's colors and the reset button.

import test from "node:test";
import assert from "node:assert/strict";
import { bootEditor, blankModel, prop, control, setValue } from "./helpers/editor_env.mjs";
import { plain } from "./helpers/env.mjs";

const blank = (elements = [], opts = {}) => bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", { elements }) } }, opts));
const host = (s) => s.$("#ss-properties-host");
const old = (type, props = {}) => ({ id: "old_1", type, position: { x: 0, y: 0 }, size: { w: 200, h: 40 }, props, bindings: [] });
const node = (s, id) => s.$('#ss-stage .ss-element[data-spore-id="' + id + '"]');
const set = (s, label, value) => setValue(s.win, prop(host(s), label).control, value, ["change"]);

test("text effect: color and strength appear with an effect, and None leaves the block as it was", async () => {
    const s = await blank([old("text", { text: "Hi" })]);
    const el = s.select("old_1");
    const before = JSON.stringify(el.props);
    assert.equal(prop(host(s), "Text effect").control.value, "none", "not \"(default)\"");
    assert.ok(!prop(host(s), "Effect color"));
    set(s, "Text effect", "outline");
    assert.equal(el.props.text_effect, "outline");
    assert.equal(node(s, "old_1").getAttribute("data-spore-text-effect"), "outline");
    assert.equal(node(s, "old_1").style.getPropertyValue("--spore-tx"), "3px");
    set(s, "Effect strength (px)", "5");
    assert.equal(node(s, "old_1").style.getPropertyValue("--spore-tx"), "5px");
    set(s, "Effect strength (px)", "");
    delete el.props.text_effect_strength;
    set(s, "Text effect", "none");
    assert.equal(JSON.stringify(el.props), before);
    assert.ok(!prop(host(s), "Effect color"));
});

test("undo takes a text effect back in one step", async () => {
    const s = await blank([old("text", { text: "Hi" })]);
    s.select("old_1");
    set(s, "Text effect", "glow");
    s.clock.tick(1000);
    s.E.undo();
    assert.equal(s.E.state.model.elements[0].props.text_effect, undefined);
});

test("an older block counts its first border or padding inside its size; an older border stays outside", async () => {
    const s = await blank([old("text", { text: "Hi" }), Object.assign(old("text", { border_width: 2 }), { id: "old_2" })]);
    const a = s.select("old_1");
    set(s, "Padding (px)", "8");
    assert.equal(a.border_inside, true);
    const b = s.select("old_2");
    set(s, "Padding (px)", "8");
    assert.equal(b.border_inside, undefined);
});

test("pictures: old ones stretch, new ones keep their shape, and Focus needs a fit", async () => {
    const s = await blank([old("image", { src: "a.png" }), Object.assign(old("video", { src: "a.mp4" }), { id: "old_2" })]);
    s.select("old_1");
    assert.equal(prop(host(s), "Fit").control.value, "fill");
    assert.ok(!prop(host(s), "Focus"));
    s.select("old_2");
    assert.equal(prop(host(s), "Fit").control.value, "cover", "a video always filled its block");
    assert.ok(prop(host(s), "Focus"));
    const el = await s.add("image");
    assert.equal(el.props.object_fit, "contain");
    set(s, "Fit", "cover");
    set(s, "Focus", "left top");
    const media = node(s, el.id);
    assert.equal(media.style.getPropertyValue("object-fit") || media.style.objectFit, "cover");
    assert.equal(el.props.object_position, "left top");
});

test("line breaks: on for new texts, and for an older one with its first typed break", async () => {
    const s = await blank([old("text", { text: "Hi" }), Object.assign(old("text", { text: "a\nb" }), { id: "old_2" })]);
    const fresh = await s.add("text");
    assert.equal(fresh.props.line_breaks, true);
    const a = s.select("old_1");
    set(s, "Text", "Hi\nyou");
    assert.equal(a.props.line_breaks, true);
    assert.equal(node(s, "old_1").style.whiteSpace, "pre-line");
    const b = s.select("old_2");
    set(s, "Text", "a\nb\nc");
    assert.equal(b.props.line_breaks, undefined, "its breaks never showed, so they don't show up now");
});

test("number format: counter, stat card and the text on a progress bar on the canvas", async () => {
    const s = await blank();
    const c = await s.add("counter");
    c.counter.initial_value = 12345;
    set(s, "Thousands separator", "comma");
    set(s, "Decimals", "1");
    assert.match(node(s, c.id).textContent, /^12,345\.0/);
    const bar = await s.add("progress_bar");
    assert.ok(!prop(host(s), "Decimals"), "no number without a text");
    set(s, "Text on the bar", "{value} of {max}");
    assert.equal(bar.props.color, "#ffffff");
    assert.match(node(s, bar.id).querySelector(".spore-progress-text").textContent, /^\d+ of \d+$/);
    assert.ok(prop(host(s), "Decimals"));
});

test("long texts: offered where a text can be too long, not while it scrolls", async () => {
    const s = await blank();
    const c = await s.add("counter");
    set(s, "If the text is too long", "shrink");
    assert.equal(node(s, c.id).getAttribute("data-spore-text-fit"), "shrink");
    assert.ok(node(s, c.id).querySelector(".spore-fit-text"));
    setValue(s.win, prop(host(s), "Scroll").control, true, ["change"]);
    s.E.renderAll();
    assert.ok(!prop(host(s), "If the text is too long"));
    assert.ok(!node(s, c.id).getAttribute("data-spore-text-fit"));
});

test("slide direction and distance show for an animation that moves", async () => {
    const s = await blank();
    const el = await s.add("text");
    const motion = s.$("#ss-motion-host") || host(s);
    const row = (label) => motion.querySelectorAll(".ss-form-row").find((r) => r.querySelector("label").textContent.trim() === label);
    assert.equal(row("Comes from").style.display, "none");
    setValue(s.win, control(motion, "Entrance"), "slideIn", ["change"]);
    assert.equal(row("Comes from").style.display, "");
    setValue(s.win, control(motion, "Comes from"), "top", ["change"]);
    setValue(s.win, control(motion, "Entrance distance"), "off", ["change"]);
    assert.equal(el.animations.anim_in_side, "top");
    assert.equal(node(s, el.id).getAttribute("data-spore-slide-in"), "top off");
    setValue(s.win, control(motion, "Comes from"), "", ["change"]);
    assert.ok(!("anim_in_side" in el.animations));
});

test("template colors: every color once, the most used first, fully see-through ones left out", async () => {
    const s = await blank();
    const colors = s.win.SporeStyleFields.templateColors({ elements: [
        { props: { color: "#FFF", background_color: "rgba(0,0,0,0.5)", text: "#123456 in a text" } },
        { props: { color: "#ffffff", fill_color: "rgb(1, 2, 3)", background_color: "rgba(0,0,0,0)", color_stops: [{ color: "#abc", stop: 0 }] } },
        { wheel_segments: [{ label: "#fedcba", color: "#22c55e" }], data_feed: [{ actions: [{ options: { property: "color", fixed: "#010101" } }] }] },
    ] });
    assert.deepEqual(plain(colors), ["#ffffff", "rgba(0,0,0,0.5)", "#010203", "#aabbcc", "#22c55e", "#010101"]);
    assert.deepEqual(plain(s.win.SporeStyleFields.templateColors(null)), []);
});

test("the color picker gets the template's colors", async () => {
    const s = await blank([old("text", { text: "Hi", color: "#12ab34" })]);
    s.select("old_1");
    let asked = null;
    s.win.MycelianColorPicker.open = (o) => { asked = o; };
    prop(host(s), "Color").wrap.querySelector(".ss-color__swatch").click();
    assert.deepEqual(plain(asked.presets), ["#12ab34"]);
});

test("a changed field has a button back to the default; one undo step, and the field keeps the focus", async () => {
    const s = await blank();
    const el = await s.add("text");
    const reset = (label) => prop(host(s), label).wrap.querySelector(".ss-prop-reset");
    assert.equal(reset("Size").hidden, true);
    assert.equal(prop(host(s), "Text").wrap.querySelector(".ss-prop-reset"), null, "what it says has no default worth going back to");
    set(s, "Size", "50");
    assert.equal(reset("Size").hidden, false);
    assert.equal(reset("Size").getAttribute("aria-label"), "Put Size back to the default");
    s.clock.tick(1000);
    reset("Size").click();
    assert.equal(el.props.font_size, 32);
    assert.equal(reset("Size").hidden, true);
    assert.equal(s.doc.activeElement, prop(host(s), "Size").control);
    s.E.undo();
    assert.equal(s.E.state.model.elements[0].props.font_size, 50);
    set(s, "Padding (px)", "4");
    reset("Padding (px)").click();
    assert.ok(!("padding" in s.E.state.model.elements[0].props));
});

test("a rule says where its slide comes from and goes to", async () => {
    const s = await blank();
    const words = s.win.SporeStyleFields.slideWords;
    assert.equal(words({ anim_in: "slideIn", anim_in_side: "top", anim_in_distance: "off" }, "in"), " from the top, from outside the canvas");
    assert.equal(words({ anim_out: "bounce", anim_out_side: "left", anim_out_distance: "long" }, "out"), " to the left, a long way");
    assert.equal(words({ anim_in: "slideIn" }, "in"), "");
    assert.equal(words({ anim_in: "fade", anim_in_side: "top" }, "in"), "", "left over from a slide picked before");
});
