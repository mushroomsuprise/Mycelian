// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The Chat box block (kit/chat_box.js) on a fake overlay with a fake clock: what shows, what stays
// out, moderation, viewers' text as text, and a long busy stream that doesn't grow.

import test from "node:test";
import assert from "node:assert/strict";
import { loadScript, makeFetch, makeIo, makeWindow, plain, settle } from "./helpers/env.mjs";

const DIR = "assets/default_assets/spore_studio/kit/";
const KEY = "mycelian_chat_memory:overlay/chat";
const CHAT_CONFIG = { elements: [{ id: "EnableUsernameFiltering", value: true }, { id: "FilteredUsernames", value: "Nightbot\nMoobot" }] };

/* opts.memory: what an earlier page stored; without it the block runs as with Keep messages off. */
async function chat(attrs = {}, opts = {}) {
    if (opts.memory === undefined && !opts.preview) { attrs = { cb_keep: "false", ...attrs }; }
    const fetch = makeFetch([["/api/template-config/chat", opts.config || CHAT_CONFIG]]);
    const win = makeWindow({ fetch });
    loadScript(win, "assets/default_assets/chat_memory.js", { expose: false });
    for (const f of ["kit", "chat_box"]) { loadScript(win, DIR + f + ".js", { expose: false }); }
    if (opts.memory) { win.localStorage.setItem(KEY, JSON.stringify(opts.memory)); }
    const el = win.document.createElement("div");
    el.setAttribute("data-spore-kit", "chat_box");
    for (const [k, v] of Object.entries(attrs)) { el.setAttribute("data-spore-" + k.replace(/_/g, "-"), String(v)); }
    if (opts.style) { Object.assign(el.style, opts.style); }
    win.document.body.appendChild(el);
    const socket = makeIo()("http://x");
    let made = null;
    win.SporeKit.mount(el, { el, socket, preview: !!opts.preview, helix() {}, drives: () => false, emit() {}, load: (cb) => cb(null), save() {} }, (b) => { made = b; });
    await settle();
    let n = 0;
    return {
        win, el, socket, box: made.box, made, clock: win.__clock, fetch,
        on: (e, d) => socket._recv(e, d),
        say(message, more = {}) { n++; socket._recv("new-message", { id: "m" + n, username: "Mossling", userid: "1", message, platform: "twitch", type: "chat", ...more }); },
        draw() { win.__clock.tick(100); },
        rows: () => el.querySelectorAll(".spore-cb-row").map((r) => r.textContent),
        asked: (name) => socket.emitted.filter((e) => e[0] === name).map((e) => plain(e[1]))
    };
}

test("messages come in at the bottom or the top, the oldest go", async () => {
    const b = await chat({ cb_max: 3 });
    for (const t of ["one", "two", "three", "four"]) { b.say(t); b.draw(); }
    assert.deepEqual(b.rows(), ["Mossling: two", "Mossling: three", "Mossling: four"]);
    const top = await chat({ cb_max: 2, cb_newest: "top" });
    for (const t of ["one", "two", "three"]) { top.say(t); }
    top.draw();
    top.say("four"); top.draw();
    assert.deepEqual(top.rows(), ["Mossling: four", "Mossling: three"]);
    assert.ok(top.el.querySelector(".spore-kit-chat_box").classList.contains("is-top"));
});

test("platforms can be left out, and the others carry their mark", async () => {
    const b = await chat({ cb_youtube: "false" });
    b.say("a"); b.say("b", { platform: "youtube" }); b.say("c", { platform: "kick" });
    b.draw();
    assert.deepEqual(b.rows(), ["Mossling: a", "Mossling: c"]);
    assert.equal(b.el.querySelectorAll(".spore-cb-mark").length, 1);
    assert.equal(b.el.querySelector(".spore-cb-mark").getAttribute("aria-label"), "Kick");
    const all = await chat({ cb_mark: "always" });
    all.say("a"); all.draw();
    assert.equal(all.el.querySelectorAll(".spore-cb-mark.is-twitch").length, 1);
});

