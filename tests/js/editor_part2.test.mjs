// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/editor.js, part 2 (lines 3966-7826): Source Controls panel,
// animation timing and the minimum duration, widget previews on the canvas (wheel, list, now
// playing, stat card, QR, embed, confetti, poll), Data feed editors, block outputs, list/wheel
// sections, transforms and stage rendering/interactions.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain, settle, loadScript } from "./helpers/env.mjs";
import { bootEditor, blankModel, control, field, prop, buttonByText, setValue, sectionByTitle } from "./helpers/editor_env.mjs";

async function blank(extra = {}, opts = {}) {
    return bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", extra) } }, opts));
}
const pane = (s) => s.$("#ss-pane-properties");
// The Animations section lives on the Motion tab.
const motion = (s) => s.$("#ss-pane-motion");
const node = (s, el) => s.$('.ss-element[data-spore-id="' + el.id + '"]');

/* ------------------------------------------------------------------ source controls */

test("source controls: empty state, add, edit each control type and remove", async () => {
    const s = await blank();
    const host = () => s.$("#ss-sourcecontrols-host");
    s.E.renderSourceControlsPanel();
    assert.match(host().textContent, /No source controls yet/);
    const counter = await s.add("counter");
    const timer = await s.add("timer");
    s.E.state.model.dynamic_controls.elements = [];
    s.E.renderSourceControlsPanel();
    host().querySelector(".ss-btn--primary").click();
    const dc = s.E.state.model.dynamic_controls.elements;
    // a new control works without custom code: with a counter in the template, it controls that counter
    assert.deepEqual(plain(dc[0]), { type: "counter_control", id: "control_1", label: "Counter", action: "counter_adjust", target_counter_id: counter.counter.counter_id, step: 1 });
    const card = () => host().querySelector(".ss-binding-row");
    assert.equal(s.doc.activeElement, control(card(), "Label"), "focus goes to the new control's first field");
    setValue(s.win, control(card(), "Type"), "button", ["change"]);
    assert.deepEqual([dc[0].button_text, dc[0].step], ["Run", undefined], "a button gets its text back; the counter's step goes");
    setValue(s.win, control(card(), "Control id"), " reset_btn ", ["change"]);
    setValue(s.win, control(card(), "Label"), "Reset", ["change"]);
    setValue(s.win, control(card(), "Button text"), "Go", ["change"]);
    assert.equal(card().querySelector(".ss-binding-row__title").textContent, "Reset", "the card is titled by its label");
    // picking an action shows its settings straight away (no manual redraw)
    setValue(s.win, control(card(), "Action"), "element_show", ["change"]);
    const elPick = control(card(), "Element");
    assert.equal(elPick.tagName, "SELECT");
    setValue(s.win, elPick, counter.id, ["change"]);
    assert.deepEqual([dc[0].id, dc[0].label, dc[0].button_text, dc[0].action, dc[0].element_id], ["reset_btn", "Reset", "Go", "element_show", counter.id]);
    setValue(s.win, control(card(), "Action"), "counter_adjust", ["change"]);
    assert.equal(dc[0].element_id, undefined, "the element setting goes with Show element");
    setValue(s.win, control(card(), "Counter"), counter.counter.counter_id, ["change"]);
    assert.equal(control(card(), "Change").options.find((o) => o.value === "set").textContent, "Set to");
    setValue(s.win, control(card(), "Change"), "set", ["change"]);
    setValue(s.win, control(card(), "Value"), "9", ["change"]);
    assert.deepEqual([dc[0].target_counter_id, dc[0].operation, dc[0].delta.value], [counter.counter.counter_id, "set", 9]);
    // counter control picks the first counter and forces the counter_adjust action
    dc[0].target_counter_id = "";
    setValue(s.win, control(card(), "Type"), "counter_control", ["change"]);
    assert.deepEqual([dc[0].action, dc[0].target_counter_id, dc[0].step, dc[0].button_text, dc[0].operation], ["counter_adjust", counter.counter.counter_id, 1, undefined, undefined]);
    setValue(s.win, control(card(), "Default step"), "0", ["change"]);
    assert.equal(dc[0].step, 1);
    setValue(s.win, control(card(), "Default step"), "4", ["change"]);
    setValue(s.win, control(card(), "Counter"), "", ["change"]);
    assert.deepEqual([dc[0].step, dc[0].target_counter_id], [4, ""]);
    setValue(s.win, control(card(), "Type"), "timer_control", ["change"]);
    assert.deepEqual([dc[0].action, dc[0].target_timer_id, dc[0].step], ["timer_control", timer.id, undefined]);
    setValue(s.win, control(card(), "Timer"), "", ["change"]);
    assert.equal(dc[0].target_timer_id, "");
    setValue(s.win, control(card(), "Type"), "slider", ["change"]);
    assert.ok((control(card(), "Button text")) === null);
    dc.push({ type: "counter_control", step: 0 }, { type: "timer_control" });
    s.E.renderSourceControlsPanel();
    assert.equal(dc[1].step, 1);
    assert.equal(dc[2].action, "timer_control");
    card().querySelector(".ss-binding-row__head .ss-binding-row__remove").click();
    await settle();
    assert.equal(dc.length, 3, "removing asks first");
    buttonByText(s.doc.body, "Remove").click();
    await settle();
    assert.equal(dc.length, 2);
    assert.equal(s.E.nextControlId([{ id: "control_2" }, {}]), "control_3");
    assert.equal(s.E.nextControlId(null), "control_1");
    const m = { dynamic_controls: { elements: "x" } };
    s.E.ensureDynamicControls(m);
    assert.deepEqual(plain(m.dynamic_controls.elements), []);
});

test("source controls: every action's settings are editable; sliders get min, max and step", async () => {
    const s = await blank();
    const host = () => s.$("#ss-sourcecontrols-host");
    const dc = s.E.state.model.dynamic_controls.elements;
    dc.push({ type: "button", id: "b1", label: "B", action: "twitch_api_request" });
    s.E.renderSourceControlsPanel();
    const card = () => host().querySelector(".ss-binding-row");
    setValue(s.win, control(card(), "Endpoint URL"), " https://api.twitch.tv/helix/users ", ["change"]);
    setValue(s.win, control(card(), "HTTP method"), "POST", ["change"]);
    assert.deepEqual([dc[0].endpoint, dc[0].method], ["https://api.twitch.tv/helix/users", "POST"]);
    setValue(s.win, control(card(), "Action"), "websocket_emit", ["change"]);
    setValue(s.win, control(card(), "Event name"), "my_event", ["change"]);
    const pj = control(card(), "Data (JSON)");
    setValue(s.win, pj, "[1]", ["change"]);
    assert.equal(dc[0].payload, undefined, "a non-object payload is refused");
    assert.equal(pj.getAttribute("aria-invalid"), "true");
    assert.match(card().querySelectorAll(".ss-field-error").find((e) => !e.hidden).textContent, /JSON object/);
    setValue(s.win, pj, '{"a": 1}', ["change"]);
    assert.deepEqual(plain(dc[0].payload), { a: 1 });
    s.E.state.model.streamdeck_options = { actions: { go: { name: "Go live", event: "x_go" }, brb: { name: "Be right back" } } };
    setValue(s.win, control(card(), "Action"), "streamdeck_forward", ["change"]);
    // "Press a Stream Deck key" picks one of this template's keys by name (not "Action name").
    const sdSel = control(card(), "Stream Deck key");
    assert.equal(sdSel.tagName, "SELECT");
    assert.deepEqual(Array.from(sdSel.options).map((o) => o.textContent), ["Choose a Stream Deck key…", "Be right back", "Go live"]);
    setValue(s.win, sdSel, "go", ["change"]);
    assert.equal(dc[0].action_name, "go");
    dc[0].action_name = "Be right back";   // an older control typed the key's name
    s.E.renderSourceControlsPanel();
    assert.equal(control(card(), "Stream Deck key").value, "brb");
    dc[0].action_name = "gone";
    s.E.renderSourceControlsPanel();
    const goneSel = control(card(), "Stream Deck key");
    assert.equal(goneSel.options[goneSel.selectedIndex].textContent, "A removed Stream Deck key");
    setValue(s.win, goneSel, "go", ["change"]);
    assert.equal(dc[0].payload, undefined, "the custom event's payload goes with its action");
    setValue(s.win, control(card(), "Action"), "custom_template_action", ["change"]);
    setValue(s.win, control(card(), "Data (JSON)"), '{"x": "y"}', ["change"]);
    assert.deepEqual(plain(dc[0].data), { x: "y" }, "custom events send the control's data");
    setValue(s.win, control(card(), "Data (JSON)"), "", ["change"]);
    assert.equal(dc[0].data, undefined);
    // a removed element stays visible as missing instead of silently showing another one
    setValue(s.win, control(card(), "Action"), "element_toggle", ["change"]);
    dc[0].element_id = "gone";
    s.E.renderSourceControlsPanel();
    const pick = control(card(), "Element");
    assert.equal(pick.value, "gone");
    assert.match(pick.options[pick.selectedIndex].textContent, /not in this template/);
    // slider range
    setValue(s.win, control(card(), "Type"), "slider", ["change"]);
    setValue(s.win, control(card(), "Minimum"), "5", ["change"]);
    setValue(s.win, control(card(), "Maximum"), "50", ["change"]);
    setValue(s.win, control(card(), "Step"), "0.5", ["change"]);
    assert.deepEqual([dc[0].min, dc[0].max, dc[0].step], [5, 50, 0.5]);
    setValue(s.win, control(card(), "Step"), "0", ["change"]);
    setValue(s.win, control(card(), "Maximum"), "", ["change"]);
    assert.deepEqual([dc[0].step, dc[0].max], [undefined, undefined]);
    setValue(s.win, control(card(), "Type"), "number_input", ["change"]);
    assert.equal(control(card(), "Maximum").placeholder, "999999");
});

test("source controls: type changes are undoable; Select is no longer offered but old ones load", async () => {
    const s = await blank();
    const dc = () => s.E.state.model.dynamic_controls.elements;
    dc().push({ type: "button", id: "b1", label: "B", action: "pause_alerts" });
    s.E.pushHistory();
    s.E.renderSourceControlsPanel();
    const card = () => s.$("#ss-sourcecontrols-host .ss-binding-row");
    const typeSel = control(card(), "Type");
    assert.ok(!typeSel.options.some((o) => o.value === "select"));
    setValue(s.win, typeSel, "toggle", ["change"]);
    assert.equal(dc()[0].type, "toggle");
    s.E.undo();
    assert.equal(dc()[0].type, "button", "Undo restores the type");
    // a timer control turned into a button gets a real action that works without custom code
    dc()[0] = { type: "timer_control", id: "t1", action: "timer_control", target_timer_id: "x" };
    s.E.renderSourceControlsPanel();
    setValue(s.win, control(card(), "Type"), "button", ["change"]);
    // VS9: its button text and (empty) label follow the new action
    assert.deepEqual([dc()[0].action, dc()[0].target_timer_id, dc()[0].button_text], ["element_toggle", undefined, "Show / hide"]);
    assert.match(dc()[0].label, /^Show or hide/);
    dc()[0] = { type: "select", id: "old", label: "Old", action: "go" };
    s.E.renderSourceControlsPanel();
    const old = control(card(), "Type");
    assert.equal(old.value, "select");
    assert.match(old.options[old.selectedIndex].textContent, /no longer supported/);
    const act = control(card(), "Action");
    assert.equal(act.value, "go");
    assert.match(act.options[act.selectedIndex].textContent, /custom/);
});

test("source controls: control ids are cleaned, must be unique and can't be empty", async () => {
    const s = await blank();
    const dc = s.E.state.model.dynamic_controls.elements;
    dc.push({ type: "button", id: "a", label: "A", action: "pause_alerts" }, { type: "button", id: "b", label: "B", action: "pause_alerts" });
    s.E.renderSourceControlsPanel();
    const cards = () => s.$("#ss-sourcecontrols-host").querySelectorAll(".ss-binding-row");
    const idIn = () => control(cards()[1], "Control id");
    const err = () => cards()[1].querySelector(".ss-field-error");
    setValue(s.win, idIn(), "a", ["change"]);
    assert.equal(dc[1].id, "b", "a taken id is refused");
    assert.match(err().textContent, /already uses “a”/);
    assert.equal(err().hidden, false);
    assert.equal(idIn().getAttribute("aria-invalid"), "true");
    setValue(s.win, idIn(), "  ", ["change"]);
    assert.equal(dc[1].id, "b");
    assert.match(err().textContent, /Give this control an id/);
    setValue(s.win, idIn(), " my button! ", ["change"]);
    assert.equal(dc[1].id, "my_button");
    assert.equal(idIn().value, "my_button");
    assert.equal(err().hidden, true);
    assert.equal(idIn().getAttribute("aria-invalid"), null);
    // a model that already has a duplicate or empty id says so when shown
    dc[1].id = "a";
    dc.push({ type: "button", label: "C", action: "pause_alerts" });
    s.E.renderSourceControlsPanel();
    assert.match(cards()[1].querySelector(".ss-field-error").textContent, /already uses/);
    assert.match(cards()[2].querySelector(".ss-field-error").textContent, /Give this control an id/);
    assert.equal(s.E.slugifyControlId(null), "");
    assert.equal(s.E.controlIdProblem("z", {}, null), "");
});

test("source controls without counters or timers, and for legacy templates", async () => {
    const s = await blank();
    s.E.state.model.dynamic_controls = { elements: [{ type: "counter_control" }, { type: "timer_control" }] };
    s.E.renderSourceControlsPanel();
    assert.ok(s.$("#ss-sourcecontrols-host").textContent.includes("(no counters in template)"));
    assert.ok(s.$("#ss-sourcecontrols-host").textContent.includes("(no timers in template)"));
    const legacy = await bootEditor({ template: "follow" });
    legacy.E.renderSourceControlsPanel();
    assert.match(legacy.$("#ss-sourcecontrols-host").textContent, /available for Spore Studio templates/);
});

/* ------------------------------------------------------------------ timing */

test("animation defaults and timeline arithmetic (mirrors timing.py)", async () => {
    const { E } = await blank();
    const el = { animations: { anim_in: "fade" } };
    E.ensureElementAnimations(el);
    // anim_chain and transforms too (CV7): the inspector edits them in place, and filling them in
    // on render left Undo back to the loaded state saying "Unsaved changes".
    assert.deepEqual(plain(el.animations), { anim_in: "fade", anim_out: "none", anim_in_ms: 300, anim_out_ms: 300, anim_delay_ms: 0, anim_easing: "ease-out", anim_chain: [] });
    assert.deepEqual(plain(el.transforms), []);
    E.ensureElementAnimations(null);
    assert.equal(E._animMsForType("none", 500), 0);
    assert.equal(E._animMsForType("fade", "x"), 300);
    assert.equal(E._animMsForType("fade", -5), 0);
    assert.equal(E._bindingStepMs("show_for", { seconds: 2 }, { animations: { anim_in: "fade", anim_out: "zoom", anim_delay_ms: 2500, anim_in_ms: 200, anim_out_ms: 400 } }), 2700 + 400);
    // Unset or "motion" = the Motion tab; none there = no animation time (BH4).
    assert.equal(E._bindingStepMs("show_for", { seconds: 2, anim_in: "motion" }, { animations: { anim_delay_ms: 2500, anim_in_ms: 200 } }), 2500);
    assert.equal(E._bindingStepMs("show_for", { seconds: "x", anim_in: "none", anim_out: "none" }, null), 5000);
    assert.equal(E._bindingStepMs("show_for", { seconds: -3, anim_in: "fade", anim_out: "fade" }, { animations: { anim_delay_ms: "x" } }), 600);
    assert.equal(E._bindingStepMs("flash_class", { duration_ms: "250" }), 250);
    assert.equal(E._bindingStepMs("flash_class", {}), 420);
    assert.equal(E._bindingStepMs("set_text"), 0);
    assert.equal(E._bindingChainMs(null), 0);
    assert.equal(E._bindingChainMs({ action: "flash_class", args: { duration_ms: 100 }, chain: [null, { delay_ms: 1000, action: "flash_class", args: { duration_ms: 200 } }, { delay_ms: "x" }, { delay_ms: -5, action: "set_text" }] }), 1200);
    assert.equal(E.elementTimelineMs(null), 0);
    assert.equal(E.elementTimelineMs({ animations: { anim_in: "fade", anim_in_ms: 100, anim_out: "fade", anim_out_ms: 200, anim_delay_ms: 50 } }), 350);
    assert.equal(E.elementTimelineMs({ type: "audio", props: { fade_in_ms: 1000, fade_out_ms: "x" } }), 1000);
    assert.equal(E.elementTimelineMs({ type: "video", props: { audio_fade_in_ms: "x", audio_fade_out_ms: 700 } }), 700);
    assert.equal(E.elementTimelineMs({ animations: { anim_out: "fade" }, bindings: [{ action: "show_for", args: { seconds: 8 } }] }), 8300);
    assert.equal(E.elementTimelineMs({ bindings: [{ action: "show_for", args: { seconds: 8 } }] }), 8000, "no Motion exit");
    // Nothing timed: no minimum (0.1s), the 5s default is not a floor.
    assert.equal(E.computeMinDurationSeconds(null), 0.1);
    assert.equal(E.computeMinDurationSeconds({ elements: [] }), 0.1);
    assert.equal(E.computeMinDurationSeconds({ elements: [{ type: "audio", props: { fade_in_ms: 900000 } }] }), 600, "capped at the 600s maximum");
    assert.equal(E.durationResetSeconds({ elements: [] }), 5);
    assert.equal(E.durationResetSeconds({ elements: [{ bindings: [{ action: "show_for", args: { seconds: 8, anim_out: "fade" } }] }] }), 8.3);
    assert.equal(E.computeMinDurationSeconds({ elements: [{ bindings: [{ action: "show_for", args: { seconds: 8, anim_out: "fade" } }] }] }), 8.3);
    assert.equal(E.computeMinDurationSeconds({ elements: [{ bindings: [{ action: "flash_class", args: { duration_ms: 10 } }] }] }), 0.1);
});

