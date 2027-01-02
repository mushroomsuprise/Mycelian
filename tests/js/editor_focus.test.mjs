// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio focus and keyboard (a11y QA bundle "focus"): Ctrl/Cmd+S keeps you typing, redraws
// (undo/redo, rule edits) keep focus on the same control, the preview and palette move focus where
// they send you, and controls have names a screen reader can say.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel, buttonByText, control, setValue } from "./helpers/editor_env.mjs";

async function blank(extra = {}, opts = {}) {
    return bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", extra) } }, opts));
}
const bhost = (s) => s.$("#ss-bindings-host");
const bcards = (s) => bhost(s).querySelectorAll(".ss-rules > .ss-feed[data-feed-id]");
const saveKey = (s, target) => fire(s.win, target, "keydown", { key: "s", metaKey: true, code: "KeyS" });
/* A real browser fires change when a field whose value changed loses focus. */
function changeOnBlur(win, field) {
    let typed = false;
    field.addEventListener("input", () => { typed = true; });
    field.addEventListener("blur", () => { if (typed) { typed = false; field.dispatchEvent(new win.Event("change", { bubbles: true })); } });
}

test("A3: Ctrl/Cmd+S while typing in an inspector field saves it and keeps focus and caret there", async () => {
    const s = await blank();
    await s.add("text", 10, 10, { text: "Hello" });
    const host = s.$("#ss-properties-host");
    const ta = host.querySelector("textarea");
    assert.ok(ta, "the Text box");
    changeOnBlur(s.win, ta);
    ta.focus();
    ta.value = "Hello there";
    ta.dispatchEvent(new s.win.Event("input", { bubbles: true }));
    ta.selectionStart = 5;
    ta.selectionEnd = 5;
    saveKey(s, ta);
    await settle();
    assert.equal(s.saved.length, 1, "saved");
    assert.equal(s.saved[0].model.elements[0].props.text, "Hello there", "the half-typed text is in the save");
    const now = s.doc.activeElement;
    assert.notEqual(now, s.doc.body, "not dropped to <body>");
    assert.equal(now.tagName, "TEXTAREA");
    assert.equal(now.value, "Hello there");
    assert.deepEqual([now.selectionStart, now.selectionEnd], [5, 5], "the caret stays where it was");
});

test("A2: Ctrl/Cmd+S in the Advanced JS dialog (over the settings sheet) keeps the caret in the editor", async () => {
    const s = await blank();
    s.win.SporeStudioShell.openSettings("code");
    s.win.SporeJsEditor.open();
    const ta = s.$("#ss-js-input");
    ta.focus();
    assert.equal(s.doc.activeElement, ta);
    saveKey(s, ta);
    await settle();
    assert.equal(s.saved.length, 1);
    assert.equal(s.doc.activeElement, ta, "still typing in the editor");
    s.win.SporeStudioShell.closeSettings();
});

test("VS1: Ctrl/Cmd+S in a Stream Deck field saves what you typed and keeps focus and caret there", async () => {
    const s = await blank();
    s.win.SporeStudioShell.openSettings("streamdeck");
    const host = s.$("#ss-streamdeck-host");
    host.querySelector("[data-ss-fkey='sd-add']").click();
    const fields = [host.querySelector("textarea"), host.querySelector("[data-ss-fkey='name']"), host.querySelector("[data-ss-fkey='event']")];
    for (const [i, field] of fields.entries()) {
        assert.ok(field, "field " + i);
        changeOnBlur(s.win, field);
        field.focus();
        field.value += "abc";
        field.dispatchEvent(new s.win.Event("input", { bubbles: true }));
        const end = field.value.length;
        field.selectionStart = end;
        field.selectionEnd = end;
        saveKey(s, field);
        await settle();
        const now = s.doc.activeElement;
        assert.notEqual(now, s.doc.body, "field " + i + ": not dropped to <body>");
        assert.equal(now, field, "field " + i + ": still in the same field");
        assert.deepEqual([now.selectionStart, now.selectionEnd], [end, end], "field " + i + ": caret kept");
    }
    assert.equal(s.saved.length, 3);
    const sd = s.saved[2].model.streamdeck_options;
    assert.match(sd.description, /abc$/, "the half-typed text is in the save");
    const action = Object.values(sd.actions)[0];
    assert.match(action.name, /abc$/);
    assert.match(action.event, /abc$/);
    s.win.SporeStudioShell.closeSettings();
});

