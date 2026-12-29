// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// The hand-written goal overlays (sub bar, bit bar), fed with the instant alerts each platform
// really sends. The payloads come from the event contracts, which the Python tests check against
// the platform handlers, so an overlay can't read a field no platform sends.

import test from "node:test";
import assert from "node:assert/strict";
import { readSource, run } from "./helpers/env.mjs";
import { openPage } from "./helpers/overlay_runner.mjs";

const contract = (platform) => JSON.parse(readSource(`tests/fixtures/event_contracts/${platform}.json`));
const instant = (platform, scenario) => contract(platform)[scenario].instant_alert[0];

function open(name, changes = {}) {
    const { elements } = JSON.parse(readSource(`templates/template_configs/${name}.json`));
    const settings = { ...Object.fromEntries(elements.map((e) => [e.id, e.value])), Enabled: true, ...changes };
    return openPage(readSource(`templates/${name}.html`), settings);
}

function play(page, alerts) {
    for (const alert of alerts) {
        page.socket._recv("instant_alert", alert);
        page.clock.tick(2000);
    }
}

const SUBS = { DefaultCurrentSubs: 0, DefaultGoal: 1000, GiftsubMultiplier: 1, ResubMultiplier: 1 };
const number = (page, code) => { run(page.win, `window.__n = ${code};`); return page.win.__n; };
const subs = (page) => number(page, "subbarData.currentSubs");
const bits = (page) => number(page, "bitbarData.currentBits");

test("the sub bar counts every sub of a gift, whatever the platform", () => {
    for (const [platform, scenario, count] of [["twitch", "gift_bomb", 5], ["youtube", "gift", 5], ["kick", "gift", 3]]) {
        const page = open("subbar", SUBS);
        play(page, [instant(platform, scenario)]);
        assert.equal(subs(page), count, platform);
        assert.equal(page.doc.getElementById("subIndicator").textContent, `+${count} Gift Subs`);
    }
});

test("the sub bar shows how long a resub has lasted", () => {
    const twitch = { type: "resub", username: "Fan", tier: 1, cumulative_months: 15, duration_months: 1 };
    for (const [alert, months] of [[twitch, 15], [instant("youtube", "milestone_12"), 12], [instant("kick", "resub"), 4]]) {
        const page = open("subbar", SUBS);
        play(page, [alert]);
        assert.equal(subs(page), 1);
        assert.equal(page.doc.getElementById("subIndicator").textContent, `+1 Resub (${months} months)`);
    }
});

test("the bit bar counts a cheer once, and Kicks like bits", () => {
    const page = open("bitbar", { DefaultCurrentBits: 0, DefaultGoal: 1000 });
    // Twitch sends both of these for one cheer.
    play(page, [instant("twitch", "cheer"), ...(contract("twitch").bits_use.instant_alert || [])]);
    assert.equal(bits(page), 100);
    play(page, [instant("kick", "kicks")]);
    assert.equal(bits(page), 150);
});

test("chat takes away what a moderator removed, on that platform only", () => {
    const page = open("chat");
    const say = (id, userid, platform) => page.socket._recv("new-message", {
        id, userid, username: `${platform}-${userid}`, message: "hello", type: "chat", platform });
    const shown = () => [...page.doc.getElementById("chat").children].map((e) => e.id).join(" ");
    say("k1", "503", "kick"); say("k2", "503", "kick"); say("k3", "9", "kick");
    say("t1", "503", "twitch"); say("y1", "", "youtube");
    assert.equal(shown(), "msg-k1 msg-k2 msg-k3 msg-t1 msg-y1");
    const moderate = (platform, actions) => page.socket._recv("message_moderation", { platform, actions });
    moderate("kick", { delete: { message_id: "k1", user_id: "" } });
    assert.equal(shown(), "msg-k2 msg-k3 msg-t1 msg-y1");
    moderate("kick", { timeout: { user_id: "503", user_name: "PuffballPete" } });
    assert.equal(shown(), "msg-k3 msg-t1 msg-y1");
    moderate("kick", { ban: { user_id: "", user_name: "" } });  // nobody named: nothing goes
    moderate("twitch", { ban: { user_id: "503" } });
    assert.equal(shown(), "msg-k3 msg-y1");
});

test("one Stream Deck press counts once, though it arrives as two events", () => {
    const page = open("counter");
    page.socket._recv("connect");
    const shown = () => {
        page.clock.tick(2000);  // the change is animated
        return Number(/\d+/.exec(page.doc.getElementById("counterText").textContent)[0]);
    };
    const start = shown();
    page.socket._recv("counter_update", { action: "increment", value: 1 });
    page.socket._recv("counter_increment", { value: 1, also_sent_as: "counter_update" });
    assert.equal(shown(), start + 1);
    page.socket._recv("counter_increment", {});  // Source Controls and connectors send only this one
    assert.equal(shown(), start + 2);
});
