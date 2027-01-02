// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio block catalog (assets/default_assets/spore_studio/block_catalog.js): the Add
// panel's descriptions, SVG thumbnails and search ranking. Loaded alone in a small window; the
// entries are built the way editor.js's blockCatalog() builds them (labels and groups copied
// from BLOCK_LABELS / BLOCK_PALETTE).

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, plain, xfail } from "./helpers/env.mjs";

const SRC = "assets/default_assets/spore_studio/block_catalog.js";

function load() {
    const win = makeWindow();
    loadScript(win, SRC, { expose: false });
    return win.SporeBlockCatalog;
}

const C = load();

const LABELS = {
    audio: "Audio", clock: "Clock", confetti: "Confetti", emote_rain: "Emote rain", train_meter: "Train meter",
    leaderboard: "Leaderboard", subathon_timer: "Subathon timer", shoutout_card: "Shoutout card",
    instant_replay: "Instant replay", qa_card: "Q&A card", song_queue: "Song requests", trivia: "Trivia",
    marble_race: "Marble race", bar_race: "Bits race", plinko: "Plinko", live_chart: "Live chart",
    viewer_queue: "Viewer queue", ad_countdown: "Ad countdown", cam_frame: "Cam frame", credits: "Credits roll",
    counter: "Counter", data_display: "Data display", container: "Container", divider: "Divider",
    gradient: "Gradient", image: "Image", marquee: "Marquee", progress_bar: "Progress bar", shape: "Shape",
    embed: "Embed", list: "List", now_playing: "Now playing", game_panel: "Game panel", qr: "QR code",
    stat_card: "Stat card", poll: "Poll", prediction: "Prediction", text: "Text", timer: "Timer", video: "Video",
    wheel: "Wheel", archipelago_feed: "Archipelago console", hype_cup: "Hype Cup",
    emote_combo: "Emote combo", stream_schedule: "Stream schedule", clip_player: "Clip player", bingo_card: "Stream bingo", chat_avatars: "Chat avatars", slideshow: "Slideshow", chat_box: "Chat box", splits: "Splits",
};

const PALETTE = [
    { group: "Text & numbers", types: ["text", "counter", "data_display", "stat_card", "marquee", "clock", "timer", "subathon_timer", "stream_schedule"] },
    { group: "Alerts & effects", types: ["confetti", "emote_rain", "shoutout_card", "instant_replay", "ad_countdown", "hype_cup"] },
    { group: "Goals & meters", types: ["progress_bar", "train_meter", "leaderboard", "live_chart"] },
    { group: "Media", types: ["image", "slideshow", "video", "audio", "embed", "qr", "now_playing", "clip_player", "game_panel", "splits"] },
    { group: "Chat games", types: ["poll", "prediction", "wheel", "trivia", "marble_race", "plinko", "bar_race", "bingo_card"] },
    { group: "Chat & community", types: ["list", "chat_box", "emote_combo", "chat_avatars", "viewer_queue", "qa_card", "song_queue", "credits", "archipelago_feed"] },
    { group: "Layout", types: ["container", "shape", "divider", "gradient", "cam_frame"] },
];

const ENTRIES = [];
for (const grp of PALETTE) {
    for (const type of grp.types) {
        const info = C.info(type) || {};
        ENTRIES.push({ type, name: LABELS[type], description: info.description || "", tip: info.tip || "", group: grp.group, synonyms: (info.synonyms || []).slice() });
    }
}

const types = (q) => plain(C.search(ENTRIES, q).map((e) => e.type));

/* ------------------------------------------------------------------ info */

test("loading publishes the API on window", () => {
    assert.deepEqual(Object.keys(C).sort(), ["info", "score", "search", "thumb", "types"]);
});

test("types() lists every Add panel block exactly once", () => {
    const listed = plain(C.types());
    assert.equal(new Set(listed).size, listed.length);
    assert.deepEqual(listed.slice().sort(), PALETTE.flatMap((g) => g.types).sort());
});

test("info(): a description, a longer tip and lowercase synonyms for every type", () => {
    for (const type of C.types()) {
        const info = C.info(type);
        assert.equal(typeof info.description, "string", type);
        assert.ok(info.description.length > 5 && info.description.length <= 60, `${type}: short card line`);
        assert.ok(info.tip.length > info.description.length, `${type}: the tip says more than the card`);
        assert.ok(Array.isArray(info.synonyms) && info.synonyms.length > 0, type);
        for (const syn of info.synonyms) { assert.equal(syn, syn.toLowerCase(), `${type}: ${syn}`); }
    }
    assert.equal(C.info("progress_bar").description, "Fills up toward a sub, bit or follow goal.");
    assert.ok(C.info("poll").synonyms.includes("vote"));
});

test("info(): unknown types and inherited object keys give null", () => {
    for (const type of ["", "nope", "Text", undefined, null, "toString", "constructor", "__proto__", "hasOwnProperty"]) {
        assert.equal(C.info(type), null, String(type));
    }
});

