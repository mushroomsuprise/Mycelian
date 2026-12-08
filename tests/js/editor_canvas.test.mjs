// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio canvas: zoom and pan, and drawing blocks the way the overlay draws them.
import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain, loadScript } from "./helpers/env.mjs";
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
    // Poll, prediction and stat card draw a plain border like the overlay (PA10 / PA11).
    const poll = await s.add("poll", 0, 0, { border_width: 2 });
    assert.equal(node(s, poll).style.borderStyle, "solid");
    const stat = await s.add("stat_card", 0, 0, { border_width: 2 });
    assert.equal(node(s, stat).style.borderStyle, "solid");
    // Other widgets style their own border; a progress bar draws it on the track.
    const wheel = await s.add("wheel", 0, 0, { border_width: 2 });
    assert.equal(node(s, wheel).style.borderStyle, "");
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

test("an empty video names its kind, and the media name clips in its own span", async () => {
    const s = await blank();
    const vid = await s.add("video", 0, 0, { src: "" });
    assert.equal(node(s, vid).textContent, "(video)");
    assert.ok(node(s, vid).querySelector(".ss-media-label"));
    vid.props.visual_kind = "image";
    vid.props.audio_src = "a.mp3";
    s.E.renderStage();
    assert.equal(node(s, vid).textContent, "(gif/img) + audio");
    const named = await s.add("video", 0, 0, { src: "clip.mp4" });
    assert.equal(node(s, named).textContent, "video: clip.mp4");
    // Audio: the label is a span (ellipsis) and the box height caps its size at low zoom.
    const snd = await s.add("audio", 0, 0, { src: "ding.mp3" });
    const an = node(s, snd);
    assert.equal(an.querySelector(".ss-audio-label").textContent, "♫ ding.mp3");
    assert.equal(an.style.getPropertyValue("--ss-box-h"), snd.size.h + "px");
});

test("widget panels draw the Background setting over their own fill, like the overlay", async () => {
    const s = await blank();
    const plainQueue = await s.add("song_queue");
    assert.equal(node(s, plainQueue).style.background, "rgba(15,15,25,.85)");
    for (const type of ["song_queue", "qa_card", "shoutout_card", "viewer_queue", "ad_countdown", "live_chart",
        "trivia", "marble_race", "bar_race", "plinko", "instant_replay", "cam_frame"]) {
        const el = await s.add(type, 0, 0, { background_color: "#7f1d1d" });
        assert.equal(node(s, el).style.backgroundColor, "#7f1d1d", type);
    }
    const grad = await s.add("live_chart", 0, 0, { background_color: "linear-gradient(90deg, red, blue)" });
    assert.equal(node(s, grad).style.backgroundImage, "linear-gradient(90deg, red, blue)");
});

test("V-align center and bottom lay widgets out like the overlay; top keeps their own layout", async () => {
    const s = await blank();
    const jc = (el) => [node(s, el).style.display, node(s, el).style.flexDirection, node(s, el).style.justifyContent];
    const list = await s.add("list", 0, 0, { vertical_align: "bottom" });
    assert.deepEqual(jc(list), ["flex", "column", "flex-end"]);
    const board = await s.add("leaderboard", 0, 0, { vertical_align: "center" });
    assert.deepEqual(jc(board), ["flex", "column", "center"]);
    const queue = await s.add("song_queue", 0, 0, { vertical_align: "bottom" });
    assert.equal(jc(queue)[2], "flex-end");
    // A widget that centers itself stays centered at top, as the overlay's class does.
    const qa = await s.add("qa_card", 0, 0, { vertical_align: "top" });
    assert.equal(jc(qa)[2], "center");
    const qaBottom = await s.add("qa_card", 0, 0, { vertical_align: "bottom" });
    assert.equal(jc(qaBottom)[2], "flex-end");
    // Widgets without a V-align field keep their layout.
    const card = await s.add("stat_card", 0, 0, { vertical_align: "bottom" });
    assert.deepEqual(jc(card), ["flex", "", ""]);
});

test("now playing and stat card have no inset, like the overlay's CSS", async () => {
    const s = await blank();
    const np = await s.add("now_playing");
    assert.equal(node(s, np).style.padding, "");
    assert.match(node(s, np).firstChild.style.cssText, /width:\s*56px;\s*height:\s*56px/);
    const card = await s.add("stat_card");
    assert.equal(node(s, card).style.padding, "");
});

test("blocks that start hidden draw as clickable ghosts (explicit or from a show binding)", async () => {
    const s = await blank();
    const ghost = (el) => node(s, el).classList.contains("ss-element--start-hidden");
    const t = await s.add("text", 0, 0, { text: "hi" });
    assert.equal(ghost(t), false);
    t.start_hidden = true;
    s.E.renderStage();
    assert.equal(ghost(t), true);
    const auto = await s.add("text", 0, 0, { text: "auto" });
    auto.bindings = [{ action: "show", event: "instant_alert" }];
    s.E.renderStage();
    assert.equal(ghost(auto), true);
    auto.start_hidden = false;
    s.E.renderStage();
    assert.equal(ghost(auto), false);
    // Selecting one (e.g. from the outline) still marks it selected so it draws in full.
    s.select(t.id);
    assert.ok(node(s, t).classList.contains("selected") && ghost(t));
    // A ghost can be clicked on the canvas: in an alert nearly every block starts hidden.
    s.select(auto.id);
    auto.start_hidden = true;
    s.E.renderStage();
    fire(s.win, node(s, t), "mousedown", { button: 0, clientX: 5, clientY: 5 });
    fire(s.win, s.doc, "mouseup", { clientX: 5, clientY: 5 });
    assert.equal(s.E.state.selectedId, t.id);
});

test("overlapping ghosts: the most visible block under the pointer takes the click", async () => {
    const s = await blank();
    // Two hidden-at-start panels, the second drawn on top; a plain block inside the first.
    const entry = await s.add("container", 0, 0);
    const kid = await s.add("text", 0, 0, { text: "kid" });
    kid.parent_id = entry.id;
    const winner = await s.add("container", 0, 0);
    entry.start_hidden = true;
    winner.start_hidden = true;
    s.E.renderStage();
    const press = (top, under) => {
        s.doc.elementsFromPoint = () => [node(s, top), ...under.map((e) => node(s, e))];
        fire(s.win, node(s, top), "mousedown", { button: 0, clientX: 5, clientY: 5 });
        fire(s.win, s.doc, "mouseup", { clientX: 5, clientY: 5 });
    };
    s.select(null);
    // The covering ghost panel hands the click to the block inside the other hidden panel.
    press(winner, [kid, entry]);
    assert.equal(s.E.state.selectedId, kid.id);
    // A block picked in Layers keeps the press even when a ghost covers it.
    s.select(entry.id);
    press(winner, [kid, entry]);
    assert.equal(s.E.state.selectedId, entry.id);
    // A hidden-at-start block never hands the click to its own (visible) container.
    const box = await s.add("container", 0, 0);
    const counter = await s.add("text", 0, 0, { text: "0" });
    counter.parent_id = box.id;
    counter.start_hidden = true;
    s.E.renderStage();
    s.select(null);
    press(counter, [box]);
    assert.equal(s.E.state.selectedId, counter.id);
});

test("a progress bar with no counter shows a sample fill", async () => {
    const s = await blank();
    const bar = await s.add("progress_bar", 0, 0, { fill_color: "#f00" });
    const fill = node(s, bar).firstChild.firstChild;
    assert.equal(fill.style.width, "60%");
    assert.match(node(s, bar).title, /sample fill/);
    // Widgets that clip their content keep the resize handle inside the box.
    const card = await s.add("stat_card");
    assert.ok(node(s, card).classList.contains("ss-element--clips"));
});

test("a poll with no options shows a sample poll", async () => {
    const s = await blank();
    const poll = await s.add("poll", 0, 0, { title: "Vote!" });
    const n = node(s, poll);
    assert.ok(n.querySelectorAll(".spore-poll-name").length > 0);
    assert.equal(n.querySelector(".spore-poll-name").textContent, "Pizza");
    assert.match(n.title, /^Sample poll/);
    // The sample doesn't tick.
    s.E.tickPollPreviewClock(n, poll, s.E.pollPreviewBucket(poll.id));
    assert.equal(n.querySelector(".spore-poll-chip").textContent, "01:15");
});

test("the prediction preview draws its timer bar and ticks it; one predictor reads as one", async () => {
    const s = await blank();
    const E = s.E;
    const pred = await s.add("prediction");
    let n = node(s, pred);
    // Sample: a part-full bar.
    assert.equal(n.querySelector(".spore-pred-timer").hidden, false);
    assert.equal(n.querySelector(".spore-pred-timer-fill").style.width, "60%");
    const bucket = E.pollPreviewBucket(pred.id);
    const now = s.win.Date.now() / 1000;
    bucket.data = { status: "active", prediction_id: "p1", locks_at: now + 100, outcomes: [
        { id: "a", name: "Yes", color: "blue", users: 1, points: 10, percent: 50 },
        { id: "b", name: "No", color: "pink", users: 2, points: 10, percent: 50 }] };
    E.paintPredictionPreview(n, pred, bucket);
    assert.equal(n.querySelector(".spore-pred-timer-fill").style.width, "100%");
    assert.ok(n.querySelector(".spore-pred-stat.is-users.is-one"));
    assert.equal(n.querySelectorAll(".spore-pred-stat.is-users.is-one").length, 1);
    s.clock.tick(50000);
    E.tickPredictionPreviewClock(n, bucket);
    assert.equal(n.querySelector(".spore-pred-timer-fill").style.width, "50%");
    // Locked or turned off: no bar.
    bucket.data = Object.assign({}, bucket.data, { status: "locked" });
    E.paintPredictionPreview(n, pred, bucket);
    assert.equal(n.querySelector(".spore-pred-timer").hidden, true);
    pred.props.show_timer_bar = false;
    bucket.data = null;
    E.paintPredictionPreview(n, pred, bucket);
    assert.equal(n.querySelector(".spore-pred-timer").hidden, true);
});

