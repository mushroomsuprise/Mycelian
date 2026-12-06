// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio canvas: zoom and pan, and drawing blocks the way the overlay draws them.
import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

async function blank(extra = {}, opts = {}) {
    return bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", extra) } }, opts));
}
const node = (s, el) => s.$('.ss-element[data-spore-id="' + el.id + '"]');
const zoomOf = (s) => s.E.state.canvasZoom;

/* ------------------------------------------------------------------ drawing like the overlay */

test("style props the exporter writes as CSS are drawn on the canvas too", async () => {
    const s = await blank();
    const t = await s.add("text", 0, 0, {
        text_transform: "uppercase", white_space: "nowrap", text_overflow: "ellipsis", box_shadow: "0 1px 2px #000",
        padding: 6, z_index: 3, speed: 9, mode: "count", scroll: false, list: { a: 1 },
    });
    const n = node(s, t);
    assert.deepEqual(
        [n.style.textTransform, n.style.whiteSpace, n.style.textOverflow, n.style.boxShadow, n.style.padding, n.style.zIndex],
        ["uppercase", "nowrap", "ellipsis", "0 1px 2px #000", "6px", "3"]);
    // Widget settings and non-CSS values are not styles.
    for (const k of ["speed", "mode", "scroll", "list"]) { assert.equal(n.style.getPropertyValue(k), "", k); }
});

test("a border width draws a solid border like the overlay, unless a style is set", async () => {
    const s = await blank();
    const dashed = await s.add("shape", 0, 0, { border_width: 2, border_style: "dashed", border_color: "red" });
    assert.deepEqual([node(s, dashed).style.borderWidth, node(s, dashed).style.borderStyle], ["2px", "dashed"]);
    const plainShape = await s.add("shape", 0, 0, { border_width: 0 });
    assert.equal(node(s, plainShape).style.borderStyle, "solid");
    const noWidth = await s.add("text", 0, 0, { border_color: "red" });
    assert.equal(node(s, noWidth).style.borderStyle, "");
    // A widget styles its own border; a progress bar draws it on the track.
    const poll = await s.add("poll", 0, 0, { border_width: 2 });
    assert.equal(node(s, poll).style.borderStyle, "");
    const bar = await s.add("progress_bar", 0, 0, { border_width: 3, border_color: "#fff" });
    const barNode = node(s, bar);
    assert.deepEqual([barNode.style.borderWidth, barNode.style.borderStyle, barNode.style.position], ["", "", ""]);
    assert.match(barNode.firstChild.style.border, /3px solid/);
});

test("without the style rules the canvas still draws its own props", async () => {
    const s = await blank({}, { routes: [["/api/spore-studio/style-rules", { status: 500, body: { error: "x" } }]] });
    assert.equal(s.E.state.styleRules, null);
    const t = await s.add("text", 0, 0, { text_transform: "uppercase", border_width: 1, color: "red" });
    assert.deepEqual([node(s, t).style.textTransform, node(s, t).style.borderStyle, node(s, t).style.color], ["", "solid", "red"]);
    assert.equal(s.E.buildStyleRules({}), null);
    assert.deepEqual(Object.keys(s.E.buildStyleRules({ non_style_keys: ["a"] }).pixel), []);
});

test("a raw background, a gradient fill and a text decoration are drawn as exported", async () => {
    const s = await blank();
    const a = await s.add("text", 0, 0, { background: "url(x.png)", background_color: "linear-gradient(90deg, red, blue)" });
    assert.match(node(s, a).style.backgroundImage, /url\(x\.png\), linear-gradient/);
    const b = await s.add("text", 0, 0, { background_color: "#123456", text_decoration: "overline" });
    assert.deepEqual([node(s, b).style.backgroundColor, node(s, b).style.textDecoration], ["#123456", "overline"]);
    const e = await s.add("shape", 0, 0, { shape_kind: "ellipse", border_radius: 4 });
    assert.equal(node(s, e).style.borderRadius, "50%");
});

