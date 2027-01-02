// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Template settings sheet (studio_settings.js): General section size cards, duration slider,
// "When an alert is already playing" cards, the Queued wording, and the Stream Deck data rows.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel, control, buttonByText, setValue } from "./helpers/editor_env.mjs";

async function blank(extra = {}, opts = {}) {
    return bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", extra) } }, opts));
}
const preset = (s, key) => s.$('.ss-gen-preset[data-preset="' + key + '"]');
const checkedPresets = (s) => s.$$(".ss-gen-preset").filter((b) => b.getAttribute("aria-checked") === "true").map((b) => b.dataset.preset);
const card = (s, v) => s.$('.ss-gen-card[data-value="' + v + '"]');

/* ------------------------------------------------------------------ size cards */

test("size cards: six cards, the matching one is checked, Custom shows any other size", async () => {
    const s = await blank({ design: { width: 800, height: 200 } });
    assert.deepEqual(s.$$(".ss-gen-preset").map((b) => b.dataset.preset), ["alert", "lower", "widget", "720p", "1080p", "vertical", "custom"]);
    assert.deepEqual(checkedPresets(s), ["alert"]);
    assert.equal(preset(s, "alert").tabIndex, 0, "the checked card is the one tab stop");
    assert.equal(preset(s, "lower").tabIndex, -1);
    assert.equal(preset(s, "custom").querySelector(".ss-gen-preset__dims").textContent, "Any size");
    setValue(s.win, s.$("#ss-canvas-w"), "850", ["change"]);
    assert.deepEqual(checkedPresets(s), ["custom"]);
    assert.equal(preset(s, "custom").querySelector(".ss-gen-preset__dims").textContent, "850×200");
    assert.match(preset(s, "custom").getAttribute("aria-label"), /Custom, 850 by 200/);
    const shape = preset(s, "widget").querySelector(".ss-gen-preset__shape");
    assert.ok(parseInt(shape.style.height, 10) > parseInt(shape.style.width, 10), "the widget shape is tall");
});

test("size cards resize the canvas in one undo step, through the same clamp as W/H", async () => {
    const s = await blank({ design: { width: 850, height: 200 } });
    const m = s.E.state.model;
    const h0 = s.E.state.history.length;
    preset(s, "1080p").click();
    assert.deepEqual(plain(m.design), { width: 1920, height: 1080 });
    assert.equal(s.$("#ss-canvas-w").value, "1920");
    assert.equal(s.$("#ss-canvas-h").value, "1080");
    assert.equal(s.$("#ss-stage").style.width, "1920px");
    assert.equal(s.E.state.history.length, h0 + 1, "one undo step for both sides");
    assert.deepEqual(checkedPresets(s), ["1080p"]);
    assert.equal(s.E.state.dirty, true);
    preset(s, "1080p").click();
    assert.equal(s.E.state.history.length, h0 + 1, "same size again: no step");
    s.E.undo();
    assert.deepEqual(plain(s.E.state.model.design), { width: 850, height: 200 });
    assert.deepEqual(checkedPresets(s), ["custom"], "undo redraws the cards");
    preset(s, "widget").click();
    assert.deepEqual(plain(s.E.state.model.design), { width: 440, height: 620 });
    // Custom changes nothing and sends you to W
    preset(s, "custom").click();
    assert.deepEqual(plain(s.E.state.model.design), { width: 440, height: 620 });
    assert.equal(s.doc.activeElement, s.$("#ss-canvas-w"));
});

test("size cards: arrow keys pick the next card; Custom by arrow keeps focus in the cards", async () => {
    const s = await blank({ design: { width: 800, height: 200 } });
    preset(s, "alert").focus();
    fire(s.win, preset(s, "alert"), "keydown", { key: "ArrowRight" });
    assert.deepEqual(plain(s.E.state.model.design), { width: 1280, height: 200 });
    assert.equal(s.doc.activeElement, preset(s, "lower"));
    fire(s.win, preset(s, "lower"), "keydown", { key: "End" });
    assert.equal(s.doc.activeElement, preset(s, "custom"), "focus stays on Custom");
    assert.deepEqual(plain(s.E.state.model.design), { width: 1280, height: 200 });
    fire(s.win, preset(s, "custom"), "keydown", { key: "ArrowRight" });
    assert.equal(s.doc.activeElement, preset(s, "alert"), "wraps around");
    assert.deepEqual(plain(s.E.state.model.design), { width: 800, height: 200 });
});