test("the game panel says why it shows the sample game", async () => {
    const s = await blank();
    const E = s.E;
    loadScript(s.win, "assets/default_assets/spore_studio/game_panel.js", { expose: false });
    E.__eval("trackerGamesCache = [{ key: 'steam:1', platform: 'steam', id: '1', title: 'Hades' }]; trackerBacklogCache = [];");
    const gp = await s.add("game_panel", 0, 0, { game_source: "selected", game_keys: "" });
    assert.match(node(s, gp).title, /Pick a game in Properties/);
    gp.props.game_source = "backlog";
    E.renderStage();
    assert.match(node(s, gp).title, /No games with goals yet/);
    E.__eval("trackerGamesCache = [];");
    E.renderStage();
    assert.match(node(s, gp).title, /once the Games Tracker has some/);
});

test("emote rain preview spreads its emotes out", async () => {
    const s = await blank();
    const rain = await s.add("emote_rain");
    const pts = node(s, rain).querySelectorAll("img").map((img) => [parseFloat(img.style.left), parseFloat(img.style.top)]);
    assert.equal(pts.length, 14);
    for (let i = 0; i < pts.length; i += 1) {
        for (let j = i + 1; j < pts.length; j += 1) {
            const d = Math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1]);
            assert.ok(d > 10, "emotes " + i + " and " + j + " overlap: " + d);
        }
    }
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
    // Off at the limit with aria-disabled (CV14): a real `disabled` dropped focus to the page.
    assert.equal(s.$("#ss-zoom-in").getAttribute("aria-disabled"), "true");
    assert.equal(s.$("#ss-zoom-in").disabled, false);
    s.$("#ss-zoom-in").focus();
    s.$("#ss-zoom-in").click();
    assert.equal(zoomOf(s), 8, "pressing it does nothing");
    assert.equal(s.doc.activeElement, s.$("#ss-zoom-in"), "and it keeps focus");
    E.setCanvasZoom(0.001);
    assert.equal(zoomOf(s), 0.1);
    assert.equal(s.$("#ss-zoom-out").getAttribute("aria-disabled"), "true");
    assert.equal(s.$("#ss-zoom-in").getAttribute("aria-disabled"), "false");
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
    // A left drag on empty canvas pans too, once it really moves; a still press doesn't.
    fire(s.win, s.doc.getElementById("ss-stage"), "mousedown", { button: 0, clientX: 100, clientY: 100 });
    fire(s.win, s.doc, "mousemove", { clientX: 102, clientY: 101 });
    assert.equal(wrap.scrollLeft, 230);
    assert.ok(!wrap.classList.contains("ss-canvas-wrap--panning"));
    fire(s.win, s.doc, "mousemove", { clientX: 90, clientY: 100 });
    assert.ok(wrap.classList.contains("ss-canvas-wrap--panning"));
    assert.equal(wrap.scrollLeft, 240);
    fire(s.win, s.doc, "mouseup", {});
    assert.ok(!wrap.classList.contains("ss-canvas-wrap--panning"));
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

/* ------------------------------------------------------------------ dragging, nesting and placement */

// Two containers side by side; the stage maps client pixels 1:1 (zoom 100%, stage at 0,0).
async function twoBoxes() {
    const s = await blank();
    const a = await s.add("container", 100, 50);
    const b = await s.add("container", 400, 50);
    const kid = await s.add("text", 10, 10, null, a.id);
    a.size = { w: 200, h: 100 };
    b.size = { w: 200, h: 100 };
    // A new block is fitted inside its container; these tests want a small one at 10,10.
    kid.size = { w: 60, h: 20 };
    kid.position = { x: 10, y: 10 };
    s.E.syncPlacementFromPosition(kid, a);
    s.E.renderAll();
    const layout = () => {
        node(s, a)._rect = { left: 100, top: 50, width: 200, height: 100 };
        node(s, b)._rect = { left: 400, top: 50, width: 200, height: 100 };
        s.doc._elementFromPoint = s.$("#ss-stage");
    };
    layout();
    return { s, a, b, kid, layout };
}
function dragEl(s, el, from, to, opts = {}) {
    const mods = { altKey: !!opts.altKey };
    fire(s.win, node(s, el), "mousedown", { clientX: from[0], clientY: from[1], button: opts.button || 0, buttons: opts.buttons || 0 });
    fire(s.win, s.doc, "mousemove", Object.assign({ clientX: (from[0] + to[0]) / 2, clientY: (from[1] + to[1]) / 2 }, mods));
    fire(s.win, s.doc, "mousemove", Object.assign({ clientX: to[0], clientY: to[1] }, mods));
    if (opts.during) { opts.during(); }
    fire(s.win, s.doc, "mouseup", Object.assign({ clientX: to[0], clientY: to[1], button: opts.button || 0 }, mods));
}
const inspectorValue = (s, label) => {
    const row = s.$$("#ss-properties-host .ss-form-row").find((r) => {
        const l = r.querySelector("label");
        return l && l.textContent.trim() === label;
    });
    return row ? row.querySelector("input").value : null;
};

test("a nested block dragged up/left past its container's corner isn't clamped; X/Y follow the drag", async () => {
    const { s, a, kid } = await twoBoxes();
    // Grab the child 55,15 into it and move 25 left, 20 up: the pointer stays inside its container.
    dragEl(s, kid, [165, 75], [140, 55]);
    assert.equal(kid.parent_id, a.id);
    assert.deepEqual(plain(kid.position), { x: -15, y: -10 }, "no clamp at the container's corner");
    assert.deepEqual([kid.placement.offset_x, kid.placement.offset_y], [-15, -10]);
    assert.equal(inspectorValue(s, "X"), "-15", "the inspector is redrawn after a drag");
    assert.equal(inspectorValue(s, "Y"), "-10");
    // Dragged on out over open canvas: it goes to the canvas exactly where the pointer put it.
    let highlightRoot = null;
    dragEl(s, kid, [90, 45], [45, 25], {
        during: () => { highlightRoot = s.$("#ss-stage").classList.contains("ss-drop-target-root"); },
    });
    assert.equal(highlightRoot, true, "the canvas is highlighted as the drop target");
    assert.equal(kid.parent_id, undefined);
    assert.deepEqual(plain(kid.position), { x: 40, y: 20 });
});

test("a block dragged from one container into another lands in that one; Alt only turns snapping off", async () => {
    const { s, a, b, kid, layout } = await twoBoxes();
    let lit = null;
    dragEl(s, kid, [115, 65], [465, 85], {
        during: () => { lit = s.$$(".ss-drop-target").map((n) => n.dataset.sporeId); },
    });
    assert.deepEqual(lit, [b.id], "the live highlight shows the container it will land in");
    assert.equal(kid.parent_id, b.id);
    // 10,10 in A (stage 110,60) moved by 350,20 -> stage 460,80 -> 60,30 inside B.
    assert.deepEqual(plain(kid.position), { x: 60, y: 30 });
    assert.deepEqual([kid.placement.offset_x, kid.placement.offset_y], [60, 30]);
    // Back over A with Alt held (CV3): Alt only places freely, so it lands in A, not on the canvas.
    layout();
    let rootLit = null;
    dragEl(s, kid, [465, 85], [165, 85], {
        altKey: true,
        during: () => { rootLit = s.$("#ss-stage").classList.contains("ss-drop-target-root"); },
    });
    assert.equal(rootLit, false, "the canvas isn't the drop target over a container");
    assert.equal(kid.parent_id, a.id);
    assert.deepEqual(plain(kid.position), { x: 60, y: 30 });
    // Out past A's edge over open canvas (with Alt or without): the canvas.
    layout();
    dragEl(s, kid, [165, 85], [365, 185], { altKey: true });
    assert.equal(kid.parent_id, undefined);
    assert.deepEqual(plain(kid.position), { x: 360, y: 180 });
    // Into A without Alt.
    layout();
    dragEl(s, kid, [365, 185], [175, 95]);
    assert.equal(kid.parent_id, a.id);
    assert.deepEqual(plain(kid.position), { x: 70, y: 40 });
});

test("a container's border offsets its children on drop, both ways (padding-box origin)", async () => {
    const { s, b, kid, layout } = await twoBoxes();
    const bordered = () => { node(s, b).clientLeft = 3; node(s, b).clientTop = 3; };
    bordered();
    dragEl(s, kid, [115, 65], [465, 85]);
    assert.equal(kid.parent_id, b.id);
    assert.deepEqual(plain(kid.position), { x: 57, y: 27 }, "inside the 3px border");
    layout();
    bordered();
    assert.deepEqual(plain(s.E.layoutPointOnStage(kid)), { x: 460, y: 80 });
    assert.deepEqual(plain(s.E.clientPointInNode(node(s, b), 463, 83)), { x: 60, y: 30 });
    // Out again onto the canvas: same place on screen.
    dragEl(s, kid, [470, 90], [370, 90]);
    assert.equal(kid.parent_id, undefined);
    assert.deepEqual(plain(kid.position), { x: 360, y: 80 });
});