test("A16: opening Custom code (focus passes through the code box) adds no undo step", async () => {
    const s = await blank();
    // The first render fills canvas_transforms in after the loaded snapshot.
    const before = s.E.state.history.length;
    const box = s.$("#ss-advanced-js");
    box.focus();
    box.blur();
    assert.equal(s.E.state.history.length, before, "no empty step");
    box.focus();
    box.value = "a();";
    box.dispatchEvent(new s.win.Event("input", { bubbles: true }));
    box.blur();
    assert.equal(s.E.state.history.length, before + 1, "typing is one step");
});

test("redraws keep focus: same control by its label and rule, else its rule, else the canvas", async () => {
    const s = await blank();
    const t = await s.add("text");
    t.data_feed = [];
    s.E.pushHistory();
    s.E.renderBindings();
    // Add two rules (Save in the rule window is one step each).
    for (const id of ["show_follow", "show_sub"]) {
        s.E.startRuleFromRecipe(s.E.selectedElement(), s.E.ruleRecipesFor(s.E.selectedElement()).find((r) => r.id === id));
        s.E.saveFeedDialog();
    }
    const sw = (i) => bcards(s)[i].querySelector(".ss-feed__head input");
    const before = sw(1);
    before.focus();
    // The switch redraws the Behavior pane: focus stays on the (new) switch of the same rule.
    before.checked = false;
    before.dispatchEvent(new s.win.Event("change", { bubbles: true }));
    const now = s.doc.activeElement;
    assert.notEqual(now, before, "the pane was redrawn");
    assert.equal(now, sw(1), "the same switch in the redrawn rule");
    // Undo the switch: still on that switch.
    fire(s.win, now, "keydown", { key: "z", metaKey: true, code: "KeyZ" });
    assert.equal(s.E.selectedElement().data_feed[1].enabled, true);
    assert.equal(s.doc.activeElement, sw(1));
    // Undo the added rule: the rule is gone, so the switch of the rule now in its place (L17),
    // never the canvas (where Delete would remove the block).
    fire(s.win, s.doc.activeElement, "keydown", { key: "z", metaKey: true, code: "KeyZ" });
    assert.equal(bcards(s).length, 1);
    assert.ok(s.doc.activeElement === sw(0), "the remaining rule's switch");
    // Undo the first rule too: no card left, so + New rule.
    fire(s.win, s.doc.activeElement, "keydown", { key: "z", metaKey: true, code: "KeyZ" });
    assert.equal(bcards(s).length, 0);
    assert.ok(s.doc.activeElement === s.$("#ss-bindings-host .ss-rules__add .ss-btn--primary"), "+ New rule");
    // A focused control outside the Rules list still falls back to the canvas.
    s.$("#ss-btn-undo").focus();
    s.E.keepFocus(() => { s.$("#ss-btn-undo").remove(); });
    assert.ok(s.doc.activeElement === s.$("#ss-stage"), "the canvas");
    // Nothing focused before a redraw: nothing is focused after it either.
    s.doc.activeElement.blur();
    s.E.renderAll();
    assert.equal(s.doc.activeElement, s.doc.body);
});

test("keepFocus falls back to the rule the control was in", async () => {
    const s = await blank();
    const t = await s.add("text");
    t.data_feed = [{ id: "r1", source: { kind: "event", events: ["next_alert"] }, actions: [{ target: "show" }] },
        { id: "r2", source: { kind: "event", events: ["poll_state"] }, actions: [{ target: "hide" }] }];
    s.E.renderBindings();
    const more = bcards(s)[1].querySelector('.ss-feed__head button[data-feed-btn="more"]');
    more.focus();
    s.E.keepFocus(() => {
        s.E.renderBindings();
        // The redrawn rule has no ⋯ any more.
        bcards(s)[1].querySelector('.ss-feed__head button[data-feed-btn="more"]').remove();
    });
    assert.ok(bcards(s)[1].contains(s.doc.activeElement), "a control of the same rule");
});

