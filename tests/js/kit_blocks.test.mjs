// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// Kit blocks (assets/default_assets/spore_studio/kit): the shared part, each block on a fake
// overlay with a fake clock, and the runtime that loads them.

import test from "node:test";
import assert from "node:assert/strict";
import { loadScript, makeIo, makeWindow, plain } from "./helpers/env.mjs";
import { setupRuntime } from "./helpers/spore_runtime.mjs";

const DIR = "assets/default_assets/spore_studio/kit/";
const TYPES = ["emote_combo", "stream_schedule", "clip_player", "bingo_card", "chat_avatars", "splits", "chat_box", "slideshow"];

/* One mounted block: attrs are settings by key. */
function block(type, attrs = {}, opts = {}) {
    const win = makeWindow();
    for (const f of ["kit", ...TYPES]) { loadScript(win, DIR + f + ".js", { expose: false }); }
    const el = win.document.createElement("div");
    el.id = "b";
    el.setAttribute("data-spore-kit", type);
    for (const [k, v] of Object.entries(attrs)) { el.setAttribute("data-spore-" + k.replace(/_/g, "-"), String(v)); }
    win.document.body.appendChild(el);
    const socket = makeIo()("http://x"), out = [];
    let made = null;
    win.SporeKit.mount(el, {
        el, socket, preview: false, helix() {}, drives: (t) => (opts.drives || []).includes(t),
        emit: (e, d) => out.push([e, plain(d)]), load: (cb) => cb(null), save() {}
    }, (b) => { made = b; });
    return { win, el, socket, out, made, clock: win.__clock, kit: win.SporeKit, on: (e, d) => socket._recv(e, d) };
}

const asked = (b, name) => b.socket.emitted.filter((e) => e[0] === name).map((e) => e[1]);
const texts = (b, sel) => Array.from(b.el.querySelectorAll(sel)).map((n) => n.textContent);

test("settings: missing or odd attributes fall back, numbers stay in range", () => {
    const { kit } = block("emote_combo");
    const read = (o) => kit.config("bingo_card", (k) => o[k]);
    const d = read({});
    assert.equal(d.bng_numbers, true);
    assert.equal(d.bng_mark, "stamp");
    const c = read({ bng_numbers: "false", bng_mark: "star", bng_gap: "999", bng_radius: "x" });
    assert.deepEqual([c.bng_numbers, c.bng_mark, c.bng_gap, c.bng_radius], [false, "stamp", 60, 10]);
    assert.deepEqual(plain(kit.types()).sort(), TYPES.slice().sort());
});

