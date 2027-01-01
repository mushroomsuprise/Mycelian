// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio: scaling one block or the whole template (editor.js; the math is in canvas_tools.js).
import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel, ELEMENT_TYPES } from "./helpers/editor_env.mjs";

const boot = (extra = {}) => bootEditor({ template: "zz", models: { zz: blankModel("zz", extra) } });
const node = (s, id) => s.$('.ss-element[data-spore-id="' + id + '"]');
const byId = (s, id) => s.E.state.model.elements.find((e) => e.id === id);
const el = (id, type, x, y, w, h, props = {}, more = {}) =>
    Object.assign({ id, type, position: { x, y }, size: { w, h }, props, category: "Elements" }, more);
const place = (e) => [e.position.x, e.position.y, e.size.w, e.size.h];
const api = (s) => s.win.SporeStudioEditor;

const boxed = () => ({
    elements: [
        el("box", "container", 100, 50, 200, 100, { border_radius: 10 }),
        el("title", "text", 20, 10, 100, 40, { text: "Hi", font_size: 20 },
            { parent_id: "box", placement: { anchor_h: "left", anchor_v: "top", offset_x: 20, offset_y: 10 } }),
        el("mid", "shape", 80, 40, 40, 20, {},
            { parent_id: "box", placement: { anchor_h: "center", anchor_v: "center", offset_x: 0, offset_y: 0 } }),
        el("other", "text", 600, 300, 100, 40, { text: "x", font_size: 20 }),
    ],
});

/* Every pixel setting in the inspector has to be known to the scaler, or say here why it isn't. */
test("no pixel setting is left out of scaling", async () => {
    const s = await boot();
    const NOT_SCALED = {
        hc_min_size: "marble sizes are for the stock cup and follow the cup's box", hc_max_size: "same",
        hc_popup_size: "same", hc_popup_x: "same", hc_popup_y: "same",
    };
    const known = new Set(s.win.SporeCanvasTools.SCALE_PROPS);
    for (const type of ELEMENT_TYPES) {
        for (const entry of api(s).propSchema(type)) {
            if (entry.type !== "number") { continue; }
            const px = /\bpx\b|pixel/i.test((entry.label || "") + " " + (entry.tooltip || "")) || entry.key === "font_size";
            if (!px || /^hc_\w+_size$/.test(entry.key) || NOT_SCALED[entry.key]) { continue; }
            assert.ok(known.has(entry.key), type + "." + entry.key + " is in pixels but doesn't scale");
        }
    }
});

test("scaling a container scales everything in it, keeps its corner and anchors, and undoes in one step", async () => {
    const s = await boot(boxed());
    const before = JSON.stringify(s.E.state.model.elements);
    const hist = s.E.state.history.length;
    assert.equal(api(s).scaleElementTo("box", 150), true);
    assert.deepEqual(place(byId(s, "box")), [100, 50, 300, 150]);
    assert.deepEqual(place(byId(s, "title")), [30, 15, 150, 60]);
    assert.equal(byId(s, "title").props.font_size, 30);
    assert.deepEqual(place(byId(s, "mid")), [120, 60, 60, 30], "a centered block stays centered");
    assert.deepEqual(place(byId(s, "other")), [600, 300, 100, 40]);
    assert.equal(node(s, "title").style.fontSize, "30px");
    assert.equal(s.E.state.history.length, hist + 1);
    // 100 % is the size it was made at.
    api(s).scaleElementTo("box", 100);
    assert.deepEqual(place(byId(s, "title")), [20, 10, 100, 40]);
    assert.equal(api(s).scaleElementTo("box", 100), false, "nothing to do");
    s.E.undo();
    s.E.undo();
    assert.equal(JSON.stringify(s.E.state.model.elements), before);
});

test("scale percent is kept in range, and nonsense changes nothing", async () => {
    const s = await boot(boxed());
    for (const bad of ["", "abc", 0, -50, null]) { assert.equal(api(s).scaleElementTo("other", bad), false, String(bad)); }
    assert.equal(api(s).scaleElementTo("nope", 150), false);
    api(s).scaleElementTo("other", 99999);
    assert.equal(byId(s, "other").ui_scale, 10);
});

