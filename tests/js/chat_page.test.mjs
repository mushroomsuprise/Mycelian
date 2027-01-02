// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// templates/chat.html as a page: requests to Twitch, connector actions and live settings.

import test from "node:test";
import assert from "node:assert/strict";
import { readSource, run } from "./helpers/env.mjs";
import { openPage } from "./helpers/overlay_runner.mjs";

function open(settings = { KeepMessages: false }) {
    const { elements } = JSON.parse(readSource("templates/template_configs/chat.json"));
    return openPage(readSource("templates/chat.html"), { ...Object.fromEntries(elements.map((e) => [e.id, e.value])), ...settings });
}

const requests = (page) => page.socket.emitted.filter((e) => e[0] === "twitch-api-request").map((e) => e[1].requestId);

test("an outage at Twitch doesn't multiply the badge requests", () => {
    const page = open();
    run(page.win, "streamerID = '1'; fetchTwitchBadges();");
    let answered = requests(page).length - 2;
    for (let second = 0; second < 120; second++) {
        const all = requests(page);
        for (; answered < all.length; answered++) {
            page.socket._recv("twitch-api-response", { success: false, requestId: all[answered], error: "Network error during API call: x" });
        }
        page.clock.tick(1000);
    }
    const sent = requests(page).filter((id) => id.endsWith("-badges")).length;
    assert.ok(sent >= 6 && sent <= 24, `${sent} badge requests in two minutes`);
});

test("after an outage the badges load and the next retry is quick again", () => {
    const page = open();
    run(page.win, "streamerID = '1';");
    const fail = () => page.socket._recv("twitch-api-response", { success: false, requestId: "twitch-user-badges", error: "Not connected" });
    const waits = () => { const n = requests(page).length; let s = 0; while (requests(page).length === n && s < 120) { page.clock.tick(1000); s++; } return s; };
    fail(); assert.equal(waits(), 2);
    fail(); assert.equal(waits(), 4);
    page.socket._recv("twitch-api-response", { success: true, requestId: "twitch-user-badges", data: { data: [] } });
    fail(); assert.equal(waits(), 2);
});

