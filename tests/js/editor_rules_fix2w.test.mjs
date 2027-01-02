// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The rule window after its second QA round (editor.js): focus comes back to the same control by
// who it is (not by position), Preview docks beside the window at Fit, "What happens" never shows
// an unfinished piece as a passing ✓ or a running action, summaries in plain words (capitals, no
// [brackets], no file names or ids), Yes / No for true/false checks, the style action's line, the
// picture action's own file, and a plain sub's test event being one sub.

import test from "node:test";
import assert from "node:assert/strict";
import { plain, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel, setValue, control } from "./helpers/editor_env.mjs";

async function boot(extra = {}, opts = {}) {
    return bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", extra) } }, opts));
}

const dlg = (s) => s.doc.querySelector(".ss-fd");
const fd = (s, name) => dlg(s).querySelector('[data-fd="' + name + '"]');
const fdMain = (s) => dlg(s).querySelector(".ss-fd__main");
const fdLines = (s) => fd(s, "trace").querySelectorAll(":scope > li").map((li) => li.className.replace("ss-fd__trace-", "") + ":" + li.firstChild.textContent);
const actionCard = (s, i) => fdMain(s).querySelector('.ss-fd__action[data-action-index="' + i + '"]');
const opt = (s, i, key) => actionCard(s, i).querySelector('[data-opt="' + key + '"]');
const rail = (s, step) => dlg(s).querySelector('.ss-fd__step[data-step="' + step + '"] .ss-fd__step-sum').textContent;
const F = (s, f) => s.E.normalizeFeed(f);

/* ------------------------------------------------------------------ VW-1 focus */

test("VW-1: switching Row text to and from the list's row template keeps focus on that select", async () => {
    const s = await boot();
    const l = await s.add("list");
    l.data_feed = [F(s, { id: "r1", source: { kind: "event", events: ["new-message"] }, value: { text: "{username}" },
        actions: [{ target: "list_add", options: {} }] })];
    s.E.openFeedDialog(l, "r1", { step: "action" });
    const mode = () => actionCard(s, 0).querySelector('[data-fd="text-mode"]');
    mode().focus();
    setValue(s.win, mode(), "from:list", ["change"]);
    await settle();
    assert.ok(opt(s, 0, "fallback"), "a row appeared above the select");
    assert.equal(s.doc.activeElement, mode(), "focus is on the same select, not on <body>");
    setValue(s.win, mode(), "value", ["change"]);
    await settle();
    assert.equal(opt(s, 0, "fallback"), null, "...and went away again");
    assert.equal(s.doc.activeElement, mode());
    // a control nothing names still comes back by its place
    const root = s.doc.createElement("div");
    root.innerHTML = "<button>a</button><button>b</button>";
    s.doc.body.appendChild(root);
    root.querySelectorAll("button")[1].focus();
    const snap = s.E.feedFocusSnapshot(root);
    assert.equal(snap.key, "");
    root.innerHTML = "<button>a</button><button>b</button>";
    s.E.feedFocusRestore(root, snap);
    assert.equal(s.doc.activeElement, root.querySelectorAll("button")[1]);
});

/* ------------------------------------------------------------------ VW-3 / V-usability-10 Preview */