test("only the primary button drags or resizes; a right click selects, and a lost mouseup ends the drag", async () => {
    const s = await blank();
    const shape = await s.add("shape", 10, 10);
    const other = await s.add("shape", 300, 10);
    shape.size = { w: 100, h: 50 };
    s.E.renderAll();
    dragEl(s, shape, [20, 20], [120, 80], { button: 2 });
    assert.deepEqual(plain(shape.position), { x: 10, y: 10 });
    assert.equal(s.E.state.selectedId, shape.id, "a right click selects");
    fire(s.win, s.doc, "mousemove", { clientX: 200, clientY: 200 });
    assert.deepEqual(plain(shape.position), { x: 10, y: 10 });
    // The resize handle ignores other buttons too.
    const handle = node(s, shape).querySelector(".ss-element__handle");
    fire(s.win, handle, "mousedown", { button: 2, clientX: 110, clientY: 60 });
    fire(s.win, s.doc, "mousemove", { clientX: 160, clientY: 90 });
    fire(s.win, s.doc, "mouseup", { button: 2, clientX: 160, clientY: 90 });
    assert.deepEqual(plain(shape.size), { w: 100, h: 50 });
    // Left button released outside the window: the next move without a button ends the drag.
    s.select(other.id);
    fire(s.win, node(s, other), "mousedown", { button: 0, buttons: 1, clientX: 310, clientY: 20 });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 330, clientY: 20 });
    assert.equal(other.position.x, 320);
    fire(s.win, s.doc, "mousemove", { buttons: 0, clientX: 400, clientY: 20 });
    fire(s.win, s.doc, "mousemove", { buttons: 0, clientX: 500, clientY: 20 });
    assert.equal(other.position.x, 320, "not stuck to the pointer");
    // A context menu (Ctrl+click on macOS) mid-drag ends it too.
    fire(s.win, node(s, other), "mousedown", { button: 0, clientX: 330, clientY: 20 });
    fire(s.win, s.doc, "mousemove", { clientX: 340, clientY: 20 });
    fire(s.win, s.doc, "contextmenu", { clientX: 340, clientY: 20 });
    fire(s.win, s.doc, "mousemove", { clientX: 500, clientY: 20 });
    assert.equal(other.position.x, 330);
});

test("the dragged block is raised while it moves", async () => {
    const { s, a, kid } = await twoBoxes();
    let raised = null;
    dragEl(s, kid, [115, 65], [140, 80], {
        during: () => { raised = [node(s, kid).classList.contains("ss-element--dragging"), node(s, a).classList.contains("ss-element--dragging")]; },
    });
    assert.deepEqual(raised, [true, true]);
    assert.ok(!node(s, kid).classList.contains("ss-element--dragging"));
    assert.ok(!node(s, a).classList.contains("ss-element--dragging"));
});

test("placement math matches the exporter's _resolve_child_position (truncation, no clamp)", async () => {
    const s = await blank();
    const E = s.E;
    // Expected values printed by modules/spore_studio/template_codegen.py::_resolve_child_position.
    const cases = [
        [[201, 101], [50, 20], "center", "center", 0, 0, [75, 40]],
        [[50, 20], [57.5, 27.5], "center", "center", 0, 0, [-3, -3]],
        [[200, 100], [50, 20], "right", "bottom", -10, "-5", [140, 75]],
        [[200, 100], [250, 130], "right", "bottom", 0, 0, [-50, -30]],
        [[200, 100], [50, 20], "left", "top", -30, -12, [-30, -12]],
        [[200, 100], [50, 20], " Center ", "BOTTOM", 7.9, -7.9, [82, 73]],
        [[200, 100], [50, 20], "right", "top", "7.5", null, [150, 0]],
        [[201, 100], [50, 21], "center", "center", "3", -2, [78, 37]],
    ];
    for (const [[pw, ph], [cw, ch], ah, av, ox, oy, want] of cases) {
        const parent = { id: "p", type: "container", size: { w: pw, h: ph } };
        const child = { id: "c", parent_id: "p", size: { w: cw, h: ch }, placement: { anchor_h: ah, anchor_v: av, offset_x: ox, offset_y: oy } };
        const label = JSON.stringify([pw, ph, cw, ch, ah, av, ox, oy]);
        assert.deepEqual(plain(E.resolvePlacementPosition(child, parent)), { x: want[0], y: want[1] }, label);
        E.applyPlacementToPosition(child, parent);
        assert.deepEqual(plain(child.position), { x: want[0], y: want[1] }, label);
        // Syncing back from that position keeps the same spot.
        E.syncPlacementFromPosition(child, parent);
        assert.deepEqual(plain(E.resolvePlacementPosition(child, parent)), { x: want[0], y: want[1] }, label);
    }
});

test("nudging a nested block past its container's edge keeps offset and position in step", async () => {
    const s = await blank();
    const box = await s.add("container", 100, 50);
    box.size = { w: 600, h: 400 };
    const kid = await s.add("text", 3, 20, null, box.id);
    for (let i = 0; i < 5; i++) { s.E.nudgeSelected(-1, 0); }
    assert.deepEqual([kid.position.x, kid.placement.offset_x], [-2, -2]);
    assert.equal(node(s, kid).style.left, "-2px");
    s.E.nudgeSelected(1, 0);
    assert.deepEqual([kid.position.x, kid.placement.offset_x], [-1, -1], "one step back moves it straight away");
    // Root blocks still stop at the canvas edge.
    const t = await s.add("text", 1, 1);
    s.E.nudgeSelected(-10, -10);
    assert.deepEqual(plain(t.position), { x: 0, y: 0 });
});

test("Ctrl/Cmd+D on a container copies everything inside it with new ids", async () => {
    const s = await blank();
    const box = await s.add("container", 100, 50);
    box.size = { w: 600, h: 400 };
    const inner = await s.add("container", 20, 10, null, box.id);
    const deep = await s.add("counter", 5, 5, null, inner.id);
    deep.counter.counter_id = "cnt";
    const kid = await s.add("text", 30, 40, null, box.id);
    await s.add("text", 1, 1);
    kid.props.action = { element_id: deep.id };
    s.select(box.id);
    s.E.flushHistoryDebounce && s.E.flushHistoryDebounce();
    const before = s.E.state.model.elements.map((e) => e.id);
    fire(s.win, s.doc.body, "keydown", { key: "d", ctrlKey: true });
    const els = s.E.state.model.elements;
    assert.equal(els.length, before.length + 4);
    const copies = els.filter((e) => !before.includes(e.id));
    const root = s.E.selectedElement();
    assert.ok(copies.includes(root) && root.type === "container");
    assert.equal(root.parent_id, undefined);
    assert.deepEqual(plain(root.position), { x: 116, y: 66 }, "only the copied container moves");
    const byParent = (pid) => copies.filter((e) => e.parent_id === pid);
    const cInner = byParent(root.id).find((e) => e.type === "container");
    const cKid = byParent(root.id).find((e) => e.type === "text");
    assert.ok(cInner && cKid);
    assert.deepEqual(plain(cInner.position), { x: 20, y: 10 });
    assert.deepEqual(plain(cKid.position), { x: 30, y: 40 });
    const cDeep = byParent(cInner.id)[0];
    assert.equal(cDeep.type, "counter");
    assert.notEqual(cDeep.counter.counter_id, "cnt", "the copied counter counts on its own");
    assert.equal(cKid.props.action.element_id, cDeep.id, "links inside the copy point at the copies");
    assert.equal(kid.props.action.element_id, deep.id, "the original is untouched");
    assert.equal(new Set(els.map((e) => e.id)).size, els.length, "every id is unique");
    // Children come right after their parents, and draw inside the copy.
    const ids = els.map((e) => e.id);
    assert.ok(ids.indexOf(root.id) < ids.indexOf(cInner.id) && ids.indexOf(cInner.id) < ids.indexOf(cDeep.id));
    assert.ok(node(s, root).querySelector('.ss-element[data-spore-id="' + cDeep.id + '"]'));
    // Undo removes the whole copy.
    fire(s.win, s.doc.body, "keydown", { key: "z", ctrlKey: true });
    assert.equal(s.E.state.model.elements.length, before.length);
});

test("duplicating is refused in a legacy template", async () => {
    const s = await blank();
    const t = await s.add("text", 5, 5);
    s.E.state.model.legacy = true;
    const n = s.E.state.model.elements.length;
    s.E.duplicateSelected();
    assert.equal(s.E.state.model.elements.length, n);
    assert.equal(s.E.state.selectedId, t.id);
});

test("clicking the grey area around the canvas clears the selection, but not its scrollbars", async () => {
    const s = await blank();
    const t = await s.add("text", 5, 5);
    const wrap = s.$("#ss-canvas-wrap");
    wrap._rect = { left: 0, top: 0, width: 1000, height: 600 };
    wrap._clientWidth = 985;
    wrap._clientHeight = 585;
    fire(s.win, wrap, "mousedown", { button: 0, clientX: 992, clientY: 100 });
    assert.equal(s.E.state.selectedId, t.id, "a scrollbar click keeps the selection");
    fire(s.win, wrap, "mousedown", { button: 2, clientX: 500, clientY: 300 });
    assert.equal(s.E.state.selectedId, t.id, "a right click keeps it");
    fire(s.win, node(s, t), "mousedown", { button: 0, clientX: 10, clientY: 10 });
    fire(s.win, s.doc, "mouseup", { clientX: 10, clientY: 10 });
    assert.equal(s.E.state.selectedId, t.id, "a click on a block selects it");
    fire(s.win, s.$(".ss-canvas-stack"), "mousedown", { button: 0, clientX: 900, clientY: 500 });
    assert.equal(s.E.state.selectedId, t.id, "not until the press is let go (it might be a pan)");
    fire(s.win, s.doc, "mouseup", { button: 0, clientX: 901, clientY: 502 });
    assert.equal(s.E.state.selectedId, null);
    s.select(t.id);
    fire(s.win, wrap, "mousedown", { button: 0, clientX: 20, clientY: 20 });
    fire(s.win, s.doc, "mouseup", { button: 0, clientX: 20, clientY: 20 });
    assert.equal(s.E.state.selectedId, null);
    assert.ok(!node(s, t).classList.contains("selected"));
    s.select(t.id);
    s.E.deselectAll();
    assert.equal(s.E.state.selectedId, null);
});

