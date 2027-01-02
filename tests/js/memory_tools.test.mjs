// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio memory tools (assets/default_assets/spore_studio/memory_tools.js) in the real
// editor: latest and top supporters as live values, and "... when the overlay loads".

import test from "node:test";
import assert from "node:assert/strict";
import { bootEditor, blankModel, prop, setValue } from "./helpers/editor_env.mjs";

async function boot(elements = []) {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz", { elements }) } });
    s.M = s.win.SporeMemoryTools;
    s.row = (label) => prop(s.$("#ss-properties-host"), label);
    return s;
}
/* The form helpers, as small as the file needs them. */
function kit(s) {
    const d = s.win.document;
    return {
        row: (key, label, node) => { const r = d.createElement("div"); r.dataset.label = label; r.dataset.key = key; r.appendChild(node); return r; },
        plainRow(label, node) { return this.row("", label, node); },
        select(options, current, onChange) {
            const sel = d.createElement("select");
            options.forEach((o) => { const op = d.createElement("option"); op.value = o.value; op.textContent = o.label; sel.appendChild(op); });
            sel.value = current;
            sel.addEventListener("change", () => onChange(sel.value));
            return sel;
        },
        number: () => d.createElement("input"),
        toggle(on, onChange) {
            const w = d.createElement("label"), i = d.createElement("input");
            i.type = "checkbox"; i.checked = on;
            i.addEventListener("change", () => onChange(i.checked));
            w.appendChild(i);
            return w;
        },
        changed: () => {}
    };
}

test("latest and top values: which ones ask for a period, and what they stand for", async () => {
    const { M } = await boot();
    assert.ok(M.isPerson("latest.follow.username") && M.isPerson("top.bits.amount"));
    assert.ok(!M.isPerson("latest.follow") && !M.isPerson("alert.username") && !M.isPerson(null));
    assert.ok(M.hasPeriod("top.bits.username") && !M.hasPeriod("latest.bit.username"));
    assert.equal(M.sampleValue("latest.bit.username"), "StreamFan42");
    assert.equal(M.sampleValue("latest.bit.amount"), 500);
    assert.deepEqual([...M.personFields("latest.follow.username")].map((f) => f.key), ["username"]);
    assert.deepEqual([...M.personFields("latest.donation.amount")].map((f) => f.key), ["username", "amount", "currency"]);
});

test("the Period row writes the period; a Latest value has none", async () => {
    const s = await boot();
    const host = s.win.document.createElement("div");
    const periods = [{ id: "session", label: "This stream" }, { id: "week", label: "This week" }];
    const spec = { source: "top.bits.username" };
    let changed = 0;
    s.M.periodRow(host, spec, periods, kit(s), () => { changed += 1; });
    const sel = host.querySelector("select");
    assert.equal(sel.value, "session");
    setValue(s.win, sel, "week", ["change"]);
    assert.equal(spec.top_period, "week");
    assert.equal(changed, 1);
    assert.equal(s.M.periodWords(spec, periods), "This week");
    const none = s.win.document.createElement("div");
    s.M.periodRow(none, { source: "latest.bit.username" }, periods, kit(s), () => {});
    assert.equal(none.children.length, 0);
});

test("a rule on alerts that shows something can use the last one; others don't offer it", async () => {
    const s = await boot();
    const feed = { source: { kind: "event", events: ["instant_alert"] }, actions: [{ target: "set_text" }] };
    const host = s.win.document.createElement("div");
    s.M.ruleFillRow(host, feed, kit(s), () => {});
    const box = host.querySelector("input");
    box.checked = true;
    box.dispatchEvent(new s.win.Event("change"));
    assert.equal(feed.source.fill_last, true);
    box.checked = false;
    box.dispatchEvent(new s.win.Event("change"));
    assert.ok(!("fill_last" in feed.source), "off leaves the rule as it was");
    assert.ok(!s.M.canFill({ source: { kind: "event", events: ["new-message"] }, actions: [{ target: "set_text" }] }));
    assert.ok(!s.M.canFill({ source: { kind: "event", events: ["next_alert"] }, actions: [{ target: "counter_increment" }] }));
});

test("a new list fills by itself, a saved one doesn't until it is set; undo takes it back", async () => {
    const s = await boot();
    const el = await s.add("list");
    assert.equal(el.props.fill_last, 8);
    assert.equal(Number(s.row("Fill when the overlay loads").control.value), 8);
    const old = await boot([{ id: "old", type: "list", position: { x: 0, y: 0 }, size: { width: 200, height: 100 }, props: { max_items: 5 }, data_feed: [] }]);
    old.select("old");
    assert.equal(Number(old.row("Fill when the overlay loads").control.value), 0);
    setValue(old.win, old.row("Fill when the overlay loads").control, "4", ["change"]);
    assert.equal(old.E.selectedElement().props.fill_last, 4);
    old.E.undo();
    assert.equal(old.E.selectedElement().props.fill_last, 0);
});