/* ------------------------------------------------------------------ thumbnails */

test("thumb(): every type has a 120x60 SVG with only finite numbers in it", () => {
    for (const type of C.types()) {
        const svg = C.thumb(type);
        assert.ok(svg.startsWith('<svg class="ss-bthumb" viewBox="0 0 120 60" width="120" height="60" aria-hidden="true" focusable="false">'), type);
        assert.ok(svg.endsWith("</svg>"), type);
        assert.equal(svg.split("<svg").length, 2, `${type}: one svg element`);
        assert.ok(svg.length > 150, `${type}: draws something`);
        assert.doesNotMatch(svg, /undefined|NaN|Infinity|null/, type);
    }
});

test("thumb(): unknown types draw nothing", () => {
    assert.equal(C.thumb("nope"), "");
    assert.equal(C.thumb(""), "");
    assert.equal(C.thumb(undefined), "");
});

xfail(test, "thumb(): inherited object keys draw nothing",
    "BUG: block_catalog.js thumb() looks up THUMBS[type] without hasOwnProperty, so 'toString' / 'constructor' render '[object ...]' in an <svg>",
    () => {
        assert.equal(C.thumb("toString"), "");
        assert.equal(C.thumb("constructor"), "");
    });

test("thumb(): the image and gradient thumbnails use a fresh id each time, so two cards never share one", () => {
    for (const [type, re] of [["image", /ss-bt-clip-\d+/g], ["gradient", /ss-bt-grad-\d+/g]]) {
        const a = C.thumb(type).match(re);
        const b = C.thumb(type).match(re);
        assert.equal(a.length, 2, `${type}: defined once and used once`);
        assert.equal(a[0], a[1]);
        assert.equal(b[0], b[1]);
        assert.notEqual(a[0], b[0], type);
    }
});

