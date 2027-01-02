// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/home_bin.js: the bin on the home screen.

import test from "node:test";
import assert from "node:assert/strict";
import { makeFetch, settle } from "./helpers/env.mjs";
import { makeStudioWindow } from "./helpers/studio.mjs";
import { buttonByText } from "./helpers/editor_env.mjs";

const GOALS = { id: "1", kind: "template", name: "goals", deleted_at: 1000, size: 3 * 1024 * 1024, days_left: 12 };
const MAIN = { id: "2", kind: "scene", name: "/main", deleted_at: 1000, size: 10, days_left: 1 };

async function unit(items) {
    let now = items.slice();
    const fetch = makeFetch([["/bin/restore", { ok: true, name: "goals2", was: "goals", counters: true }],
        ["/bin/delete", (u, init) => { const b = JSON.parse(init.body); now = b.all ? [] : now.filter((i) => i.id !== b.id); return { ok: true }; }],
        ["/api/spore-studio/bin", () => ({ items: now })]]);
    const { win } = makeStudioWindow({ scripts: ["home_bin.js"], body: "<div></div>", fetch });
    const notes = [], lists = [];
    win.sporeNotify = (n) => notes.push(n);
    win.SporeStudioEditor = { refreshTemplates: () => lists.push("templates") };
    win.document.addEventListener("spore-studio:scenes-changed", () => lists.push("scenes"));
    const sec = win.SporeHomeBin.section();
    win.document.body.appendChild(sec);
    await win.SporeHomeBin.refresh();
    const posts = (part) => fetch.calls.filter((c) => c.url.includes(part)).map((c) => JSON.parse(c.body));
    const answer = async (label) => { buttonByText(win.document.querySelector(".ss-create-overlay"), label).click(); await settle(); };
    return { win, fetch, sec, notes, lists, posts, answer, set: (v) => { now = v; } };
}

test("hidden while empty; a row says what it is, its size and how long it stays", async () => {
    const s = await unit([]);
    assert.equal(s.sec.hidden, true);
    s.set([GOALS, MAIN]);
    await s.win.SporeHomeBin.refresh();
    assert.equal(s.sec.hidden, false);
    assert.equal(s.sec.querySelector(".ss-hm__count").textContent, "2");
    const rows = [...s.sec.querySelectorAll(".ss-bin__row")].map((r) => r.textContent);
    assert.match(rows[0], /goals.*Template · deleted .* · 3\.0 MB · gone for good in 12 days/);
    assert.match(rows[1], /Scene · .* · 1 KB · gone for good tomorrow/);
});

test("Restore tells the new name when the old one is taken and refreshes the list", async () => {
    const s = await unit([GOALS]);
    buttonByText(s.sec, "Restore").click();
    await settle();
    assert.deepEqual(s.posts("/bin/restore"), [{ id: "1" }]);
    assert.match(s.notes[0].message, /came back as “goals2”/);
    assert.deepEqual(s.lists, ["templates"]);
    s.set([MAIN]);
    await s.win.SporeHomeBin.refresh();
    s.fetch.on("/bin/restore", { ok: true, route: "main", was: "main", counters: true });
    buttonByText(s.sec, "Restore").click();
    await settle();
    assert.equal(s.notes[1].message, "");
    assert.deepEqual(s.lists, ["templates", "scenes"]);
});

test("Delete for good and Empty the bin ask first; focus stays in the list", async () => {
    const s = await unit([GOALS, MAIN]);
    const gone = buttonByText(s.sec, "Delete for good");
    gone.click();
    await s.answer("Cancel");
    assert.equal(s.posts("/bin/delete").length, 0);
    gone.focus();
    gone.click();
    await s.answer("Delete for good");
    assert.deepEqual(s.posts("/bin/delete"), [{ id: "1" }]);
    assert.equal(s.sec.querySelectorAll(".ss-bin__row").length, 1);
    buttonByText(s.sec, "Empty the bin").click();
    await s.answer("Empty the bin");
    assert.deepEqual(s.posts("/bin/delete")[1], { all: true });
    assert.equal(s.sec.hidden, true);
});

test("a failure says why and keeps the row", async () => {
    const s = await unit([GOALS]);
    s.fetch.on("/bin/restore", { status: 409, body: { error: "The disk is full." } });
    buttonByText(s.sec, "Restore").click();
    await settle();
    assert.equal(s.notes[0].type, "error");
    assert.equal(s.notes[0].message, "The disk is full.");
    assert.equal(s.sec.querySelectorAll(".ss-bin__row").length, 1);
});