test("then-play chain: timing mirrors timing.py and the Animations section edits it", async () => {
    const s = await blank();
    const E = s.E;
    const anims = { anim_in: "bounce", anim_in_ms: 300, anim_out: "blur", anim_out_ms: 200,
        anim_chain: [{ effect: "tada", ms: 500 }, { effect: "pulse" }, { effect: "x", ms: 9 }] };
    assert.deepEqual(plain(E.animChainSteps(anims)), [{ effect: "tada", ms: 500 }, { effect: "pulse", ms: 600 }]);
    assert.equal(E.elementTimelineMs({ animations: anims }), 1600);
    assert.equal(E.elementTimelineMs({ animations: Object.assign({}, anims, { anim_chain_loop: true }) }), 500);

    const el = await s.add("text");
    E.state.selectedId = el.id;
    E.renderAll();
    const sec = collapse(motion(s), "Animations");
    assert.ok(sec);
    buttonByText(sec, "+ Add effect").click();
    buttonByText(sec, "+ Add effect").click();
    assert.deepEqual(plain(el.animations.anim_chain), [{ effect: "pulse", ms: 600 }, { effect: "pulse", ms: 600 }]);
    const rows = () => collapse(motion(s), "Animations").querySelectorAll(".ss-anim-chain-row");
    setValue(s.win, rows()[1].querySelector("select"), "glow");
    setValue(s.win, rows()[1].querySelector("input"), "99999");
    assert.deepEqual(plain(el.animations.anim_chain[1]), { effect: "glow", ms: 60000 });
    rows()[0].querySelector(".ss-anim-chain-del").click();
    assert.deepEqual(plain(el.animations.anim_chain), [{ effect: "glow", ms: 60000 }]);
    // Focus goes to the × of the row that took its place (VI3), then to + Add effect.
    assert.equal(s.doc.activeElement, rows()[0].querySelector(".ss-anim-chain-del"));
    rows()[0].querySelector(".ss-anim-chain-del").click();
    assert.equal(s.doc.activeElement.textContent, "+ Add effect");
    buttonByText(collapse(motion(s), "Animations"), "+ Add effect").click();
    el.animations.anim_chain[0].effect = "glow";
    el.animations.anim_chain[0].ms = 60000;
    const anim = collapse(motion(s), "Animations");
    const sel = anim.querySelectorAll("select").find((x) => x.querySelectorAll("option").some((o) => o.value === "typewriter"));
    assert.ok(sel, "entrance offers the new types");
    buttonByText(anim, "\u25b6 Preview").click();  // no entrance/exit: plays the effect on the canvas node
    assert.ok(node(s, el).classList.contains("spore-emph-glow"));
});

test("duration: user choice is kept, the minimum comes from the layout and is shown on the Canvas tab", async () => {
    const s = await blank({ duration_seconds: 3 });
    const t = await s.add("text");
    t.animations.anim_out = "fade";
    t.bindings.push({ action: "show_for", args: { seconds: 8 } });
    s.E.refreshDurationCanvasUi();
    assert.equal(s.$("#ss-duration-min-label").textContent, "At least 8.3 s, so every animation can finish.");
    assert.equal(s.$("#ss-duration-seconds").value, "8.3");
    assert.equal(s.$("#ss-duration-seconds").min, "8.3");
    assert.equal(s.E.state.model.duration_seconds, 3, "stored choice untouched");
    const m = { elements: [] };
    s.E.syncDurationWithLayout(m);
    assert.equal(m.duration_seconds, 5);
    assert.equal(s.E.syncDurationWithLayout({ legacy: true }), undefined);
    s.E.state.model.queued = true;
    s.E.refreshDurationCanvasUi();
    assert.equal(s.$("#ss-queued").checked, true);
});

test("expose defaults and the 'Show in Source Settings' toggle on property rows", async () => {
    const s = await blank();
    const el = { type: "text", source_settings_expose: { color: false } };
    s.E.ensureElementExposeDefaults(el);
    assert.equal(el.source_settings_expose.color, false);
    assert.equal(el.source_settings_expose.font_size, true);
    s.E.ensureElementExposeDefaults({ legacy_field: "x" });
    s.E.ensureElementExposeDefaults(null);
    const bare = { type: "text" };
    s.E.ensureElementExposeDefaults(bare);
    assert.equal(bare.source_settings_expose.text, true);
    const t = await s.add("timer");
    const row = prop(pane(s), "Mode");
    setValue(s.win, row.expose, false, ["change"]);
    assert.equal(t.source_settings_expose.mode, false);
    const w = s.E.formRowPropWithExpose({ type: "text", source_settings_expose: null, legacy_field: "x" }, "color", "Label", s.E.buildToggle(true).wrap, "tip");
    assert.ok(w.classList.contains("ss-form-prop--inline-control"));
    // both checkboxes have a name: the expose box its own, the control the row's label
    assert.equal(w.querySelector(".ss-form-prop__expose input").getAttribute("aria-label"), "Show Label in Source Settings");
    const ctl = w.querySelector(".ss-toggle input");
    assert.ok(ctl.getAttribute("aria-labelledby"));
    assert.equal(ctl.getAttribute("aria-labelledby"), w.querySelector(".ss-form-prop__label").getAttribute("id"));
    const legacy = await bootEditor({ template: "follow" });
    const e2 = { type: "text" };
    legacy.E.ensureElementExposeDefaults(e2);
    assert.equal(e2.source_settings_expose, undefined, "legacy templates keep their own settings");
});

test("the 'Show in Source Settings' chip only appears on props the exporter writes", async () => {
    const s = await blank();
    const c = await s.add("clock");
    // Clock format is exported (PA7); timezone and V-align have no Source Settings field.
    assert.ok(prop(pane(s), "Format").expose);
    assert.ok(prop(pane(s), "Color").expose);
    assert.equal(prop(pane(s), "Timezone").expose, null);
    assert.equal(prop(pane(s), "Vertical align").expose, null);
    assert.equal(s.E.exposeChipAllowed(c, "timezone"), false);
    assert.equal(s.E.exposeChipAllowed({ type: "poll" }, "show_rank"), true);
    assert.equal(s.E.exposeChipAllowed({ type: "text" }, "accent_color"), true);
    // Without the exporter's list every chip shows.
    const old = await blank({}, { routes: [["/api/spore-studio/style-rules", { status: 500, body: { error: "x" } }]] });
    await old.add("clock");
    assert.ok(prop(pane(old), "Timezone").expose);
});

/* ------------------------------------------------------------------ wheel & widget previews */

test("wheel defaults, text colour, SVG, pointer and result label placement", async () => {
    const s = await blank();
    const E = s.E;
    const w = { type: "wheel", props: { spin_ms: 100 } };
    E.ensureWheelDefaults(w);
    assert.equal(w.props.spin_ms, 100);
    assert.equal(w.props.easing, "ease-out");
    assert.equal(w.wheel_segments.length, 4);
    E.ensureWheelDefaults({ type: "text" });
    const sc = { type: "stat_card" };
    E.ensureStatCardDefaults(sc);
    assert.deepEqual(plain(sc.stat_source), { kind: "data_source", source: "stats", source_id: "total_bits" });
    E.ensureStatCardDefaults({ type: "text" });
    assert.equal(E.wheelTextColor("#fff"), "#111111");
    assert.equal(E.wheelTextColor("#202020"), "#ffffff");
    assert.equal(E.wheelTextColor("blue"), "#ffffff");
    const one = E.wheelPreviewSvg([{ label: "Solo", color: "#fff" }]);
    assert.ok(one.includes('<circle r="100" fill="#fff"/>'));
    const many = E.wheelPreviewSvg([{ label: "A label longer than sixteen", color: '#1"' }, {}, null]);
    assert.ok(many.includes("A label longer …"));
    assert.ok(many.includes('fill="#1&quot;"'));
    assert.ok(E.wheelPointerMarkup().startsWith("<svg"));
    const p = s.doc.createElement("div");
    for (const [pos, tr] of [["bottom", "translateX(-50%) rotate(180deg)"], ["left", "translateY(-50%) rotate(-90deg)"], ["right", "translateY(-50%) rotate(90deg)"], ["top", "translateX(-50%)"]]) {
        E.placeWheelPointer(p, pos);
        assert.equal(p.style.transform, tr);
    }
    const l = s.doc.createElement("div");
    for (const [place, key, val] of [["center", "top", "50%"], ["top", "top", "28%"], ["above", "bottom", "100%"], ["below", "top", "100%"], [undefined, "bottom", "8px"]]) {
        E.placeWheelResultLabel(l, { result_place: place, result_bold: true, result_font_size: 20 });
        assert.equal(l.style[key], val, String(place));
    }
    assert.deepEqual([l.style.fontWeight, l.style.fontSize, l.style.fontFamily, l.style.color], ["700", "20px", "Arial", "#ffffff"]);
});

test("widget previews paint sample content on the canvas", async () => {
    const s = await blank();
    const E = s.E;
    assert.equal(E.previewFillTokens("{username} gave {amount} {unknown}", { amount: 9 }), "viewer_one gave 9 unknown");
    const list = await s.add("list", 0, 0, { newest: "bottom", max_items: 2, row_gap: "", row_background: "red", row_padding: 3, row_radius: 4, row_template: "{username}: {value}" });
    assert.equal(list.data_feed[0].value.text, "{username}: {value}", "its rule says the same");
    const rows = node(s, list).querySelectorAll("div").filter((d) => !d.className);
    assert.deepEqual(rows.slice(0, 2).map((r) => r.textContent), ["viewer_two: 250", "viewer_one: 100"]);
    assert.deepEqual([rows[0].style.marginBottom, rows[0].style.background, rows[0].style.padding, rows[0].style.borderRadius], ["4px", "red", "3px", "4px"]);
    const np = await s.add("now_playing", 0, 0, { layout: "stack", show_artist: false });
    assert.equal(node(s, np).style.flexDirection, "column");
    assert.ok(node(s, np).textContent.includes("Song title"));
    assert.ok(!node(s, np).textContent.includes("Artist name"));
    const np2 = await s.add("now_playing", 0, 0, { show_art: false, show_title: false, show_progress: false });
    assert.equal(node(s, np2).textContent.includes("♫"), false);
    const wheel = await s.add("wheel", 0, 0, { show_result: true, result_format: "Won: {label}" });
    assert.ok(node(s, wheel).querySelector("svg"));
    assert.ok(node(s, wheel).textContent.includes("Won: One"));
    const wheel2 = await s.add("wheel", 0, 0, { show_result: false });
    assert.equal(node(s, wheel2).children.filter((c) => c.textContent === "One").length, 0, "no result label");
    assert.equal(node(s, wheel).children.filter((c) => c.textContent === "Won: One").length, 1);
    const qrNoLib = await s.add("qr", 0, 0, { text: "https://x" });
    assert.ok(node(s, qrNoLib).textContent.includes("https://x"), "no qrcode library: text fallback");
    loadScript(s.win, "assets/default_assets/spore_studio/qrcode.js", { expose: false });
    const qr = await s.add("qr", 0, 0, { text: "https://y", foreground: "#ff0000", background_color: "#00ff00" });
    assert.ok(node(s, qr).querySelector("svg"));
    assert.ok(node(s, qr).innerHTML.includes('fill="#ff0000"'));
    s.win.qrcode = () => { throw new Error("too long"); };
    const qrBad = await s.add("qr", 0, 0, { text: "" });
    assert.ok(node(s, qrBad).textContent.includes("QR"));
    const embed = await s.add("embed", 0, 0, { url: "" });
    assert.ok(node(s, embed).textContent.includes("(embed)"));
    const confetti = await s.add("confetti", 0, 0, { colors: "", particle_count: 40, particle_size: 0 });
    assert.equal(node(s, confetti).querySelectorAll("i").length, 12);
    assert.ok(node(s, confetti).textContent.includes("Confetti"));
});

test("stat card previews: counters, live session stats, config and string sources", async () => {
    const s = await blank();
    const E = s.E;
    const c = await s.add("counter");
    c.counter.initial_value = 42;
    const card = await s.add("stat_card", 0, 0, { icon: "★", label: "Subs", format: "{value} subs" });
    const valueSpec = E.statCardValueSpec(card);
    assert.equal(valueSpec.source, "stats");
    assert.match(node(s, card).textContent, /1,500 subs/, "sample value before stats arrive");
    const spec = card.data_feed[0].source.value;
    spec.source = "counter"; spec.source_id = c.counter.counter_id;
    assert.equal(E.statCardPreviewValue(card), "42");
    spec.source_id = "";
    assert.equal(E.statCardPreviewValue(card), "(pick a counter)");
    spec.source = "stats"; spec.source_id = "";
    assert.equal(E.statCardPreviewValue(card), "(pick a statistic)");
    spec.source_id = "unknown_stat";
    assert.equal(E.statCardPreviewValue(card), "123");
    for (const src of ["config", "runtime", "twitch"]) {
        spec.source = src;
        assert.equal(E.statCardPreviewValue(card), "(live value)");
    }
    E.state.dataSources = { sources: [{ id: "alert.username", value_type: "string", label: "Username" }, { id: "alert.amount" }] };
    spec.source = "alert.username";
    assert.equal(E.statCardPreviewValue(card), "Username");
    spec.source = "alert.amount";
    assert.equal(E.statCardPreviewValue(card), "123");
    card.data_feed = [];
    card.stat_source = { source: "stats", source_id: "follows" };
    assert.equal(E.statCardValueSpec(card), card.stat_source);
    assert.equal(E.formatPreviewNumber("1234"), "1,234");
    assert.equal(E.formatPreviewNumber("abc"), "abc");
    assert.equal(E.hasStatCards(), true);
});

test("refreshEditorStats asks the socket for session stats once per 10s and repaints stat cards", async () => {
    const s = await blank();
    const card = await s.add("stat_card", 0, 0, { format: "{value}" });
    card.data_feed[0].source.value = { source: "stats", source_id: "follows" };
    const sock = s.win.io("x");
    s.E.state.socket = sock;
    s.E.__eval("editorStats.fetchedAt = 0");
    s.E.refreshEditorStats();
    const req = sock.emitted.find((e) => e[0] === "get_data");
    assert.deepEqual(plain(req[1].path), "statistics/session");
    s.E.refreshEditorStats();
    assert.equal(sock.emitted.filter((e) => e[0] === "get_data").length, 1, "one request in flight");
    sock._recv("get_data", { request_id: "other" });
    sock._recv("get_data", null);
    sock._recv("get_data", { request_id: req[1].request_id, data: { follows: 77 } });
    assert.equal(node(s, card).textContent.includes("77"), true);
    assert.equal(s.E.statCardPreviewValue(card), "77");
    card.data_feed[0].source.value.source_id = "raids";
    assert.equal(s.E.statCardPreviewValue(card), "—", "stats loaded but this key is missing");
    s.clock.tick(10000);
    s.E.__eval("editorStats.inFlight = false");
    s.E.refreshEditorStats();
    const req2 = sock.emitted.filter((e) => e[0] === "get_data").at(-1);
    sock._recv("get_data", { request_id: req2[1].request_id, error: "x" });
    s.clock.tick(10000);
    s.E.refreshEditorStats();
    sock.off = () => { throw new Error("closed"); };
    s.clock.tick(6000);
    s.E.state.socket = null;
    s.E.refreshEditorStats();
});

test("poll previews: idle, open with timer and leader, ended winner-only, cards and rotator", async () => {
    const s = await blank();
    const E = s.E;
    const poll = await s.add("poll", 0, 0, { title: "Vote!", show_rank: true, max_items: 2, rotator_enabled: true, rotator_animation: "fade", rotator_animation_ms: -1, border_width: 2 });
    const n = node(s, poll);
    // No poll options yet: a sample poll (open and timed) shows, and its tooltip says so.
    assert.ok(n.textContent.includes("Pizza"));
    assert.match(n.title, /^Sample poll/);
    assert.equal(n.querySelector(".spore-poll-chip").textContent, "01:15");
    assert.equal(n.querySelector(".spore-poll-timer").hidden, false);
    assert.equal(n.querySelector(".spore-poll-timer-fill").style.width, "62.5%");
    const bucket = E.pollPreviewBucket(poll.id);
    assert.equal(E.pollPreviewBucket(poll.id), bucket);
    const now = s.win.Date.now() / 1000;
    bucket.data = { status: "open", ends_at: now + 75, duration_seconds: 150, total_votes: 1, options: [
        { id: 1, name: "Red", keyword: "r", votes: 5, percent: 50 }, { id: 2, name: "Blue", votes: 3, percent: 30 }, { id: 3, name: "Green", votes: 2, percent: 20 }] };
    n._rect = { width: 480, height: 640 };
    E.paintPollPreview(n, poll, bucket, false);
    assert.equal(n.querySelector(".spore-poll-chip").textContent, "01:15");
    assert.equal(n.title, "Live poll for this template.");
    assert.equal(n.querySelector(".spore-poll-timer-fill").style.width, "50%");
    assert.equal(n.querySelector(".spore-poll-total").textContent, "1 vote");
    assert.ok(n.querySelector(".spore-poll-option.is-leader"));
    assert.equal(n.querySelectorAll(".spore-poll-option").length, 2, "max 2 per page");
    assert.equal(n.querySelector(".spore-poll-rank").textContent, "1");
    assert.equal(n.style.border, "2px solid rgba(255,255,255,0.12)");
    bucket.page = 1;
    E.paintPollPreview(n, poll, bucket, true);
    assert.equal(n.querySelector(".spore-poll-page:not([style*='absolute']) .spore-poll-name") && n.querySelectorAll(".spore-poll-name").map((x) => x.textContent).includes("Green"), true);
    s.clock.tick(500);
    s.clock.tick(1000);
    E.tickPollPreviewClock(n, poll, bucket);
    assert.match(n.querySelector(".spore-poll-chip").textContent, /^01:1\d$/);
    E.tickPollPreviewClock(null, poll, bucket);
    E.tickPollPreviewClock(n, poll, { data: { status: "ended" } });
    poll.props.winner_mode = "winner_only";
    poll.props.style = "cards";
    poll.props.show_total = "no";
    bucket.data = { status: "ended", options: [{ id: 1, name: "Red", votes: 5, winner: true }, { id: 2, name: "Blue", votes: 3 }] };
    E.paintPollPreview(n, poll, bucket, false);
    assert.equal(n.querySelector(".spore-poll-chip").textContent, "Poll closed");
    assert.deepEqual(n.querySelectorAll(".spore-poll-name").map((x) => x.textContent), ["Red"]);
    assert.ok(n.classList.contains("is-style-cards"));
    assert.ok(n.querySelector(".spore-poll-page.is-horizontal"));
    assert.equal(n.querySelector(".spore-poll-foot").hidden, true);
    poll.props.display_mode = "text";
    poll.props.style = "bars";
    poll.props.show_counts = false;
    poll.props.show_percent = false;
    poll.props.winner_effect = "none";
    bucket.data = { status: "open", permanent: true, options: [{ id: 1, name: "X", votes: 0 }] };
    E.paintPollPreview(n, poll, bucket, false);
    assert.equal(n.querySelector(".spore-poll-chip").textContent, "Live");
    assert.ok((n.querySelector(".spore-poll-bar")) === null);
    assert.ok((n.querySelector(".spore-poll-meta")) === null);
    assert.equal(E.pollPreviewRemaining(null), null);
    assert.deepEqual([59.2, 3725].map(E.pollPreviewClockText), ["01:00", "1:02:05"]);
    assert.deepEqual([E.pollPreviewOn(null, true), E.pollPreviewOn("off", true), E.pollPreviewOn("yes", false), E.pollPreviewOn(0, true)], [true, false, true, false]);
});