test("the temporary random font shows and goes away", () => {
    const page = open();
    const font = () => page.doc.getElementById("chat-temporary-font")?.textContent || "";
    page.socket._recv("chat_temporary_random_font", { duration: 5 });
    assert.match(font(), /#chat.*font-family: .+/);
    page.clock.tick(3000);
    page.socket._recv("chat_temporary_random_font", { duration: 5 });
    page.clock.tick(4000);
    assert.notEqual(font(), "");
    page.clock.tick(1500);
    assert.equal(font(), "");
});

test("a connector message can carry the moderator badge", () => {
    const page = open();
    run(page.win, `badgeCache.global = [{ set_id: "moderator", versions: [{ id: "1", image_url_1x: "https://x/mod.png" }] }];`);
    page.socket._recv("chat_add_message", { id: "a", username: "Ann", message: "hi", is_moderator: true });
    page.socket._recv("chat_add_message", { id: "b", username: "Bob", message: "hi", is_moderator: false });
    page.clock.tick(500);
    assert.equal(page.doc.querySelectorAll('#chat img[alt="moderator"]').length, 1);
});

test("emptying the list of filtered names works at once", () => {
    const page = open();
    run(page.win, "updateChatSettings({ filteredUsernames: 'bot1\\nBot2' }); window.__a = filteredUsernames.length;" +
        "updateChatSettings({ filteredUsernames: '' }); window.__b = filteredUsernames.length;");
    assert.deepEqual([page.win.__a, page.win.__b], [2, 0]);
});

test("viewers without a color of their own get the chosen one, white keeps the different colors", () => {
    const page = open();
    const color = (name, twitch) => run(page.win, `getUsernameColor(${JSON.stringify(name)}, ${JSON.stringify(twitch ?? null)})`);
    const before = color("Ann");
    assert.notEqual(before, "#FFFFFF");
    assert.notEqual(before, color("Bobby"));
    run(page.win, "setFallbackUsernameColor('#22e4f5');");
    assert.deepEqual([color("Ann"), color("Bobby"), color("Cat", "#FF0000")], ["#22E4F5", "#22E4F5", "#FF0000"]);
    run(page.win, "setFallbackUsernameColor('#ffffff');");
    assert.deepEqual([color("Ann"), color("Cat")], [before, "#FF0000"]);
});

test("the chosen name color is used from the start", () => {
    const { elements } = JSON.parse(readSource("templates/template_configs/chat.json"));
    const values = Object.fromEntries(elements.map((e) => [e.id, e.value]));
    const page = openPage(readSource("templates/chat.html"), { ...values, DefaultUsernameColor: "#22e4f5" });
    page.socket._recv("chat", { id: "a", username: "Ann", message: "hi" });
    assert.equal(run(page.win, "getUsernameColor('Ann', '')"), "#22E4F5");
});

test("clearing one platform's chat leaves the others", () => {
    const page = open(), shown = () => [...page.doc.getElementById("chat").querySelectorAll(".chat-message")].map((m) => m.id);
    const fill = () => ["twitch", "kick"].forEach((platform) => page.socket._recv("new-message", { id: platform, username: "Ann", message: "hi", platform }));
    fill();
    page.socket._recv("clear-chat", { platform: "twitch" });
    assert.deepEqual(shown(), ["msg-kick"]);
    fill();
    page.socket._recv("clear-chat");
    assert.deepEqual(shown(), []);
});

/* ----- Keep Messages After a Refresh (the page's side of chat_memory.js) ----- */

const KEY = "mycelian_chat_memory:/parity";
const lines = (page) => [...page.doc.getElementById("chat").querySelectorAll(".chat-message")].map((m) => m.textContent.trim());
const message = (id, more = {}) => ({ id, username: "Ann", userid: "1", message: id, platform: "twitch", type: "chat", timestamp: 1, ...more });
const stored = (page) => JSON.parse(page.win.localStorage.getItem(KEY));

/* A page whose settings have loaded, with nobody signed in to Twitch. `memory`: what an earlier page stored. */
async function keeping(memory = null, answer = {}) {
    const page = open({ EnableYouTubeChat: true });
    if (memory) { page.win.localStorage.setItem(KEY, JSON.stringify(memory)); }
    page.socket._recv("streamer-info", { user_id: null });
    for (let i = 0; i < 20; i++) { await new Promise((done) => setImmediate(done)); }
    page.answer = () => page.socket._recv("chat_session", { session: "s1", sessions: ["s1"], removed: [], ...answer });
    return page;
}

test("after a refresh everything is back: messages, alerts, connector lines and a lasting banner", async () => {
    const before = await keeping();
    before.answer();
    before.socket._recv("new-message", message("hello"));
    before.socket._recv("activity_feed_alert", { type: "Follow", username: "Bob", message: "Bob followed!" });
    before.socket._recv("chat_add_message", { username: "Host", message_text: "from a connector" });
    before.socket._recv("new-message", message("notice", { type: "event" }));
    before.socket._recv("new-message", message("pretend", { simulated: true }));
    before.socket._recv("chat_display_banner", { action: "show", message: "Rules: be kind", permanent: true, duration: 0 });
    before.clock.tick(1500);
    const shown = lines(before).filter((t) => !t.includes("pretend"));
    assert.equal(shown.length, 4, shown.join(" | "));

    const after = await keeping(stored(before));
    after.socket._recv("new-message", message("new"));
    assert.deepEqual(lines(after), [], "waits for the answer");
    after.answer();
    assert.deepEqual(lines(after), [...shown, "Ann:new"]);
    const rows = after.doc.getElementById("chat").querySelectorAll(".chat-message");
    assert.deepEqual([rows[0].style.animation, rows[4].style.animation || ""], ["none", ""]);
    assert.match(after.doc.getElementById("chat-banner").textContent, /be kind/);
    after.clock.tick(1500);
    assert.equal(stored(after).lines.length, 6, "a second refresh has them too");
});

test("a new session starts empty and forgets the old lines", async () => {
    const page = await keeping({ session: "old", lines: [{ event: "new-message", data: message("a"), at: 1 }] });
    page.win.localStorage.setItem("mycelian_chat_memory:/gone", JSON.stringify({ session: "old", lines: [] }));
    page.answer();
    assert.deepEqual(lines(page), []);
    page.clock.tick(1500);
    assert.deepEqual(stored(page), { session: "s1", lines: [] });
    assert.equal(page.win.localStorage.getItem("mycelian_chat_memory:/gone"), null);
});

test("what was removed while the page was closed stays away, what came later stays", async () => {
    const at = (page, s) => page.win.Date.now() - s * 1000;
    const probe = await keeping();
    const line = (id, s, more) => ({ event: "new-message", data: message(id, more), at: at(probe, s) });
    const page = await keeping({ session: "s1", lines: [line("a", 50), line("b", 40), line("c", 30, { userid: "7", username: "Troll" }), line("d", 20), line("e", 5)] },
        { removed: [{ event: "remove-messages", data: ["b"], age_s: 35 }, { event: "message_moderation", data: { platform: "twitch", actions: { ban: { user_id: "7" } } }, age_s: 25 }] });
    page.answer();
    assert.deepEqual(lines(page), ["Ann:a", "Ann:d", "Ann:e"]);
    const cleared = await keeping({ session: "s1", lines: [line("a", 50), line("b", 5)] }, { removed: [{ event: "clear-chat", data: null, age_s: 10 }] });
    cleared.answer();
    assert.deepEqual(lines(cleared), ["Ann:b"]);
});

test("deleted and pushed out messages are not remembered", async () => {
    const page = await keeping();
    page.answer();
    run(page.win, "maxMessages = 3;");
    for (const id of ["a", "b", "c", "d", "e"]) { page.socket._recv("new-message", message(id)); }
    page.socket._recv("remove-messages", ["d"]);
    page.clock.tick(1500);
    assert.deepEqual(stored(page).lines.map((l) => l.data.id), ["c", "e"]);
});

test("without an answer, or without the emotes, chat goes on after a while", async () => {
    const page = await keeping();
    page.socket._recv("new-message", message("a"));
    page.clock.tick(9000);
    assert.deepEqual(lines(page), []);
    page.clock.tick(1500);
    assert.deepEqual(lines(page), ["Ann:a"]);
    const slow = open({});
    slow.socket._recv("chat_session", { session: "s1", sessions: ["s1"] });
    slow.socket._recv("new-message", message("b"));
    assert.deepEqual(lines(slow), []);
    slow.clock.tick(4100);
    assert.deepEqual(lines(slow), ["Ann:b"]);
});

test("a page that lost the connection says it was open all the time", async () => {
    const page = await keeping();
    page.answer();
    page.socket.connect();
    const asked = page.socket.emitted.filter((e) => e[0] === "chat_session_request").map((e) => JSON.parse(JSON.stringify(e[1])));
    assert.deepEqual(asked, [{ session: "", alive: false }, { session: "s1", alive: true }]);
});

test("Keep Messages After a Refresh can be off", () => {
    const page = open();
    page.socket._recv("new-message", message("a"));
    page.clock.tick(2000);
    assert.deepEqual(lines(page), ["Ann:a"]);
    assert.equal(page.win.localStorage.getItem(KEY), null);
    assert.equal(page.socket.emitted.filter((e) => e[0] === "chat_session_request").length, 0);
});
