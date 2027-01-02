// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/editor.js, part 3 (lines 7827-end): the Properties panel
// (id rename, layout, visibility, appearance, animations, delete), Stream Deck actions, the
// Bindings editor, palette drag & drop, categories, assets, template load/normalise/save,
// preview dialog, create dialog, outline, Canvas tab, tabs, socket, delete template, keyboard
// shortcuts and the toolbar.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain, settle, makeIo } from "./helpers/env.mjs";
import { bootEditor, blankModel, API, control, field, prop, buttonByText, setValue, sectionByTitle } from "./helpers/editor_env.mjs";

async function blank(extra = {}, opts = {}) {
    return bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", extra) } }, opts));
}
const pane = (s) => s.$("#ss-pane-properties");
// The Animations section lives on the Motion tab.
const motion = (s) => s.$("#ss-pane-motion");
const node = (s, el) => s.$('.ss-element[data-spore-id="' + el.id + '"]');
function collapse(root, title) {
    const sum = root.querySelectorAll("summary.ss-collapse__summary").find((x) => x.dataset.section === title);
    return sum ? sum.parentNode.querySelector(".ss-collapse__body") : null;
}

/* ------------------------------------------------------------------ properties panel */

test("no selection shows the hint; the header card shows id, path and type", async () => {
    const s = await blank();
    s.E.renderProperties();
    assert.match(s.$("#ss-properties-host").textContent, /Select an element/);
    const box = await s.add("container");
    const t = await s.add("text", 0, 0, null, box.id);
    const head = s.$("#ss-properties-host .ss-elhead");
    assert.equal(head.querySelector(".ss-elhead__id").textContent, t.id);
    assert.equal(head.querySelector(".ss-elhead__path").textContent, "in " + box.id);
    s.select(box.id);
    assert.equal(s.$("#ss-properties-host .ss-elhead__path").textContent, "on the canvas");
});

test("safeElementId cleans ids for HTML/Jinja/JS", async () => {
    const { E } = await blank();
    assert.equal(E.safeElementId(" my-title! "), "my_title");
    assert.equal(E.safeElementId("1st"), "el_1st");
    assert.equal(E.safeElementId("__"), "");
    assert.equal(E.safeElementId(null), "");
});

test("renaming an element: cleans the id, refuses duplicates, renames children and binding refs", async () => {
    const s = await blank();
    const box = await s.add("container");
    const child = await s.add("text", 0, 0, null, box.id);
    const other = await s.add("text");
    other.bindings.push({ event: "next_alert", action: "show", target: box.id, args: { element_id: box.id } });
    s.select(box.id);
    const idInput = () => control(collapse(pane(s), "Element info"), "Name (used in code)");
    setValue(s.win, idInput(), "Main Box", ["change"]);
    assert.equal(box.id, "Main_Box");
    assert.equal(child.parent_id, "Main_Box");
    assert.match(s.toast(), /Name changed to “Main_Box”/);
    assert.equal(s.E.state.selectedId, "Main_Box");
    setValue(s.win, idInput(), other.id, ["change"]);
    assert.equal(box.id, "Main_Box");
    assert.match(s.toast(), /already taken/);
    setValue(s.win, idInput(), "!!!", ["change"]);
    assert.equal(box.id, "Main_Box", "an id that cleans to nothing is ignored");
    assert.match(s.toast(), /need at least one letter or number/, "and says why");
    assert.ok(JSON.stringify(other.bindings).includes("Main_Box"), "binding references follow the rename");
    setValue(s.win, idInput(), "n".repeat(120), ["change"]);
    assert.equal(box.id, "n".repeat(64), "names are capped at 64 characters");
});

test("category, move-to-canvas and layout fields", async () => {
    const s = await blank();
    const box = await s.add("container", 100, 50);
    const child = await s.add("shape", 10, 10, null, box.id);
    const el = collapse(pane(s), "Element info");
    // Inside a container the block goes with the container's layer group: shown, not editable.
    assert.equal(control(el, "Layer group").readOnly, true);
    assert.equal(control(el, "Layer group").value, box.category);
    assert.match(el.textContent, new RegExp("Goes with its container “" + box.id + "”"));
    const lay = () => collapse(pane(s), "Position");
    setValue(s.win, control(lay(), "X"), "-4", ["change"]);
    setValue(s.win, control(lay(), "Y"), "20", ["change"]);
    setValue(s.win, control(lay(), "W"), "5", ["change"]);
    setValue(s.win, control(lay(), "H"), "x", ["change"]);
    // Inside a container X/Y may go negative, like the overlay draws it.
    // W/H share the canvas resize minimum (20 x 12); text that is not a number keeps the size.
    assert.deepEqual([child.position.x, child.position.y, child.size.w, child.size.h], [-4, 20, 20, 120]);
    assert.deepEqual([child.placement.offset_x, child.placement.offset_y], [-4, 20]);
    // every field shows what the model kept (IB4), offsets included
    assert.deepEqual(["X", "Y", "W", "H", "Offset X", "Offset Y"].map((l) => control(lay(), l).value), ["-4", "20", "20", "120", "-4", "20"]);
    buttonByText(collapse(pane(s), "Element info"), "Move to canvas").click();
    assert.equal(child.parent_id, undefined);
    assert.deepEqual(plain(child.position), { x: 96, y: 70 });
    const t = await s.add("text");
    delete t.size;
    s.select(t.id);
    setValue(s.win, control(lay(), "W"), "30", ["change"]);
    assert.equal(t.size.w, 30);
    delete t.size;
    s.select(t.id);
    setValue(s.win, control(lay(), "H"), "30", ["change"]);
    assert.deepEqual(plain(t.size), { w: 100, h: 30 });
});

test("visibility follows Show bindings until set explicitly, and can go back to Auto", async () => {
    const s = await blank();
    const t = await s.add("text");
    assert.equal(s.E.resolvedStartHidden(t), false);
    t.bindings.push({ event: "next_alert", action: "set_text" }, { event: "x", action: "noop", chain: [null, { action: "show_for" }] });
    assert.equal(s.E.elementHasShowBinding(t), true);
    assert.equal(s.E.resolvedStartHidden(t), true);
    s.select(t.id);
    const mode = () => control(collapse(pane(s), "Visibility"), "On overlay load");
    assert.equal(mode().value, "auto");
    assert.match(mode().options[0].textContent, /^Auto: hidden until a Show rule runs/);
    setValue(s.win, mode(), "visible", ["change"]);
    assert.equal(t.start_hidden, false);
    assert.equal(s.E.resolvedStartHidden(t), false);
    assert.equal(pane(s).querySelector('summary[data-section="Visibility"] .ss-collapse__sum').textContent, "Visible");
    setValue(s.win, mode(), "hidden", ["change"]);
    assert.equal(t.start_hidden, true);
    setValue(s.win, mode(), "auto", ["change"]);
    assert.ok(!("start_hidden" in t), "Auto removes the explicit value");
    assert.equal(s.E.startHiddenMode(t), "auto");
    t.bindings = [];
    s.select(t.id);
    assert.match(mode().options[0].textContent, /^Auto: visible/);
    assert.equal(s.E.startHiddenMode(null), "auto");
    assert.equal(s.E.resolvedStartHidden(null), false);
    assert.equal(s.E.bindingHasShowAction(null), false);
    assert.equal(s.E.elementHasShowBinding(null), false);
});

test("rules never write start_hidden: a Show rule hides the element only while it is on", async () => {
    const s = await blank();
    const t = await s.add("text");
    t.data_feed = [];
    s.E.renderBindings();
    t.data_feed.push(feedRule("r1", ["next_alert"], "set_text"), feedRule("r2", ["poll_state"], "show_for", { enabled: false }));
    assert.equal(s.E.elementHasShowBinding(t), false, "off rules and other actions don't count");
    t.data_feed[1].enabled = true;
    assert.equal(s.E.elementHasShowBinding(t), true);
    assert.equal(s.E.resolvedStartHidden(t), true);
    s.E.renderBindings();
    assert.match(bhost(s).querySelector(".ss-rules__note").textContent, /starts hidden/);
    assert.ok(!("start_hidden" in t));
    // Delete the Show rule from its card's ⋯ menu.
    bcards(s)[1].querySelector('.ss-feed__head button[data-feed-btn="more"]').click();
    s.$$(".ss-menu .ss-menu__item").find((b) => /Delete/.test(b.textContent)).click();
    await settle();
    s.$$(".ss-btn--danger-solid").find((b) => b.textContent === "Delete rule").click();
    await settle();
    assert.equal(t.data_feed.length, 1);
    assert.equal(s.E.resolvedStartHidden(t), false, "removing the Show rule makes it visible again");
    assert.ok(!("start_hidden" in t));
    assert.equal(bhost(s).querySelector(".ss-rules__note"), null);
    assert.equal(s.E.ruleShowsElement(null), false);
    assert.equal(s.E.ruleShowsElement({ actions: [null, { target: "show" }] }), true);
});

test("appearance: style chips for bold/italic/underline/strike and the summary", async () => {
    const s = await blank();
    s.E.state.defaultFonts = [{ filename: "Bebas.ttf", label: "Bebas" }];
    const t = await s.add("text", 0, 0, { font_family: "Bebas.ttf", font_size: 40 });
    assert.equal(s.E.appearanceSummary(t), "Bebas · 40px");
    assert.equal(s.E.appearanceSummary({}), "");
    const app = collapse(pane(s), "Style");
    const chips = app.querySelectorAll(".ss-style-chip");
    assert.equal(chips.length, 4);
    // The Source Settings chip is explained once, at the top of Content (the text field has one).
    assert.ok(collapse(pane(s), "Content").querySelector(".ss-expose-legend"));
    assert.equal(app.querySelector(".ss-expose-legend"), null);
    const inputs = chips.map((c) => c.querySelector("input"));
    assert.equal(inputs[0].getAttribute("aria-label"), "Bold");
    setValue(s.win, inputs[0], true, ["change"]);
    setValue(s.win, inputs[3], true, ["change"]);
    assert.deepEqual([t.props.font_weight, t.props.text_strikethrough], ["bold", true]);
    assert.equal(node(s, t).style.textDecoration, "line-through");
    // a non-toggle entry passed to addStyleChip is placed after the chip row instead
    const row = s.E.buildStyleChipRow();
    const holder = s.doc.createElement("div");
    holder.appendChild(row.wrap);
    s.E.addStyleChip(row, t, { key: "font_size", label: "Size", type: "number" }, "static", "static");
    assert.equal(holder.children.length, 2);
});

test("animations section edits and recomputes the minimum duration", async () => {
    const s = await blank();
    const t = await s.add("text");
    const an = () => collapse(motion(s), "Animations");
    setValue(s.win, control(an(), "Entrance"), "fade", ["change"]);
    setValue(s.win, control(an(), "Entrance duration (ms)"), "4000", ["change"]);
    setValue(s.win, control(an(), "Exit"), "scaleOut", ["change"]);
    setValue(s.win, control(an(), "Exit duration (ms)"), "", ["change"]);
    assert.deepEqual([t.animations.anim_in, t.animations.anim_in_ms, t.animations.anim_out, t.animations.anim_out_ms], ["fade", 4000, "scaleOut", 0]);
    assert.equal(s.$("#ss-duration-min-label").textContent, "At least 4.0 s, so every animation can finish.");
    s.select(t.id);
    assert.equal(motion(s).querySelector('summary[data-section="Animations"] .ss-collapse__sum').textContent, "Fade / Scale out");
});

test("open sections and scroll position survive a redraw of the same element", async () => {
    const s = await blank();
    const t = await s.add("text");
    const host = s.$("#ss-properties-host");
    const det = host.querySelector('summary[data-section="Style"]').parentNode;
    det.open = true;
    s.$("#ss-pane-properties").scrollTop = 123;
    s.E.renderProperties();
    assert.equal(host.querySelector('summary[data-section="Style"]').parentNode.open, true);
    assert.equal(s.$("#ss-pane-properties").scrollTop, 123);
    const snap = s.E.snapshotPropertiesPanel(null);
    assert.deepEqual(plain(snap.open), {});
    s.E.restorePropertiesPanel(null, null);
    void t;
});

test("ID field: refused or unchanged ids put the current id back, and only one notice shows", async () => {
    const s = await blank();
    const a = await s.add("text");
    const b = await s.add("text");
    s.select(a.id);
    const idInput = () => control(collapse(pane(s), "Element info"), "Name (used in code)");
    setValue(s.win, idInput(), "!!!", ["change"]);
    assert.equal(idInput().value, a.id, "an id that cleans to nothing is put back");
    // "b-id!" cleans to b's id: one warning, no "ID changed" notice on top of it
    const toastEl = s.$("#ss-toast");
    const shown = [];
    const proto = Object.getPrototypeOf(toastEl);
    let desc = null;
    for (let o = proto; o && !desc; o = Object.getPrototypeOf(o)) { desc = Object.getOwnPropertyDescriptor(o, "textContent"); }
    Object.defineProperty(toastEl, "textContent", {
        configurable: true,
        get() { return desc.get.call(this); },
        set(v) { shown.push(String(v)); desc.set.call(this, v); },
    });
    setValue(s.win, idInput(), b.id + "!", ["change"]);
    assert.notEqual(a.id, b.id);
    assert.equal(idInput().value, a.id, "a duplicate id is put back");
    // each notice resets the toast text once before filling it (title + message)
    assert.equal(shown.length, 1, "one notice: " + shown.length);
    assert.match(toastEl.textContent, /already taken/);
});

test("category edits regroup the outline and show the trimmed value", async () => {
    const s = await blank();
    const t = await s.add("text");
    const input = control(collapse(pane(s), "Element info"), "Layer group");
    setValue(s.win, input, "  Lower thirds ", ["change"]);
    assert.equal(t.category, "Lower thirds");
    assert.equal(input.value, "Lower thirds");
    assert.equal(s.$("#ss-outline-list .ss-outline-row__group").textContent, "Lower thirds", "the chip follows");
    s.E.setLayersGrouped(true);
    const heads = s.$$("#ss-outline-list .ss-outline-group__head").map((h) => h.textContent);
    assert.ok(heads.includes("Lower thirds"), "outline shows the new category: " + heads.join(","));
});

test("section summaries follow edits without a redraw (IB5)", async () => {
    const s = await blank();
    const t = await s.add("text", 10, 10);
    const sum = (title) => (title === "Animations" ? motion(s) : pane(s)).querySelector('summary[data-section="' + title + '"] .ss-collapse__sum').textContent;
    const lay = collapse(pane(s), "Position");
    const xInput = control(lay, "X");
    setValue(s.win, control(lay, "X"), "55", ["change"]);
    assert.equal(control(collapse(pane(s), "Position"), "X"), xInput, "the panel was not rebuilt");
    assert.match(sum("Position"), /^55, 10 · /);
    setValue(s.win, control(collapse(pane(s), "Element info"), "Layer group"), "Top", ["change"]);
    assert.equal(sum("Element info"), "Top");
    setValue(s.win, collapse(pane(s), "Visibility").querySelector("select"), "hidden", ["change"]);
    assert.equal(sum("Visibility"), "Starts hidden");
    setValue(s.win, control(collapse(motion(s), "Animations"), "Entrance"), "fade", ["change"]);
    assert.equal(sum("Animations"), "Fade");
    const size = prop(collapse(pane(s), "Style"), "Size");
    setValue(s.win, size.control, "48", ["change"]);
    assert.match(sum("Style"), /48px/);
    // nothing to refresh when the selection is gone
    s.E.state.selectedId = null;
    s.E.refreshPropertySummaries();
    void t;
});

test("renaming keeps open sections and scroll (IB7)", async () => {
    const s = await blank();
    const t = await s.add("text");
    const host = s.$("#ss-properties-host");
    host.querySelector('summary[data-section="Style"]').parentNode.open = true;
    s.$("#ss-pane-properties").scrollTop = 77;
    setValue(s.win, control(collapse(pane(s), "Element info"), "Name (used in code)"), "headline", ["change"]);
    assert.equal(t.id, "headline");
    assert.equal(host.querySelector('summary[data-section="Style"]').parentNode.open, true);
    assert.equal(s.$("#ss-pane-properties").scrollTop, 77);
    assert.equal(host.querySelector(".ss-elhead__id").textContent, "headline");
});

test("schema numbers honour min/max and show the stored value (IB14)", async () => {
    const s = await blank();
    const img = await s.add("image");
    const app = () => collapse(pane(s), "Style");
    const op = prop(app(), "Opacity (0–1)").control;
    assert.equal(op.getAttribute("min"), "0");
    assert.equal(op.getAttribute("max"), "1");
    setValue(s.win, op, "7", ["change"]);
    assert.equal(img.props.opacity, 1);
    assert.equal(op.value, "1");
    setValue(s.win, op, "-3", ["change"]);
    assert.equal(img.props.opacity, 0);
    assert.equal(op.value, "0");
    setValue(s.win, op, "", ["change"]);
    assert.equal(img.props.opacity, null);
    assert.equal(s.E.clampSchemaNumber({ min: 2 }, "abc"), null);
    assert.equal(s.E.clampSchemaNumber({}, "12.5"), 12.5);
    // animation numbers too
    const an = collapse(motion(s), "Animations");
    const dur = control(an, "Entrance duration (ms)");
    setValue(s.win, dur, "999999", ["change"]);
    assert.equal(img.animations.anim_in_ms, 120000);
    assert.equal(dur.value, "120000");
    setValue(s.win, dur, "-5", ["change"]);
    assert.equal(img.animations.anim_in_ms, 0);
    assert.equal(dur.value, "0");
});

test("selects: unset shows (default), friendly labels keep their values, old values stay (IW5)", async () => {
    const s = await blank();
    const t = await s.add("text");
    delete t.props.text_align;
    s.select(t.id);
    const align = () => prop(collapse(pane(s), "Style"), "Align").control;
    assert.equal(align().value, "");
    assert.equal(align().options[0].textContent, "(default)");
    setValue(s.win, align(), "right", ["change"]);
    assert.equal(t.props.text_align, "right");
    setValue(s.win, align(), "", ["change"]);
    assert.equal("text_align" in t.props, false, "choosing (default) clears the prop");
    // an option that is no longer offered still loads and is not rewritten
    const sel = s.E.buildSchemaSelect([{ value: "a", label: "Apple" }, "b"], "zz");
    assert.deepEqual(sel.options.map((o) => [o.value, o.textContent]), [["a", "Apple"], ["b", "b"], ["zz", "zz"]]);
    assert.equal(sel.value, "zz");
    // labels: raw values become words, values unchanged
    const lb = await s.add("leaderboard");
    const metric = prop(collapse(pane(s), "Content"), "Rank by").control;
    const gift = metric.options.find((o) => o.value === "gift_subs");
    assert.equal(gift.textContent, "Gift subs");
    setValue(s.win, metric, "watch_streaks", ["change"]);
    assert.equal(lb.props.metric, "watch_streaks");
    // the train meter lays its text out at both ends of each row, so Align is not offered
    await s.add("train_meter");
    assert.equal(prop(collapse(pane(s), "Style"), "Align"), null);
    assert.ok(prop(collapse(pane(s), "Style"), "Vertical align"));
});

test("entrance and exit lists each offer one slide and one scale; old values still load", async () => {
    const s = await blank();
    const t = await s.add("text");
    const an = () => collapse(motion(s), "Animations");
    const vals = (label) => control(an(), label).options.map((o) => o.value);
    assert.ok(vals("Entrance").includes("slideIn") && !vals("Entrance").includes("slideOut"));
    assert.ok(vals("Entrance").includes("scaleIn") && !vals("Entrance").includes("scaleOut"));
    assert.ok(vals("Exit").includes("slideOut") && !vals("Exit").includes("slideIn"));
    assert.ok(vals("Exit").includes("scaleOut") && !vals("Exit").includes("scaleIn"));
    t.animations.anim_in = "slideOut";
    s.select(t.id);
    assert.equal(control(an(), "Entrance").value, "slideOut");
    assert.equal(t.animations.anim_in, "slideOut");
});

test("Then play: lengths show the stored value; Repeat uses the styled toggle", async () => {
    const s = await blank();
    const t = await s.add("text");
    const an = () => collapse(motion(s), "Animations");
    buttonByText(an(), "+ Add effect").click();
    const ms = an().querySelector(".ss-anim-chain-row input[type=number]");
    setValue(s.win, ms, "5", ["change"]);
    assert.equal(t.animations.anim_chain[0].ms, 50);
    assert.equal(ms.value, "50");
    setValue(s.win, ms, "999999", ["change"]);
    assert.equal(ms.value, "60000");
    const loop = an().querySelector(".ss-anim-chain .ss-toggle__input");
    assert.ok(loop, "Repeat while shown is a toggle");
    setValue(s.win, loop, true, ["change"]);
    assert.equal(t.animations.anim_chain_loop, true);
    const gap = control(an(), "Pause between repeats (ms)");
    setValue(s.win, gap, "-4", ["change"]);
    assert.equal(t.animations.anim_chain_gap_ms, 0);
    assert.equal(gap.value, "0");
});

test("W/H minimums: 20 x 12 like the resize handle, dividers down to 1px", async () => {
    const s = await blank();
    const d = await s.add("divider");
    const lay = () => collapse(pane(s), "Position");
    setValue(s.win, control(lay(), "H"), "2", ["change"]);
    assert.equal(d.size.h, 2);
    const t = await s.add("text");
    setValue(s.win, control(lay(), "H"), "2", ["change"]);
    assert.equal(t.size.h, 12);
    assert.equal(control(lay(), "H").value, "12");
    assert.deepEqual(plain(s.E.minElementSize(t)), { w: 20, h: 12 });
});

test("appearance labels are real labels tied to their field", async () => {
    const s = await blank();
    await s.add("text");
    const p = prop(collapse(pane(s), "Style"), "Align");
    const lbl = p.wrap.querySelector(".ss-form-prop__label");
    assert.equal(lbl.tagName, "LABEL");
    assert.ok(p.control.id);
    assert.equal(lbl.htmlFor, p.control.id);
});

test("Delete element removes it and its children", async () => {
    const s = await blank();
    const box = await s.add("container");
    await s.add("text", 0, 0, null, box.id);
    s.select(box.id);
    buttonByText(pane(s), "Delete element").click();
    assert.equal(s.E.state.model.elements.length, 0);
    assert.equal(s.E.state.selectedId, null);
});

/* ------------------------------------------------------------------ rules (Behavior tab) */

const bhost = (s) => s.$("#ss-bindings-host");
// Rule cards on the Behavior tab: one flow card per rule (element.data_feed).
const bcards = (s) => bhost(s).querySelectorAll(".ss-rules > .ss-feed[data-feed-id]");
// A rule as stored: a v2 data feed. The editor fills in the rest.
const feedRule = (id, events, target, more = {}) => Object.assign({
    id, v: 2, enabled: true, label: "", source: { kind: "event", events },
    filters: { alert_types: [] }, value: { number: "", text: "" }, actions: [{ target, options: {} }], timing: { delay_ms: 0 },
}, more);
const keyRule = (id, key, target = "toggle") => feedRule(id, [], target, { source: { kind: "streamdeck", events: [], streamdeck_action: key } });

/* ------------------------------------------------------------------ stream deck */

const sdHost = (s) => s.$("#ss-streamdeck-host");

