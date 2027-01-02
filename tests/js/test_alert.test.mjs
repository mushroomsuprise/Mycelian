// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// A test alert with your own details (test_alert.js): the form itself, "Custom…" in Preview and
// "Your own details…" in the rule window's test.

import test from "node:test";
import assert from "node:assert/strict";
import { plain, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel, control, buttonByText, setValue } from "./helpers/editor_env.mjs";

const KEY = "mycelian-spore-test-alert";

/* The server's answer: the values as an alert, with the bookkeeping a real one carries. */
const answer = (url, init) => {
    const b = JSON.parse(init.body);
    return { payload: { alert_type: b.alert.kind, username: b.alert.name || "Picked42", amt_cheered: Number(b.alert.amount) || 0, message: b.alert.message || "",
        queue_seq: 7, alert_id: 99, event_id: "x", gif_dir: "secret" } };
};
async function boot(opts = {}) {
    const model = blankModel("zz", { preview_mocks: [{ event: "next_alert", alert_type: "follow", label: "Follow" }] });
    const s = await bootEditor(Object.assign({ template: "zz", models: { zz: model }, routes: [
        ["/api/spore-studio/test-alert", answer],
        ["/api/spore-studio/preview/mocks", { preview_mocks: model.preview_mocks }],
        ["/api/spore-studio/preview/emit", { ok: true }],
    ] }, opts));
    s.sent = () => s.fetch.calls.filter((c) => c.url.includes("/preview/emit")).map((c) => JSON.parse(c.body));
    return s;
}
const ta = (root, name) => root.querySelector('[data-ta="' + name + '"]');
async function openCustom(s) {
    s.E.renderPreviewMockToolbar();
    ta(s.$("#ss-preview-mocks"), "open").click();
    await settle();
    return s.$("#ss-preview-custom");
}

test("Custom… opens the form; each kind asks only for what it has", async () => {
    const s = await boot();
    const panel = await openCustom(s);
    assert.equal(panel.hidden, false);
    const opener = ta(s.$("#ss-preview-mocks"), "open");
    assert.equal(opener.getAttribute("aria-expanded"), "true");
    assert.ok(control(panel, "Name"));
    assert.equal(control(panel, "Message"), null, "a follow has no message");
    setValue(s.win, ta(panel, "kind"), "bit", ["change"]);
    assert.equal(control(panel, "Bits").value, "100");
    assert.ok(control(panel, "Message"));
    setValue(s.win, ta(panel, "kind"), "sub", ["change"]);
    assert.deepEqual(ta(panel, "tier").options.map((o) => o.textContent), ["Tier 1", "Tier 2", "Tier 3", "Prime"]);
    setValue(s.win, ta(panel, "tier"), "prime", ["change"]);
    setValue(s.win, ta(panel, "kind"), "resub", ["change"]);
    assert.equal(ta(panel, "tier").value, "1", "only a new sub can be Prime");
    setValue(s.win, ta(panel, "kind"), "hype_train", ["change"]);
    assert.equal(ta(panel, "longest").hidden, true);
    setValue(s.win, ta(panel, "kind"), "point", ["change"]);
    assert.ok(control(panel, "Reward"));
    ta(s.$("#ss-preview-mocks"), "open").click();
    assert.equal(panel.hidden, true);
});

test("Send and 5 in a row go to the preview with your values; the toolbar can be drawn again meanwhile", async () => {
    const s = await boot();
    const panel = await openCustom(s);
    setValue(s.win, ta(panel, "kind"), "bit", ["change"]);
    setValue(s.win, ta(panel, "name"), "Ada");
    setValue(s.win, ta(panel, "amount"), "750");
    setValue(s.win, ta(panel, "message"), "Hi!");
    ta(panel, "send").click();
    await settle();
    assert.deepEqual(plain(s.sent()[0].alert), { kind: "bit", name: "Ada", amount: "750", message: "Hi!" });
    assert.equal(s.sent()[0].event, "next_alert");
    ta(panel, "many").click();
    await settle();
    assert.equal(s.sent().length, 6);
    s.E.renderPreviewMockToolbar();
    assert.equal(panel.hidden, false);
    assert.equal(ta(panel, "name").value, "Ada");
    assert.equal(ta(s.$("#ss-preview-mocks"), "open").getAttribute("aria-expanded"), "true");
});