test("VW-3: Send to preview docks Preview beside the rule window at Fit; closing puts it back", async () => {
    const s = await boot({}, { innerWidth: 1280, innerHeight: 800 });
    const t = await s.add("text");
    s.E.openFeedDialog(t, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.source.events = ["new-message"];
    w.actions = [s.E.normalizeFeedAction({ target: "set_text", options: {}, text: "Hi" })];
    s.E.renderFeedDialog();
    const prev = s.$("#ss-preview-dialog");
    prev.style.left = "80px";
    prev.style.top = "80px";
    s.E.state.previewZoomFit = false;
    fd(s, "send").click();
    const overlay = dlg(s).closest(".ss-create-overlay");
    assert.ok(overlay.classList.contains("has-preview-dock"), "the window moves over");
    const dock = parseInt(overlay.style.getPropertyValue("--ss-fd-dock"), 10);
    assert.ok(dock >= 320 && dock <= 520, String(dock));
    assert.equal(prev.style.left, (1280 - dock - 16) + "px", "Preview sits in the column at the right");
    assert.equal(prev.style.top, "24px");
    assert.equal(s.E.state.previewZoomFit, true, "it starts at Fit so the blocks show");
    s.E.closeFeedDialog();
    assert.equal(overlay.classList.contains("has-preview-dock"), false);
    assert.equal(prev.style.left, "80px", "its own place comes back");
    assert.equal(s.E.state.previewZoomFit, false, "and its own zoom");
});

/* ------------------------------------------------------------------ What happens */

test("What happens: unfinished pieces are ⚠ lines, never a passing ✓ or an action that runs", async () => {
    const s = await boot();
    const t = await s.add("text");
    const el = { type: "text" };
    // VW-4: a check with no field
    let lines = s.E.runFeedTest(el, F(s, { source: { kind: "event", events: ["new-message"] }, filters: { rules: [{ field: "", op: "eq", value: "" }] },
        actions: [{ target: "show" }] }), { username: "ann" });
    assert.ok(lines.some((l) => l.state === "warn" && /^Check 1 has no field picked yet/.test(l.text)), JSON.stringify(lines));
    assert.ok(!lines.some((l) => l.state === "ok" && /no field/.test(l.text)));
    // VW-5: a live value with nothing picked, or a detail left blank, stops
    for (const [value, re] of [[{}, /No live value is chosen yet/], [{ source: "runtime", runtime_path: "doc" }, /Database path and its key/],
        [{ source: "stats" }, /No total is picked/], [{ source: "counter" }, /No counter is picked/], [{ source: "config" }, /No setting is picked/],
        [{ source: "twitch", twitch_binding: "x" }, /which part of Twitch's answer/]]) {
        lines = s.E.runFeedTest(el, F(s, { source: { kind: "value", value }, actions: [{ target: "set_text" }] }), { value: 1 });
        assert.match(lines[0].text, re, JSON.stringify(value));
        assert.match(lines.at(-1).text, /^Stops here: /);
        assert.ok(!lines.some((l) => l.state === "act"), "no made-up value runs the actions");
        assert.equal(s.E.feedStepOk(t, F(s, { source: { kind: "value", value } }), "source"), false, "the Source step is ⚠ too");
    }
    assert.equal(s.E.feedStepOk(t, F(s, { source: { kind: "value", value: { source: "runtime", runtime_path: "a", runtime_key: "b" } } }), "source"), true);
    // V-usability-6: Other animation with no name: no earlier animation is claimed
    lines = s.E.runFeedTest(el, F(s, { source: { kind: "event", events: ["new-message"] }, actions: [{ target: "flash_class", options: { class_name: "" } }] }), {});
    assert.ok(lines.some((l) => l.state === "warn" && /no animation name yet/.test(l.text)), JSON.stringify(lines));
    assert.ok(!lines.some((l) => /Pop|Shake/.test(l.text)));
    assert.match(s.E.feedActionProblems(t, { target: "flash_class", options: { class_name: "" } })[0], /type the animation's name/);
    // V-usability-7: an empty text writes nothing (⚠), unless "No text (clears it)" was picked
    lines = s.E.runFeedTest(el, F(s, { source: { kind: "event", events: ["new-message"] }, value: { text: "{nope}" }, actions: [{ target: "set_text" }] }), {});
    assert.ok(lines.some((l) => l.state === "warn" && /the text is empty, so this writes nothing/.test(l.text)), JSON.stringify(lines));
    lines = s.E.runFeedTest(el, F(s, { source: { kind: "event", events: ["new-message"] }, actions: [{ target: "set_text", text: "{nothing}" }] }), {});
    assert.ok(lines.some((l) => l.state === "act" && /no text \(clears it\)/.test(l.text)), JSON.stringify(lines));
});

test("What happens: only the number or text the rule uses (V-usability-3); the formula's working in words, folded (U9)", async () => {
    const s = await boot();
    const el = { type: "text" };
    // a text rule on a follow: no made-up amount line
    let lines = s.E.runFeedTest(el, F(s, { source: { kind: "event", events: ["next_alert"] }, value: { text: "{username}" }, actions: [{ target: "set_text" }] }),
        { alert_type: "follow", username: "ann", amount: 10 });
    const value = lines.filter((l) => l.state === "value");
    assert.deepEqual(plain(value.map((l) => l.text)), ["Text: “ann”"]);
    assert.ok(!lines.some((l) => /= 10|no number/.test(l.text)), JSON.stringify(lines));
    // a counter formula: the result in words, the working with field names
    const counter = { type: "counter" };
    lines = s.E.runFeedTest(counter, F(s, { source: { kind: "event", events: ["next_alert"] }, value: { number: "max({amt_cheered}, {amount})" },
        actions: [{ target: "counter_increment" }] }), { alert_type: "bit", amt_cheered: 500, amount: 10 });
    assert.ok(lines.some((l) => l.state === "value" && l.text === "Number: 500"), JSON.stringify(lines));
    const steps = lines.filter((l) => l.state === "step").map((l) => l.text);
    assert.ok(steps.some((x) => /^Bits cheered = 500$/.test(x)), steps.join(" | "));
    assert.ok(!steps.some((x) => /^amt_cheered/.test(x)));
    // in the window the working folds under the result line
    const c = await s.add("counter");
    c.data_feed = [F(s, { id: "r1", source: { kind: "event", events: ["next_alert"] }, value: { number: "max({amt_cheered}, {amount})" },
        filters: { alert_types: ["bit"] }, actions: [{ target: "counter_increment" }] })];
    s.E.openFeedDialog(c, "r1");
    const det = fd(s, "trace").querySelector("details.ss-fd__trace-steps");
    assert.ok(det, "a details element holds the working");
    assert.equal(det.closest("li").className, "ss-fd__trace-value");
    assert.equal(det.open, false);
    assert.equal(det.querySelector("summary").textContent, "How the number is worked out");
    det.open = true;
    det.dispatchEvent(new s.win.Event("toggle"));
    s.E.renderFeedDialog();
    assert.equal(fd(s, "trace").querySelector("details.ss-fd__trace-steps").open, true, "stays open across redraws");
});

test("V-usability-8: a plain sub's test event is one sub (no gifted quantity)", async () => {
    const s = await boot();
    const sub = s.E.feedSamplePayload(F(s, { source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["sub", "resub"] } }), null);
    assert.equal(sub.alert_type, "sub");
    assert.ok(!(Number(sub.gift_qty) > 0), JSON.stringify(plain(sub)));
    const gift = s.E.feedSamplePayload(F(s, { source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["giftsub"] } }), null);
    assert.ok(Number(gift.gift_qty) > 0, "a gift sub keeps its quantity");
});

/* ------------------------------------------------------------------ words */

test("Words: capitals, no [brackets], describe lines in the rail, template names, Yes / No", async () => {
    const s = await boot();
    const t = await s.add("text");
    const alert = F(s, { source: { kind: "event", events: ["next_alert"] } });
    // VW-8 / VList-3 / V-usability-4
    assert.match(s.E.feedFormulaWords("max(amt_cheered, amount)", alert), /^The larger of /);
    assert.equal(s.E.feedActionText(t, { target: "hide", options: {}, delay_ms: 5000 }, 0), "After 5 s: Hide this block");
    assert.equal(s.E.feedTextWords("{username}", alert), s.E.feedFieldLabel(alert, "username"));
    // VList-8: field names don't merge with the text's own brackets
    assert.equal(s.E.feedTextWords("Type [[{keyword}]] to enter!", []), "Type [[‹Keyword›]] to enter!");
    // step rail: each action's line, the wait after it, two then "+N more"
    const rule = F(s, { source: { kind: "event", events: ["next_alert"] }, actions: [
        { target: "flash_class", options: { class_name: "sporeShake" } }, { target: "hide", delay_ms: 5000 }, { target: "show" }] });
    assert.equal(s.E.feedStepSummary(t, rule, "action"), "Play the Shake animation · Hide this block after 5 s +1 more");
    // VW-7: the style action names its property and value
    const style = s.E.findFeedTarget("text", "set_style");
    assert.equal(s.E.feedActionText(t, { target: "set_style", options: { property: "color", fixed: "red" } }, 0), "Set the text color to “red”");
    assert.equal(s.E.feedActionText(t, { target: "set_style", options: {} }, 0), "Set the background color to this rule's text");
    assert.equal(s.E.feedDescribeAction(style, { target: "set_style", options: {} }, "", { text: "gold" }, style.label), "Set the background color to “gold”");
    // W13: another template by its name, not its file name
    assert.equal(s.E.feedSourceSummary(F(s, { source: { kind: "template_output", template_output: { template: "be_right_back" } } })), "Be right back – pick an output");
    assert.equal(s.E.feedTemplateOutputWords({ label: "bit_counter counter changed", element_id: "bit_counter" }), "Bit counter changed");
    // VW-6: a true/false field offers Yes / No
    const tw = F(s, { source: { kind: "twitch_api", twitch_api: { endpoint: "https://api.twitch.tv/helix/users", method: "GET" } } });
    const box = s.E.buildFeedFilterEditor(tw.filters, { fields: s.E.feedPayloadFields(tw) });
    assert.deepEqual(control(box, "Worked").querySelectorAll("option").map((o) => o.textContent), ["Any", "Yes", "No"]);
    assert.deepEqual(control(box, "Worked").querySelectorAll("option").map((o) => o.value), ["", "true", "false"], "stored values unchanged");
    // W13 / W26: the live value list in plain words, one name for the amount
    const sel = s.E.buildDataSourceSelect("", () => {}, {});
    const labels = sel.querySelectorAll("option").map((o) => o.textContent);
    for (const bad of ["Runtime database field", "Session statistic", "Source Settings field", "Donation amount", "Connector message text"]) {
        assert.ok(!labels.includes(bad), bad);
    }
    assert.ok(labels.includes("Amount"));
    assert.ok(!sel.querySelectorAll("optgroup").some((g) => g.label === "Chat (connectors)"));
});

test("Text fields: the picture action asks for its own file; own text starts from a field the source has; plain labels", async () => {
    const s = await boot({ streamdeck_options: { actions: [{ id: "k1", label: "Key one" }] } });
    const img = await s.add("image");
    s.E.openFeedDialog(img, null, { step: "action" });
    const w = s.E.feedDialog.work;
    w.source.events = ["next_alert"];
    s.E.renderFeedDialog();
    fdMain(s).querySelectorAll(".ss-fd__card").find((c) => /Set the image/.test(c.textContent)).click();
    await settle();
    assert.equal(w.actions[0].text, "{nothing}", "no file yet (not the Value step's text)");
    const mode = actionCard(s, 0).querySelector('[data-fd="text-mode"]');
    assert.equal(mode.closest(".ss-form-row").querySelector("label").textContent, "Picture");
    assert.equal(mode.value, "own");
    assert.equal(actionCard(s, 0).querySelector('[data-fd="action-text"]').value, "");
    assert.ok(fdLines(s).some((l) => /^warn:At 0 s: Set the image: no file or address yet/.test(l)), fdLines(s).join(" | "));
    assert.match(rail(s, "action"), /⚠$/);
    setValue(s.win, actionCard(s, 0).querySelector('[data-fd="action-text"]'), "logo.png", ["input"]);
    assert.equal(w.actions[0].text, "logo.png");
    assert.ok(fdLines(s).some((l) => l === "act:At 0 s: Change the picture to logo.png"), fdLines(s).join(" | "));
    // the file can be chosen right here; typing an address shows in the same field
    const files = () => actionCard(s, 0).querySelector('[data-fd="action-file"] select');
    assert.equal(files().value, "__custom__");
    s.E.state.assetSnapshot = { files: [{ kind: "image", url: "/assets/zz/cat.png", name: "cat.png" }, { kind: "audio", url: "/a.mp3", name: "a.mp3" }] };
    s.win.SporeMediaField.refresh();
    assert.deepEqual(files().options.map((o) => o.textContent), ["Choose a picture", "cat.png", "What is typed below"]);
    setValue(s.win, files(), "/assets/zz/cat.png", ["change"]);
    assert.equal(w.actions[0].text, "/assets/zz/cat.png");
    assert.equal(actionCard(s, 0).querySelector('[data-fd="action-text"]').value, "/assets/zz/cat.png");
    s.E.closeFeedDialog();
    // "Its own text" on a key press that sends no username starts empty, kept as own text and flagged
    const t = await s.add("text");
    t.data_feed = [F(s, { id: "r1", source: { kind: "streamdeck", streamdeck_action: "k1" }, actions: [{ target: "set_text" }] })];
    s.E.openFeedDialog(t, "r1", { step: "action" });
    const tm = () => actionCard(s, 0).querySelector('[data-fd="text-mode"]');
    setValue(s.win, tm(), "own", ["change"]);
    await settle();
    assert.equal(s.E.feedDialog.work.actions[0].text, "", "no {username} for a source without one");
    assert.equal(tm().value, "own", "still on Its own text");
    assert.ok(fdLines(s).some((l) => /^warn:.*its own text is empty/.test(l)), fdLines(s).join(" | "));
    assert.equal(fd(s, "sample").getAttribute("aria-label"), "Test event data");
    assert.equal(actionCard(s, 0).querySelector('[data-fd="when"]').placeholder, "Empty: always runs");
});
