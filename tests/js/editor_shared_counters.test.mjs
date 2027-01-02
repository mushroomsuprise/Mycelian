// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Templates saved by an earlier version: counters that share one count without the user knowing,
// and Hype Cup rewards that run a modifier under its old name (editor.js, tellBrokenLinks).

import test from "node:test";
import assert from "node:assert/strict";
import { plain } from "./helpers/env.mjs";
import { bootEditor, blankModel, buttonByText } from "./helpers/editor_env.mjs";

const block = (id, type, more = {}) => Object.assign({ id, type, category: "Elements", position: { x: 0, y: 0 }, size: { w: 100, h: 40 },
    props: {}, bindings: [], data_feed: [] }, more);
const counter = (id, cid, more = {}) => block(id, "counter", { counter: Object.assign({ counter_id: cid, initial_value: 3, format: "{value}",
    persist: true, database_path: "zz/counters", database_key: cid, goals: [], rules: [] }, more) });

function model(name = "zz") {
    return blankModel(name, { elements: [counter("subs", "counter1"), counter("counter1", "counter1"), counter("own", "own"),
        block("bar", "progress_bar", { progress_source: { counter_id: "counter1", max_kind: "fixed", max: 10, max_counter_id: "" } })] });
}

test("counters that share a count are found, and only those", async () => {
    const s = await bootEditor({ models: { zz: model() }, template: "zz" });
    const found = plain(s.E.brokenLinks());
    assert.equal(found.length, 1);
    assert.match(found[0], /“subs”, “counter1” share one count/);
});

test("the user is told once per template, and again when something else is wrong", async () => {
    const s = await bootEditor({ models: { zz: model() }, template: "zz" });
    const keys = () => JSON.parse(s.E.uiPrefGet(s.E.LINK_NOTICES_KEY) || "[]");
    assert.equal(keys().length, 1);
    s.E.tellBrokenLinks();
    assert.equal(keys().length, 1);
    s.E.state.model.elements.push(counter("third", "own"));
    s.E.tellBrokenLinks();
    assert.equal(keys().length, 2);
});

test("a template without such links says nothing", async () => {
    const s = await bootEditor({ models: { zz: blankModel("zz", { elements: [counter("a", "a"), counter("b", "b")] }) }, template: "zz" });
    assert.equal(s.E.uiPrefGet(s.E.LINK_NOTICES_KEY), null);
});

test("a counter gets its own count with one click; the other one and its bar stay as they were", async () => {
    const s = await bootEditor({ models: { zz: model() }, template: "zz" });
    const by = (id) => s.E.state.model.elements.find((e) => e.id === id);
    s.select("own");
    assert.equal(buttonByText(s.$("#ss-properties-host"), "Give it its own count"), null);
    s.select("subs");
    buttonByText(s.$("#ss-properties-host"), "Give it its own count").click();
    assert.equal(by("subs").counter.counter_id, "subs");
    assert.equal(by("subs").counter.database_key, "subs");
    assert.equal(by("counter1").counter.counter_id, "counter1");
    assert.equal(by("bar").progress_source.counter_id, "counter1");
    assert.equal(buttonByText(s.$("#ss-properties-host"), "Give it its own count"), null);
    assert.deepEqual(plain(s.E.brokenLinks()), []);
});