test("Longest name fills the widest name and gives yours back", async () => {
    const s = await boot();
    const panel = await openCustom(s);
    setValue(s.win, ta(panel, "name"), "Ada");
    ta(panel, "longest").click();
    assert.equal(ta(panel, "longest").getAttribute("aria-pressed"), "true");
    assert.match(ta(panel, "name").value, /^W{25}$/);
    ta(panel, "send").click();
    await settle();
    assert.match(s.sent()[0].alert.name, /^W{25}$/);
    ta(panel, "longest").click();
    assert.equal(ta(panel, "name").value, "Ada");
});

test("the last values are remembered, each kind with its own amount; broken ones are ignored", async () => {
    const s = await boot();
    let panel = await openCustom(s);
    setValue(s.win, ta(panel, "kind"), "raid", ["change"]);
    setValue(s.win, ta(panel, "amount"), "77");
    setValue(s.win, ta(panel, "kind"), "bit", ["change"]);
    assert.equal(ta(panel, "amount").value, "100");
    const kept = s.win.SporeUiPrefs.get(KEY);
    const again = await boot({ localStorage: { [KEY]: kept } });
    panel = await openCustom(again);
    assert.equal(ta(panel, "kind").value, "bit");
    setValue(again.win, ta(panel, "kind"), "raid", ["change"]);
    assert.equal(ta(panel, "amount").value, "77");
    for (const bad of ["{", "[1]", '{"kind":5,"amounts":"x","name":null}']) {
        const b = await boot({ localStorage: { [KEY]: bad } });
        panel = await openCustom(b);
        assert.equal(ta(panel, "kind").value, "follow");
    }
});

/* ------------------------------------------------------------------ rule window */

const dlg = (s) => s.doc.querySelector(".ss-fd");
const fd = (s, name) => dlg(s).querySelector('[data-fd="' + name + '"]');
async function rule(s, feed) {
    const el = await s.add("text");
    el.data_feed = [s.E.normalizeFeed(Object.assign({ id: "r1", source: { kind: "event", events: ["next_alert"] }, filters: { alert_types: ["bit"] },
        value: { text: "{username}: {amt_cheered}" }, actions: [{ target: "set_text" }] }, feed))];
    s.E.openFeedDialog(el, "r1");
    await settle();
    return el;
}

test("rule window: your own details fill the test event with the fields a rule can read", async () => {
    const s = await boot();
    await rule(s);
    const btn = fd(s, "own-alert");
    assert.equal(btn.hidden, false);
    btn.click();
    await settle();
    const form = dlg(s).querySelector(".ss-testalert");
    assert.equal(ta(form, "kind").value, "bit", "starts with the rule's kind of alert");
    setValue(s.win, ta(form, "name"), "Ada");
    setValue(s.win, ta(form, "amount"), "750");
    await settle();
    const event = JSON.parse(fd(s, "sample").value);
    assert.deepEqual([event.username, event.amt_cheered, event.alert_type], ["Ada", 750, "bit"]);
    for (const k of ["queue_seq", "alert_id", "event_id", "gif_dir"]) { assert.equal(k in event, false, k); }
    assert.match(fd(s, "trace").textContent, /Ada: 750/);
    setValue(s.win, ta(form, "kind"), "follow", ["change"]);
    await settle();
    assert.match(fd(s, "trace").textContent, /Stops here/, "a follow doesn't pass this rule's check");
    buttonByText(dlg(s), "Reset sample").click();
    await settle();
    assert.equal(btn.getAttribute("aria-expanded"), "false");
    assert.match(fd(s, "trace").textContent, /StreamFan42: 500/);
});

test("rule window: no form for rules that don't start from an alert", async () => {
    const s = await boot();
    await rule(s, { source: { kind: "event", events: ["poll_state"] }, filters: {} });
    assert.equal(fd(s, "own-alert").hidden, true);
});

test("rule window: an answer that was overtaken is dropped; a failed one says so", async () => {
    const s = await boot();
    await rule(s);
    fd(s, "own-alert").click();
    await settle();
    const form = dlg(s).querySelector(".ss-testalert");
    let late;
    s.fetch.on("/api/spore-studio/test-alert", (u, init) => {
        const b = JSON.parse(init.body);
        return b.alert.name === "Slow" ? new Promise((r) => { late = () => r(answer(u, init)); }) : answer(u, init);
    });
    setValue(s.win, ta(form, "name"), "Slow", ["change"]);
    setValue(s.win, ta(form, "name"), "Quick", ["change"]);
    await settle();
    late();
    await settle();
    assert.match(fd(s, "sample").value, /Quick/);
    s.fetch.on("/api/spore-studio/test-alert", () => ({ status: 500, body: {} }));
    setValue(s.win, ta(form, "name"), "Bad", ["change"]);
    await settle();
    assert.match(fd(s, "send-status").textContent, /couldn't be made/);
});