test("accent preview markup and buildChoiceSelect", async () => {
    const s = await blank();
    assert.equal(s.E.accentPreviewHtml("a [[<b>]]"), '<span class="spore-accent-line">a <span class="spore-accent">&lt;b&gt;</span></span>');
    const got = [];
    const sel = s.E.buildChoiceSelect("zz", [{ id: "a", label: "A" }, { id: "b" }], (v) => got.push(v));
    assert.deepEqual(sel.options.map((o) => o.value), ["a", "b", "zz"]);
    assert.equal(sel.value, "zz");
    setValue(s.win, sel, "b", ["change"]);
    assert.deepEqual(got, ["b"]);
    assert.equal(s.E.buildChoiceSelect("", [{ id: "a" }], () => {}).options.length, 1);
});

/* ------------------------------------------------------------------ data feeds: model */

function collapse(root, title) {
    const sum = root.querySelectorAll("summary.ss-collapse__summary").find((x) => x.dataset.section === title);
    return sum ? sum.parentNode.querySelector(".ss-collapse__body") : null;
}
// Rules (feeds) are listed on the Behavior tab.
const rulesHost = (s) => s.$("#ss-bindings-host");
const feedCard = (s, i = 0) => rulesHost(s).querySelectorAll(".ss-rules > .ss-feed")[i];

test("feed field helpers: enum fields, rule values, rows, sample data and inputs", async () => {
    const s = await blank();
    const E = s.E;
    const fields = [{ key: "alert_type", examples: ["sub"] }, { key: "tier", examples: ["1000"] }, { key: "platform", examples: ["twitch", "youtube"] }, { key: "list", type: "array", examples: ["a"] }, { key: "x" }];
    assert.deepEqual(E.feedEnumFields(fields).map((f) => f.key), ["platform"]);
    assert.equal(E.feedHasKey(fields, "tier"), true);
    assert.equal(E.feedHasKey(null, "tier"), false);
    const filters = { rules: [{ field: "platform", value: "twitch" }, { field: "other", op: "gt", value: 1 }, { field: "n", value: null }] };
    assert.equal(E.feedRuleValue(filters, "platform"), "twitch");
    assert.equal(E.feedRuleValue(filters, "n"), "");
    assert.equal(E.feedRuleValue({}, "x"), "");
    E.feedSetEnumRule(filters, "platform", "youtube");
    assert.deepEqual(plain(filters.rules.filter((r) => r.field === "platform")), [{ field: "platform", op: "eq", value: "youtube" }]);
    E.feedSetEnumRule(filters, "platform", "");
    assert.equal(filters.rules.some((r) => r.field === "platform"), false);
    E.feedSetEnumRule({}, "a", "b");
    assert.deepEqual(plain(E.feedFieldRows([{ key: "a", label: "A" }, { key: "b" }], "(none)")), [{ id: "", label: "(none)" }, { id: "a", label: "A" }, { id: "b", label: "b" }]);
    assert.deepEqual(plain(E.feedSampleData([{ key: "n", type: "number", examples: ["x"] }, { key: "m", type: "number", examples: [5] }, { key: "b", type: "boolean", examples: ["false"] }, { key: "c", type: "boolean" }, { key: "s", label: "Name" }, { key: "t", examples: ["hi"] }, { key: "arr", type: "array" }, { key: "username", label: "Username" }])),
        { n: 1, m: 5, b: false, c: true, s: "sample", t: "hi", username: "StreamFan42" }, "sample words, not the field names (BH16)");
    const plainInput = E.feedFieldInput([], "v", () => {}, "ph");
    assert.equal(plainInput.tagName, "INPUT");
    assert.equal(plainInput.placeholder, "ph");
    const withList = E.feedFieldInput([{ key: "a", label: "A" }], "", () => {});
    assert.ok(withList.querySelector("datalist option[value=a]"));
    assert.equal(withList.querySelector("input").getAttribute("list"), withList.querySelector("datalist").id);
    const got = [];
    const row = E.feedNumberRow("N", null, (n) => got.push(n), "tip", 2);
    setValue(s.win, row.querySelector("input"), "x", ["change"]);
    setValue(s.win, row.querySelector("input"), "1", ["change"]);
    setValue(s.win, row.querySelector("input"), "9", ["change"]);
    assert.deepEqual(got, [0, 2, 9], "non-numbers become 0 (the minimum only clamps numbers)");
});

test("counter rule filters migrate to the shared filter shape", async () => {
    const { E } = await blank();
    const rule = { filter: { alert_type: "sub", tier: 2000, user: "bob", empty: null } };
    E.migrateRuleFilter(rule);
    assert.equal(rule.filters.alert_type, "sub");
    assert.equal(rule.filters.tier, "2000");
    assert.deepEqual(plain(rule.filters.rules), [{ field: "user", op: "eq", value: "bob" }, { field: "empty", op: "eq", value: "" }]);
    assert.deepEqual(plain(rule.filter), {});
    const r2 = { filters: { rules: "x", cooldown_ms: 3 }, filter: { tier: "" } };
    E.migrateRuleFilter(r2);
    // (migrateRuleFilter has no caller in editor.js; the server-side migration in
    // data_feed_registry._rule_to_feed is what runs, and it skips empty values.)
    assert.deepEqual([r2.filters.cooldown_ms, r2.filters.tier, plain(r2.filters.rules)], [3, "any", [{ field: "tier", op: "eq", value: "" }]]);
});

test("feed preview modifiers and rendering", async () => {
    const { E } = await blank();
    const M = E.feedPreviewMod;
    assert.equal(M(1234567, "number"), "1,234,567");
    assert.equal(M("x", "number"), "x");
    assert.equal(M("2.5", "int"), "3");
    assert.equal(M(3.14159, "decimals:3"), "3.142");
    assert.equal(M(0.125, "percent"), "12.5%");
    assert.deepEqual([1500, 2500000, 3e9, 12, "x"].map((v) => M(v, "compact")), ["1.5K", "2.5M", "3B", "12", "x"]);
    assert.equal(M(61, "duration"), "1:01");
    assert.deepEqual([1, 2, 3, 11, 22, 113].map((v) => M(v, "ordinal")), ["1st", "2nd", "3rd", "11th", "22nd", "113th"]);
    assert.equal(M("AbC", "upper"), "ABC");
    assert.equal(M("AbC", "lower"), "abc");
    assert.equal(M("a big thing", "title"), "A Big Thing");
    assert.equal(M(" x ", "trim"), "x");
    assert.equal(M("abcdef", "truncate:3"), "ab…");
    assert.equal(M("", "default:none"), "none");
    assert.equal(M(null, "mystery"), "");
    for (const name of ["int", "decimals", "percent", "duration", "ordinal"]) { assert.equal(M("x", name), "x", name); }
    assert.equal(E.feedPreviewRender("{name|upper} {obj} {missing|default:?}", { name: "ann", obj: { a: 1 } }), 'ANN {"a":1} ?');
    assert.equal(E.feedPreviewRender(null, {}), "");
    assert.equal(E.feedPreviewRender("{v||int}", { v: 2.4 }), "2");
});

test("the mapping preview applies the plural/join/count formats the catalog offers", async () => {
    const { E } = await blank();
    assert.equal(E.feedPreviewRender("{pool_size|plural:entry,entries}", { pool_size: 12 }), "12 entries");
    assert.equal(E.feedPreviewRender("{n|plural:win}", { n: 1 }), "1 win");
    assert.equal(E.feedPreviewRender("{n|plural:win}", { n: 1500 }), "1,500 wins");
    assert.equal(E.feedPreviewRender("{n|plural:win}", { n: "x" }), "x");
    assert.equal(E.feedPreviewRender("{w|join: & } ({w|count})", { w: ["a", "b"] }), "a & b (2)");
    assert.equal(E.feedPreviewRender("{w|join} {w}", { w: ["a", "b"] }), "a, b a, b");
    assert.equal(E.feedPreviewRender("{w|upper} {o}", { w: ["a", "b"], o: [{ k: 1 }] }), 'A, B [{"k":1}]');
    assert.equal(E.feedPreviewRender("{s|count} {e|count} {s|join}", { s: "a,b,c", e: "" }), "3 0 a,b,c");
});

/* ------------------------------------------------------------------ data feeds v2: model */

const dlg = (s) => s.doc.querySelector(".ss-fd");
const fd = (s, name) => dlg(s).querySelector('[data-fd="' + name + '"]');
const fdMain = (s) => dlg(s).querySelector(".ss-fd__main");
const fdTrace = (s) => fd(s, "trace").querySelectorAll("li").map((li) => li.className.replace("ss-fd__trace-", "") + ":" + li.textContent);

test("normalizeFeed gives the v2 shape and upgrades old feeds in place", async () => {
    const { E } = await blank();
    const f = E.normalizeFeed({ enabled: false, source: { kind: "nope", template_output: { match: 3 }, refresh_ms: "x" }, filters: { rules: "x", cooldown_ms: 5 } });
    assert.equal(f.v, 2);
    assert.equal(f.enabled, false);
    assert.equal(f.source.kind, "event");
    assert.deepEqual(plain(f.source.template_output), { match: {}, template: "", event: "" });
    assert.deepEqual(plain(f.filters.rules), []);
    assert.deepEqual(plain(f.filters.alert_types), []);
    assert.equal(f.filters.cooldown_ms, 5);
    assert.deepEqual(plain(f.value), { number: "", text: "", split_field: "", round: "", min: "", max: "", fallback: "" });
    assert.deepEqual(plain(f.actions), []);
    const parts = { filters: { cooldown_ms: 1 }, value: { text: "<" }, timing: { delay_ms: 9 }, actions: [{ target: "show" }, "junk"] };
    const h = E.normalizeFeed(Object.assign({}, parts));
    assert.ok(h.filters === parts.filters && h.value === parts.value && h.timing === parts.timing, "parts are filled in place");
    assert.deepEqual(plain(h.actions), [{ target: "show", options: {}, amount: "result", fixed: 1, unit: "", when: "" }]);
    // an old feed: mapping + one target -> value + actions, same object
    const old = { mapping: { value_field: "pts", template: "{username}!", decimals: "2" }, target: { id: "subathon_add", options: { seconds: 30, amount_field: "gift_qty", per_amount: 60 } } };
    const same = E.normalizeFeed(old);
    assert.ok(same === old);
    assert.equal(old.mapping, undefined);
    assert.equal(old.target, undefined);
    assert.equal(old.value.number, "30 + {gift_qty} * 60");
    assert.equal(old.value.text, "{username}!");
    assert.equal(old.value.round, 2);
    assert.equal(old.actions[0].target, "subathon_add");
    assert.deepEqual(plain(old.actions[0].options), {});
    const bad = E.normalizeFeed({ source: "x", target: "y" });
    assert.equal(bad.source.value.kind, "data_source");
    assert.deepEqual(plain(bad.actions), []);
    assert.deepEqual(plain(E.readFeeds({})), []);
    const el = { data_feed: [{}] };
    assert.equal(E.readFeeds(el)[0].enabled, true);
});

test("catalog targets, default feeds, ids and actions", async () => {
    const s = await blank();
    const E = s.E;
    assert.ok(E.feedTargetsFor("counter").some((t) => t.id === "counter_increment"));
    const el = { type: "counter", data_feed: [{ id: "feed1" }, { id: "feed3" }] };
    assert.equal(E.nextFeedId(el), "feed4");
    assert.equal(E.nextFeedId({}), "feed1");
    const made = E.newFeedFor(el, { label: "L" });
    assert.deepEqual([made.v, made.label, made.actions[0].target], [2, "L", "counter_increment"]);
    assert.equal(E.feedHasTarget({ data_feed: [{ v: 2, actions: [{ target: "x" }] }] }, "x"), true);
    assert.equal(E.feedHasTarget({ data_feed: [{ target: { id: "x" } }] }, "x"), true, "old feeds are upgraded first");
    const v = E.newValueFeedFor({ type: "stat_card" }, "set_value", { source: "stats" }, null);
    assert.deepEqual([v.source.kind, v.source.refresh_ms, v.actions[0].target], ["value", 1000, "set_value"]);
    assert.equal(E.newValueFeedFor({ type: "x" }, "t").source.value.kind, "data_source");
    s.E.state.catalog = {};
    assert.deepEqual(plain(E.feedTargetsFor("text").map((t) => t.id)), ["show", "hide", "toggle", "show_for", "flash_class", "set_style"]);
    assert.equal(E.findFeedTarget("text", "show_for").options[0].key, "seconds");
    assert.equal(E.findFeedTarget("text", "nope"), null);
    assert.equal(E.newFeedFor({ type: "text" }).actions[0].target, "show");
});

test("legacy blocks are migrated to v2 feeds", async () => {
    const { E } = await blank();
    const M = (el) => plain(E.migrateLegacyFeeds(el));
    assert.deepEqual(M({ type: "list", props: { source: "manual" } }), []);
    const alerts = M({ type: "list", props: { alert_type: "Follow", text_field: "u", value_field: "v", row_template: "{username}!" } })[0];
    assert.deepEqual([alerts.source.events, alerts.filters.alert_type, alerts.filters.alert_types, alerts.value.text, alerts.value.number, alerts.actions[0].target],
        [["instant_alert", "next_alert"], "follow", ["follow"], "{u}!", "{v}", "list_add"]);
    const give = M({ type: "list", props: { source: "giveaway" } })[0];
    assert.deepEqual([give.source.events, give.value.split_field, give.value.text], [["giveaway_entry", "giveaway_winner"], "winners", "{username}"]);
    assert.deepEqual(M({ type: "list", props: { source: "payload" } }), []);
    assert.deepEqual(M({ type: "list", props: { source: "payload", source_event: "custom" } })[0].source.events, ["custom"]);
    const wheel = M({ type: "wheel", props: { source: "giveaway" } })[0];
    assert.deepEqual([wheel.actions[0].target, wheel.actions[0].options], ["wheel_spin", { segments_field: "pool_entries", land_field: "winners" }]);
    assert.deepEqual(M({ type: "wheel", props: {} }), []);
    assert.equal(M({ type: "stat_card", stat_source: { source: "stats" } })[0].actions[0].target, "set_value");
    const disp = M({ type: "text", text_mode: "data_display", data_display: { source: { source: "alert.amount" }, poll_interval_ms: "250", refresh_on: ["next_alert"] } })[0];
    assert.deepEqual([disp.source.value.source, disp.source.refresh_ms, disp.source.refresh_on], ["alert.amount", 250, ["next_alert"]]);
    assert.deepEqual(M({ type: "marquee", text_mode: "data_display", data_display: {} })[0].source.refresh_on, []);
    assert.equal(M({ type: "poll" }).length, 1);
    assert.deepEqual(M({ type: "shape" }), []);
    const el = { type: "poll" };
    E.ensureDataFeedDefaults(el);
    E.ensureDataFeedDefaults(el);
    assert.equal(el.data_feed.length, 1);
    E.ensureDataFeedDefaults({ legacy: true });
    E.ensureDataFeedDefaults(null);
});