test("image and video blocks show the media once it loads, and the name until then", async () => {
    const s = await blank();
    const img = await s.add("image", 0, 0, { src: "/assets/zz/pic.png" });
    let n = node(s, img);
    const pic = n.querySelector("img.ss-media-preview");
    assert.equal(pic.getAttribute("src"), "/assets/zz/pic.png");
    assert.ok(n.classList.contains("ss-media-empty"));
    assert.match(n.textContent, /img: \/assets\/zz\/pic\.png/);
    fire(s.win, pic, "load");
    assert.ok(!n.classList.contains("ss-media-empty"));
    assert.equal(n.textContent, "");
    assert.equal(pic.style.display, "");
    // Counter-driven images show their default picture.
    const counted = await s.add("image", 0, 0, { src: "a.png" });
    counted.src_mode = "from_counter";
    counted.counter_src = { default_src: "b.png" };
    s.E.renderStage();
    assert.equal(node(s, counted).querySelector("img").getAttribute("src"), "b.png");
    const vid = await s.add("video", 0, 0, { src: "/assets/zz/clip.mp4" });
    n = node(s, vid);
    const v = n.querySelector("video.ss-media-preview");
    assert.equal(v.getAttribute("src") || v.src, "/assets/zz/clip.mp4#t=0.1");
    assert.equal(v.style.objectFit, "cover");
    fire(s.win, v, "loadeddata");
    assert.ok(!n.classList.contains("ss-media-empty"));
    const gif = await s.add("video", 0, 0, { src: "a.gif#x", visual_kind: "image" });
    assert.ok(node(s, gif).querySelector("img"));
    const empty = await s.add("image", 0, 0, { src: "" });
    assert.equal(node(s, empty).querySelector("img"), null);
    assert.equal(node(s, empty).textContent, "(image)");
    // A load that lands after a redraw doesn't touch the old node.
    const late = node(s, img).querySelector("img");
    s.E.renderStage();
    fire(s.win, late, "load");
});

/* ------------------------------------------------------------------ zoom */

test("zoom sizes the scroll box, scales the canvas and is remembered per template", async () => {
    const s = await blank();
    const E = s.E;
    assert.equal(zoomOf(s), 1);
    E.setCanvasZoom(2);
    assert.deepEqual([s.$("#ss-stage-zoom").style.width, s.$("#ss-stage-zoom").style.height], ["1600px", "800px"]);
    assert.deepEqual([s.$("#ss-stage-scale").style.width, s.$("#ss-stage-scale").style.transform], ["800px", "scale(2)"]);
    assert.equal(s.$("#ss-stage").style.getPropertyValue("--ss-zoom"), "2");
    assert.equal(s.$("#ss-zoom-value").textContent, "200%");
    assert.deepEqual(JSON.parse(s.win.localStorage.getItem("mycelian-spore-canvas-zoom")), { zz: 2 });
    E.setCanvasZoom(100);
    assert.equal(zoomOf(s), 8);
    assert.equal(s.$("#ss-zoom-in").disabled, true);
    E.setCanvasZoom(0.001);
    assert.equal(zoomOf(s), 0.1);
    assert.equal(s.$("#ss-zoom-out").disabled, true);
    E.setCanvasZoom(NaN);
    assert.equal(zoomOf(s), 1);
    assert.equal(s.$("#ss-stage-scale").style.transform, "");
    // A canvas size change keeps the zoom.
    E.setCanvasZoom(0.5);
    E.state.model.design.width = 1000;
    E.renderStage();
    assert.equal(s.$("#ss-stage-zoom").style.width, "500px");
    // Reopening the template restores its zoom; a bad saved value falls back to a fit.
    s.win.localStorage.setItem("mycelian-spore-canvas-zoom", JSON.stringify({ zz: 3 }));
    E.restoreCanvasZoom();
    assert.equal(zoomOf(s), 3);
    s.win.localStorage.setItem("mycelian-spore-canvas-zoom", "not json");
    E.restoreCanvasZoom();
    assert.equal(zoomOf(s), 1);
    E.state.canvasZoom = "x";
    assert.equal(E.canvasZoom(), 1);
});