test("thumb(): theme colours come from bt-* classes; drawn details match the block", () => {
    assert.match(C.thumb("text"), /class="bt-fg"/);
    assert.match(C.thumb("text"), /<tspan class="bt-acc">Aa<\/tspan> Text/);
    assert.match(C.thumb("counter"), /42<tspan class="bt-acc">\/75<\/tspan>/);
    // The wheel has six coloured wedges.
    assert.equal((C.thumb("wheel").match(/<path d="M60 32 L/g) || []).length, 6);
    // The QR code has its three 7x7 finder squares: each ring has 24 cells and a 3x3 core.
    const qrCells = (C.thumb("qr").match(/fill="#111827"/g) || []).length;
    assert.ok(qrCells > 3 * (24 + 9), `qr cells: ${qrCells}`);
    // Text in the embed thumbnail is escaped markup, not a real tag.
    assert.match(C.thumb("embed"), /&lt;\/&gt;/);
    // The poll's bars: three tracks and three fills.
    assert.equal((C.thumb("poll").match(/<rect /g) || []).length, 6);
});

/* ------------------------------------------------------------------ score */

test("score(): empty queries and missing entries are 0", () => {
    const e = ENTRIES.find((x) => x.type === "poll");
    assert.equal(C.score(e, ""), 0);
    assert.equal(C.score(e, "   "), 0);
    assert.equal(C.score(e, null), 0);
    assert.equal(C.score(null, "poll"), 0);
    assert.equal(C.score(undefined, "poll"), 0);
});

test("score(): the name ranks above synonyms, synonyms above the group and description", () => {
    const entry = { type: "x_block", name: "Fancy meter", synonyms: ["goal bar", "target"], group: "Goals", description: "Shows progress.", tip: "Grows towards something" };
    assert.equal(C.score(entry, "fancy meter"), 100 + 85 + 150, "each word of the name, plus the whole-name bonus");
    assert.equal(C.score(entry, "fancy"), 100, "start of the name");
    assert.equal(C.score(entry, "meter"), 85, "start of a later word of the name");
    assert.equal(C.score(entry, "ncy"), 55, "inside the name (3+ letters)");
    assert.equal(C.score(entry, "target"), 100, "a whole synonym");
    assert.equal(C.score(entry, "goa"), 60, "the start of a synonym");
    assert.equal(C.score(entry, "bar"), 50, "a later word of a synonym");
    assert.equal(C.score(entry, "x_block"), 0, "a one-letter word only ever matches names");
    const typed = { type: "gauge_block", name: "Meter" };
    assert.equal(C.score({ type: "gauge", name: "Meter" }, "gauge"), 110, "the whole type id");
    assert.equal(C.score(typed, "gauge"), 40, "part of the type id (3+ letters)");
    assert.equal(C.score(typed, "gauge_block"), 40 + 40 + 150, "the type id with _ read as a space, plus the whole-id bonus");
    assert.equal(C.score(entry, "goals"), Math.round(60 * 0.95), "a plural counts as its singular (\"goal\" starts a synonym), a little lower");
    assert.equal(C.score(entry, "progress"), 14, "a word of the description");
    assert.equal(C.score(entry, "grows"), 8, "the tip counts for 4+ letter words");
    assert.equal(C.score(entry, "gro"), 0, "but not for short ones");
    assert.equal(C.score(entry, "unrelated"), 0);
});

test("score(): every word of the query has to match", () => {
    const bar = ENTRIES.find((x) => x.type === "progress_bar");
    assert.ok(C.score(bar, "sub goal") > 0);
    assert.equal(C.score(bar, "sub zebra"), 0);
});

test("score(): a phrase that is a whole synonym gets a bonus over the same words apart", () => {
    const bar = ENTRIES.find((x) => x.type === "progress_bar");
    const words = C.score(bar, "sub") + C.score(bar, "goal");
    assert.equal(C.score(bar, "sub goal"), words + 120);
    assert.equal(C.score(bar, "goal sub"), words, "the words in another order are not the synonym");
});

test("score(): case, extra spaces, dashes and underscores don't matter", () => {
    const poll = ENTRIES.find((x) => x.type === "poll");
    assert.equal(C.score(poll, "  POLL  "), C.score(poll, "poll"));
    const bar = ENTRIES.find((x) => x.type === "progress_bar");
    assert.equal(C.score(bar, "progress-bar"), C.score(bar, "progress bar"));
    assert.equal(C.score(bar, "progress_bar"), C.score(bar, "progress   bar"));
});

test("score(): one letter only finds names and tiny synonyms, not every description", () => {
    assert.deepEqual(types("a").sort(), ["ad_countdown", "archipelago_feed", "audio", "chat_avatars"]);
    assert.ok(!types("e").includes("text"), "'e' is inside 'Text' but doesn't start it");
});

test("score(): short tokens must cover a fair part of a synonym word", () => {
    // "gif" is a whole synonym of Image, but only the start of "gifters".
    assert.deepEqual(types("gif"), ["image"]);
    // Synonyms never match inside a word: "ticker" is not "sticker".
    assert.deepEqual(types("ticker"), ["marquee"]);
    // "sub" is half of "subs" (counter) but not of "subscribers".
    const counter = ENTRIES.find((x) => x.type === "counter");
    assert.equal(C.score({ type: "z", name: "Z", synonyms: ["subscribers"] }, "sub"), 0);
    assert.ok(C.score(counter, "sub") > 0);
});

/* ------------------------------------------------------------------ search */

test("search(): the obvious block comes first for everyday words", () => {
    const first = (q) => types(q)[0];
    assert.equal(first("goal"), "progress_bar");
    assert.equal(first("vote"), "poll");
    assert.equal(first("hype train"), "train_meter");
    assert.equal(first("top gifters"), "leaderboard");
    assert.equal(first("emotes"), "emote_rain");
    assert.equal(first("q&a"), "qa_card");
    assert.equal(first("stickers"), "image");
    assert.equal(first("sub goal"), "progress_bar");
    assert.equal(first("spotify"), "now_playing");
    assert.equal(first("webcam"), "cam_frame");
});

test("search(): equal scores keep the panel order", () => {
    const hits = C.search(ENTRIES, "games");
    const scores = hits.map((e) => C.score(e, "games"));
    assert.deepEqual(scores, scores.slice().sort((a, b) => b - a), "best first");
    const top = plain(hits.filter((e) => C.score(e, "games") === scores[0]).map((e) => e.type));
    assert.deepEqual(top, ["game_panel", "trivia", "marble_race", "plinko", "bar_race", "bingo_card"], "ties in panel order");
    // The same entries in reverse order give the ties in reverse.
    const rev = C.search(ENTRIES.slice().reverse(), "games").filter((e) => C.score(e, "games") === scores[0]).map((e) => e.type);
    assert.deepEqual(plain(rev), top.slice().reverse());
});

test("search(): no match, no entries or no query give an empty list", () => {
    assert.deepEqual(plain(C.search(ENTRIES, "xyzzy")), []);
    assert.deepEqual(plain(C.search(ENTRIES, "")), []);
    assert.deepEqual(plain(C.search(null, "poll")), []);
    assert.deepEqual(plain(C.search(undefined, "poll")), []);
    assert.deepEqual(plain(C.search([], "poll")), []);
});

test("search(): returns the caller's own entry objects, unchanged", () => {
    const entries = ENTRIES.map((e) => Object.assign({}, e));
    const before = JSON.stringify(entries);
    const hits = C.search(entries, "timer");
    assert.ok(hits.length >= 2);
    for (const h of hits) { assert.ok(entries.includes(h)); }
    assert.equal(JSON.stringify(entries), before);
});

test("search(): entries without synonyms, group or description still match by name", () => {
    const bare = [{ type: "foo", name: "Foo widget" }, { type: "bar", name: "Bar" }];
    assert.deepEqual(plain(C.search(bare, "widget").map((e) => e.type)), ["foo"]);
    assert.deepEqual(plain(C.search(bare, "bar").map((e) => e.type)), ["bar"]);
});
