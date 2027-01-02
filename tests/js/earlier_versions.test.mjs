// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/earlier_versions.js: the list in Template settings and Restore.

import test from "node:test";
import assert from "node:assert/strict";
import { makeFetch, settle } from "./helpers/env.mjs";
import { makeStudioWindow } from "./helpers/studio.mjs";
import { buttonByText } from "./helpers/editor_env.mjs";

const ROW = { id: "v1", saved_at: 1000, blocks: 2, width: 800, height: 600, changed: ["a"], added: ["b", "c"], removed: [] };

function unit(routes, model = { template_name: "zz" }) {
    const fetch = makeFetch(Object.entries(routes));
    const { win } = makeStudioWindow({ scripts: ["earlier_versions.js"], body: "<div id='h'></div>", fetch });
    const put = [], notes = [];
    win.SporeStudioEditor = { model: () => model, putLayout: (m) => put.push(m), notify: (n) => notes.push(n) };
    return { win, fetch, put, notes, host: win.document.getElementById("h"), V: win.SporeEarlierVersions };
}

test("each version says when, how big and what is different; Restore puts it in the editor unsaved", async () => {
    const s = unit({ "/versions/zz/v1": { model: { elements: [] }, missing: ["a.png"] }, "/versions/zz": { versions: [ROW] } });
    await s.V.render(s.host);
    await settle();
    assert.equal(s.host.querySelectorAll(".ss-ver").length, 1);
    assert.match(s.host.textContent, /2 blocks · 800×600/);
    assert.match(s.host.textContent, /Since then: 1 block changed, 2 added/);
    assert.equal(s.host.getAttribute("aria-busy"), null);
    const btn = buttonByText(s.host, "Restore");
    assert.match(btn.getAttribute("aria-label"), /^Restore the version from /);
    btn.click();
    await settle();
    assert.equal(s.put.length, 1);
    assert.equal(s.notes[0].type, "warning");
    assert.match(s.notes[0].message, /a\.png/);
    assert.equal(btn.disabled, false);
});

test("a version that is gone, another template opened meanwhile", async () => {
    const model = { template_name: "zz" };
    const s = unit({ "/versions/zz/v1": { status: 404, body: {} }, "/versions/zz": { versions: [ROW] } }, model);
    await s.V.render(s.host);
    buttonByText(s.host, "Restore").click();
    await settle();
    assert.match(s.notes[0].message, /isn't kept any more/);
    s.fetch.on("/versions/zz/v1", () => { model.template_name = "other"; return { model: {} }; });
    buttonByText(s.host, "Restore").click();
    await settle();
    assert.equal(s.put.length, 0);
});

test("empty, legacy and failed lists say so", async () => {
    let s = unit({ "/versions/zz": { versions: [] } });
    await s.V.render(s.host);
    assert.match(s.host.textContent, /No earlier versions yet/);
    s = unit({ "/versions/zz": { status: 500, body: {} } });
    await s.V.render(s.host);
    assert.match(s.host.textContent, /Couldn't load/);
    s = unit({}, { template_name: "old", legacy: true });
    await s.V.render(s.host);
    assert.match(s.host.textContent, /Not for legacy/);
    assert.equal(s.fetch.calls.length, 0);
    assert.equal(s.V.difference({ changed: [], added: [], removed: [] }), "Same blocks as the saved template");
    assert.equal(s.V.difference({ changed: ["a", "b"], added: [], removed: ["c"] }), "Since then: 2 blocks changed, 1 deleted");
});