test("a template opens fitted the first time, never above 100%; Fit can go above", async () => {
    const s = await blank({ design: { width: 1920, height: 1080 } }, { init: true });
    const E = s.E;
    const wrap = s.$("#ss-canvas-wrap");
    wrap.clientWidth = 1000;
    wrap.clientHeight = 600;
    E.restoreCanvasZoom();
    assert.equal(zoomOf(s), 0.52); // (1000 / 1920) floored to whole percents
    E.state.model.design = { width: 200, height: 100 };
    E.restoreCanvasZoom();
    assert.equal(zoomOf(s), 1);
    fire(s.win, s.$("#ss-zoom-fit"), "click");
    assert.equal(zoomOf(s), 5);
    wrap.clientHeight = 0;
    assert.equal(E.fitCanvasZoom(true), 1);
});

test("zoom steps through set levels and keeps the point under the cursor in place", async () => {
    const s = await blank();
    const E = s.E;
    fire(s.win, s.$("#ss-zoom-in"), "click");
    assert.equal(zoomOf(s), 1.25);
    fire(s.win, s.$("#ss-zoom-out"), "click");
    fire(s.win, s.$("#ss-zoom-out"), "click");
    assert.equal(zoomOf(s), 0.75);
    E.state.canvasZoom = 2.2;
    E.stepCanvasZoom(-1);
    assert.equal(zoomOf(s), 2);
    E.state.canvasZoom = 8;
    E.stepCanvasZoom(1);
    assert.equal(zoomOf(s), 8);
    fire(s.win, s.$("#ss-zoom-value"), "click");
    assert.equal(zoomOf(s), 1);
    // Anchoring: the canvas sits at (100, 50); zooming 2x at (200, 150) scrolls by the growth.
    const wrap = s.$("#ss-canvas-wrap");
    s.$("#ss-stage-scale")._rect = { left: 100, top: 50, width: 800, height: 400 };
    E.setCanvasZoom(2, 200, 150);
    assert.deepEqual([wrap.scrollLeft, wrap.scrollTop], [100, 100]);
});

test("client points map to canvas pixels at any zoom", async () => {
    const s = await blank();
    const E = s.E;
    s.$("#ss-stage-scale")._rect = { left: 100, top: 50, width: 1600, height: 800 };
    E.setCanvasZoom(2);
    assert.deepEqual(plain(E.clientToStageLocal(300, 250)), { x: 100, y: 100 });
    const box = await s.add("container", 40, 20);
    assert.deepEqual(plain(E.clientPointInNode(node(s, box), 300, 250)), { x: 60, y: 80 });
    // Dragging 20 screen pixels at 200% moves a block 10 canvas pixels.
    const shape = await s.add("shape", 10, 10);
    fire(s.win, node(s, shape), "mousedown", { clientX: 130, clientY: 80 });
    fire(s.win, s.doc, "mousemove", { clientX: 140, clientY: 90 });
    fire(s.win, s.doc, "mousemove", { clientX: 150, clientY: 100 });
    fire(s.win, s.doc, "mouseup", { clientX: 150, clientY: 100 });
    assert.deepEqual(plain(shape.position), { x: 20, y: 20 });
});

