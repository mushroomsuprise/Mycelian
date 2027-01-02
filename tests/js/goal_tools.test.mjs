// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio goal tools (assets/default_assets/spore_studio/goal_tools.js) in the real editor:
// "Add a counter for this bar" in the Progress bar block.

import test from "node:test";
import assert from "node:assert/strict";
import { bootEditor, blankModel, field, prop, setValue } from "./helpers/editor_env.mjs";
import { plain } from "./helpers/env.mjs";

const RECIPE = (id, kinds) => ({ id, label: id, feed: {
    label: id, source: { kind: "event", events: ["instant_alert"] }, filters: { alert_types: kinds, rules: [] },
    value: { number: "1" }, actions: [{ target: "counter_increment", amount: "result" }]
} });

async function boot(elements = []) {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz", { elements }) } });
    s.host = () => s.$("#ss-properties-host");
    s.button = () => s.host().querySelector(".ss-goal-add");
    s.els = () => s.E.state.model.elements;
    s.E.state.catalog = Object.assign({}, s.E.state.catalog, {
        recipes: { counter: [RECIPE("count_subs", ["sub"]), RECIPE("count_follows", ["follow"])] }
    });
    return s;
}
const settle = async () => { for (let i = 0; i < 5; i++) { await Promise.resolve(); } };

test("one click adds a linked, remembered counter above the bar with its rule, in one undo step", async () => {
    const s = await boot();
    const bar = await s.add("progress_bar", 40, 100);
    setValue(s.win, prop(s.host(), "Max value").control, "50", ["change"]);
    setValue(s.win, field(s.host(), "What it counts"), "count_follows", ["change"]);
    s.button().click();
    await settle();
    const counter = s.els().find((e) => e.type === "counter");
    assert.equal(counter.id, "follow_goal");
    assert.equal(counter.counter.format, "{value} / 50 follows");
    assert.equal(counter.props.text, counter.counter.format);
    assert.equal(counter.counter.persist, true);
    assert.deepEqual(plain(counter.position), { x: 40, y: 60 });
    assert.equal(counter.size.w, bar.size.w);
    assert.equal(counter.data_feed.length, 1);
    assert.deepEqual(plain(counter.data_feed[0].filters.alert_types), ["follow"]);
    assert.equal(s.E.selectedElement().id, bar.id, "the bar stays selected");
    assert.equal(bar.progress_source.counter_id, counter.counter.counter_id);
    assert.ok(!s.button(), "nothing left to add");
    s.E.undo();
    assert.deepEqual(plain(s.els().map((e) => e.type)), ["progress_bar"]);
    assert.equal(s.els()[0].progress_source.counter_id, "");
    assert.ok(s.button());
});

test("a new Max on the bar goes to its counter's text and Max, other numbers stay", async () => {
    const { win } = await boot();
    const G = win.SporeGoalTools;
    const el = { counter: { format: "{value} / 50 subs (2/50.5)", max: 50 }, props: { text: "x" } };
    G.followMax(el, 50, 75);
    assert.deepEqual(plain(el), { counter: { format: "{value} / 75 subs (2/50.5)", max: 75 }, props: { text: "{value} / 75 subs (2/50.5)" } });
    const other = { counter: { format: "{value} / 500", max: 60 }, props: { text: "{value} / 500" } };
    G.followMax(other, 50, 75);
    assert.equal(other.counter.format, "{value} / 500");
    assert.equal(other.counter.max, 60);
    G.followMax(el, 75, 0);
    assert.equal(el.counter.max, 75, "an empty Max changes nothing");
    G.followMax(null, 1, 2);
});

test("a bar that a rule fills isn't offered a counter", async () => {
    const s = await boot();
    const bar = await s.add("progress_bar", 40, 100);
    assert.ok(s.button());
    bar.data_feed = [{ id: "r1", enabled: true, source: { kind: "value", events: [], value: { kind: "data_source", source: "channel.followers" } },
        filters: { rules: [] }, value: {}, actions: [{ target: "set_value" }] }];
    s.E.renderAll();
    assert.ok(!s.button());
    assert.match(s.doc.getElementById("ss-properties-host").textContent, /A rule on the Behavior tab fills this bar/);
    bar.data_feed[0].enabled = false;
    s.E.renderAll();
    assert.ok(s.button(), "a rule that is off fills nothing");
});

test("where the counter goes, and a goal that another counter sets", async () => {
    const { win } = await boot();
    const G = win.SporeGoalTools;
    const low = G.counterSpec({ position: { x: 5, y: 10 }, size: { w: 60, h: 20 }, progress_source: { max: 10, max_kind: "counter" } }, "");
    assert.deepEqual([low.x, low.y, low.size.w, low.recipe, low.counter.format], [5, 38, 120, "", "{value}"]);
});

test("a Counter text with {max} and no Max says what to do", async () => {
    const s = await boot();
    const G = s.win.SporeGoalTools;
    assert.match(G.missingMax({ format: "{value} / {max}" }), /set Max above/);
    assert.equal(G.missingMax({ format: "{value} / {max}", max: 0 }), "");
    assert.equal(G.missingMax({ format: "{value}" }), "");
    assert.equal(G.missingMax({ format: "{max}", progressive: true, goals: [10] }), "");
});