test("Space over the canvas presses a focused button instead of panning", async () => {
    const s = await blank();
    const wrap = s.$("#ss-canvas-wrap");
    fire(s.win, wrap, "mouseenter");
    const btn = s.$("#ss-zoom-bounds");
    assert.equal(fire(s.win, btn, "keydown", { code: "Space", key: " " }).defaultPrevented, false);
    assert.ok(!wrap.classList.contains("ss-canvas-wrap--pan-ready"));
    assert.equal(fire(s.win, s.$("#ss-stage"), "keydown", { code: "Space", key: " " }).defaultPrevented, true);
    assert.ok(wrap.classList.contains("ss-canvas-wrap--pan-ready"));
    fire(s.win, s.doc.body, "keyup", { code: "Space", key: " " });
    fire(s.win, wrap, "mouseleave");
});

test("a run of Ctrl+wheel steps at one spot keeps the canvas point it started on", async () => {
    const s = await blank();
    const E = s.E;
    const wrap = s.$("#ss-canvas-wrap");
    s.$("#ss-stage-scale")._rect = { left: 100, top: 50, width: 800, height: 400 };
    // An explicit anchor (canvas pixels) is pinned under the pointer.
    assert.deepEqual(plain(E.setCanvasZoom(2, 200, 150, { ux: 50, uy: 50 })), { ux: 50, uy: 50 });
    assert.deepEqual([wrap.scrollLeft, wrap.scrollTop], [0, 0]);
    E.setCanvasZoom(1);
    wrap.scrollLeft = 0;
    wrap.scrollTop = 0;
    fire(s.win, wrap, "wheel", { deltaY: -100, ctrlKey: true, clientX: 200, clientY: 150 });
    const z1 = zoomOf(s);
    const sl1 = wrap.scrollLeft;
    assert.ok(Math.abs(sl1 - (100 * z1 - 100)) < 1e-6);
    fire(s.win, wrap, "wheel", { deltaY: -100, ctrlKey: true, clientX: 200, clientY: 150 });
    const z2 = zoomOf(s);
    // Canvas point (100, 100) again, not the one the (here unchanged) layout would report.
    assert.ok(Math.abs(wrap.scrollLeft - sl1 - (100 * z2 - 100)) < 1e-6);
});

/* ------------------------------------------------------------------ resize handles, snapping, Hand tool */

test("resize handle math: every handle, minimum size, Shift keeps the ratio, canvas bounds", async () => {
    const s = await blank();
    const t = s.win.SporeCanvasTools;
    const o = { x: 100, y: 50, w: 200, h: 100 };
    const r = (dir, dx, dy, opts) => plain(t.resizeBox(o, dir, dx, dy, opts));
    assert.deepEqual(r("se", 10, 20), { x: 100, y: 50, w: 210, h: 120 });
    assert.deepEqual(r("e", 10, 20), { x: 100, y: 50, w: 210, h: 100 }, "an edge handle changes one side only");
    assert.deepEqual(r("s", 10, 20), { x: 100, y: 50, w: 200, h: 120 });
    assert.deepEqual(r("n", 10, 20), { x: 100, y: 70, w: 200, h: 80 }, "top edge: position and size move together");
    assert.deepEqual(r("w", 10, 20), { x: 110, y: 50, w: 190, h: 100 });
    assert.deepEqual(r("nw", -10, -20), { x: 90, y: 30, w: 210, h: 120 });
    assert.deepEqual(r("ne", 10, -20), { x: 100, y: 30, w: 210, h: 120 });
    assert.deepEqual(r("sw", -10, 20), { x: 90, y: 50, w: 210, h: 120 });
    // Minimums: the opposite edge stays put.
    const min = { w: 20, h: 12 };
    assert.deepEqual(r("w", 500, 0, { min }), { x: 280, y: 50, w: 20, h: 100 });
    assert.deepEqual(r("n", 0, 500, { min }), { x: 100, y: 138, w: 200, h: 12 });
    assert.deepEqual(r("se", -500, -500, { min }), { x: 100, y: 50, w: 20, h: 12 });
    // Shift: the side that changed more leads, the other follows the 2:1 ratio.
    assert.deepEqual(r("se", 100, 10, { keepRatio: true }), { x: 100, y: 50, w: 300, h: 150 });
    assert.deepEqual(r("se", 10, 100, { keepRatio: true }), { x: 100, y: 50, w: 400, h: 200 });
    assert.deepEqual(r("nw", -100, 0, { keepRatio: true }), { x: 0, y: 0, w: 300, h: 150 });
    assert.deepEqual(r("se", -1000, -1000, { keepRatio: true, min }), { x: 100, y: 50, w: 24, h: 12 }, "ratio kept above the minimum");
    assert.deepEqual(r("e", 100, 0, { keepRatio: true }), { x: 100, y: 25, w: 300, h: 150 }, "an edge with Shift grows the other side around its middle");
    // The canvas's top-left corner bounds the left/top edges.
    assert.deepEqual(r("w", -500, 0, { bounds: { x: 0, y: 0 } }), { x: 0, y: 50, w: 300, h: 100 });
    assert.deepEqual(r("nw", -500, -500, { bounds: { x: 0, y: 0 }, keepRatio: true }), { x: 0, y: 0, w: 300, h: 150 });
    // Fractional moves (zoomed) come out as whole pixels with the right edge exactly where it was.
    const f = plain(t.resizeBox(o, "w", 10.6, 0));
    assert.equal(f.x + f.w, 300);
    assert.ok(Number.isInteger(f.x) && Number.isInteger(f.w));
});

test("snap math: targets, the nearest snap within the threshold, guides and the gap label", async () => {
    const s = await blank();
    const t = s.win.SporeCanvasTools;
    const tg = t.snapTargets({ x: 0, y: 0, w: 800, h: 400, kind: "canvas" }, [{ id: "a", x: 100, y: 50, w: 200, h: 100 }]);
    assert.deepEqual(plain(tg.x.map((e) => e.v)), [0, 400, 800, 100, 200, 300]);
    assert.deepEqual(plain(tg.y.map((e) => e.v)), [0, 200, 400, 50, 100, 150]);
    // The box's centre 4px from the canvas centre snaps; 7px doesn't.
    let m = t.snapMove({ x: 346, y: 300, w: 100, h: 40 }, tg, 6);
    assert.deepEqual([m.x, m.y, m.snappedX, m.snappedY], [350, 300, true, false]);
    m = t.snapMove({ x: 343, y: 300, w: 100, h: 40 }, tg, 6);
    assert.equal(m.x, 343);
    // The closest edge wins: left 2px from a's left beats right 5px from a's centre.
    assert.equal(t.snapMove({ x: 102, y: 300, w: 93, h: 40 }, tg, 6).x, 100);
    // Fractional input (fractional zoom) comes out whole.
    assert.equal(t.snapMove({ x: 500.4, y: 300.6, w: 10, h: 10 }, tg, 1).x, 500);
    // Lined up with a's left edge, 50px under it: a guide over both, and "50 px".
    m = t.snapMove({ x: 101, y: 200, w: 93, h: 40 }, tg, 6);
    assert.equal(m.x, 100);
    const xLine = m.guides.lines.find((l) => l.axis === "x");
    assert.deepEqual(plain(xLine), { axis: "x", v: 100, from: 50, to: 240 });
    const yLine = m.guides.lines.find((l) => l.axis === "y");
    assert.deepEqual(plain(yLine), { axis: "y", v: 200, from: 0, to: 800 }, "the canvas centre line runs across the canvas");
    assert.equal(m.guides.labels.length, 1, "no distance label for the canvas itself");
    assert.deepEqual([m.guides.labels[0].text, m.guides.labels[0].x, m.guides.labels[0].y], ["50 px", 100, 175]);
    // Overlapping boxes: a guide but no gap.
    assert.equal(t.findGuides({ x: 100, y: 60, w: 50, h: 20 }, tg).labels.length, 0);
    // Resizing snaps only the dragged edge.
    let r = t.snapResize({ x: 10, y: 300, w: 86, h: 40 }, "e", 0, 0, { min: { w: 20, h: 12 } }, tg, 6);
    assert.deepEqual(plain(r.box), { x: 10, y: 300, w: 90, h: 40 });
    assert.deepEqual(plain(r.guides.lines.map((l) => [l.axis, l.v])), [["x", 100]]);
    r = t.snapResize({ x: 303, y: 300, w: 50, h: 40 }, "w", 0, 0, {}, tg, 6);
    assert.deepEqual(plain(r.box), { x: 300, y: 300, w: 53, h: 40 }, "the left edge snaps, the right edge stays");
    r = t.snapResize({ x: 702, y: 340, w: 96, h: 48 }, "se", 0, 0, { keepRatio: true }, tg, 6);
    assert.deepEqual(plain(r.box), { x: 702, y: 340, w: 98, h: 49 }, "with Shift the snapped side leads and the ratio holds");
    r = t.snapResize({ x: 10, y: 300, w: 86, h: 40 }, "e", 0, 0, {}, null, 6);
    assert.deepEqual(plain(r.box), { x: 10, y: 300, w: 86, h: 40 }, "no targets: no snapping");
});

