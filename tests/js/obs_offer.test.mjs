// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/obs_offer.js: "Add to OBS" after the first save of a new template.

import test from "node:test";
import assert from "node:assert/strict";
import { makeFetch } from "./helpers/env.mjs";
import { makeStudioWindow } from "./helpers/studio.mjs";
import { buttonByText } from "./helpers/editor_env.mjs";

function unit(status = { connected: true, in_scenes: [] }) {
    const fetch = makeFetch([["/api/spore-studio/obs-link", status]]);
    const { win } = makeStudioWindow({ scripts: ["obs_offer.js"], body: "<div id='ss-root'></div>", fetch });
    let open = "zz", opened = 0;
    win.SporeStudioEditor = { model: () => ({ template_name: open }), focusCanvas() {} };
    return { win, fetch, O: win.SporeObsOffer, bar: () => win.document.querySelector(".ss-offer"), go: () => { opened++; },
        opened: () => opened, show: (n) => { open = n; } };
}

test("once, after the first save of a template made here", async () => {
    const s = unit();
    assert.equal(await s.O.saved("zz", s.go), false, "not made here");
    s.O.created("zz");
    assert.equal(await s.O.saved("zz", s.go), true);
    assert.match(s.bar().textContent, /“zz” is saved/);
    buttonByText(s.bar(), "Add to OBS").click();
    assert.equal(s.opened(), 1);
    assert.equal(s.bar(), null);
    assert.equal(await s.O.saved("zz", s.go), false, "only once");
});

test("the app's own first save doesn't count; a rename takes the offer along; Esc closes it", async () => {
    const s = unit();
    s.O.created("zz");
    s.O.wait();
    assert.equal(await s.O.saved("zz", s.go), false);
    s.O.renamed("zz", "yy");
    s.show("yy");
    assert.equal(await s.O.saved("yy", s.go), true);
    const ev = new s.win.KeyboardEvent("keydown", { key: "Escape", bubbles: true });
    buttonByText(s.bar(), "Not now").dispatchEvent(ev);
    assert.equal(s.bar(), null);
});

test("no offer when OBS shows it, on another computer, in a guide or with another template open", async () => {
    for (const reply of [{ open: true }, { in_scenes: ["Live"] }, { status: 403, body: {} }, () => new Error("offline")]) {
        const s = unit(reply);
        s.O.created("zz");
        assert.equal(await s.O.saved("zz", s.go), false);
        assert.equal(s.bar(), null);
    }
    let s = unit();
    s.win.SporeGuideRunner = { running: () => true };
    s.O.created("zz");
    assert.equal(await s.O.saved("zz", s.go), false);
    s = unit();
    s.O.created("zz");
    s.show("other");
    assert.equal(await s.O.saved("zz", s.go), false);
});