test("setCanvasSize clamps like the W/H fields and ignores legacy templates", async () => {
    const s = await blank();
    assert.equal(s.win.SporeStudioEditor.setCanvasSize(99999, 1), true);
    assert.deepEqual(plain(s.E.state.model.design), { width: 7680, height: 50 });
    assert.equal(s.win.SporeStudioEditor.setCanvasSize("x", null), false, "not a number keeps the size");
    const legacy = await blank({ legacy: true });
    assert.equal(legacy.win.SporeStudioEditor.setCanvasSize(500, 500), false);
    assert.ok(legacy.$$(".ss-gen-preset").every((b) => b.disabled), "cards locked for legacy templates");
    assert.ok(legacy.$$(".ss-gen-card").every((b) => b.disabled));
    assert.equal(legacy.$("#ss-duration-slider").disabled, true);
    assert.equal(legacy.$("#ss-canvas-match-root-wrap").hidden, true);
});

test("Match canvas to root container only shows once there is a top-level container", async () => {
    const s = await blank();
    assert.equal(s.$("#ss-canvas-match-root-wrap").hidden, true);
    await s.add("container");
    assert.equal(s.$("#ss-canvas-match-root-wrap").hidden, false);
    assert.equal(s.$("#ss-canvas-match-root").disabled, false);
});

/* ------------------------------------------------------------------ name and title */

test("name shows the template's address; the title keeps its placeholder", async () => {
    const s = await blank({ title: "" });
    assert.equal(s.$("#ss-gen-name").value, "zz");
    assert.equal(s.$("#ss-gen-name").readOnly, true);
    // the name once, and the full overlay address under it (not a clipped "/zz" suffix)
    assert.equal(s.$("#ss-gen-name-path"), null);
    assert.equal(s.$("#ss-gen-name-url").textContent, s.win.location.origin + "/zz");
    assert.equal(s.$("#ss-gen-rename").hidden, false, "renamed right here");
    assert.equal(s.$("#ss-template-title").placeholder, "zz");
    assert.equal(s.$('label[for="ss-template-title"]').textContent, "Page title");
});

/* ------------------------------------------------------------------ duration */

test("duration slider and number stay in step; the slider commits through the number", async () => {
    const s = await blank({ duration_seconds: 5 });
    const slider = s.$("#ss-duration-slider");
    const num = s.$("#ss-duration-seconds");
    assert.equal(slider.value, "5");
    assert.equal(slider.max, "30");
    assert.equal(s.$("#ss-duration-mark").hidden, true, "nothing timed: no marker");
    const h0 = s.E.state.history.length;
    setValue(s.win, slider, "12.34", ["input"]);
    assert.equal(num.value, "12.3", "number follows while dragging");
    assert.equal(s.E.state.model.duration_seconds, 5, "not saved until released");
    setValue(s.win, slider, "12.34", ["change"]);
    assert.equal(s.E.state.model.duration_seconds, 12.3);
    assert.equal(s.E.state.history.length, h0 + 1);
    setValue(s.win, num, "20", ["input"]);
    assert.equal(slider.value, "20", "slider follows typing");
    setValue(s.win, num, "200", ["change"]);
    assert.equal(slider.max, "300", "the range grows for long durations");
    assert.equal(slider.value, "200");
    assert.equal(slider.getAttribute("aria-valuetext"), "200 seconds");
    s.$("#ss-duration-reset").click();
    assert.equal(s.E.state.model.duration_seconds, 5);
    assert.equal(slider.max, "30");
});

test("duration: the minimum marker shows when the layout is timed and the slider stops there", async () => {
    const s = await blank({ duration_seconds: 10 });
    const t = await s.add("text");
    t.animations = { anim_in: "fade", anim_in_ms: 3000, anim_out: "none" };
    s.E.modelTouch();
    const mark = s.$("#ss-duration-mark");
    assert.equal(mark.hidden, false);
    assert.equal(mark.getAttribute("data-min"), "3");
    assert.equal(s.$("#ss-gen-slider").style.getPropertyValue("--ss-min"), "0.1000");
    assert.equal(s.$("#ss-duration-min-label").textContent, "At least 3.0 s, so every animation can finish.");
    setValue(s.win, s.$("#ss-duration-slider"), "1", ["input", "change"]);
    assert.equal(s.E.state.model.duration_seconds, 3, "below the marker snaps to the minimum");
    assert.equal(s.$("#ss-duration-seconds").value, "3");
});

test("duration hint says what the time is used for", async () => {
    const s = await blank({ alert_system: "queue" });
    assert.match(s.$("#ss-gen-dur-use").textContent, /Each alert gets this long/);
    card(s, "instant").click();
    assert.match(s.$("#ss-gen-dur-use").textContent, /only matters for the channel point reward switch/);
    setValue(s.win, s.$("#ss-queued"), true, ["change"]);
    assert.match(s.$("#ss-gen-dur-use").textContent, /holds the alert queue/);
});