const handleOf = (s, el, dir) => Array.from(node(s, el).querySelectorAll(".ss-element__handle--" + dir)).find((h) => h.parentNode === node(s, el));
function dragHandle(s, el, dir, from, to, mods = {}, during) {
    fire(s.win, handleOf(s, el, dir), "mousedown", { button: 0, clientX: from[0], clientY: from[1] });
    fire(s.win, s.doc, "mousemove", Object.assign({ clientX: to[0], clientY: to[1] }, mods));
    if (during) { during(); }
    fire(s.win, s.doc, "mouseup", Object.assign({ clientX: to[0], clientY: to[1] }, mods));
}

test("eight handles resize from their own side, keep the minimum and Shift ratio, update X/Y live and undo in one step", async () => {
    const s = await blank();
    const shape = await s.add("shape", 100, 100);
    shape.size = { w: 200, h: 100 };
    s.E.renderAll();
    const kids = Array.from(node(s, shape).querySelectorAll(".ss-element__handle"));
    assert.deepEqual(kids.map((h) => h.dataset.handle), ["se", "n", "ne", "e", "s", "sw", "w", "nw"]);
    assert.ok(kids[0].classList.contains("ss-element__handle--br"), "the first handle is still the bottom-right one");
    s.clock.tick(1000);
    const hist0 = s.E.state.history.length;
    let live = null;
    dragHandle(s, shape, "nw", [100, 100], [80, 70], {}, () => { live = [inspectorValue(s, "X"), inspectorValue(s, "Y"), inspectorValue(s, "W")]; });
    assert.deepEqual(plain(shape.position), { x: 80, y: 70 });
    assert.deepEqual(plain(shape.size), { w: 220, h: 130 });
    assert.deepEqual(live, ["80", "70", "220"], "the Position fields follow the drag");
    s.clock.tick(1000);
    assert.equal(s.E.state.history.length, hist0 + 1, "one undo step for the resize");
    dragHandle(s, shape, "e", [300, 135], [330, 160]);
    assert.deepEqual([shape.position.x, shape.position.y, shape.size.w, shape.size.h], [80, 70, 250, 130]);
    dragHandle(s, shape, "s", [205, 200], [230, 210]);
    assert.deepEqual([shape.size.w, shape.size.h], [250, 140]);
    dragHandle(s, shape, "ne", [330, 70], [340, 60]);
    assert.deepEqual([shape.position.x, shape.position.y, shape.size.w, shape.size.h], [80, 60, 260, 150]);
    dragHandle(s, shape, "sw", [80, 210], [90, 220]);
    assert.deepEqual([shape.position.x, shape.position.y, shape.size.w, shape.size.h], [90, 60, 250, 160]);
    // The left edge stops at the minimum width with the right edge where it was.
    dragHandle(s, shape, "w", [90, 140], [700, 140]);
    assert.deepEqual([shape.position.x, shape.size.w], [320, 20]);
    dragHandle(s, shape, "n", [330, 60], [330, 900]);
    assert.deepEqual([shape.position.y, shape.size.h], [208, 12]);
    // Shift keeps the ratio on a corner.
    shape.position = { x: 100, y: 100 };
    shape.size = { w: 200, h: 100 };
    s.E.renderAll();
    dragHandle(s, shape, "se", [300, 200], [400, 210], { shiftKey: true });
    assert.deepEqual(plain(shape.size), { w: 300, h: 150 });
    s.clock.tick(1000);
    // On the canvas itself the left edge stops at 0.
    dragHandle(s, shape, "w", [100, 150], [-200, 150]);
    assert.deepEqual([shape.position.x, shape.size.w], [0, 400]);
    // Undo takes back that one resize.
    s.clock.tick(1000);
    s.E.undo();
    const back = s.E.state.model.elements.find((e) => e.id === shape.id);
    assert.deepEqual([back.position.x, back.size.w, back.size.h], [100, 300, 150]);
});

test("a block that is thin on screen drops its edge handles so its middle can still be dragged", async () => {
    const s = await blank();
    const bar = await s.add("shape", 10, 100);
    bar.size = { w: 129, h: 12 };
    s.E.renderAll();
    assert.ok(node(s, bar).classList.contains("ss-element--short"), "12px tall at 100%: no top/bottom handles");
    assert.ok(!node(s, bar).classList.contains("ss-element--narrow"));
    s.E.setCanvasZoom(3);
    assert.ok(!node(s, bar).classList.contains("ss-element--short"), "36px on screen at 300%: all eight");
    s.E.setCanvasZoom(0.1);
    assert.ok(node(s, bar).classList.contains("ss-element--narrow"), "12.9px wide at 10%");
});

test("Esc mid-resize or mid-drag puts the block back and clears the guides", async () => {
    const s = await blank();
    const shape = await s.add("shape", 100, 100);
    shape.size = { w: 200, h: 100 };
    s.E.renderAll();
    const wrap = s.$("#ss-canvas-wrap");
    const gestureEvents = [];
    s.doc.addEventListener("spore-studio:canvas-gesture", (ev) => gestureEvents.push(ev.detail.active + ":" + ev.detail.kind));
    fire(s.win, handleOf(s, shape, "se"), "mousedown", { button: 0, clientX: 300, clientY: 200 });
    assert.ok(wrap.classList.contains("ss-canvas-wrap--manipulating"));
    fire(s.win, s.doc, "mousemove", { clientX: 397, clientY: 260 });
    assert.equal(shape.size.w, 300, "the right edge snapped to the canvas centre");
    assert.ok(s.$(".ss-snap-layer .ss-snap-guide"), "guides while resizing");
    fire(s.win, s.$("#ss-stage"), "keydown", { key: "Escape" });
    assert.deepEqual(plain(shape.size), { w: 200, h: 100 });
    assert.equal(s.$(".ss-snap-layer"), null);
    assert.ok(!wrap.classList.contains("ss-canvas-wrap--manipulating"));
    assert.equal(s.E.state.selectedId, shape.id, "Esc called off the resize, not the selection");
    fire(s.win, s.doc, "mousemove", { clientX: 600, clientY: 300 });
    assert.deepEqual(plain(shape.size), { w: 200, h: 100 }, "no longer resizing");
    s.select(shape.id);
    fire(s.win, node(s, shape), "mousedown", { button: 0, clientX: 150, clientY: 150 });
    fire(s.win, s.doc, "mousemove", { clientX: 250, clientY: 150 });
    assert.equal(shape.position.x, 200);
    fire(s.win, s.$("#ss-stage"), "keydown", { key: "Escape" });
    assert.deepEqual(plain(shape.position), { x: 100, y: 100 });
    fire(s.win, s.doc, "mouseup", { clientX: 250, clientY: 150 });
    assert.deepEqual(plain(shape.position), { x: 100, y: 100 });
    assert.deepEqual(gestureEvents, ["true:resize", "false:", "true:move", "false:"]);
});

test("dragging snaps to the canvas centre and to other blocks, with pink guides and a gap label; Alt or Snap off place freely", async () => {
    const s = await blank();
    const a = await s.add("shape", 100, 50);
    const b = await s.add("shape", 400, 300);
    a.size = { w: 200, h: 100 };
    b.size = { w: 100, h: 40 };
    b.position = { x: 400, y: 300 };
    s.E.renderAll();
    const snapBtn = s.$("#ss-zoom-snap");
    assert.equal(snapBtn.getAttribute("aria-pressed"), "true", "snap is on by default");
    // b's left edge comes within 3px of a's left edge; its top lands on the canvas centre line.
    fire(s.win, node(s, b), "mousedown", { button: 0, clientX: 450, clientY: 320 });
    fire(s.win, s.doc, "mousemove", { clientX: 153, clientY: 220 });
    const during = {
        lines: s.$$(".ss-snap-layer .ss-snap-guide").length,
        label: s.$$(".ss-snap-label").map((l) => l.textContent),
        x: inspectorValue(s, "X"),
    };
    fire(s.win, s.doc, "mouseup", { clientX: 153, clientY: 220 });
    assert.deepEqual(plain(b.position), { x: 100, y: 200 });
    assert.ok(during.lines >= 2, "a line for each lined-up edge");
    assert.deepEqual(during.label, ["50 px"], "the gap to the block above");
    assert.equal(during.x, "100");
    assert.equal(s.$(".ss-snap-layer"), null, "guides go on mouseup");
    // Alt places freely.
    fire(s.win, node(s, b), "mousedown", { button: 0, clientX: 150, clientY: 220 });
    fire(s.win, s.doc, "mousemove", { clientX: 170, clientY: 220, altKey: true });
    fire(s.win, s.doc, "mousemove", { clientX: 153, clientY: 220, altKey: true });
    assert.equal(s.$(".ss-snap-layer"), null, "no guides with Alt");
    fire(s.win, s.doc, "mouseup", { clientX: 153, clientY: 220, altKey: true });
    assert.deepEqual(plain(b.position), { x: 103, y: 200 });
    // Snap off in the zoom bar: remembered, and nothing snaps.
    fire(s.win, snapBtn, "click");
    assert.equal(snapBtn.getAttribute("aria-pressed"), "false");
    assert.equal(s.win.localStorage.getItem("mycelian-spore-canvas-snap"), "0");
    fire(s.win, node(s, b), "mousedown", { button: 0, clientX: 150, clientY: 220 });
    fire(s.win, s.doc, "mousemove", { clientX: 170, clientY: 220 });
    fire(s.win, s.doc, "mousemove", { clientX: 151, clientY: 222 });
    fire(s.win, s.doc, "mouseup", { clientX: 151, clientY: 222 });
    assert.deepEqual(plain(b.position), { x: 104, y: 202 });
    // Keyboard nudges never snap.
    fire(s.win, snapBtn, "click");
    s.select(b.id);
    fire(s.win, s.$("#ss-stage"), "keydown", { key: "ArrowLeft" });
    assert.deepEqual(plain(b.position), { x: 103, y: 202 });
    // A block hidden in the editor isn't a target.
    node(s, a).classList.add("ss-element--editor-hidden");
    fire(s.win, node(s, b), "mousedown", { button: 0, clientX: 150, clientY: 220 });
    fire(s.win, s.doc, "mousemove", { clientX: 170, clientY: 220 });
    fire(s.win, s.doc, "mousemove", { clientX: 150, clientY: 220 });
    fire(s.win, s.doc, "mouseup", { clientX: 150, clientY: 220 });
    assert.equal(b.position.x, 103);
    const again = await blank({}, { localStorage: { "mycelian-spore-canvas-snap": "0" } });
    assert.equal(again.$("#ss-zoom-snap").getAttribute("aria-pressed"), "false");
});

