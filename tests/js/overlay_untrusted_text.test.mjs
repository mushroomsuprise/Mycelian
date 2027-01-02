// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// The chat and alerts overlays show text that any viewer can send. Whatever it holds, it must
// reach the page as text: no tag and no attribute of it may become part of the page.

import test from "node:test";
import assert from "node:assert/strict";
import { readSource, run } from "./helpers/env.mjs";
import { openPage } from "./helpers/overlay_runner.mjs";

function open(name, changes = {}) {
    const { elements } = JSON.parse(readSource(`templates/template_configs/${name}.json`));
    return openPage(readSource(`templates/${name}.html`), { ...Object.fromEntries(elements.map((e) => [e.id, e.value])), KeepMessages: false, ...changes });
}

const ATTACK = "<img src=x onerror=PWNED(1) class=emote-img>";

function chatLine(page, message, extra = {}) {
    page.socket._recv("new-message", {
        id: "m1", username: "viewer", userid: "5", message, emotes: null, fragments: null,
        type: "chat", message_type: "text", badges: null, color: "#ffffff", ...extra });
    page.clock.tick(500);
    return page.doc.getElementById("msg-m1").querySelector(".message-content");
}

/* Every image in the element was made by the overlay: it has the overlay's own handler or none. */
function foreign(el) {
    return [...el.querySelectorAll("*")].filter((n) =>
        /PWNED/.test(n.getAttribute("onerror") || "") || n.getAttribute("onload") || n.getAttribute("src") === "x")
        .map((n) => n.outerHTML);
}

for (const [label, text, emotes] of [
    ["without an emote", ATTACK, null],
    ["after an emote", `Kappa ${ATTACK}`, "25:0-4"],
    ["before an emote", `${ATTACK} Kappa`, `25:${ATTACK.length + 1}-${ATTACK.length + 5}`],
    ["inside an emote's range", ATTACK, `25:0-${ATTACK.length - 1}`],
]) {
    test(`chat shows a typed image tag as text, ${label}`, () => {
        for (const action of [false, true]) {
            const page = open("chat");
            const el = action
                ? chatLine(page, `\u0001ACTION ${text}\u0001`, { emotes: null, message_type: "text" })
                : chatLine(page, text, { emotes });
            assert.deepEqual(foreign(el), []);
            assert.equal(el.querySelectorAll("img").length, !action && emotes ? 1 : 0);
        }
    });
}

test("chat escapes a typed tag in /me messages with emotes", () => {
    const page = open("chat");
    page.win.__m = `Kappa ${ATTACK}`;
    run(page.win, "window.__out = parseEmotesForAction(window.__m, '25:0-4', '#fff', 0);");
    const box = page.doc.createElement("div");
    box.innerHTML = page.win.__out;
    assert.deepEqual(foreign(box), []);
    assert.equal(box.querySelectorAll("img").length, 1);
});

test("chat escapes a typed tag in a sub message with emotes", () => {
    const page = open("chat");
    page.win.__m = `Kappa ${ATTACK}`;
    run(page.win, "window.__out = parseSubscriptionEmotesMessage(window.__m, [{ begin: 0, end: 4, id: '25' }]);");
    const box = page.doc.createElement("div");
    box.innerHTML = page.win.__out;
    assert.deepEqual(foreign(box), []);
    assert.equal(box.querySelectorAll("img").length, 1);
});

test("chat doesn't take a typed tag for the emote under a zero-width emote", () => {
    for (const fn of ["processTextForEmotes(m)", "processTextForEmotesAction(m, '#fff')",
        "processTextForEmotesWithContext(m, [])", "processTextForEmotesActionWithContext(m, [], '#fff')"]) {
        const page = open("chat");
        page.win.__m = "<img/src=x/onerror=PWNED(1)/class=emote-img> RainTime";
        run(page.win, `findEmoteWithMetadata = (w) => w === "RainTime" || w === "peepo"
            ? { url: "https://cdn.example/" + w + ".webp", name: w, isZeroWidth: w === "RainTime", source: "7TV" } : null;
            window.__out = (function (m) { return ${fn}; })(window.__m);
            window.__ok = (function (m) { return ${fn}; })("peepo RainTime");`);
        const box = page.doc.createElement("div");
        box.innerHTML = page.win.__out;
        assert.deepEqual(foreign(box), [], fn);
        box.innerHTML = page.win.__ok;
        assert.equal(box.querySelectorAll(".emote-container img").length, 2, fn);
    }
});

test("chat still shows emotes and the text around them in order", () => {
    const el = chatLine(open("chat"), "hi Kappa there Kappa", { emotes: "25:3-7,15-19" });
    assert.equal(el.querySelectorAll("img.emote-img").length, 2);
    assert.match(el.innerHTML.replace(/<img[^>]*>/g, "[K]"), /^hi \[K\] there \[K\]$/);
});

test("chat ignores emote positions that overlap or lie outside the message", () => {
    const el = chatLine(open("chat"), "Kappa yes", { emotes: "25:0-4,2-6,90-95/x:y-z" });
    assert.equal(el.querySelectorAll("img").length, 1);
    assert.match(el.textContent, /yes/);
});

test("a quote in a GIF message stays inside the picture's description", () => {
    const el = chatLine(open("chat", { EnableGifs: true }), 'lol" onload="PWNED(1)', { gif_url: "https://media.example/a.gif" });
    const img = el.querySelector("img.chat-gif");
    assert.equal(img.getAttribute("onload"), null);
    assert.equal(img.getAttribute("alt"), 'lol" onload="PWNED(1)');
});

async function alertMessage(alert) {
    const page = open("alerts");
    page.socket._recv("next_alert", {
        queue_seq: 1, queue_holders: ["parity"], alert_type: "resub", username: "viewer", duration: 3, resub_month: 3, ...alert });
    for (let t = 0; t < 1500; t += 50) { page.clock.tick(50); await Promise.resolve(); }
    return page.doc.getElementById("alertMessage");
}

test("an alert shows a typed image tag as text, with and without emotes", async () => {
    for (const emotes of [null, [{ begin: 0, end: 4, id: "25" }]]) {
        const el = await alertMessage({ message: `Kappa ${ATTACK} bye`, emotes });
        assert.deepEqual(foreign(el), []);
        assert.equal(el.querySelectorAll("img").length, emotes ? 1 : 0);
        assert.match(el.textContent, /onerror=PWNED\(1\)/);
    }
});

test("an emote id can't add attributes to an alert's picture", async () => {
    const el = await alertMessage({ message: "Kappa", emotes: [{ begin: 0, end: 4, id: '25" onload="PWNED(1)' }] });
    assert.deepEqual(foreign(el), []);
});
