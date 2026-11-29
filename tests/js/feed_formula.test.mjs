// Data feed formulas (JS engine in spore_feed_core.js). Same cases as the Python mirror.
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const C = require("../../assets/default_assets/spore_studio/spore_feed_core.js");
const CASES = JSON.parse(readFileSync(new URL("../fixtures/feed_formula_cases.json", import.meta.url), "utf-8"));

for (const c of CASES.cases) {
    test(`formula: ${c.src || "<empty>"}`, () => {
        const r = C.run(c.src, CASES.context);
        if ("error" in c || "error_prefix" in c) {
            assert.equal(r.ok, false);
            if ("error" in c) { assert.equal(r.error, c.error); } else { assert.ok(r.error.startsWith(c.error_prefix), r.error); }
            if ("pos" in c) { assert.equal(r.pos, c.pos); }
            return;
        }
        assert.equal(r.ok, true, r.error);
        if (typeof c.value === "number") { assert.ok(Math.abs(r.value - c.value) < 1e-9, `${r.value} != ${c.value}`); }
        else { assert.equal(r.value, c.value); }
    });
}

test("random functions use the given source", () => {
    assert.equal(C.run("random(1, 6)", {}, { random: () => 0 }).value, 1);
    assert.equal(C.run("random(1, 6)", {}, { random: () => 0.9999 }).value, 6);
    assert.equal(C.run("randomf(1, 2)", {}, { random: () => 0.5 }).value, 1.5);
});

test("steps explain the calculation", () => {
    const r = C.run("{gift_qty} * 60 * pick({tier}, 1:1, 2:2)", { gift_qty: 3, tier: 2 });
    assert.deepEqual(r.steps, ["gift_qty = 3", "3 × 60 = 180", "tier = 2", "pick 2 → 2", "180 × 2 = 360"]);
    assert.deepEqual(C.fields("{a} * pick({b}, 1:{c}, else:{a})"), ["a", "b", "c"]);
});

test("buildItem: formula, shaping, text and fallback", () => {
    const feed = { value: { number: "{gift_qty} * 60", text: "{username} +{value|duration}", round: 0, max: 150 } };
    const item = C.buildItem(feed, { username: "Mika", gift_qty: 3 });
    assert.equal(item.value, 150);
    assert.equal(item.text, "Mika +2:30");
    assert.equal(item.custom_text, true);
    const plain = C.buildItem({ value: {} }, { username: "Ann", amount: "12" });
    assert.equal(plain.value, 12);
    assert.equal(plain.text, "Ann");
    const valueKind = C.buildItem({ value: { fallback: "-" } }, { value: "" }, true);
    assert.equal(valueKind.text, "-");
});

test("actionAmount: result or fixed, with units", () => {
    const item = { value: 90 };
    assert.equal(C.actionAmount({ amount: "result" }, item), 90);
    assert.equal(C.actionAmount({ amount: "result", unit: "min" }, item), 5400);
    assert.equal(C.actionAmount({ amount: "fixed", fixed: 2, unit: "h" }, item), 7200);
    assert.equal(C.actionAmount({}, { value: "" }), "");
});

test("splitRows fans out list entries", () => {
    const rows = C.splitRows({ value: { split_field: "winners" } }, { winners: ["a", { username: "b", n: 1 }], x: 1 });
    assert.deepEqual(rows.map((r) => r.username), ["a", "b"]);
    assert.equal(rows[1].x, 1);
    assert.equal(C.splitRows({ value: {} }, { a: 1 }).length, 1);
});

test("filterReport explains each check", () => {
    const report = C.filterReport({ alert_type: "bit", rules: [{ field: "amount", op: "gte", value: "100" }], users_block: "nightbot" },
        { alert_type: "bit", amount: 50, username: "Ann" });
    assert.deepEqual(report.map((r) => r.ok), [true, false, true]);
});