test("the whole template with its canvas", async () => {
    const s = await boot(Object.assign(boxed(), {
        canvas_transforms: [{ id: "tf1", property: "translate_y", in_min: 0, in_max: 1, out_min: 0, out_max: 20 }],
    }));
    const plan = api(s).scaleTemplate(1.5, true);
    assert.deepEqual(plain(plan.canvas), { w: 1200, h: 600 });
    assert.deepEqual(plain(s.E.state.model.design), { width: 1200, height: 600 });
    assert.deepEqual(place(byId(s, "box")), [150, 75, 300, 150]);
    assert.deepEqual(place(byId(s, "title")), [30, 15, 150, 60]);
    assert.deepEqual(place(byId(s, "other")), [900, 450, 150, 60]);
    assert.equal(s.E.state.model.canvas_transforms[0].out_max, 30);
    assert.equal(s.$("#ss-canvas-w").value, "1200");
    s.E.undo();
    assert.deepEqual(plain(s.E.state.model.design), { width: 800, height: 400 });
});

test("the whole template on a canvas that keeps its size, and the canvas limits", async () => {
    const s = await boot({ elements: [el("a", "text", 700, 360, 100, 40, { text: "a", font_size: 20 })] });
    api(s).scaleTemplate(2, false);
    assert.deepEqual(place(byId(s, "a")), [600, 320, 200, 80], "stays in its corner");
    assert.deepEqual(plain(s.E.state.model.design), { width: 800, height: 400 });
    const plan = api(s).scaleTemplate(10, true);
    assert.equal(plan.limited, true);
    assert.equal(s.E.state.model.design.width, 7680);
});