/* ------------------------------------------------------------------ alert system + queued */

test("alert cards drive the hidden select and the model; keyboard works", async () => {
    const s = await blank({ alert_system: "queue" });
    const sel = s.$("#ss-alert-system");
    assert.deepEqual(sel.options.map((o) => o.value), ["queue", "instant"], "every select value has a card");
    assert.deepEqual(s.$$(".ss-gen-card").map((c) => c.dataset.value), ["queue", "instant"]);
    assert.equal(sel.tabIndex, -1, "the select stays for code, out of the tab order");
    assert.equal(card(s, "queue").getAttribute("aria-checked"), "true");
    card(s, "instant").click();
    assert.equal(sel.value, "instant");
    assert.equal(s.E.state.model.alert_system, "instant");
    assert.equal(card(s, "instant").getAttribute("aria-checked"), "true");
    assert.equal(card(s, "queue").tabIndex, -1);
    card(s, "instant").focus();
    fire(s.win, card(s, "instant"), "keydown", { key: "ArrowLeft" });
    assert.equal(s.E.state.model.alert_system, "queue");
    assert.equal(s.doc.activeElement, card(s, "queue"));
    s.E.undo();
    assert.equal(s.E.state.model.alert_system, "instant");
    assert.equal(card(s, "instant").getAttribute("aria-checked"), "true", "undo redraws the cards");
    // the select changed by other code is reflected too
    setValue(s.win, sel, "queue", ["change"]);
    assert.equal(card(s, "queue").getAttribute("aria-checked"), "true");
});

test("no alert_complete instruction left in the alert-system copy", async () => {
    const s = await blank();
    const text = s.$("#ss-gen").textContent + s.$("#ss-create-template").innerHTML;
    assert.doesNotMatch(text, /alert_complete/);
    assert.match(s.$("#ss-gen").textContent, /next_alert/);
    assert.match(s.$("#ss-gen").textContent, /instant_alert/);
});