test("the last Undo turns its button off: focus moves to Redo, not <body>", async () => {
    const s = await blank();
    await s.add("text");
    const undoBtn = s.$("#ss-btn-undo");
    undoBtn.focus();
    while (!undoBtn.disabled) { undoBtn.click(); }
    assert.equal(s.doc.activeElement, s.$("#ss-btn-redo"));
    const redoBtn = s.$("#ss-btn-redo");
    while (!redoBtn.disabled) { redoBtn.click(); }
    assert.equal(s.doc.activeElement, undoBtn);
});

test("A7: Preview opened from the keyboard moves focus into it; Esc on the Preview button closes it", async () => {
    const s = await blank();
    const btn = s.$("#ss-btn-preview");
    btn.focus();
    btn.dispatchEvent(new s.win.MouseEvent("click", { bubbles: true, cancelable: true, detail: 0 }));
    await settle();
    assert.equal(s.E.previewDialogOpen(), true);
    assert.equal(s.doc.activeElement, s.$("#ss-preview-close"), "Enter / Space / the palette: focus goes in");
    fire(s.win, s.doc.activeElement, "keydown", { key: "Escape" });
    assert.equal(s.E.previewDialogOpen(), false);
    assert.equal(s.doc.activeElement, btn, "and back to the button");
    // A mouse click leaves focus on the button; Esc there closes it too.
    btn.dispatchEvent(new s.win.MouseEvent("click", { bubbles: true, cancelable: true, detail: 1 }));
    await settle();
    assert.equal(s.E.previewDialogOpen(), true);
    assert.equal(s.doc.activeElement, btn);
    fire(s.win, btn, "keydown", { key: "Escape" });
    assert.equal(s.E.previewDialogOpen(), false);
});

test("A14: the canvas, Live data recipes, outputs and transforms, Add-panel groups and the toast have proper names", async () => {
    const s = await blank();
    const stage = s.$("#ss-stage");
    assert.equal(stage.getAttribute("role"), "application");
    assert.equal(stage.getAttribute("aria-label"), "Canvas");
    assert.match(s.$("#" + stage.getAttribute("aria-describedby")).textContent, /Arrow keys move the selected block/);
    await s.add("counter");
    const recipes = s.$("#ss-bindings-host .ss-feed__recipes");
    if (recipes) { assert.equal(recipes.getAttribute("aria-label"), "Start a rule from a recipe"); }
    s.$$("#ss-properties-host .ss-toggle__input, #ss-bindings-host .ss-toggle__input").forEach((cb) => {
        const named = cb.getAttribute("aria-label") || cb.getAttribute("aria-labelledby") ||
            (cb.closest("label") && cb.closest("label").textContent.trim());
        assert.ok(named, "every toggle has a name: " + cb.closest(".ss-feed, .ss-form-row, div").textContent.slice(0, 60));
    });
    s.E.state.model.canvas_transforms = [{ property: "rotate", enabled: true }];
    s.E.renderCanvasPanel();
    const tf = s.$("#ss-canvas-transforms .ss-toggle__input");
    assert.match(tf.getAttribute("aria-label"), /^Use the .+ transform$/);
    const group = s.$("#ss-blocks-list .ss-block-group__title");
    assert.match(group.getAttribute("aria-label"), /^.+, \d+ blocks?$/, "“Text & numbers, 8 blocks”, not “Text & numbers8”");
    assert.equal(group.querySelector(".ss-count").getAttribute("aria-hidden"), "true");
    const search = s.$("#ss-block-search");
    search.value = "zzzz-nothing";
    search.dispatchEvent(new s.win.Event("input", { bubbles: true }));
    await settle();
    s.clock.tick(500);
    assert.match(s.$("#ss-blocks-list .ss-block-group__title").getAttribute("aria-label"), /, 0 blocks$/);
    const toast = s.$("#ss-toast");
    s.E.showLocalNotice({ type: "error", title: "Couldn't save" });
    assert.deepEqual([toast.getAttribute("role"), toast.getAttribute("aria-live")], ["alert", "assertive"]);
    s.E.showLocalNotice({ type: "success", title: "Saved" });
    assert.deepEqual([toast.getAttribute("role"), toast.getAttribute("aria-live")], ["status", "polite"]);
});

