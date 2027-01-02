// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio's clipboard (assets/default_assets/spore_studio/block_clipboard.js) in the real
// editor: copy, cut and paste blocks, a style and a rule, in the same template and in another one.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel, buttonByText } from "./helpers/editor_env.mjs";

const shape = (id, x, y, extra = {}) => Object.assign({
    id, type: "shape", category: "Shape", position: { x, y }, size: { w: 50, h: 30 }, props: { opacity: 1 }, bindings: [], data_feed: [],
}, extra);
const box = (id, x, y, w, h, extra = {}) => shape(id, x, y, Object.assign({ type: "container", props: {}, size: { w, h } }, extra));
const text = (id, x, y, props = {}, extra = {}) => shape(id, x, y, Object.assign({ type: "text", props: Object.assign({ text: id }, props) }, extra));
const counter = (id, x, y, cid = id) => text(id, x, y, {}, { type: "counter", counter: { counter_id: cid, database_key: cid, default: 0 } });
const rule = (over = {}) => Object.assign({
    id: "feed1", label: "Say hi", enabled: true, source: { kind: "event", events: ["next_alert"] }, filters: [],
    value: { text: "{username}" }, actions: [{ target: "show" }], timing: {},
}, over);

async function boot(one, two, opts = {}) {
    const brought = [];
    const s = await bootEditor(Object.assign({
        template: "one",
        models: { one: blankModel("one", Object.assign({ elements: one }, opts.one)), two: blankModel("two", Object.assign({ elements: two || [] }, opts.two)) },
        routes: [[/\/assets\/[^/]+\/bring$/, (u, init) => {
            const body = JSON.parse(init.body);
            brought.push({ url: u, elements: body.elements });
            return opts.bring ? opts.bring(body, brought.length)
                : { elements: JSON.parse(JSON.stringify(body.elements).replaceAll("/assets/one/", "/assets/two/from_one/")), copied: 1, missing: [] };
        }]],
    }, opts.boot));
    s.brought = brought;
    s.C = s.win.SporeBlockClipboard;
    s.M = s.win.SporeMultiSelect;
    s.el = (id) => s.E.state.model.elements.find((e) => e.id === id);
    s.at = (id) => [s.el(id).position.x, s.el(id).position.y];
    s.names = () => s.E.state.model.elements.map((e) => e.id).join(" ");
    s.mod = s.E.LAYER_IS_MAC ? { metaKey: true } : { ctrlKey: true };
    s.key = (key, more = {}, target) => fire(s.win, target || s.$("#ss-stage"), "keydown", Object.assign({ key, code: "Key" + key.toUpperCase() }, s.mod, more));
    s.steps = () => s.E.state.history.length;
    s.open = async (name) => { await s.E.loadTemplate(name); await s.settle(); };
    s.notes = [];
    s.win.fetch = ((real) => (u, init) => { if (String(u).endsWith("/notify")) { s.notes.push(JSON.parse(init.body)); } return real(u, init); })(s.win.fetch);
    s.said = () => s.$$(".ss-notice, .ss-local-notice, #ss-toast").map((n) => n.textContent).join(" ") + JSON.stringify(s.notes);
    return s;
}

test("copy and paste: the block with everything inside, next to the original, one undo step", async () => {
    const s = await boot([box("box", 20, 20, 200, 100, { }), text("hello", 5, 5, {}, { parent_id: "box" }), shape("s", 300, 10)]);
    s.M.set(["box"]);
    assert.ok(s.key("c").defaultPrevented);
    assert.equal(s.steps(), 1, "copying changes nothing");
    assert.ok(s.key("v").defaultPrevented);
    assert.equal(s.names().split(" ").length, 5);
    assert.deepEqual(s.at("box2"), [36, 36]);
    assert.equal(s.el("hello2").parent_id, "box2");
    assert.deepEqual(plain(s.M.ids()), ["box2"]);
    assert.equal(s.steps(), 2);
    s.key("v");
    assert.deepEqual(s.at("box3"), [52, 52], "not into the copy, and not on top of it");
    assert.ok(!s.el("box3").parent_id);
    s.E.undo();
    s.E.undo();
    assert.equal(s.names(), "box hello s");
    assert.equal(s.$("#ss-selection-live").textContent, "Block pasted");
});

