// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// templates/chat.html as a page: requests to Twitch, connector actions and live settings.

import test from "node:test";
import assert from "node:assert/strict";
import { readSource, run } from "./helpers/env.mjs";
import { openPage } from "./helpers/overlay_runner.mjs";

function open() {
    const { elements } = JSON.parse(readSource("templates/template_configs/chat.json"));
    return openPage(readSource("templates/chat.html"), Object.fromEntries(elements.map((e) => [e.id, e.value])));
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
