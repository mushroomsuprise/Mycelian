// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Smoke test for the shipped giveaway overlay (templates/giveaway.html): its compiled DOM and
// Data feed table run against templates/_boilerplates/spore_data_runtime.js, driven through
// start -> entries -> stop -> winner -> clear and a giveaway_sync on load.

import test from "node:test";
import assert from "node:assert/strict";
import { readSource } from "./helpers/env.mjs";
import { setupRuntime } from "./helpers/spore_runtime.mjs";

const HTML = readSource("templates/giveaway.html");

/* Render the Jinja the compiled template uses in the DOM and the feed table with each
   setting's default (what OBS shows before the user changes anything), or an override. */
function renderJinja(src, settings = {}) {
    return src.replace(/\{\{ (.*?)\|spore_text if "spore_text" is filter else \1\|safe \}\}/g, "{{ $1|safe }}")
        .replace(/\{\{\s*(\w+)\|default\(("(?:[^"\\]|\\.)*"|[^)]*)\)(\|tojson)?(?:\|safe)?\s*\}\}/g,
        (_m, name, literal, tojson) => {
            const fallback = literal.startsWith('"') ? JSON.parse(literal) : literal;
            const value = Object.prototype.hasOwnProperty.call(settings, name) ? settings[name] : fallback;
            return tojson ? JSON.stringify(value) : String(value);
        });
}

function compiledDom(settings) {
    const start = HTML.indexOf("<!-- SPORE_STUDIO:dom-begin -->");
    const end = HTML.indexOf("<!-- SPORE_STUDIO:dom-end -->");
    assert.ok(start >= 0 && end > start, "compiled DOM markers");
    return renderJinja(HTML.slice(start, end), settings);
}

function compiledFeeds(settings) {
    const line = HTML.split(/\r?\n/).find((l) => l.startsWith("window.__sporeFeeds = "));
    assert.ok(line, "compiled feed table");
    const json = renderJinja(line.slice("window.__sporeFeeds = ".length).replace(/;\s*$/, ""), settings);
    return JSON.parse(json);
}

function overlay(settings = {}) {
    const s = setupRuntime({ html: compiledDom(settings) });
    s.win.__sporeFeedsCompiled = true;
    s.win.__sporeFeeds = compiledFeeds(settings);
    s.win.sporePatchSetText(); // the real setter (accent highlights), as the page installs it
    s.win.sporeInitWidgets();
    const $ = (id) => s.doc.getElementById(id);
    s.visible = (id) => !$(id).hasAttribute("data-spore-hidden");
    s.text = (id) => $(id).textContent.trim();
    s.rows = () => $("entrants").querySelectorAll(".spore-list-row").map((r) => r.textContent);
    s.send = (ev, data) => s.socket._recv(ev, data);
    return s;
}

test("the feed table is all v2 and every feed's element exists", () => {
    const feeds = compiledFeeds();
    assert.ok(feeds.length >= 21);
    const s = overlay();
    for (const feed of feeds) {
        assert.equal(feed.v, 2, feed.id);
        assert.ok(Array.isArray(feed.actions) && feed.actions.length, feed.id);
        assert.ok(s.doc.getElementById(feed.elementId), feed.elementId);
    }
    assert.doesNotMatch(compiledDom(), /\{\{/);
});

test("loads hidden and asks the app for the giveaway state", () => {
    const s = overlay();
    assert.equal(s.visible("panel"), false);
    assert.equal(s.visible("winner_panel"), false);
    assert.ok(s.socket.emitted.some((e) => e[0] === "giveaway_request_state"));
});

test("start -> entries -> stop -> winner -> clear", () => {
    const s = overlay();
    s.send("giveaway_start", { keyword: "!join" });
    assert.equal(s.visible("panel"), true);
    assert.equal(s.text("keyword"), "Type !join to enter!");
    assert.ok(s.doc.getElementById("keyword").querySelector(".spore-accent"), "keyword is highlighted");
    assert.equal(s.visible("count"), true);
    assert.equal(s.visible("closed"), false);

    s.send("giveaway_entry", { username: "Ann", pool_size: 1, pool_entries: ["Ann"] });
    s.send("giveaway_entry", { username: "Bob", pool_size: 2, pool_entries: ["Bob", "Ann"] });
    assert.deepEqual(s.rows(), ["Bob", "Ann"], "newest on top");
    assert.equal(s.text("count"), "2 entries");

    s.send("giveaway_stop", {});
    assert.equal(s.visible("panel"), true, "the pool stays up after entries close");
    assert.equal(s.visible("count"), false);
    assert.equal(s.visible("closed"), true);

    s.send("giveaway_winner", { winners: ["Ann"], pool_size: 1, pool_entries: ["Bob"] });
    assert.equal(s.visible("winner_panel"), true);
    assert.equal(s.text("winner_names"), "Ann");
    assert.deepEqual(s.rows(), ["Bob"], "winner left the pool");
    assert.equal(s.text("count"), "1 entry");
    s.clock.tick(8100);
    assert.equal(s.visible("winner_panel"), false, "winner card shows for 8 s");

    s.send("giveaway_winner", { winners: ["Bob", "Cy"], pool_size: 0, pool_entries: [] });
    assert.equal(s.doc.getElementById("winner_names").textContent, "Bob\nCy", "one winner per line");

    s.send("giveaway_clear", {});
    assert.equal(s.visible("panel"), false);
    assert.equal(s.visible("winner_panel"), false, "clear takes the winner card down too");
    assert.deepEqual(s.rows(), []);
    assert.equal(s.text("count"), "0 entries");
    assert.equal(s.visible("closed"), false);

    s.send("giveaway_start", { keyword: "!again" });
    assert.equal(s.visible("panel"), true);
    assert.equal(s.visible("count"), true);
    assert.equal(s.text("count"), "0 entries");
    assert.equal(s.text("keyword"), "Type !again to enter!");
});

test("the row template setting shapes live and rebuilt rows", () => {
    const s = overlay({ entrants_row_template: "> {username}" });
    s.send("giveaway_start", { keyword: "!join" });
    s.send("giveaway_entry", { username: "Ann", pool_size: 1, pool_entries: ["Ann"] });
    assert.deepEqual(s.rows(), ["> Ann"]);
    s.send("giveaway_sync", { keyword: "!join", accepting: true, pool_size: 2, pool_entries: ["Bob", "Ann"] });
    assert.deepEqual(s.rows(), ["> Bob", "> Ann"]);
});

test("sync restores an open giveaway", () => {
    const s = overlay();
    s.send("giveaway_sync", { keyword: "!join", accepting: true, pool_size: 2, pool_entries: ["Bob", "Ann"] });
    assert.equal(s.visible("panel"), true);
    assert.equal(s.text("keyword"), "Type !join to enter!");
    assert.equal(s.visible("count"), true);
    assert.equal(s.visible("closed"), false);
    assert.equal(s.text("count"), "2 entries");
    assert.deepEqual(s.rows(), ["Bob", "Ann"]);
});

test("sync restores a closed giveaway that still has entrants", () => {
    const s = overlay();
    s.send("giveaway_sync", { keyword: "!join", accepting: false, pool_size: 1, pool_entries: ["Ann"] });
    assert.equal(s.visible("panel"), true);
    assert.equal(s.visible("count"), false);
    assert.equal(s.visible("closed"), true);
    assert.deepEqual(s.rows(), ["Ann"]);
});

test("sync with nothing running keeps (or puts) the panel away", () => {
    const s = overlay();
    s.send("giveaway_sync", { keyword: "", accepting: false, pool_size: 0, pool_entries: [] });
    assert.equal(s.visible("panel"), false);
    s.send("giveaway_start", { keyword: "!join" });
    s.send("giveaway_stop", {});
    assert.equal(s.visible("panel"), true);
    // The streamer removes the only entrant after closing: the app re-sends the state.
    s.send("giveaway_sync", { keyword: "!join", accepting: false, pool_size: 0, pool_entries: [] });
    assert.equal(s.visible("panel"), false);
});

test("re-opening entries takes a winner card down", () => {
    const s = overlay();
    s.send("giveaway_start", { keyword: "!join" });
    s.send("giveaway_entry", { username: "Ann", pool_size: 1, pool_entries: ["Ann"] });
    s.send("giveaway_winner", { winners: ["Ann"], pool_size: 0, pool_entries: [] });
    assert.equal(s.visible("winner_panel"), true);
    s.send("giveaway_start", { keyword: "!join" });
    assert.equal(s.visible("winner_panel"), false);
    assert.equal(s.visible("panel"), true);
});