test("Ctrl while dragging a handle scales the contents; without it only the box changes", async () => {
    const s = await boot(boxed());
    const drag = (id, dir, from, to, mods, end = "mouseup") => {
        const h = Array.from(node(s, id).children).find((n) => n.dataset && n.dataset.handle === dir);
        fire(s.win, h, "mousedown", { button: 0, clientX: from[0], clientY: from[1] });
        fire(s.win, s.doc, "mousemove", Object.assign({ clientX: to[0], clientY: to[1] }, mods));
        const live = node(s, id).style.transform;
        if (end) { fire(s.win, s.doc, end, Object.assign({ clientX: to[0], clientY: to[1] }, mods)); }
        return live;
    };
    const mod = s.win.SporeUI.isMac ? { metaKey: true } : { ctrlKey: true };
    // Alt: no snapping in the way of the numbers.
    const live = drag("box", "se", [300, 150], [400, 200], Object.assign({ altKey: true }, mod));
    assert.match(live, /^scale\(1\.5/);
    assert.deepEqual(place(byId(s, "box")), [100, 50, 300, 150]);
    assert.deepEqual([byId(s, "title").props.font_size, byId(s, "box").ui_scale], [30, 1.5]);
    assert.equal(node(s, "box").style.transform, "", "the stretch while dragging is gone");
    s.clock.tick(1000);
    drag("other", "se", [700, 340], [750, 400], { altKey: true });
    assert.deepEqual([byId(s, "other").props.font_size, byId(s, "other").size.w], [20, 150]);
    // From the top left the bottom right corner stays.
    s.clock.tick(1000);
    drag("box", "nw", [100, 50], [250, 125], Object.assign({ altKey: true }, mod));
    assert.deepEqual(place(byId(s, "box")), [250, 125, 150, 75]);
    assert.equal(byId(s, "title").props.font_size, 15);
    // Esc puts everything back.
    s.clock.tick(1000);
    const was = JSON.stringify(s.E.state.model.elements);
    drag("box", "se", [400, 200], [550, 275], Object.assign({ altKey: true }, mod), null);
    s.E.canvasGesture.cancel();
    assert.equal(JSON.stringify(s.E.state.model.elements), was);
});

test("the Scale field in Position shows and sets the percentage", async () => {
    const s = await boot(boxed());
    s.E.selectLayerById("other");
    const field = () => s.$('#ss-properties-host input[data-ss-layout="scale"]');
    assert.equal(field().value, "100");
    field().value = "200";
    fire(s.win, field(), "change");
    assert.equal(byId(s, "other").props.font_size, 40);
    assert.equal(field().value, "200");
    field().value = "";
    fire(s.win, field(), "change");
    assert.equal(field().value, "200", "an empty field keeps the scale");
});

test("the dialog: template with and without canvas, warnings, and Cancel", async () => {
    const s = await boot(Object.assign(boxed(), { advanced_js: "var a = 1;" }));
    const dlg = () => s.$(".ss-create-overlay .ss-scale-row") && s.$(".ss-create-overlay .ss-scale-row").closest(".ss-modal");
    const ok = () => dlg().querySelector(".ss-btn--primary");
    assert.equal(api(s).openScaleDialog(), true);
    assert.equal(ok().disabled, true, "100% changes nothing");
    assert.match(dlg().textContent, /Advanced JS/);
    dlg().querySelector('[data-pct="150"]').click();
    assert.match(dlg().querySelector(".ss-scale-result").textContent, /800 × 400 → 1200 × 600/);
    const toggle = dlg().querySelector(".ss-scale-canvas input");
    assert.equal(toggle.checked, true, "a small canvas grows along");
    toggle.checked = false;
    fire(s.win, toggle, "change");
    assert.equal(dlg().querySelector(".ss-form-error").hidden, false, "it no longer fits");
    toggle.checked = true;
    fire(s.win, toggle, "change");
    assert.equal(dlg().querySelector(".ss-form-error").hidden, true);
    ok().click();
    assert.equal(dlg(), null);
    assert.equal(s.E.state.model.design.width, 1200);
    // One block, and Cancel.
    api(s).openScaleDialog("other");
    assert.equal(dlg().querySelector('input[type="number"]').value, "150", "a block shows the scale it has");
    assert.equal(dlg().querySelector(".ss-scale-canvas"), null);
    dlg().querySelector('[data-pct="50"]').click();
    Array.from(dlg().querySelectorAll(".ss-btn")).find((b) => b.textContent === "Cancel").click();
    assert.equal(byId(s, "other").ui_scale, 1.5);
});

test("full-screen canvases keep their size unless asked; Template settings opens the dialog", async () => {
    const s = await boot(Object.assign(boxed(), { design: { width: 1920, height: 1080 } }));
    s.$("#ss-canvas-scale").click();
    assert.equal(s.$(".ss-scale-canvas input").checked, false);
});

test("templates made outside Spore Studio can't be scaled", async () => {
    const s = await bootEditor({ template: "follow" });
    assert.equal(api(s).openScaleDialog(), false);
    assert.equal(api(s).scaleTemplate(2, true), null);
    assert.equal(s.$("#ss-canvas-scale").disabled, true);
});

test("a scaled widget is drawn with its fixed paddings and pictures scaled too", async () => {
    const s = await boot();
    const np = await s.add("now_playing", 0, 0);
    const cover = () => Array.from(node(s, np.id).querySelectorAll("*")).find((n) => /px$/.test(n.style.width) && n.style.width === n.style.height);
    assert.equal(cover().style.width, "56px");
    api(s).scaleElementTo(np.id, 200);
    assert.equal(cover().style.width, "112px");
    const n = node(s, np.id);
    assert.deepEqual([n.style.gap, n.style.fontSize, n.style.width], ["20px", "36px", np.size.w + "px"]);
    assert.equal(np.props.font_size, 36, "drawing it doesn't change the settings");
    const poll = await s.add("poll", 0, 0);
    api(s).scaleElementTo(poll.id, 150);
    assert.equal(node(s, poll.id).style.getPropertyValue("--spore-k"), "1.5");
});

test("every block type can be scaled up and back", async () => {
    const s = await boot();
    for (const type of ELEMENT_TYPES) {
        const e = await s.add(type, 0, 0);
        const was = JSON.stringify(e.props);
        assert.equal(api(s).scaleElementTo(e.id, 200), true, type);
        assert.ok(node(s, e.id), type);
        api(s).scaleElementTo(e.id, 100);
        assert.equal(JSON.stringify(e.props), was, type);
    }
});