test("snapping at 300% uses a 6 screen-pixel threshold (2 canvas pixels); transformed blocks don't snap", async () => {
    const s = await blank();
    const a = await s.add("shape", 100, 50);
    a.size = { w: 100, h: 40 };
    s.E.renderAll();
    s.E.setCanvasZoom(3);
    const t = s.win.SporeCanvasTools;
    assert.equal(s.E.canvasSnapThreshold(), 2);
    const ctx = s.E.canvasSnapContext(a, node(s, a));
    assert.equal(t.snapMove({ x: 2, y: 100, w: 100, h: 40 }, ctx.targets, s.E.canvasSnapThreshold()).x, 0);
    assert.equal(t.snapMove({ x: 3, y: 100, w: 100, h: 40 }, ctx.targets, s.E.canvasSnapThreshold()).x, 3);
    node(s, a).style.transform = "rotate(10deg)";
    assert.equal(s.E.canvasSnapContext(a, node(s, a)), null);
});

test("resizing a nested block keeps its placement in step; anchored children follow their container live", async () => {
    const { s, a, kid } = await twoBoxes();
    // Left edge of the child 20px right: position and offset move together.
    dragHandle(s, kid, "w", [110, 70], [130, 70]);
    assert.deepEqual(plain(kid.position), { x: 30, y: 10 });
    assert.deepEqual(plain(kid.size), { w: 40, h: 20 });
    assert.deepEqual([kid.placement.offset_x, kid.placement.offset_y], [30, 10]);
    assert.equal(kid.parent_id, a.id);
    // Right-anchored: when the container widens, the child keeps its distance from the right.
    kid.placement.anchor_h = "right";
    kid.placement.offset_x = -10;
    s.E.renderAll();
    assert.equal(kid.position.x, 150);
    let liveLeft = null;
    dragHandle(s, a, "e", [300, 100], [350, 100], {}, () => { liveLeft = node(s, kid).style.left; });
    assert.equal(a.size.w, 250);
    assert.equal(liveLeft, "200px", "moves while the container resizes");
    assert.equal(kid.position.x, 200);
    assert.equal(kid.placement.offset_x, -10);
});

test("the Hand tool pans with any left drag, even over blocks, never selects or moves them; H and Esc toggle it", async () => {
    const s = await blank();
    const wrap = s.$("#ss-canvas-wrap");
    const btn = s.$("#ss-zoom-hand");
    const stage = s.$("#ss-stage");
    const shape = await s.add("shape", 10, 10);
    s.E.state.selectedId = null;
    s.E.renderAll();
    assert.equal(btn.getAttribute("aria-pressed"), "false");
    assert.ok(btn.getAttribute("aria-label"));
    fire(s.win, btn, "click");
    assert.equal(btn.getAttribute("aria-pressed"), "true");
    assert.ok(wrap.classList.contains("ss-canvas-wrap--hand"));
    wrap.scrollLeft = 200;
    wrap.scrollTop = 100;
    fire(s.win, node(s, shape), "mousedown", { button: 0, clientX: 50, clientY: 50 });
    assert.ok(wrap.classList.contains("ss-canvas-wrap--panning"));
    assert.equal(s.E.state.selectedId, null, "the block under the pointer isn't selected");
    fire(s.win, s.doc, "mousemove", { clientX: 30, clientY: 80 });
    assert.deepEqual([wrap.scrollLeft, wrap.scrollTop], [220, 70]);
    assert.deepEqual(plain(shape.position), { x: 10, y: 10 });
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(fire(s.win, node(s, shape), "click", { button: 0 }).defaultPrevented, true, "clicks don't reach blocks");
    // A handle can't start a resize either.
    s.select(shape.id);
    const w0 = shape.size.w;
    fire(s.win, handleOf(s, shape, "se"), "mousedown", { button: 0, clientX: 100, clientY: 100 });
    fire(s.win, s.doc, "mousemove", { clientX: 150, clientY: 100 });
    fire(s.win, s.doc, "mouseup", {});
    assert.equal(shape.size.w, w0);
    // Esc turns it off first; the selection stays.
    fire(s.win, stage, "keydown", { key: "Escape" });
    assert.equal(btn.getAttribute("aria-pressed"), "false");
    assert.equal(s.E.state.selectedId, shape.id);
    // H toggles from the canvas (or the Hand button), not while typing or with Ctrl/Cmd.
    fire(s.win, stage, "keydown", { key: "h", code: "KeyH" });
    assert.equal(btn.getAttribute("aria-pressed"), "true");
    fire(s.win, s.doc.body, "keydown", { key: "h", code: "KeyH" });
    assert.equal(btn.getAttribute("aria-pressed"), "false");
    fire(s.win, btn, "keydown", { key: "h", code: "KeyH" });
    assert.equal(btn.getAttribute("aria-pressed"), "true");
    fire(s.win, s.$("#ss-block-search"), "keydown", { key: "h", code: "KeyH" });
    assert.equal(btn.getAttribute("aria-pressed"), "true", "typing an h doesn't toggle it");
    fire(s.win, stage, "keydown", { key: "h", code: "KeyH", ctrlKey: true });
    assert.equal(btn.getAttribute("aria-pressed"), "true");
    fire(s.win, stage, "keydown", { key: "р", code: "KeyH" });
    assert.equal(btn.getAttribute("aria-pressed"), "false", "non-Latin layouts use the physical key");
    // Not while a menu is open, nor in Scenes.
    const menu = s.doc.createElement("div");
    menu.className = "ss-menu";
    s.doc.body.appendChild(menu);
    fire(s.win, stage, "keydown", { key: "h", code: "KeyH" });
    assert.equal(btn.getAttribute("aria-pressed"), "false");
    menu.remove();
    s.$("#ss-root").classList.add("ss-root--containers");
    fire(s.win, stage, "keydown", { key: "h", code: "KeyH" });
    assert.equal(btn.getAttribute("aria-pressed"), "false");
    s.$("#ss-root").classList.remove("ss-root--containers");
    // Off again: a plain press selects and drags as before.
    fire(s.win, node(s, shape), "mousedown", { button: 0, clientX: 15, clientY: 15 });
    fire(s.win, s.doc, "mousemove", { clientX: 45, clientY: 15 });
    fire(s.win, s.doc, "mouseup", { clientX: 45, clientY: 15 });
    assert.equal(shape.position.x, 40);
});

/* ------------------------------------------------------------------ canvas QA round (CV*) */

test("CV7/L9: selecting and drawing blocks never changes the model; Undo back to the loaded state says Saved", async () => {
    const s = await blank({
        elements: [
            { id: "t", type: "text", position: { x: 10, y: 10 }, size: { w: 100, h: 30 }, props: { text: "Hi" },
                transforms: [{ id: "tf1", property: "rotate", source: { kind: "value", value: { kind: "data_source", source: "" } } }] },
            { id: "race", type: "bar_race", position: { x: 10, y: 60 }, size: { w: 300, h: 200 }, props: {} },
            { id: "box", type: "container", position: { x: 400, y: 10 }, size: { w: 200, h: 100 }, props: {} },
        ],
    });
    const E = s.E;
    const loaded = JSON.stringify(E.state.model);
    // Undo's first entry and the saved state are the same snapshot, taken after the first render.
    assert.equal(E.state.history.length, 1);
    assert.equal(E.state.history[0].json, loaded);
    assert.equal(E.state.savedSignature, E.modelSignature(E.state.model));
    // The lists the inspector edits in place are there from the start.
    const t = E.state.model.elements[0];
    assert.deepEqual(plain(t.animations.anim_chain), []);
    assert.deepEqual(plain(E.state.model.canvas_transforms), []);
    assert.deepEqual(plain(t.transforms[0].source.refresh_on), [], "transform sources are filled in on load");
    for (const id of ["t", "race", "box"]) {
        s.select(id);
        for (const tab of ["design", "behavior", "motion"]) {
            s.win.SporeStudioShell.showInspectorTab(tab);
            s.$$("details").forEach((d) => { d.open = true; });
        }
        assert.equal(JSON.stringify(E.state.model), loaded, "selecting " + id + " changed the model");
    }
    assert.equal(E.state.model.elements[1].output_settings, undefined, "drawing Outputs writes nothing");
    assert.equal(E.state.history.length, 1, "no history entry from selecting");
    assert.equal(E.state.dirty, false);
    // An edit, then Undo: back to Saved.
    s.select("t");
    E.nudgeSelected(1, 0);
    s.clock.tick(1000);
    assert.equal(E.state.dirty, true);
    E.undo();
    assert.equal(E.state.dirty, false, "Undo back to the loaded state says Saved");
});