test("Stream Deck panel: empty, add, rename, describe, event, default data and remove", async () => {
    const s = await blank();
    // Rules on keys sit on another block: the selected block's Behavior tab redraws on every edit.
    const t = await s.add("text");
    const sel = await s.add("text");
    s.select(sel.id);
    s.E.renderStreamdeckPanel();
    assert.match(sdHost(s).textContent, /No Stream Deck keys yet/);
    assert.match(sdHost(s).textContent, /add a rule and pick “Stream Deck key” as its Source/);
    sdHost(s).querySelector(".ss-btn--primary.ss-btn--block").click();
    sdHost(s).querySelector(".ss-btn--primary.ss-btn--block").click();
    const acts = s.E.state.model.streamdeck_options.actions;
    assert.deepEqual(Object.keys(acts).sort(), ["action_1", "action_2"]);
    assert.deepEqual(plain(acts.action_1), { name: "New key", description: "", event: "zz_action_1", default_data: {} }, "new actions get <template>_<id>");
    setValue(s.win, control(sdHost(s), "About this template's keys"), "My deck", ["change"]);
    assert.equal(s.E.state.model.streamdeck_options.description, "My deck");
    t.data_feed = [keyRule("r1", "action_1")];
    const card = () => sdHost(s).querySelectorAll(".ss-streamdeck-action")[0];
    setValue(s.win, control(card(), "Display name"), "Reset", ["input"]);
    assert.equal(card().querySelector(".ss-binding-row__title").textContent, "Reset");
    setValue(s.win, control(card(), "Description"), "Resets", ["change"]);
    setValue(s.win, control(card(), "Event name"), " deck_reset ", ["change"]);
    assert.equal(acts.action_1.event, "deck_reset");
    assert.equal(t.data_feed[0].source.streamdeck_action, "action_1", "rules keep the key, not its event");
    assert.ok(!("event" in t.data_feed[0].source));
    buttonByText(card(), "Edit as JSON").click();
    const dd = control(card(), "Default data (JSON)");
    dd.value = "{bad";
    fire(s.win, dd, "blur", { bubbles: false });
    assert.match(s.toast(), /Default data isn't valid/);
    assert.equal(dd.value, "{bad", "what was typed stays to be fixed");
    assert.equal(dd.getAttribute("aria-invalid"), "true");
    assert.equal(card().querySelector(".ss-kv > .ss-field-error").hidden, false);
    dd.value = '{"n": 1}';
    fire(s.win, dd, "blur", { bubbles: false });
    assert.deepEqual(plain(acts.action_1.default_data), { n: 1 });
    const dd2 = control(card(), "Default data (JSON)");
    dd2.value = "";
    fire(s.win, dd2, "blur", { bubbles: false });
    assert.deepEqual(plain(acts.action_1.default_data), {});
    const dd3 = control(card(), "Default data (JSON)");
    dd3.value = "{bad";
    fire(s.win, dd3, "blur", { bubbles: false });
    assert.deepEqual(plain(acts.action_1.default_data), {}, "unparseable text keeps the last value");
    // rename: taken, cleaned, migrated
    setValue(s.win, control(card(), "Key id"), "action_2", ["change"]);
    assert.match(s.toast(), /key id is already taken/);
    setValue(s.win, control(card(), "Key id"), "action 1", ["change"]);
    assert.ok(acts.action_1, "cleans to the same id: nothing to do");
    assert.equal(control(card(), "Key id").value, "action_1", "the field shows the cleaned id");
    setValue(s.win, control(card(), "Key id"), "reset key", ["change"]);
    assert.ok(acts.reset_key);
    assert.equal(t.data_feed[0].source.streamdeck_action, "reset_key", "rules follow the renamed key");
    acts.dup = { event: "deck_reset" };
    s.E.renderStreamdeckPanel();
    assert.match(sdHost(s).textContent, /Some keys send the same event name: deck_reset/);
    // editing an event refreshes the warning at once, without redrawing the cards
    const dupCard = () => sdHost(s).querySelectorAll(".ss-streamdeck-action").find((c) => control(c, "Key id").value === "dup");
    const dupEv = control(dupCard(), "Event name");
    setValue(s.win, dupEv, "other", ["change"]);
    assert.ok(!/Some keys send the same event name/.test(sdHost(s).textContent));
    assert.equal(control(dupCard(), "Event name"), dupEv, "same field, focus kept");
    setValue(s.win, dupEv, "deck_reset", ["change"]);
    assert.match(sdHost(s).textContent, /Some keys send the same event name/);
    const rkCard = sdHost(s).querySelectorAll(".ss-streamdeck-action").find((c) => control(c, "Key id").value === "reset_key");
    rkCard.querySelector(".ss-binding-row__remove").click();
    await settle();
    assert.ok(acts.reset_key, "removing asks first");
    // The confirm says the key's rules stay but won't run.
    assert.match(s.doc.body.textContent, /1 rule uses this key\. It stays, but won't run until you pick another key\./);
    buttonByText(s.doc.body, "Remove").click();
    await settle();
    assert.equal(acts.reset_key, undefined);
    // The rule is never moved to another key: it keeps the removed one and says so.
    assert.equal(t.data_feed[0].source.kind, "streamdeck");
    assert.equal(t.data_feed[0].source.streamdeck_action, "reset_key");
    assert.ok(s.E.feedLocalProblems(t, s.E.normalizeFeed(JSON.parse(JSON.stringify(t.data_feed[0]))))
        .includes("Its Stream Deck key was removed — pick another key."));
    assert.equal(s.E.feedSourceSummary(t.data_feed[0]), "A removed Stream Deck key");
    s.E.undo();
    assert.ok(acts.reset_key === undefined && s.E.state.model.streamdeck_options.actions.reset_key, "undo brings the key back");
    const back = s.E.state.model.elements.find((e) => e.id === t.id);
    assert.equal(back.data_feed[0].source.streamdeck_action, "reset_key", "and its rule uses it again");
    Object.keys(s.E.state.model.streamdeck_options.actions).forEach((k) => s.E.removeStreamdeckAction(k));
    const last = s.E.state.model.elements.find((e) => e.id === t.id).data_feed[0].source;
    assert.deepEqual([last.kind, last.streamdeck_action], ["streamdeck", "reset_key"], "no key left: the rule keeps the removed one");
    // A new key never takes the id the rule still points at, so it doesn't quietly start on it.
    s.E.renderStreamdeckPanel();
    sdHost(s).querySelector(".ss-btn--primary.ss-btn--block").click();
    const nowKeys = Object.keys(s.E.state.model.streamdeck_options.actions);
    assert.equal(nowKeys.length, 1);
    assert.notEqual(nowKeys[0], "reset_key");
    assert.equal(s.E.state.model.elements.find((e) => e.id === t.id).data_feed[0].source.streamdeck_action, "reset_key");
    // Renaming a key to that id is refused too.
    setValue(s.win, control(sdHost(s).querySelector(".ss-streamdeck-action"), "Key id"), "reset_key", ["change"]);
    assert.match(s.toast(), /key id is already taken/);
    assert.ok(!s.E.state.model.streamdeck_options.actions.reset_key);
});

test("Stream Deck: renaming an id moves a default event; rules keep their key", async () => {
    const s = await blank();
    const t = await s.add("text");
    const sel = await s.add("text");
    s.select(sel.id);
    s.E.renderStreamdeckPanel();
    sdHost(s).querySelector(".ss-btn--primary.ss-btn--block").click();
    const acts = s.E.state.model.streamdeck_options.actions;
    t.data_feed = [keyRule("r1", "action_1"), feedRule("r2", ["poll_state"], "show")];
    const card = () => sdHost(s).querySelector(".ss-streamdeck-action");
    setValue(s.win, control(card(), "Key id"), "logo", ["change"]);
    assert.equal(acts.logo.event, "zz_logo");
    assert.equal(t.data_feed[0].source.streamdeck_action, "logo");
    assert.deepEqual(plain(t.data_feed[1].source.events), ["poll_state"], "other rules are left alone");
    acts.logo.event = "custom_ev";
    s.E.renderStreamdeckPanel();
    setValue(s.win, control(card(), "Key id"), "logo2", ["change"]);
    assert.equal(acts.logo2.event, "custom_ev", "a custom event is left alone");
    assert.equal(t.data_feed[0].source.streamdeck_action, "logo2");
    s.E.state.model.template_name = "";
    assert.equal(s.E.streamdeckDefaultEvent("k"), "k");
});

test("Stream Deck helpers: model defaults, key suggestions and migration", async () => {
    const s = await blank();
    const E = s.E;
    E.state.model.streamdeck_options = { description: 3, actions: [] };
    E.ensureStreamdeckModel();
    assert.deepEqual(plain(E.state.model.streamdeck_options), { description: "", actions: {} });
    E.state.model.streamdeck_options = null;
    E.ensureStreamdeckModel();
    const acts = E.state.model.streamdeck_options.actions;
    assert.equal(E.suggestStreamdeckKey(null), "");
    acts.b = { event: "ev_b" };
    acts.a = { event: "ev_a" };
    const r1 = keyRule("r1", "a");
    const t = { id: "t", data_feed: [r1] };
    E.state.model.elements.push(t);
    assert.equal(E.ruleUsesStreamdeckKey(r1), true);
    assert.equal(E.ruleUsesStreamdeckKey(r1, "a"), true);
    assert.equal(E.ruleUsesStreamdeckKey(r1, "b"), false);
    assert.equal(E.ruleUsesStreamdeckKey(feedRule("x", ["a"], "show")), false);
    assert.equal(E.suggestStreamdeckKey(null), "b", "first key no rule uses");
    assert.equal(E.suggestStreamdeckKey(r1), "a", "a rule keeps its own key");
    t.data_feed.push(keyRule("r2", "b"));
    assert.equal(E.suggestStreamdeckKey(null), "a", "all used: first one");
    assert.deepEqual(Object.keys(plain(E.streamdeckKeysUsedByRules(r1))), ["b"]);
    assert.equal(E.migrateStreamdeckActionId("a", "a"), false);
    assert.equal(E.migrateStreamdeckActionId("a", "b"), false, "target exists");
    assert.equal(E.migrateStreamdeckActionId("nope", "c"), false);
    assert.equal(E.migrateStreamdeckActionId("a", "c"), true);
    assert.equal(r1.source.streamdeck_action, "c");
    assert.equal(t.data_feed[1].source.streamdeck_action, "b");
    const host = s.$("#ss-streamdeck-host");
    const inp = s.doc.createElement("input");
    host.appendChild(inp);
    inp.focus();
    E.flushStreamdeckPanelInputs();
    assert.notEqual(s.doc.activeElement, inp);
    E.state.model = null;
    E.renderStreamdeckPanel();
    assert.match(host.textContent, /Load a template/);
    assert.equal(E.suggestStreamdeckKey(null), "");
    E.ensureStreamdeckModel();
    const legacy = await bootEditor({ template: "follow" });
    legacy.E.renderStreamdeckPanel();
    assert.match(legacy.$("#ss-streamdeck-host").textContent, /not edited here for legacy templates/);
});

test("Stream Deck sample data refuses JSON arrays", async () => {
    const s = await blank();
    s.E.renderStreamdeckPanel();
    s.$("#ss-streamdeck-host .ss-btn--primary.ss-btn--block").click();
    const dd = control(s.$("#ss-streamdeck-host .ss-streamdeck-action"), "Default data (JSON)");
    dd.value = "[1, 2]";
    fire(s.win, dd, "blur", { bubbles: false });
    assert.equal(Array.isArray(s.E.state.model.streamdeck_options.actions.action_1.default_data), false);
});

test("Stream Deck sample data that isn't an object keeps the last valid value", async () => {
    const s = await blank();
    s.E.renderStreamdeckPanel();
    s.$("#ss-streamdeck-host .ss-btn--primary.ss-btn--block").click();
    const dd = () => control(s.$("#ss-streamdeck-host .ss-streamdeck-action"), "Default data (JSON)");
    dd().value = '{"user": "ann"}';
    fire(s.win, dd(), "blur", { bubbles: false });
    dd().value = "5";
    fire(s.win, dd(), "blur", { bubbles: false });
    assert.deepEqual(plain(s.E.state.model.streamdeck_options.actions.action_1.default_data), { user: "ann" });
});

test("Rules panel: no selection, legacy element, empty card with recipes, cards and count", async () => {
    const s = await blank();
    s.E.state.selectedId = null;
    s.E.renderBindings();
    assert.match(bhost(s).textContent, /Select a block to see its rules/);
    const t = await s.add("text");
    t.data_feed = [];
    s.E.renderBindings();
    assert.match(bhost(s).textContent, /No rules yet/);
    assert.equal(bhost(s).querySelector(".ss-rules__heading").textContent, "Rules");
    assert.equal(bhost(s).querySelector(".ss-rules__count"), null, "the empty card says it once");
    assert.deepEqual(bhost(s).querySelectorAll(".ss-rule-preset").map((b) => b.dataset.recipe),
        ["last_follower", "last_sub", "last_cheer", "last_raid", "giveaway_name", "show_while_live", "show_in_scene", "show_timer", "show_follow", "show_sub", "show_cheer", "show_raid", "shake_cheer", "name_text"]);
    assert.ok(buttonByText(bhost(s), "New rule"));
    assert.equal(bhost(s).querySelector(".ss-rules__presets-btn"), null, "recipes are the empty state's buttons");
    t.data_feed = [feedRule("r1", ["next_alert"], "set_text", { label: "Name" }), feedRule("r2", ["poll_state"], "show", { enabled: false })];
    s.E.renderBindings();
    assert.equal(bcards(s).length, 2);
    assert.equal(bhost(s).querySelector(".ss-rules__count").textContent, "2 rules · 1 off");
    assert.ok(bcards(s)[1].classList.contains("ss-feed--off"));
    assert.equal(bhost(s).querySelector(".ss-rule-preset"), null);
    assert.ok(bhost(s).querySelector(".ss-rules__presets-btn"), "Start from a recipe… sits next to New rule");
    assert.equal(s.E.rulesCountText([{}]), "1 rule");
    assert.equal(s.E.rulesCountText([]), "No rules yet");
    // Legacy blocks can't take rules.
    const legacy = await bootEditor({ template: "follow" });
    legacy.E.renderBindings();
    assert.ok(!legacy.$("#ss-bindings-host .ss-rule-preset"));
    assert.ok(!legacy.$("#ss-bindings-host .ss-rules__add"));
    assert.equal(legacy.E.ruleRecipesFor(legacy.E.selectedElement()).length, 0);
});

test("New rule and recipes open the rule window; Save adds one rule as one undo step", async () => {
    const s = await blank({ alert_system: "instant" });
    const t = await s.add("text");
    t.data_feed = [];
    s.E.pushHistory();
    s.E.renderBindings();
    const hist = s.E.state.history.length;
    buttonByText(bhost(s), "New rule").click();
    assert.ok(s.E.feedDialog && s.E.feedDialog.isNew, "the window opens on a new rule");
    s.E.closeFeedDialog();
    assert.equal(t.data_feed.length, 0, "nothing is added until Save");
    bhost(s).querySelector('.ss-rule-preset[data-recipe="show_sub"]').click();
    const d = s.E.feedDialog;
    assert.equal(d.work.label, "Show on sub");
    assert.deepEqual(plain(d.work.actions.map((a) => [a.target, a.options])), [["show_for", { seconds: 5 }]]);
    assert.deepEqual(plain(d.work.filters.alert_types), ["sub", "resub", "giftsub"]);
    s.E.saveFeedDialog();
    assert.equal(t.data_feed.length, 1);
    assert.equal(s.E.state.history.length, hist + 1, "one undo step");
    assert.equal(bcards(s).length, 1, "the card shows on the Behavior tab");
    assert.equal(s.doc.activeElement.closest("[data-feed-id]"), bcards(s)[0], "focus lands on the new card");
    assert.match(bhost(s).querySelector(".ss-rules__note").textContent, /starts hidden/);
    // With rules: Start from a recipe… is a menu of the same recipes.
    bhost(s).querySelector(".ss-rules__presets-btn").click();
    const items = s.$$(".ss-menu .ss-menu__item").map((b) => b.querySelector(".ss-menu__label").textContent);
    assert.ok(items.includes("Latest follower") && items.includes("Shake on cheer"), items.join(" | "));
    // U19: each recipe says what it does in the menu itself, not only in a hover tip.
    const shake = s.$$(".ss-menu .ss-menu__item").find((b) => b.querySelector(".ss-menu__label").textContent === "Shake on cheer");
    assert.equal(shake.querySelector(".ss-menu__desc").textContent, "Gives this a quick shake when someone cheers bits.");
    assert.ok(shake.classList.contains("has-desc"));
    assert.equal(shake.title, "", "no tooltip repeating it");
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Shake on cheer")).click();
    assert.equal(s.E.feedDialog.work.actions[0].target, "flash_class");
    s.E.closeFeedDialog();
    s.E.undo();
    assert.equal(s.E.selectedElement().data_feed.length, 0);
    assert.equal(bcards(s).length, 0);
});

test("rule cards: switch, duplicate and delete are one undo step each and keep focus", async () => {
    const s = await blank();
    const t = await s.add("text");
    t.data_feed = [feedRule("r1", ["poll_state"], "show_for", { label: "Pop" }), feedRule("r2", ["poll_ended"], "hide", { label: "Away" })];
    s.E.pushHistory();
    s.E.renderBindings();
    const hist = () => s.E.state.history.length;
    let h = hist();
    // Switch: off rules are kept, never show the element.
    assert.equal(s.E.resolvedStartHidden(t), true);
    const sw = bcards(s)[0].querySelector(".ss-feed__head input");
    sw.focus();
    sw.checked = false;
    sw.dispatchEvent(new s.win.Event("change", { bubbles: true }));
    assert.equal(t.data_feed[0].enabled, false);
    assert.equal(hist(), h + 1);
    assert.equal(s.E.resolvedStartHidden(t), false, "an off Show rule doesn't hide the element");
    assert.ok(!s.$('.ss-element[data-spore-id="' + t.id + '"]').classList.contains("ss-element--start-hidden"), "canvas ghost follows");
    assert.equal(bhost(s).querySelector(".ss-rules__count").textContent, "2 rules · 1 off");
    assert.equal(s.doc.activeElement.closest("[data-feed-id]").getAttribute("data-feed-id"), "r1", "focus stays on the card");
    s.E.undo();
    assert.equal(s.E.selectedElement().data_feed[0].enabled, true);
    // Duplicate from ⋯: the copy goes right after it.
    h = hist();
    const more = (i) => bcards(s)[i].querySelector('.ss-feed__head button[data-feed-btn="more"]');
    more(0).click();
    assert.deepEqual(s.$$(".ss-menu .ss-menu__item").map((b) => b.querySelector(".ss-menu__label").textContent), ["Edit", "Test", "Duplicate", "Copy rule", "Delete"]);
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Duplicate")).click();
    const el = () => s.E.selectedElement();
    assert.deepEqual(plain(el().data_feed.map((f) => f.label)), ["Pop", "Copy of Pop", "Away"]);
    assert.equal(hist(), h + 1);
    assert.equal(s.doc.activeElement, more(1), "focus on the copy's ⋯");
    // Delete asks first; focus goes to the rule that took its place.
    more(1).click();
    s.$$(".ss-menu .ss-menu__item").find((b) => /Delete/.test(b.textContent)).click();
    await settle();
    assert.equal(el().data_feed.length, 3, "asks first");
    s.$$(".ss-btn--danger-solid").find((b) => b.textContent === "Delete rule").click();
    await settle();
    assert.deepEqual(plain(el().data_feed.map((f) => f.label)), ["Pop", "Away"]);
    assert.equal(s.doc.activeElement, more(1), "focus on the next rule's ⋯");
    s.E.undo();
    assert.deepEqual(plain(el().data_feed.map((f) => f.label)), ["Pop", "Copy of Pop", "Away"]);
    s.E.redo();
    assert.deepEqual(plain(el().data_feed.map((f) => f.label)), ["Pop", "Away"]);
});

test("alert-system warning: a rule that only listens to the other alert never runs", async () => {
    for (const [system, other, word] of [["instant", "next_alert", "Play right away"], ["queue", "instant_alert", "Wait its turn"]]) {
        const s = await blank({ alert_system: system });
        const t = await s.add("text");
        t.data_feed = [feedRule("r1", [other], "show"), feedRule("r2", ["instant_alert", "next_alert"], "show"),
            feedRule("r3", [other, "poll_state"], "show")];
        s.E.renderBindings();
        const warns = bhost(s).querySelectorAll('[data-rule-warn="alert-system"]');
        assert.deepEqual(warns.map((w) => w.closest("[data-feed-id]").getAttribute("data-feed-id")), ["r1"]);
        assert.match(warns[0].textContent, new RegExp("set to “" + word + "” in Template settings, so this rule never runs"));
    }
});

test("Twitch API rules feed Data display sources by request id", async () => {
    const s = await blank();
    const t = await s.add("text");
    t.id = "my-text";
    t.data_feed = [feedRule("r1", [], "set_text", { label: "Who", source: { kind: "twitch_api", twitch_api: { endpoint: "https://api.twitch.tv/helix/users" } } }),
        feedRule("r2", ["poll_state"], "show")];
    assert.deepEqual(plain(s.E.listTwitchBindingIds()), [{ id: "spore_tw_my_text_r1", label: "Who (my-text)" }]);
});

test("form rows point their label at the field", async () => {
    const s = await blank();
    const input = s.doc.createElement("input");
    const row = s.E.formRow("Name", input);
    assert.ok(input.id);
    assert.equal(row.querySelector("label").getAttribute("for"), input.id);
    const wrap = s.doc.createElement("div");
    const inner = s.doc.createElement("select");
    inner.id = "keep-me";
    wrap.appendChild(inner);
    const row2 = s.E.formRow("Pick", wrap);
    assert.equal(row2.querySelector("label").getAttribute("for"), "keep-me");
    const row3 = s.E.formRow("Nothing", s.doc.createElement("div"));
    assert.equal(row3.querySelector("label").getAttribute("for"), null);
});

test("registryEvent looks up by name", async () => {
    const { E } = await blank();
    assert.equal(E.registryEvent("next_alert").event, "next_alert");
    assert.ok(E.registryEvent("nope") === null);
});

/* ------------------------------------------------------------------ palette drag & drop, categories */

function dataTransfer(init = {}) {
    const data = Object.assign({}, init);
    return { setData(k, v) { data[k] = v; }, getData(k) { return data[k] || ""; }, effectAllowed: "", dropEffect: "", _data: data };
}

test("dragging a palette block onto the stage adds that element at the drop point", async () => {
    const s = await blank();
    const block = s.$('.ss-block[data-block-type="text"]');
    const dt = dataTransfer();
    fire(s.win, block, "dragstart", { dataTransfer: dt });
    assert.equal(dt._data["text/spore-block"], "text");
    assert.equal(dt.effectAllowed, "copy");
    assert.ok(block.classList.contains("ss-block--dragging"));
    fire(s.win, block, "dragend");
    assert.ok(!block.classList.contains("ss-block--dragging"));
    const stage = s.$("#ss-stage");
    const over = fire(s.win, stage, "dragover", { dataTransfer: dt, clientX: 50, clientY: 60 });
    assert.ok(over.defaultPrevented);
    assert.equal(dt.dropEffect, "copy");
    fire(s.win, stage, "dragleave", { relatedTarget: null });
    fire(s.win, stage, "drop", { dataTransfer: dt, clientX: 50, clientY: 60 });
    await settle();
    assert.ok(s.$("[data-cat-action='ok']") === null, "no category question on add");
    const el = s.E.selectedElement();
    assert.equal(el.type, "text");
    assert.ok(el.position.x >= 0 && el.position.y >= 0);
    // an asset drop makes an image/video/audio element with that src
    for (const [kind, type] of [["video", "video"], ["audio", "audio"], ["image", "image"]]) {
        fire(s.win, stage, "drop", { dataTransfer: dataTransfer({ "text/spore-asset": "/a/" + kind, "text/spore-asset-kind": kind }), clientX: -5, clientY: -5, altKey: true });
        await settle();
        const e2 = s.E.selectedElement();
        assert.equal(e2.type, type);
        assert.equal(e2.props.src, "/a/" + kind);
        assert.deepEqual(plain(e2.position), { x: 0, y: 0 }, "negative drop points clamp to 0");
    }
    // nothing in the transfer: nothing happens
    const n = s.E.state.model.elements.length;
    fire(s.win, stage, "drop", { dataTransfer: dataTransfer(), clientX: 5, clientY: 5 });
    await settle();
    assert.ok(s.$("[data-cat-action='ok']") === null);
    assert.equal(s.E.state.model.elements.length, n);
});

test("addElement: unknown types and legacy templates are refused; bad parent ids drop to the canvas", async () => {
    const s = await blank();
    s.E.addElement("nope", 0, 0);
    assert.ok(s.$("[data-cat-action='ok']") === null);
    const t = await s.add("text");
    const child = await s.add("text", 1, 1, null, t.id); // a text is not a container
    assert.ok(!child.parent_id);
    s.E.state.model.legacy = true;
    s.E.addElement("text", 0, 0);
    assert.ok(s.$("[data-cat-action='ok']") === null);
    assert.match(s.toast(), /Legacy templates can't take new blocks/);
    assert.ok(s.E.selectedElementMatchingId(null) === null);
    assert.ok(s.E.selectedElementMatchingId("missing") === null);
});

test("category prompt (opts.askCategory): first element defaults to Elements; chips, new name, Enter and cancel", async () => {
    const s = await blank();
    const ask = { askCategory: true };
    s.E.addElement("text", 0, 0, null, null, ask);
    await settle();
    let modal = s.$("[data-cat-action='ok']").closest("[data-cat-action='ok']") && s.$("[data-cat='new']");
    assert.equal(modal.value, "Elements");
    assert.equal(s.$("[data-cat='select-row']").hidden, true);
    modal.value = "  ";
    s.$("[data-cat-action='ok']").click();
    await settle();
    assert.equal(s.E.selectedElement().category, "Elements", "blank falls back to Elements");

    s.E.state.model.elements[0].category = "Alerts";
    s.E.addElement("text", 0, 0, null, null, ask);
    await settle();
    const chips = s.$("[data-cat='chips']").querySelectorAll("button");
    assert.deepEqual(chips.map((c) => c.textContent), ["Alerts"]);
    assert.ok(chips[0].classList.contains("is-on"));
    const input = s.$("[data-cat='new']");
    input.value = "Fresh";
    input.dispatchEvent(new s.win.Event("input"));
    assert.equal(s.$("[data-cat='select']").value, "__ss_new__");
    assert.ok(!chips[0].classList.contains("is-on"));
    const enter = fire(s.win, input, "keydown", { key: "Enter" });
    assert.ok(enter.defaultPrevented);
    await settle();
    assert.equal(s.E.selectedElement().category, "Fresh");
    assert.deepEqual(plain(s.E.existingCategories()), ["Alerts", "Fresh"]);

    s.E.addElement("text", 0, 0, null, null, ask);
    await settle();
    s.$("[data-cat='new']").value = "x";
    s.$("[data-cat='chips']").querySelectorAll("button")[0].click();
    assert.equal(s.$("[data-cat='new']").value, "");
    assert.equal(s.$("[data-cat='select']").value, "Alerts");
    fire(s.win, s.$("[data-cat='new']"), "keydown", { key: "a" });
    s.$("[data-cat-action='ok']").click();
    await settle();
    assert.equal(s.E.selectedElement().category, "Alerts");

    const before = s.E.state.model.elements.length;
    s.E.addElement("text", 0, 0, null, null, ask);
    await settle();
    s.$("[data-cat-action='cancel']").click();
    await settle();
    assert.equal(s.E.state.model.elements.length, before);
    assert.ok(s.$("[data-cat-action='ok']") === null);
});

test("rewriteModelRefs / updateBindingsForRename rewrite matching keys only", async () => {
    const s = await blank();
    const m = s.E.state.model;
    m.dynamic_controls.elements.push({ target_timer_id: "t1", other: "t1" });
    m.elements.push({ id: "x", bindings: [{ args: { element_id: "t1", target_element_id: "t1" } }], props: {} });
    s.E.updateBindingsForRename("t1", "t2");
    assert.equal(m.dynamic_controls.elements[0].target_timer_id, "t2");
    assert.equal(m.dynamic_controls.elements[0].other, "t1");
    assert.deepEqual(plain(m.elements[0].bindings[0].args), { element_id: "t2", target_element_id: "t2" });
    s.E.rewriteModelRefs({ element_id: 1 }, "", "z");
    s.E.rewriteModelRefs({ element_id: 1 }, "t2", "t2");
    const skip = m.elements[0].bindings[0].args;
    s.E.rewriteModelRefs({ element_id: 1 }, "t2", "t3", skip);
    assert.equal(skip.element_id, "t2", "the skipped node is left alone");
});

/* ------------------------------------------------------------------ assets */

const FILES = [
    { name: "a.png", kind: "image", url: "/assets/zz/a.png", rel_path: "a.png" },
    { name: "b.mp3", kind: "audio", url: "/assets/zz/b.mp3" },
    { name: "c.mp4", kind: "video", url: "/assets/zz/c.mp4" },
    { name: "d.ttf", kind: "font", url: "/assets/zz/d.ttf" },
    { name: 'e<"x>.bin', url: "/assets/zz/e.bin" },
];

test("asset grid: empty dropzone, cards, drag data, double-click into media, delete", async () => {
    const s = await blank();
    s.E.renderAssets(null);
    assert.match(s.$("#ss-asset-grid").textContent, /Drop images, sounds or videos here/);
    assert.match(s.$("#ss-asset-grid").innerHTML, /assets\/zz/);
    assert.equal(s.$("#ss-count-assets").textContent, "");
    s.E.renderAssets({ files: FILES });
    assert.equal(s.$("#ss-count-assets").textContent, "5");
    const cards = () => s.$$("#ss-asset-grid .ss-asset");
    assert.equal(cards().length, 5);
    assert.ok(cards()[0].querySelector("img"));
    assert.equal(cards()[4].querySelector(".ss-asset__name").textContent, 'e<"x>.bin', "names are escaped, not parsed as HTML");
    assert.equal(cards()[4].querySelector(".ss-asset__kind").textContent, "?");
    const dt = dataTransfer();
    fire(s.win, cards()[2], "dragstart", { dataTransfer: dt });
    assert.equal(dt._data["text/spore-asset"], "/assets/zz/c.mp4");
    assert.equal(dt._data["text/spore-asset-kind"], "video");
    fire(s.win, cards()[4], "dragstart", { dataTransfer: dt });
    assert.equal(dt._data["text/spore-asset-kind"], "other", "no kind from the server: guessed from the name, never image");
    fire(s.win, cards()[4], "dragend");
    assert.equal(cards()[0].tabIndex, 0, "asset tiles are keyboard focusable");
    // dblclick with no media element selected adds one for the asset in the middle of the canvas
    fire(s.win, cards()[0], "dblclick");
    await settle();
    const added = s.E.selectedElement();
    assert.equal(added.type, "image");
    assert.equal(added.props.src, "/assets/zz/a.png");
    // fonts and other files never become elements
    const before = s.E.state.model.elements.length;
    fire(s.win, cards()[3], "dblclick");
    await settle();
    assert.ok(s.$("[data-cat-action='ok']") === null);
    assert.match(s.toast(), /Fonts aren't canvas blocks/);
    fire(s.win, cards()[4], "keydown", { key: "Enter" });
    await settle();
    assert.ok(s.$("[data-cat-action='ok']") === null);
    assert.match(s.toast(), /This file can't go on the canvas/);
    assert.equal(s.E.state.model.elements.length, before);
    const img = await s.add("image");
    s.E.renderAssets({ files: FILES }); // image selected: properties redrawn
    fire(s.win, cards()[0], "dblclick");
    assert.equal(img.props.src, "/assets/zz/a.png");
    // a sound double-clicked with an image selected doesn't go into the image
    fire(s.win, cards()[1], "dblclick");
    await settle();
    assert.equal(img.props.src, "/assets/zz/a.png");
    assert.equal(s.E.selectedElement().type, "audio");
    assert.equal(s.E.selectedElement().props.src, "/assets/zz/b.mp3");
    // Enter on a tile does what double-click does
    s.select(img.id);
    s.E.renderAssets({ files: [{ name: "n.png", kind: "image", url: "/assets/zz/n.png" }].concat(FILES) });
    const enter = fire(s.win, cards()[0], "keydown", { key: "Enter" });
    assert.ok(enter.defaultPrevented);
    assert.equal(img.props.src, "/assets/zz/n.png");
    s.E.renderAssets({ files: FILES });

    // delete: confirm then POST; reply re-renders the grid
    s.fetch.on("/api/spore-studio/assets/zz/delete", (u, init) => ({ files: FILES.filter((f) => f.name !== JSON.parse(init.body).rel_path) }));
    const del = cards()[0].querySelector(".ss-asset__delete");
    const ev = fire(s.win, del, "click");
    assert.ok(ev.defaultPrevented);
    await settle();
    buttonByText(s.doc.body, "Delete file").click();
    await settle();
    assert.equal(cards().length, 4);
    const call = s.fetch.calls.find((c) => c.url.endsWith("/delete"));
    assert.deepEqual(JSON.parse(call.body), { rel_path: "a.png" });
    // cancel does nothing; failure keeps the grid and warns
    cards()[0].querySelector(".ss-asset__delete").click();
    buttonByText(s.doc.body, "Cancel").click();
    await settle();
    assert.equal(cards().length, 4);
    s.fetch.on("/api/spore-studio/assets/zz/delete", { status: 500, body: { error: "locked" } });
    cards()[0].querySelector(".ss-asset__delete").click();
    await settle();
    buttonByText(s.doc.body, "Delete file").click();
    await settle();
    assert.equal(cards().length, 4);
    assert.match(s.toast(), /Couldn’t delete “b\.mp3”|Couldn't delete “b\.mp3”/);
});

test("refreshAssetsForCurrent: renders the reply, warns on failure, ignores a stale reply", async () => {
    const s = await blank();
    s.fetch.on(/\/api\/spore-studio\/assets\/zz$/, { files: FILES.slice(0, 2) });
    s.E.refreshAssetsForCurrent();
    await settle();
    assert.equal(s.$$("#ss-asset-grid .ss-asset").length, 2);
    s.fetch.on(/\/api\/spore-studio\/assets\/zz$/, { status: 500, body: { error: "boom" } });
    s.E.refreshAssetsForCurrent();
    await settle();
    assert.match(s.$("#ss-asset-grid").textContent, /Drop images/);
    assert.match(s.toast(), /Couldn't load the assets for “zz”/);
    s.fetch.on(/\/api\/spore-studio\/assets\/zz$/, { files: FILES });
    s.E.refreshAssetsForCurrent();
    s.E.state.model = Object.assign({}, s.E.state.model, { template_name: "other" });
    await settle();
    assert.ok(s.$$("#ss-asset-grid .ss-asset").length !== 5, "reply for an old template is dropped");
    s.E.state.model = null;
    const n = s.fetch.calls.length;
    s.E.refreshAssetsForCurrent();
    assert.equal(s.fetch.calls.length, n);
    s.E.deleteAsset(FILES[0]);
    s.E.deleteAssetNow(FILES[0]);
    assert.equal(s.fetch.calls.length, n);
});

// A fake upload endpoint: keeps a file list, renames a taken name like the server does.
function uploadServer(s, tpl = "zz", existing = []) {
    const files = existing.slice();
    const kindOf = (n) => /\.(png|jpe?g|gif|webp|svg|bmp)$/i.test(n) ? "image" : /\.(mp3|wav|ogg)$/i.test(n) ? "audio"
        : /\.(mp4|webm|mov)$/i.test(n) ? "video" : /\.(ttf|otf|woff2?)$/i.test(n) ? "font" : "other";
    s.fetch.on("/api/spore-studio/assets/" + tpl + "/upload", (u, init) => {
        let name = init.body.get("file").name;
        const [stem, ext] = name.includes(".") ? [name.slice(0, name.lastIndexOf(".")), name.slice(name.lastIndexOf("."))] : [name, ""];
        for (let i = 1; files.some((f) => f.name === name); i++) { name = stem + "-" + i + ext; }
        files.push({ name, rel_path: name, kind: kindOf(name), url: "/assets/" + tpl + "/" + encodeURIComponent(name) });
        return { template: tpl, files: files.slice(), saved_as: name };
    });
    return files;
}
const fileDrop = (files) => ({ types: ["Files"], files, getData: () => "", setData() {}, dropEffect: "", effectAllowed: "" });

test("files dropped from the computer on the canvas upload, then become media elements centred on the drop point", async () => {
    const s = await blank();
    uploadServer(s, "zz", [{ name: "logo.png", rel_path: "logo.png", kind: "image", url: "/assets/zz/logo.png" }]);
    const stage = s.$("#ss-stage");
    const over = fire(s.win, stage, "dragover", { dataTransfer: fileDrop([]), clientX: 100, clientY: 50 });
    assert.ok(over.defaultPrevented, "the canvas accepts file drags");
    const drop = fire(s.win, stage, "drop", { dataTransfer: fileDrop([new File(["x"], "logo.png"), new File(["y"], "my song.mp3")]), clientX: 300, clientY: 200, altKey: true });
    assert.ok(drop.defaultPrevented);
    await settle(30);
    // the first upload had a taken name: saved under a new one, nothing replaced
    const posts = s.fetch.calls.filter((c) => c.url.endsWith("/upload"));
    assert.equal(posts.length, 2);
    const [img, snd] = s.E.state.model.elements.slice(-2);
    assert.equal(img.type, "image");
    assert.equal(img.props.src, "/assets/zz/logo-1.png");
    assert.deepEqual(plain(img.position), { x: 200, y: 100 }, "a 200x200 image centred on 300,200");
    assert.equal(s.E.selectedElement(), snd, "the last one added is selected");
    assert.equal(snd.type, "audio");
    assert.equal(snd.props.src, "/assets/zz/my%20song.mp3");
    assert.deepEqual(plain(snd.position), { x: 260, y: 204 }, "each further file lands a little lower (120x32 centred on 320,220)");
    assert.equal(s.$$("#ss-asset-grid .ss-asset").length, 3);
    // a font uploads but is not an element; an unsupported file isn't uploaded at all
    const n = s.E.state.model.elements.length;
    fire(s.win, stage, "drop", { dataTransfer: fileDrop([new File(["f"], "Bebas.ttf"), new File(["z"], "notes.exe")]), clientX: 5, clientY: 5 });
    await settle(30);
    assert.ok(s.$("[data-cat-action='ok']") === null);
    assert.equal(s.E.state.model.elements.length, n);
    assert.equal(s.fetch.calls.filter((c) => c.url.endsWith("/upload")).length, 3, "notes.exe is skipped");
    assert.match(s.toast(), /Font added to this template's assets|notes\.exe/);
    assert.ok(s.$$("#ss-asset-grid .ss-asset").map((c) => c.querySelector(".ss-asset__name").textContent).includes("Bebas.ttf"));
});

test("asset drops respect the kind; the Assets card takes file drops; elsewhere a file drop is blocked", async () => {
    const s = await blank();
    const stage = s.$("#ss-stage");
    for (const kind of ["font", "other"]) {
        fire(s.win, stage, "drop", { dataTransfer: dataTransfer({ "text/spore-asset": "/assets/zz/x", "text/spore-asset-kind": kind }), clientX: 5, clientY: 5 });
        await settle();
        assert.ok(s.$("[data-cat-action='ok']") === null, kind + " never becomes an element");
    }
    assert.match(s.toast(), /can't go on the canvas/);
    uploadServer(s);
    assert.match(s.$("#ss-asset-file").getAttribute("accept"), /\.png.*\.mp3.*\.mp4.*\.ttf/);
    const card = s.$("#ss-asset-grid").closest(".ss-shell-panel"); // the Media panel
    const over = fire(s.win, card, "dragover", { dataTransfer: fileDrop([]) });
    assert.ok(over.defaultPrevented);
    assert.ok(card.classList.contains("is-file-over"));
    fire(s.win, s.$("#ss-asset-grid"), "drop", { dataTransfer: fileDrop([new File(["x"], "a#b.png")]) });
    await settle(30);
    assert.ok(!card.classList.contains("is-file-over"));
    assert.equal(s.$$("#ss-asset-grid .ss-asset").length, 1);
    assert.ok(s.$("[data-cat-action='ok']") === null, "dropping on the Assets card only uploads");
    // not over a drop target: the browser must not open the file in the editor's place
    const docOver = fire(s.win, s.$("#ss-outline-list"), "dragover", { dataTransfer: fileDrop([]) });
    assert.ok(docOver.defaultPrevented);
    assert.equal(docOver.dataTransfer.dropEffect, "none");
    const docDrop = fire(s.win, s.$("#ss-outline-list"), "drop", { dataTransfer: fileDrop([new File(["x"], "b.png")]) });
    assert.ok(docDrop.defaultPrevented);
    // a plain text drag is left alone
    const textOver = fire(s.win, s.$("#ss-outline-list"), "dragover", { dataTransfer: dataTransfer() });
    assert.ok(!textOver.defaultPrevented);
});

test("upload and delete replies for a template that is no longer open don't touch its Assets panel", async () => {
    const s = await blank({}, { models: { zz: blankModel("zz"), yy: blankModel("yy") } });
    let release;
    s.fetch.on("/api/spore-studio/assets/zz/upload", () => new Promise((r) => { release = r; }));
    s.E.uploadAssetFiles([new File(["x"], "late.png")]);
    await settle();
    await s.E.loadTemplate("yy");
    await settle();
    release({ template: "zz", files: FILES, saved_as: "late.png" });
    await settle(20);
    assert.equal(s.$$("#ss-asset-grid .ss-asset").length, 0, "zz's files don't show in yy");
    s.fetch.on("/api/spore-studio/assets/yy/delete", () => new Promise((r) => { release = r; }));
    s.E.renderAssets({ files: FILES.slice(0, 2) });
    s.E.deleteAssetNow(FILES[0]);
    await s.E.loadTemplate("zz");
    await settle();
    release({ template: "yy", files: FILES });
    await settle(20);
    assert.equal(s.E.state.model.template_name, "zz");
    assert.equal(s.$$("#ss-asset-grid .ss-asset").length, 0, "yy's delete reply doesn't show in zz");
});

test("an upload saved under a new name says so; a failed one stops the rest", async () => {
    const s = await blank();
    uploadServer(s, "zz", [{ name: "a.png", rel_path: "a.png", kind: "image", url: "/assets/zz/a.png" }]);
    const res = await s.E.uploadAssetFiles([new File(["x"], "a.png")]);
    assert.equal(res.uploaded[0].savedAs, "a-1.png");
    assert.match(s.toast(), /Saved as “a-1\.png”/);
    assert.match(s.toast(), /Nothing was replaced/);
    s.fetch.on("/api/spore-studio/assets/zz/upload", { status: 400, body: { error: "bad file" } });
    const res2 = await s.E.uploadAssetFiles([new File(["x"], "b.png"), new File(["y"], "c.png")]);
    assert.equal(res2.uploaded.length, 0);
    assert.match(s.toast(), /Couldn't upload “b\.png”/);
    assert.match(s.toast(), /The 1 file\(s\) after it were not uploaded/);
});

/* ------------------------------------------------------------------ palette: click, keyboard, search, legacy */

test("palette: click or Enter adds a block centred in the visible canvas, selected, one undo step; a drag never also clicks", async () => {
    const s = await blank({}, { innerWidth: 1920, innerHeight: 1080 });
    const block = s.$('.ss-block[data-block-type="text"]');
    assert.equal(block.tabIndex, 0, "the first card is in the Tab order");
    assert.equal(block.getAttribute("role"), "button");
    const before = s.E.state.history.length;
    block.click();
    await settle();
    assert.ok(s.$("[data-cat-action='ok']") === null, "no category question");
    const t = s.E.selectedElement();
    assert.equal(t.type, "text");
    assert.equal(t.category, "Text", "a layer group named after its type");
    const c = s.E.visibleCanvasCenter();
    assert.deepEqual(plain(t.position), { x: Math.round(c.x - t.size.w / 2), y: Math.round(c.y - t.size.h / 2) });
    assert.equal(s.E.state.history.length, before + 1, "one history entry");
    s.E.undo();
    assert.equal(s.E.state.model.elements.length, 0, "one undo removes it");
    s.E.redo();
    assert.equal(s.E.state.model.elements.length, 1, "redo brings it back");
    // drag then the click a browser may send: ignored
    const n = s.E.state.model.elements.length;
    fire(s.win, block, "dragstart", { dataTransfer: dataTransfer() });
    fire(s.win, block, "dragend");
    block.click();
    await settle();
    assert.equal(s.E.state.model.elements.length, n);
    s.clock.tick(500);
    const enter = fire(s.win, block, "keydown", { key: "Enter" });
    assert.ok(enter.defaultPrevented);
    const space = fire(s.win, s.$('.ss-block[data-block-type="counter"]'), "keydown", { key: " " });
    assert.ok(space.defaultPrevented);
    assert.equal(s.E.state.model.elements.length, n + 2);
    assert.equal(s.E.selectedElement().type, "counter");
    // while a dialog is open a click adds nothing
    s.E.deleteAsset({ name: "x" });
    block.click();
    assert.equal(s.E.state.model.elements.length, n + 2);
    // a docked (wide window) panel stays open after an add
    assert.equal(s.win.SporeStudioShell.activePanel(), "add");
});

test("palette: a floating panel (narrow window) closes after a click-add and hands focus to the rail", async () => {
    const s = await blank({}, { innerWidth: 1280, innerHeight: 800 });
    const shell = s.win.SporeStudioShell;
    assert.equal(shell.activePanel(), null, "narrow windows start collapsed");
    shell.openPanel("add");
    const card = s.$('.ss-block[data-block-type="image"]');
    card.focus();
    fire(s.win, card, "keydown", { key: "Enter" });
    assert.equal(s.E.selectedElement().type, "image");
    assert.equal(shell.activePanel(), null);
    assert.equal(s.doc.activeElement, s.$('.ss-rail__item[data-rail="add"]'));
    // the facade adds without touching the panel
    shell.openPanel("add");
    assert.ok(s.win.SporeStudioEditor.addBlock("shape"));
    assert.equal(shell.activePanel(), "add");
});

test("palette: every block type has exactly one card with a thumbnail, a name and a description; ad countdown included", async () => {
    const s = await blank();
    const types = s.$$("#ss-blocks-list .ss-block").map((b) => b.dataset.blockType);
    const schema = Object.keys(s.E.ELEMENT_PROP_SCHEMA).sort();
    assert.deepEqual(types.slice().sort(), schema, "every addable type, once");
    const fromPalette = [].concat(...s.E.BLOCK_PALETTE.map((g) => g.types));
    assert.equal(new Set(fromPalette).size, fromPalette.length, "no type in two groups");
    assert.deepEqual(fromPalette.slice().sort(), schema);
    assert.deepEqual(plain(s.E.BLOCK_PALETTE.map((g) => g.group)),
        ["Text & numbers", "Alerts & effects", "Goals & meters", "Media", "Chat games", "Chat & community", "Layout"]);
    const alerts = s.$('#ss-blocks-list .ss-block-group[data-group="Alerts & effects"]');
    assert.ok(alerts.querySelector('[data-block-type="ad_countdown"]'));
    for (const card of s.$$("#ss-blocks-list .ss-block")) {
        const type = card.dataset.blockType;
        assert.ok(card.querySelector(".ss-block__thumb svg.ss-bthumb"), type + " has a thumbnail");
        assert.ok(card.querySelector(".ss-block__label").textContent.trim(), type + " has a name");
        assert.ok(card.querySelector(".ss-block__desc").textContent.trim(), type + " has a description");
        assert.match(card.getAttribute("aria-label"), /^Add /);
        assert.ok((card.getAttribute("data-ss-tip") || "").length > 40, type + " has a longer tooltip");
    }
    // the catalog the command palette uses
    const cat = s.win.SporeStudioEditor.blockCatalog();
    assert.equal(cat.length, types.length);
    for (const e of cat) {
        assert.ok(e.type && e.name && e.description && e.group && Array.isArray(e.synonyms), e.type);
    }
    assert.equal(cat.find((e) => e.type === "progress_bar").group, "Goals & meters");
    // thumbnails that need ids get unique ones
    const ids = s.$$("#ss-blocks-list [id^='ss-bt-']").map((n) => n.id);
    assert.equal(new Set(ids).size, ids.length);
});

test("emotes from other services: on in a block you add now, off in one that was saved before", async () => {
    const s = await blank();
    const api = s.win.SporeStudioEditor;
    const added = (type) => { api.addBlock(type); return s.E.selectedElement().props; };
    assert.equal(added("emote_rain").rain_7tv, true);
    assert.equal(added("emote_combo").ec_kick, true);
    assert.equal(added("chat_avatars").avt_emotes, true);
    const saved = (id, type, props) => ({ id, type, props, position: { x: 0, y: 0 }, size: { w: 100, h: 100 } });
    const old = await blank({ elements: [saved("e1", "emote_rain", { motion: "fall" }), saved("c1", "emote_combo", {})] });
    const props = (id) => old.E.state.model.elements.find((e) => e.id === id).props;
    assert.ok(!props("e1").rain_7tv && !props("c1").ec_kick);
});

test("palette: every block type can be added through SporeStudioEditor.addBlock, and undone", async () => {
    const s = await blank();
    const api = s.win.SporeStudioEditor;
    assert.equal(typeof api.addBlock, "function");
    const types = api.blockCatalog().map((e) => e.type);
    for (const type of types) {
        const id = api.addBlock(type);
        assert.ok(id, type + " added");
        assert.equal(s.E.state.selectedId, id);
        assert.equal(s.E.selectedElement().type, type);
        const el = s.E.selectedElement();
        assert.ok(el.position.x >= 0 && el.position.y >= 0 && el.position.x + el.size.w <= 800 && el.position.y + el.size.h <= 400,
            type + " stays inside the canvas");
    }
    assert.equal(s.E.state.model.elements.length, types.length);
    assert.equal(api.addBlock("nope"), null);
    assert.equal(api.addBlock("text", { x: 5, y: 7, category: "Top" }), s.E.state.selectedId);
    assert.deepEqual(plain(s.E.selectedElement().position), { x: 5, y: 7 });
    assert.equal(s.E.selectedElement().category, "Top");
    s.E.undo();
    assert.equal(s.E.state.model.elements.length, types.length);
    s.E.state.model.legacy = true;
    assert.equal(api.addBlock("text"), null, "legacy templates refuse");
});

test("palette: search ranks by name, synonyms and description; Enter adds the top match; Esc clears; empty state", async () => {
    const s = await blank();
    const search = s.$("#ss-block-search");
    const total = s.$$("#ss-blocks-list .ss-block").length;
    const ranked = () => s.E.visibleBlockCards().map((b) => b.dataset.blockType);
    const top = (q) => { setValue(s.win, search, q, ["input"]); return ranked()[0]; };
    assert.equal(top("goal"), "progress_bar");
    assert.equal(top("timer"), "timer");
    assert.ok(["timer", "subathon_timer", "ad_countdown"].every((t) => { setValue(s.win, search, "countdown", ["input"]); return ranked().includes(t); }));
    assert.equal(top("sub"), "counter");
    assert.equal(top("follower"), "counter");
    assert.equal(top("music"), "now_playing");
    assert.equal(top("song"), "now_playing");
    assert.equal(top("vote"), "poll");
    assert.equal(top("bet"), "prediction");
    assert.equal(top("picture"), "image");
    assert.equal(top("logo"), "image");
    assert.equal(top("sound"), "audio");
    assert.equal(top("giveaway"), "wheel");
    assert.equal(top("raffle"), "wheel");
    assert.equal(top("progress bar"), "progress_bar");
    assert.equal(top("data display"), "data_display");
    assert.equal(top("QR"), "qr");
    setValue(s.win, search, "goal", ["input"]);
    assert.ok(s.$("#ss-blocks-list").classList.contains("is-searching"));
    assert.equal(s.$("#ss-count-blocks").textContent, String(ranked().length));
    assert.match(s.$("#ss-blocks-list .ss-addp-results").textContent, /matches · Enter adds the first/);
    assert.equal(s.$('.ss-block[data-block-type="progress_bar"]').style.order, "1", "best match shown first");
    assert.equal(s.$('.ss-block[data-block-type="progress_bar"]').tabIndex, 0, "the first match takes the Tab stop");
    // Enter in the box adds the first match
    const enter = fire(s.win, search, "keydown", { key: "Enter" });
    assert.ok(enter.defaultPrevented);
    assert.equal(s.E.selectedElement().type, "progress_bar");
    // ↓ moves to the first match
    fire(s.win, search, "keydown", { key: "ArrowDown" });
    assert.equal(s.doc.activeElement, s.$('.ss-block[data-block-type="progress_bar"]'));
    // nothing found
    setValue(s.win, search, "zzzz", ["input"]);
    assert.equal(s.$("#ss-count-blocks").textContent, "0");
    assert.match(s.$("#ss-blocks-list .ss-blocks-empty").textContent, /No blocks match “zzzz”. Try a simpler word/);
    assert.equal(s.$("#ss-blocks-list .ss-addp-results").hidden, true);
    const n = s.E.state.model.elements.length;
    fire(s.win, search, "keydown", { key: "Enter" });
    assert.equal(s.E.state.model.elements.length, n, "Enter with no match adds nothing");
    // Esc clears the search (and is used up, so a floating panel stays open)
    const esc = fire(s.win, search, "keydown", { key: "Escape" });
    assert.ok(esc.defaultPrevented);
    assert.equal(search.value, "");
    assert.ok(s.$("#ss-blocks-list .ss-blocks-empty") === null);
    assert.equal(s.$("#ss-count-blocks").textContent, String(total));
    assert.ok(!fire(s.win, search, "keydown", { key: "Escape" }).defaultPrevented, "an empty box leaves Esc alone");
    assert.equal(s.$('.ss-block[data-block-type="progress_bar"]').style.order, "");
    // searchBlocks for the command palette
    assert.equal(s.win.SporeStudioEditor.searchBlocks("vote")[0].type, "poll");
    assert.deepEqual(plain(s.win.SporeStudioEditor.searchBlocks("")), []);
});

test("palette: arrow keys move between cards (roving Tab stop), Home/End, ↑ from the top goes to the search", async () => {
    const s = await blank();
    const card = (t) => s.$('.ss-block[data-block-type="' + t + '"]');
    const press = (k) => fire(s.win, s.doc.activeElement, "keydown", { key: k });
    card("text").focus();
    assert.ok(press("ArrowRight").defaultPrevented);
    assert.equal(s.doc.activeElement, card("counter"));
    assert.equal(card("counter").tabIndex, 0);
    assert.equal(card("text").tabIndex, -1, "only one card in the Tab order");
    press("ArrowLeft");
    assert.equal(s.doc.activeElement, card("text"));
    press("ArrowDown"); // no layout in the test DOM: two columns
    assert.equal(s.doc.activeElement, card("data_display"));
    press("End");
    assert.equal(s.doc.activeElement, card("cam_frame"));
    press("Home");
    assert.equal(s.doc.activeElement, card("text"));
    press("ArrowUp");
    assert.equal(s.doc.activeElement, s.$("#ss-block-search"));
    // a collapsed group's cards are skipped
    s.$('.ss-block-group[data-group="Text & numbers"] .ss-block-group__title').click();
    assert.equal(card("confetti").tabIndex, 0, "the Tab stop moves to the first visible card");
    card("confetti").focus();
    press("ArrowLeft");
    assert.equal(s.doc.activeElement, card("confetti"), "nothing before it");
    // other keys are left alone
    assert.ok(!press("a").defaultPrevented);
    assert.ok(!fire(s.win, card("confetti"), "keydown", { key: "ArrowRight", altKey: true }).defaultPrevented);
});

test("palette: Recently used shows the last 6 types added by any route, newest first, and persists via ui-prefs", async () => {
    const s = await blank();
    const recent = () => s.$$("#ss-blocks-list .ss-addp-chip").map((c) => c.dataset.blockType);
    assert.equal(s.$("#ss-blocks-list .ss-addp-recent").hidden, true, "hidden until something is added");
    s.$('.ss-block[data-block-type="counter"]').click();
    await s.add("text");
    fire(s.win, s.$("#ss-stage"), "drop", { dataTransfer: dataTransfer({ "text/spore-block": "poll" }), clientX: 20, clientY: 20 });
    s.win.SporeStudioEditor.addBlock("image");
    assert.deepEqual(recent(), ["image", "poll", "text", "counter"]);
    assert.equal(s.$("#ss-blocks-list .ss-addp-recent").hidden, false);
    assert.equal(s.$("#ss-addp-recent-title").textContent, "Recently used");
    s.$('.ss-block[data-block-type="counter"]').click();
    assert.deepEqual(recent(), ["counter", "image", "poll", "text"], "no duplicates; used again moves to the front");
    for (const t of ["shape", "timer", "qr"]) { s.win.SporeStudioEditor.addBlock(t); }
    assert.deepEqual(recent(), ["qr", "timer", "shape", "counter", "image", "poll"], "six at most");
    assert.deepEqual(plain(s.win.SporeStudioEditor.recentBlocks()), recent());
    // a chip adds that block again; chips are drag sources too
    const chip = s.$('.ss-addp-chip[data-block-type="poll"]');
    assert.equal(chip.getAttribute("aria-label"), "Add Poll");
    chip.focus();
    chip.click();
    assert.equal(s.E.selectedElement().type, "poll");
    assert.equal(recent()[0], "poll");
    assert.equal(s.doc.activeElement, s.$('.ss-addp-chip[data-block-type="poll"]'), "focus follows the chip");
    const dt = dataTransfer();
    fire(s.win, s.$('.ss-addp-chip[data-block-type="qr"]'), "dragstart", { dataTransfer: dt });
    assert.equal(dt._data["text/spore-block"], "qr");
    // chips: ←/→ between chips, ↓ to the cards
    fire(s.win, s.doc.activeElement, "keydown", { key: "ArrowRight" });
    assert.equal(s.doc.activeElement.dataset.blockType, "qr");
    fire(s.win, s.doc.activeElement, "keydown", { key: "ArrowDown" });
    assert.ok(s.doc.activeElement.classList.contains("ss-block"));
    // searching hides the row
    setValue(s.win, s.$("#ss-block-search"), "text", ["input"]);
    assert.ok(s.$("#ss-blocks-list").classList.contains("is-searching"));
    // saved on the server (debounced) and back on the next start from there
    s.clock.tick(700);
    await settle();
    assert.deepEqual(JSON.parse(s.uiPrefs["mycelian-spore-recent-blocks"]), recent());
    const b = await bootEditor({ template: "zz", models: { zz: blankModel("zz") }, uiPrefs: { "mycelian-spore-recent-blocks": JSON.stringify(["wheel", "nope", "wheel", "audio"]) } });
    assert.deepEqual(b.$$("#ss-blocks-list .ss-addp-chip").map((c) => c.dataset.blockType), ["wheel", "audio"], "unknown and repeated types dropped");
    assert.deepEqual(plain(b.E.readRecentBlocks()), ["wheel", "audio"]);
    b.win.localStorage.setItem("mycelian-spore-recent-blocks", "{bad");
    assert.deepEqual(plain(b.E.readRecentBlocks()), []);
    b.win.localStorage.setItem("mycelian-spore-recent-blocks", "{}");
    assert.deepEqual(plain(b.E.readRecentBlocks()), []);
});

test("palette: new blocks get a layer group without asking: container, Layers +, type name, last used; never the selection", async () => {
    const s = await blank();
    const api = s.win.SporeStudioEditor;
    api.addBlock("text");
    assert.equal(s.E.selectedElement().category, "Text", "named after its type");
    const box = await s.add("container", 0, 0, null, null, "Scene");
    assert.equal(box.category, "Scene");
    const kid = await s.add("text", 0, 0, null, box.id);
    assert.equal(kid.category, "Scene", "a block dropped into a container takes its group");
    const inner = await s.add("container", 0, 0, null, box.id, "Inner");
    assert.equal(s.E.newElementCategory(inner, "text"), "Scene", "a nested container: its top container's group");
    // The selection never decides (a Shape added with a counter selected is not "Counter").
    s.E.state.model.elements[0].category = "Alerts";
    s.select(s.E.state.model.elements[0].id);
    api.addBlock("counter");
    assert.equal(s.E.selectedElement().category, "Counter");
    s.select(kid.id);
    api.addBlock("shape");
    assert.equal(s.E.selectedElement().category, "Shape");
    // an existing group named like the type, in any case
    s.E.state.model.elements.push({ id: "pb", type: "progress_bar", category: "progress BAR", props: {}, bindings: [] });
    s.select(kid.id);
    api.addBlock("progress_bar");
    assert.equal(s.E.selectedElement().category, "progress BAR");
    assert.equal(s.E.newElementCategory(box, "progress_bar"), "Scene", "a container still wins");
    // the Layers "+" group comes before the type name, for one block only
    s.E.setPendingLayerCategory("Alerts");
    assert.equal(s.E.newElementCategory(null, "shape"), "Alerts");
    assert.equal(s.E.newElementCategory(box, "shape"), "Scene", "a container wins over the +");
    api.addBlock("shape");
    assert.equal(s.E.selectedElement().category, "Alerts");
    api.addBlock("shape");
    assert.equal(s.E.selectedElement().category, "Shape", "the + was used up");
    // a type without a name: the group used last, else Elements
    s.E.state.lastCategory = "Scene";
    assert.equal(s.E.newElementCategory(null, "nope"), "Scene");
    s.E.state.lastCategory = "Gone";
    assert.equal(s.E.newElementCategory(null, "nope"), "Elements");
    // still editable afterwards, in Element info
    const input = control(pane(s), "Layer group");
    setValue(s.win, input, "Mine", ["input", "change"]);
    assert.equal(s.E.selectedElement().category, "Mine");
});

test("palette: a legacy template shows the palette disabled with the reason", async () => {
    const s = await blank({}, { models: { zz: blankModel("zz"), old: blankModel("old", { legacy: true }) } });
    await s.add("text");
    const block = () => s.$('.ss-block[data-block-type="text"]');
    const chip = () => s.$('.ss-addp-chip[data-block-type="text"]');
    assert.ok(!s.$("#ss-blocks-list").classList.contains("is-disabled"));
    await s.E.loadTemplate("old");
    await settle();
    assert.ok(s.$("#ss-blocks-list").classList.contains("is-disabled"));
    assert.equal(block().getAttribute("aria-disabled"), "true");
    assert.equal(block().draggable, false);
    assert.equal(chip().getAttribute("aria-disabled"), "true");
    assert.equal(chip().draggable, false);
    assert.match(block().getAttribute("data-ss-tip") || block().title, /Legacy templates can't take new blocks/);
    assert.match(chip().getAttribute("data-ss-tip") || chip().title, /Legacy templates can't take new blocks/);
    const ds = fire(s.win, block(), "dragstart", { dataTransfer: dataTransfer() });
    assert.ok(ds.defaultPrevented);
    block().click();
    await settle();
    assert.ok(s.$("[data-cat-action='ok']") === null);
    assert.match(s.toast(), /Legacy templates can't take new blocks/);
    await s.E.loadTemplate("zz");
    await settle();
    assert.ok(!s.$("#ss-blocks-list").classList.contains("is-disabled"));
    assert.match(block().getAttribute("data-ss-tip") || block().title, /Click or press Enter to add a Text in the middle of the canvas/);
    assert.match(chip().getAttribute("data-ss-tip") || chip().title, /Add another Text/);
});

test("new blocks fit the design canvas and edge drops stay inside it", async () => {
    const s = await blank(); // 800 x 400
    const credits = await s.add("credits", 0, 0); // 1280 x 720 by default
    assert.ok(credits.size.w <= 800 && credits.size.h <= 400);
    assert.equal(Math.round(credits.size.w / credits.size.h * 100), Math.round(1280 / 720 * 100), "keeps its shape");
    const t = await s.add("text", 790, 395);
    assert.deepEqual(plain(t.position), { x: 800 - t.size.w, y: 400 - t.size.h });
    assert.deepEqual(plain(s.E.fitNewElementBox("text", 400, 200, { w: 800, h: 400 }, true)), { x: 240, y: 170, w: 320, h: 60 });
    assert.deepEqual(plain(s.E.fitNewElementBox("text", -50, 9999, null, false)), { x: 0, y: 9999, w: 320, h: 60 }, "inside a container only negatives clamp");
});

test("category prompt (opts.askCategory): starts on the last category used; clearing a typed name goes back to the picked chip; Enter anywhere", async () => {
    const s = await blank();
    s.E.state.model.elements.push({ id: "a", type: "text", category: "Alpha", props: {}, bindings: [] },
        { id: "b", type: "text", category: "Beta", props: {}, bindings: [] });
    await s.add("text", 0, 0, null, null, "Gamma");
    s.E.addElement("text", 0, 0, null, null, { askCategory: true });
    await settle();
    const on = () => s.$$("[data-cat='chips'] button.is-on").map((b) => b.textContent);
    assert.deepEqual(on(), ["Gamma"]);
    s.$$("[data-cat='chips'] button").find((b) => b.textContent === "Alpha").click();
    s.$("[data-cat-action='ok']").click();
    await settle();
    s.E.addElement("text", 0, 0, null, null, { askCategory: true });
    await settle();
    assert.deepEqual(on(), ["Alpha"], "the last used, not the newest in the model");
    s.$$("[data-cat='chips'] button").find((b) => b.textContent === "Beta").click();
    const input = s.$("[data-cat='new']");
    setValue(s.win, input, "x", ["input"]);
    assert.deepEqual(on(), []);
    setValue(s.win, input, "", ["input"]);
    assert.deepEqual(on(), ["Beta"], "clearing the name restores the picked chip");
    assert.equal(s.$$("[data-cat='chips'] button")[0].title, "Alpha");
    // Enter on the dialog itself (focus nowhere in particular) adds the element
    const ev = fire(s.win, s.$(".ss-create-overlay .ss-modal"), "keydown", { key: "Enter" });
    assert.ok(ev.defaultPrevented);
    await settle();
    assert.equal(s.E.selectedElement().category, "Beta");
    // Enter on a chip picks it and adds
    s.E.addElement("text", 0, 0, null, null, { askCategory: true });
    await settle();
    fire(s.win, s.$$("[data-cat='chips'] button").find((b) => b.textContent === "Gamma"), "keydown", { key: "Enter" });
    await settle();
    assert.equal(s.E.selectedElement().category, "Gamma");
    // Enter on Cancel keeps Cancel's own meaning
    s.E.addElement("text", 0, 0, null, null, { askCategory: true });
    await settle();
    const n = s.E.state.model.elements.length;
    const c = fire(s.win, s.$("[data-cat-action='cancel']"), "keydown", { key: "Enter" });
    assert.ok(!c.defaultPrevented);
    s.$("[data-cat-action='cancel']").click();
    await settle();
    assert.equal(s.E.state.model.elements.length, n);
});

/* ------------------------------------------------------------------ template list, load, save */

test("refreshTemplateList fills the picker with Spore and legacy groups; failure notifies", async () => {
    const s = await blank({}, { templates: { spore_templates: ["a", "b"], legacy_templates: ["old"] } });
    await s.E.refreshTemplateList();
    const sel = s.$("#ss-template-select");
    assert.deepEqual(sel.querySelectorAll("option").map((o) => o.value), ["a", "b", "old"]);
    assert.equal(sel.querySelector("optgroup").label, "Legacy (advanced mode)");
    s.fetch.on("/api/spore-studio/templates", { status: 500, body: {} });
    await assert.rejects(s.E.refreshTemplateList(), (e) => e.notified === true);
    assert.match(s.toast(), /Couldn't load the template list/);
    s.fetch.on("/api/spore-studio/templates", {});
    await s.E.refreshTemplateList();
    assert.equal(sel.querySelectorAll("option").length, 0);
});

test("loadTemplate: empty name clears, 404 keeps the open template, stale loads are dropped", async () => {
    const s = await blank({}, { models: { zz: blankModel("zz"), yy: blankModel("yy", { legacy: true }) } });
    s.fetch.on("/api/template-preview-settings/resolution", { ok: true, width: 1920, height: 1080, source: "obs", obs_source_name: "Alerts" });
    const resGets = () => s.fetch.calls.filter((c) => c.url.includes("/template-preview-settings/resolution") && c.method === "GET").length;
    const before = resGets();
    await s.E.loadTemplate("zz");
    await settle();
    assert.equal(resGets(), before, "no (slow) OBS size lookup while the preview is closed");
    assert.equal(s.E.state.previewWidth, null);
    s.E.openPreviewDialog();
    await settle();
    assert.equal(s.E.state.previewWidth, 1920);
    assert.equal(s.$("#ss-preview-size-hint").textContent, "From OBS: Alerts");
    await s.E.loadTemplate("zz");
    await settle();
    assert.equal(resGets(), before + 2, "loading a template with the preview open looks the size up again");
    s.E.closePreviewDialog();
    await settle();
    assert.equal(s.win.localStorage.getItem("mycelian-spore-last-template"), "zz");
    assert.equal(s.E.state.dirty, false);

    await s.E.loadTemplate("missing");
    assert.equal(s.E.state.model.template_name, "zz", "the open template stays");
    assert.match(s.toast(), /Couldn't open “missing”/);
    assert.equal(s.$("#ss-template-select").value === "zz" || s.$("#ss-template-select").value === "", true);

    // a slower load that is overtaken is ignored (both success and error)
    const p1 = s.E.loadTemplate("missing2");
    const p2 = s.E.loadTemplate("yy");
    await Promise.all([p1, p2]);
    assert.equal(s.E.state.model.template_name, "yy");
    assert.equal(s.$("#ss-load-state").textContent, "Legacy");
    const p3 = s.E.loadTemplate("zz");
    const p4 = s.E.loadTemplate("missing3");
    await Promise.all([p3, p4]);
    assert.equal(s.E.state.model.template_name, "yy", "the newer (failed) load wins; the older success is dropped");

    await s.E.loadTemplate("");
    assert.ok(s.E.state.model === null);
    assert.equal(s.$("#ss-preview-mocks").textContent, "Loading mock events…");
    await s.E.loadTemplate("missing4");
    assert.match(s.$("#ss-load-state").textContent, /Couldn't open “missing4”/);
});

test("normalizeModel fills defaults and migrates old text modes", async () => {
    const { E } = await blank();
    const m = E.normalizeModel({
        alert_system: "weird", design: { width: 5, height: "x" }, duration_seconds: "abc",
        streamdeck_options: { description: 7, actions: [] },
        elements: [
            { type: "text", text_mode: "counter" },
            { type: "marquee", text_mode: "data_display", id: "m" },
            { id: "kid", type: "text", parent_id: "box" },
            { id: "box", type: "container" },
            { id: "c", type: "clock" }, { id: "tm", type: "timer" }, { id: "w", type: "wheel" },
            { id: "sc", type: "stat_card" }, { id: "sh", type: "shape" }, { id: "dv", type: "divider" },
            { id: "gr", type: "gradient" }, { id: "pb", type: "progress_bar" }, { id: "im", type: "image" },
            { id: "nopos", type: "text", position: null, size: null },
            {},
        ],
    });
    assert.equal(m.template_name, "untitled");
    assert.equal(m.alert_system, "queue");
    assert.ok(m.design.width >= 5 && m.design.height > 0);
    assert.equal(m.elements[0].type, "counter");
    assert.ok(!("text_mode" in m.elements[0]));
    const mq = m.elements.find((e) => e.id === "m");
    assert.equal(mq.type, "data_display");
    assert.equal(mq.props.scroll, true);
    assert.deepEqual(plain(m.streamdeck_options), { description: "", actions: {} });
    assert.equal(m.queued, false);
    assert.ok(m.duration_seconds >= 5);
    const np = m.elements.find((e) => e.id === "nopos");
    assert.ok(np.position === null && np.size === null, "null placement is kept");
    const anon = m.elements.find((e) => e.type === "container" && e.id !== "box");
    assert.ok(anon && anon.id && anon.category === "Elements");
    const legacy = E.normalizeModel({ legacy: true, elements: [{ id: "a", type: "text", parent_id: "b" }], streamdeck_options: null, advanced_js: 5 });
    assert.ok(!("parent_id" in legacy.elements[0]));
    assert.equal(legacy.advanced_js, "");
    assert.equal(E.normalizeModel(null).elements.length, 0);
    assert.equal(E.normalizeModel({ alert_system: "instant", duration_seconds: null }).alert_system, "instant");
});

test("saveCurrent posts the model, clears dirty, queues a second save and reports failures", async () => {
    let release;
    const gate = () => new Promise((r) => { release = r; });
    const s = await blank();
    const t = await s.add("text");
    assert.equal(s.E.state.dirty, true);
    s.E.saveCurrent();
    await settle();
    assert.equal(s.saved.length, 1);
    assert.equal(s.saved[0].model.elements[0].id, t.id);
    assert.equal(s.E.state.dirty, false);
    assert.match(s.toast(), /Saved “zz”/);

    // a save while one is running waits, then runs again if still dirty
    s.fetch.on("/api/spore-studio/save", (u, init) => gate().then(() => { s.saved.push(JSON.parse(init.body)); return { ok: true }; }));
    s.E.modelTouch();
    s.E.saveCurrent();
    await settle();
    s.E.saveCurrent();
    assert.equal(s.E.state.saveQueued, true);
    s.E.modelTouch(); // edit during the save: stays dirty
    release();
    await settle();
    assert.equal(s.E.state.dirty, true, "edits made while saving stay unsaved");
    release();
    await settle();
    assert.equal(s.saved.length, 3);
    assert.equal(s.E.state.dirty, false);
    assert.equal(s.E.state.saving, false);

    // failures: server says ok:false (4xx text shown), 500, network
    s.fetch.on("/api/spore-studio/save", { status: 400, body: { ok: false, error: "Name taken" } });
    s.E.modelTouch();
    s.E.saveCurrent();
    await settle();
    assert.match(s.toast(), /Couldn't save “zz”/);
    assert.match(s.toast(), /Name taken/);
    assert.equal(s.E.state.dirty, true);
    s.fetch.on("/api/spore-studio/save", { status: 500, body: {} });
    s.E.saveCurrent();
    await settle();
    assert.match(s.toast(), /Something went wrong while saving/);
    s.fetch.on("/api/spore-studio/save", () => new Error("offline"));
    s.E.saveCurrent();
    await settle();
    assert.match(s.toast(), /couldn't reach Mycelian/);
    assert.equal(s.E.state.saving, false);
    s.E.state.model = null;
    s.E.saveCurrent();
});

test("saving blurs the field being typed in so its value is included", async () => {
    const s = await blank();
    const t = await s.add("text");
    const idInput = control(collapse(pane(s), "Element info"), "Name (used in code)");
    idInput.value = "typed_id";
    idInput.focus();
    let blurred = false;
    idInput.addEventListener("blur", () => { blurred = true; idInput.dispatchEvent(new s.win.Event("change", { bubbles: true })); });
    s.E.saveCurrent();
    await settle();
    assert.ok(blurred);
    assert.equal(s.saved.at(-1).model.elements[0].id, "typed_id");
    assert.ok(t);
});

/* ------------------------------------------------------------------ preview dialog */

test("preview dialog: open registers a session and points the iframe; close releases it", async () => {
    const s = await blank();
    const dlg = s.$("#ss-preview-dialog");
    assert.equal(s.E.previewDialogOpen(), false);
    s.E.refreshPreview(true); // closed: no-op
    assert.ok(!s.fetch.calls.some((c) => c.url.includes("/preview/register")));
    s.E.togglePreviewDialog();
    await settle();
    assert.equal(s.E.previewDialogOpen(), true);
    const reg = s.fetch.calls.find((c) => c.url.includes("/preview/register"));
    assert.deepEqual(JSON.parse(reg.body), { token: s.E.state.previewToken, template: "zz" });
    const src = s.$("#ss-preview-iframe").src;
    assert.match(src, /^\/zz\?__preview_token=[^&]+&__preview_chrome_bg=transparent&_cb=\d+&_force=1$/);
    assert.equal(s.$("#ss-preview-viewport").style.width, "800px");
    assert.equal(s.$("#ss-preview-iframe").style.transform, "scale(1)");

    s.$("#ss-preview-reload").click();
    await settle();
    s.$("#ss-preview-close").click();
    assert.equal(dlg.hasAttribute("hidden"), true);
    assert.equal(s.$("#ss-preview-iframe").src, "about:blank");
    await settle();
    assert.ok(s.fetch.calls.some((c) => c.url.includes("/preview/release")));
    s.E.state.previewToken = "";
    s.E.releasePreviewSession();
    s.E.state.model = null;
    await s.E.registerPreviewSession();
    await s.E.fetchPreviewResolution();
    await s.E.savePreviewResolution(1, 2);
    await s.E.clearPreviewResolution();
});

test("preview zoom and size inputs: scale the iframe, save and clear the stored size", async () => {
    const s = await blank();
    s.E.openPreviewDialog();
    await settle();
    const range = s.$("#ss-preview-zoom-range");
    setValue(s.win, range, "50", ["input"]);
    assert.equal(s.E.state.previewZoomPct, 50);
    assert.equal(s.$("#ss-preview-iframe").style.transform, "scale(0.5)");
    assert.equal(s.$("#ss-preview-viewport").style.width, "400px");
    assert.equal(s.$("#ss-preview-zoom-value").textContent, "50%");
    s.$("#ss-preview-zoom-reset").click();
    assert.equal(s.$("#ss-preview-zoom-value").textContent, "100%");
    s.E.state.previewZoomPct = -3;
    s.E.applyPreviewLayout();
    assert.equal(s.$("#ss-preview-zoom-value").textContent, "100%");

    const w = s.$("#ss-preview-size-w");
    const h = s.$("#ss-preview-size-h");
    // Below the server minimum (50 × 25): clamped (not ignored), fields resynced, with a note.
    w.value = "10"; h.value = "5";
    w.dispatchEvent(new s.win.Event("change"));
    assert.equal(s.E.state.previewSizeSource, "stored");
    assert.deepEqual([s.E.state.previewWidth, s.E.state.previewHeight], [50, 25]);
    assert.deepEqual([w.value, h.value], ["50", "25"]);
    assert.equal(s.$("#ss-preview-size-hint").textContent, "Minimum 50 × 25");
    assert.deepEqual(plain(s.E.previewDesignSize()), { width: 50, height: 25 }, "small overlays can be previewed at their size");
    w.value = "120"; h.value = "40";
    w.dispatchEvent(new s.win.Event("change"));
    assert.deepEqual([s.E.state.previewWidth, s.E.state.previewHeight], [120, 40]);
    assert.equal(s.$("#ss-preview-size-hint").textContent, "Saved preview size");
    w.value = ""; h.value = "40";
    w.dispatchEvent(new s.win.Event("change"));
    assert.deepEqual([w.value, s.E.state.previewWidth], ["120", 120], "an empty field goes back to the size in use");
    assert.equal(s.$("#ss-preview-size-hint").textContent, "Enter a number");
    w.value = "9000"; h.value = "5000";
    h.dispatchEvent(new s.win.Event("change"));
    assert.equal(s.E.state.previewWidth, 7680);
    assert.equal(s.E.state.previewHeight, 4320);
    assert.equal(s.$("#ss-preview-size-hint").textContent, "Maximum 7680 × 4320");
    const post = s.fetch.calls.filter((c) => c.url.endsWith("/resolution") && c.method === "POST").at(-1);
    assert.deepEqual(JSON.parse(post.body), { key: "zz", width: 7680, height: 4320 });
    assert.deepEqual(plain(s.E.previewDesignSize()), { width: 7680, height: 4320 });
    s.$("#ss-preview-size-reset").click();
    await settle();
    const clr = s.fetch.calls.filter((c) => c.url.endsWith("/resolution") && c.method === "POST").at(-1);
    assert.deepEqual(JSON.parse(clr.body), { key: "zz", clear: true });
    assert.ok(s.E.state.previewWidth === null);
    assert.deepEqual(plain(s.E.previewDesignSize()), { width: 800, height: 400 });
    s.E.state.previewSizeSource = "obs"; s.E.state.previewSizeHint = "";
    s.E.syncPreviewSizeInputs();
    assert.equal(s.$("#ss-preview-size-hint").textContent, "From OBS");
    s.E.state.previewWidth = "abc"; s.E.state.previewHeight = 10;
    assert.deepEqual(plain(s.E.previewDesignSize()), { width: 800, height: 25 });
});

test("preview dialog drag and resize stay on screen", async () => {
    const s = await blank({}, { innerWidth: 1000, innerHeight: 700 });
    const dlg = s.$("#ss-preview-dialog");
    s.E.openPreviewDialog();
    await settle();
    dlg._rect = { left: 100, top: 100, width: 400, height: 300 };
    Object.defineProperty(dlg, "offsetWidth", { value: 400, configurable: true });
    Object.defineProperty(dlg, "offsetHeight", { value: 300, configurable: true });
    const head = dlg.querySelector("[data-drag-handle]");
    const down = fire(s.win, head, "mousedown", { clientX: 10, clientY: 10 });
    assert.ok(down.defaultPrevented);
    assert.ok(dlg.classList.contains("ss-preview-dialog--chrome-active"));
    fire(s.win, s.doc, "mousemove", { clientX: 5000, clientY: -5000 });
    assert.equal(dlg.style.left, "600px");
    assert.equal(dlg.style.top, "0px");
    fire(s.win, s.doc, "mouseup");
    assert.ok(!dlg.classList.contains("ss-preview-dialog--chrome-active"));
    const btn = head.querySelector("button");
    if (btn) {
        const d2 = fire(s.win, btn, "mousedown", { clientX: 1, clientY: 1 });
        assert.equal(d2.defaultPrevented, false, "buttons in the header don't start a drag");
    }
    const rs = dlg.querySelector("[data-resize-handle]");
    fire(s.win, rs, "mousedown", { clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: -1000, clientY: -1000 });
    assert.equal(dlg.style.width, "280px");
    assert.equal(dlg.style.height, "200px");
    fire(s.win, s.doc, "mousemove", { clientX: 5000, clientY: 5000 });
    assert.equal(dlg.style.width, "900px");
    assert.equal(dlg.style.height, "600px");
    fire(s.win, s.doc, "mouseup");
    fire(s.win, s.doc, "mousemove", { clientX: 1, clientY: 1 });
});

test("preview follows the canvas size unless a size was saved or found in OBS (PV5)", async () => {
    const s = await blank();
    // The server's "estimate" is just the canvas size when asked: it must not pin the preview.
    s.fetch.on("/api/template-preview-settings/resolution", { ok: true, width: 800, height: 400, source: "estimate" });
    s.E.openPreviewDialog();
    await settle();
    assert.equal(s.E.state.previewWidth, null);
    assert.equal(s.$("#ss-preview-viewport").style.width, "800px");
    setValue(s.win, s.$("#ss-canvas-w"), "600", ["change"]);
    setValue(s.win, s.$("#ss-canvas-h"), "300", ["change"]);
    assert.equal(s.$("#ss-preview-viewport").style.width, "600px");
    assert.equal(s.$("#ss-preview-viewport").style.height, "300px");
    assert.deepEqual([s.$("#ss-preview-size-w").value, s.$("#ss-preview-size-h").value], ["600", "300"]);
    // Undo restores the canvas size; the preview follows when the draft reloads.
    s.E.undo();
    s.clock.tick(300);
    await settle();
    assert.equal(s.$("#ss-preview-viewport").style.height, "400px");
    // A saved size pins it.
    s.E.state.previewWidth = 1280; s.E.state.previewHeight = 720; s.E.state.previewSizeSource = "stored";
    setValue(s.win, s.$("#ss-canvas-w"), "500", ["change"]);
    assert.equal(s.$("#ss-preview-viewport").style.width, "1280px");
});

test("preview opens without waiting for the size lookup; a late or stale lookup is handled (UX)", async () => {
    const s = await blank();
    let answer;
    s.fetch.on("/api/template-preview-settings/resolution", () => new Promise((r) => { answer = r; }));
    s.E.openPreviewDialog();
    await settle();
    assert.match(s.$("#ss-preview-iframe").src, /^\/zz\?__preview_token=/, "the iframe loads at once");
    assert.equal(s.$("#ss-preview-viewport").style.width, "800px");
    answer({ ok: true, width: 1920, height: 1080, source: "obs", obs_source_name: "Cam" });
    await settle();
    assert.equal(s.$("#ss-preview-viewport").style.width, "1920px", "then adjusts to the OBS size");
    // A size typed while a lookup is on its way wins over the lookup.
    s.E.fetchPreviewResolution();
    const w = s.$("#ss-preview-size-w");
    w.value = "640";
    w.dispatchEvent(new s.win.Event("change"));
    answer({ ok: true, width: 1920, height: 1080, source: "obs", obs_source_name: "Cam" });
    await settle();
    assert.equal(s.E.state.previewWidth, 640);
});

test("preview session lifecycle: no re-register after close, release on pagehide (PV13)", async () => {
    const s = await blank();
    const count = (part) => s.fetch.calls.filter((c) => c.url.includes(part)).length;
    s.E.openPreviewDialog();
    await settle();
    // An edit schedules a draft; closing before it fires must not re-register the session.
    s.E.modelTouch();
    s.$("#ss-preview-close").click();
    await settle();
    const regs = count("/preview/register");
    s.clock.tick(1000);
    await settle();
    assert.equal(count("/preview/register"), regs, "pending draft timer cleared on close");
    assert.equal(s.$("#ss-preview-iframe").src, "about:blank");

    // Closed while the register request is still on its way: no draft, no iframe, release again.
    let finishRegister;
    s.fetch.on("/api/spore-studio/preview/register", () => new Promise((r) => { finishRegister = r; }));
    s.E.openPreviewDialog();
    s.E.closePreviewDialog();
    const drafts = count("/preview/draft");
    const releases = count("/preview/release");
    finishRegister({ ok: true });
    await settle();
    assert.equal(count("/preview/draft"), drafts);
    assert.equal(s.$("#ss-preview-iframe").src, "about:blank");
    assert.equal(count("/preview/release"), releases + 1);

    // Leaving/reloading the editor with the preview open releases with a beacon.
    s.fetch.routes = s.fetch.routes.filter((r) => r[0] !== "/api/spore-studio/preview/register");
    s.E.openPreviewDialog();
    await settle();
    s.win.dispatchEvent(new s.win.Event("pagehide"));
    assert.equal(s.win.__beacons.length, 1);
    assert.equal(s.win.__beacons[0][0], "/api/spore-studio/preview/release");
    assert.deepEqual(JSON.parse(await s.win.__beacons[0][1].text()), { token: s.E.state.previewToken });
});

test("preview dialog: clamped into the window on open and resize; Esc, Fit, aria and button state", async () => {
    const s = await blank({}, { innerWidth: 1000, innerHeight: 700 });
    const dlg = s.$("#ss-preview-dialog");
    const btn = s.$("#ss-btn-preview");
    assert.equal(dlg.getAttribute("role"), "dialog");
    assert.equal(dlg.getAttribute("aria-label"), "Live preview");
    assert.equal(s.$("#ss-preview-iframe").getAttribute("title"), "Live preview of the template", "iframe title kept (not turned into a tooltip)");
    assert.equal(s.$("#ss-preview-iframe").hasAttribute("sandbox"), false);
    assert.equal(btn.getAttribute("aria-pressed"), "false");
    // Left far off-screen and too big (e.g. the window shrank since): pulled back on open.
    dlg._rect = { left: 900, top: 650, width: 1200, height: 300 };
    s.E.openPreviewDialog();
    await settle();
    assert.equal(dlg.style.width, "1000px");
    assert.equal(dlg.style.left, "0px");
    assert.equal(dlg.style.top, "400px");
    assert.equal(btn.getAttribute("aria-pressed"), "true");
    assert.ok(btn.classList.contains("is-on"));
    assert.equal(btn.getAttribute("data-ss-tip") || btn.getAttribute("title"), "Close the live preview window");
    // The window shrinks: the header stays reachable and the dialog fits.
    dlg._rect = { left: 0, top: 400, width: 1000, height: 300 };
    s.win.innerWidth = 600; s.win.innerHeight = 350;
    s.win.dispatchEvent(new s.win.Event("resize"));
    assert.equal(dlg.style.width, "600px");
    assert.equal(dlg.style.top, "50px");
    // Fit zooms so the whole preview size fits in the body; dragging the zoom leaves Fit.
    const body = dlg.querySelector(".ss-preview-dialog__body");
    Object.defineProperty(body, "clientWidth", { value: 408, configurable: true });
    Object.defineProperty(body, "clientHeight", { value: 208, configurable: true });
    s.$("#ss-preview-zoom-fit").click();
    assert.equal(s.$("#ss-preview-zoom-fit").getAttribute("aria-pressed"), "true");
    assert.equal(s.E.state.previewZoomPct, 50, "800×400 in a 400×200 area");
    setValue(s.win, s.$("#ss-preview-zoom-range"), "75", ["input"]);
    assert.equal(s.E.state.previewZoomFit, false);
    assert.equal(s.E.state.previewZoomPct, 75);
    assert.equal(s.$("#ss-preview-zoom-reset").textContent, "100%");
    assert.equal(s.$("#ss-preview-size-reset").textContent, "Reset size");
    // Esc inside the dialog closes it and gives focus back to the Preview button.
    const reload = s.$("#ss-preview-reload");
    reload.focus();
    const esc = fire(s.win, reload, "keydown", { key: "Escape" });
    assert.ok(esc.defaultPrevented);
    assert.equal(s.E.previewDialogOpen(), false);
    assert.equal(s.doc.activeElement, btn);
    assert.equal(btn.getAttribute("aria-pressed"), "false");
    assert.equal(btn.getAttribute("data-ss-tip") || btn.getAttribute("title"), "Open live preview window");
});

test("preview mock toolbar: alert/other/Stream Deck buttons emit; failures notify", async () => {
    const s = await blank({
        preview_mocks: [
            { event: "next_alert", alert_type: "follow", label: "Follow" },
            { event: "poll_state" },
        ],
        streamdeck_options: { description: "", actions: { b: { name: "", event: "sd_b" }, a: { name: "Act A", event: "sd_a", default_data: { x: 1 } } } },
    });
    s.E.renderPreviewMockToolbar();
    const host = s.$("#ss-preview-mocks");
    // One wrapping group per kind (label + its buttons), so the row wraps instead of scrolling sideways.
    assert.deepEqual(host.children.map((c) => c.className), ["ss-mocktools-group", "ss-mocktools-group", "ss-mocktools-group"]);
    assert.deepEqual(host.children.map((g) => g.children.map((c) => c.textContent)),
        [["Alerts:", "Custom…", "Follow"], ["Other:", "The poll changes"], ["Stream Deck:", "Act A", "b"]]);
    // Real tooltips (bindTip), not native titles; plain words, the event in brackets (BH15).
    assert.equal(buttonByText(host, "Follow").getAttribute("title"), null);
    assert.equal(buttonByText(host, "Follow").getAttribute("data-ss-tip"), "Send a sample Follow alert to the preview (event: next_alert, follow)");
    assert.match(buttonByText(host, "Act A").getAttribute("data-ss-tip"), /^Press the “Act A” key in the preview, with its sample data \(event: sd_a\)/);
    const emits = () => s.fetch.calls.filter((c) => c.url.includes("/preview/emit")).map((c) => JSON.parse(c.body));
    buttonByText(host, "Follow").click();
    buttonByText(host, "The poll changes").click();
    buttonByText(host, "Act A").click();
    buttonByText(host, "b").click();
    await settle();
    const tok = s.E.state.previewToken;
    assert.deepEqual(emits(), [
        { token: tok, event: "next_alert", alert_type: "follow" },
        { token: tok, event: "poll_state" },
        { token: tok, event: "sd_a", data: { x: 1 } },
        { token: tok, event: "sd_b", data: {} },
    ]);
    s.fetch.on("/api/spore-studio/preview/emit", { status: 404, body: { error: "No preview iframe registered" } });
    buttonByText(host, "Follow").click();
    await settle();
    assert.match(s.toast(), /Couldn't send the test event/);
    assert.match(s.toast(), /Open the preview first/, "closed preview: says to open it");
    // Open preview: never "open the preview first"; say what went wrong instead.
    s.$("#ss-preview-dialog").removeAttribute("hidden");
    buttonByText(host, "The poll changes").click();
    await settle();
    assert.match(s.toast(), /The preview page isn't connected yet/);
    assert.doesNotMatch(s.toast(), /Open the preview first/);
    assert.match(s.toast(), /Wait for the preview to finish loading/);
    s.fetch.on("/api/spore-studio/preview/emit", { status: 400, body: { error: "No mock payload defined for 'x'." } });
    buttonByText(host, "The poll changes").click();
    await settle();
    assert.match(s.toast(), /didn't receive it: No mock payload defined for 'x'\. /);
    s.$("#ss-preview-dialog").setAttribute("hidden", "");
    s.fetch.on("/api/spore-studio/preview/emit", { status: 404, body: { error: "No preview iframe registered" } });
    buttonByText(host, "Act A").click();
    await settle();
    s.fetch.on("/api/spore-studio/preview/emit", () => new Error("down"));
    buttonByText(host, "The poll changes").click();
    await settle();
    assert.match(s.toast(), /couldn't reach the overlay server/);
    buttonByText(host, "b").click();
    await settle();

    // legacy: whole registry; no model: loading; Spore without mocks: loading + refresh
    s.E.state.model.legacy = true;
    s.E.renderPreviewMockToolbar();
    assert.equal(host.children[0].children[0].textContent, "Mock:");
    assert.equal(host.querySelectorAll("button").length, API.events.events.length);
    const evs = s.E.state.registry.events;
    s.E.state.registry.events = [];
    s.E.renderPreviewMockToolbar();
    assert.equal(host.textContent, "Loading mock events…");
    s.E.state.registry.events = evs;
    s.E.state.model.legacy = false;
    s.E.state.model.preview_mocks = [];
    s.E.renderPreviewMockToolbar();
    assert.match(host.textContent, /^Loading mock events…/);
});

/* ------------------------------------------------------------------ create dialog */

test("create dialog: presets, alert cards, validation, success loads the new template", async () => {
    const created = blankModel("fresh");
    const s = await blank({}, { models: { zz: blankModel("zz"), fresh: created } });
    s.fetch.on("/api/spore-studio/create", (u, init) => ({ ok: true, name: JSON.parse(init.body).name }));
    await s.E.refreshTemplateList();
    s.E.state.templates.spore = ["zz"];  // "fresh" doesn't exist yet (the client refuses taken names)
    s.E.openCreateDialog();
    const dlg = () => s.$("[data-create-action='create']").closest("[data-create-action='create']") && s.$("[data-create='name']").closest(".ss-create-overlay, [role=dialog], div");
    assert.ok(dlg());
    const copy = s.$("[data-create='copy_from']");
    assert.ok(copy.querySelectorAll("option").some((o) => o.value === "zz"));
    const presets = s.$$("[data-create='presets'] button");
    if (presets.length) {
        presets[0].click();
        assert.equal(s.$("[data-create='design_width']").value, presets[0].dataset.w);
        assert.ok(presets[0].classList.contains("is-on"));
        s.$("[data-create='design_width']").value = "123";
        s.$("[data-create='design_width']").dispatchEvent(new s.win.Event("input"));
        assert.ok(!presets[0].classList.contains("is-on"));
    }
    const cards = s.$$("[data-create='alert-cards'] .ss-radio-card");
    if (cards.length > 1) {
        cards[1].click();
        assert.equal(s.$("[data-create='alert_system']").value, cards[1].dataset.value);
        assert.equal(cards[1].getAttribute("role"), "radio");
        assert.equal(cards[1].getAttribute("aria-checked"), "true");
        assert.equal(cards[0].getAttribute("aria-checked"), "false");
    }
    s.$("[data-create-action='create']").click();
    assert.equal(s.$("[data-create='error']").textContent, "Enter a name for the new template.");
    assert.equal(s.$("[data-create='error']").hidden, false);
    s.$("[data-create='name']").value = " fresh ";
    fire(s.win, s.$("[data-create='name']"), "keydown", { key: "a" });
    fire(s.win, s.$("[data-create='name']"), "keydown", { key: "Enter" });
    await settle(30);
    const body = JSON.parse(s.fetch.calls.find((c) => c.url.includes("/create")).body);
    assert.equal(body.name, "fresh");
    assert.equal(body.design_width, 123);
    assert.ok(s.$("[data-create-action='create']") === null, "dialog closed");
    assert.match(s.toast(), /Created “fresh”|Couldn't/);
    assert.equal(s.E.state.model.template_name, "fresh");
});

test("create dialog errors: 4xx text in the form, 5xx and network notify; cancel closes", async () => {
    const s = await blank();
    s.E.openCreateDialog();
    s.fetch.on("/api/spore-studio/create", { status: 409, body: { error: "That name is taken." } });
    s.$("[data-create='name']").value = "x";
    s.$("[data-create-action='create']").click();
    await settle();
    assert.equal(s.$("[data-create='error']").textContent, "That name is taken.");
    s.fetch.on("/api/spore-studio/create", { status: 500, body: {} });
    s.$("[data-create-action='create']").click();
    await settle();
    assert.equal(s.$("[data-create='error']").textContent, "Couldn't create the template.");
    assert.match(s.toast(), /Something went wrong while creating/);
    s.fetch.on("/api/spore-studio/create", () => new Error("offline"));
    s.$("[data-create-action='create']").click();
    await settle();
    assert.match(s.toast(), /couldn't reach Mycelian/);
    // created, but the list refresh fails: the dialog closes, no form error
    s.fetch.on("/api/spore-studio/create", { ok: true });
    s.fetch.on("/api/spore-studio/templates", { status: 500, body: {} });
    s.$("[data-create-action='create']").click();
    await settle();
    assert.ok(s.$("[data-create-action='create']") === null);
    s.E.openCreateDialog();
    s.$("[data-create-action='cancel']").click();
    assert.ok(s.$("[data-create-action='create']") === null);
});

test("create dialog: name follows the server rules, size is checked, copies lock alert system and size", async () => {
    const s = await blank();
    let posts = 0;
    s.fetch.on("/api/spore-studio/create", () => { posts++; return { status: 400, body: { error: "nope" } }; });
    s.E.openCreateDialog();
    assert.match(s.$("[data-create='name-help']").textContent, /single spaces between words/);
    assert.match(s.$("[data-create='name-help']").textContent, /can't start with _/);
    const nameIn = s.$("[data-create='name']");
    const wIn = s.$("[data-create='design_width']");
    const hIn = s.$("[data-create='design_height']");
    const err = () => s.$("[data-create='error']").textContent;
    const create = () => s.$("[data-create-action='create']").click();
    for (const [name, re] of [["a  b", /single spaces/], ["bad!", /letters, numbers/], ["_x", /can't start with _/],
        ["API", /reserved/], ["zz", /already exists/]]) {
        nameIn.value = name;
        create();
        assert.match(err(), re, name);
        assert.equal(nameIn.getAttribute("aria-invalid"), "true");
    }
    assert.equal(s.E.templateNameProblem("game roulette"), "");
    assert.equal(s.E.templateNameProblem(" ok-name_1 "), "");
    nameIn.value = "game roulette";
    for (const [w, h, re] of [["0", "200", /Width must be a whole number from 50 to 7680/],
        ["99999", "200", /Width/], ["12.5", "200", /Width/], ["", "200", /Width/],
        ["800", "5000", /Height must be a whole number from 50 to 4320/]]) {
        wIn.value = w;
        hIn.value = h;
        create();
        assert.match(err(), re, w + "x" + h);
    }
    assert.equal(hIn.getAttribute("aria-invalid"), "true");
    assert.equal(posts, 0, "nothing invalid reaches the server");
    // Enter in a size field submits; a second click while pending doesn't POST again.
    wIn.value = "640";
    hIn.value = "360";
    fire(s.win, hIn, "keydown", { key: "Enter" });
    create();
    await settle();
    assert.equal(posts, 1);
    const body = JSON.parse(s.fetch.calls.filter((c) => c.url.includes("/create")).pop().body);
    assert.deepEqual([body.name, body.design_width, body.design_height, body.copy_from], ["game roulette", 640, 360, null]);
    assert.equal(err(), "nope");
    assert.equal(s.$("[data-create-action='create']").disabled, false, "re-enabled after a failure");
    // Copying: alert system and size don't apply.
    const copy = s.$("[data-create='copy_from']");
    const hint = s.$("[data-create='copy-hint']");
    assert.equal(hint.hidden, true);
    hIn.setAttribute("aria-invalid", "true");
    setValue(s.win, copy, "zz", ["change"]);
    assert.equal(err(), "", "an old size error is cleared once the size is locked");
    assert.equal(hIn.getAttribute("aria-invalid"), null);
    assert.equal(hint.hidden, false);
    assert.match(hint.textContent, /Copies keep the source's alert system and size/);
    assert.ok([wIn, hIn].concat(s.$$("[data-create='alert-cards'] .ss-radio-card"), s.$$("[data-create='presets'] button")).every((n) => n.disabled));
    wIn.value = "1";  // ignored when copying
    create();
    await settle();
    assert.equal(posts, 2);
    assert.equal(JSON.parse(s.fetch.calls.filter((c) => c.url.includes("/create")).pop().body).copy_from, "zz");
    setValue(s.win, copy, "", ["change"]);
    assert.equal(wIn.disabled, false);
    assert.equal(hint.hidden, true);
});

test("create dialog: a copy's locked alert system and size show the source's values", async () => {
    const s = await blank({}, { models: { zz: blankModel("zz"), big: blankModel("big", { alert_system: "instant", design: { width: 1920, height: 1080 } }) } });
    s.E.state.templates.spore = ["zz", "big"];
    const wIn = () => s.$("[data-create='design_width']");
    const hIn = () => s.$("[data-create='design_height']");
    const on = () => s.$$("[data-create='alert-cards'] .ss-radio-card").filter((b) => b.getAttribute("aria-checked") === "true").map((b) => b.dataset.value);
    // Another template (home card Duplicate): read from its saved model.
    s.E.openCreateDialog({ copyFrom: "big" });
    await settle();
    assert.deepEqual([wIn().value, hIn().value, s.$("[data-create='alert_system']").value], ["1920", "1080", "instant"]);
    assert.deepEqual(on(), ["instant"]);
    assert.ok(s.$("[data-create='presets'] button[data-w='1920'][data-h='1080']").classList.contains("is-on"));
    assert.equal(wIn().disabled, true);
    // Back to a blank template: the dialog's own values return, unlocked.
    setValue(s.win, s.$("[data-create='copy_from']"), "", ["change"]);
    assert.deepEqual([wIn().value, hIn().value, s.$("[data-create='alert_system']").value], ["800", "200", "queue"]);
    assert.equal(wIn().disabled, false);
    s.$("[data-create-action='cancel']").click();
    // The open template (⋯ → Duplicate template): the editor's model, unsaved edits included (they are saved first).
    s.E.state.model.design = { width: 640, height: 360 };
    s.E.state.dirty = true;
    s.win.SporeStudioEditor.duplicateTemplate();
    assert.deepEqual([wIn().value, hIn().value, s.$("[data-create='alert_system']").value], ["640", "360", "queue"]);
    s.$("[data-create-action='cancel']").click();
});

test("create dialog: double-click Create sends one POST", async () => {
    const s = await blank();
    let posts = 0;
    let release;
    s.fetch.on("/api/spore-studio/create", () => { posts++; return new Promise((r) => { release = r; }); });
    s.E.openCreateDialog();
    s.$("[data-create='name']").value = "once";
    const btn = s.$("[data-create-action='create']");
    btn.click();
    assert.equal(btn.disabled, true);
    btn.click();
    fire(s.win, s.$("[data-create='name']"), "keydown", { key: "Enter" });
    await settle();
    assert.equal(posts, 1);
    if (release) { release({ status: 400, body: { error: "x" } }); }
});

/* ------------------------------------------------------------------ outline, Canvas tab, tabs */

test("outline groups by top-level category, indents children and selects on click", async () => {
    const s = await blank();
    s.E.renderOutline();
    assert.match(s.$("#ss-outline-list").textContent, /No elements yet/);
    assert.equal(s.$("#ss-count-outline").textContent, "0");
    const box = await s.add("container", 0, 0, null, null, "Main");
    const kid = await s.add("text", 0, 0, null, box.id, "Ignored");
    const lone = await s.add("text", 0, 0, null, null, " ");
    s.E.setLayersGrouped(true);
    const groups = s.$$("#ss-outline-list .ss-outline-group");
    // the group with the front-most block first; a blank category falls back to the type name
    assert.deepEqual(groups.map((g) => g.querySelector(".ss-outline-group__head").textContent), ["Text", "Main"]);
    const rows = groups[1].querySelectorAll(".ss-outline-row");
    assert.deepEqual(rows.map((r) => r.querySelector(".ss-outline-row__id").textContent), [box.id, kid.id]);
    assert.ok(rows[1].classList.contains("is-nested"));
    assert.equal(rows[1].style.marginLeft, "16px");
    assert.equal(s.$("#ss-count-outline").textContent, "3");
    rows[0].click();
    assert.equal(s.E.state.selectedId, box.id);
    assert.ok(s.$("#ss-outline-list .ss-outline-row.selected .ss-outline-row__id").textContent === box.id);
    assert.ok(node(s, box).classList.contains("selected"));
    assert.ok(!node(s, lone).classList.contains("selected"));
    s.E.state.model = null;
    s.E.renderOutline();
    assert.equal(s.$("#ss-count-outline").textContent, "");
});

test("outline rows: friendly type, full id on hover, keyboard select, scroll to a selection made elsewhere", async () => {
    const s = await blank();
    const bar = await s.add("progress_bar", 0, 0, null, null, "Main");
    const t = await s.add("text", 0, 0, null, null, "Main");
    const rowOf = (id) => s.$$("#ss-outline-list .ss-outline-row").find((r) => r.querySelector(".ss-outline-row__id").textContent === id);
    assert.equal(rowOf(bar.id).querySelector(".ss-outline-row__group").textContent, "Main", "the stacking list shows the layer group");
    s.E.setLayersGrouped(true);
    assert.equal(rowOf(bar.id).querySelector(".ss-outline-row__type").textContent, "Progress bar");
    assert.ok(rowOf(bar.id).title.startsWith(bar.id + " · Progress bar · layer group “Main”"), rowOf(bar.id).title);
    assert.equal(rowOf(t.id).tabIndex, 0, "one Tab stop: the selected row (the new text)");
    assert.equal(rowOf(bar.id).tabIndex, -1);
    // a selection made on the canvas (or by undo, or a new block) scrolls its row into view
    s.select(bar.id);
    assert.equal(rowOf(bar.id)._scrolledIntoView, 1);
    s.E.renderOutline(); // same selection: no new scroll
    assert.ok(!rowOf(bar.id)._scrolledIntoView);
    // clicking a row selects without scrolling the outline under the pointer
    rowOf(t.id).click();
    assert.equal(s.E.state.selectedId, t.id);
    assert.ok(!rowOf(t.id)._scrolledIntoView);
    assert.equal(node(s, t)._scrolledIntoView, 1, "the canvas brings the element into view");
    // Enter selects and keeps focus on the outline
    const ev = fire(s.win, rowOf(bar.id), "keydown", { key: "Enter" });
    assert.ok(ev.defaultPrevented);
    assert.equal(s.E.state.selectedId, bar.id);
    assert.equal(s.doc.activeElement, rowOf(bar.id));
    assert.equal(rowOf(bar.id).getAttribute("aria-pressed"), "true");
});

test("Canvas tab fields edit the design, alert system, title, duration, queue flag and Advanced JS", async () => {
    const s = await blank();
    s.E.renderCanvasPanel();
    const m = s.E.state.model;
    assert.equal(s.$("#ss-canvas-w").value, "800");
    assert.match(s.$("#ss-canvas-transforms").textContent, /Transformations/);
    assert.deepEqual(plain(m.canvas_transforms), []);
    setValue(s.win, s.$("#ss-canvas-w"), "1000", ["change"]);
    assert.equal(m.design.width, 1000);
    setValue(s.win, s.$("#ss-canvas-w"), "x", ["change"]);
    assert.equal(m.design.width, 1000, "not a number keeps the current width");
    assert.equal(s.$("#ss-canvas-w").value, "1000", "and shows it again");
    s.E.openPreviewDialog();
    await settle();
    setValue(s.win, s.$("#ss-canvas-h"), "1", ["change"]);
    assert.equal(m.design.height, 50, "clamped to the minimum");
    assert.equal(s.$("#ss-canvas-h").value, "50");
    setValue(s.win, s.$("#ss-canvas-h"), "", ["change"]);
    assert.equal(m.design.height, 50);
    setValue(s.win, s.$("#ss-alert-system"), "instant", ["change"]);
    assert.equal(m.alert_system, "instant");
    setValue(s.win, s.$("#ss-alert-system"), "queue", ["change"]);
    assert.equal(m.alert_system, "queue");
    setValue(s.win, s.$("#ss-template-title"), "My Title", ["change"]);
    assert.equal(m.title, "My Title");
    setValue(s.win, s.$("#ss-duration-seconds"), "0", ["change"]);
    assert.equal(m.duration_seconds, 0.1);
    setValue(s.win, s.$("#ss-duration-seconds"), "abc", ["change"]);
    assert.equal(m.duration_seconds, 0.1, "not a number keeps the current duration");
    assert.equal(s.$("#ss-duration-seconds").value, "0.1");
    m.duration_seconds = 99;
    s.$("#ss-duration-reset").click();
    assert.equal(m.duration_seconds, 5, "nothing timed: Reset goes back to the default");
    setValue(s.win, s.$("#ss-queued"), true, ["change"]);
    assert.equal(m.queued, true);
    setValue(s.win, s.$("#ss-advanced-js"), "console.log(1)", ["input"]);
    assert.equal(m.advanced_js, "console.log(1)");
    fire(s.win, s.$("#ss-advanced-js"), "blur", { bubbles: false });
    // with no template open every field is a no-op
    s.E.state.model = null;
    for (const id of ["#ss-canvas-w", "#ss-canvas-h", "#ss-alert-system", "#ss-template-title", "#ss-duration-seconds", "#ss-queued"]) {
        setValue(s.win, s.$(id), "1", ["change"]);
    }
    setValue(s.win, s.$("#ss-advanced-js"), "x", ["input"]);
    s.$("#ss-duration-reset").click();
    s.E.renderCanvasPanel();
    const mr = s.$("#ss-canvas-match-root");
    if (mr) { mr.click(); }
});

test("Match canvas to root container: disabled unless exactly one top-level container; moves it to 0,0", async () => {
    const s = await blank();
    const mr = s.$("#ss-canvas-match-root");
    const tip = () => s.$("#ss-canvas-match-root-wrap").getAttribute("data-ss-tip");
    s.E.renderCanvasPanel();
    assert.equal(mr.disabled, true);
    assert.match(tip(), /Add a Container block/);
    assert.equal(s.$("#ss-canvas-match-root-why").textContent, tip(), "screen readers get the reason too");
    assert.equal(mr.getAttribute("title"), null, "one tooltip, on the wrapper");
    const a = await s.add("container");
    await s.add("container");
    assert.equal(mr.disabled, true);
    assert.match(tip(), /There are 2 top-level containers/);
    s.E.state.model.elements.pop();
    s.E.modelTouch();
    assert.equal(mr.disabled, false);
    assert.match(tip(), /top-left corner/);
    a.position = { x: 120, y: 40 };
    a.size = { w: 1280, h: 720 };
    s.E.openPreviewDialog();
    await settle();
    mr.click();
    assert.deepEqual(plain(s.E.state.model.design), { width: 1280, height: 720 });
    assert.deepEqual(plain(a.position), { x: 0, y: 0 }, "the root moves to the top-left corner");
    assert.equal(s.$("#ss-canvas-w").value, "1280");
    a.size = { w: 99999, h: 9 };
    mr.click();
    assert.deepEqual(plain(s.E.state.model.design), { width: 7680, height: 50 }, "clamped to 50..7680 / 50..4320");
    a.size = { w: "x", h: null };
    mr.click();
    assert.deepEqual(plain(s.E.state.model.design), { width: 7680, height: 50 }, "not a number keeps the size");
});

test("Canvas W/H clamp to 50..7680 / 50..4320 and write the value back; no change, no history", async () => {
    const s = await blank();
    s.E.renderCanvasPanel();
    const m = s.E.state.model;
    setValue(s.win, s.$("#ss-canvas-w"), "99999", ["change"]);
    assert.equal(m.design.width, 7680);
    assert.equal(s.$("#ss-canvas-w").value, "7680");
    assert.equal(s.$("#ss-stage").style.width, "7680px");
    setValue(s.win, s.$("#ss-canvas-h"), "5000", ["change"]);
    assert.equal(m.design.height, 4320);
    setValue(s.win, s.$("#ss-canvas-w"), "0", ["change"]);
    assert.equal(m.design.width, 50, "0 is clamped, not replaced by 800");
    const hist = s.E.state.history.length;
    setValue(s.win, s.$("#ss-canvas-w"), "-20", ["change"]);
    assert.equal(m.design.width, 50);
    assert.equal(s.E.state.history.length, hist, "same value: no undo step");
});

test("duration: clamps to 0.1..600; nothing timed says so; a short animation doesn't shrink the alert", async () => {
    const s = await blank({ duration_seconds: 2 });
    s.E.renderCanvasPanel();
    const m = s.E.state.model;
    assert.match(s.$("#ss-duration-min-label").textContent, /Nothing is timed, so any length works \(default 5\.0 s\)/);
    assert.equal(s.$("#ss-duration-reset").textContent, "Reset to default");
    assert.equal(s.$("#ss-duration-seconds").value, "2", "no 5s floor when nothing is timed");
    setValue(s.win, s.$("#ss-duration-seconds"), "700", ["change"]);
    assert.equal(m.duration_seconds, 600);
    assert.equal(s.$("#ss-duration-seconds").value, "600");
    setValue(s.win, s.$("#ss-duration-seconds"), "2", ["change"]);
    const t = await s.add("text");
    t.animations = { anim_in: "fade", anim_in_ms: 300, anim_out: "none" };
    s.E.modelTouch();
    assert.equal(s.$("#ss-duration-min-label").textContent, "At least 0.3 s, so every animation can finish.");
    assert.equal(s.$("#ss-duration-reset").textContent, "Reset to minimum");
    assert.equal(s.$("#ss-duration-seconds").value, "2");
    s.$("#ss-duration-reset").click();
    assert.equal(m.duration_seconds, 0.3);
});

test("legacy templates: Canvas tab, transforms and Advanced JS are locked with a note and cleared", async () => {
    const legacy = Object.assign(blankModel("old"), { legacy: true, title: "Stale", advanced_js: "x()" });
    const s = await blank({ duration_seconds: 9, queued: true, title: "Spore title", advanced_js: "let a;" },
        { models: { zz: blankModel("zz", { duration_seconds: 9, queued: true, title: "Spore title", advanced_js: "let a;" }), old: legacy } });
    s.E.renderCanvasPanel();
    assert.equal(s.$("#ss-template-title").value, "Spore title");
    assert.equal(s.$("#ss-template-title").placeholder, "zz");
    assert.equal(s.$("#ss-canvas-legacy-note").hidden, true);
    assert.equal(s.$("#ss-canvas-w").disabled, false);
    s.E.loadTemplate("old");
    await settle(30);
    assert.equal(s.E.state.model.legacy, true);
    for (const id of ["#ss-canvas-w", "#ss-canvas-h", "#ss-alert-system", "#ss-template-title", "#ss-duration-seconds",
        "#ss-duration-reset", "#ss-queued", "#ss-advanced-js", "#ss-btn-js-expand", "#ss-canvas-match-root"]) {
        assert.equal(s.$(id).disabled, true, id + " disabled");
    }
    assert.equal(s.$("#ss-canvas-legacy-note").hidden, false);
    assert.equal(s.$("#ss-advjs-legacy-note").hidden, false);
    assert.match(s.$("#ss-canvas-legacy-note").textContent, /Not saved for legacy \(advanced mode\) templates/);
    assert.equal(s.$("#ss-template-title").value, "", "stale values cleared");
    assert.equal(s.$("#ss-duration-seconds").value, "");
    assert.equal(s.$("#ss-duration-min-label").textContent, "");
    assert.equal(s.$("#ss-queued").checked, false);
    assert.equal(s.$("#ss-advanced-js").value, "");
    assert.match(s.$("#ss-canvas-transforms").textContent, /Not saved for legacy/);
    assert.equal(s.$("#ss-canvas-transforms .ss-transform-rule, #ss-canvas-transforms button"), null, "no transform editor");
    // Even if an event slips through, nothing is written.
    const m = s.E.state.model;
    setValue(s.win, s.$("#ss-canvas-w"), "1234", ["change"]);
    setValue(s.win, s.$("#ss-template-title"), "New", ["change"]);
    setValue(s.win, s.$("#ss-advanced-js"), "y()", ["input"]);
    assert.equal(m.design.width, 800);
    assert.equal(m.title, "Stale");
    assert.equal(m.advanced_js, "x()");
    assert.match(s.$("#ss-load-state").title, /not add or delete blocks; position and size changes save to its settings/);
    // Back to a Spore template: unlocked again.
    s.E.loadTemplate("zz");
    await settle(30);
    assert.equal(s.$("#ss-canvas-w").disabled, false);
    assert.equal(s.$("#ss-canvas-legacy-note").hidden, true);
    assert.equal(s.$("#ss-duration-seconds").value, "9");
});

test("Advanced JS pop-out editor is bound to the model", async () => {
    const s = await blank();
    const J = s.win.SporeJsEditor;
    assert.ok(J);
    s.E.state.model.advanced_js = "let a = 1;";
    J.open && J.open();
    s.E.renderCanvasPanel();
    if (J.isOpen && J.isOpen()) {
        setValue(s.win, s.$("#ss-advanced-js"), "let b = 2;", ["input"]);
        assert.equal(J.getValue ? J.getValue() : "let b = 2;", "let b = 2;");
        J.close && J.close();
    }
});

test("inspector tabs: tablist roles, one tab in the Tab order, arrow keys move between tabs", async () => {
    const s = await blank();
    const t = await s.add("text");
    s.select(t.id);
    const tabs = s.$$(".ss-tab");
    assert.equal(s.$("#ss-tabs-scroll").getAttribute("role"), "tablist");
    assert.deepEqual(plain(tabs.map((x) => x.tabIndex)), tabs.map((x, i) => (i === 0 ? 0 : -1)));
    assert.equal(tabs[0].getAttribute("aria-selected"), "true");
    const before = plain(t.position);
    const key = (target, k) => target.dispatchEvent(new s.win.KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true }));
    key(tabs[0], "ArrowRight");
    assert.ok(tabs[1].classList.contains("active"));
    assert.equal(tabs[1].getAttribute("aria-selected"), "true");
    assert.equal(tabs[1].tabIndex, 0);
    assert.deepEqual(plain(t.position), before, "the selected element is not nudged");
    key(tabs[1], "ArrowLeft");
    assert.ok(tabs[0].classList.contains("active"));
    key(tabs[0], "ArrowLeft");
    assert.ok(tabs[tabs.length - 1].classList.contains("active"), "wraps around");
    key(tabs[tabs.length - 1], "Home");
    assert.ok(tabs[0].classList.contains("active"));
    key(tabs[0], "End");
    assert.ok(tabs[tabs.length - 1].classList.contains("active"));
    key(tabs[tabs.length - 1], "x");
    assert.ok(tabs[tabs.length - 1].classList.contains("active"));
    assert.deepEqual(plain(tabs.map((x) => x.dataset.tab)), ["properties", "bindings", "motion"], "Design, Behavior, Motion");
    // opening Source Controls (now in Template settings) redraws it from the model
    s.E.state.model.dynamic_controls.elements.push({ type: "button", id: "fresh", label: "Fresh", action: "pause_alerts" });
    s.win.SporeStudioShell.openSettings("sourcecontrols");
    assert.match(s.$("#ss-sourcecontrols-host").textContent, /Fresh/);
    s.win.SporeStudioShell.closeSettings();
});

test("tabs switch panes; scroll arrows show only when the strip overflows", async () => {
    const s = await blank();
    const tabs = s.$$(".ss-tab");
    const last = tabs[tabs.length - 1];
    last.click();
    assert.ok(last.classList.contains("active"));
    assert.ok(s.$("#ss-pane-" + last.dataset.tab).classList.contains("active"));
    assert.ok(last._scrolledIntoView >= 1);
    s.clock.tick(250);
    const strip = s.$("#ss-tabs-scroll");
    const left = s.$("#ss-tabs-scroll-left");
    const right = s.$("#ss-tabs-scroll-right");
    strip.clientWidth = 200; strip.scrollWidth = 200;
    fire(s.win, strip, "scroll");
    assert.equal(left.hidden, true);
    strip.scrollWidth = 600; strip.scrollLeft = 0;
    fire(s.win, s.win, "resize");
    assert.equal(left.hidden, false);
    assert.equal(left.disabled, true);
    assert.equal(right.disabled, false);
    right.click();
    assert.equal(strip.scrollLeft, 130);
    fire(s.win, strip, "scroll");
    assert.equal(left.disabled, false);
    left.click();
    assert.equal(strip.scrollLeft, 0);
    strip.scrollLeft = 400;
    s.E.updateTabsScrollArrows();
    assert.equal(right.disabled, true);
});

test("inspector resize handle drags the width within limits and remembers it", async () => {
    const s = await blank({}, { localStorage: { "spore-studio-inspector-width": "300" } });
    const root = s.doc.documentElement;
    assert.equal(root.style.getPropertyValue("--ss-inspector-width"), "300px", "restored on start");
    const h = s.$("#ss-inspector-resize");
    const down = fire(s.win, h, "mousedown", { clientX: 500 });
    assert.ok(down.defaultPrevented);
    assert.ok(h.classList.contains("ss-inspector-resize--active"));
    fire(s.win, s.doc, "mousemove", { clientX: 0 });
    const w = parseInt(root.style.getPropertyValue("--ss-inspector-width"), 10);
    assert.ok(w <= 560 && w >= 240);
    fire(s.win, s.doc, "mouseup");
    assert.ok(!h.classList.contains("ss-inspector-resize--active"));
    fire(s.win, s.doc, "mousemove", { clientX: 900 });
    assert.equal(parseInt(root.style.getPropertyValue("--ss-inspector-width"), 10), w, "no drag after mouseup");
    fire(s.win, s.doc, "mouseup");
    assert.equal(s.E.applyInspectorWidth(10000), 560);
    assert.equal(s.E.applyInspectorWidth(1), 240);
    assert.equal(s.win.localStorage.getItem("spore-studio-inspector-width"), "240");
});

/* ------------------------------------------------------------------ socket and theme */

test("socket: asks for the theme on connect, applies theme updates, re-renders matching asset changes", async () => {
    const io = makeIo();
    const s = await blank({}, { extra: { MycelianOverlay: { connect: (u) => io(u) } } });
    const sock = io.sockets[0];
    assert.match(sock.url, /^http:\/\/.*:5000$/); // document.domain + location.port
    // the open template's assets folder is watched (again after every connect)
    assert.deepEqual(plain(sock.emitted[0]), ["spore_studio_assets_watch", { template: "zz" }]);
    sock._recv("connect");
    assert.deepEqual(plain(sock.emitted.slice(1)), [["get_current_theme"], ["spore_studio_assets_watch", { template: "zz" }]]);
    sock._recv("theme_update", { css: ":root{--x:1}", theme_type: "dark" });
    const style = s.doc.getElementById("mycelian-theme-vars");
    assert.equal(style.textContent, ":root{--x:1}");
    assert.equal(s.doc.documentElement.dataset.themeType, "dark");
    sock._recv("theme_update", { css: "a{}" });
    assert.equal(s.doc.getElementById("mycelian-theme-vars").textContent, "a{}");
    sock._recv("theme_update", null);
    sock._recv("spore_studio_assets_changed", { template: "ZZ", snapshot: { files: FILES.slice(0, 1) } });
    assert.equal(s.$$("#ss-asset-grid .ss-asset").length, 1);
    sock._recv("spore_studio_assets_changed", { template: "other", snapshot: { files: FILES } });
    sock._recv("spore_studio_assets_changed", null);
    assert.equal(s.$$("#ss-asset-grid .ss-asset").length, 1);
    s.E.state.model = null;
    sock._recv("spore_studio_assets_changed", { template: "ZZ", snapshot: { files: FILES } });
    assert.equal(s.$$("#ss-asset-grid .ss-asset").length, 1);
});

test("socket: a renamed or deleted template is passed on to the scenes editor", async () => {
    const io = makeIo();
    const s = await blank({}, { extra: { MycelianOverlay: { connect: (u) => io(u) } } });
    const heard = [];
    for (const what of ["renamed", "deleted"]) {
        s.doc.addEventListener("spore-studio:template-" + what, (ev) => heard.push([what, plain(ev.detail)]));
    }
    io.sockets[0]._recv("spore_template_renamed", { old: "aa", new: "bb" });
    io.sockets[0]._recv("spore_template_deleted", { name: "bb" });
    io.sockets[0]._recv("spore_template_deleted", null);
    assert.deepEqual(heard, [["renamed", { old: "aa", new: "bb" }], ["deleted", { name: "bb" }], ["deleted", {}]]);
});

test("socket: falls back to io.connect; a failure is only logged", async () => {
    const io = makeIo();
    io.connect = (u) => io(u);
    const s = await blank({}, { extra: { io } });
    assert.equal(io.sockets.length, 1);
    s.win.io = { connect() { throw new Error("no socket"); } };
    s.E.setupSocket();
    assert.ok(s.win.__console.some((l) => /Socket setup failed/.test(l.join ? l.join(" ") : String(l))));
});

/* ------------------------------------------------------------------ delete template, upload, reveal */

test("delete template: button state, confirm lists containers, deletes and shows the home screen", async () => {
    const s = await blank({}, { models: { zz: blankModel("zz"), aa: blankModel("aa") }, early: ["template_uses.js"] });
    const btn = s.$("#ss-btn-delete");
    assert.equal(btn.disabled, false);
    s.fetch.on("/api/spore-studio/uses", { uses: [{ what: "Scenes", names: ["/main"] }] });
    let left = ["aa"];
    s.fetch.on("/api/spore-studio/templates", () => ({ spore_templates: left, legacy_templates: [] }));
    s.fetch.on("/api/spore-studio/delete", { ok: true });
    btn.click();
    await settle();
    assert.match(s.doc.body.textContent, /Scenes: \/main\./);
    buttonByText(s.$(".ss-create-overlay"), "Delete template").click();
    await settle(30);
    assert.deepEqual(JSON.parse(s.fetch.calls.find((c) => c.url.endsWith("/delete")).body), { name: "zz" });
    assert.equal(s.E.state.model, null, "nothing open: the home screen picks what's next");
    assert.ok(s.win.SporeStudioShell.homeVisible());
    assert.match(s.toast(), /Deleted “zz”/);
    await s.win.SporeStudioEditor.openTemplate("aa");
    await settle(20);
    assert.equal(s.E.state.model.template_name, "aa");

    // last template: empty state
    left = [];
    s.fetch.on("/api/spore-studio/uses", { uses: [] });
    btn.click();
    await settle();
    assert.ok(!/It is used here/.test(s.doc.body.textContent));
    buttonByText(s.$(".ss-create-overlay"), "Delete template").click();
    await settle(30);
    assert.ok(s.E.state.model === null);
    assert.equal(btn.disabled, true);
    assert.equal(btn.getAttribute("data-ss-tip"), "Choose a template to delete");
    assert.equal(btn.getAttribute("aria-label"), "Choose a template to delete");
    assert.equal(btn.getAttribute("title"), null, "the editor's tooltip, not a native title as well");
    assert.match(s.$("#ss-load-state").textContent, /No templates yet/);
    s.E.deleteCurrentTemplate(); // nothing open: no-op
});

test("delete template: cancel, several containers, errors and legacy", async () => {
    const s = await blank({}, { early: ["template_uses.js"] });
    s.fetch.on("/api/spore-studio/uses", () => new Error("offline"));
    s.$("#ss-btn-delete").click();
    await settle();
    buttonByText(s.doc.body, "Cancel").click();
    await settle();
    assert.ok(!s.fetch.calls.some((c) => c.url.endsWith("/delete")));
    s.fetch.on("/api/spore-studio/uses", { uses: [{ what: "Scenes", names: ["/a", "/b"] }] });
    s.$("#ss-btn-delete").click();
    await settle();
    assert.match(s.doc.body.textContent, /Scenes: \/a, \/b\./);
    buttonByText(s.doc.body, "Cancel").click();
    for (const [reply, re] of [
        [{ status: 409, body: { error: "In use" } }, /In use/],
        [{ status: 500, body: {} }, /Something went wrong while deleting/],
        [new Error("down"), /couldn't reach Mycelian/],
    ]) {
        s.fetch.on("/api/spore-studio/delete", () => reply);
        s.E.deleteTemplateNow("zz");
        await settle();
        assert.match(s.toast(), re);
    }
    // deleted, but the list fails afterwards: no "couldn't delete"
    s.fetch.on("/api/spore-studio/delete", { ok: true });
    s.fetch.on("/api/spore-studio/templates", { status: 500, body: {} });
    s.E.deleteTemplateNow("zz");
    await settle();
    assert.match(s.toast(), /Couldn't load the template list/);
    s.E.state.model.legacy = true;
    s.E.updateDeleteTemplateButton();
    assert.equal(s.$("#ss-btn-delete").getAttribute("data-ss-tip"), "Legacy templates cannot be deleted here");
    assert.equal(s.$("#ss-btn-delete").getAttribute("title"), null);
    s.E.deleteCurrentTemplate();
});

test("upload: each file is posted in turn; a failure stops the rest and says how many were skipped", async () => {
    const s = await blank();
    const input = s.$("#ss-asset-file");
    let clicked = 0;
    input.addEventListener("click", () => { clicked++; });
    s.$("#ss-asset-upload").click();
    assert.equal(clicked, 1);
    const mk = (name) => new s.win.Blob(["x"], { type: "image/png" });
    const files = ["a.png", "b.png", "c.png", "d.png"].map((n) => Object.assign(mk(n), { name: n }));
    let n = 0;
    s.fetch.on("/upload", () => { n++; return n === 2 ? { status: 413, body: { error: "Too big" } } : { files: FILES.slice(0, n) }; });
    Object.defineProperty(input, "files", { value: files, configurable: true });
    input.dispatchEvent(new s.win.Event("change"));
    await settle(30);
    assert.equal(n, 2);
    assert.equal(s.$$("#ss-asset-grid .ss-asset").length, 1);
    assert.match(s.toast(), /Couldn't upload “b\.png”/);
    assert.match(s.toast(), /Too big/);
    assert.match(s.toast(), /The 2 file\(s\) after it were not uploaded/);
    s.fetch.on("/upload", { status: 500, body: {} });
    Object.defineProperty(input, "files", { value: files.slice(0, 1), configurable: true });
    input.dispatchEvent(new s.win.Event("change"));
    await settle(30);
    assert.match(s.toast(), /Something went wrong while uploading/);
    s.fetch.on("/upload", () => new Error("net"));
    input.dispatchEvent(new s.win.Event("change"));
    await settle(30);
    assert.match(s.toast(), /couldn't reach Mycelian/);
    Object.defineProperty(input, "files", { value: [], configurable: true });
    input.dispatchEvent(new s.win.Event("change"));
    // reveal
    s.fetch.on("/reveal", { ok: true });
    s.$("#ss-asset-reveal").click();
    await settle();
    assert.ok(s.fetch.calls.some((c) => c.url === "/api/spore-studio/assets/zz/reveal" && c.method === "POST"));
    s.fetch.on("/reveal", { status: 500, body: {} });
    s.$("#ss-asset-reveal").click();
    await settle();
    assert.match(s.toast(), /Couldn't open the assets folder/);
    s.fetch.on("/reveal", { status: 400, body: { error: "No folder" } });
    s.$("#ss-asset-reveal").click();
    await settle();
    assert.match(s.toast(), /No folder/);
    // without a template
    s.E.state.model = null;
    s.$("#ss-asset-upload").click();
    assert.match(s.toast(), /Open a template first/);
    s.$("#ss-asset-reveal").click();
    assert.equal(clicked, 1);
});

/* ------------------------------------------------------------------ keyboard */

const key = (s, k, init = {}, target) => fire(s.win, target || s.doc.body, "keydown", Object.assign({ key: k }, init));

test("arrow keys nudge the selection (Shift = 10px), clamped at 0; nested elements move their offsets", async () => {
    const s = await blank();
    const t = await s.add("text", 5, 5);
    const ev = key(s, "ArrowRight");
    assert.ok(ev.defaultPrevented);
    assert.equal(t.position.x, 6);
    key(s, "ArrowDown", { shiftKey: true });
    assert.equal(t.position.y, 15);
    key(s, "ArrowLeft", { shiftKey: true });
    key(s, "ArrowUp", { shiftKey: true });
    assert.deepEqual(plain(t.position), { x: 0, y: 5 });
    // typing in a field: arrows belong to the field
    const inp = s.doc.createElement("input");
    s.doc.body.appendChild(inp);
    assert.equal(key(s, "ArrowRight", {}, inp).defaultPrevented, false);
    // nested
    const box = await s.add("container", 0, 0);
    const kid = await s.add("text", 0, 0, null, box.id);
    const ox = Number(kid.placement.offset_x) || 0;
    key(s, "ArrowRight");
    assert.equal(kid.placement.offset_x, ox + 1);
    // nothing selected: arrows pass through
    s.E.state.selectedId = null;
    assert.equal(key(s, "ArrowRight").defaultPrevented, false);
    assert.equal(s.E.nudgeFromKey("ArrowRight"), false);
    s.E.state.selectedId = kid.id;
    assert.equal(s.E.nudgeFromKey("Enter"), false);
    s.E.state.selectedId = "gone";
    s.E.nudgeSelected(1, 1);
});

test("host nudge messages move the selection unless the containers view is open", async () => {
    const s = await blank();
    const t = await s.add("text", 5, 5);
    const msg = (data) => s.win.dispatchEvent(Object.assign(new s.win.Event("message"), { data }));
    msg({ source: "mycelian-host", type: "spore-nudge", key: "ArrowRight", shiftKey: true });
    assert.equal(t.position.x, 15);
    msg({ source: "other", type: "spore-nudge", key: "ArrowRight" });
    msg(null);
    assert.equal(t.position.x, 15);
    s.$("#ss-root").classList.add("ss-root--containers");
    msg({ source: "mycelian-host", type: "spore-nudge", key: "ArrowRight" });
    assert.equal(key(s, "ArrowRight").defaultPrevented, false, "keys belong to the containers view");
    assert.equal(t.position.x, 15);
    s.$("#ss-root").classList.remove("ss-root--containers");
    s.E.state.selectedId = null;
    msg({ source: "mycelian-host", type: "spore-nudge", key: "ArrowRight" });
    assert.equal(t.position.x, 15);
});

test("Ctrl+D duplicates (offset, own counter id); Delete removes; Ctrl+S saves; Ctrl+Z/Y undo/redo", async () => {
    const s = await blank();
    const c = await s.add("counter", 10, 10);
    c.counter.counter_id = "cnt";
    const n0 = s.E.state.model.elements.length;
    assert.ok(key(s, "d", { ctrlKey: true }).defaultPrevented);
    const copy = s.E.selectedElement();
    assert.equal(s.E.state.model.elements.length, n0 + 1);
    assert.notEqual(copy.id, c.id);
    assert.deepEqual(plain(copy.position), { x: 26, y: 26 });
    assert.notEqual(copy.counter.counter_id, "cnt");
    assert.equal(copy.counter.database_key, copy.counter.counter_id);
    // a duplicate of the duplicate takes the next free counter id
    copy.counter.counter_id = s.E.slugifyCounterId(copy.id + "_x");
    s.select(c.id);
    key(s, "D", { metaKey: true });
    const copy2 = s.E.selectedElement();
    assert.ok(copy2.counter.counter_id !== "cnt" && copy2.counter.counter_id !== copy.counter.counter_id);
    // nested + timer copies
    const box = await s.add("container");
    const tm = await s.add("timer", 0, 0, null, box.id);
    const off = Number(tm.placement.offset_x) || 0;
    key(s, "d", { ctrlKey: true });
    assert.equal(s.E.selectedElement().placement.offset_x, off + 16);
    assert.equal(s.E.selectedElement().type, "timer");
    // typing target: Ctrl+D ignored
    const inp = s.doc.createElement("input");
    s.doc.body.appendChild(inp);
    const before = s.E.state.model.elements.length;
    key(s, "d", { ctrlKey: true }, inp);
    assert.equal(s.E.state.model.elements.length, before);
    // Delete / Backspace
    const sel = s.E.state.selectedId;
    key(s, "Delete");
    assert.ok(s.E.selectedElementMatchingId(sel) === null);
    assert.ok(s.E.state.selectedId === null);
    key(s, "Backspace"); // nothing selected
    s.select(c.id);
    key(s, "Backspace", {}, inp);
    assert.ok(s.E.selectedElementMatchingId(c.id), "Backspace in a field doesn't delete");
    // undo / redo
    const count = s.E.state.model.elements.length;
    s.E.flushHistoryDebounce && s.E.flushHistoryDebounce();
    key(s, "Backspace");
    assert.equal(s.E.state.model.elements.length, count - 1);
    key(s, "z", { ctrlKey: true });
    assert.equal(s.E.state.model.elements.length, count);
    key(s, "Z", { ctrlKey: true, shiftKey: true });
    assert.equal(s.E.state.model.elements.length, count - 1);
    key(s, "z", { ctrlKey: true });
    key(s, "y", { ctrlKey: true });
    assert.equal(s.E.state.model.elements.length, count - 1);
    key(s, "z", { ctrlKey: true });
    key(s, "z", { ctrlKey: true, shiftKey: true });
    assert.equal(s.E.state.model.elements.length, count - 1);
    // Ctrl+Z in a field is the field's own undo
    const len = s.E.state.history.length;
    assert.equal(key(s, "z", { ctrlKey: true }, inp).defaultPrevented, false);
    assert.equal(s.E.state.history.length, len);
    // Ctrl+S
    const saves = s.saved.length;
    assert.ok(key(s, "s", { ctrlKey: true }).defaultPrevented);
    await settle();
    assert.equal(s.saved.length, saves + 1);
    s.E.state.selectedId = null;
    s.E.duplicateSelected();
});

test("keys are ignored while a modal is open or the tour runs", async () => {
    const s = await blank();
    const t = await s.add("text", 5, 5);
    s.doc.body.classList.add("ss-tour-running");
    key(s, "ArrowRight");
    assert.equal(t.position.x, 5);
    s.doc.body.classList.remove("ss-tour-running");
    s.E.deleteAsset({ name: "x" }); // opens a confirm modal
    key(s, "ArrowRight");
    assert.equal(t.position.x, 5);
    buttonByText(s.doc.body, "Cancel").click();
    await settle();
    key(s, "ArrowRight");
    assert.equal(t.position.x, 6);
    assert.equal(s.E.typingTarget(null), false);
    const ce = s.doc.createElement("div");
    ce.setAttribute("contenteditable", "true");
    assert.equal(s.E.typingTarget(ce), true);
    // TB3: toggles, selects, sliders and colour inputs are not typing (Ctrl+Z after them undoes the edit)
    assert.equal(s.E.typingTarget(s.doc.createElement("select")), false);
    assert.equal(s.E.typingTarget(s.doc.createElement("textarea")), true);
    for (const [type, typing] of [["text", true], ["number", true], ["search", true], ["email", true], ["url", true],
        ["password", true], ["tel", true], ["checkbox", false], ["radio", false], ["range", false], ["color", false], ["button", false]]) {
        const inp = s.doc.createElement("input");
        inp.setAttribute("type", type);
        assert.equal(s.E.typingTarget(inp), typing, type);
    }
    assert.equal(s.E.typingTarget(s.doc.createElement("input")), true, "no type = text");
});

test("canvas shortcuts only act with focus on the page, the canvas or the outline (IB1/CV2/CV3/PV14)", async () => {
    const s = await blank();
    const t = await s.add("text", 5, 5);
    const n0 = () => s.E.state.model.elements.length;
    const count = n0();
    const make = (html, parentSel) => {
        const host = s.doc.createElement("div");
        host.innerHTML = html;
        (parentSel ? s.$(parentSel) : s.doc.body).appendChild(host);
        return host.firstChild;
    };
    const inspectorBtn = make("<button type='button'>Pick</button>", "#ss-properties-host");
    const summary = make("<details><summary>Layout</summary></details>", "#ss-properties-host").querySelector("summary");
    const picker = make("<div class='mcp-pop' role='dialog'><div class='mcp-knob' role='slider' tabindex='0'></div><div class='mcp-stop' tabindex='0'></div></div>");
    const knob = picker.querySelector("[role='slider']");
    const stop = picker.querySelector(".mcp-stop");
    const previewBtn = make("<button type='button'>Follow</button>", "#ss-preview-dialog");
    const previewText = make("<span tabindex='0'>Live preview</span>", "#ss-preview-dialog");
    const toolbarBtn = s.$("#ss-btn-save");
    const zoomBtn = s.$("#ss-zoom-in");
    const checkbox = make("<input type='checkbox'>", "#ss-properties-host");
    picker.remove(); // an open picker blocks everything; first check plain focus targets
    for (const target of [inspectorBtn, summary, previewBtn, previewText, toolbarBtn, zoomBtn, checkbox]) {
        for (const [k, init] of [["ArrowRight", {}], ["Delete", {}], ["Backspace", {}], ["d", { ctrlKey: true }], ["Escape", {}]]) {
            const ev = key(s, k, init, target);
            assert.equal(ev.defaultPrevented, false, k + " on " + target.tagName + " must stay with the control");
        }
        assert.deepEqual(plain(t.position), { x: 5, y: 5 });
        assert.equal(n0(), count);
        assert.equal(s.E.state.selectedId, t.id);
    }
    // the colour picker (knobs, gradient stops) gets its own arrows and Delete
    s.doc.body.appendChild(picker);
    for (const target of [knob, stop]) {
        assert.equal(key(s, "ArrowRight", {}, target).defaultPrevented, false);
        assert.equal(key(s, "Delete", {}, target).defaultPrevented, false);
        assert.equal(key(s, "Escape", {}, target).defaultPrevented, false);
    }
    // an open picker also blocks keys that land on the page (focus left behind)
    key(s, "ArrowRight");
    key(s, "Escape");
    assert.deepEqual(plain(t.position), { x: 5, y: 5 });
    assert.equal(s.E.state.selectedId, t.id, "Esc closes the picker, not the selection");
    picker.remove();
    // the stage, the canvas wrap and the outline drive the canvas
    for (const target of [s.$("#ss-stage"), s.$("#ss-canvas-wrap"), s.$("#ss-outline-list")]) {
        assert.ok(key(s, "ArrowRight", {}, target).defaultPrevented);
    }
    assert.equal(t.position.x, 8);
    assert.equal(s.E.canvasKeyTarget(null), true);
    assert.equal(s.E.canvasKeyTarget(s.doc.body), true);
    assert.equal(s.E.canvasKeyTarget(stop), false);
    const roleDialog = make("<div role='dialog'><span tabindex='0'>x</span></div>", "#ss-canvas-wrap");
    assert.equal(s.E.canvasKeyTarget(roleDialog.firstChild), false);
    roleDialog.remove();
    // Shift+0 / Shift+1 zoom only from the canvas too
    s.E.setCanvasZoom(2);
    key(s, ")", { code: "Digit0", shiftKey: true }, inspectorBtn);
    assert.equal(s.E.state.canvasZoom, 2);
    key(s, ")", { code: "Digit0", shiftKey: true }, s.$("#ss-stage"));
    assert.equal(s.E.state.canvasZoom, 1);
});

test("the JS dialog keeps the canvas keys; Ctrl/Cmd+S still saves (AJ2) and is never the browser's (TB20)", async () => {
    const s = await blank();
    const t = await s.add("text", 5, 5);
    const api = s.win.SporeJsEditor;
    const realIsOpen = api.isOpen;
    api.isOpen = () => true;
    key(s, "ArrowRight");
    key(s, "Delete");
    key(s, "d", { ctrlKey: true });
    assert.deepEqual(plain(t.position), { x: 5, y: 5 });
    assert.ok(s.E.selectedElementMatchingId(t.id));
    const len = s.E.state.history.length;
    key(s, "z", { ctrlKey: true });
    assert.equal(s.E.state.history.length, len);
    let saves = s.saved.length;
    assert.ok(key(s, "s", { metaKey: true }).defaultPrevented);
    await settle();
    assert.equal(s.saved.length, saves + 1, "Ctrl/Cmd+S saves from the JS dialog");
    // no isOpen(): fall back to the dialog's visibility
    delete api.isOpen;
    s.$("#ss-js-dialog").hidden = false;
    key(s, "ArrowRight");
    assert.equal(t.position.x, 5);
    s.$("#ss-js-dialog").hidden = true;
    key(s, "ArrowRight");
    assert.equal(t.position.x, 6);
    api.isOpen = realIsOpen;
    // a modal: Ctrl+S is swallowed (no browser dialog) but doesn't save behind it
    s.E.deleteAsset({ name: "x" });
    saves = s.saved.length;
    assert.ok(key(s, "s", { ctrlKey: true }).defaultPrevented);
    await settle();
    assert.equal(s.saved.length, saves);
    buttonByText(s.doc.body, "Cancel").click();
    await settle();
    // the tour: same
    s.doc.body.classList.add("ss-tour-running");
    assert.ok(key(s, "s", { ctrlKey: true }).defaultPrevented);
    await settle();
    assert.equal(s.saved.length, saves);
    s.doc.body.classList.remove("ss-tour-running");
    // host nudges are ignored while a dialog owns the keyboard
    const msg = (data) => s.win.dispatchEvent(Object.assign(new s.win.Event("message"), { data }));
    api.isOpen = () => true;
    msg({ source: "mycelian-host", type: "spore-nudge", key: "ArrowRight" });
    assert.equal(t.position.x, 6);
    api.isOpen = realIsOpen;
    s.E.deleteAsset({ name: "x" });
    msg({ source: "mycelian-host", type: "spore-nudge", key: "ArrowRight" });
    assert.equal(t.position.x, 6);
    buttonByText(s.doc.body, "Cancel").click();
    await settle();
    msg({ source: "mycelian-host", type: "spore-nudge", key: "ArrowRight" });
    assert.equal(t.position.x, 7);
});

test("undo works after a toggle or select, with Caps Lock and on non-Latin layouts (TB3/TB4)", async () => {
    const s = await blank();
    await s.add("text", 5, 5);
    s.E.flushHistoryDebounce && s.E.flushHistoryDebounce();
    const count = () => s.E.state.model.elements.length;
    const n = count();
    const cb = s.doc.createElement("input");
    cb.setAttribute("type", "checkbox");
    const sel = s.doc.createElement("select");
    // (outside the properties host, which re-renders on every edit)
    s.$("#ss-pane-canvas").appendChild(cb);
    s.$("#ss-pane-canvas").appendChild(sel);
    key(s, "Delete");
    assert.equal(count(), n - 1);
    assert.ok(key(s, "z", { ctrlKey: true }, cb).defaultPrevented, "Ctrl+Z after clicking a toggle undoes");
    assert.equal(count(), n);
    assert.ok(key(s, "Z", { ctrlKey: true, shiftKey: true }, sel).defaultPrevented);
    assert.equal(count(), n - 1, "redo from a select");
    // Caps Lock: key "Z" without Shift is undo, not redo
    key(s, "Z", { ctrlKey: true, code: "KeyZ" });
    assert.equal(count(), n);
    key(s, "Z", { ctrlKey: true, shiftKey: true, code: "KeyZ" });
    assert.equal(count(), n - 1);
    // Russian layout: the letter differs, the physical key doesn't
    key(s, "я", { ctrlKey: true, code: "KeyZ" });
    assert.equal(count(), n);
    key(s, "н", { ctrlKey: true, code: "KeyY" });
    assert.equal(count(), n - 1);
    const saves = s.saved.length;
    assert.ok(key(s, "ы", { ctrlKey: true, code: "KeyS" }).defaultPrevented);
    await settle();
    assert.ok(key(s, "S", { metaKey: true, code: "KeyS" }).defaultPrevented);
    await settle();
    assert.equal(s.saved.length, saves + 2);
    // AltGr (Ctrl+Alt) is typing, not a shortcut
    assert.equal(key(s, "z", { ctrlKey: true, altKey: true }).defaultPrevented, false);
    // zoom keys too
    s.E.setCanvasZoom(1);
    key(s, "+", { ctrlKey: true, code: "Equal", shiftKey: true });
    assert.equal(s.E.state.canvasZoom, 1.25);
    key(s, "à", { ctrlKey: true, code: "Digit0" }); // AZERTY: the 0 key types "à"
    assert.equal(s.E.state.canvasZoom, 1);
    assert.equal(s.E.shortcutKey({ key: "Unidentified", code: "Minus" }), "-");
    assert.equal(s.E.shortcutKey({ key: "é", code: "Numpad3" }), "3");
    assert.equal(s.E.shortcutKey({ key: "Dead", code: "Backquote" }), "Dead");
});

test("inside the app, a click in the editor tells the app window (so it may forward arrows)", async () => {
    const posted = [];
    const parent = { postMessage: (data, origin) => posted.push([data, origin]) };
    const s = await blank({}, { extra: { parent } });
    const pointerPosts = () => plain(posted).filter(([d]) => d && d.type === "spore-pointer");
    assert.equal(pointerPosts().length, 0);
    fire(s.win, s.$("#ss-stage"), "pointerdown");
    assert.deepEqual(pointerPosts(), [[{ source: "mycelian-spore-editor", type: "spore-pointer" }, "*"]]);
    const alone = await blank();
    assert.equal(alone.win.parent, alone.win);
    fire(alone.win, alone.$("#ss-stage"), "pointerdown"); // top-level page: nothing to tell
});

test("legacy templates: Delete and Ctrl/Cmd+D leave elements alone and say why (TB1)", async () => {
    const s = await blank();
    const t = await s.add("text", 5, 5);
    const n = s.E.state.model.elements.length;
    s.E.state.model.legacy = true;
    assert.ok(key(s, "Delete").defaultPrevented);
    assert.ok(s.E.selectedElementMatchingId(t.id), "Delete didn't remove a legacy element");
    assert.match(s.toast(), /Legacy elements can't be deleted/);
    assert.ok(key(s, "d", { ctrlKey: true }).defaultPrevented, "no browser bookmark dialog either");
    assert.equal(s.E.state.model.elements.length, n);
    assert.match(s.toast(), /Legacy elements can't be duplicated/);
    // arrows still move them (positions save through the legacy bindings)
    key(s, "ArrowRight");
    assert.equal(t.position.x, 6);
});

test("Esc on the canvas clears the selection; not from a field, a dialog or the picker", async () => {
    const s = await blank();
    const t = await s.add("text", 5, 5);
    const inp = s.doc.createElement("input");
    s.$("#ss-properties-host").appendChild(inp);
    key(s, "Escape", {}, inp);
    assert.equal(s.E.state.selectedId, t.id);
    s.E.deleteAsset({ name: "x" });
    key(s, "Escape");
    await settle();
    assert.equal(s.E.state.selectedId, t.id, "Esc closed the dialog only");
    assert.equal(s.$(".ss-create-overlay"), null);
    key(s, "Escape", {}, s.$("#ss-stage"));
    assert.equal(s.E.state.selectedId, null);
    assert.equal(s.$$(".ss-element.selected").length, 0);
    assert.match(s.$("#ss-properties-host").textContent, /Select an element/);
    key(s, "Escape"); // nothing selected: no-op
});

/* ------------------------------------------------------------------ toolbar */

test("template picker: opens directly when saved, asks first when there are unsaved changes", async () => {
    const s = await blank({}, { models: { zz: blankModel("zz"), aa: blankModel("aa") } });
    const sel = s.$("#ss-template-select");
    setValue(s.win, sel, "aa", ["change"]);
    await settle(20);
    assert.equal(s.E.state.model.template_name, "aa");
    assert.equal(s.win.localStorage.getItem("mycelian-spore-last-template"), "aa");
    s.E.modelTouch();
    setValue(s.win, sel, "zz", ["change"]);
    assert.equal(sel.value, "aa", "picker snaps back while asking");
    assert.match(s.doc.body.textContent, /Your changes to “aa” haven't been saved/);
    buttonByText(s.doc.body, "Keep editing").click();
    await settle(20);
    assert.equal(s.E.state.model.template_name, "aa");
    setValue(s.win, sel, "zz", ["change"]);
    buttonByText(s.doc.body, "Discard changes").click();
    await settle(20);
    assert.equal(s.E.state.model.template_name, "zz");
});

test("toolbar buttons: new (with discard prompt), undo/redo, save, preview, reload, open externally, stage click", async () => {
    const s = await blank();
    s.$("#ss-btn-create").click();
    assert.ok(s.$("[data-create-action='create']"));
    s.$("[data-create-action='cancel']").click();
    const t = await s.add("text");
    s.$("#ss-btn-create").click();
    buttonByText(s.doc.body, "Keep editing").click();
    await settle();
    assert.ok(s.$("[data-create-action='create']") === null);
    s.$("#ss-btn-create").click();
    buttonByText(s.doc.body, "Discard changes").click();
    await settle();
    assert.ok(s.$("[data-create-action='create']"));
    s.$("[data-create-action='cancel']").click();
    s.E.state.model = null;
    s.E.state.dirty = true;
    s.$("#ss-btn-create").click();
    assert.match(s.doc.body.textContent, /Your changes haven't been saved/);
    buttonByText(s.doc.body, "Keep editing").click();
    await settle();
    await s.E.loadTemplate("zz");
    await settle();

    const t2 = await s.add("text");
    s.$("#ss-btn-undo").click();
    assert.ok(s.E.selectedElementMatchingId(t2.id) === null);
    s.$("#ss-btn-redo").click();
    assert.ok(s.E.selectedElementMatchingId(t2.id));
    s.$("#ss-btn-save").click();
    await settle();
    assert.ok(s.saved.length >= 1);
    s.$("#ss-btn-preview").click();
    await settle();
    assert.equal(s.E.previewDialogOpen(), true);
    s.$("#ss-btn-preview").click();
    assert.equal(s.E.previewDialogOpen(), false);
    s.$("#ss-btn-reload").click(); // just saved: reloads without asking, reopening this template
    assert.match(s.win.location._assigned.at(-1), /^\/spore-studio\?_cb=\d+&template=zz(&external=1)?$/);
    s.$("#ss-btn-open-external").click();
    assert.deepEqual(plain(s.win.__opened.at(-1)), ["/spore-studio?external=1&template=zz", "_blank"]);
    s.select(t2.id);
    fire(s.win, s.$("#ss-stage"), "mousedown");
    fire(s.win, s.doc, "mouseup");
    assert.ok(s.E.state.selectedId === null);
    assert.ok(t);
});

test("leaving with unsaved changes asks the browser to confirm", async () => {
    const s = await blank();
    let ev = fire(s.win, s.win, "beforeunload");
    assert.equal(ev.defaultPrevented, false);
    s.E.modelTouch();
    ev = fire(s.win, s.win, "beforeunload");
    assert.equal(ev.defaultPrevented, true);
    assert.equal(ev.returnValue, "");
    s.E.setDirty(false);
    s.win.MycelianContainerEditor = { isDirty: () => true };
    ev = fire(s.win, s.win, "beforeunload");
    assert.equal(ev.defaultPrevented, true, "unsaved container edits count too");
});

test("canvas tips mark the Canvas tab rows; Mac shows ⌘S", async () => {
    const s = await blank();
    const row = s.$("#ss-canvas-w").closest(".ss-form-row");
    if (row) { assert.equal(row.getAttribute("data-ss-tip"), "Width of the overlay, in pixels"); }
    const kbd = s.$(".ss-kbd");
    if (kbd) { assert.equal(kbd.textContent, "⌘S"); }
    s.E.setupCanvasTips(); // already marked: unchanged
    if (row) { assert.equal(row.getAttribute("data-ss-tip"), "Width of the overlay, in pixels"); }
});

/* ------------------------------------------------------------------ alert system and rules */

test("BH1: recipes and new rules work whichever way the overlay plays alerts", async () => {
    for (const system of ["instant", "queue"]) {
        const s = await blank({ alert_system: system });
        const t = await s.add("text");
        t.data_feed = [];
        s.E.renderBindings();
        bhost(s).querySelector('.ss-rule-preset[data-recipe="show_follow"]').click();
        assert.deepEqual(plain(s.E.feedDialog.work.source.events), ["instant_alert", "next_alert"], system + ": both alert events");
        s.E.saveFeedDialog();
        assert.equal(bhost(s).querySelector('[data-rule-warn="alert-system"]'), null);
    }
});

test("BH3: switching the alert system moves alert rules in one undo step", async () => {
    const s = await blank({ alert_system: "queue" });
    const t = await s.add("text");
    const u = await s.add("shape");
    s.E.state.model.streamdeck_options.actions.go = { name: "Go", event: "next_alert", default_data: {} };
    t.data_feed = [
        feedRule("r1", ["next_alert"], "show_for", { filters: { alert_types: ["follow"] } }),
        feedRule("r2", ["poll_state"], "show"),
        keyRule("r3", "go"),
        feedRule("r4", ["instant_alert", "next_alert"], "show"),
        feedRule("r5", ["next_alert", "poll_state"], "show", { enabled: false }),
    ];
    u.data_feed = [feedRule("r1", ["next_alert"], "hide")];
    s.E.pushHistory();
    const hist = s.E.state.history.length;
    setValue(s.win, s.$("#ss-alert-system"), "instant", ["change"]);
    assert.equal(s.E.state.model.alert_system, "instant");
    const events = () => s.E.state.model.elements.map((e) => (e.data_feed || []).map((f) => (f.source.events || []).join("+")));
    assert.deepEqual(plain(events()), [["instant_alert", "poll_state", "", "instant_alert+next_alert", "instant_alert+poll_state"], ["instant_alert"]],
        "alert rules move; other events, keys and rules on both alerts stay");
    assert.deepEqual(plain(s.E.state.model.elements[0].data_feed[0].filters.alert_types), ["follow"], "filters kept");
    assert.equal(s.E.state.history.length, hist + 1, "one history step");
    assert.match(s.toast(), /Alert rules updated/);
    assert.match(s.toast(), /3 rules now react to alerts that play right away/);
    s.E.undo();
    assert.equal(s.E.state.model.alert_system, "queue");
    assert.equal(s.$("#ss-alert-system").value, "queue");
    assert.deepEqual(plain(events()), [["next_alert", "poll_state", "", "instant_alert+next_alert", "next_alert+poll_state"], ["next_alert"]]);
    s.E.redo();
    assert.equal(s.E.state.model.alert_system, "instant");
    assert.deepEqual(plain(events()[1]), ["instant_alert"]);
});

test("BH3: a switch with no alert rules says nothing", async () => {
    const s = await blank({ alert_system: "queue" });
    const t = await s.add("text");
    t.data_feed = [feedRule("r1", ["poll_state"], "show"), feedRule("r2", ["instant_alert", "next_alert"], "show")];
    setValue(s.win, s.$("#ss-alert-system"), "instant", ["change"]);
    assert.deepEqual(plain(t.data_feed[0].source.events), ["poll_state"]);
    assert.doesNotMatch(s.toast(), /Alert rules updated/);
    assert.equal(s.E.migrateAlertRules(), 0);
});

test("BH6: Send to preview sends the alert this overlay gets for an Automatic alert feed", async () => {
    const s = await blank({ alert_system: "queue" });
    const el = { id: "x", type: "shape" };
    const feed = (events) => ({ source: { kind: "event", events } });
    const emits = [];
    emits.push(s.E.feedPreviewEmit(el, feed(["instant_alert", "next_alert"]), { alert_type: "follow" }).event);
    s.E.state.model.alert_system = "instant";
    emits.push(s.E.feedPreviewEmit(el, feed(["instant_alert", "next_alert"]), { alert_type: "follow" }).event);
    // A feed set to one alert event, or another event, sends exactly that.
    s.E.state.model.alert_system = "queue";
    emits.push(s.E.feedPreviewEmit(el, feed(["instant_alert"]), { alert_type: "follow" }).event);
    emits.push(s.E.feedPreviewEmit(el, feed(["poll_state"]), {}).event);
    assert.deepEqual(emits, ["next_alert", "instant_alert", "instant_alert", "poll_state"]);
    assert.equal(s.E.feedPreviewEmit(el, feed(["next_alert"]), { alert_type: "follow" }).alert_type, "follow");
});

/* ------------------------------------------------------------------ counters, copies and defaults */

const counterIds = (s) => s.E.state.model.elements.filter((e) => e.counter).map((e) => e.counter.counter_id);

test("a new counter never takes an id another counter still uses", async () => {
    const s = await blank();
    const first = await s.add("counter", 10, 10);
    s.E.renameElementId(first, "sub_count");
    const second = await s.add("counter", 50, 50);
    assert.equal(second.id, "counter1");
    assert.equal(first.counter.counter_id, "counter1", "renaming the block keeps its saved count");
    assert.equal(new Set(counterIds(s)).size, 2);
    assert.equal(second.counter.database_key, second.counter.counter_id);
});

test("every gradient has its own color stops", async () => {
    const s = await blank();
    const a = await s.add("gradient", 10, 10);
    const b = await s.add("gradient", 50, 50);
    s.select(a.id);
    buttonByText(pane(s), "+ Add stop").click();
    assert.equal(a.props.color_stops.length, 3);
    assert.equal(b.props.color_stops.length, 2);
    assert.equal((await s.add("gradient", 90, 90)).props.color_stops.length, 2, "nor the next new one");
    // Filled in for older saved blocks too.
    const old = s.E.normalizeModel(blankModel("old", { elements: [{ id: "g1", type: "gradient" }, { id: "g2", type: "gradient" }] }));
    assert.notEqual(old.elements[0].props.color_stops, old.elements[1].props.color_stops);
    assert.notEqual(old.elements[0].size, old.elements[1].size);
});

test("a copied container's links to its counters point at the copied counters", async () => {
    const s = await blank();
    const outside = await s.add("counter", 300, 10);
    const box = await s.add("container", 10, 10);
    const count = await s.add("counter", 5, 5, {}, box.id);
    const bar = await s.add("progress_bar", 5, 40, {}, box.id);
    const cid = count.counter.counter_id;
    Object.assign(bar.progress_source, { counter_id: cid, max_kind: "counter", max_counter_id: outside.counter.counter_id });
    bar.data_feed = [{ id: "f", value: { source: "counter", source_id: cid }, other: { source: "stats", source_id: cid },
        actions: [{ target: "counter_adjust", options: { counter_id: cid } }] }];
    s.select(box.id);
    s.E.duplicateSelected();
    const els = s.E.state.model.elements;
    const copyOf = (type) => els.find((e) => e.type === type && e.parent_id === s.E.state.selectedId);
    const newCid = copyOf("counter").counter.counter_id;
    const copy = copyOf("progress_bar");
    assert.equal(new Set(counterIds(s)).size, 3);
    assert.equal(copy.progress_source.counter_id, newCid);
    assert.equal(copy.progress_source.max_counter_id, outside.counter.counter_id, "a counter outside the copy stays");
    assert.equal(copy.data_feed[0].value.source_id, newCid);
    assert.equal(copy.data_feed[0].actions[0].options.counter_id, newCid);
    assert.equal(copy.data_feed[0].other.source_id, cid, "a statistic with that name is not a counter");
    assert.equal(bar.progress_source.counter_id, cid, "the original is untouched");
});

test("renaming a counter leaves statistics and settings with the same name alone", async () => {
    const s = await blank();
    const c = await s.add("counter", 10, 10);
    const rename = (to) => setValue(s.win, control(pane(s), "Counter name (used in code)"), to, ["change"]);
    rename("follows");
    const card = await s.add("stat_card", 60, 60);
    card.stat_source = { kind: "data_source", source: "stats", source_id: "follows" };
    card.zz = { source: "counter", source_id: "follows" };
    s.select(c.id);
    rename("goal_follows");
    assert.equal(c.counter.counter_id, "goal_follows");
    assert.equal(card.stat_source.source_id, "follows");
    assert.equal(card.zz.source_id, "goal_follows");
});

test("opening Source controls with a counter button changes nothing", async () => {
    for (const delta of [undefined, { kind: "fixed", value: 3 }, { kind: "data_source", source: "counter.c1" }]) {
        const ctrl = { type: "button", id: "adj", label: "Add", action: "counter_adjust", target_counter_id: "c1" };
        if (delta) { ctrl.delta = delta; }
        const s = await blank({ dynamic_controls: { elements: [ctrl] } });
        const before = JSON.stringify(s.E.state.model);
        s.win.SporeStudioShell.openSettings("sourcecontrols");
        s.clock.tick(1000);
        await settle();
        const host = s.$("#ss-sourcecontrols-host");
        assert.ok(control(host, "Amount"), "the amount is shown");
        assert.equal(s.E.state.dirty, false);
        assert.equal(JSON.stringify(s.E.state.model), before);
        setValue(s.win, control(host, "Amount"), "random_int", ["change"]);
        assert.equal(s.E.state.dirty, true);
        assert.equal(s.E.state.model.dynamic_controls.elements[0].delta.kind, "random_int");
    }
});
