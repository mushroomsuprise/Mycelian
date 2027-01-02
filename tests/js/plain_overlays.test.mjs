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
    const page = open("chat", { KeepMessages: false });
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

const member = (more) => ({
    party_slot: 0, id: 0, name: "Cloud", level: 7, hp: 10, max_hp: 20, mp: 1, max_mp: 2, limit: 9, atb: 0.5, row: "FR",
    slot_empty: false, ailments: [], weapon_name: "Buster Sword", armor_name: "Bronze Bangle", accessory_name: "", ...more,
});
const enemy = { slot: 4, name: "Reno", hp: 5, max_hp: 9, mp: 0, max_mp: 0, atb: 0.5, ailments: ["Slow"] };
function ff7(snapshot) {
    const page = open("ff7");
    page.socket._recv("game_hook_payload", {
        v: 1, hooks: { ff7: { attached: true, battle: true, battle_ui: true, party: [member()], enemies: [enemy], ...snapshot } },
    });
    return page;
}
const modes = (page, id) => new Set([0, 1, 2, 3].map(() => {
    page.clock.tick(3500);  // the default time per view
    run(page.win, "updateFf7Rotors();");
    return page.doc.getElementById(id).textContent;
}));

test("the FF7 overlay leaves out ATB bars only when the game doesn't report them", () => {
    const pc = ff7({});
    assert.deepEqual([...modes(pc, "enemyStatusHeader")].sort(), ["ATB", "Status"]);
    assert.deepEqual([...modes(pc, "partyStatusHeader")].sort(), ["Limit / ATB", "Status"]);
    const lifestream = ff7({ atb_available: false });
    assert.deepEqual([...modes(lifestream, "enemyStatusHeader")], ["Status"]);
    assert.deepEqual([...modes(lifestream, "partyStatusHeader")].sort(), ["Limit", "Status"]);
});

test("the FF7 overlay knows the flashback guests by their id and shows gear names as text", () => {
    const page = ff7({});
    run(page.win, `window.__s = [ff7PortraitStem({ id: 9, name: "Strife" }), ff7PortraitStem({ id: 10, name: "Seph" }), ff7PortraitStem({ id: 6, name: "Cait" })];`);
    assert.deepEqual([...page.win.__s], ["youngcloud", "sephiroth", "caitsith"]);
    run(page.win, `window.__g = buildPartyRotorInnerHtml({ weapon_name: "<img src=x>" }, "gear", false);`);
    assert.ok(page.win.__g.includes("&lt;img src=x&gt;") && !page.win.__g.includes("<img"));
});