test("several blocks keep their places; with a container selected they go into it", async () => {
    const s = await boot([shape("a", 10, 10), shape("b", 110, 40), box("box", 400, 200, 300, 150)]);
    s.M.set(["a", "b"]);
    s.C.copy();
    s.M.set(["box"]);
    await s.C.paste();
    assert.deepEqual([s.el("a2").parent_id, s.el("b2").parent_id], ["box", "box"]);
    const [ax, ay] = s.at("a2"), [bx, by] = s.at("b2");
    assert.deepEqual([bx - ax, by - ay], [100, 30], "the distance between them stays");
    assert.ok(ax >= 0 && ay >= 0 && bx + 50 <= 300 && by + 30 <= 150, "inside the container");
    assert.ok(s.el("a2").placement);
    assert.deepEqual(plain(s.M.ids()), ["a2", "b2"]);
    s.E.undo();
    assert.deepEqual(plain(s.M.ids()), ["box"], "the selection from before is back");
});

test("a block in a container is pasted next to itself, with its anchor", async () => {
    const s = await boot([box("box", 20, 20, 300, 200), text("t", 200, 150, {}, {
        parent_id: "box", placement: { anchor_h: "right", anchor_v: "bottom", offset_x: -10, offset_y: -10 } })]);
    s.M.set(["t"]);
    s.C.copy();
    await s.C.paste();
    assert.equal(s.el("t2").parent_id, "box");
    assert.equal(s.el("t2").placement.anchor_h, "right");
    assert.equal(s.el("t2").placement.offset_x, s.el("t").placement.offset_x + 16);
});

test("cut and paste brings the same block back: name, count and rules", async () => {
    const s = await boot([counter("deaths", 10, 10), shape("s", 200, 10)]);
    s.el("deaths").counter.database_key = "my_deaths";
    s.M.set(["deaths"]);
    s.key("x");
    assert.equal(s.names(), "s");
    assert.equal(s.steps(), 2);
    s.key("v");
    assert.equal(s.names(), "s deaths");
    assert.deepEqual(s.at("deaths"), [10, 10]);
    assert.equal(s.el("deaths").counter.database_key, "my_deaths");
    s.key("v");
    assert.equal(s.el("deaths2").counter.counter_id, "deaths2", "the next paste counts on its own");
    assert.equal(s.el("deaths2").counter.database_key, "deaths2");
});

test("another template: the clipboard is still there, names stay, files come along", async () => {
    const s = await boot([box("box", 700, 350, 90, 40, {}), shape("pic", 2, 2, { type: "image", parent_id: "box", props: { src: "/assets/one/cat.png" } })],
        [box("box", 5, 5, 20, 20)], { two: { design: { width: 400, height: 200 } } });
    s.M.set(["box"]);
    s.C.copy();
    await s.open("two");
    s.key("v");
    assert.equal(s.names(), "box", "waits for the files");
    await s.settle();
    assert.equal(s.names(), "box box2 pic");
    assert.equal(s.el("pic").props.src, "/assets/two/from_one/cat.png");
    assert.equal(s.el("pic").parent_id, "box2", "in its own container, not in the one that has the same name");
    assert.ok(!s.el("box2").parent_id);
    assert.deepEqual(s.at("box2"), [310, 160], "moved onto the smaller canvas");
    assert.equal(s.brought.length, 1);
    assert.ok(s.brought[0].url.endsWith("/assets/two/bring"));
    assert.equal(s.steps(), 2);
    assert.ok(!s.said().includes("not everything"));
});