test("CV5: Esc mid-drag puts the inspector's X and Y back too", async () => {
    const s = await blank();
    const shape = await s.add("shape", 100, 100);
    s.select(shape.id);
    fire(s.win, node(s, shape), "mousedown", { button: 0, clientX: 150, clientY: 150 });
    fire(s.win, s.doc, "mousemove", { clientX: 250, clientY: 183, altKey: true });
    assert.equal(inspectorValue(s, "X"), String(shape.position.x));
    assert.notEqual(inspectorValue(s, "X"), "100");
    fire(s.win, s.$("#ss-stage"), "keydown", { key: "Escape" });
    assert.deepEqual([inspectorValue(s, "X"), inspectorValue(s, "Y")], ["100", "100"]);
    fire(s.win, s.doc, "mouseup", { clientX: 250, clientY: 183 });
    assert.deepEqual([inspectorValue(s, "X"), inspectorValue(s, "Y")], ["100", "100"]);
});

test("CV4: a mouse click on a zoom bar button gives the keyboard back to the canvas", async () => {
    const s = await blank();
    const zin = s.$("#ss-zoom-in");
    const down = fire(s.win, zin, "mousedown", { button: 0 });
    assert.ok(down.defaultPrevented, "the button doesn't take focus on a mouse press");
    s.$("#ss-zoom-bounds").focus();
    fire(s.win, s.$("#ss-zoom-bounds"), "click", { detail: 1 });
    assert.equal(s.doc.activeElement, s.$("#ss-stage"), "Space pans and the arrows nudge again");
    // From the keyboard (Enter / Space: detail 0) focus stays on the button.
    zin.focus();
    fire(s.win, zin, "click", { detail: 0 });
    assert.equal(s.doc.activeElement, zin);
    // The floating toolbar's buttons don't take focus on a mouse press either.
    await s.add("text", 40, 40);
    s.win.SporeStudioFloatbar.update();
    const bold = s.$('#ss-floatbar [aria-label="Bold"]');
    assert.ok(fire(s.win, bold, "mousedown", { button: 0 }).defaultPrevented);
});

test("CV8/CV9: a thin divider keeps only its side handles and gets a larger click area", async () => {
    const s = await blank();
    const line = await s.add("divider", 10, 100);
    line.size = { w: 300, h: 2 };
    const dot = await s.add("shape", 400, 100);
    dot.size = { w: 4, h: 4 };
    s.E.renderAll();
    const cls = (el) => node(s, el).classList;
    assert.ok(cls(line).contains("ss-element--flat") && !cls(line).contains("ss-element--slim"));
    assert.ok(cls(dot).contains("ss-element--flat") && cls(dot).contains("ss-element--slim"));
    s.E.setCanvasZoom(8);
    assert.ok(!cls(line).contains("ss-element--flat"), "16px on screen at 800%: normal handles");
});

test("CV10: Ctrl/Cmd+click and the right-click menu pick a block another one covers", async () => {
    const s = await blank();
    const bar = await s.add("progress_bar", 10, 10);
    const label = await s.add("text", 10, 10, { text: "0%" });
    s.E.renderAll();
    s.doc.elementsFromPoint = () => [node(s, label), node(s, bar), s.$("#ss-stage")];
    const mod = s.E.LAYER_IS_MAC === false ? { ctrlKey: true } : { metaKey: true };
    s.select(label.id);
    const hist = s.E.state.history.length;
    const before = plain(label.position);
    const down = fire(s.win, node(s, label), "mousedown", Object.assign({ button: 0, clientX: 20, clientY: 20 }, mod));
    assert.ok(down.defaultPrevented);
    assert.equal(s.E.state.selectedId, bar.id, "the block underneath");
    fire(s.win, s.doc, "mousemove", Object.assign({ clientX: 80, clientY: 60 }, mod));
    fire(s.win, s.doc, "mouseup", { clientX: 80, clientY: 60 });
    assert.deepEqual(plain(label.position), before, "never drags");
    assert.equal(s.E.state.history.length, hist, "selection only");
    // Again: round to the front.
    fire(s.win, node(s, label), "mousedown", Object.assign({ button: 0, clientX: 20, clientY: 20 }, mod));
    assert.equal(s.E.state.selectedId, label.id);
    // Nothing underneath: the block itself.
    s.doc.elementsFromPoint = () => [node(s, label)];
    s.select(null);
    fire(s.win, node(s, label), "mousedown", Object.assign({ button: 0, clientX: 20, clientY: 20 }, mod));
    assert.equal(s.E.state.selectedId, label.id);
    // Right-click: "Select block underneath" leads the menu when there is one.
    s.doc.elementsFromPoint = () => [node(s, label), node(s, bar)];
    fire(s.win, node(s, label), "contextmenu", { clientX: 20, clientY: 20 });
    const items = s.$$(".ss-menu .ss-menu__item");
    assert.match(items[0].textContent, /Select block underneath/);
    items[0].click();
    assert.equal(s.E.state.selectedId, bar.id);
    assert.equal(s.doc.activeElement, s.$("#ss-stage"));
});

test("CV18: dragging at the edge of the visible canvas scrolls it, and the block keeps up", async () => {
    const s = await blank();
    const wrap = s.$("#ss-canvas-wrap");
    wrap._rect = { left: 0, top: 0, width: 400, height: 300 };
    const shape = await s.add("shape", 40, 40);
    s.select(shape.id);
    fire(s.win, node(s, shape), "mousedown", { button: 0, buttons: 1, clientX: 50, clientY: 50 });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 60, clientY: 50, altKey: true });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 395, clientY: 50, altKey: true });
    const x0 = shape.position.x;
    assert.equal(x0, 40 + 345);
    s.clock.tick(16);
    assert.ok(wrap.scrollLeft > 0, "scrolled right");
    assert.equal(shape.position.x, x0 + wrap.scrollLeft, "the block follows the canvas it moves over");
    s.clock.tick(160);
    assert.equal(shape.position.x, x0 + wrap.scrollLeft);
    fire(s.win, s.doc, "mouseup", { clientX: 395, clientY: 50 });
    const end = wrap.scrollLeft;
    s.clock.tick(200);
    assert.equal(wrap.scrollLeft, end, "stops on mouseup");
});

/* ------------------------------------------------------------------ QA verify round (VC1-VC8) */

// Like giveaway: an entry screen "panel" with a line of text in it, and a winner screen one
// pixel smaller drawn over it (so the smallest container under the pointer is the winner's).
async function screens() {
    const s = await blank();
    const panel = await s.add("container", 0, 0);
    const kid = await s.add("text", 20, 20, null, panel.id);
    const winner = await s.add("container", 1, 1);
    panel.size = { w: 442, h: 622 };
    winner.size = { w: 440, h: 620 };
    kid.size = { w: 400, h: 48 };
    kid.position = { x: 20, y: 20 };
    s.E.syncPlacementFromPosition(kid, panel);
    s.E.renderAll();
    const layout = () => {
        node(s, panel)._rect = { left: 0, top: 0, width: 442, height: 622 };
        node(s, winner)._rect = { left: 1, top: 1, width: 440, height: 620 };
        node(s, kid)._rect = { left: 20, top: 20, width: 400, height: 48 };
        s.doc._elementFromPoint = s.$("#ss-stage");
    };
    layout();
    return { s, panel, winner, kid, layout };
}
function dragPath(s, el, pts, during) {
    fire(s.win, node(s, el), "mousedown", { button: 0, clientX: pts[0][0], clientY: pts[0][1] });
    pts.slice(1).forEach((p) => fire(s.win, s.doc, "mousemove", { clientX: p[0], clientY: p[1] }));
    if (during) { during(); }
    const end = pts[pts.length - 1];
    fire(s.win, s.doc, "mouseup", { button: 0, clientX: end[0], clientY: end[1] });
}
const litIds = (s) => s.$$(".ss-drop-target").map((n) => n.dataset.sporeId);

test("VC1: a block dragged inside its container stays there; a container under the press waits until left", async () => {
    const { s, panel, winner, kid, layout } = await screens();
    // A short drag of the text: it stays in the entry screen, and the highlight says so.
    let lit = null;
    dragPath(s, kid, [[100, 40], [110, 40], [120, 42]], () => { lit = litIds(s); });
    assert.deepEqual(lit, [panel.id]);
    assert.equal(kid.parent_id, panel.id);
    assert.ok(kid.position.x >= 40 && kid.position.y >= 20, "it moved");
    // The entry screen itself (on the canvas): the winner screen was under the press, so it
    // doesn't swallow it while the pointer is still over it.
    layout();
    dragPath(s, panel, [[5, 600], [15, 600], [25, 604]], () => { lit = litIds(s); });
    assert.deepEqual(lit, []);
    assert.equal(panel.parent_id, undefined);
    assert.equal(panel.position.x, 20);
    // On purpose: out past both screens and back in: now it goes into the winner screen.
    panel.position = { x: 0, y: 0 };
    s.E.renderAll();
    assert.equal(kid.parent_id, panel.id);
    layout();
    dragPath(s, kid, [[100, 40], [300, 300], [600, 300], [200, 300]], () => { lit = litIds(s); });
    assert.deepEqual(lit, [winner.id], "the highlight shows where it will land");
    assert.equal(kid.parent_id, winner.id);
});