test("Queued: plain wording, technical name in small print, note when it can't work", async () => {
    const s = await blank({ alert_system: "queue" });
    assert.match(s.$('label[for="ss-queued"]').textContent, /channel point reward with this name waits its turn in the alert queue/);
    assert.match(s.$("#ss-queued-help").textContent, /title matches this template's name/);
    assert.match(s.$("#ss-queued-help").textContent, /Queued/);
    assert.equal(s.$("#ss-queued").getAttribute("aria-describedby"), "ss-queued-help");
    const note = s.$("#ss-queued-instant-note");
    assert.equal(note.hidden, true);
    setValue(s.win, s.$("#ss-queued"), true, ["change"]);
    assert.equal(s.E.state.model.queued, true);
    assert.equal(note.hidden, true, "fine with Wait its turn");
    card(s, "instant").click();
    assert.equal(note.hidden, false, "Play right away + Queued gets a note");
    setValue(s.win, s.$("#ss-queued"), false, ["change"]);
    assert.equal(note.hidden, true);
});

test("every General control has a label", async () => {
    const s = await blank();
    for (const n of s.$$("#ss-gen input, #ss-gen select")) {
        const named = n.getAttribute("aria-label") || n.getAttribute("aria-labelledby") || (n.id && s.$('label[for="' + n.id + '"]'));
        assert.ok(named, (n.id || n.className) + " has a label");
    }
});

/* ------------------------------------------------------------------ Stream Deck data rows */

const sd = (s) => s.$("#ss-streamdeck-host .ss-streamdeck-action");
const rows = (s) => sd(s).querySelectorAll(".ss-kv__row").map((r) => {
    const v = r.querySelector("[data-part=value]");
    return [r.querySelector("[data-part=key]").value, r.querySelector("[data-part=type]").value, v.value];
});
const part = (s, i, name) => sd(s).querySelectorAll(".ss-kv__row")[i].querySelector("[data-part=" + name + "]");

async function withAction(data) {
    const s = await blank();
    s.E.state.model.streamdeck_options.actions.a1 = { name: "A", event: "zz_a1", default_data: data || {} };
    s.E.renderStreamdeckPanel();
    return s;
}
const dd = (s) => plain(s.E.state.model.streamdeck_options.actions.a1.default_data);

test("data rows show each field with a type; nested values get a JSON row", async () => {
    const s = await withAction({ user: "ann", n: 2, vip: true, tags: ["a"], none: null });
    assert.deepEqual(rows(s), [["user", "text", "ann"], ["n", "number", "2"], ["vip", "bool", "true"], ["tags", "json", '["a"]'], ["none", "json", "null"]]);
    assert.equal(sd(s).querySelector(".ss-kv__json").hidden, true, "the JSON box starts hidden");
    assert.equal(part(s, 0, "value").getAttribute("aria-label"), "Value of user");
    assert.equal(part(s, 0, "remove").getAttribute("aria-label"), "Remove field user");
    assert.equal(sd(s).querySelector(".ss-kv__empty").hidden, true);
});

test("data rows: add, rename (order kept), value, type, remove", async () => {
    const s = await withAction({});
    assert.equal(sd(s).querySelector(".ss-kv__empty").hidden, false);
    sd(s).querySelector(".ss-kv__add").click();
    assert.deepEqual(dd(s), { field: "" });
    assert.equal(s.doc.activeElement, part(s, 0, "key"), "the new name is ready to type");
    sd(s).querySelector(".ss-kv__add").click();
    assert.deepEqual(dd(s), { field: "", field_2: "" });
    setValue(s.win, part(s, 0, "key"), "user", ["change"]);
    assert.deepEqual(Object.keys(dd(s)), ["user", "field_2"], "rename keeps the order");
    assert.equal(part(s, 0, "value").getAttribute("aria-label"), "Value of user");
    setValue(s.win, part(s, 0, "value"), "SporeKid", ["change"]);
    assert.deepEqual(dd(s), { user: "SporeKid", field_2: "" });
    setValue(s.win, part(s, 0, "value"), "Ann", ["change"]);
    assert.deepEqual(dd(s), { user: "Ann", field_2: "" }, "the renamed row still edits its own field");
    setValue(s.win, part(s, 1, "type"), "number", ["change"]);
    assert.deepEqual(dd(s), { user: "Ann", field_2: 0 });
    setValue(s.win, part(s, 1, "value"), "42.5", ["change"]);
    assert.deepEqual(dd(s), { user: "Ann", field_2: 42.5 });
    setValue(s.win, part(s, 1, "type"), "bool", ["change"]);
    assert.deepEqual(dd(s), { user: "Ann", field_2: true }, "a non-zero number becomes true");
    setValue(s.win, part(s, 1, "value"), "false", ["change"]);
    assert.deepEqual(dd(s), { user: "Ann", field_2: false });
    setValue(s.win, part(s, 1, "type"), "text", ["change"]);
    assert.deepEqual(dd(s), { user: "Ann", field_2: "false" });
    const h = s.E.state.history.length;
    part(s, 0, "remove").click();
    assert.deepEqual(dd(s), { field_2: "false" });
    assert.equal(s.E.state.history.length, h + 1);
    assert.equal(s.doc.activeElement, part(s, 0, "remove"), "focus stays in the list");
    part(s, 0, "remove").click();
    assert.deepEqual(dd(s), {});
    assert.equal(s.doc.activeElement, sd(s).querySelector(".ss-kv__add"));
    s.E.undo();
    assert.deepEqual(dd(s), { field_2: "false" });
    assert.deepEqual(rows(s), [["field_2", "text", "false"]], "undo redraws the rows");
});

test("data rows refuse empty or duplicate names, bad numbers and bad JSON, keeping the data", async () => {
    const s = await withAction({ a: 1, b: "x", c: [1] });
    const err = () => sd(s).querySelector(".ss-kv__error");
    setValue(s.win, part(s, 1, "key"), "a", ["change"]);
    assert.match(err().textContent, /already a field called “a”/);
    assert.equal(part(s, 1, "key").value, "b");
    setValue(s.win, part(s, 1, "key"), "  ", ["change"]);
    assert.match(err().textContent, /needs a name/);
    setValue(s.win, part(s, 0, "value"), "", ["change"]);
    assert.match(err().textContent, /needs a number/);
    assert.equal(part(s, 0, "value").value, "1");
    setValue(s.win, part(s, 2, "value"), "[1,", ["change"]);
    assert.match(err().textContent, /isn't valid JSON/);
    assert.deepEqual(dd(s), { a: 1, b: "x", c: [1] });
    setValue(s.win, part(s, 2, "value"), '{"k": 2}', ["change"]);
    assert.deepEqual(dd(s), { a: 1, b: "x", c: { k: 2 } });
    assert.equal(err().hidden, true, "a good edit clears the message");
});

test("Edit as JSON: both ways; invalid JSON shows an error and leaves the rows alone", async () => {
    const s = await withAction({ user: "ann" });
    const mode = () => sd(s).querySelector(".ss-kv__mode");
    const ta = () => control(sd(s), "Default data (JSON)");
    mode().click();
    assert.equal(mode().getAttribute("aria-pressed"), "true");
    assert.equal(mode().textContent, "Edit as fields");
    assert.equal(sd(s).querySelector(".ss-kv__view").hidden, true);
    assert.equal(sd(s).querySelector(".ss-kv__json").hidden, false);
    assert.deepEqual(JSON.parse(ta().value), { user: "ann" });
    assert.equal(s.doc.activeElement, ta());
    ta().value = '{"user": "bob", "n": 3}';
    fire(s.win, ta(), "blur", { bubbles: false });
    assert.deepEqual(dd(s), { user: "bob", n: 3 });
    assert.deepEqual(rows(s), [["user", "text", "bob"], ["n", "number", "3"]], "rows follow the JSON");
    ta().value = '{"user": ';
    fire(s.win, ta(), "blur", { bubbles: false });
    assert.equal(sd(s).querySelector(".ss-kv > .ss-field-error").hidden, false);
    assert.deepEqual(dd(s), { user: "bob", n: 3 });
    assert.deepEqual(rows(s), [["user", "text", "bob"], ["n", "number", "3"]], "rows not clobbered");
    fire(s.win, ta(), "input");
    ta().value = '{"ok": true}';
    fire(s.win, ta(), "input");
    assert.equal(sd(s).querySelector(".ss-kv > .ss-field-error").hidden, true, "fixing it clears the error");
    // leaving JSON applies a valid edit that hasn't been blurred yet
    mode().click();
    assert.deepEqual(dd(s), { ok: true });
    assert.deepEqual(rows(s), [["ok", "bool", "true"]]);
    // and drops invalid text
    mode().click();
    ta().value = "nope";
    mode().click();
    assert.deepEqual(dd(s), { ok: true });
    assert.equal(sd(s).querySelector(".ss-kv__view").hidden, false);
});

test("Edit as JSON is remembered per action across redraws; saved format is unchanged", async () => {
    const s = await withAction({ x: 1 });
    sd(s).querySelector(".ss-kv__mode").click();
    s.E.renderStreamdeckPanel();
    assert.equal(sd(s).querySelector(".ss-kv__mode").getAttribute("aria-pressed"), "true");
    sd(s).querySelector(".ss-kv__mode").click();
    s.E.renderStreamdeckPanel();
    assert.equal(sd(s).querySelector(".ss-kv__mode").getAttribute("aria-pressed"), "false");
    setValue(s.win, part(s, 0, "value"), "7", ["change"]);
    await s.E.saveCurrent();
    await s.settle(20);
    const body = s.saved[s.saved.length - 1];
    assert.deepEqual(plain(body.model.streamdeck_options.actions.a1), { name: "A", event: "zz_a1", default_data: { x: 7 } });
});

test("type conversion helpers", async () => {
    const s = await blank();
    const S = s.win.SporeStudioSettings;
    assert.equal(S._typeOf("a"), "text");
    assert.equal(S._typeOf(1), "number");
    assert.equal(S._typeOf(false), "bool");
    assert.equal(S._typeOf(null), "json");
    assert.equal(S._typeOf([1]), "json");
    assert.equal(S._convert("12", "number"), 12);
    assert.equal(S._convert("abc", "number"), 0);
    assert.equal(S._convert("", "number"), 0);
    assert.equal(S._convert(true, "number"), 1);
    assert.equal(S._convert("yes", "bool"), true);
    assert.equal(S._convert("no", "bool"), false);
    assert.equal(S._convert(0, "bool"), false);
    assert.equal(S._convert([1, 2], "text"), "[1,2]");
    assert.equal(S._convert(null, "text"), "null");
    assert.equal(S._sliderMax(5, 0), 30);
    assert.equal(S._sliderMax(25, 0), 60);
    assert.equal(S._sliderMax(500, 0), 600);
});

/* ------------------------------------------------------------------ QA round: settings sheet */

const shell = (s) => s.win.SporeStudioShell;
const keyOn = (s, target, k, init = {}) => fire(s.win, target, "keydown", Object.assign({ key: k }, init));

test("T2: Ctrl+Z / Ctrl+Shift+Z undo and redo under Template settings; a text field keeps its own undo", async () => {
    const s = await blank();
    shell(s).openSettings("general");
    preset(s, "1080p").click();
    assert.deepEqual([s.E.state.model.design.width, s.E.state.model.design.height], [1920, 1080]);
    preset(s, "1080p").focus();
    const ev = keyOn(s, preset(s, "1080p"), "z", { ctrlKey: true });
    assert.ok(ev.defaultPrevented);
    assert.deepEqual([s.E.state.model.design.width, s.E.state.model.design.height], [800, 400], "undone in the sheet");
    assert.ok(shell(s).settingsOpen(), "the sheet stays open");
    keyOn(s, preset(s, "1080p"), "z", { ctrlKey: true, shiftKey: true });
    assert.equal(s.E.state.model.design.width, 1920, "redone");
    const title = s.$("#ss-template-title");
    title.focus();
    const typed = keyOn(s, title, "z", { ctrlKey: true });
    assert.equal(typed.defaultPrevented, false, "a text field's own undo");
    assert.equal(s.E.state.model.design.width, 1920);
    // a redrawn section: focus goes back into the sheet, never to the page
    shell(s).openSettings("streamdeck");
    s.$("#ss-streamdeck-host [data-ss-fkey='sd-add']").click();
    const name = s.doc.activeElement;
    keyOn(s, s.doc.body, "z", { ctrlKey: true });
    assert.deepEqual(Object.keys(s.E.state.model.streamdeck_options.actions), []);
    assert.notEqual(s.doc.activeElement, s.doc.body);
    assert.ok(s.$("#ss-settings").contains(s.doc.activeElement));
    assert.ok(name);
    shell(s).closeSettings();
});

test("T3/T5: Stream Deck add focuses the new key's name; renaming its id keeps the card; remove moves focus on", async () => {
    const s = await blank();
    shell(s).openSettings("streamdeck");
    const host = () => s.$("#ss-streamdeck-host");
    assert.match(host().querySelector(".ss-howto").textContent, /drag Mycelian's “Template Action” onto a button/);
    assert.match(host().querySelector(".ss-howto").textContent, /Behavior tab/);
    host().querySelector("[data-ss-fkey='sd-add']").click();
    const card = host().querySelector(".ss-streamdeck-action");
    assert.equal(s.doc.activeElement, control(card, "Display name"), "straight into the new key's name");
    assert.equal(card.querySelector(".ss-sheet-tech").hasAttribute("open"), false, "ids and event names are folded away");
    const help = card.querySelectorAll(".ss-form-help").map((p) => p.textContent).join(" ");
    assert.match(help, /Stream Deck plugin/, "help is visible text, not only a tooltip");
    const idIn = control(card, "Key id");
    idIn.focus();
    setValue(s.win, idIn, "reset_key", ["change"]);
    assert.equal(host().querySelector(".ss-streamdeck-action"), card, "the card isn't redrawn, so Tab goes on to the next field");
    assert.equal(control(card, "Event name").value, "zz_reset_key", "a default event follows the id");
    assert.equal(card.getAttribute("data-action-id"), "reset_key");
    card.querySelector(".ss-binding-row__remove").click();
    await settle();
    buttonByText(s.doc.body, "Remove").click();
    await settle();
    assert.deepEqual(Object.keys(s.E.state.model.streamdeck_options.actions), [], "the renamed key is the one removed");
    assert.equal(s.doc.activeElement.getAttribute("data-ss-fkey"), "sd-add", "focus goes to Add, not the page");
    shell(s).closeSettings();
});

test("T4/T14: a new source control works without code; switching type or action drops stale settings", async () => {
    const s = await blank();
    const box = await s.add("text");
    s.E.deselectAll();
    shell(s).openSettings("sourcecontrols");
    const host = () => s.$("#ss-sourcecontrols-host");
    assert.match(host().querySelector(".ss-howto").textContent, /Source Controls tab/, "the intro stays with controls");
    host().querySelector("[data-ss-fkey='sc-add']").click();
    const dc = s.E.state.model.dynamic_controls.elements;
    assert.deepEqual(plain(dc[0]), { type: "button", id: "control_1", label: "Show or hide " + box.id, action: "element_toggle",
        button_text: "Show / hide", element_id: box.id }, "no counter: a button that shows or hides an element");
    const card = () => host().querySelector(".ss-binding-row");
    assert.equal(s.doc.activeElement, control(card(), "Label"));
    const act = control(card(), "Action");
    assert.deepEqual(act.querySelectorAll("optgroup").map((g) => g.label),
        ["In this overlay", "In Mycelian", "Advanced (needs setup or custom code)"]);
    assert.equal(act.querySelector("option[value=custom_template_action]").textContent, "Send a signal to Custom code");
    // a type change keeps focus on the Type field and drops what the old type stored
    control(card(), "Type").focus();
    setValue(s.win, control(card(), "Type"), "toggle", ["change"]);
    assert.equal(s.doc.activeElement, control(card(), "Type"), "focus follows the redrawn field");
    assert.equal(dc[0].button_text, undefined);
    setValue(s.win, control(card(), "Type"), "button", ["change"]);
    assert.equal(dc[0].button_text, "Show / hide", "VS9: back to a button, the text is the action's own again");
    setValue(s.win, control(card(), "Action"), "counter_adjust", ["change"]);
    assert.equal(dc[0].element_id, undefined, "Show/hide's element goes with it");
    assert.deepEqual([dc[0].label, dc[0].button_text], ["Counter", "Run"], "VS9: the automatic words follow the action");
    assert.equal(card().querySelector(".ss-binding-row__title").textContent, "Counter");
    setValue(s.win, control(card(), "Value"), "3", ["change"]);
    assert.deepEqual(plain(dc[0].delta), { kind: "fixed", value: 3 });
    setValue(s.win, control(card(), "Action"), "custom_template_action", ["change"]);
    assert.equal(dc[0].delta, undefined, "the counter amount goes with Adjust counter");
    assert.match(card().textContent, /Data sent with the click/);
    assert.equal(dc[0].label, "Send a signal to Custom code");
    // words you typed yourself stay
    setValue(s.win, control(card(), "Label"), "Big red button", ["input", "change"]);
    setValue(s.win, control(card(), "Button text"), "Go!", ["input", "change"]);
    setValue(s.win, control(card(), "Action"), "element_toggle", ["change"]);
    assert.deepEqual([dc[0].label, dc[0].button_text], ["Big red button", "Go!"]);
    // an emptied id keeps the old one and says so
    setValue(s.win, control(card(), "Control id"), " ", ["change"]);
    assert.equal(dc[0].id, "control_1");
    assert.match(card().querySelector(".ss-sheet-tech .ss-field-error").textContent, /keeps “control_1” for now/);
    shell(s).closeSettings();
});

test("VS9: an automatic “Show or hide …” label follows the block it shows; one you typed stays", async () => {
    const s = await blank();
    const a = await s.add("text");
    const b = await s.add("text", 50, 50);
    s.E.selectElementById(a.id);
    shell(s).openSettings("sourcecontrols");
    const host = () => s.$("#ss-sourcecontrols-host");
    host().querySelector("[data-ss-fkey='sc-add']").click();
    const dc = s.E.state.model.dynamic_controls.elements;
    const card = () => host().querySelector(".ss-binding-row");
    assert.equal(dc[0].label, "Show or hide " + a.id);
    setValue(s.win, control(card(), "Element"), b.id, ["change"]);
    assert.equal(dc[0].element_id, b.id);
    assert.equal(dc[0].label, "Show or hide " + b.id);
    assert.equal(card().querySelector(".ss-binding-row__title").textContent, "Show or hide " + b.id);
    setValue(s.win, control(card(), "Label"), "Logo", ["input", "change"]);
    setValue(s.win, control(card(), "Element"), a.id, ["change"]);
    assert.equal(dc[0].label, "Logo");
    shell(s).closeSettings();
});

test("T8/T16: the sheet's Save saves and stays open; the Share note goes once saved", async () => {
    const s = await blank();
    shell(s).openSettings("share");
    s.win.SporeStudioEditor.setCanvasSize(777, 333);
    assert.equal(s.$("#ss-share-unsaved").hidden, false);
    const save = s.$("#ss-settings-save");
    assert.match(save.textContent, /Save/);
    const n = s.saved.length;
    save.focus();
    save.click();
    await settle(20);
    assert.equal(s.saved.length, n + 1);
    assert.ok(shell(s).settingsOpen(), "Save doesn't close the sheet");
    assert.equal(s.doc.activeElement, save);
    assert.equal(s.$("#ss-share-unsaved").hidden, true, "the note goes once saved");
    shell(s).closeSettings();
});

test("T7: Template settings from the ⋯ menu gives focus back to ⋯; a press on the backdrop keeps focus", async () => {
    const s = await blank();
    const more = s.$("#ss-btn-more");
    more.click();
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Template settings")).click();
    assert.ok(shell(s).settingsOpen());
    const down = fire(s.win, s.$("#ss-settings"), "mousedown");
    assert.equal(shell(s).settingsOpen(), false);
    assert.ok(down.defaultPrevented, "the press doesn't move focus to the page");
    assert.equal(s.doc.activeElement, more);
});

test("T10/T15: summary and nav counts agree; starter-comment code is Empty; the duration shown is the one used", async () => {
    const s = await blank({ duration_seconds: 0.5,
        advanced_js: "// Place advanced custom JavaScript below.\n/* user block */\n\n" });
    const t = await s.add("text");
    t.animations.anim_in = "fade";
    t.animations.anim_in_ms = 1500;
    s.E.deselectAll();
    s.E.modelTouch();
    const row = (k) => s.$('[data-tsum-row="' + k + '"] .ss-tsum__rvalue').textContent;
    const min = s.win.SporeStudioEditor.durationInfo().min;
    assert.ok(min > 0.5);
    assert.equal(row("plays"), "Waits its turn · " + min.toFixed(1) + " s");
    assert.equal(row("code"), "Empty");
    shell(s).openSettings("general");
    const nav = (k) => s.$('.ss-sheet__count[data-count="' + k + '"]').textContent;
    assert.deepEqual([nav("streamdeck"), nav("sourcecontrols"), nav("code")], ["None", "None", "Empty"]);
    s.E.state.model.advanced_js = "// note\nsporeShow('a');\n";
    s.E.modelTouch();
    assert.equal(nav("code"), "1 line");
    shell(s).closeSettings();
    const legacy = await bootEditor({ template: "follow" });
    assert.equal(legacy.$('[data-tsum-row="plays"] .ss-tsum__rvalue').textContent, "Set in the template's own settings");
    assert.equal(legacy.$("#ss-duration-reset").hidden, true);
});

test("T15: W/H read 1e3 as 1000 and say why a size was changed; the slider scale holds while dragging", async () => {
    const s = await blank({ duration_seconds: 5 });
    setValue(s.win, s.$("#ss-canvas-w"), "1e3", ["change"]);
    assert.equal(s.E.state.model.design.width, 1000);
    setValue(s.win, s.$("#ss-canvas-w"), "10", ["change"]);
    assert.equal(s.E.state.model.design.width, 50);
    assert.match(s.toast(), /Canvas width set to 50 px/);
    assert.equal(s.$("#ss-canvas-match-root-wrap").getAttribute("data-ss-tip-side"), "below");
    const slider = s.$("#ss-duration-slider");
    setValue(s.win, slider, "30", ["input", "change"]);
    assert.equal(s.E.state.model.duration_seconds, 30);
    assert.equal(slider.max, "30", "dragging to the end doesn't rescale under the pointer");
    setValue(s.win, s.$("#ss-duration-seconds"), "45", ["change"]);
    assert.equal(slider.max, "90", "a longer typed time still grows it");
});

test("T13: canvas Transformations fold under a header; cards fold to one line; events are a searchable picker", async () => {
    const s = await blank();
    s.E.renderCanvasPanel();
    const fold = s.$("#ss-canvas-transforms .ss-pane-fold");
    assert.equal(fold.getAttribute("aria-expanded"), "false");
    assert.equal(s.$("#ss-canvas-transforms-body").hidden, true);
    assert.match(fold.textContent, /Advanced/);
    fold.click();
    assert.equal(s.$("#ss-canvas-transforms-body").hidden, false);
    buttonByText(s.$("#ss-canvas-transforms"), "+ Add transform").click();
    buttonByText(s.$("#ss-canvas-transforms"), "+ Add transform").click();
    assert.equal(s.$("#ss-canvas-transforms-body").hidden, false, "stays open while you work in it");
    assert.match(s.$("#ss-canvas-transforms .ss-pane-fold__sum").textContent, /2 active/);
    const cards = s.$$("#ss-canvas-transforms .ss-feed[data-transform-id]");
    assert.equal(cards.length, 2);
    assert.ok(cards[1].contains(s.doc.activeElement), "focus goes into the new card");
    assert.match(cards[0].querySelector(".ss-feed__summary").textContent, /Size · pick what drives it/);
    const exp = cards[0].querySelector(".ss-feed__expand");
    const body = cards[0].querySelector(".ss-feed__body");
    const was = body.hidden;
    exp.click();
    assert.equal(body.hidden, !was);
    assert.equal(exp.getAttribute("aria-expanded"), String(!body.hidden));
    // Re-read on events: one line until opened, then searchable
    const pick = cards[1].querySelector(".ss-evpick");
    const panel = pick.querySelector(".ss-evpick__panel");
    assert.equal(panel.hidden, true);
    assert.equal(pick.querySelector(".ss-evpick__chosen").textContent, "None");
    pick.querySelector(".ss-evpick__bar button").click();
    assert.equal(panel.hidden, false);
    const search = panel.querySelector("input[type=search]");
    setValue(s.win, search, "poll", ["input"]);
    const shown = panel.querySelectorAll(".ss-form-row--inline").filter((r) => !r.hidden);
    assert.ok(shown.length > 0 && shown.length < 10, "the list filters");
    setValue(s.win, shown[0].querySelector("input"), true, ["change"]);
    const rule = s.E.state.model.canvas_transforms[1];
    assert.equal(rule.source.refresh_on.length, 1);
    assert.notEqual(pick.querySelector(".ss-evpick__chosen").textContent, "None");
    // Remove: focus moves to the card that's left
    buttonByText(s.$$("#ss-canvas-transforms .ss-feed[data-transform-id]")[1], "Remove").click();
    assert.equal(s.E.state.model.canvas_transforms.length, 1);
    assert.equal(s.doc.activeElement.textContent, "Remove");
});