test("another template: what can't come is said, and alert rules follow its alert system", async () => {
    const acts = [{ target: "show" }, { target: "counter_adjust", options: { counter_id: "deaths", operation: "increment" } }];
    const s = await boot([counter("deaths", 10, 10), text("t", 10, 60, {}, { data_feed: [
        rule({ actions: acts }), rule({ id: "feed2", source: { kind: "streamdeck", streamdeck_action: "boom" } })] })],
    [], { one: { streamdeck_options: { description: "", actions: { boom: { label: "Big boom", event: "x" } } } }, two: { alert_system: "instant" } });
    s.M.set(["t"]);
    s.C.copy();
    await s.open("two");
    await s.C.paste();
    await s.settle();
    assert.deepEqual(plain(s.el("t").data_feed[0].source.events), ["instant_alert"]);
    const said = s.said();
    assert.match(said, /not everything came along/);
    assert.match(said, /the counter “Deaths”|the counter “deaths”/);
    assert.match(said, /the Stream Deck key “Big boom”/);
    // With the counter copied too there is nothing to say about it.
    await s.open("one");
    s.notes.length = 0;
    s.M.set(["deaths", "t"]);
    s.C.copy();
    await s.open("two");
    await s.C.paste();
    await s.settle();
    assert.equal(s.el("t").data_feed[0].actions[1].options.counter_id, "deaths");
});

test("files that can't be copied: the blocks are pasted anyway and the notice says so", async () => {
    const pic = () => [shape("pic", 2, 2, { type: "image", props: { src: "/assets/one/cat.png" } })];
    const s = await boot(pic(), [], { bring: () => ({ status: 500, body: { error: "disk full" } }) });
    s.M.set(["pic"]);
    s.C.copy();
    await s.open("two");
    await s.C.paste();
    assert.equal(s.el("pic").props.src, "/assets/one/cat.png");
    assert.match(s.said(), /still come from “one”/);
    const t = await boot(pic(), [], { bring: (b) => ({ elements: b.elements, copied: 0, missing: ["cat.png"] }) });
    t.M.set(["pic"]);
    t.C.copy();
    await t.open("two");
    await t.C.paste();
    assert.match(t.said(), /no longer exists: cat.png/);
});

test("nothing is pasted into a template that was opened while the files were on their way", async () => {
    const s = await boot([shape("pic", 2, 2, { type: "image", props: { src: "/assets/one/cat.png" } })], []);
    s.M.set(["pic"]);
    s.C.copy();
    await s.open("two");
    const going = s.C.paste();
    await s.open("one");
    assert.equal(await going, false);
    assert.equal(s.names(), "pic");
});

test("a reload keeps the clipboard; broken or foreign storage is ignored", async () => {
    const entry = { template: "other", ids: ["x"], elements: [shape("x", 30, 30)], at: { x: { x: 30, y: 30, w: 50, h: 30 } }, parents: {} };
    const good = await boot([], [], { boot: { localStorage: { "mycelian-spore-clip-blocks": JSON.stringify(entry) } } });
    await good.C.paste();
    assert.equal(good.names(), "x");
    for (const bad of ["{", "null", "[]", JSON.stringify({ ids: ["x"], elements: [{ id: "<b>", type: "shape" }], at: {} }),
        JSON.stringify({ ids: ["x"], elements: [{ id: "x", type: "nope" }], at: {} })]) {
        const s = await boot([], [], { boot: { localStorage: { "mycelian-spore-clip-blocks": bad } } });
        assert.equal(s.C.has("blocks"), false);
        assert.equal(await s.C.paste(), false);
        assert.ok(!s.key("v").defaultPrevented);
    }
});

