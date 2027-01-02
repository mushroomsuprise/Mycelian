// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/template_uses.js: what uses a template, scene or file, as text for the question.

import test from "node:test";
import assert from "node:assert/strict";
import { makeFetch, settle } from "./helpers/env.mjs";
import { makeStudioWindow } from "./helpers/studio.mjs";

function unit(reply) {
    const fetch = makeFetch([["/api/spore-studio/uses", reply]]);
    const { win } = makeStudioWindow({ scripts: ["template_uses.js"], body: "<div></div>", fetch });
    return { win, fetch, text: win.SporeTemplateUses.text };
}

test("one line per kind, long lists cut, with the note behind it", async () => {
    const s = unit({ uses: [{ what: "Scenes", names: ["/main"] },
        { what: "Connectors", names: ["a", "b", "c", "d", "e", "f", "g", "h"], note: "They stop working." }] });
    assert.equal(await s.text("template", { name: "goals" }),
        "It is used here:\nScenes: /main.\nConnectors: a, b, c, d, e, f and 2 more. They stop working.");
    assert.deepEqual(JSON.parse(s.fetch.calls[0].body), { kind: "template", name: "goals" });
});

test("nothing uses it: no text", async () => {
    assert.equal(await unit({ uses: [] }).text("scene", { name: "a" }), "");
    assert.equal(await unit({}).text("scene", { name: "a" }), "");
});

test("no answer, a refusal or a server that hangs says that it couldn't be checked", async () => {
    assert.match(await unit({ status: 500, body: {} }).text("media", {}), /couldn't check/);
    assert.match(await unit(() => new Error("offline")).text("media", {}), /couldn't check/);
    const s = unit(() => new Promise(() => {}));
    const asked = s.text("media", {});
    s.win.__clock.tick(8000);
    await settle();
    assert.match(await asked, /couldn't check/);
});