test("Ctrl/Cmd + wheel and a pinch zoom; a plain wheel scrolls", async () => {
    const s = await blank();
    const wrap = s.$("#ss-canvas-wrap");
    const plainWheel = fire(s.win, wrap, "wheel", { deltaY: 100 });
    assert.equal(plainWheel.defaultPrevented, false);
    assert.equal(zoomOf(s), 1);
    const ev = fire(s.win, wrap, "wheel", { deltaY: -100, ctrlKey: true, clientX: 10, clientY: 10 });
    assert.equal(ev.defaultPrevented, true);
    assert.ok(zoomOf(s) > 1.2 && zoomOf(s) < 1.3);
    fire(s.win, wrap, "wheel", { deltaY: 3, deltaMode: 1, metaKey: true });
    assert.ok(zoomOf(s) < 1.2);
    const before = zoomOf(s);
    fire(s.win, wrap, "wheel", { deltaY: 1, deltaMode: 2, ctrlKey: true });
    assert.ok(zoomOf(s) < before);
    // WebKit pinch: gesture events, and the ctrl-wheel it may also send is ignored meanwhile.
    s.E.setCanvasZoom(1);
    const gesture = (type, scale) => {
        const g = new s.win.Event(type, { bubbles: true, cancelable: true });
        g.scale = scale;
        g.clientX = 0;
        g.clientY = 0;
        wrap.dispatchEvent(g);
        return g;
    };
    assert.equal(gesture("gesturestart").defaultPrevented, true);
    gesture("gesturechange", 2);
    assert.equal(zoomOf(s), 2);
    fire(s.win, wrap, "wheel", { deltaY: -100, ctrlKey: true });
    assert.equal(zoomOf(s), 2);
    gesture("gesturechange", 3);
    assert.equal(zoomOf(s), 3);
    gesture("gestureend");
    gesture("gesturechange", 5);
    assert.equal(zoomOf(s), 3, "no zoom after the gesture ends");
});

test("keyboard shortcuts zoom, reset and fit, but not while typing", async () => {
    const s = await blank();
    const key = (init, target) => fire(s.win, target || s.doc.body, "keydown", init);
    assert.equal(key({ key: "=", ctrlKey: true }).defaultPrevented, true);
    assert.equal(zoomOf(s), 1.25);
    key({ key: "+", metaKey: true });
    assert.equal(zoomOf(s), 1.5);
    key({ key: "-", ctrlKey: true });
    key({ key: "_", ctrlKey: true });
    assert.equal(zoomOf(s), 1);
    key({ key: "=", ctrlKey: true });
    key({ key: "0", ctrlKey: true });
    assert.equal(zoomOf(s), 1);
    key({ key: "=", ctrlKey: true });
    key({ key: ")", code: "Digit0", shiftKey: true });
    assert.equal(zoomOf(s), 1);
    const wrap = s.$("#ss-canvas-wrap");
    wrap.clientWidth = 1640;
    wrap.clientHeight = 808;
    key({ key: "!", code: "Digit1", shiftKey: true });
    assert.equal(zoomOf(s), 2);
    key({ key: "=", ctrlKey: true, altKey: true });
    assert.equal(zoomOf(s), 2);
    const input = s.$("#ss-canvas-w");
    assert.equal(key({ key: "=", ctrlKey: true }, input).defaultPrevented, false);
    assert.equal(zoomOf(s), 2);
    key({ key: "q" });
    assert.equal(zoomOf(s), 2);
});

test("Outlines toggles the editor marks and is remembered", async () => {
    const s = await blank();
    const stage = s.$("#ss-stage");
    const btn = s.$("#ss-zoom-bounds");
    assert.ok(stage.classList.contains("ss-show-bounds"));
    assert.equal(btn.getAttribute("aria-pressed"), "true");
    fire(s.win, btn, "click");
    assert.ok(!stage.classList.contains("ss-show-bounds"));
    assert.equal(btn.getAttribute("aria-pressed"), "false");
    assert.equal(s.win.localStorage.getItem("mycelian-spore-canvas-outlines"), "0");
    const again = await blank({}, { localStorage: { "mycelian-spore-canvas-outlines": "0" } });
    assert.ok(!again.$("#ss-stage").classList.contains("ss-show-bounds"));
    fire(again.win, again.$("#ss-zoom-bounds"), "click");
    assert.ok(again.$("#ss-stage").classList.contains("ss-show-bounds"));
});

