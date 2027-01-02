// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The Rule window tests with events that look like the real ones, finds alerts by name, lists
// the fields of split rows, and says when something a rule reads is gone.

import test from "node:test";
import assert from "node:assert/strict";
import { plain, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel, control, setValue } from "./helpers/editor_env.mjs";

const AT = 1900000000;
const SAMPLES = {
    at: AT,
    samples: {
        poll_state: { question: "Next game?", status: "active", server_now: AT, ends_at: AT + 60, total_votes: 9,
            options: [{ id: "1", name: "Red", votes: 6 }, { id: "2", name: "Blue", votes: 3 }] },
    },
    kinds: {
        minigame_update: {
            trivia: { kind: "trivia", server_now: AT, question: "2 + 2?" },
            plinko: { kind: "plinko", server_now: AT, drops: [{ name: "Ann", slot: 2 }] },
        },
    },
};
const boot = (extra = {}) => bootEditor({
    template: "zz", models: { zz: blankModel("zz", extra) }, routes: [["/api/spore-studio/event-samples", SAMPLES]],
});
const dlg = (s) => s.doc.querySelector(".ss-fd");
const fd = (s, name) => dlg(s).querySelector('[data-fd="' + name + '"]');
const ALERT = { kind: "event", events: ["next_alert"] };
const sampleOf = (s, feed, el) => s.E.feedSamplePayload(s.E.normalizeFeed(feed), el || null);

test("an alert's test event only has the fields of its own kind", async () => {
    const s = await boot();
    const follow = sampleOf(s, { source: ALERT });
    assert.equal(follow.alert_type, "follow");
    for (const key of ["amount", "tier", "gift_qty", "raider_count", "amt_cheered", "is_prime"]) { assert.equal(key in follow, false, key); }
    const bits = sampleOf(s, { source: ALERT, value: { number: "{amt_cheered} / 100" } });
    assert.deepEqual([bits.alert_type, bits.quantity], ["bit", bits.amt_cheered], "{amt_cheered} makes it a cheer");
    const both = sampleOf(s, { source: ALERT, filters: { alert_types: ["raid", "giftsub"], rules: [{ field: "gift_qty", op: "gte", value: "5" }] } });
    assert.deepEqual([both.alert_type, both.gift_qty], ["giftsub", 5], "of the picked kinds, the one with the field it checks");
    const never = sampleOf(s, { source: ALERT, filters: { alert_types: ["follow"], rules: [{ field: "amount", op: "gt", value: "5" }] } });
    assert.equal("amount" in never, false, "a follow never has an amount, so the test fails as it will live");
    assert.equal(sampleOf(s, { source: ALERT, filters: { alert_types: ["sub"] } }).tier, "1", "tiers as real alerts send them");
});

test("polls, mini-games and lists are tested with a ready-made event, with times from now", async () => {
    const s = await boot();
    const poll = sampleOf(s, { source: { kind: "event", events: ["poll_state"] } });
    assert.equal(poll.options[0].name, "Red");
    const clock = () => s.clock.wallNow() / 1000;
    assert.ok(Math.abs(poll.ends_at - clock() - 60) < 5, "the poll ends a minute from now");
    assert.equal(poll.total_votes, 9);
    const game = { source: { kind: "event", events: ["minigame_update"] } };
    assert.equal(sampleOf(s, game, { type: "plinko" }).kind, "plinko", "the block's own game");
    assert.equal(sampleOf(s, { ...game, filters: { rules: [{ field: "kind", op: "eq", value: "plinko" }] } }, { type: "trivia" }).kind, "plinko");
    // The window may be open for a while before the event is sent.
    const sent = s.E.feedPreviewEmit({ type: "text" }, s.E.normalizeFeed(game), { kind: "trivia", server_now: AT, ends_at: AT + 30 });
    assert.ok(Math.abs(sent.data.ends_at - clock() - 30) < 5);
    const t = await s.add("text");
    t.data_feed = [s.E.normalizeFeed({ id: "f", source: { kind: "event", events: ["poll_state"] }, actions: [{ target: "show" }] })];
    s.E.openFeedDialog(t, "f");
    const opened = JSON.parse(fd(s, "sample").value);
    delete opened.server_now; // real polls don't send the server's time
    s.clock.tick(300000);
    const late = s.E.feedPreviewEmit(t, s.E.feedDialog.work, opened).data;
    assert.ok(Math.abs(late.ends_at - clock() - 60) < 5, "five minutes later the poll still has a minute");
    assert.equal(s.E.state.eventSamples.samples.poll_state.ends_at, AT + 60, "the ready-made event itself stays");
});

test("without the ready-made events a winner event still has winners", async () => {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz") }, routes: [["/api/spore-studio/event-samples", { status: 500, body: { error: "x" } }]] });
    const out = sampleOf(s, { source: { kind: "event", events: ["giveaway_winner"] } });
    assert.deepEqual(plain(out.winners), ["StreamFan42"]);
});