test("bots the Chat overlay hides, own names and commands stay out; the list follows a change", async () => {
    const b = await chat({ cb_hide: "SporeBot, @Other" });
    b.say("hi", { username: "NightBot" }); b.say("hi", { username: "sporebot" }); b.say("hi", { username: "x", user_login: "other" });
    b.say("!so me"); b.say("ok");
    b.draw();
    assert.deepEqual(b.rows(), ["Mossling: ok"]);
    b.fetch.on("/api/template-config/chat", { elements: [{ id: "EnableUsernameFiltering", value: false }, { id: "FilteredUsernames", value: "Nightbot" }] });
    b.on("template_config_updated", { template: "other" });
    b.on("template_config_updated", { template: "chat" });
    await settle();
    b.say("now", { username: "Nightbot" }); b.draw();
    assert.deepEqual(b.rows(), ["Mossling: ok", "Nightbot: now"]);
    const open = await chat({ cb_filter: "false", cb_commands: "false" });
    assert.equal(open.fetch.calls.length, 0);
    open.say("!so", { username: "Nightbot" }); open.draw();
    assert.deepEqual(open.rows(), ["Nightbot: !so"]);
});

test("what viewers write is text, whatever they write", async () => {
    const b = await chat({ cb_avatars: "true", cb_time: "24" });
    const evil = '<img src=x onerror=alert(1)><script>alert(1)</script>';
    b.say(evil, { username: evil, color: "red;background:url(https://evil.test)", badges: evil + ",moderator/1", avatar: "javascript:alert(1)",
        reply: { parent_user_name: evil, parent_message_body: evil } });
    b.say("x", { emote_parts: [{ text: "x", url: "https://evil.test/a.png", service: "gif" }, { text: "y", url: "javascript:alert(1)", service: "twitch" }] });
    b.draw();
    assert.equal(b.el.querySelectorAll("img, script").length, 0);
    assert.ok(b.rows()[0].includes(evil));
    assert.match(b.el.querySelector(".spore-cb-name").style.color, /^(#|rgb)/);
    assert.ok(b.rows()[1].endsWith("xy"), b.rows()[1]);
});

test("stacked letters and endless messages are cut down", async () => {
    const b = await chat();
    b.say("a" + "\u0301".repeat(200)); b.say("w".repeat(5000));
    b.draw();
    assert.ok(b.rows()[0].length < 20);
    assert.ok(b.rows()[1].length < 620 && b.rows()[1].endsWith("\u2026"));
});

test("emotes: pictures from every service, only the platforms' own, or words; one can sit on another", async () => {
    const parts = [{ text: "hi " }, { text: "Kappa", url: "https://static-cdn.jtvnw.net/emoticons/v2/25/default/dark/2.0", service: "twitch" }, { text: " " },
        { text: "SnowTime", url: "https://cdn.7tv.app/emote/1/2x.webp", service: "7tv", over: true }, { text: " ok" }];
    const more = { emote_parts: parts, fragments: [{ type: "text", text: "hi " }, { type: "emote", emote_id: "25", text: "Kappa" }, { type: "text", text: " SnowTime ok" }] };
    const alts = async (attrs) => { const b = await chat(attrs); b.say("hi Kappa SnowTime ok", more); b.draw(); return [b.el.querySelectorAll(".spore-cb-emote img").map((i) => i.alt), b.el.querySelectorAll(".spore-cb-emote").length, b.rows()[0]]; };
    assert.deepEqual(await alts({}), [["Kappa", "SnowTime"], 1, "Mossling: hi  ok"]);
    assert.deepEqual(await alts({ cb_emotes: "own" }), [["Kappa"], 1, "Mossling: hi  SnowTime ok"]);
    assert.deepEqual(await alts({ cb_emotes: "none" }), [[], 0, "Mossling: hi Kappa SnowTime ok"]);
});

test("/me, replies and notices read well", async () => {
    const b = await chat();
    b.say("\u0001ACTION waves\u0001"); b.say("/me nods"); b.say("action movie");
    // Twitch's pieces of a /me message come without the wrapper.
    b.say("\u0001ACTION dances\u0001", { is_action: true, fragments: [{ type: "text", text: "dances" }] });
    b.say("@SporeKid yes", { reply: { parent_user_name: "SporeKid", parent_user_login: "sporekid", parent_message_body: "really?" } });
    b.say("@SporeKidder yes", { reply: { parent_user_name: "SporeKid", parent_user_login: "sporekid" } });
    b.on("new-message", { id: "e1", type: "event", username: "", message: "Mossling watched 5 streams in a row" });
    b.draw();
    assert.deepEqual(b.rows(), ["Mossling waves", "Mossling nods", "Mossling: action movie", "Mossling dances", "\u21B3 @SporeKid: really?Mossling: yes",
        "\u21B3 @SporeKidMossling: @SporeKidder yes", "Mossling watched 5 streams in a row"]);
    const quiet = await chat({ cb_notices: "false", cb_replies: "false" });
    quiet.on("new-message", { id: "e1", type: "event", message: "notice" });
    quiet.say("@SporeKid yes", { reply: { parent_user_name: "SporeKid" } });
    quiet.draw();
    assert.deepEqual(quiet.rows(), ["Mossling: yes"]);
});

test("moderation: deleted messages, timeouts per platform and a cleared chat, also before they are drawn", async () => {
    const b = await chat();
    b.say("one"); b.say("two", { userid: "2", username: "Kid" }); b.say("three", { platform: "kick" });
    b.draw();
    b.say("four");
    b.on("message_moderation", { platform: "twitch", actions: { delete: { message_id: "m4" } } });
    b.draw();
    assert.deepEqual(b.rows(), ["Mossling: one", "Kid: two", "Mossling: three"]);
    b.on("message_moderation", { platform: "twitch", actions: { timeout: { user_id: "1", user_name: "Mossling" } } });
    assert.deepEqual(b.rows(), ["Kid: two", "Mossling: three"], "the Kick viewer with the same id stays");
    b.on("message_moderation", { platform: "kick", actions: { ban: { user_id: "", user_name: "mossling" } } });
    assert.deepEqual(b.rows(), ["Kid: two"]);
    b.say("five", { platform: "kick" }); b.draw();
    b.on("clear-chat", { platform: "twitch" });
    assert.deepEqual(b.rows(), ["Mossling: five"]);
    b.on("remove-messages", ["m5"]);
    assert.deepEqual(b.rows(), []);
    b.say("six"); b.on("clear-chat"); b.draw();
    assert.deepEqual(b.rows(), []);
    b.on("message_moderation", null); b.on("remove-messages", null);
});

test("a message that comes twice shows once", async () => {
    const b = await chat();
    b.say("one", { id: "same" }); b.draw();
    b.on("connect"); b.say("one", { id: "same" }); b.draw();
    assert.equal(b.rows().length, 1);
    b.on("new-message", { id: "same", type: "event", message: "Twitch says hi" }); b.draw();
    assert.equal(b.rows().length, 2, "Twitch's own line about a message has the message's id");
});

test("old messages fade, and one that waits doesn't take newer ones along", async () => {
    const b = await chat({ cb_fade_s: 5 });
    b.say("one"); b.draw(); b.clock.tick(3000);
    b.say("two"); b.draw(); b.clock.tick(2000);
    assert.ok(b.el.querySelectorAll(".spore-cb-row")[0].classList.contains("is-out"));
    b.clock.tick(500);
    assert.deepEqual(b.rows(), ["Mossling: two"]);
    b.clock.tick(5000);
    assert.deepEqual(b.rows(), []);
});

test("badges: Twitch's pictures once known, the plain ones before that and on other platforms", async () => {
    const b = await chat();
    assert.equal(b.asked("chat_badges_request").length, 1);
    b.say("a", { badges: "moderator/1,subscriber/14,odd/1" }); b.draw();
    assert.equal(b.el.querySelectorAll("span.spore-cb-badge").length, 2);
    b.say("b"); assert.equal(b.asked("chat_badges_request").length, 1, "not with every message");
    b.clock.tick(61000); b.say("c"); assert.equal(b.asked("chat_badges_request").length, 2);
    const url = (n) => "https://static-cdn.jtvnw.net/badges/v1/" + n + "/2";
    b.on("chat_badges", { badges: { subscriber: { 0: url("s0"), 12: url("s12"), 24: url("s24") }, moderator: { 1: url("mod") }, odd: { 1: "https://evil.test/x" } } });
    b.on("clear-chat");
    b.say("d", { badges: "moderator/1,subscriber/14,odd/1,__proto__/1" }); b.say("e", { platform: "kick", badges: "subscriber/14" });
    b.draw();
    const rows = b.el.querySelectorAll(".spore-cb-row");
    assert.deepEqual(rows[0].querySelectorAll("img.spore-cb-badge").map((i) => i.src), [url("mod"), url("s12")]);
    assert.equal(rows[1].querySelectorAll("img").length, 0);
    assert.equal(rows[1].querySelectorAll(".spore-cb-badge.is-subscriber").length, 1);
});

test("names stay readable on what is behind them", async () => {
    const color = async (attrs, style, name) => {
        const b = await chat(attrs, { style });
        b.say("a", { color: name }); b.draw();
        return b.el.querySelector(".spore-cb-name").style.color;
    };
    const dark = await color({}, {}, "#0000ff");
    assert.match(dark, /^rgb\(/);
    assert.ok(Number(/\((\d+)/.exec(dark)[1]) > 60, "lighter on a dark picture: " + dark);
    assert.equal(await color({}, {}, "#ffff00"), "#ffff00");
    assert.match(await color({ cb_msg_bg: "#ffffff" }, {}, "#ffff00"), /^rgb\(/);
    assert.equal(await color({ cb_msg_bg: "#ffffff" }, {}, "#0000ff"), "#0000ff");
    assert.equal(await color({ cb_readable: "false" }, {}, "#0000ff"), "#0000ff");
    assert.equal(await color({ cb_name_color: "#123456" }, {}, "#ffff00"), "#123456");
});

test("profile pictures: asked for once per viewer, put in later rows right away", async () => {
    const b = await chat({ cb_avatars: "true" });
    b.say("a", { user_login: "mossling" }); b.say("b", { user_login: "mossling" }); b.say("c", { username: "Tube", platform: "youtube", avatar: "https://yt3.ggpht.com/x" });
    b.draw(); b.clock.tick(300);
    assert.deepEqual(b.asked("viewer_pictures_request"), [{ platform: "twitch", names: ["mossling"] }]);
    b.on("viewer_pictures", { platform: "twitch", pictures: { mossling: "https://static-cdn.jtvnw.net/p.png" } });
    b.say("d", { user_login: "mossling" }); b.draw(); b.clock.tick(300);
    assert.equal(b.asked("viewer_pictures_request").length, 1);
    assert.equal(b.box.faces.get("twitch:mossling").url, "https://static-cdn.jtvnw.net/p.png");
});

test("actions: a line from a rule, and clear", async () => {
    const b = await chat({ cb_twitch: "false", cb_notices: "false" });
    b.made.action("chat_line", { text: "Mossling followed" });
    b.made.action("chat_line", { text: " " });
    b.on("chat_add_message", { username: "Host", message_text: "!hello", is_moderator: true });
    b.draw();
    assert.deepEqual(b.rows(), ["Mossling followed", "Host: !hello"]);
    assert.equal(b.el.querySelectorAll(".spore-cb-badge.is-moderator").length, 1);
    b.made.action("chat_clear");
    assert.deepEqual(b.rows(), []);
});

test("Preview starts with sample messages and asks for nobody's picture", async () => {
    const b = await chat({ cb_avatars: "true" }, { preview: true });
    b.draw();
    assert.ok(b.rows().length >= 4);
    b.say("a"); b.clock.tick(500);
    assert.equal(b.asked("viewer_pictures_request").length, 0);
});

test("two hours at 50 messages a second: nothing keeps growing", async () => {
    const b = await chat({ cb_max: 30, cb_fade_s: 20, cb_avatars: "true" });
    const step = 50 * 60;
    let most = 0;
    for (let minute = 0; minute < 120; minute++) {
        for (let i = 0; i < step; i++) {
            const n = minute * step + i;
            b.say("hello " + n, { username: "viewer" + (n % 4000), user_login: "viewer" + (n % 4000), userid: String(n % 4000), badges: "subscriber/3", color: "#0000ff" });
            if (i % 50 === 49) { b.clock.tick(1000); most = Math.max(most, b.el.querySelectorAll(".spore-cb-row").length); }
        }
        b.on("viewer_pictures", { platform: "twitch", pictures: Object.fromEntries(Array.from({ length: 100 }, (_, k) => ["viewer" + k, "https://static-cdn.jtvnw.net/p" + k])) });
    }
    assert.ok(most <= 60, "rows on the page: " + most);
    assert.ok(b.box.rows.length <= 30 && b.box.queue.length <= 30);
    assert.ok(b.box.order.length <= 1000 && Object.keys(b.box.seen).length <= 1000);
    assert.ok(b.box.faces.size <= 500);
    assert.ok(b.asked("viewer_pictures_request").every((r) => r.names.length <= 100));
    b.clock.tick(60000);
    assert.equal(b.el.querySelectorAll(".spore-cb-row").length, 0);
});

/* ----- Keep messages after a refresh ----- */

const stored = (b) => JSON.parse(b.win.localStorage.getItem(KEY));
const answer = (b, more = {}) => { b.on("chat_badges", { badges: {} }); b.on("chat_session", { session: "s1", sessions: ["s1"], removed: [], ...more }); };
async function keeping(memory = null, attrs = {}) {
    const b = await chat(attrs, { memory });
    b.socket.connect(); await settle();
    return b;
}

test("after a refresh everything is back, also lines that rules and connectors added", async () => {
    const b = await keeping();
    answer(b);
    b.say("hello"); b.say("bot", { username: "Nightbot" });
    b.made.action("chat_line", { text: "Mossling followed" }, {});
    b.made.action("chat_line", { text: "Pretend follow" }, { simulated: true });
    b.on("chat_add_message", { username: "Host", message_text: "!hi", is_moderator: true });
    b.draw(); b.clock.tick(1500);
    const again = await keeping(stored(b));
    again.say("new", { id: "later" }); again.draw();
    assert.deepEqual(again.rows(), [], "what happens meanwhile waits");
    answer(again); again.draw();
    assert.deepEqual(again.rows(), ["Mossling: hello", "Mossling followed", "Host: !hi", "Mossling: new"]);
    assert.equal(again.el.querySelectorAll(".is-slide").length, 1, "only the new one comes in with an animation");
});

test("a new session starts empty; a cleared box stays empty", async () => {
    const b = await keeping();
    answer(b); b.say("hello"); b.draw(); b.clock.tick(1500);
    const fresh = await keeping(stored(b));
    answer(fresh, { session: "s2", sessions: ["s2"] }); fresh.draw();
    assert.deepEqual(fresh.rows(), []);
    b.made.action("chat_clear"); b.clock.tick(1500);
    assert.deepEqual(stored(b), { session: "s1", lines: [] });
});

test("what a moderator removed while the page was closed stays away", async () => {
    const b = await keeping();
    answer(b);
    b.say("one"); b.say("two", { userid: "9", username: "Troll" }); b.say("three"); b.draw(); b.clock.tick(1500);
    const again = await keeping(stored(b));
    again.clock.tick(3000);
    answer(again, { removed: [{ event: "remove-messages", data: ["m1"], age_s: 0 }, { event: "message_moderation", data: { platform: "twitch", actions: { timeout: { user_id: "9" } } }, age_s: 0 }] });
    again.draw();
    assert.deepEqual(again.rows(), ["Mossling: three"]);
});

test("old messages keep their time: what would have faded is not shown again", async () => {
    const now = (await chat()).win.Date.now(), line = (text, s) => ({ event: "line", data: { username: "Ann", message: text }, at: now - s * 1000 });
    const b = await keeping({ session: "s1", lines: [line("a", 31), line("b", 20)] }, { cb_fade_s: 30 });
    answer(b); b.draw();
    assert.deepEqual(b.rows(), ["Ann: b"]);
    b.clock.tick(10500);
    assert.deepEqual(b.rows(), []);
});

test("Keep messages after a refresh can be off, and Preview remembers nothing", async () => {
    for (const b of [await chat(), await chat({}, { preview: true })]) {
        b.socket.connect(); await settle();
        b.say("hi"); b.draw(); b.clock.tick(1500);
        assert.ok(b.rows().includes("Mossling: hi"));
        assert.equal(b.asked("chat_session_request").length, 0);
        assert.equal(b.win.localStorage.getItem(KEY), null);
    }
});

test("the editor's picture is still and complete", async () => {
    const b = await chat();
    const host = b.win.document.createElement("div");
    b.win.SporeKit.preview(host, "chat_box", { cb_max: 3, cb_mark: "always" }, { w: 400, h: 300 });
    assert.equal(host.querySelectorAll(".spore-cb-row").length, 3);
    assert.equal(host.querySelectorAll(".is-slide").length, 0);
    b.clock.tick(60000);
    assert.equal(host.querySelectorAll(".spore-cb-row").length, 3);
});