test("A14: New template: size presets say which one is on; the alert cards are one Tab stop with arrow keys", async () => {
    const s = await blank();
    s.E.openCreateDialog();
    const dlg = s.$(".ss-create-overlay");
    const presets = dlg.querySelectorAll("[data-create='presets'] button");
    assert.deepEqual(presets.map((b) => b.getAttribute("aria-pressed")), ["true", "false", "false", "false", "false", "false"]);
    presets[2].click();
    assert.equal(presets[2].getAttribute("aria-pressed"), "true");
    assert.equal(presets[0].getAttribute("aria-pressed"), "false");
    const cards = dlg.querySelectorAll("[data-create='alert-cards'] .ss-radio-card");
    assert.deepEqual(cards.map((c) => c.tabIndex), [0, -1], "only the chosen card is a Tab stop");
    cards[0].focus();
    fire(s.win, cards[0], "keydown", { key: "ArrowRight" });
    assert.equal(cards[1].getAttribute("aria-checked"), "true");
    assert.equal(s.doc.activeElement, cards[1]);
    assert.deepEqual(cards.map((c) => c.tabIndex), [-1, 0]);
    assert.equal(dlg.querySelector("[data-create='alert_system']").value, "instant");
    fire(s.win, cards[1], "keydown", { key: "ArrowLeft" });
    assert.equal(cards[0].getAttribute("aria-checked"), "true");
    fire(s.win, s.doc.activeElement, "keydown", { key: "Escape" });
    await settle();
});

test("A10: palette commands put focus where they send you (Behavior tab, the panel's first control)", async () => {
    const s = await blank();
    await s.add("text");
    const P = s.win.SporeCommandPalette;
    const runId = async (id) => {
        const it = P._internals.collect().find((x) => x.id === "action:" + id);
        assert.ok(it, id);
        it.run();
        await settle();
    };
    const where = () => { const a = s.doc.activeElement; return a.tagName + "#" + a.id + "." + a.className; };
    await runId("sel-behavior");
    const tab = s.$("#ss-tabs-scroll .ss-tab.active");
    assert.ok(tab && /Behavior/.test(tab.textContent), "the Behavior tab is showing");
    // Like the Rules entry it replaced: the first rule's Edit, or + New rule when there is none.
    assert.ok(s.doc.activeElement === s.$("#ss-bindings-host .ss-rules__add .ss-btn--primary"), "focus on + New rule, not " + where());
    await runId("panel-layers");
    assert.ok(s.$("#ss-panel-layers").contains(s.doc.activeElement), "in the Layers panel, not " + where());
    assert.ok(!s.doc.activeElement.closest(".ss-shell-panel__head"), "not its Close button");
    await runId("panel-add");
    assert.ok(s.doc.activeElement === s.$("#ss-block-search"), "the Add panel's search, not " + where());
});

test("VS5: after Reload from disk (?_cb=) focus starts on the canvas, not <body>", async () => {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz") },
        url: "http://127.0.0.1:5000/spore-studio?_cb=123&template=zz" });
    assert.ok(s.doc.activeElement === s.$("#ss-stage"), "the canvas");
    // A plain first load leaves focus alone.
    const plainLoad = await blank();
    assert.ok(plainLoad.doc.activeElement !== plainLoad.$("#ss-stage"));
});