test("searching the events finds alert kinds", async () => {
    const s = await boot();
    const t = await s.add("text");
    t.data_feed = [s.E.normalizeFeed({ id: "f", source: { kind: "event", events: ["new-message"] }, actions: [{ target: "show" }] })];
    s.E.openFeedDialog(t, "f", { step: "source" });
    const kinds = (q) => {
        setValue(s.win, fd(s, "search"), q, ["input"]);
        return dlg(s).querySelectorAll(".ss-fd__card[data-kind]").map((c) => c.getAttribute("data-kind"));
    };
    assert.deepEqual(kinds("cheer"), ["bit"]);
    assert.deepEqual(kinds("tip"), ["donation"]);
    assert.ok(kinds("alert").includes("follow") && kinds("alert").includes("any"));
    assert.ok(!dlg(s).querySelector(".ss-fd__card[data-kind].is-on"), "nothing is picked yet");
    kinds("raid");
    dlg(s).querySelector('.ss-fd__card[data-kind="raid"]').click();
    await settle();
    const w = s.E.feedDialog.work;
    assert.deepEqual([plain(w.source.events), plain(w.filters.alert_types)], [["instant_alert", "next_alert", "new-message"], ["raid"]]);
    assert.equal(dlg(s).querySelector('.ss-fd__card[data-kind="raid"]').getAttribute("aria-pressed"), "true");
});

test("fields with open values get a text check, and a kind's own fields show for that kind", async () => {
    const s = await boot();
    const keys = (events, filters) => s.E.feedEnumFields(s.E.feedPayloadFields(s.E.normalizeFeed({ source: { kind: "event", events } })), filters).map((f) => f.key);
    assert.ok(!keys(["archipelago_message"]).includes("sender"), "a player's name isn't one of two samples");
    assert.ok(!keys(["next_alert"]).includes("is_prime"));
    assert.ok(keys(["next_alert"], { alert_types: ["sub"] }).includes("is_prime"));
});

test("Split into rows: the entries' own fields are offered and known", async () => {
    const s = await boot();
    const feed = s.E.normalizeFeed({ source: { kind: "event", events: ["poll_state"] }, value: { number: "{votes}", split_field: "options" }, actions: [{ target: "list_add" }] });
    assert.deepEqual(plain(s.E.feedEntryFields(feed)).map((f) => f.key), ["name", "votes"]);
    assert.deepEqual(plain(s.E.feedFormulaUnknownFields(feed)), []);
    feed.value.split_field = "";
    assert.deepEqual(plain(s.E.feedEntryFields(feed)), []);
    assert.equal(s.E.feedPreviewValueText([{ name: "Red", votes: 6 }, { name: "Blue" }]), "Red, Blue", "a list reads as names, as on stream");
});

test("a live value starts with re-reads that fit it, and browsing tabs leaves nothing behind", async () => {
    const s = await boot();
    const t = await s.add("text");
    s.E.openFeedDialog(t, null, { step: "source" });
    const src = s.E.feedDialog.work.source;
    const tab = (id) => dlg(s).querySelector('.ss-fd__tab[data-tab="' + id + '"]').click();
    const before = JSON.stringify(src);
    tab("value");
    assert.deepEqual([src.refresh_ms, plain(src.refresh_on)], [1000, ["instant_alert", "next_alert"]]);
    tab("event");
    assert.equal(JSON.stringify(Object.assign({}, src)), before);
    tab("value");
    setValue(s.win, control(dlg(s), "Live value"), "chat.username", ["change"]);
    await settle();
    assert.deepEqual(plain(src.refresh_on), ["new-message"]);
    src.refresh_on = [];
    src.refresh_ms = 0;
    assert.ok(s.E.feedLocalProblems(t, s.E.feedDialog.work).some((p) => /never read again/.test(p)));
});

test("a rule says when the counter, Twitch rule or block it reads is gone", async () => {
    const s = await boot();
    const t = await s.add("text");
    const c = await s.add("counter");
    const id = c.counter.counter_id;
    const problems = (source) => s.E.feedLocalProblems(t, s.E.normalizeFeed({ source, actions: [{ target: "show" }] })).join("\n");
    const counter = (source_id) => ({ kind: "value", value: { source: "counter", source_id } });
    assert.doesNotMatch(problems(counter(id)), /isn't in this template/);
    assert.match(problems(counter("gone")), /The counter this live value reads isn't in this template anymore\. Pick another counter/);
    assert.match(problems({ kind: "value", value: { source: "twitch", twitch_binding: "gone", twitch_path: "data" } }), /Twitch API rule .* isn't in this template/);
    const wheel = await s.add("wheel");
    const out = (elementId) => ({ kind: "template_output", template_output: { template: "zz", event: "wheel_result", match: { elementId } } });
    assert.doesNotMatch(problems(out(wheel.id)), /deleted or renamed/);
    assert.match(problems(out("old_wheel")), /The block this waits for was deleted or renamed in .*Pick its result again/);
    assert.equal(s.E.feedSourceSummary(s.E.normalizeFeed({ source: counter(id) })), "Another counter: " + s.E.listCountersInModel()[0].label);
});