test("payload fields, template outputs and flow summaries", async () => {
    const { E } = await blank();
    assert.ok(E.feedEventFields(["next_alert", "instant_alert", "nope"]).length > 3);
    const outs = E.state.catalog.template_outputs;
    const o = outs.find((r) => Object.keys(r.match || {}).length) || outs[0];
    assert.equal(E.findTemplateOutput({ template: o.template, event: o.event, match: o.match }).id, o.id);
    assert.equal(E.findTemplateOutput({ template: "none", event: "x" }), null);
    assert.deepEqual(plain(E.feedPayloadFields({ source: { kind: "value" } })), [{ key: "value", label: "Value", type: "number" }]);
    const F = (feed) => E.normalizeFeed(feed);
    assert.equal(E.feedSourceSummary(F({ source: { kind: "event", events: [] } })), "No event chosen");
    assert.equal(E.feedSourceSummary(F({ source: { kind: "event", events: ["next_alert"] } })), "Alert (any kind)");
    assert.equal(E.feedSourceSummary(F({ source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["giftsub", "bit"] } })), "Alert · Gift sub, Bits");
    // Live-alert names of a kind read as that kind, once (rpolish 4: bitcounter's feed).
    assert.equal(E.feedSourceSummary(F({ source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["bit", "cheer", "bits_use", "bits"] } })), "Alert · Bits");
    assert.equal(E.feedFilterSummary(F({ source: { kind: "event", events: ["poll_state"] }, filters: { alert_types: ["points", "point", "follow"] } })).indexOf("Channel points or Follow"), 0);
    // The Bits card is on for those names, and turning it off drops all of them.
    const aliased = F({ source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["cheer", "bits_use", "follow"] } });
    const picker = E.buildAlertKindPicker(aliased, () => {});
    const bitsCard = picker.querySelector('[data-kind="bit"]');
    assert.ok(bitsCard.classList.contains("is-on"));
    bitsCard.click();
    assert.deepEqual(plain(aliased.filters.alert_types), ["follow"]);
    assert.match(E.feedSourceSummary(F({ source: { kind: "event", events: ["next_alert", "poll_state", "custom_x", "custom_y"] } })), / \+2 more$/);
    assert.equal(E.feedSourceSummary(F({ source: { kind: "template_output", template_output: {} } })), "Another template – pick an output");
    // A chosen output reads by its catalog name, not its event id (L7).
    // ...and the template by its name in words, not its file name (W13).
    const tw = (n) => { const t = String(n).replace(/[._]+/g, " ").trim(); return t.charAt(0).toUpperCase() + t.slice(1); };
    const chosen = E.feedSourceSummary(F({ source: { kind: "template_output", template_output: { template: o.template, event: o.event, match: o.match } } }));
    assert.ok(chosen.startsWith((o.template_label || tw(o.template)) + " – "), chosen);
    assert.ok(!/_/.test(chosen), chosen);
    assert.equal(E.feedSourceSummary(F({ source: { kind: "template_output", template_output: { template: "x", event: "big_win_out" } } })), "X – Big win out");
    assert.equal(E.feedSourceSummary(F({ source: { kind: "value", value: { source: "nope" } } })), "No live value chosen");
    assert.equal(E.feedFilterSummary(F({})), "Everything gets through");
    const busy = F({ source: { kind: "event", events: ["poll_state"] }, filters: { alert_types: ["sub"], tier: "2", rules: [{ field: "a", op: "gte", value: "1" }, { field: "b", op: "empty" }, { field: "c", op: "eq", value: 1 }], users_allow: "x", users_block: "y", cooldown_ms: 1500, max_per_minute: 3, dedupe_ms: 1, skip_first: 2 } });
    const sum = E.feedFilterSummary(busy);
    for (const part of ["Sub", "Tier 2 only", "A is at least 1", "B is empty", "+1 more", "only some users", "ignores some users", "cooldown 1.5 s", "max 3 per minute", "ignores repeats", "skips the first 2"]) {
        assert.ok(sum.includes(part), part + " in " + sum);
    }
    const num = F({ source: { kind: "event", events: ["next_alert"] }, value: { number: "{gift_qty} * 60 / 2" } });
    const vs = E.feedValueSummary(num);
    // Words with field names on cards and the rail; the formula itself only in the tooltip (L8/U9).
    assert.equal(vs.main, "Gift sub quantity × 60 ÷ 2");
    assert.equal(vs.tip, "Formula: gift_qty × 60 ÷ 2");
    assert.equal(vs.code, false);
    assert.match(vs.sub, /^Example: /);
    assert.equal(E.feedValueSummary(F({ value: { number: "1 +" } })).error, true);
    // A text that is one field reads as that field's name, with no brackets (VW-8).
    assert.equal(E.feedValueSummary(F({ source: { kind: "event", events: ["next_alert"] }, value: { text: "{username}" } })).main, E.feedFieldLabel(F({ source: { kind: "event", events: ["next_alert"] } }), "username"));
    assert.equal(E.feedValueSummary(F({})).code, false);
    const alertFeed = F({ source: { kind: "event", events: ["next_alert"] } });
    const words = (src) => E.feedFormulaWords(src, alertFeed);
    assert.equal(words("{amount}"), E.feedFieldLabel(alertFeed, "amount"));
    assert.equal(words("max(amt_cheered, amount)"), "The larger of " + E.feedFieldLabel(alertFeed, "amt_cheered") + " and " + E.feedFieldLabel(alertFeed, "amount"));
    assert.match(words('if(alert_type = "giftsub", gift_qty, 1)'), /^A formula using Alert type and Gift sub quantity$/);
    assert.equal(words("round({amount} / 100) * 30"), "A formula using " + E.feedFieldLabel(alertFeed, "amount"));
    assert.equal(words("(gift_qty + 1) * 5"), "(Gift sub quantity + 1) × 5");
    assert.equal(E.feedFieldLabel(null, "last_unlock.name"), "Last unlock name");
    // Checks read with field labels, yes/no and tier words (W12).
    assert.equal(E.feedRuleText({ field: "success", op: "eq", value: true }, F({ source: { kind: "twitch_api" } })), "Worked is yes");
    assert.equal(E.feedRuleText({ field: "raider_count", op: "gte", value: "10" }, null), "Raider count is at least 10");
    assert.equal(E.feedRuleText({ field: "name", op: "ne", value: "Win" }, null), "Name is not “Win”");
    assert.equal(E.feedRuleText({ field: "tier", op: "eq", value: "3000" }, null), "Tier 3");
    assert.equal(E.feedFilterSummary(F({ source: { kind: "event", events: ["next_alert"] }, filters: { tier: "3000" } })), "Tier 3 only");
    assert.equal(E.feedTierWords("prime"), "Prime");
    assert.equal(E.feedActionText({ type: "subathon_timer" }, { target: "subathon_add", amount: "fixed", fixed: 5, unit: "min", when: "{value} > 1" }),
        E.findFeedTarget("subathon_timer", "subathon_add").label + " (5, minutes, only if value > 1)");
    assert.equal(E.feedActionText({ type: "counter" }, { target: "zz" }), "zz");
    assert.equal(E.feedTargetLabel({ type: "counter" }, F({})), "no action");
    assert.deepEqual(E.feedLocalProblems({ type: "counter" }, F({ value: { number: "((" }, actions: [{ target: "nope", when: "1 +" }] })).length, 4);
    assert.deepEqual(E.feedLocalProblems({ type: "counter" }, F({ source: { kind: "value" } })).length, 2);
    assert.equal(E.feedLocalProblems({ type: "counter" }, F({ source: { kind: "template_output" }, actions: [{ target: "counter_reset" }] })).length, 1);
});

test("feed preview text and the test run", async () => {
    const { E } = await blank();
    const fields = [{ key: "username", examples: ["ann"] }, { key: "amount", type: "number", examples: [2.567] }];
    const T = (value, f = fields) => E.feedPreviewText(E.normalizeFeed({ value }), f);
    assert.equal(T({}), "ann");
    assert.equal(T({ text: "[{username}: {value}]", number: "{amount}", round: 1 }), "[ann: 2.6]");
    assert.equal(T({}, []), "Pick events above to preview");
    assert.equal(T({ text: "{nothing}", fallback: "FB" }, []), "FB");

    const el = { type: "subathon_timer" };
    const feed = E.normalizeFeed({ source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["giftsub"] },
        value: { number: "{gift_qty} * 60" }, actions: [{ target: "subathon_add", unit: "s" }, { target: "subathon_add", when: "{value} > 1000" }] });
    const lines = E.runFeedTest(el, feed, { alert_type: "giftsub", gift_qty: 3, username: "ann" });
    const states = lines.map((l) => l.state);
    assert.deepEqual(plain(states.slice(0, 2)), ["info", "ok"]);
    assert.ok(lines.some((l) => l.state === "step" && l.text.includes("180")));
    assert.ok(lines.some((l) => l.state === "value" && l.text.startsWith("Number: 180")));
    assert.ok(lines.some((l) => l.state === "act"));
    assert.ok(lines.some((l) => l.state === "info" && /^At 0 s: skips “/.test(l.text)));
    const stop = E.runFeedTest(el, feed, { alert_type: "bit", amount: 5 });
    assert.equal(stop[stop.length - 2].text, "Stops here: this event doesn't pass the checks.");
    assert.equal(stop[stop.length - 1].text, "To see what the actions do, change the Test event so it passes.");
    assert.ok(stop.some((l) => l.state === "fail" && l.text.includes("got")));
    // The alert-type check uses the kind names, each once (rpolish 4).
    assert.ok(stop.some((l) => l.text === "Alert type is Gift sub (got “Bits”)"), JSON.stringify(stop.map((l) => l.text)));
    const bits = E.normalizeFeed({ source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["bit", "cheer", "bits_use", "bits"] } });
    assert.ok(E.runFeedTest({ type: "counter" }, bits, { alert_type: "cheer", amt_cheered: 5 }).some((l) => l.state === "ok" && l.text === "Alert type is Bits"));
    feed.enabled = false;
    feed.value.number = "1 +";
    const broken = E.runFeedTest(el, feed, { alert_type: "giftsub" });
    assert.equal(broken[0].state, "info");
    assert.equal(broken[broken.length - 1].state, "fail");
    feed.source.events = [];
    assert.equal(E.runFeedTest(el, feed, {})[1].text, "No event is chosen yet.");
    const none = E.normalizeFeed({ source: { kind: "event", events: ["poll_state"] }, filters: { cooldown_ms: 9 }, value: { split_field: "rows" } });
    const out = E.runFeedTest({ type: "text" }, none, { rows: [] });
    assert.ok(out.some((l) => l.text.startsWith("Limits")));
    assert.ok(out.some((l) => l.text.startsWith("Splits into 0 rows")));
    const two = E.runFeedTest({ type: "text" }, E.normalizeFeed({ source: { kind: "event", events: ["x"] }, value: { split_field: "rows" }, timing: { delay_ms: 50 } }), { rows: ["a", "b"] });
    assert.ok(two.some((l) => l.text.startsWith("Splits into 2 rows; the first")));
    assert.ok(two.some((l) => l.text === "Waits 0.05 s before the first action"));
    assert.equal(two[two.length - 1].state, "fail", "no action");
});

/* ------------------------------------------------------------------ data feeds v2: flow cards */

test("flow cards: summary, toggle, duplicate, delete and the section count", async () => {
    const s = await blank();
    const shape = await s.add("shape");
    assert.deepEqual(plain(shape.data_feed), []);
    assert.match(rulesHost(s).textContent, /No rules yet/);
    shape.data_feed = [s.E.newFeedFor(shape, { label: "Alerts" })];
    s.select(shape.id);
    const card = feedCard(s);
    assert.equal(card.querySelector(".ss-feed__title").textContent, "Alerts");
    assert.equal(card.querySelectorAll(".ss-flow__step").length, 4);
    assert.equal(rulesHost(s).querySelector(".ss-rules__count").textContent, "1 rule");
    // The ⋯ menu is the shared popup menu with icons, like the rule cards' (BH16).
    const menuItems = () => s.$$(".ss-menu .ss-menu__item");
    const pickItem = (label) => menuItems().find((b) => b.querySelector(".ss-menu__label").textContent === label).click();
    card.querySelectorAll(".ss-feed__icon").find((b) => b.getAttribute("data-feed-btn") === "more").click();
    assert.deepEqual(menuItems().map((b) => b.querySelector(".ss-menu__label").textContent), ["Edit", "Test", "Duplicate", "Copy rule", "Delete"]);
    assert.ok(menuItems().every((b) => b.querySelector(".ss-ic, svg")));
    pickItem("Duplicate");
    assert.equal(shape.data_feed.length, 2);
    assert.equal(shape.data_feed[1].label, "Copy of Alerts");
    // The redraw took the old ⋯ away: focus lands on the copy's ⋯ (VI3).
    assert.equal(s.doc.activeElement && s.doc.activeElement.getAttribute("aria-label"), "More for rule “Copy of Alerts”");
    assert.equal(s.doc.activeElement.closest(".ss-feed").getAttribute("data-feed-id"), shape.data_feed[1].id);
    assert.notEqual(shape.data_feed[1].id, shape.data_feed[0].id);
    assert.equal(feedCard(s, 1).querySelector(".ss-feed__head .ss-toggle__input").getAttribute("aria-label"), "Rule “Copy of Alerts” on");
    setValue(s.win, feedCard(s, 1).querySelector(".ss-feed__head .ss-toggle__input"), false, ["change"]);
    assert.equal(shape.data_feed[1].enabled, false);
    assert.ok(feedCard(s, 1).classList.contains("ss-feed--off"));
    assert.equal(rulesHost(s).querySelector(".ss-rules__count").textContent, "2 rules · 1 off");
    // delete asks first; cancelling keeps the feed
    const more = (i) => feedCard(s, i).querySelectorAll(".ss-feed__icon").find((b) => b.getAttribute("data-feed-btn") === "more");
    more(1).click();
    pickItem("Delete");
    let boxes = s.doc.querySelectorAll(".ss-create-overlay");
    buttonByText(boxes[boxes.length - 1], "Cancel").click();
    await settle();
    assert.equal(shape.data_feed.length, 2, "cancel keeps the feed");
    more(1).click();
    pickItem("Delete");
    boxes = s.doc.querySelectorAll(".ss-create-overlay");
    buttonByText(boxes[boxes.length - 1], "Delete rule").click();
    await settle();
    assert.equal(shape.data_feed.length, 1);
    // The last feed went: focus on the one before it (VI3), never <body>.
    assert.equal(s.doc.activeElement, more(0));
    shape.data_feed[0].actions = [];
    shape.data_feed[0].value.number = "((";
    s.select(shape.id);
    assert.match(feedCard(s).querySelector(".ss-feed__problems").textContent, /Formula/);
    assert.equal(feedCard(s).querySelector('.ss-flow__step[data-step="action"]').classList.contains("is-error"), true);
});

test("flow card buttons and double-click open the dialog; new feeds only land on save", async () => {
    const s = await blank();
    const shape = await s.add("shape");
    buttonByText(rulesHost(s), "New rule").click();
    assert.ok(dlg(s), "dialog opened");
    assert.equal(shape.data_feed.length, 0, "nothing is added until Save");
    fd(s, "cancel").click();
    assert.equal(dlg(s), null);
    assert.equal(shape.data_feed.length, 0);
    buttonByText(rulesHost(s), "New rule").click();
    setValue(s.win, fd(s, "name"), "Mine", ["change"]);
    fd(s, "save").click();
    assert.equal(dlg(s), null);
    assert.equal(shape.data_feed.length, 1);
    assert.equal(shape.data_feed[0].label, "Mine");
    feedCard(s).querySelectorAll(".ss-feed__icon").find((b) => b.getAttribute("aria-label") === "Edit rule “Mine”").click();
    assert.equal(dlg(s).querySelector(".ss-fd__step.is-current").getAttribute("data-step"), "source");
    fd(s, "cancel").click();
    feedCard(s).querySelectorAll(".ss-feed__icon").find((b) => b.getAttribute("aria-label") === "Test rule “Mine”").click();
    assert.equal(dlg(s).querySelector(".ss-fd__step.is-current").getAttribute("data-step"), "action");
    // ▷ lands on what the sample event does (BH16), and the dialog's own first-field focus
    // (30 ms later) leaves it there (VI6).
    assert.ok(s.doc.activeElement && s.doc.activeElement.querySelector('[data-fd="trace"]'), "focus on the test result");
    s.clock.tick(40);
    assert.ok(s.doc.activeElement && s.doc.activeElement.querySelector('[data-fd="trace"]'), "still on the test result");
    // ▶ also plays the rule's test event in Preview: Preview opens above the window and loads it.
    assert.equal(fd(s, "send").disabled, false);
    assert.equal(s.$("#ss-preview-dialog").hasAttribute("hidden"), false, "Preview opened");
    assert.ok(s.$("#ss-preview-dialog").classList.contains("is-above-modal"));
    assert.match(fd(s, "send-status").textContent, /Loading Preview with this rule/);
    assert.equal(dlg(s).querySelector(".ss-modal__title").textContent, "Rule");
    fd(s, "cancel").click();
    assert.equal(s.$("#ss-preview-dialog").classList.contains("is-above-modal"), false, "back in its usual layer");
    fire(s.win, feedCard(s).querySelector(".ss-flow"), "dblclick", { bubbles: true });
    assert.ok(dlg(s));
    s.E.closeFeedDialog();
    // A single click on the card opens it too, like a rule card.
    feedCard(s).querySelector(".ss-flow").click();
    assert.ok(dlg(s));
    s.E.closeFeedDialog();
    // Closing hands focus to the card's Edit button, not <body> (VI3).
    assert.equal(s.doc.activeElement && s.doc.activeElement.getAttribute("aria-label"), "Edit rule “Mine”");
    s.E.closeFeedDialog();
    assert.equal(s.E.openFeedDialog(null), null);
});

test("recipes: the Behavior tab's recipe menu and the source step fill every step", async () => {
    const s = await blank();
    const t = await s.add("subathon_timer");
    // A new subathon timer starts with a rule, so its recipes wait in "Start from a recipe…".
    const pick = rulesHost(s).querySelector(".ss-rules__presets-btn");
    assert.ok(pick, "subathon timers offer recipes");
    pick.click();
    s.$$(".ss-menu .ss-menu__item").find((b) => b.querySelector(".ss-menu__label").textContent === "Gift subs add time").click();
    // The starting rule already adds time for gift subs: asked first whether to switch it off (L4).
    await settle();
    const boxes = s.doc.querySelectorAll(".ss-create-overlay");
    assert.match(boxes[boxes.length - 1].textContent, /would do it twice/);
    buttonByText(boxes[boxes.length - 1], "Keep both").click();
    await settle();
    const w = s.E.feedDialog.work;
    assert.equal(w.value.number, "{gift_qty} * 60");
    assert.deepEqual(plain(w.filters.alert_types), ["giftsub"]);
    assert.equal(w.actions[0].target, "subathon_add");
    assert.equal(w.label, "Gift subs add time", "the block's default name gives way to the recipe's");
    const chip = (label) => fdMain(s).querySelectorAll(".ss-chip-btn--recipe").find((b) => b.textContent === label);
    s.E.feedDialog.category = "twitch";
    s.E.feedDialog.valueTab = "text";
    chip("Bits add time").click();
    assert.match(s.E.feedDialog.work.value.number, /amount/);
    assert.equal(s.E.feedDialog.work.label, "Bits add time", "a name from a recipe follows the next recipe");
    assert.equal(fd(s, "name").value, "Bits add time");
    assert.equal(s.E.feedDialog.valueTab, "number", "the value tab starts over");
    assert.equal(dlg(s).querySelector(".ss-fd__cat.is-on").getAttribute("data-cat"), "alerts", "the category follows the recipe");
    setValue(s.win, fd(s, "name"), "My time", ["change"]);
    chip("Gift subs add time").click();
    assert.equal(s.E.feedDialog.work.label, "My time", "a name you typed is kept");
    fd(s, "save").click();
    assert.equal(t.data_feed.length, 2);
});