test("VS7/VS8/A12: plain words for the New template alert cards, Custom code intro and the 100% zoom tip", async () => {
    const s = await blank();
    s.E.openCreateDialog();
    const dlg = s.$(".ss-create-overlay");
    const group = dlg.querySelector("[data-create='alert-cards']");
    assert.equal(group.closest(".ss-field").querySelector("label").textContent, "When an alert is already playing", "the same question as Template settings");
    const cards = group.querySelectorAll(".ss-radio-card");
    assert.deepEqual(cards.map((c) => c.querySelector("b").textContent), ["Wait its turn", "Play right away"]);
    for (const c of cards) {
        assert.ok(!/_alert/.test(c.textContent), "no event names in the card text");
        assert.match(c.getAttribute("title") || c.getAttribute("data-ss-tip") || "", /\((next|instant)_alert\)/, "technical name in the tooltip");
    }
    const intro = s.$("#ss-pane-advanced .ss-callout");
    assert.match(intro.textContent, /Your own JavaScript for this overlay\. It's kept when you save\./);
    assert.match(intro.querySelector(".ss-howto__tech").textContent, /SPORE_STUDIO:user-begin/, "marker names in small print");
    const zoom = s.$("#ss-zoom-value");
    const tip = zoom.getAttribute("title") || zoom.getAttribute("data-ss-tip") || "";
    // Written the Ctrl way in editor.html and turned into Mac keys on a Mac, like the other zoom tips.
    assert.equal(tip, s.win.SporeUI.isMac ? "Back to 100% (⌘0 or ⇧0)" : "Back to 100% (Ctrl+0 or Shift+0)");});

/* ------------------------------------------------------------------ a field that is still being typed in */

/* Type without leaving the field. Like WebKit (the Mac app), the test DOM fires no change when a field is removed. */
function typeIn(s, field, value) {
    assert.ok(field, "the field");
    changeOnBlur(s.win, field);
    field.focus();
    field.value = value;
    field.dispatchEvent(new s.win.Event("input", { bubbles: true }));
}
const stageNode = (s, id) => s.$('#ss-stage .ss-element[data-spore-id="' + id + '"]');
const press = (s, target, init = {}) => fire(s.win, target, "mousedown", Object.assign({ button: 0, buttons: 1, clientX: 400, clientY: 100 }, init));
async function twoBlocks() {
    const s = await blank();
    const a = await s.add("text", 10, 10, { text: "A" });
    const b = await s.add("text", 400, 100, { text: "B" });
    s.select(a.id);
    return { s, a, b, host: s.$("#ss-properties-host") };
}

test("clicking another block saves what was being typed, to the block it was typed for", async () => {
    const { s, a, b, host } = await twoBlocks();
    typeIn(s, host.querySelector("textarea"), "Hello stream");
    press(s, stageNode(s, b.id));
    fire(s.win, s.doc, "mouseup", { button: 0, clientX: 400, clientY: 100 });
    assert.equal(s.E.state.selectedId, b.id);
    assert.deepEqual([a.props.text, b.props.text], ["Hello stream", "B"]);
    assert.equal(s.E.state.dirty, true);
});

test("a typed size redraws the canvas under the press: the same press still selects and drags the other block", async () => {
    const { s, a, b, host } = await twoBlocks();
    const old = stageNode(s, b.id);
    typeIn(s, control(host, "W"), "333");
    press(s, old);
    assert.equal(a.size.w, 333);
    assert.notEqual(stageNode(s, b.id), old, "redrawn");
    assert.equal(s.E.state.selectedId, b.id);
    const x0 = b.position.x;
    fire(s.win, s.doc, "mousemove", { clientX: 430, clientY: 100, buttons: 1, altKey: true });
    assert.equal(stageNode(s, b.id).style.left, x0 + 30 + "px", "the block on the page moves, not the old copy");
    fire(s.win, s.doc, "mouseup", { button: 0, clientX: 430, clientY: 100, altKey: true });
    assert.equal(b.position.x, x0 + 30);
});

test("a typed size, then a press on a resize handle: resizing goes on from that size", async () => {
    const { s, a, host } = await twoBlocks();
    typeIn(s, control(host, "W"), "300");
    press(s, stageNode(s, a.id).querySelector('[data-handle="e"]'), { clientX: 310, clientY: 20 });
    assert.equal(a.size.w, 300);
    fire(s.win, s.doc, "mousemove", { clientX: 340, clientY: 20, buttons: 1, altKey: true });
    fire(s.win, s.doc, "mouseup", { button: 0, clientX: 340, clientY: 20, altKey: true });
    assert.equal(a.size.w, 330);
});

test("a right click on empty canvas and a redraw from elsewhere keep what was being typed", async () => {
    const { s, a, host } = await twoBlocks();
    typeIn(s, host.querySelector("textarea"), "One");
    press(s, s.$("#ss-stage"), { button: 2, buttons: 2, clientX: 700, clientY: 390 });
    assert.equal(s.E.state.selectedId, null);
    assert.equal(a.props.text, "One");
    s.select(a.id);
    typeIn(s, host.querySelector("textarea"), "Two");
    s.E.renderInspector();
    assert.equal(a.props.text, "Two");
    assert.equal(host.querySelector("textarea").value, "Two");
});