test("VC1: nested containers: inside its container a block only nests deeper; grabbed where it sticks out it stays", async () => {
    const s = await blank();
    const outer = await s.add("container", 0, 0);
    const inner = await s.add("container", 30, 5, null, outer.id);
    const kid = await s.add("text", 10, 10, null, outer.id);
    const other = await s.add("container", 150, 150);
    outer.size = { w: 400, h: 300 };
    inner.size = { w: 100, h: 100 };
    kid.size = { w: 60, h: 20 };
    kid.position = { x: 10, y: 10 };
    other.size = { w: 100, h: 100 };
    [inner, kid].forEach((el) => s.E.syncPlacementFromPosition(el, outer));
    s.E.renderAll();
    const layout = () => {
        node(s, outer)._rect = { left: 0, top: 0, width: 400, height: 300 };
        node(s, inner)._rect = { left: 30, top: 5, width: 100, height: 100 };
        node(s, other)._rect = { left: 150, top: 150, width: 100, height: 100 };
        const p = kid.parent_id === inner.id ? { x: 30, y: 5 } : { x: 0, y: 0 };
        node(s, kid)._rect = { left: p.x + kid.position.x, top: p.y + kid.position.y, width: 60, height: 20 };
        s.doc._elementFromPoint = s.$("#ss-stage");
    };
    layout();
    // Pressed where "inner" overlaps it: a small move doesn't drop it into inner.
    dragPath(s, kid, [[40, 15], [46, 15], [50, 15]]);
    assert.equal(kid.parent_id, outer.id);
    // Over "other" (a smaller container on the canvas) while still inside outer: stays in outer.
    layout();
    dragPath(s, kid, [[50, 15], [120, 120], [190, 190]]);
    assert.equal(kid.parent_id, outer.id);
    // Out of inner and back into it: inner (a container inside its own one) takes it.
    kid.position = { x: 20, y: 10 };
    s.E.syncPlacementFromPosition(kid, outer);
    s.E.renderAll();
    layout();
    dragPath(s, kid, [[40, 15], [200, 120], [80, 60]]);
    assert.equal(kid.parent_id, inner.id);
    // Out of inner again, still inside outer (which it already sat in): back in outer.
    layout();
    dragPath(s, kid, [[80, 60], [200, 150], [300, 250]]);
    assert.equal(kid.parent_id, outer.id);
    // Out of outer altogether and onto "other": other.
    layout();
    dragPath(s, kid, [[80, 60], [380, 290], [500, 290], [200, 200]]);
    assert.equal(kid.parent_id, other.id);
    // A block sticking out of its container, grabbed by that part: a short drag keeps it in.
    kid.position = { x: -15, y: 50 };
    s.E.syncPlacementFromPosition(kid, other);
    s.E.renderAll();
    node(s, other)._rect = { left: 150, top: 150, width: 100, height: 100 };
    node(s, kid)._rect = { left: 135, top: 200, width: 60, height: 20 };
    s.doc._elementFromPoint = s.$("#ss-stage");
    dragPath(s, kid, [[140, 205], [146, 207], [148, 208]]);
    assert.equal(kid.parent_id, other.id);
    assert.ok(kid.position.x < 0, "still sticking out where it was dragged");
});

test("VC2: right-click picks the block a left click would, not the faint ghost drawn on top", async () => {
    const s = await blank();
    const entry = await s.add("container", 0, 0);
    const kid = await s.add("text", 0, 0, { text: "kid" });
    kid.parent_id = entry.id;
    const winner = await s.add("container", 0, 0);
    entry.start_hidden = true;
    winner.start_hidden = true;
    s.E.renderStage();
    s.select(null);
    s.doc.elementsFromPoint = () => [node(s, winner), node(s, kid), node(s, entry)];
    // The menu alone (the menu key, or a right click the block didn't see first).
    fire(s.win, node(s, winner), "contextmenu", { clientX: 5, clientY: 5 });
    assert.equal(s.E.state.selectedId, kid.id);
    assert.match(s.$(".ss-menu").getAttribute("aria-label"), new RegExp("Actions for " + kid.id));
    s.clock.tick(500);
    fire(s.win, s.doc, "keydown", { key: "Escape" });
    // A right press: the same pick, and it never drags.
    s.select(null);
    fire(s.win, node(s, winner), "mousedown", { button: 2, clientX: 5, clientY: 5 });
    assert.equal(s.E.state.selectedId, kid.id);
    fire(s.win, s.doc, "mousemove", { clientX: 50, clientY: 50 });
    assert.deepEqual(plain(kid.position), { x: 0, y: 0 });
    // A ghost picked on purpose (in Layers) keeps its right click.
    s.select(winner.id);
    fire(s.win, node(s, winner), "mousedown", { button: 2, clientX: 5, clientY: 5 });
    assert.equal(s.E.state.selectedId, winner.id);
});

test("VC3: the selected block's handle under a later block still resizes it", async () => {
    const s = await blank();
    const a = await s.add("shape", 10, 10, { opacity: 0.6 });
    const b = await s.add("shape", 0, 50);
    a.size = { w: 100, h: 50 };
    b.size = { w: 200, h: 100 };
    s.E.renderAll();
    s.select(a.id);
    const handle = node(s, a).querySelector('[data-handle="s"]');
    // The press lands on b (drawn over a's bottom edge), but a's handle is right there under it.
    s.doc.elementsFromPoint = () => [node(s, b), handle, node(s, a)];
    fire(s.win, node(s, b), "mousedown", { button: 0, clientX: 60, clientY: 60 });
    fire(s.win, s.doc, "mousemove", { clientX: 60, clientY: 85 });
    fire(s.win, s.doc, "mouseup", { clientX: 60, clientY: 85 });
    assert.equal(s.E.state.selectedId, a.id);
    assert.deepEqual(plain(a.size), { w: 100, h: 75 });
    assert.deepEqual(plain(a.position), { x: 10, y: 10 });
    assert.deepEqual(plain(b.position), { x: 0, y: 50 });
    // Without a handle under the pointer, b takes the press as before.
    s.doc.elementsFromPoint = () => [node(s, b), node(s, a)];
    fire(s.win, node(s, b), "mousedown", { button: 0, clientX: 150, clientY: 120 });
    fire(s.win, s.doc, "mouseup", { clientX: 150, clientY: 120 });
    assert.equal(s.E.state.selectedId, b.id);
});

test("VC4: text of a hidden screen drawn over another hidden screen loses to that screen's blocks", async () => {
    const s = await blank();
    const panel = await s.add("container", 0, 0);
    const entrants = await s.add("text", 0, 0, { text: "entrants" }, panel.id);
    const winner = await s.add("container", 0, 0);
    const heading = await s.add("text", 0, 0, { text: "Congratulations!" }, winner.id);
    const names = await s.add("text", 0, 0, { text: "names" }, winner.id);
    panel.start_hidden = true;
    winner.start_hidden = true;
    s.E.renderStage();
    const press = (top, under) => {
        s.doc.elementsFromPoint = () => [top, ...under].map((e) => node(s, e));
        fire(s.win, node(s, top), "mousedown", { button: 0, clientX: 5, clientY: 5 });
        fire(s.win, s.doc, "mouseup", { clientX: 5, clientY: 5 });
    };
    s.select(null);
    // The winner heading is on top, but the entry list under it shows first: it wins.
    press(heading, [winner, entrants, panel]);
    assert.equal(s.E.state.selectedId, entrants.id);
    // Working in the winner screen (something in it selected): its blocks win there.
    s.select(names.id);
    press(heading, [winner, entrants, panel]);
    assert.equal(s.E.state.selectedId, heading.id);
    // A block that starts visible still beats both.
    s.select(null);
    const plainText = await s.add("text", 0, 0, { text: "always" });
    s.select(null);
    press(heading, [winner, plainText, entrants, panel]);
    assert.equal(s.E.state.selectedId, plainText.id);
});

test("VC6: a left drag that pans the canvas keeps the selection; a still click clears it", async () => {
    const s = await blank();
    const t = await s.add("text", 5, 5);
    const wrap = s.$("#ss-canvas-wrap");
    const stage = s.$("#ss-stage");
    s.select(t.id);
    fire(s.win, stage, "mousedown", { button: 0, clientX: 100, clientY: 100 });
    fire(s.win, s.doc, "mousemove", { clientX: 160, clientY: 120 });
    assert.ok(wrap.classList.contains("ss-canvas-wrap--panning"));
    fire(s.win, s.doc, "mousemove", { clientX: 101, clientY: 100 });
    fire(s.win, s.doc, "mouseup", { button: 0, clientX: 101, clientY: 100 });
    assert.equal(s.E.state.selectedId, t.id, "panning (even back to the start) keeps it");
    fire(s.win, stage, "mousedown", { button: 0, clientX: 100, clientY: 100 });
    fire(s.win, s.doc, "mouseup", { button: 0, clientX: 101, clientY: 101 });
    assert.equal(s.E.state.selectedId, null);
});

test("VC8: undoing a delete selects the block it brings back; redo clears it again", async () => {
    const s = await blank();
    const box = await s.add("container", 0, 0);
    const kid = await s.add("text", 0, 0, null, box.id);
    const free = await s.add("text", 200, 10);
    const ids = () => s.E.state.model.elements.map((e) => e.id);
    for (const del of [
        () => { s.select(free.id); s.E.deleteSelectedFromStudio(); },
        () => { s.select(null); s.E.deleteLayer(free.id); },
    ]) {
        del();
        assert.ok(!ids().includes(free.id));
        assert.equal(s.E.state.selectedId, null);
        s.E.undo();
        assert.ok(ids().includes(free.id));
        assert.equal(s.E.state.selectedId, free.id, "back and selected, ready for Ctrl+D or a nudge");
        s.E.redo();
        assert.equal(s.E.state.selectedId, null);
        s.E.undo();
        assert.equal(s.E.state.selectedId, free.id);
    }
    // A container with its contents: the container comes back selected.
    s.select(box.id);
    s.E.deleteSelectedFromStudio();
    s.E.undo();
    assert.ok(ids().includes(kid.id));
    assert.equal(s.E.state.selectedId, box.id);
});