test("chat messages become text and pictures, counted in characters", () => {
    const { kit } = block("emote_combo");
    const parts = plain(kit.chatParts({ message: "😀 Kappa hi", emotes: "25:2-6" }));
    assert.deepEqual(parts.map((p) => p.text), ["😀 ", "Kappa", " hi"]);
    assert.match(parts[1].url, /\/25\//);
    assert.equal(plain(kit.chatParts({ message: "x", fragments: [{ type: "emote", emote_id: "9", text: "LUL" }] }))[0].text, "LUL");
});

test("chat messages: the other services' emotes are pictures only when switched on and from their own addresses", () => {
    const { kit } = block("emote_combo");
    const raw = {
        message: "Kappa KEKW x y", fragments: [{ type: "emote", emote_id: "25", text: "Kappa" }, { type: "text", text: " KEKW x y" }],
        emote_parts: [{ text: "Kappa", url: "https://static-cdn.jtvnw.net/emoticons/v2/25/default/dark/2.0", service: "twitch" }, { text: " " },
            { text: "KEKW", url: "https://cdn.7tv.app/emote/1/2x.webp", service: "7tv", over: true }, { text: " " },
            { text: "x", url: "https://evil.test/a.png", service: "7tv" }, { text: " " },
            { text: "y", url: "https://cdn.betterttv.net/emote/1/2x", service: "bttv" }]
    };
    assert.deepEqual(plain(kit.messageParts(raw, {})), plain(kit.chatParts(raw)));
    const parts = plain(kit.messageParts(raw, { "7tv": true }));
    assert.deepEqual(parts.map((p) => p.text), ["Kappa", " ", "KEKW", " x y"]);
    assert.match(parts[0].url, /\/3\.0$/);
    assert.equal(parts[2].over, true);
    assert.equal(parts[3].url, undefined);
    for (const bad of ["http://cdn.7tv.app/x", "https://cdn.7tv.app.evil.test/x", "javascript:alert(1)", "https://evil.test/https://cdn.7tv.app/", null]) {
        assert.equal(kit.emoteHost(bad), false, String(bad));
    }
});

test("emote combo and avatars: a 7TV emote is a picture when the block is set to it, else the word it was", () => {
    const url = "https://cdn.7tv.app/emote/1/2x.webp";
    const say = { username: "Mossling", message: "peepoHappy", platform: "twitch", emote_parts: [{ text: "peepoHappy", url, service: "7tv" }] };
    const combo = (attrs) => {
        const b = block("emote_combo", { ec_min: 2, ...attrs });
        b.on("new-message", say);
        b.on("chat_combo", { text: "peepoHappy", recent_ages: [1], viewers: 2, emote: false });
        return b.el.querySelectorAll("img").map((i) => i.src || i.getAttribute("src")).filter(Boolean);
    };
    assert.deepEqual(combo({}), []);
    assert.deepEqual(combo({ ec_7tv: "true" }), [url]);
    const avatar = (attrs) => {
        const b = block("chat_avatars", attrs);
        b.on("new-message", say);
        b.clock.tick(100);
        return b.el.querySelectorAll("img").map((i) => i.src || i.getAttribute("src")).filter((u) => u === url).length;
    };
    assert.equal(avatar({}), 0);
    assert.equal(avatar({ avt_emotes: "true" }), 1);
});

test("every block draws its sample for the editor", () => {
    const b = block("emote_combo");
    for (const type of TYPES) {
        const host = b.win.document.createElement("div");
        b.kit.get(type).sample(host, b.kit.config(type, () => undefined), { w: 600, h: 400 });
        assert.ok(host.children.length, type);
    }
});

test("emote combo: needs enough viewers, grows, goes away, and leaves words out when asked", () => {
    const b = block("emote_combo", { ec_min: 3, ec_window_s: 10, ec_hold_s: 5, ec_words: "false", ec_ignore: "ResidentSleeper" });
    const add = (text, ages, more = {}) => b.on("chat_combo", { text, recent_ages: ages, viewers: ages.length + 1, emote: true, ...more });
    add("LUL", [1]);
    add("LUL", [1, 40]);
    assert.equal(b.el.textContent, "", "old messages don't count");
    add("LUL", [1, 2]);
    assert.match(b.el.textContent, /x3/);
    add("LUL", [1, 2, 3]);
    assert.match(b.el.textContent, /x4/);
    add("gg", [1, 2, 3], { emote: false });
    add("residentsleeper", [1, 2, 3]);
    assert.doesNotMatch(b.el.textContent, /gg|resident/i);
    b.clock.tick(6000);
    assert.equal(b.el.textContent, "");
});

test("bingo: paints the board, marks squares, names winners, hides without a round", () => {
    const b = block("bingo_card");
    const squares = [1, 2, 3, 4].map((n) => ({ n, text: "S" + n, done: n === 2 }));
    assert.equal(asked(b, "bingo_request_state").length, 1);
    b.on("bingo_state", { state: "open", title: "Friday", size: 2, command: "!bingo", players: 3, squares, winners: [] });
    assert.equal(texts(b, ".spore-bng-title")[0], "Friday");
    assert.equal(b.el.querySelectorAll(".spore-bng-sq.is-done").length, 1);
    assert.match(b.el.textContent, /Type !bingo to get your squares/);
    b.on("bingo_update", { state: "over", title: "Friday", size: 2, squares, winners: [{ name: "<Ann>", place: 1 }] });
    assert.match(b.el.textContent, /<Ann>/);
    b.on("bingo_update", { state: "idle", squares: [] });
    assert.ok(b.el.querySelector(".is-off"));
    const ruled = block("bingo_card", {}, { drives: ["bingo_show"] });
    ruled.on("bingo_update", { state: "open", title: "T", size: 2, squares, winners: [] });
    assert.equal(ruled.el.textContent, "", "its rule paints it");
    ruled.made.action("bingo_show", {}, { state: "open", title: "T", size: 2, squares, winners: [] });
    assert.match(ruled.el.textContent, /S4/);
});

const run = (more = {}) => ({
    connected: true, phase: "Running", running: true, index: 1, time_ms: 70000, game: "Celeste", category: "Any%", attempts: 9, best_time: "4:00.00",
    splits: [["A", 60000, 58000, -2000, true], ["B", 120000, null, null, false], ["C", 180000, null, null, false], ["D", 240000, null, null, false]]
        .map(([name, pb_ms, time_ms, delta_ms, gold]) => ({ name, pb_ms, best_ms: 50000, time_ms, delta_ms, gold })), ...more
});

test("splits: counts the time itself, shows lost time early and stops at the end", () => {
    const b = block("splits", { spl_digits: "1", spl_foot: "Best {sum_of_best}, last {last_split}" });
    assert.equal(asked(b, "livesplit_request_state").length, 1);
    assert.ok(b.el.querySelector(".is-off"), "nothing before LiveSplit answers");
    b.on("livesplit_state", run());
    const timer = () => b.el.querySelector(".spore-spl-timer");
    assert.equal(b.el.querySelector(".is-off"), null);
    assert.equal(texts(b, ".spore-spl-title")[0], "Celeste");
    assert.match(b.el.textContent, /Any% \u00b7 Attempt 9/);
    assert.match(b.el.textContent, /Best 3:20\.00, last -2\.0/);
    assert.deepEqual(texts(b, ".spore-spl-time"), ["0:58", "2:00", "3:00", "4:00"]);
    assert.ok(b.el.querySelector(".spore-spl-delta").classList.contains("is-gold"));
    assert.equal(timer().textContent, "1:10.0");
    assert.ok(timer().classList.contains("is-ahead"));
    b.clock.tick(55000);
    assert.equal(timer().textContent, "2:05.0");
    assert.equal(texts(b, ".is-current .spore-spl-delta")[0], "+5.0");
    assert.ok(timer().classList.contains("is-behind"));
    const over = run({ phase: "Ended", running: false, index: 4, time_ms: 239000 });
    over.splits.forEach((s) => { s.time_ms = s.pb_ms - 1000; s.delta_ms = -1000; });
    b.on("livesplit_update", over);
    b.clock.tick(5000);
    assert.equal(timer().textContent, "3:59.0");
    assert.ok(timer().classList.contains("is-gold"), "a new record");
});

test("splits: a long list moves along and keeps the last split", () => {
    const b = block("splits", { spl_rows: 4 });
    const many = (index) => run({ running: false, index, splits: Array.from({ length: 12 }, (_, i) => ({ name: "S" + i, pb_ms: null, best_ms: null, time_ms: null, delta_ms: null, gold: false })) });
    const names = () => texts(b, ".spore-spl-name").join(" ");
    b.on("livesplit_update", many(0));
    assert.equal(names(), "S0 S1 S2 S11");
    b.on("livesplit_update", many(6));
    assert.equal(names(), "S5 S6 S7 S11");
    b.on("livesplit_update", many(11));
    assert.equal(names(), "S8 S9 S10 S11");
    assert.equal(b.el.querySelectorAll(".is-apart").length, 0);
    const bare = block("splits", { spl_rows: 0, spl_timer: "false" });
    bare.on("livesplit_update", many(3));
    assert.equal(bare.el.querySelectorAll(".spore-spl-row, .spore-spl-timer").length, 0);
});

test("splits: hides without LiveSplit, or keeps the last run when asked", () => {
    const gone = { connected: false, phase: "NotRunning", running: false, index: -1, time_ms: 0, splits: [] };
    const b = block("splits");
    b.on("livesplit_update", run());
    b.on("livesplit_update", gone);
    assert.ok(b.el.querySelector(".is-off"));
    const kept = block("splits", { spl_hide: "false" });
    kept.on("livesplit_update", run());
    kept.on("livesplit_update", gone);
    kept.clock.tick(5000);
    assert.equal(kept.el.querySelector(".is-off"), null);
    assert.equal(texts(kept, ".spore-spl-timer")[0], "1:10.00");
    const ruled = block("splits", {}, { drives: ["splits_show"] });
    ruled.on("livesplit_update", run());
    assert.equal(ruled.el.textContent, "", "its rule paints it");
    ruled.made.action("splits_show", {}, run());
    assert.match(ruled.el.textContent, /Celeste/);
});

test("schedule: lists streams still to come, or says there are none", () => {
    const b = block("stream_schedule", { sch_count: 2, sch_empty: "Nothing yet" });
    const at = (h) => new Date(b.win.Date.now() + h * 3600e3).toISOString();
    assert.equal(asked(b, "stream_schedule_request").length, 1);
    const seg = (h, title, more) => ({ start: at(h), end: at(h + 2), title, category: "Chess", cancelled: false, ...more });
    b.on("stream_schedule_update", { ok: true, vacation: null, segments: [seg(-9, "Old"), seg(3, "One"), seg(30, "Two"), seg(50, "Three")] });
    assert.match(b.el.textContent, /One.*Two/);
    assert.doesNotMatch(b.el.textContent, /Old|Three/);
    b.on("stream_schedule_update", { ok: true, vacation: null, segments: [] });
    assert.match(b.el.textContent, /Nothing yet/);
    b.made.action("schedule_refresh");
    assert.equal(asked(b, "stream_schedule_request").length, 2);
});

test("clips: asks for a list, plays each video, starts over, and stops off screen", () => {
    const b = block("clip_player", { cpl_count: 2 });
    const clip = (n, more) => ({ id: "C" + n, title: "Clip " + n, creator: "Mika", category: "", views: 1, duration: 5, url: "u" + n, embed_url: "https://clips/embed?clip=" + n, own: true, ...more });
    const list = () => asked(b, "clip_list_request"), video = () => asked(b, "clip_video_request");
    assert.equal(list()[0].count, 2);
    b.on("clip_list", { request_id: "someone else's", clips: [clip(9)] });
    assert.equal(video().length, 0);
    b.on("clip_list", { request_id: list()[0].request_id, clips: [clip(1), clip(2, { own: false })] });
    assert.equal(video()[0].clip_id, "C1");
    b.on("clip_video", { request_id: video()[0].request_id, url: "https://v/1.mp4" });
    const v = b.el.querySelector("video");
    v.onplaying();
    assert.match(b.el.textContent, /Clip 1/);
    assert.deepEqual(b.out[0], ["clip_started", { title: "Clip 1", creator: "Mika", url: "u1" }]);
    v.onended();
    assert.match(b.el.querySelector("iframe").src, /clip=2&parent=/, "another channel's clip uses Twitch's player");
    b.clock.tick(8000);
    assert.equal(b.out.at(-1)[0], "clips_finished");
    b.clock.tick(1000);
    assert.equal(list().length, 2, "a new round asks again");
    b.made.player.show(false);
    b.on("clip_list", { request_id: list()[1].request_id, clips: [clip(1)] });
    assert.equal(video().length, 1, "nothing plays while the scene is hidden");
    b.made.player.show(true);
    assert.equal(list().length, 3, "back on screen: it asks again");
    assert.equal(b.out.filter((o) => o[0] === "clips_finished").length, 1);
    b.on("clip_list", { request_id: list()[2].request_id, clips: [clip(1)] });
    assert.equal(video().length, 2);
    b.made.action("clips_stop");
    assert.equal(b.made.player.playing, false);
});

test("avatars: one per viewer, commands and bots stay quiet, moderation removes", () => {
    const b = block("chat_avatars", { avt_max: 2, avt_ignore: "MyBot", avt_minutes: 1 });
    const say = (name, message, more = {}) => b.on("new-message", { username: name, message, user_id: name, platform: "twitch", ...more });
    say("Ann", "hello <b>");
    say("Ann", "again");
    say("mybot", "beep");
    assert.match(b.el.textContent, /again/);
    assert.doesNotMatch(b.el.textContent, /hello|beep/);
    say("Bob", "!jump");
    assert.match(b.el.textContent, /Bob/);
    assert.doesNotMatch(b.el.textContent, /!jump/);
    b.clock.tick(1000);
    say("Cy", "hi");
    b.clock.tick(4000);
    assert.match(b.el.textContent, /Cy/);
    assert.doesNotMatch(b.el.textContent, /Ann/, "only two fit: the one quiet longest left");
    b.made.action("avatars_clear", {}, {}, {});
    b.clock.tick(5000);
    assert.doesNotMatch(b.el.textContent, /Cy/);
});

const pics = (b) => Array.from(b.el.querySelectorAll(".spore-avt-pic img")).map((i) => i.getAttribute("src"));
const loaded = (b) => { for (const i of b.win.__images || []) { if (i.onload) { i.onload(); } } };

/* The fake page loads no pictures: remember each img the block makes, so a test can say it is in. */
function withPictures(type, attrs) {
    const b = block(type, attrs), make = b.win.document.createElement.bind(b.win.document);
    b.win.__images = [];
    b.win.document.createElement = (tag) => { const n = make(tag); if (tag === "img") { b.win.__images.push(n); } return n; };
    return b;
}

test("avatars: round profile pictures by default, the initial until one is there", () => {
    const b = withPictures("chat_avatars", {});
    b.on("new-message", { username: "Ann", user_login: "ann", message: "hi", platform: "twitch" });
    b.on("new-message", { username: "\u00c9lo", user_login: "elo_x", message: "hi", platform: "twitch" });
    b.on("new-message", { username: "Kim", message: "hi", platform: "kick" });
    b.on("new-message", { username: "Tube", message: "hi", platform: "youtube", avatar: "https://yt/p" });
    b.on("new-message", { username: "Fake", message: "hi", platform: "twitch", simulated: true });
    assert.equal(b.el.querySelectorAll(".spore-avt-pic").length, 5);
    assert.deepEqual(texts(b, ".spore-avt-pic"), ["A", "\u00c9", "K", "T", "F"]);
    b.clock.tick(300);
    assert.deepEqual(plain(asked(b, "viewer_pictures_request")),
        [{ platform: "twitch", names: ["ann", "elo_x"] }, { platform: "kick", names: ["kim"] }], "asked together, once");
    b.on("viewer_pictures", { platform: "twitch", pictures: { elo_x: "https://tw/elo", ann: "javascript:alert(1)" } });
    loaded(b);
    assert.deepEqual(pics(b).sort(), ["https://tw/elo", "https://yt/p"]);

    b.on("new-message", { username: "Ann", user_login: "ann", message: "again", platform: "twitch" });
    b.clock.tick(300);
    assert.equal(asked(b, "viewer_pictures_request").length, 2, "not asked again right away");
    b.made.action("avatars_clear", {}, {}, {});
    b.on("new-message", { username: "\u00c9lo", user_login: "elo_x", message: "back", platform: "twitch" });
    loaded(b);
    assert.ok(pics(b).includes("https://tw/elo"), "known pictures come back at once");
});

test("avatars: supporters and raiders use the alert's picture, tips are never looked up", () => {
    const b = withPictures("chat_avatars", { avt_raid_max: 3 });
    b.on("instant_alert", { alert_type: "donation", username: "John", platform: "streamlabs", alert_id: "t" });
    b.on("instant_alert", { alert_type: "sub", username: "Sue", platform: "twitch", alert_id: "s", images: { avatar: "https://tw/sue" } });
    b.on("instant_alert", { alert_type: "raid", username: "Rae", platform: "twitch", alert_id: "r", raider_count: 50 });
    b.clock.tick(300);
    assert.deepEqual(plain(asked(b, "viewer_pictures_request")), [{ platform: "twitch", names: ["rae"] }]);
    b.on("alert_images", { alert_id: "r", images: { avatar: "https://tw/rae" } });
    loaded(b);
    assert.deepEqual(pics(b).sort(), ["https://tw/rae", "https://tw/rae", "https://tw/rae", "https://tw/sue"]);
});

test("avatars: mushrooms are still there, and nobody's picture is asked for", () => {
    const b = block("chat_avatars", { avt_style: "mushroom" });
    b.on("new-message", { username: "Ann", message: "hi", platform: "twitch" });
    b.on("instant_alert", { alert_type: "raid", username: "Rae", raider_count: 2 });
    b.clock.tick(300);
    assert.equal(b.el.querySelectorAll(".spore-avt-body svg").length, 3);
    assert.equal(b.el.querySelectorAll(".spore-avt-pic").length, 0);
    assert.equal(asked(b, "viewer_pictures_request").length, 0);
});

test("avatars: deleting a message takes its bubble away, also after a command", () => {
    const b = block("chat_avatars");
    b.on("new-message", { username: "Ann", message: "bad words", id: "m1", userid: "1" });
    b.on("new-message", { username: "Ann", message: "!jump", id: "m2", userid: "1" });
    b.on("message_moderation", { actions: { delete: { message_id: "m1" } } });
    assert.doesNotMatch(b.el.textContent, /bad words/);
});

test("avatars: a ban on one platform leaves the other platform's viewer alone", () => {
    const b = block("chat_avatars"), ban = (platform, user_name) =>
        b.on("message_moderation", { platform, actions: { ban: { user_id: "7", user_name } } });
    b.on("new-message", { username: "Ann", message: "hi", id: "m1", userid: "7", platform: "twitch" });
    b.on("new-message", { username: "Bob", message: "hi", id: "m2", userid: "7", platform: "kick" });
    ban("kick", "Bob");
    assert.equal(b.made.garden.list.map((a) => a.id + a.platform).join(), "7twitch");
    ban("twitch", "Ann");
    assert.equal(b.made.garden.list.length, 0);
});

test("clip player: a wrong link goes back to the usual clips", () => {
    const b = block("clip_player"), list = () => asked(b, "clip_list_request");
    const c = { id: "C1", title: "One", duration: 5, embed_url: "https://c/e?clip=1", own: false };
    b.on("clip_list", { request_id: list()[0].request_id, clips: [c] });
    b.made.action("clips_play_one", { text: "nonsense" });
    b.on("clip_list", { request_id: list()[1].request_id, clips: [] });
    assert.equal(list().length, 2, "the list it had goes on");
    assert.equal(b.made.player.playing, true);
    assert.equal(b.made.player.single, false);
});

test("clip player: playing one clip goes back to where the usual clips were, also when a rule started them (KITCUP-24)", () => {
    const clip = (id) => ({ id, title: id, duration: 5, embed_url: "https://c/e?clip=" + id, own: false });
    for (const auto of ["true", "false"]) {
        const b = block("clip_player", { cpl_autoplay: auto }), list = () => asked(b, "clip_list_request"), started = () => b.out.filter((e) => e[0] === "clip_started").map((e) => e[1].title);
        if (auto === "false") { b.made.action("clips_play"); }
        b.on("clip_list", { request_id: list()[0].request_id, clips: ["A", "B", "C"].map(clip) });
        b.clock.tick(8000);
        assert.deepEqual(started(), ["A", "B"]);
        b.made.action("clips_play_one", { text: "X" });
        b.on("clip_list", { request_id: list()[1].request_id, clips: [clip("X")] });
        b.clock.tick(16000);
        assert.deepEqual(started(), ["A", "B", "X", "B", "C"], "start by itself: " + auto);
        b.made.action("clips_stop");
        assert.equal(b.made.player.playing, false);
    }
    const b = block("clip_player", { cpl_autoplay: "false" }), list = () => asked(b, "clip_list_request");
    b.made.action("clips_play");
    b.on("clip_list", { request_id: list()[0].request_id, clips: [clip("A")] });
    b.made.action("clips_stop");
    b.made.action("clips_play_one", { text: "X" });
    b.on("clip_list", { request_id: list()[1].request_id, clips: [clip("X")] });
    b.clock.tick(20000);
    assert.equal(b.made.player.playing, false, "stopped before: nothing to go back to");
});

test("clip player: keeps looking until something has played, also without Start over (KITCUP-6)", () => {
    const b = block("clip_player", { cpl_loop: "false" }), list = () => asked(b, "clip_list_request");
    b.on("clip_list", { request_id: list()[0].request_id, clips: [] });
    b.clock.tick(61000);
    assert.equal(list().length, 2, "asks again");
    b.on("clip_list", { request_id: list()[1].request_id, clips: [{ id: "A", title: "A", duration: 5, own: false }] });
    b.clock.tick(61000);
    assert.equal(list().length, 3, "a clip that can't play isn't something that played");
    b.on("clip_list", { request_id: list()[2].request_id, clips: [{ id: "A", title: "A", duration: 5, embed_url: "https://c/e?clip=A", own: false }] });
    b.clock.tick(200000);
    assert.equal(list().length, 3, "played once: done");
});

/* ----- sizes: the fake page has no layout, so these give their boxes a size ----- */

const size = (node, props) => { for (const [k, get] of Object.entries(props)) { Object.defineProperty(node, k, { configurable: true, get }); } };

test("avatars: a bubble or name near the edge moves in, its arrow stays over the avatar (KITCUP-9)", () => {
    const b = block("chat_avatars"), g = b.made.garden;
    g.width = () => 800;
    b.on("new-message", { username: "Ann", message: "a long message", platform: "twitch" });
    const a = g.list[0];
    size(a.bubble, { offsetWidth: () => 200 });
    size(a.label, { offsetWidth: () => 120 });
    const at = (x) => { a.x = x; g.measure(a); g.place(a); return ["--avt-in", "--avt-arrow"].map((p) => parseFloat(a.bubble.style.getPropertyValue(p)) || 0); };
    assert.deepEqual(at(400), [0, 0]);
    assert.deepEqual(at(40), [60, 60]);
    assert.equal(parseFloat(a.label.style.getPropertyValue("--avt-in")), 20);
    assert.deepEqual(at(790), [-90, -84], "the arrow stays on the bubble");
    size(a.bubble, { offsetWidth: () => 900 });
    assert.equal(at(400)[0], 50, "wider than the block: its start shows");
});

test("avatars: a busy chat is measured once a frame, not once a message", () => {
    const b = block("chat_avatars"), g = b.made.garden;
    b.on("new-message", { username: "Ann", message: "hi", platform: "twitch" });
    const a = g.list[0];
    let reads = 0;
    size(a.label, { offsetWidth: () => { reads++; return 120; } });
    for (let i = 0; i < 20; i++) { b.on("new-message", { username: "Ann", message: "hi " + i, platform: "twitch" }); }
    assert.equal(reads, 0);
    g.tick(16);
    g.tick(32);
    assert.equal(reads, 1);
});

test("splits: fewer rows than asked for when they don't fit, so the current split shows (KITCUP-13)", () => {
    const b = block("splits", { spl_rows: 14 });
    const splits = Array.from({ length: 20 }, (_, i) => ({ name: "S" + i, pb_ms: i * 1000 }));
    const proto = Object.getPrototypeOf(b.el);
    size(proto, {
        clientHeight() { return this.classList.contains("spore-spl-rows") ? 180 : 300; },
        scrollHeight() { return this.children.length * 20; },
    });
    b.on("livesplit_state", { connected: true, phase: "Running", running: false, index: 12, splits });
    const names = texts(b, ".spore-spl-name");
    assert.equal(names.length, 9);
    assert.ok(names.includes("S12") && names.includes("S19"), names.join());
    assert.equal(b.el.querySelectorAll(".is-current").length, 1);
});

test("splits: LiveSplit closing during a run leaves the list where it was (KITCUP-14)", () => {
    const splits = Array.from({ length: 20 }, (_, i) => ({ name: "S" + i, pb_ms: i * 1000 }));
    const gone = { connected: false, phase: "NotRunning", last_phase: "Running", running: false, index: 12, splits };
    for (const before of [true, false]) {
        const b = block("splits", { spl_hide: "false" });
        if (before) { b.on("livesplit_state", { connected: true, phase: "Running", running: true, index: 12, splits }); }
        b.on(before ? "livesplit_update" : "livesplit_state", gone);
        assert.equal(b.el.querySelector(".is-current .spore-spl-name").textContent, "S12", "loaded before: " + before);
    }
});

test("bingo: a text too long for its square shrinks until it fits (KITCUP-15)", () => {
    const b = block("bingo_card");
    const proto = Object.getPrototypeOf(b.el);
    size(proto, {
        clientHeight() { return 100; },
        offsetHeight() { const s = parseFloat(this.style.getPropertyValue("--bng-fit")) || 0.85; return this.textContent.length * 3 * s * s; },
    });
    b.on("bingo_state", { state: "open", size: 2, winners: [], squares: ["Raid!", "x".repeat(60), "y".repeat(400), "z"].map((text, i) => ({ n: i + 1, text })) });
    const fit = b.el.querySelectorAll(".spore-bng-sq").map((sq) => parseFloat(sq.lastChild.style.getPropertyValue("--bng-fit")) || 0);
    assert.equal(fit[0], 0);
    assert.ok(fit[1] < 0.85 && fit[1] > 0.6, String(fit[1]));
    assert.equal(fit[2], 0.4, "no smaller than this");
});

test("bingo: an overlay that loads after the round shows its last board when asked to (KITCUP-16)", () => {
    const idle = { state: "idle", size: 0, squares: [], winners: [], last_board: { title: "Bingo", size: 1, squares: [{ n: 1, text: "S1", done: true }], winners: [{ name: "Ann" }] } };
    const b = block("bingo_card", { bng_hide: "false" });
    b.on("bingo_state", idle);
    assert.match(b.el.textContent, /S1/);
    assert.match(b.el.textContent, /BINGO! Ann/);
    assert.ok(!b.el.classList.contains("spore-kit-away"));
    const hidden = block("bingo_card");
    hidden.on("bingo_state", idle);
    assert.ok(hidden.el.classList.contains("spore-kit-away"));
});

test("emote combo: an equally big combo doesn't push out the one on screen (KITCUP-17)", () => {
    const b = block("emote_combo", { ec_min: 2 }), combo = (text, n) => b.on("chat_combo", { text, recent_ages: Array.from({ length: n - 1 }, () => 1), emote: true });
    combo("KEKW", 3);
    combo("LUL", 3);
    assert.match(b.el.textContent, /KEKW/);
    combo("LUL", 4);
    assert.match(b.el.textContent, /LUL/);
});

test("schedule: the action asks Twitch again, the timer doesn't (KITCUP-10)", () => {
    const b = block("stream_schedule"), ask = () => asked(b, "stream_schedule_request").map((d) => plain(d));
    b.made.action("schedule_refresh");
    b.clock.tick(600000);
    assert.deepEqual(ask(), [{}, { fresh: true }, {}]);
});

const soon = (b, h, more) => { const at = b.win.Date.now() + h * 3600000; return Object.assign({ start: new Date(at).toISOString(), end: new Date(at + 3600000).toISOString(), title: "T" + h }, more); };

test("schedule: Only the next stream never shows a cancelled one (KITCUP-11)", () => {
    const b = block("stream_schedule", { sch_layout: "next", sch_cancelled: "true" });
    b.on("stream_schedule_update", { ok: true, segments: [soon(b, 2, { cancelled: true }), soon(b, 50)] });
    assert.deepEqual(texts(b, ".spore-sch-what"), ["T50"]);
});

test("schedule: streams that don't fit are left out of the list, never cut in half (KITCUP-12)", () => {
    const b = block("stream_schedule");
    const proto = Object.getPrototypeOf(b.el);
    size(proto, { clientHeight: () => 300, offsetHeight: () => 70, offsetTop() { return 40 + 80 * Array.from(this.parentNode.children).indexOf(this); } });
    b.on("stream_schedule_update", { ok: true, segments: [1, 30, 60, 90, 120].map((h) => soon(b, h)) });
    assert.deepEqual(Array.from(b.el.querySelectorAll(".spore-sch-row")).map((r) => r.classList.contains("is-cut")), [false, false, false, true, true]);
});

test("schedule: the words around the times are in the page's language (KITCUP-GAP-3)", () => {
    const words = block("stream_schedule").kit.get("stream_schedule").words;
    const en = words("en-US"), de = words("de-DE"), ja = words("ja-JP"), min = 60000;
    assert.deepEqual([en.today, en.tomorrow, en.now, en.until(125 * min), en.until(5 * min), en.until(49 * 60 * min)],
        ["Today", "Tomorrow", "now", "in 2 h 5 min", "in 5 min", "in 2 days"]);
    assert.deepEqual([de.today, de.tomorrow, de.now], ["Heute", "Morgen", "jetzt"]);
    assert.equal(de.until(125 * min).replace(/\s/g, " "), "in 2 Std. 5 Min.");
    assert.equal(de.until(120 * min).replace(/\s/g, " "), "in 2 Std.");
    assert.equal(de.until(49 * 60 * min), "in 2 Tagen");
    assert.match(ja.until(125 * min), /^2\s?時間後$/, "where the unit isn't last: hours alone");
});

test("blocks with nothing to show take their background away too", () => {
    for (const type of ["bingo_card", "splits", "stream_schedule"]) {
        const b = block(type, type === "stream_schedule" ? { sch_empty: "" } : {});
        if (type === "splits") { b.on("livesplit_state", { connected: false, splits: [] }); }
        assert.ok(b.el.classList.contains("spore-kit-away"), type);
    }
    const b = block("bingo_card", { bng_hide: "false" });
    b.on("bingo_state", { state: "open", size: 1, squares: [{ n: 1, text: "S1" }], winners: [] });
    assert.ok(!b.el.classList.contains("spore-kit-away"));
    b.on("bingo_update", { state: "idle", size: 0, squares: [], winners: [] });
    assert.match(b.el.textContent, /S1/, "Hide when no round is on is off: the last board stays");
    assert.ok(!b.el.classList.contains("spore-kit-away"));
});

test("emote combo: any word can be a combo", () => {
    const b = block("emote_combo", { ec_min: 2, ec_words: true });
    b.on("chat_combo", { text: "constructor", recent_ages: [1, 2], emote: false });
    assert.match(b.el.textContent, /constructor/);
});

test("the runtime loads the kit once and hands it every block and rule", () => {
    const s = setupRuntime({ html: '<div id="a" data-spore-type="bingo_card" data-spore-kit="bingo_card"></div><div id="c" data-spore-type="chat_avatars" data-spore-kit="chat_avatars"></div>' });
    const mounted = [], acted = [];
    s.I.sporeKitBlock(s.doc.getElementById("a"));
    s.I.sporeKitBlock(s.doc.getElementById("c"));
    const tags = Array.from(s.doc.querySelectorAll("script")).filter((t) => /kit\/kit\.js/.test(t.src));
    assert.equal(tags.length, 1);
    s.win.SporeKit = { mount(el, ctx, done) { mounted.push([el.id, typeof ctx.drives, !!ctx.socket]); if (done) { done({ action: (t, i) => acted.push([el.id, t, i.text]) }); } } };
    tags[0].onload();
    assert.deepEqual(mounted, [["a", "function", true], ["c", "function", true]]);
    s.I.sporeKitAction({}, s.doc.getElementById("c"), { text: "x" }, {}, {}, { target: "avatars_jump" });
    assert.deepEqual(acted, [["c", "avatars_jump", "x"]]);
});

test("tug of war: the knot follows the lead and ends at the win", () => {
    const s = setupRuntime({ html: '<div id="g"><span class="spore-mg-sub"></span><div class="spore-bars"></div><span class="spore-mg-foot"></span></div>' });
    assert.equal(s.I.sporeTugShift(5, 5, 100), 0);
    assert.equal(s.I.sporeTugShift(0, 100, 100), 1);
    assert.equal(s.I.sporeTugShift(900, 0, 100), -1);
    assert.equal(s.I.sporeTugShift(0, 25, 100), 0.5, "small leads show");
    assert.equal(s.I.sporeTugShift(0, 0, 0), 0);
    const el = s.doc.getElementById("g"), bars = (a, b) => [{ name: "Red", value: a, color: "#f00" }, { name: "Blue", value: b, color: "#00f" }];
    s.I.sporeTugPaint(el, { phase: "racing" }, { win_lead: 100, command: "!pull" }, bars(0, 0));
    const rope = el.querySelector(".spore-tug");
    assert.equal(rope.querySelector("em").style.left, "50%");
    s.I.sporeTugPaint(el, { phase: "results", winners: ["Blue"], message: "Blue wins" }, { win_lead: 100 }, bars(0, 100));
    assert.equal(el.querySelector(".spore-tug"), rope, "the rope is kept, so it slides");
    assert.equal(rope.querySelector("em").style.left, "94%");
    assert.match(el.querySelector(".is-winner").textContent, /Blue/);
});