test("Space + drag and middle-drag pan the canvas without touching blocks", async () => {
    const s = await blank();
    const wrap = s.$("#ss-canvas-wrap");
    const shape = await s.add("shape", 10, 10);
    s.E.state.selectedId = null;
    // Space only pans while the pointer is over the canvas.
    assert.equal(fire(s.win, s.doc.body, "keydown", { code: "Space", key: " " }).defaultPrevented, false);
    fire(s.win, wrap, "mouseenter");
    assert.equal(fire(s.win, s.doc.body, "keydown", { code: "Space", key: " " }).defaultPrevented, true);
    fire(s.win, s.doc.body, "keydown", { code: "Space", key: " " });
    assert.ok(wrap.classList.contains("ss-canvas-wrap--pan-ready"));
    wrap.scrollLeft = 200;
    wrap.scrollTop = 100;
    fire(s.win, node(s, shape), "mousedown", { button: 0, clientX: 50, clientY: 50 });
    assert.ok(wrap.classList.contains("ss-canvas-wrap--panning"));
    assert.equal(s.E.state.selectedId, null, "the block under the pointer isn't selected");
    fire(s.win, s.doc, "mousemove", { clientX: 30, clientY: 80 });
    assert.deepEqual([wrap.scrollLeft, wrap.scrollTop], [220, 70]);
    assert.deepEqual(plain(shape.position), { x: 10, y: 10 });
    fire(s.win, s.doc, "mouseup", {});
    assert.ok(!wrap.classList.contains("ss-canvas-wrap--panning"));
    fire(s.win, s.doc, "mousemove", { clientX: 0, clientY: 0 });
    assert.deepEqual([wrap.scrollLeft, wrap.scrollTop], [220, 70]);
    fire(s.win, s.doc.body, "keyup", { code: "Space", key: " " });
    assert.ok(!wrap.classList.contains("ss-canvas-wrap--pan-ready"));
    // Middle button pans without Space; its auto-scroll is suppressed.
    fire(s.win, wrap, "mousedown", { button: 1, clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: -10, clientY: 0 });
    assert.equal(wrap.scrollLeft, 230);
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(fire(s.win, wrap, "auxclick", { button: 1 }).defaultPrevented, true);
    assert.equal(fire(s.win, wrap, "auxclick", { button: 2 }).defaultPrevented, false);
    // A plain left click still reaches the block.
    fire(s.win, node(s, shape), "mousedown", { button: 0, clientX: 15, clientY: 15 });
    fire(s.win, s.doc, "mouseup", { clientX: 15, clientY: 15 });
    assert.equal(s.E.state.selectedId, shape.id);
    // Losing focus lets go of Space.
    fire(s.win, s.doc.body, "keydown", { code: "Space", key: " " });
    fire(s.win, s.win, "blur");
    assert.ok(!wrap.classList.contains("ss-canvas-wrap--pan-ready"));
    fire(s.win, wrap, "mouseleave");
});

test("the zoom bar shows the cursor position in canvas pixels", async () => {
    const s = await blank();
    const wrap = s.$("#ss-canvas-wrap");
    const pos = s.$("#ss-zoom-pos");
    s.$("#ss-stage-scale")._rect = { left: 100, top: 50, width: 1600, height: 800 };
    s.E.setCanvasZoom(2);
    fire(s.win, wrap, "mousemove", { clientX: 301, clientY: 251 });
    assert.equal(pos.textContent, "100, 100");
    fire(s.win, wrap, "mousemove", { clientX: 50, clientY: 251 });
    assert.equal(pos.textContent, "");
    fire(s.win, wrap, "mousemove", { clientX: 301, clientY: 251 });
    fire(s.win, wrap, "mouseleave");
    assert.equal(pos.textContent, "");
});