test("feed dialog: leaving alerts clears hidden alert kinds; the test mirrors the runtime", async () => {
    const s = await blank();
    const shape = await s.add("shape");
    s.E.openFeedDialog(shape, null);
    const w = s.E.feedDialog.work;
    w.source.events = ["next_alert"];
    s.E.setFeedAlertKinds(w, ["giftsub"]);
    s.E.renderFeedDialog();
    fdMain(s).querySelector('.ss-fd__tab[data-tab="template_output"]').click();
    // Browsing tabs changes nothing else (U3): back on Events the kinds are still there.
    assert.deepEqual([plain(w.filters.alert_types), w.filters.alert_type], [["giftsub"], "giftsub"], "a tab switch keeps the kinds");
    fdMain(s).querySelector('.ss-fd__tab[data-tab="event"]').click();
    assert.deepEqual(plain(w.filters.alert_types), ["giftsub"]);
    // Picking something in another tab drops them: another template's output has no alert kind.
    fdMain(s).querySelector('.ss-fd__tab[data-tab="template_output"]').click();
    const firstOut = s.E.state.catalog.template_outputs[0];
    // U10: the list names templates and outputs in words, never "activity_feed: …" or "bit_counter counter changed".
    const outTexts = Array.from(control(fdMain(s), "Template and result").options).map((o) => o.textContent).slice(1);
    assert.ok(outTexts.includes("Activity feed – Dock notify"), outTexts.join(" | "));
    assert.ok(outTexts.includes("Bitcounter – Counter changed (Bit counter)"), outTexts.join(" | "));
    assert.ok(!outTexts.some((t) => /_/.test(t)), outTexts.join(" | "));
    setValue(s.win, control(fdMain(s), "Template and result"), firstOut.id, ["change"]);
    assert.deepEqual([plain(w.filters.alert_types), w.filters.alert_type], [[], "any"], "another template's output has no alert kind");
    fdMain(s).querySelector('.ss-fd__tab[data-tab="event"]').click();
    s.E.setFeedAlertKinds(w, ["raid"]);
    s.E.renderFeedDialog();
    // removing the alert events through the category cards clears the kinds too
    w.source.events = ["next_alert", "poll_state"];
    s.E.feedDialog.category = "twitch";
    s.E.renderFeedDialog();
    fdMain(s).querySelector('.ss-fd__card[data-event="poll_state"]').click();
    assert.deepEqual(plain(w.filters.alert_types), ["raid"], "still listening to alerts: kinds stay");
    w.source.events = ["poll_state"];
    s.E.feedDialog.category = "twitch";
    s.E.renderFeedDialog();
    fdMain(s).querySelector('.ss-fd__card[data-event="poll_state"]').click();
    fdMain(s).querySelector('.ss-fd__card[data-event="poll_state"]').click();
    assert.deepEqual(plain(w.filters.alert_types), [], "no chosen event sends an alert type");
    // kinds set on a source that doesn't send them are shown so they can be cleared
    s.E.setFeedAlertKinds(w, ["bit"]);
    s.E.feedDialogGo("filter");
    assert.ok(fdMain(s).querySelector('.ss-fd__card[data-kind="bit"].is-on'), "the kind picker shows hidden kinds");
    s.E.closeFeedDialog();

    // live values: only the rules count, like sporeFeedFire's valueKind branch
    const el = { type: "shape" };
    const value = s.E.normalizeFeed({ source: { kind: "value", value: { kind: "data_source", source: "stats", source_id: "follows" } },
        filters: { alert_types: ["giftsub"], cooldown_ms: 500, users_allow: "ann" }, actions: [{ target: "show" }] });
    let lines = s.E.runFeedTest(el, value, { value: 3 });
    assert.ok(!lines.some((l) => l.state === "fail"), JSON.stringify(lines));
    assert.ok(!lines.some((l) => l.text.startsWith("Limits")), "limits don't apply to live values");
    value.filters.rules = [{ field: "value", op: "gt", value: "5" }];
    lines = s.E.runFeedTest(el, value, { value: 3 });
    assert.equal(lines[lines.length - 2].text, "Stops here: this event doesn't pass the checks.");
    // "any" rule mode: one matching rule is enough
    value.filters.match = "any";
    value.filters.rules.push({ field: "value", op: "lt", value: "5" });
    lines = s.E.runFeedTest(el, value, { value: 3 });
    assert.ok(lines.some((l) => l.state === "act"), JSON.stringify(lines));
    // another template's output must match its "only when" pair first
    const out = s.E.normalizeFeed({ source: { kind: "template_output", template_output: { template: "w", event: "wheel_result", match: { widget: "w1" } } },
        actions: [{ target: "show" }] });
    lines = s.E.runFeedTest(el, out, { widget: "w2" });
    assert.match(lines.map((l) => l.text).join("|"), /Only when Widget is “w1” \(got “w2”\)\|Stops here/);
    lines = s.E.runFeedTest(el, out, { widget: "w1" });
    assert.ok(lines.some((l) => l.state === "act"));
    // an older counter delta decides the amount, and the trace says so
    const counterEl = { type: "counter" };
    const legacy = s.E.normalizeFeed({ source: { kind: "event", events: ["x"] },
        actions: [{ target: "counter_increment", options: { delta: { kind: "random_int", min: 2, max: 4 } } }] });
    lines = s.E.runFeedTest(counterEl, legacy, { amount: 9 });
    assert.match(lines[lines.length - 1].text, /a random whole number from 2 to 4 \(older amount setup\)/);
});