test("keys: never in a field, never with selected text, not in a legacy template", async () => {
    const s = await boot([text("a", 10, 10)]);
    s.M.set(["a"]);
    s.E.renderAll();
    const field = s.$("#ss-properties-host textarea, #ss-properties-host input[type=text]");
    assert.ok(field);
    assert.ok(!s.key("c", {}, field).defaultPrevented);
    assert.equal(s.C.has("blocks"), false);
    s.win.getSelection = () => ({ isCollapsed: false, toString: () => "some words" });
    assert.ok(!s.key("c").defaultPrevented);
    assert.ok(!s.key("x").defaultPrevented);
    assert.equal(s.names(), "a");
    s.win.getSelection = () => ({ isCollapsed: true, toString: () => "" });
    assert.ok(s.key("c").defaultPrevented);
    assert.ok(!s.key("v", {}, field).defaultPrevented);
    assert.ok(!s.key("v", { shiftKey: true }).defaultPrevented);
    s.M.set([]);
    assert.ok(!s.key("c").defaultPrevented, "nothing selected: not ours");
    await s.open("follow");
    assert.ok(s.E.isLegacyModel());
    const before = s.names();
    assert.ok(s.key("v").defaultPrevented);
    assert.equal(s.names(), before);
    assert.match(s.said(), /Legacy templates can't take new blocks/);
});

test("keys in Layers are about the focused row", async () => {
    const s = await boot([shape("a", 10, 10), shape("b", 100, 10)]);
    s.M.set(["a"]);
    const row = s.$('.ss-outline-row[data-layer-id="b"]');
    row.focus();
    assert.ok(s.key("c", {}, row).defaultPrevented);
    await s.C.paste();
    assert.equal(s.names(), "a b b2");
});

test("style: same kind takes all of it, another kind what both have, never the text", async () => {
    const s = await boot([
        text("t", 10, 10, { color: "#ff0000", font_size: 40, text_align: "right", accent_color: "#00ff00" }),
        text("u", 10, 60, { color: "#000000", background_color: "#123456" }),
        shape("clock", 10, 100, { type: "clock", props: { format: "HH:mm", color: "#ffffff" } }),
        shape("pic", 300, 10, { type: "image", props: { src: "/assets/one/x.png" } }),
    ]);
    s.M.set(["t"]);
    assert.ok(s.key("c", { altKey: true, key: "ç" }).defaultPrevented);
    s.M.set(["u", "clock"]);
    const steps = s.steps();
    assert.ok(s.key("v", { altKey: true, key: "√" }).defaultPrevented);
    const u = s.el("u").props, c = s.el("clock").props;
    assert.deepEqual([u.text, u.color, u.font_size, u.text_align, u.accent_color], ["u", "#ff0000", 40, "right", "#00ff00"]);
    assert.ok(!u.background_color, "what the copied block doesn't set goes back to normal");
    assert.deepEqual([c.format, c.color, c.font_size, c.text_align], ["HH:mm", "#ff0000", 40, "right"]);
    assert.ok(!("accent_color" in c));
    assert.equal(s.steps(), steps + 1);
    s.E.undo();
    assert.equal(s.el("u").props.color, "#000000");
    assert.equal(s.C.canPasteStyle(["pic"]), false);
    await s.C.pasteStyle(["pic"]);
    assert.match(s.said(), /doesn't fit here/);
});

test("style values from storage are checked against the field", async () => {
    const props = { opacity: 50, border_width: "abc", shape_kind: "evil", background_color: { a: 1 }, border_color: "#111111", src: "x" };
    const s = await boot([shape("a", 1, 1)], [], { boot: { localStorage: { "mycelian-spore-clip-style": JSON.stringify({ template: "one", type: "shape", props }) } } });
    await s.C.pasteStyle(["a"]);
    const p = s.el("a").props;
    assert.equal(p.opacity, 1);
    assert.equal(p.border_color, "#111111");
    assert.notEqual(p.shape_kind, "evil");
    assert.ok(typeof p.background_color !== "object" && !("src" in p));
});

test("a rule: Copy rule in its menu, Paste rule on another block and on several", async () => {
    const s = await boot([text("a", 10, 10, {}, { data_feed: [rule()] }), text("b", 10, 60), shape("c", 10, 120)]);
    s.M.set(["a"]);
    assert.equal(buttonByText(s.$("#ss-bindings-host"), "Paste rule"), null);
    let items = [];
    s.win.SporeStudioShell.menu = (_at, list) => { items = list; };
    s.$('#ss-bindings-host [data-feed-btn="more"]').click();
    items.find((i) => i.label === "Copy rule").onSelect();
    assert.ok(buttonByText(s.$("#ss-bindings-host"), "Paste rule"));
    s.M.set(["b"]);
    buttonByText(s.$("#ss-bindings-host"), "Paste rule").click();
    await s.settle();
    assert.equal(s.el("b").data_feed.length, 1);
    assert.equal(s.el("b").data_feed[0].label, "Say hi");
    assert.equal(s.steps(), 2);
    buttonByText(s.$("#ss-bindings-host"), "Paste rule").click();
    await s.settle();
    assert.deepEqual(plain(s.el("b").data_feed.map((f) => [f.id, f.label])), [["feed1", "Say hi"], ["feed2", "Copy of Say hi"]]);
    s.M.set(["b", "c"]);
    buttonByText(s.$("#ss-bindings-host"), "Paste rule on all 2").click();
    await s.settle();
    assert.deepEqual([s.el("b").data_feed.length, s.el("c").data_feed.length], [3, 1]);
    assert.equal(s.steps(), 4, "one step for both");
});

test("a rule on another kind of block: actions it can't do stay out, and that is said", async () => {
    const s = await boot([text("a", 10, 10, {}, { data_feed: [rule({ actions: [{ target: "show" }, { target: "set_text" }] })] }),
        shape("c", 10, 120), text("d", 10, 160, {}, { data_feed: [rule({ actions: [{ target: "set_text" }] })] })]);
    s.C.copyRule(s.el("a"), s.el("a").data_feed[0]);
    await s.C.pasteRule(["c"]);
    assert.deepEqual(plain(s.el("c").data_feed[0].actions.map((a) => a.target)), ["show"]);
    assert.match(s.said(), /without some actions/);
    s.C.copyRule(s.el("d"), s.el("d").data_feed[0]);
    const steps = s.steps();
    await s.C.pasteRule(["c"]);
    assert.equal(s.el("c").data_feed.length, 1);
    assert.equal(s.steps(), steps);
    assert.match(s.said(), /doesn't fit here/);
});

test("menus: Copy, Cut and the styles on a block, Paste only when there is something to paste", async () => {
    const s = await boot([text("a", 10, 10), text("b", 10, 60)]);
    const labels = (list) => list.filter((i) => i.label).map((i) => i.label);
    assert.ok(!labels(s.E.elementMenuItems("a")).includes("Paste"));
    s.M.set(["a"]);
    s.C.copy();
    s.C.copyStyle("a");
    const one = labels(s.E.elementMenuItems("b"));
    for (const l of ["Duplicate", "Copy", "Cut", "Paste", "Copy style", "Paste style", "Put in a container"]) { assert.ok(one.includes(l), l); }
    s.M.set(["a", "b"]);
    const many = labels(s.E.elementMenuItems("b"));
    assert.ok(many.includes("Cut") && many.includes("Paste style") && !many.includes("Copy style"));
    let canvas = [];
    s.win.SporeStudioShell.menu = (_at, list) => { canvas = list; };
    s.E.openCanvasMenu({ x: 1, y: 1 });
    assert.equal(canvas[0].label, "Paste");
    s.M.set(["b"]);
    s.E.elementMenuItems("b").find((i) => i.label === "Put in a container").onSelect();
    assert.equal(s.el("b").parent_id, s.E.state.selectedId);
});

test("in a container that arranges its blocks: pasted last, and a copy of one of them after it", async () => {
    const s = await boot([box("bar", 100, 50, 300, 60, { props: { stack: "row" } }), shape("two", 60, 5, { parent_id: "bar" }),
        shape("one", 5, 5, { parent_id: "bar" }), shape("y", 400, 150), shape("x", 300, 150)]);
    const inRow = () => plain(s.E.state.model.elements.filter((e) => e.parent_id === "bar").map((e) => e.id).reverse());
    s.M.set(["x", "y"]);
    s.C.copy();
    s.M.set(["bar"]);
    await s.C.paste();
    assert.deepEqual(inRow(), ["one", "two", "x2", "y2"].map((id) => s.el(id) ? id : "?"), "in the order of Layers");
    s.M.set(["one"]);
    s.C.copy();
    await s.C.paste();
    assert.deepEqual(inRow().slice(0, 1).concat(inRow().slice(2)), ["one", "two", "x2", "y2"]);
    s.M.set(["two"]);
    s.C.copy();
    s.M.set(["y"]);
    s.M.set([]);
    await s.C.paste();
    assert.equal(s.el(s.E.state.selectedId).parent_id, "bar");
});

test("turned blocks: the turn comes along, and they fit in by the box you see", async () => {
    const turned = (id, x, y, extra = {}) => shape(id, x, y, Object.assign({ size: { w: 100, h: 20 }, rotation: 90 }, extra));
    const s = await boot([turned("a", -40, 40), box("box", 300, 100, 200, 100, { rotation: 90 }), shape("in", 0, 0, { size: { w: 20, h: 20 }, parent_id: "box" })]);
    s.M.set(["a", "in"], "a");
    s.C.copy();
    await s.open("two");
    await s.C.paste();
    assert.deepEqual([s.at("a"), s.el("a").rotation], [[-40, 40], 90], "at the left edge, not pushed in");
    assert.deepEqual([s.at("in"), s.el("in").rotation], [[430, 50], 90], "where it was on screen, out of the turned container");
});

test("style: the text effect, box, shadow and number format come along; text, place and turn don't", async () => {
    const look = {
        text_effect: "outline", text_effect_color: "#111111", text_effect_strength: 4, padding: 8, border_radius: 6, border_width: 2,
        border_color: "#222222", opacity: 0.5, shadow: "glow", shadow_color: "#333333", shadow_strength: 9, text_fit: "shrink",
        num_decimals: 2, num_separator: "comma",
    };
    const s = await boot([
        Object.assign(counter("a", 0, 0), { rotation: 30, props: Object.assign({ text: "Deaths: {count}" }, look) }),
        counter("b", 100, 0), text("t", 200, 0),
        shape("i", 300, 0, { type: "image", props: { src: "/x.png", object_fit: "cover", object_position: "left top" } }),
        shape("j", 400, 0, { type: "image", props: { src: "/y.png" } }),
    ]);
    s.C.copyStyle("a");
    await s.C.pasteStyle(["b", "t"]);
    const has = (id, keys) => Object.fromEntries(keys.map((k) => [k, s.el(id).props[k]]));
    assert.deepEqual(has("b", Object.keys(look)), look);
    const forText = Object.keys(look).filter((k) => !k.startsWith("num_"));
    assert.deepEqual(has("t", forText), Object.fromEntries(forText.map((k) => [k, look[k]])));
    assert.equal(s.el("t").props.num_decimals, undefined, "a text has no number format");
    assert.deepEqual([s.el("b").props.text, s.el("b").rotation, s.at("b")], ["b", undefined, [100, 0]]);
    assert.equal(s.el("b").border_inside, true, "the new border counts inside its size, like one set by hand");
    s.C.copyStyle("i");
    await s.C.pasteStyle(["j"]);
    assert.deepEqual(plain(s.el("j").props), { src: "/y.png", object_fit: "cover", object_position: "left top" });
});
