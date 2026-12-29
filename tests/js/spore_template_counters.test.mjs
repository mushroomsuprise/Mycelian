// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The bitcounter and subcounter templates: their compiled feed table and counter meta, run
// through the overlay runtime with the alert payloads Mycelian really sends on instant_alert
// (modules/twitch.py, live_platforms.py, youtube.py) plus the editor's preview mocks.

import test from "node:test";
import assert from "node:assert/strict";
import { readSource } from "./helpers/env.mjs";
import { setupRuntime } from "./helpers/spore_runtime.mjs";

function compiled(name) {
    const html = readSource(`templates/${name}.html`);
    const feeds = JSON.parse(html.match(/^window\.__sporeFeeds = (\[.*\]);$/m)[1]);
    const metaMatch = html.match(/^window\.__sporeCounterMeta\["(\w+)"\] = Object\.assign\((\{.*?\}), \{"format"/m);
    return { feeds, counterId: metaMatch[1], meta: JSON.parse(metaMatch[2]) };
}

/* One overlay page: the template's feeds and counter, with get_data / update_data answered from
   `store` (Mycelian's database) so reloads can be simulated with a second page. Replies are
   shaped like web_engine's get_data handler: a stored dict comes back with path added, a
   missing path as {path, data: null}. */
function page(name, store) {
    const { feeds, counterId, meta } = compiled(name);
    const s = setupRuntime({ html: `<div id="${meta.elementId}"></div>` });
    const emit = s.socket.emit;
    s.socket.emit = (ev, data, ...rest) => {
        emit(ev, data, ...rest);
        if (ev === "get_data") {
            const doc = store[data.path];
            const reply = doc ? { ...doc, path: data.path } : { path: data.path, data: null };
            s.socket._recv("get_data", { ...reply, request_id: data.request_id });
        } else if (ev === "update_data") {
            store[data.path] = { ...store[data.path], ...data.data };
            rest[0](true);
        }
        return s.socket;
    };
    s.win.__sporeCounterMeta[counterId] = Object.assign({ format: "{value}" }, meta);
    s.win.__sporeFeeds = feeds;
    s.win.sporeCounterHydrate(counterId);
    s.win.sporeInitFeeds();
    const send = (ev, payload) => s.socket._recv(ev, payload);
    const value = () => s.win.__sporeCounters[counterId];
    return { s, send, value, meta };
}

test("bitcounter adds each cheer's bits once and ignores everything else", () => {
    const store = {};
    const p = page("bitcounter", store);
    assert.equal(p.value(), 0);
    p.send("instant_alert", { type: "cheer", username: "a", amt_cheered: 500 });   // Twitch cheer
    assert.equal(p.value(), 500);
    p.send("next_alert", { alert_type: "bit", amt_cheered: 500, queue_seq: 1 });    // same cheer, queued
    assert.equal(p.value(), 500, "the queued copy of a cheer is not counted again");
    p.send("instant_alert", { type: "bits_use", amt_cheered: 100, power_up_type: "Celebration" });
    p.send("instant_alert", { type: "bits", username: "k", amount: 250, source: "kick" });
    p.send("instant_alert", { alert_type: "bit", amt_cheered: 50 });                // editor preview mock
    assert.equal(p.value(), 900);
    for (const other of [
        { type: "follow", username: "f" },
        { type: "sub", tier: 1 },
        { type: "giftsub", gift_qty: 5 },
        { type: "donation", amount: 20 },
        { type: "raid", raider_count: 30 },
        { type: "cheer", amt_cheered: 999, is_replay: true },
    ]) { p.send("instant_alert", other); }
    assert.equal(p.value(), 900);
    assert.equal(p.meta.database_path, "bitcounter/counters");
    assert.deepEqual(Object.keys(store), ["bitcounter/counters"]);
    assert.equal(store["bitcounter/counters"].bit_count, 900);
});

test("bitcounter keeps its total across a reload", () => {
    const store = { "bitcounter/counters": { bit_count: 1234 } };
    const p = page("bitcounter", store);
    assert.equal(p.value(), 1234);
    p.send("instant_alert", { type: "cheer", amt_cheered: 66 });
    assert.equal(page("bitcounter", store).value(), 1300);
});

test("subcounter counts a gift of 5 once, plus subs and resubs", () => {
    const store = {};
    const p = page("subcounter", store);
    // Twitch: one giftsub alert carries the whole gift; recipients raise no sub alert.
    p.send("instant_alert", { type: "giftsub", username: "g", tier: 1, gift_qty: 5, recipient: "" });
    p.send("next_alert", { alert_type: "giftsub", gift_qty: 5, queue_seq: 2 });
    assert.equal(p.value(), 5);
    p.send("instant_alert", { type: "sub", username: "n", tier: 1 });
    p.send("instant_alert", { type: "resub", username: "r", tier: 1, cumulative_months: 7 });
    p.send("instant_alert", { type: "giftsub", gift_qty: 3, source: "kick", amount: 3 });
    p.send("instant_alert", { alert_type: "giftsub", gift_qty: 2 });                // preview mock
    assert.equal(p.value(), 12);
    for (const other of [
        { type: "follow" }, { type: "cheer", amt_cheered: 500 }, { type: "raid", raider_count: 9 },
        { type: "sub", is_replay: true },
    ]) { p.send("instant_alert", other); }
    assert.equal(p.value(), 12);
    assert.deepEqual(Object.keys(store), ["subcounter/counters"]);
    assert.equal(store["subcounter/counters"].counter1, 12);
});

test("subcounter keeps its count across a reload and stops at 75", () => {
    const store = { "subcounter/counters": { counter1: 72 } };
    const p = page("subcounter", store);
    assert.equal(p.value(), 72, "a reload no longer resets the count");
    p.send("instant_alert", { type: "giftsub", gift_qty: 5 });
    assert.equal(p.value(), 75);
    p.send("instant_alert", { type: "sub" });
    assert.equal(p.value(), 75);
    assert.equal(store["subcounter/counters"].counter1, 75);
    assert.equal(page("subcounter", store).value(), 75);
});