test("feed dialog: the test event drives the formula result, text preview and amounts", async () => {
    const s = await blank();
    const t = await s.add("subathon_timer");
    s.E.openFeedDialog(t, null, { step: "value" });
    const w = s.E.feedDialog.work;
    w.source.events = ["next_alert"];
    s.E.setFeedAlertKinds(w, ["giftsub"]);
    w.value.number = "{gift_qty} * 60";
    w.actions = [s.E.feedDefaultAction(t.type, "subathon_add")];
    s.E.renderFeedDialog();
    setValue(s.win, fd(s, "sample"), JSON.stringify({ alert_type: "giftsub", gift_qty: 5, username: "zed" }), ["input"]);
    assert.match(fd(s, "result").textContent, /= 300/, "the formula result follows the test event");
    setValue(s.win, fd(s, "sample"), "{oops", ["input"]);
    assert.ok(fd(s, "result").classList.contains("is-error"));
    assert.match(fd(s, "result").textContent, /isn't valid JSON/);
    assert.equal(fd(s, "sample-error").hidden, false, "the panel says the sample is broken");
    setValue(s.win, fd(s, "sample"), JSON.stringify({ alert_type: "giftsub", gift_qty: 2, username: "zed" }), ["input"]);
    assert.equal(fd(s, "sample-error").hidden, true);
    s.E.feedDialogGo("action");
    assert.match(fd(s, "amount").options[0].textContent, /\(120\)/, "the action amount uses the test event");
    setValue(s.win, fd(s, "sample"), JSON.stringify({ alert_type: "giftsub", gift_qty: 4, username: "zed" }), ["input"]);
    assert.match(fd(s, "amount").options[0].textContent, /\(240\)/);
    s.E.feedDialogGo("value");
    fdMain(s).querySelector('.ss-fd__tab[data-tab="text"]').click();
    setValue(s.win, fd(s, "text"), "{username} gave {gift_qty}", ["input"]);
    assert.equal(fdMain(s).querySelector(".ss-feed__preview").textContent, "Looks like: zed gave 4", "the preview updates while typing");
});

test("feed dialog: closing with changes asks first; Ctrl+S saves; chosen actions say a click adds another", async () => {
    const s = await blank();
    const shape = await s.add("shape");
    shape.data_feed = [s.E.newFeedFor(shape, { label: "One" })];
    s.select(shape.id);
    s.E.openFeedDialog(shape, shape.data_feed[0].id);
    fd(s, "cancel").click();
    assert.equal(dlg(s), null, "no changes: closes right away");
    s.E.openFeedDialog(shape, shape.data_feed[0].id);
    setValue(s.win, fd(s, "name"), "Two", ["input"]);
    fd(s, "cancel").click();
    assert.ok(dlg(s), "changes: asks first");
    let boxes = s.doc.querySelectorAll(".ss-create-overlay");
    assert.match(boxes[boxes.length - 1].textContent, /Discard changes/);
    buttonByText(boxes[boxes.length - 1], "Keep editing").click();
    await settle();
    assert.ok(dlg(s), "keep editing leaves the dialog open");
    assert.equal(s.E.feedDialog.work.label, "Two");
    fd(s, "cancel").click();
    boxes = s.doc.querySelectorAll(".ss-create-overlay");
    buttonByText(boxes[boxes.length - 1], "Discard").click();
    await settle();
    assert.equal(dlg(s), null);
    assert.equal(shape.data_feed[0].label, "One", "discarded");
    // Ctrl/Cmd+S inside the dialog saves the feed (and is not the browser's Save page)
    s.E.openFeedDialog(shape, shape.data_feed[0].id, { step: "action" });
    setValue(s.win, fd(s, "name"), "Saved by key", ["input"]);
    const ev = fire(s.win, fd(s, "name"), "keydown", { key: "s", ctrlKey: true });
    assert.equal(ev.defaultPrevented, true);
    assert.equal(dlg(s), null);
    assert.equal(s.E.elementByIdFromModel(shape.id).data_feed[0].label, "Saved by key");
    // a chosen action card says that a click adds a second one
    s.E.openFeedDialog(s.E.elementByIdFromModel(shape.id), shape.data_feed[0].id, { step: "action" });
    const first = s.E.feedDialog.work.actions[0].target;
    fd(s, "add-action").click();
    await settle();
    const card = fdMain(s).querySelector('.ss-fd__card[data-target="' + first + '"]');
    assert.ok(card.classList.contains("is-on"));
    assert.match(card.textContent, /click to add another/);
    assert.match(card.title, /already an action/);
});

/* ------------------------------------------------------------------ data feeds v2: dialog steps */

test("dialog source step: alert kinds, react mode, categories, search and events", async () => {
    const s = await blank();
    const shape = await s.add("shape");
    s.E.openFeedDialog(shape, null);
    const w = s.E.feedDialog.work;
    w.source.events = [];
    s.E.renderFeedDialog();
    const cat = (id) => fdMain(s).querySelector('.ss-fd__cat[data-cat="' + id + '"]');
    cat("alerts").click();
    fdMain(s).querySelector('.ss-fd__card[data-kind="giftsub"]').click();
    assert.deepEqual(plain(w.source.events), ["instant_alert", "next_alert"], "picking a kind listens to alerts");
    assert.deepEqual([plain(w.filters.alert_types), w.filters.alert_type], [["giftsub"], "giftsub"]);
    fdMain(s).querySelector('.ss-fd__card[data-kind="bit"]').click();
    assert.deepEqual([plain(w.filters.alert_types), w.filters.alert_type], [["giftsub", "bit"], "any"]);
    fdMain(s).querySelector('.ss-fd__card[data-kind="bit"]').click();
    assert.deepEqual(plain(w.filters.alert_types), ["giftsub"]);
    setValue(s.win, control(fdMain(s), "React when"), "play", ["change"]);
    assert.deepEqual(plain(w.source.events), ["next_alert"]);
    setValue(s.win, control(fdMain(s), "React when"), "arrive", ["change"]);
    assert.deepEqual(plain(w.source.events), ["instant_alert"]);
    fdMain(s).querySelector('.ss-fd__card[data-kind="any"]').click();
    assert.deepEqual(plain(w.filters.alert_types), []);
    assert.match(dlg(s).querySelector('.ss-fd__step[data-step="source"]').textContent, /Alert \(any kind\)/);
    // other categories list event cards
    const other = fdMain(s).querySelectorAll(".ss-fd__cat").find((b) => b.getAttribute("data-cat") === "twitch");
    other.click();
    fdMain(s).querySelector('.ss-fd__card[data-event="poll_state"]').click();
    assert.ok(w.source.events.includes("poll_state"));
    assert.match(cat("twitch").textContent, /\(1\)/);
    // search across categories
    setValue(s.win, fd(s, "search"), "poll", ["input"]);
    assert.ok(fdMain(s).querySelector('.ss-fd__events .ss-fd__card[data-event="poll_ended"]'));
    setValue(s.win, fd(s, "search"), "zzzz-nothing", ["input"]);
    assert.match(fdMain(s).querySelector(".ss-fd__events").textContent, /No events match/);
    // chosen chips remove events, including all alerts at once
    const chips = () => fdMain(s).querySelectorAll(".ss-fd__chosen .ss-chip-btn");
    chips().find((c) => c.textContent.startsWith("Alert")).click();
    assert.deepEqual(plain(w.source.events), ["poll_state"]);
    chips()[0].click();
    assert.deepEqual(plain(w.source.events), []);
    assert.match(dlg(s).querySelector('.ss-fd__step[data-step="source"]').textContent, /⚠/);
    // fields this source gives
    w.source.events = ["poll_state"];
    s.E.renderFeedDialog();
    assert.ok(fdMain(s).querySelectorAll(".ss-fd__fields .ss-chip-btn").length > 0);
});

test("dialog source step: live values and other templates reuse the source editor", async () => {
    const s = await blank();
    const shape = await s.add("shape");
    s.E.openFeedDialog(shape, null);
    const w = s.E.feedDialog.work;
    fdMain(s).querySelector('.ss-fd__tab[data-tab="template_output"]').click();
    assert.equal(w.source.kind, "template_output");
    assert.equal(control(fdMain(s), "Run when"), null, "the dialog's tabs replace the kind menu");
    const outs = s.E.state.catalog.template_outputs;
    setValue(s.win, control(fdMain(s), "Template and result"), outs[1].id, ["change"]);
    assert.deepEqual([w.source.template_output.template, w.source.template_output.event], [outs[1].template, outs[1].event]);
    setValue(s.win, control(fdMain(s), "Or type a template name"), " other ", ["change"]);
    setValue(s.win, control(fdMain(s), "Result name"), " done ", ["change"]);
    assert.deepEqual([w.source.template_output.template, w.source.template_output.event], ["other", "done"]);
    fdMain(s).querySelector('.ss-fd__tab[data-tab="value"]').click();
    setValue(s.win, control(fdMain(s), "Live value"), "stats", ["change"]);
    assert.deepEqual([w.source.value.kind, w.source.value.source], ["data_source", "stats"]);
    // typed in seconds, kept in milliseconds
    setValue(s.win, control(fdMain(s), "Re-read every"), "0.25", ["change"]);
    assert.equal(w.source.refresh_ms, 250);
    assert.equal(shape.data_feed.length, 0, "edits stay in the dialog until Save");
});

test("dialog filter step: alert kinds and the shared filter editor", async () => {
    const s = await blank();
    const shape = await s.add("shape");
    s.E.openFeedDialog(shape, null, { step: "filter" });
    const w = s.E.feedDialog.work;
    w.source.events = ["next_alert"];
    s.E.renderFeedDialog();
    assert.equal(control(fdMain(s), "Alert type"), null, "kinds use cards here, not the single menu");
    fdMain(s).querySelector('.ss-fd__card[data-kind="raid"]').click();
    assert.deepEqual(plain(w.filters.alert_types), ["raid"]);
    buttonByText(fdMain(s), "+ Add a check").click();
    assert.equal(w.filters.rules.length, 1);
    const rule = fdMain(s).querySelector(".ss-feed__rule");
    const [fieldSel] = rule.querySelectorAll("select");
    setValue(s.win, fieldSel, fieldSel.options[1].value, ["change"]);
    setValue(s.win, rule.querySelector("input"), "5", ["change"]);
    assert.equal(w.filters.rules[0].value, "5");
    setValue(s.win, control(fdMain(s), "Cooldown"), "0.1", ["change"]);
    assert.equal(w.filters.cooldown_ms, 100);
    assert.match(dlg(s).querySelector('.ss-fd__step[data-step="filter"]').textContent, /cooldown 0.1 s/);
    // the filter editor on its own still offers the alert type menu
    const host = s.doc.createElement("div");
    const filters = s.E.normalizeFeed({}).filters;
    let redraws = 0;
    host.appendChild(s.E.buildFeedFilterEditor(filters, { fields: [{ key: "alert_type" }, { key: "platform", label: "Platform", examples: ["twitch", "youtube"] }], onChange: (r) => { if (r) { redraws++; } } }));
    setValue(s.win, control(host, "Alert type"), "raid", ["change"]);
    assert.equal(filters.alert_type, "raid");
    setValue(s.win, control(host, "Platform"), "youtube", ["change"]);
    assert.deepEqual(plain(filters.rules), [{ field: "platform", op: "eq", value: "youtube" }]);
    assert.equal(redraws, 1);
    for (const [label, value] of [["Only these users", "a,b"], ["Ignore these users", "bot"], ["Max per minute", "2.9"], ["Ignore repeats for", "0.05"], ["Skip the first", "1.5"]]) {
        setValue(s.win, control(host, label), value, ["change"]);
    }
    assert.deepEqual([filters.users_allow, filters.users_block, filters.max_per_minute, filters.dedupe_ms, filters.skip_first], ["a,b", "bot", 2, 50, 1]);
    s.E.state.catalog = {};
    const h2 = s.doc.createElement("div");
    h2.appendChild(s.E.buildFeedFilterEditor({ rules: [{ op: "zz" }] }));
    assert.ok(h2.querySelector(".ss-feed__rule input"), "unknown operators still get a value box");
});

test("dialog value step: formula, chips, live result, palettes and limits", async () => {
    const s = await blank();
    const t = await s.add("subathon_timer");
    s.E.openFeedDialog(t, null, { step: "value" });
    const w = s.E.feedDialog.work;
    w.source.events = ["next_alert"];
    s.E.setFeedAlertKinds(w, ["giftsub"]);
    s.E.feedDialog.sampleText = JSON.stringify({ alert_type: "giftsub", gift_qty: 3, tier: "2", username: "ann" });
    s.E.feedDialog.sampleFor = "";
    s.E.renderFeedDialog();
    s.E.feedDialog.sampleText = JSON.stringify({ alert_type: "giftsub", gift_qty: 3, tier: "2", username: "ann" });
    s.E.renderFeedDialog();
    assert.equal(w.value.number, "if({gift_qty} > 0, {gift_qty}, 1)", "a new subathon feed counts any sub by quantity");
    assert.match(fd(s, "result").textContent, /= 3/);
    setValue(s.win, fd(s, "formula"), "", ["input"]);
    assert.match(fd(s, "result").textContent, /No formula/);
    setValue(s.win, fd(s, "formula"), "{gift_qty} * 60", ["input"]);
    assert.equal(w.value.number, "{gift_qty} * 60");
    assert.match(fd(s, "result").textContent, /= 180/);
    assert.deepEqual(fdMain(s).querySelectorAll(".ss-formula__tok").map((n) => n.textContent), ["Gift sub quantity", "×", "60"]);
    assert.equal(fdMain(s).querySelector(".ss-formula__tok--field").title, "{gift_qty}", "the key stays in the tooltip");
    assert.match(fd(s, "result").textContent, /Gift sub quantity = 3/, "the working reads by field names");
    assert.match(dlg(s).querySelector('.ss-fd__step[data-step="value"]').textContent, /Gift sub quantity × 60 ✓/);
    // palettes insert at the caret
    const input = fd(s, "formula");
    input.setSelectionRange(input.value.length, input.value.length);
    fdMain(s).querySelectorAll(".ss-fd__palette .ss-chip-btn").find((b) => b.textContent === "×").click();
    fdMain(s).querySelectorAll(".ss-fd__palette .ss-chip-btn--fn").find((b) => b.textContent === "pick by value").click();
    assert.equal(w.value.number, "{gift_qty} * 60 * pick(x, 1:10, 2:20, else:0)");
    setValue(s.win, input, "", ["input"]);
    // Field chips are named like the Source step's list; the formula name is the tooltip.
    const giftChip = fdMain(s).querySelectorAll(".ss-fd__palette .ss-chip-btn--field").find((b) => b.textContent === "Gift sub quantity");
    assert.ok(giftChip, "the field chip shows its label");
    assert.match(giftChip.title, /\{gift_qty\}/);
    const chipNames = fdMain(s).querySelectorAll(".ss-fd__palette .ss-chip-btn--field").map((b) => b.textContent);
    assert.ok(!chipNames.includes("gift_qty") && !chipNames.includes("Queue completion id"), "no raw keys or alert-system details");
    giftChip.click();
    fdMain(s).querySelectorAll(".ss-fd__palette .ss-chip-btn").find((b) => b.textContent === "( )").click();
    assert.equal(w.value.number, "{gift_qty}()");
    // errors show where
    setValue(s.win, input, "{gift_qty} *", ["input"]);
    assert.ok(fd(s, "result").classList.contains("is-error"));
    assert.match(fd(s, "result").textContent, /^Problem at character/);
    assert.match(dlg(s).querySelector('.ss-fd__step[data-step="value"]').textContent, /⚠/);
    // limits
    setValue(s.win, input, "{gift_qty} * 1000", ["input"]);
    setValue(s.win, fd(s, "max"), "2500", ["change"]);
    setValue(s.win, fd(s, "min"), "x", ["change"]);
    setValue(s.win, fd(s, "round"), "0", ["change"]);
    assert.deepEqual([w.value.max, w.value.min, w.value.round], [2500, "", 0]);
    assert.match(fd(s, "result").textContent, /= 2500/);
    setValue(s.win, fd(s, "round"), "", ["change"]);
    assert.equal(w.value.round, "");
    // a broken test event says so
    setValue(s.win, fd(s, "sample"), "{nope", ["input"]);
    assert.match(fdTrace(s).join("|"), /isn't valid JSON/);
});

test("dialog value step: the text tab", async () => {
    const s = await blank();
    const list = await s.add("list");
    s.E.openFeedDialog(list, list.data_feed[0].id, { step: "value" });
    const w = s.E.feedDialog.work;
    w.source.events = ["giveaway_winner"];
    s.E.renderFeedDialog();
    fdMain(s).querySelector('.ss-fd__tab[data-tab="text"]').click();
    const tmpl = fd(s, "text");
    setValue(s.win, tmpl, "Hi ", ["change"]);
    const [fieldSel, fmtSel] = fdMain(s).querySelectorAll(".ss-feed__template select");
    setValue(s.win, fieldSel, "username", ["change"]);
    assert.equal(fieldSel.value, "", "the insert menu resets");
    setValue(s.win, fmtSel, fmtSel.options[1].value, ["change"]);
    assert.ok(w.value.text.startsWith("Hi {username}"), w.value.text);
    setValue(s.win, control(fdMain(s), "Split into rows"), control(fdMain(s), "Split into rows").options[1].value, ["change"]);
    assert.ok(w.value.split_field);
    setValue(s.win, control(fdMain(s), "If it comes out empty"), "?", ["change"]);
    assert.equal(w.value.fallback, "?");
    assert.match(fdMain(s).querySelector(".ss-feed__preview").textContent, /^Looks like: /);
    w.value.text = "{username}!";
    fd(s, "save").click();
    assert.equal(list.props.row_template, "{username}!", "the list preview follows the first list_add text");
    s.E.syncListRowTemplate({ type: "text" });
    list.data_feed[0].actions[0].target = "list_clear";
    s.E.syncListRowTemplate(list);
    assert.equal(list.props.row_template, "{username}!");
    // no list field: the split field is cleared
    s.E.openFeedDialog(list, list.data_feed[0].id, { step: "value" });
    s.E.feedDialog.work.source.events = [];
    s.E.feedDialog.work.value.split_field = "gone";
    s.E.feedDialog.valueTab = "text";
    s.E.renderFeedDialog();
    assert.equal(s.E.feedDialog.work.value.split_field, "");
});

test("dialog action step: add, amount, unit, options, only-if, order and old deltas", async () => {
    const s = await blank();
    const t = await s.add("subathon_timer");
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.actions = [];
    s.E.renderFeedDialog();
    assert.match(fdMain(s).textContent, /Pick what this rule does/);
    fdMain(s).querySelector('.ss-fd__card[data-target="subathon_add"]').click();
    assert.equal(w.actions.length, 1);
    const card = () => fdMain(s).querySelectorAll(".ss-fd__action")[0];
    assert.ok(card().querySelector('[data-fd="unit"]'), "time actions have a unit");
    setValue(s.win, card().querySelector('[data-fd="unit"]'), "min", ["change"]);
    setValue(s.win, card().querySelector('[data-fd="amount"]'), "fixed", ["change"]);
    setValue(s.win, card().querySelector('[data-fd="fixed"]'), "5", ["change"]);
    assert.deepEqual([w.actions[0].unit, w.actions[0].amount, w.actions[0].fixed], ["min", "fixed", 5]);
    assert.match(fdTrace(s).join("|"), /act:/);
    setValue(s.win, card().querySelector('[data-fd="when"]'), "{value} >", ["change"]);
    assert.match(card().textContent, /Problem at character/);
    setValue(s.win, card().querySelector('[data-fd="when"]'), " {value} > 1 ", ["change"]);
    assert.equal(w.actions[0].when, "{value} > 1");
    const other = feedTargetsAfter(s, t, "subathon_add");
    fd(s, "add-action").click();
    fdMain(s).querySelector('.ss-fd__card[data-target="' + other + '"]').click();
    assert.deepEqual(w.actions.map((a) => a.target), ["subathon_add", other]);
    fdMain(s).querySelectorAll(".ss-fd__action")[1].querySelectorAll(".ss-feed__icon").find((b) => b.getAttribute("aria-label") === "Move up").click();
    assert.deepEqual(w.actions.map((a) => a.target), [other, "subathon_add"]);
    fdMain(s).querySelectorAll(".ss-fd__action")[0].querySelectorAll(".ss-feed__icon").find((b) => b.getAttribute("aria-label") === "Move up").click();
    fdMain(s).querySelectorAll(".ss-fd__action")[1].querySelectorAll(".ss-feed__icon").find((b) => b.getAttribute("aria-label") === "Move down").click();
    fdMain(s).querySelectorAll(".ss-fd__action")[0].querySelectorAll(".ss-feed__icon").find((b) => b.getAttribute("aria-label") === "Remove this action").click();
    assert.deepEqual(w.actions.map((a) => a.target), ["subathon_add"]);
    setValue(s.win, card().querySelector('[data-fd="target"]'), other, ["change"]);
    assert.deepEqual([w.actions[0].target, plain(w.actions[0].options), w.actions[0].unit], [other, {}, ""]);
    setValue(s.win, control(fdMain(s), "Wait before acting"), "0.3", ["change"]);
    assert.equal(w.timing.delay_ms, 300);
    // an unknown target says so; an old counter delta is kept until converted
    w.actions = [{ target: "nope", options: {} }];
    s.E.renderFeedDialog();
    assert.match(card().textContent, /isn't an action this block has/);
    s.E.closeFeedDialog();
    const c = await s.add("counter");
    c.data_feed = [s.E.normalizeFeed({ id: "old", target: { id: "counter_increment", options: { delta: { kind: "counter", source_id: "x" } } } })];
    s.E.openFeedDialog(c, "old", { step: "action" });
    assert.match(card().textContent, /older amount setup/);
    buttonByText(card(), "Use the formula instead").click();
    assert.equal(s.E.feedDialog.work.actions[0].options.delta, undefined);
    // option controls of every type
    const got = [];
    const num = s.E.feedOptionControl({ type: "number", min: 0, max: 10, default: 5 }, undefined, (v) => got.push(v));
    assert.equal(num.value, "5");
    for (const v of ["", "x", "-3", "20", "4"]) { setValue(s.win, num, v, ["change"]); }
    assert.deepEqual(got, [undefined, undefined, 0, 10, 4]);
    const sel = s.E.feedOptionControl({ type: "select", options: ["a", { id: "b", label: "B" }] }, null, (v) => got.push(v));
    setValue(s.win, sel, "b", ["change"]);
    assert.ok(s.E.feedOptionControl({ type: "color" }, "", () => {}).classList.contains("ss-color"));
    const text = s.E.feedOptionControl({ type: "text" }, null, (v) => got.push(v));
    setValue(s.win, text, "", ["change"]);
    setValue(s.win, text, "t", ["change"]);
    assert.deepEqual(got.slice(-3), ["b", undefined, "t"]);
    // Raw choice values (Change a style property → Property, from the catalog) show plain words; values stay.
    const setStyle = s.E.feedTargetsFor("text").find((t) => t.id === "set_style");
    const propOpt = setStyle.options.find((o) => o.key === "property");
    const prop = s.E.feedOptionControl(propOpt, undefined, (v) => got.push(v));
    assert.deepEqual(prop.querySelectorAll("option").map((o) => [o.value, o.textContent]), [
        ["background_color", "Background color"], ["color", "Text color"], ["border_color", "Border color"],
        ["opacity", "Opacity"], ["font_size", "Text size"]]);
    setValue(s.win, prop, "border_color", ["change"]);
    assert.equal(got.at(-1), "border_color");
    const showFor = s.E.feedOptionControl({ key: "show_for", type: "select", options: ["raids", "any"] }, "any", () => {});
    assert.deepEqual(showFor.querySelectorAll("option").map((o) => o.textContent), ["Raids only", "Every event"]);
});

function feedTargetsAfter(s, el, not) {
    return s.E.feedTargetsFor(el.type).map((t) => t.id).find((id) => id !== not);
}

test("dialog: edits a copy, saves with undo, steps, delete and duplicate", async () => {
    const s = await blank();
    const shape = await s.add("shape");
    shape.data_feed = [s.E.newFeedFor(shape, { label: "One" })];
    s.E.pushHistory();
    s.select(shape.id);
    s.E.openFeedDialog(shape, shape.data_feed[0].id);
    setValue(s.win, fd(s, "name"), "Two", ["change"]);
    setValue(s.win, fd(s, "enabled"), false, ["change"]);
    assert.equal(shape.data_feed[0].label, "One", "the model is untouched while editing");
    fd(s, "next").click();
    assert.equal(s.E.feedDialog.step, "filter");
    fd(s, "back").click();
    assert.equal(s.E.feedDialog.step, "source");
    dlg(s).querySelector('.ss-fd__step[data-step="action"]').click();
    assert.equal(fd(s, "next"), null, "no Next on the last step");
    fd(s, "save").click();
    let model = s.E.elementByIdFromModel(shape.id);
    assert.deepEqual([model.data_feed[0].label, model.data_feed[0].enabled], ["Two", false]);
    s.E.undo();
    model = s.E.elementByIdFromModel(shape.id);
    assert.equal(model.data_feed[0].label, "One", "undo restores the feed");
    // duplicate saves, copies and opens the copy, as one undo step
    s.E.openFeedDialog(model, model.data_feed[0].id);
    const histDup = s.E.state.history.length;
    fd(s, "duplicate").click();
    assert.equal(s.E.state.history.length, histDup + 1, "duplicate is one undo step");
    model = s.E.elementByIdFromModel(shape.id);
    assert.deepEqual(plain(model.data_feed.map((f) => f.label)), ["One", "Copy of One"]);
    assert.equal(s.E.feedDialog.work.label, "Copy of One");
    // an unnamed feed's copy is named by its place, like the card menu does
    assert.equal(s.E.feedCopyLabel({ label: "" }, 1), "Copy of Rule 2");
    // delete asks first
    fd(s, "delete").click();
    const overlays = s.doc.querySelectorAll(".ss-create-overlay");
    const confirmBox = overlays[overlays.length - 1];
    buttonByText(confirmBox, "Delete rule").click();
    await settle();
    model = s.E.elementByIdFromModel(shape.id);
    assert.deepEqual(plain(model.data_feed.map((f) => f.label)), ["One"]);
    assert.equal(dlg(s), null);
    // a broken feed still saves, with a warning
    s.E.openFeedDialog(model, model.data_feed[0].id);
    s.E.feedDialog.work.value.number = "((";
    fd(s, "save").click();
    assert.match(s.toast(), /problems/i);
    // new feeds have no delete/duplicate; saving to a gone element just closes
    s.E.openFeedDialog(model, null);
    assert.equal(fd(s, "delete"), null);
    s.E.feedDialog.elId = "gone";
    assert.equal(s.E.saveFeedDialog(), null);
    assert.equal(dlg(s), null);
});

test("dialog test panel: trace, reset and send to the preview", async () => {
    const s = await blank();
    const shape = await s.add("shape");
    s.E.openFeedDialog(shape, null);
    const w = s.E.feedDialog.work;
    w.source.events = ["poll_state"];
    s.E.renderFeedDialog();
    assert.ok(fdTrace(s).length > 2);
    // Preview closed: Send still works (it opens Preview first)
    assert.equal(fd(s, "send").disabled, false);
    assert.match(fd(s, "send").title, /opens Preview/);
    setValue(s.win, fd(s, "sample"), "[]", ["input"]);
    assert.ok(fdTrace(s).length > 0, "a non-object sample counts as empty");
    buttonByText(dlg(s).querySelector(".ss-fd__side"), "Reset sample").click();
    assert.ok(JSON.parse(fd(s, "sample").value));
    s.E.state.previewToken = "tok";
    s.win.document.getElementById("ss-preview-dialog").removeAttribute("hidden");
    // the preview page: loaded (after the reload Send asks for) with its socket up
    s.$("#ss-preview-iframe").contentWindow = { document: { readyState: "complete" },
        location: { search: "?__preview_token=tok&_cb=99999999999999" }, socket: { connected: true } };
    s.E.renderFeedDialog();
    fd(s, "send").click();
    for (let i = 0; i < 10; i += 1) { s.clock.tick(300); await settle(); }
    const call = s.fetch.calls.find((c) => String(c.url || c[0]).includes("/preview/emit"));
    assert.ok(call, "posted to the preview");
    assert.deepEqual(plain(JSON.parse(call.body).event), "poll_state");
    assert.match(fd(s, "send-status").textContent, /^Sent to Preview at \d+:\d\d\./);
});

test("block outputs: toggles and labels are stored per output", async () => {
    const s = await blank();
    const w = await s.add("wheel");
    const out = collapse(pane(s), "Outputs");
    assert.ok(out);
    assert.match(out.textContent, /Sends: /);
    // Named like the Live data Source tab (rpolish 2).
    assert.match(out.textContent, /pick the "Another template" source/);
    setValue(s.win, out.querySelector(".ss-toggle__input"), false, ["change"]);
    const id = Object.keys(w.output_settings)[0];
    assert.equal(w.output_settings[id].enabled, false);
    setValue(s.win, control(out, "Label"), "Spin result", ["change"]);
    assert.deepEqual(plain(w.output_settings[id]), { enabled: false, label: "Spin result" });
    setValue(s.win, control(out, "Label"), "", ["change"]);
    assert.deepEqual(plain(w.output_settings[id]), { enabled: false });
    assert.deepEqual(plain(s.E.blockOutputSpecs({ type: "shape" })), []);
    s.E.state.catalog = { block_outputs: { text: [{ id: "a", only_when: "counter" }, { id: "b" }] } };
    assert.deepEqual(s.E.blockOutputSpecs({ type: "text" }).map((x) => x.id), ["b"]);
    assert.deepEqual(s.E.blockOutputSpecs({ type: "text", text_mode: "counter" }).map((x) => x.id), ["a", "b"]);
});

/* ------------------------------------------------------------------ list & wheel sections */

test("list section clamps rows and lifetime", async () => {
    const s = await blank();
    const l = await s.add("list");
    setValue(s.win, prop(pane(s), "Max rows").control, "500", ["change"]);
    assert.equal(l.props.max_items, 100);
    setValue(s.win, prop(pane(s), "Max rows").control, "x", ["change"]);
    assert.equal(l.props.max_items, 1);
    setValue(s.win, prop(pane(s), "New rows go").control, "bottom", ["change"]);
    setValue(s.win, prop(pane(s), "Remove rows after (seconds)").control, "-2", ["change"]);
    assert.deepEqual([l.props.newest, l.props.row_lifetime_s], ["bottom", 0]);
});

test("wheel sections: segments add/edit/remove and result label settings", async () => {
    const s = await blank();
    const w = await s.add("wheel");
    const segs = () => pane(s).querySelector(".ss-wheel-slices");
    buttonByText(segs(), "+ Slice").click();
    assert.deepEqual(plain(w.wheel_segments.at(-1)), { label: "New", color: "#64748b" });
    // D14: the new slice's name field has focus (not the page); D10: each field says which slice it is.
    const rows = () => segs().querySelectorAll(".ss-wheel-slice");
    assert.ok(s.doc.activeElement === rows().at(-1).querySelector("input"), "the new slice's name has focus");
    assert.equal(rows()[1].querySelector("input").getAttribute("aria-label"), "Slice 2 name");
    assert.equal(rows()[1].querySelector(".ss-wheel-slice__remove").getAttribute("aria-label"), "Remove slice 2");
    setValue(s.win, segs().querySelector("input"), "Prize", ["change"]);
    assert.equal(w.wheel_segments[0].label, "Prize");
    const chance = () => rows()[1].querySelector(".ss-wheel-slice__chance");
    assert.deepEqual([chance().value, chance().getAttribute("aria-label")], ["1", "Slice 2 chance"]);
    setValue(s.win, chance(), "4", ["change"]);
    assert.equal(w.wheel_segments[1].chance, 4);
    assert.match(chance().title, /about 50%/);
    setValue(s.win, chance(), "0", ["change"]);
    assert.deepEqual([w.wheel_segments[1].chance, chance().value], [0.1, "0.1"]);
    setValue(s.win, chance(), "1", ["change"]);
    assert.ok(!("chance" in w.wheel_segments[1]), "an even wheel is saved as before");
    rows()[1].querySelector(".ss-wheel-slice__remove").click();
    assert.equal(w.wheel_segments.length, 4);
    assert.ok(s.doc.activeElement === rows()[1].querySelector(".ss-wheel-slice__remove"), "focus moves to the next slice's Remove");
    while (w.wheel_segments.length > 1) { buttonByText(segs(), "Remove").click(); }
    const last = buttonByText(segs(), "Remove");
    assert.equal(last.disabled, true, "the last slice can't be removed");
    last.click();
    assert.deepEqual(plain(w.wheel_segments.map((x) => x.label)), ["New"], "no silent reset to the default slices");
    assert.ok(s.doc.activeElement === rows()[0].querySelector("input"), "with Remove disabled, focus goes to the slice left");
    // D2/D10: the result's words stay in Content; its look is in Style under "Result text".
    const styleBody = () => pane(s).querySelector('summary[data-section="Style"]').parentNode;
    const resultLook = () => styleBody().querySelector('.ss-prop-group[data-group="Result text"]');
    assert.ok(resultLook().contains(prop(pane(s), "Location").wrap));
    assert.ok(resultLook().contains(prop(pane(s), "Font size").wrap));
    assert.ok(!resultLook().contains(prop(pane(s), "Format").wrap));
    setValue(s.win, prop(pane(s), "Location").control, "center", ["change"]);
    setValue(s.win, prop(pane(s), "Font size").control, "2", ["change"]);
    assert.equal(w.props.result_font_size, 8);
    setValue(s.win, prop(pane(s), "Font size").control, "x", ["change"]);
    assert.equal(w.props.result_font_size, 14);
    setValue(s.win, prop(pane(s), "Bold").control, true, ["change"]);
    setValue(s.win, prop(pane(s), "Format").control, "", ["change"]);
    setValue(s.win, prop(pane(s), "Hold (seconds)").control, "-1", ["change"]);
    assert.deepEqual([w.props.result_place, w.props.result_bold, w.props.result_format, w.props.result_hold_s], ["center", true, "{label}", 0]);
    const fontSel = prop(pane(s), "Font").control;
    setValue(s.win, fontSel, fontSel.options[1].value, ["change"]);
    assert.equal(w.props.result_font_family, fontSel.options[1].value);
    setValue(s.win, prop(pane(s), "Show result").control, false, ["change"]);
    assert.equal(w.props.show_result, false);
    assert.ok((prop(pane(s), "Location")) === null);
});

/* ------------------------------------------------------------------ transforms */

test("transform helpers: origins, default ranges and sources, ids, mapping and composition", async () => {
    const s = await blank();
    const E = s.E;
    assert.equal(E.transformOriginCss("bottom right"), "right bottom");
    assert.equal(E.transformOriginCss("weird"), "center center");
    assert.deepEqual(plain(E.defaultTransformRanges("scale")), { in_min: 0, in_max: 1000, out_min: 1, out_max: 2 });
    assert.equal(E.defaultTransformRanges("translate_y").out_max, 40);
    assert.equal(E.defaultTransformRanges("rotate").out_max, 45);
    assert.equal(E.defaultTransformRanges("skew_x").out_max, 20);
    assert.deepEqual(plain(E.defaultTransformSource({ id: "c", counter: {} }).value), { kind: "data_source", source: "counter", fallback: "", source_id: "c" });
    assert.equal(E.defaultTransformSource(null).value.source, "");
    const r = { source: { kind: "x", template_output: { match: 1 }, refresh_on: "x" } };
    E.ensureTransformSource(r);
    assert.deepEqual([r.source.kind, r.source.refresh_ms, plain(r.source.refresh_on), plain(r.source.template_output)], ["value", 0, [], { match: {}, template: "", event: "" }]);
    const r2 = {};
    E.ensureTransformSource(r2);
    assert.equal(r2.source.kind, "value");
    assert.equal(E.nextTransformId([{ id: "tf2" }, {}]), "tf3");
    assert.equal(E.nextTransformId(null), "tf1");
    assert.equal(E.mapTransformPreview(50, { in_min: 0, in_max: 100, out_min: 1, out_max: 3 }), 2);
    assert.equal(E.mapTransformPreview("x", { in_min: "x", in_max: "y", out_min: "z", out_max: "w" }), 0);
    assert.equal(E.mapTransformPreview(5, { in_min: 5, in_max: 5, out_min: 1, out_max: 2 }), 1);
    assert.equal(E.mapTransformPreview(500, { in_min: 0, in_max: 10, out_min: 0, out_max: 1 }), 1);
    const c = await s.add("counter");
    c.counter.initial_value = 30;
    assert.equal(E.designTimeTransformInput({ source: { value: { kind: "fixed", value: "7" } } }), 7);
    assert.equal(E.designTimeTransformInput({ source: { value: { kind: "fixed", value: "x" } }, in_min: 2 }), 2);
    assert.equal(E.designTimeTransformInput({ source: { kind: "value", value: { source: "counter." + c.counter.counter_id } } }), 30);
    assert.equal(E.designTimeTransformInput({ source: { value: { source: "counter", source_id: c.counter.counter_id } } }), 30);
    assert.equal(E.designTimeTransformInput({ source: { value: { source: "stats", fallback: "4" } } }), 4);
    assert.equal(E.designTimeTransformInput({ source: { kind: "event" }, in_min: "3" }), 3);
    assert.equal(E.designTimeTransformInput({}), 0);
    const fixed = (property, v, extra = {}) => Object.assign({ property, source: { value: { kind: "fixed", value: v } }, in_min: 0, in_max: 1, out_min: 0, out_max: 1 }, extra);
    assert.equal(E.composeDesignTransform([]), null);
    assert.equal(E.composeDesignTransform([null, { enabled: false, property: "scale" }, { property: "bogus" }]), null);
    assert.deepEqual(plain(E.composeDesignTransform([fixed("translate_y", 1, { out_max: 10 }), fixed("rotate", 1, { out_max: 30 }), fixed("skew_x", 1, { out_max: 5 }), fixed("scale", 1, { out_max: 2, origin: "top left" })])),
        { transform: "translate(0px, 10px) rotate(30deg) skew(5deg, 0deg) scale(2)", origin: "left top" });
    const n = s.doc.createElement("div");
    E.applyDesignTransform(n, [fixed("rotate", 1, { out_max: 90 })]);
    assert.deepEqual([n.style.transform, n.style.transformOrigin], ["rotate(90deg)", "center center"]);
    E.applyDesignTransform(n, [fixed("scale", 1)]);
    assert.deepEqual([n.style.transform, n.style.transformOrigin], ["", ""]);
    E.applyDesignTransform(null, []);
});

test("transform rules UI on a block and on the canvas", async () => {
    const s = await blank();
    const c = await s.add("counter");
    const tf = () => collapse(pane(s), "Transformations");
    assert.match(tf().textContent, /No transform yet/);
    buttonByText(tf(), "+ Add transform").click();
    const rule = c.transforms[0];
    assert.deepEqual([rule.id, rule.property, rule.source.value.source, rule.source.value.source_id], ["tf1", "scale", "counter", c.counter.counter_id]);
    assert.equal(node(s, c).style.transform, "", "scale 1 (counter at 0) is no transform");
    // untouched ranges follow the property; edited ones stay
    setValue(s.win, control(tf(), "Property"), "translate_x", ["change"]);
    assert.deepEqual([rule.in_min, rule.in_max, rule.out_min, rule.out_max], [0, 100, 0, 40], "default ranges switch with the property");
    setValue(s.win, control(tf(), "Output max"), "70", ["change"]);
    setValue(s.win, control(tf(), "Property"), "skew_x", ["change"]);
    assert.equal(rule.out_max, 70, "edited ranges are kept");
    setValue(s.win, control(tf(), "Output max"), "40", ["change"]);
    setValue(s.win, control(tf(), "Property"), "translate_x", ["change"]);
    setValue(s.win, control(tf(), "Property"), "rotate", ["change"]);
    assert.deepEqual([rule.out_min, rule.out_max], [0, 45]);
    setValue(s.win, control(tf(), "Origin"), "top right", ["change"]);
    setValue(s.win, control(tf(), "Input min"), "x", ["change"]);
    setValue(s.win, control(tf(), "Input max"), "10", ["change"]);
    setValue(s.win, control(tf(), "Output min"), "0", ["change"]);
    setValue(s.win, control(tf(), "Output max"), "90", ["change"]);
    assert.deepEqual([rule.property, rule.origin, rule.in_min, rule.in_max, rule.out_max], ["rotate", "top right", 0, 10, 90]);
    const fixedToggle = () => tf().querySelectorAll(".ss-form-row--inline").find((r) => r.textContent === "Use a fixed number").querySelector("input");
    setValue(s.win, fixedToggle(), true, ["change"]);
    assert.equal(rule.source.value.kind, "fixed");
    setValue(s.win, control(tf(), "Fixed number"), "5", ["change"]);
    assert.equal(rule.source.value.value, 5);
    assert.equal(node(s, c).style.transform, "rotate(45deg)");
    rule.source.value.value = "x";
    s.select(c.id);
    setValue(s.win, fixedToggle(), false, ["change"]);
    assert.equal(rule.source.value.kind, "data_source");
    setValue(s.win, fixedToggle(), true, ["change"]);
    assert.equal(rule.source.value.value, 0, "a non-numeric fixed value restarts at the input min");
    setValue(s.win, tf().querySelector(".ss-feed__head .ss-toggle__input"), false, ["change"]);
    assert.equal(rule.enabled, false);
    assert.equal(node(s, c).style.transform, "");
    const tfSum = () => pane(s).querySelectorAll("summary.ss-collapse__summary").find((x) => x.dataset.section === "Transformations").querySelector(".ss-collapse__sum").textContent;
    assert.equal(tfSum(), "0 active · 1 off", "a switched-off rule is not counted as active");
    assert.equal(s.E.transformSectionSummary([]), "None");
    assert.equal(s.E.transformSectionSummary([{ enabled: true }, {}, { enabled: false }]), "2 active · 1 off");
    buttonByText(tf(), "Remove").click();
    assert.equal(c.transforms.length, 0);
    // canvas-level transforms live on the Canvas tab
    s.E.state.selectedId = null;
    s.E.renderCanvasPanel();
    const canvasHost = s.$("#ss-pane-canvas");
    buttonByText(canvasHost, "+ Add transform").click();
    assert.equal(s.E.state.model.canvas_transforms.length, 1);
    assert.match(canvasHost.textContent + s.$("#ss-pane-canvas").textContent, /Size/);
});

/* ------------------------------------------------------------------ placement & stage */

test("placement anchors, resolved positions and syncing offsets back", async () => {
    const s = await blank();
    const E = s.E;
    assert.deepEqual(plain(E.placementBase(200, 100, 50, 20, "center", "center")), { x: 75, y: 40 });
    assert.deepEqual(plain(E.placementBase(200, 100, 50, 20, "right", "bottom")), { x: 150, y: 80 });
    assert.deepEqual(plain(E.placementBase(200, 100, 50, 20)), { x: 0, y: 0 });
    const parent = { id: "box", size: { w: 200, h: 100 } };
    const child = { id: "c", parent_id: "box", position: { x: 5, y: 6 }, size: { w: 50, h: 20 } };
    E.ensurePlacementDefaults(child);
    assert.deepEqual(plain(child.placement), { anchor_h: "left", anchor_v: "top", offset_x: 5, offset_y: 6 });
    child.placement = { offset_x: null };
    E.ensurePlacementDefaults(child);
    assert.deepEqual(plain(child.placement), { offset_x: 0, anchor_h: "left", anchor_v: "top", offset_y: 0 });
    E.ensurePlacementDefaults({ position: {} });
    child.placement = { anchor_h: "right", anchor_v: "bottom", offset_x: "-10", offset_y: 5 };
    assert.deepEqual(plain(E.resolvePlacementPosition(child, parent)), { x: 140, y: 85 });
    assert.deepEqual(plain(E.resolvePlacementPosition({ position: { x: 1 } }, null)), { x: 1, y: 0 });
    assert.deepEqual(plain(E.resolvePlacementPosition({}, parent)), { x: 0, y: 0 });
    E.applyPlacementToPosition(child, parent);
    assert.deepEqual(plain(child.position), { x: 140, y: 85 });
    child.position = { x: 100, y: 10 };
    E.syncPlacementFromPosition(child, parent);
    assert.deepEqual([child.placement.offset_x, child.placement.offset_y], [-50, -70]);
    E.syncPlacementFromPosition(child, null);
    E.applyPlacementToPosition(child, null);
    child.placement.anchor_h = "left"; child.placement.anchor_v = "top"; child.placement.offset_x = -500;
    E.applyPlacementToPosition(child, parent);
    assert.equal(child.position.x, -500, "not clamped: the overlay draws it past the edge too");
    assert.equal(E.pidNorm(""), null);
    assert.equal(E.cssEscapeSs('a"b'), 'a\\"b');
    s.win.CSS = undefined;
    assert.equal(E.cssEscapeSs('a"b\\'), 'a\\"b\\\\');
    assert.equal(E.domNodeForCanvasElement(null, "x"), null);
});

test("placement section: presets and offsets move a block inside its container", async () => {
    const s = await blank();
    const box = await s.add("container", 0, 0);
    const child = await s.add("shape", 10, 10, null, box.id);
    const sec = () => sectionByTitle(pane(s), "Placement in container");
    assert.ok(sec());
    const btns = sec().querySelectorAll(".ss-placement-grid__btn");
    assert.equal(btns.length, 9);
    btns[8].click();
    assert.deepEqual([child.placement.anchor_h, child.placement.anchor_v], ["right", "bottom"]);
    assert.deepEqual(plain(child.position), { x: box.size.w - child.size.w, y: 0 }, "a child taller than its box stays at y 0");
    assert.ok(sec().querySelectorAll(".ss-placement-grid__btn")[8].classList.contains("is-active"));
    sec().querySelectorAll(".ss-placement-grid__btn")[4].click();
    setValue(s.win, control(sec(), "Offset X"), "7", ["change"]);
    setValue(s.win, control(sec(), "Offset Y"), "x", ["change"]);
    assert.deepEqual([child.placement.offset_x, child.placement.offset_y], [7, 0]);
    assert.equal(child.position.x, Math.trunc((box.size.w - child.size.w) / 2) + 7);
    const host = s.doc.createElement("div");
    s.E.renderPlacementInContainerSection(host, { parent_id: "missing" });
    s.E.renderPlacementInContainerSection(host, {});
    assert.equal(host.children.length, 0);
});

test("layoutPointOnStage adds up container offsets", async () => {
    const s = await blank();
    const outer = await s.add("container", 100, 50);
    outer.size = { w: 600, h: 400 }; // room for the nested container where it is dropped
    const inner = await s.add("container", 10, 5, null, outer.id);
    inner.size = { w: 300, h: 200 };
    const leaf = await s.add("shape", 1, 2, null, inner.id);
    assert.deepEqual(plain(s.E.layoutPointOnStage(leaf)), { x: 111, y: 57 });
    assert.deepEqual(plain(s.E.layoutPointOnStage({ parent_id: "gone", position: { x: 3, y: 4 } })), { x: 3, y: 4 });
    assert.deepEqual(plain(s.E.layoutPointOnStage(null)), { x: 0, y: 0 });
});

test("client coordinates map to stage and block space, with or without CSS transforms", async () => {
    const s = await blank();
    const stage = s.$("#ss-stage");
    stage._rect = { left: 20, top: 30, width: 800, height: 400 };
    assert.deepEqual(plain(s.E.clientToStageLocal(120, 80)), { x: 100, y: 50 });
    const box = await s.add("container", 100, 10);
    assert.deepEqual(plain(s.E.clientPointInNode(node(s, box), 220, 60)), { x: 100, y: 20 });
    assert.deepEqual(plain(s.E.clientPointInNode(stage, 120, 80)), { x: 100, y: 50 });
    assert.deepEqual(plain(s.E.clientPointInNode(null, 120, 80)), { x: 100, y: 50 });
    // a scaled stage: DOMMatrix is used to invert the transform
    class DOMPoint { constructor(x, y) { this.x = x; this.y = y; } }
    class DOMMatrix {
        constructor(t) { this.k = Number(/scale\(([\d.]+)\)/.exec(t)[1]); }
        inverse() { const m = new DOMMatrix("scale(1)"); m.k = 1 / this.k; return m; }
        transformPoint(p) { return new DOMPoint(p.x * this.k, p.y * this.k); }
    }
    s.win.DOMMatrix = DOMMatrix;
    s.win.DOMPoint = DOMPoint;
    stage.style.transform = "scale(0.5)";
    stage.style.transformOrigin = "0px 0px";
    stage.parentNode._rect = { left: 20, top: 30, width: 1000, height: 1000 };
    stage._rect = { left: 0, top: 0, width: 400, height: 200 };
    assert.deepEqual(plain(s.E.clientToStageLocal(70, 80)), { x: 100, y: 100 });
    node(s, box).style.transform = "scale(2)";
    node(s, box).style.transformOrigin = "0px 0px";
    assert.deepEqual(plain(s.E.clientPointInNode(node(s, box), 70, 80)), { x: 0, y: 45 });
    s.win.DOMMatrix = function () { throw new Error("unsupported"); };
    assert.deepEqual(plain(s.E.clientToStageLocal(70, 80)), { x: 50, y: 50 });
    assert.deepEqual(plain(s.E.clientPointInNode(node(s, box), 70, 80)), { x: -50, y: 40 });
    stage.remove();
    assert.deepEqual(plain(s.E.clientToStageLocal(1, 1)), { x: 0, y: 0 });
});

test("dragging a block moves it, reparents into containers and back out with Alt", async () => {
    const s = await blank();
    const box = await s.add("container", 300, 100);
    const shape = await s.add("shape", 10, 10);
    const n = () => node(s, shape);
    node(s, box)._rect = { left: 300, top: 100, width: 240, height: 120 };
    // a click without moving only selects
    fire(s.win, n(), "mousedown", { clientX: 15, clientY: 15 });
    fire(s.win, s.doc, "mouseup", { clientX: 15, clientY: 15 });
    assert.deepEqual(plain(shape.position), { x: 10, y: 10 });
    assert.equal(s.E.state.selectedId, shape.id);
    // drag into the container
    fire(s.win, n(), "mousedown", { clientX: 15, clientY: 15 });
    fire(s.win, s.doc, "mousemove", { clientX: 16, clientY: 16 });
    s.doc._elementFromPoint = node(s, box);
    fire(s.win, s.doc, "mousemove", { clientX: 325, clientY: 125 });
    assert.deepEqual(plain(shape.position), { x: 320, y: 120 });
    assert.ok(node(s, box).classList.contains("ss-drop-target"));
    fire(s.win, s.doc, "mouseup", { clientX: 325, clientY: 125 });
    assert.equal(shape.parent_id, box.id);
    assert.deepEqual(plain(shape.position), { x: 20, y: 20 });
    assert.deepEqual([shape.placement.offset_x, shape.placement.offset_y], [20, 20]);
    node(s, box)._rect = { left: 300, top: 100, width: 240, height: 120 }; // the stage was redrawn
    s.doc._elementFromPoint = node(s, box);
    // drag within the container keeps the parent and updates the offset
    const child = () => node(s, shape);
    child()._rect = { left: 320, top: 120, width: 120, height: 120 };
    fire(s.win, child(), "mousedown", { clientX: 330, clientY: 130 });
    fire(s.win, s.doc, "mousemove", { clientX: 340, clientY: 140 });
    fire(s.win, s.doc, "mouseup", { clientX: 340, clientY: 140 });
    assert.equal(shape.parent_id, box.id);
    assert.equal(shape.placement.offset_x, 30);
    // Alt-drag out to the canvas root
    fire(s.win, child(), "mousedown", { clientX: 340, clientY: 140 });
    fire(s.win, s.doc, "mousemove", { clientX: 600, clientY: 300, altKey: true });
    assert.ok(s.$("#ss-stage").classList.contains("ss-drop-target-root"));
    fire(s.win, s.doc, "mouseup", { clientX: 600, clientY: 300, altKey: true });
    assert.equal(shape.parent_id, undefined);
    assert.ok(shape.position.x > 300);
    fire(s.win, s.doc, "mousemove", { clientX: 1, clientY: 1 });
    fire(s.win, s.doc, "mouseup", {});
    s.clock.tick(300);
    assert.equal(s.E.state.dirty, true);
});

test("dropping on a non-container target, dragging out of a parent, legacy blocks don't reparent", async () => {
    const s = await blank();
    const E = s.E;
    const box = await s.add("container", 0, 0);
    const a = await s.add("shape", 5, 5, null, box.id);
    node(s, box)._rect = { left: 0, top: 0, width: 240, height: 120 };
    // dragging out of the previous parent's rectangle drops to root
    fire(s.win, node(s, a), "mousedown", { clientX: 10, clientY: 10 });
    fire(s.win, s.doc, "mousemove", { clientX: 500, clientY: 300 });
    fire(s.win, s.doc, "mouseup", { clientX: 500, clientY: 300 });
    assert.equal(a.parent_id, undefined);
    // repositioning onto something that isn't a container keeps it at root
    const shape = await s.add("shape", 50, 50);
    E.repositionModelElementForDropTarget(a, node(s, a), shape.id);
    assert.equal(a.parent_id, undefined);
    E.repositionModelElementForDropTarget(a, null, box.id);
    const legacy = await bootEditor({ template: "follow" });
    const el = legacy.E.state.model.elements.find((e) => e.position && e.position.x != null);
    const ln = legacy.$('.ss-element[data-spore-id="' + el.id + '"]');
    const x0 = el.position.x;
    fire(legacy.win, ln, "mousedown", { clientX: 0, clientY: 0 });
    fire(legacy.win, legacy.doc, "mousemove", { clientX: 30, clientY: 0 });
    fire(legacy.win, legacy.doc, "mouseup", { clientX: 30, clientY: 0 });
    assert.equal(el.position.x, x0 + 30);
    assert.equal(el.parent_id, undefined);
});

test("the resize handle sets the size with minimums and updates the placement offset", async () => {
    const s = await blank();
    const box = await s.add("container", 0, 0);
    const shape = await s.add("shape", 10, 10, null, box.id);
    const handle = () => node(s, shape).querySelector(".ss-element__handle");
    fire(s.win, handle(), "mousedown", { clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { clientX: 30, clientY: -500 });
    assert.deepEqual(plain(shape.size), { w: 150, h: 12 });
    fire(s.win, s.doc, "mouseup", {});
    fire(s.win, s.doc, "mousemove", { clientX: 90, clientY: 90 });
    assert.deepEqual(plain(shape.size), { w: 150, h: 12 }, "no resizing after mouseup");
    fire(s.win, handle(), "mousedown", { clientX: 0, clientY: 0 });
    fire(s.win, s.doc, "mouseup", {});
    fire(s.win, node(s, shape), "mousedown", { target: handle() });
});

test("applyPropsToNode styles text, alignment and borders", async () => {
    const s = await blank();
    const t = await s.add("text", 0, 0, { color: "red", background_color: "#000", font_size: 20, font_weight: "bold", text_align: "right", letter_spacing: 2, line_height_px: 30, font_style: "italic", text_underline: true, vertical_align: "center", border_radius: 3, border_width: 1, border_color: "blue", opacity: 0.5 });
    const n = node(s, t);
    assert.deepEqual([n.style.color, n.style.fontSize, n.style.fontWeight, n.style.textAlign, n.style.letterSpacing, n.style.lineHeight, n.style.fontStyle, n.style.textDecoration, n.style.justifyContent, n.style.borderRadius, n.style.borderWidth, n.style.borderStyle, n.style.borderColor, n.style.opacity],
        ["red", "20px", "bold", "right", "2px", "30px", "italic", "underline", "center", "3px", "1px", "solid", "blue", "0.5"]);
    t.props.vertical_align = "bottom";
    t.props.font_style = "";
    s.E.renderStage();
    assert.equal(node(s, t).style.justifyContent, "flex-end");
    assert.equal(node(s, t).style.fontStyle, "");
    t.props.vertical_align = "top";
    s.E.renderStage();
    assert.equal(node(s, t).style.display, "");
    // The track clips the fill (border-box, so its border isn't cut off); the block itself
    // doesn't clip, so its resize handle shows whole.
    const bar = await s.add("progress_bar");
    assert.equal(node(s, bar).style.overflow, "");
    assert.ok(!node(s, bar).classList.contains("ss-element--clips"));
    const track = node(s, bar).firstChild;
    assert.deepEqual([track.style.boxSizing, track.style.overflow], ["border-box", "hidden"]);
});

/* ------------------------------------------------------------------ legacy property panels */

test("legacy JSON-only fields edit their config value by field type", async () => {
    const s = await bootEditor({ template: "raids" });
    const els = s.E.state.model.elements;
    const pick = (t) => els.find((e) => e.legacy_field && String(e.legacy_field.type).toLowerCase() === t);
    const num = pick("number");
    s.select(num.id);
    assert.match(pane(s).textContent, /Older template: changes here are saved to its settings/);
    assert.doesNotMatch(pane(s).textContent, /Read-only|JSON config/);
    setValue(s.win, control(pane(s), "Value"), "42", ["change"]);
    assert.equal(num.props.value, 42);
    setValue(s.win, control(pane(s), "Value"), "", ["change"]);
    assert.equal(num.props.value, null);
    const sel = pick("select");
    s.select(sel.id);
    const sc = control(pane(s), "Value");
    setValue(s.win, sc, sc.options.at(-1).value, ["change"]);
    assert.equal(sel.props.value, sc.options.at(-1).value);
    const cb = pick("checkbox");
    s.select(cb.id);
    const toggle = pane(s).querySelector(".ss-toggle__input");
    setValue(s.win, toggle, !toggle.checked, ["change"]);
    assert.equal(cb.props.value, toggle.checked);
    const txt = pick("text");
    s.select(txt.id);
    setValue(s.win, control(pane(s), "Value"), "hello", ["change"]);
    assert.equal(txt.props.value, "hello");
    const host = s.doc.createElement("div");
    const fake = (type, extra) => Object.assign({ id: "f", props: { value: null }, legacy_field: Object.assign({ type, label: "L", description: "D", min: 0, max: 5, step: 1 }, extra) }, {});
    for (const t of ["textarea", "color", "toggle", "switch", "number", "weird"]) {
        const f = fake(t);
        s.E.renderLegacyProperties(host, f);
    }
    const area = host.querySelector("textarea");
    setValue(s.win, area, "multi", ["change"]);
    const colorEl = fake("color");
    colorEl.props.value = "linear-gradient(red, blue)";
    const ch = s.doc.createElement("div");
    s.E.renderLegacyProperties(ch, colorEl);
    const colorText = ch.querySelector(".ss-color__text");
    setValue(s.win, colorText, "#123456", ["change"]);
    assert.equal(colorEl.props.value, "#123456");
    s.E.renderLegacyProperties(s.doc.createElement("div"), { id: "x", props: {} });
});

test("reverse-parsed legacy elements edit position, size and bound style props", async () => {
    const s = await bootEditor({ template: "title" });
    const el = s.E.state.model.elements.find((e) => e.legacy_bindings && e.legacy_bindings["props.background_color"]);
    s.select(el.id);
    assert.match(pane(s).textContent, /Older template: .*Moving, resizing and the values above are saved/);
    assert.doesNotMatch(pane(s).textContent, /Reverse-parsed|JSON config/);
    const h0 = el.size.h;
    setValue(s.win, control(pane(s), "X"), "-5", ["change"]);
    setValue(s.win, control(pane(s), "Y"), "15", ["change"]);
    setValue(s.win, control(pane(s), "W"), "3", ["change"]);
    setValue(s.win, control(pane(s), "H"), "x", ["change"]);
    // W/H share the canvas resize minimum (20 x 12); text that is not a number keeps the size.
    assert.deepEqual([el.position.x, el.position.y, el.size.w, el.size.h], [0, 15, 20, h0]);
    // the fields show what the model kept
    assert.deepEqual(["X", "W", "H"].map((l) => control(pane(s), l).value), ["0", "20", String(h0)]);
    setValue(s.win, control(pane(s), "Background"), "#222", ["change"]);
    setValue(s.win, control(pane(s), "Border radius (px)"), "", ["change"]);
    assert.deepEqual([el.props.background_color, el.props.border_radius], ["#222", null]);
    setValue(s.win, control(pane(s), "Border radius (px)"), "6", ["change"]);
    assert.equal(el.props.border_radius, 6);
    const host = s.doc.createElement("div");
    const fake = { id: "z", type: "text", legacy_anchor: { x: "right", y: "bottom" }, legacy_bindings: { "props.color": "C", "props.font_size": "F", "position.x": "PX" }, props: {} };
    s.E.renderReverseParsedLegacyProperties(host, fake);
    assert.ok(control(host, "X (anchored right)"));
    assert.ok(control(host, "Y (anchored bottom)"));
    setValue(s.win, host.querySelector(".ss-color__text"), "#abc", ["change"]);
    setValue(s.win, control(host, "Font size (px)"), "18", ["change"]);
    assert.deepEqual([fake.props.color, fake.props.font_size], ["#abc", 18]);
    const bare = { id: "q", type: "text" };
    s.E.renderReverseParsedLegacyProperties(s.doc.createElement("div"), bare);
    const h2 = s.doc.createElement("div");
    s.E.renderReverseParsedLegacyProperties(h2, bare);
    setValue(s.win, control(h2, "X"), "4", ["change"]);
    setValue(s.win, control(h2, "W"), "40", ["change"]);
    assert.deepEqual([bare.position.x, bare.size.w], [4, 40]);
});

/* ------------------------------------------------------------------ schema properties */

test("schema properties: text, select, number, colour, font, bold/italic/checkbox and clock offsets", async () => {
    const s = await blank();
    const E = s.E;
    const host = () => s.doc.createElement("div");
    const t = await s.add("text");
    const run = (entry, el = t, mode = "static", img = "static") => { const h = host(); E.appendSchemaProperty(h, el, entry, mode, img); return h; };
    const ctl = (h, sel) => { const c = h.querySelector(".ss-form-prop").children[1]; return c.matches(sel) ? c : c.querySelector(sel); };
    let h = run({ key: "text", label: "Text", type: "textarea" });
    setValue(s.win, ctl(h, "textarea"), "Hi", ["change"]);
    assert.equal(t.props.text, "Hi");
    assert.equal(run({ key: "text", type: "textarea" }, t, "counter").children.length, 0, "counter text comes from the format");
    h = run({ key: "font_size", label: "Size", type: "number", step: 1, min: 0, max: 200 });
    setValue(s.win, ctl(h, "input"), "", ["change"]);
    assert.equal(t.props.font_size, null);
    h = run({ key: "text_align", label: "Align", type: "select", options: ["left", "right"] });
    setValue(s.win, ctl(h, "select"), "right", ["change"]);
    assert.equal(t.props.text_align, "right");
    h = run({ key: "color", label: "Color", type: "color" });
    setValue(s.win, h.querySelector(".ss-color__text"), "#010203", ["change"]);
    assert.equal(t.props.color, "#010203");
    E.state.defaultFonts = [{ filename: "A.ttf", label: "Font A" }];
    h = run({ key: "font_family", label: "Font", type: "font" });
    setValue(s.win, ctl(h, "select"), "A.ttf", ["change"]);
    assert.equal(t.props.font_family, "A.ttf");
    for (const [entry, key, want] of [[{ key: "font_weight", type: "bold" }, "font_weight", "bold"], [{ key: "font_style", type: "italic" }, "font_style", "italic"], [{ key: "text_underline", type: "checkbox" }, "text_underline", true]]) {
        h = run(Object.assign({ label: "x" }, entry));
        setValue(s.win, h.querySelector(".ss-toggle__input"), true, ["change"]);
        assert.equal(t.props[key], want);
        setValue(s.win, h.querySelector(".ss-toggle__input"), false, ["change"]);
    }
    assert.equal(t.props.font_weight, "normal");
    h = run({ key: "letter_spacing", label: "Kerning", type: "number" });
    setValue(s.win, ctl(h, "input"), "3", ["change"]);
    assert.equal(t.props.letter_spacing, 3);
    const clock = await s.add("clock");
    assert.equal(run({ key: "timezone_offset_minutes", type: "number" }, clock).children.length, 0);
    clock.props.timezone = "offset";
    assert.equal(run({ key: "timezone_offset_minutes", type: "number", label: "o" }, clock).children.length, 1);
    h = run({ key: "timezone", label: "Timezone", type: "select", options: ["local", "offset"] }, clock);
    setValue(s.win, ctl(h, "select"), "local", ["change"]);
    const img = await s.add("image");
    assert.equal(run({ key: "src", type: "text" }, img, "static", "from_counter").children.length, 0);
    E.state.assetSnapshot = { files: [{ kind: "image", url: "/a.png", name: "a.png" }] };
    h = run({ key: "src", label: "Source URL", type: "text" }, img);
    setValue(s.win, ctl(h, "select"), "/a.png", ["change"]);
    assert.equal(img.props.src, "/a.png");
    const audio = await s.add("audio");
    h = run({ key: "fade_in_ms", label: "Fade-in", type: "number" }, audio);
    setValue(s.win, ctl(h, "input"), "9000", ["change"]);
    assert.equal(audio.props.fade_in_ms, 9000);
    assert.equal(s.$("#ss-duration-min-label").textContent, "At least 9.0 s, so every animation can finish.");
    h = run({ key: "fade_out_ms", label: "Fade-out", type: "checkbox" }, audio);
    setValue(s.win, h.querySelector(".ss-toggle__input"), true, ["change"]);
});

test("Live data cards say where an older amount setup gets its amount (BH10)", async () => {
    const s = await blank();
    const c = await s.add("counter");
    const feed = s.E.newFeedFor(c, { label: "Gifts" });
    feed.actions = [{ target: feed.actions[0] ? feed.actions[0].target : "counter_add", amount: "result",
        options: { delta: { kind: "data_source", source: "alert.gift_qty" } } }];
    c.data_feed = [s.E.normalizeFeed(feed)];
    s.select(c.id);
    const value = feedCard(s).querySelector('.ss-flow__step[data-step="value"]').textContent;
    assert.match(value, /the live value of Gift sub quantity/);
    assert.ok(!/The event's own value/.test(value));
    assert.match(feedCard(s).querySelector('.ss-flow__step[data-step="action"]').textContent, /Gift sub quantity/);
});

test("source controls: up and down change the order in the tab, one undo step, focus stays on the arrow", async () => {
    const s = await blank();
    s.E.state.model.dynamic_controls = { elements: ["a", "b", "c"].map((id) => ({ type: "button", id, label: id.toUpperCase(), action: "x" })) };
    s.E.renderSourceControlsPanel();
    const ids = () => s.E.state.model.dynamic_controls.elements.map((c) => c.id).join("");
    const arrow = (row, dir) => s.$$("#ss-sourcecontrols-host .ss-binding-row")[row].querySelector("[data-ss-fkey='" + dir + "']");
    assert.equal(arrow(0, "up").disabled, true);
    assert.equal(arrow(2, "down").disabled, true);
    assert.equal(arrow(1, "up").getAttribute("aria-label"), "Move B up");
    const steps = s.E.state.history.length;
    arrow(0, "down").click();
    assert.equal(ids(), "bac");
    assert.equal(s.doc.activeElement, arrow(1, "down"));
    arrow(1, "down").click();
    assert.equal(ids(), "bca");
    assert.equal(s.doc.activeElement, arrow(2, "up"), "at the end: the other arrow");
    assert.equal(s.E.state.history.length, steps + 2);
    s.E.undo();
    assert.equal(ids(), "bac");
    s.E.state.model.dynamic_controls.elements.length = 1;
    s.E.renderSourceControlsPanel();
    assert.equal(arrow(0, "up"), null, "nothing to order");
});
