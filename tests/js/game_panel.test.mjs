// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio Game panel (assets/default_assets/spore_studio/game_panel.js): options from
// props/attributes, one game's card markup, the card's row weight and the auto-size fit. Loaded
// alone in a small window; layout comes from the fake DOM (`_rect`, see helpers/dom.mjs).
// Numbers stay under 1000 so toLocaleString() reads the same in every locale.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, plain } from "./helpers/env.mjs";

const SRC = "assets/default_assets/spore_studio/game_panel.js";

function load() {
    const win = makeWindow();
    loadScript(win, SRC, { expose: false });
    return { win, G: win.SporeGamePanel, doc: win.document };
}

const { G, win: W } = load();
// The fake clock's wall time, in seconds (what game.last_played is measured in).
const NOW = W.__clock.wallNow() / 1000;

const cfgOf = (props = {}) => G.config((k) => props[k]);
const DEFAULT = cfgOf();

function card(game, props, dots) {
    const doc = W.document;
    const el = doc.createElement("div");
    el.innerHTML = G.pageHtml(game, props ? cfgOf(props) : DEFAULT, dots);
    return el;
}

const STEAM = { title: "Hollow Knight", platform: "steam", progress: 42.4, earned: 26, total: 63, cover: "https://x/c.jpg" };
const PSN = { title: "Astro Bot", platform: "psn", progress: 100, completed: true, grades_earned: { platinum: 1, gold: 5, silver: 12, bronze: 30 } };

/* ------------------------------------------------------------------ loading and styles */

test("loading publishes the API and adds the stylesheet once", () => {
    assert.deepEqual(Object.keys(G).sort(), ["ago", "applyColors", "config", "css", "ensureStyles", "esc", "fit", "pageHtml", "weight"]);
    const { win, doc } = load();
    const style = doc.getElementById("spore-game-panel-css");
    assert.ok(style, "styles added on load");
    assert.equal(style.parentNode, doc.head);
    assert.equal(style.textContent, win.SporeGamePanel.css);
    win.SporeGamePanel.ensureStyles(doc);
    win.SporeGamePanel.ensureStyles();
    assert.equal(doc.querySelectorAll("#spore-game-panel-css").length, 1);
});

test("loading twice keeps the first API (overlay and editor may both include it)", () => {
    const { win } = load();
    const first = win.SporeGamePanel;
    loadScript(win, SRC, { expose: false });
    assert.equal(win.SporeGamePanel, first);
});

test("ensureStyles: works on another document (a preview iframe)", () => {
    const { win } = load();
    const { doc: other } = load();
    other.getElementById("spore-game-panel-css").remove();
    win.SporeGamePanel.ensureStyles(other);
    assert.ok(other.getElementById("spore-game-panel-css"));
});

test("css: every size is in em (pill radii aside), so one font size scales the card", () => {
    assert.doesNotMatch(G.css.replace(/border-radius: 999px/g, ""), /\dpx/);
    assert.match(G.css, /@keyframes sporeGpSlideXIn/);
});

/* ------------------------------------------------------------------ esc / ago */

test("esc: escapes the five HTML characters; null and undefined are empty", () => {
    assert.equal(G.esc(`<a href="x">Tom & Jerry's</a>`), "&lt;a href=&quot;x&quot;&gt;Tom &amp; Jerry&#39;s&lt;/a&gt;");
    assert.equal(G.esc(null), "");
    assert.equal(G.esc(undefined), "");
    assert.equal(G.esc(0), "0");
    assert.equal(G.esc(false), "false");
});

test("ago: friendly time since a unix timestamp in seconds", () => {
    const cases = [
        [0, ""], ["", ""], [null, ""], ["abc", ""],
        [NOW, "just now"], [NOW - 89, "just now"], [NOW + 500, "just now"],
        [NOW - 90, "1 minute ago"], [NOW - 150, "2 minutes ago"],
        [NOW - 3599, "59 minutes ago"], [NOW - 3600, "1 hour ago"], [NOW - 5 * 3600, "5 hours ago"],
        [NOW - 86400, "yesterday"], [NOW - 3 * 86400, "3 days ago"],
        [NOW - 7 * 86400, "1 week ago"], [NOW - 20 * 86400, "2 weeks ago"],
        [NOW - 35 * 86400, "1 month ago"], [NOW - 200 * 86400, "6 months ago"],
        [NOW - 360 * 86400, "1 year ago"], [NOW - 800 * 86400, "2 years ago"],
        [String(NOW - 7200), "2 hours ago"],
    ];
    for (const [ts, want] of cases) { assert.equal(G.ago(ts), want, `${ts}`); }
});

/* ------------------------------------------------------------------ config */

test("config: defaults when nothing is set", () => {
    assert.deepEqual(plain(DEFAULT), {
        source: "selected", keys: [], seconds: 10, anim: "fade",
        showCover: true, showTrophies: true, showGoals: true, showSpeedrun: true, showPlayed: true, showDots: true, autoSize: true,
        maxGoals: 4, titleColor: "#ffffff",
        colors: { "--gp-bar": "#a855f7", "--gp-goal": "#38bdf8", "--gp-done": "#22c55e", "--gp-muted": "#94a3b8" },
    });
});

test("config: attribute strings and prop values both work", () => {
    const c = cfgOf({ game_source: "ROTATE", game_keys: " steam:1, psn:2 \n\n,steam:3 ", rotate_seconds: "4.5", max_goals: "2",
        title_color: "#123", bar_color: "red", goal_bar_color: "blue", done_color: "lime", muted_color: "gray" });
    assert.equal(c.source, "rotate");
    assert.deepEqual(plain(c.keys), ["steam:1", "psn:2", "steam:3"]);
    assert.equal(c.seconds, 4.5);
    assert.equal(c.maxGoals, 2);
    assert.equal(c.titleColor, "#123");
    assert.deepEqual(plain(c.colors), { "--gp-bar": "red", "--gp-goal": "blue", "--gp-done": "lime", "--gp-muted": "gray" });
    assert.deepEqual(plain(cfgOf({ game_keys: [" a ", 5, "", null] }).keys), ["a", "5", "null"], "a list prop is used as-is (trimmed)");
});

test("config: rotate seconds under 2 or not a number fall back to 10", () => {
    for (const [raw, want] of [["1.9", 10], [1, 10], ["abc", 10], ["", 10], ["2", 2], [30, 30], ["Infinity", 10]]) {
        assert.equal(cfgOf({ rotate_seconds: raw }).seconds, want, String(raw));
    }
});

test("config: max goals accepts 0 and up; negatives and junk give 4", () => {
    for (const [raw, want] of [["0", 0], [0, 0], ["7", 7], ["2.9", 2], ["-1", 4], ["x", 4]]) {
        assert.equal(cfgOf({ max_goals: raw }).maxGoals, want, String(raw));
    }
});

test("config: switches read false, 0, no and off (any case) as off; blank keeps the default", () => {
    for (const raw of ["false", "0", "no", "off", "OFF", "False", false, 0]) {
        assert.equal(cfgOf({ show_cover: raw }).showCover, false, String(raw));
    }
    for (const raw of ["true", "1", "yes", "on", "anything", true, 1]) {
        assert.equal(cfgOf({ show_goals: raw }).showGoals, true, String(raw));
    }
    for (const raw of ["", null, undefined]) { assert.equal(cfgOf({ auto_size: raw }).autoSize, true, String(raw)); }
    const all = cfgOf({ show_trophies: "no", show_speedrun: "no", show_last_played: "no", show_dots: "no", auto_size: "no" });
    assert.deepEqual([all.showTrophies, all.showSpeedrun, all.showPlayed, all.showDots, all.autoSize], [false, false, false, false, false]);
});

test("config: rotate animation names and their short forms", () => {
    const cases = [[undefined, "fade"], ["", "fade"], ["Fade", "fade"], ["slide_vertical", "slide_vertical"], ["Slide Vertical", "slide_vertical"],
        ["vertical", "slide_vertical"], ["horizontal", "slide_horizontal"], ["slide horizontal", "slide_horizontal"], ["NONE", "none"], ["spin", "fade"]];
    for (const [raw, want] of cases) { assert.equal(cfgOf({ rotate_animation: raw }).anim, want, String(raw)); }
});

test("applyColors: sets the four colour variables on the element", () => {
    const el = W.document.createElement("div");
    G.applyColors(el, cfgOf({ bar_color: "#111", muted_color: "#222" }));
    assert.equal(el.style.getPropertyValue("--gp-bar"), "#111");
    assert.equal(el.style.getPropertyValue("--gp-goal"), "#38bdf8");
    assert.equal(el.style.getPropertyValue("--gp-done"), "#22c55e");
    assert.equal(el.style.getPropertyValue("--gp-muted"), "#222");
});

/* ------------------------------------------------------------------ pageHtml: head */

test("pageHtml: the head has cover initials and image, title, platform chip and progress", () => {
    const el = card(STEAM);
    const cover = el.querySelector(".spore-gp-cover");
    assert.equal(cover.textContent, "HK");
    assert.equal(cover.querySelector("img").getAttribute("src"), "https://x/c.jpg");
    assert.equal(el.querySelector(".spore-gp-title").textContent, "Hollow Knight");
    assert.match(el.querySelector(".spore-gp-title").getAttribute("style"), /color:#ffffff/);
    assert.equal(el.querySelector(".spore-gp-chip").textContent, "Steam");
    assert.equal(el.querySelector(".spore-gp-bar > span").getAttribute("style"), "width:42%");
    assert.equal(el.querySelector(".spore-gp-pct").textContent, "42%");
});

test("pageHtml: cover initials from the first two words that start with a letter or digit", () => {
    const initials = (title) => card({ title }).querySelector(".spore-gp-cover").textContent;
    assert.equal(initials("The Legend of Zelda"), "TL");
    assert.equal(initials("Halo:Infinite"), "HI", "a colon splits words");
    assert.equal(initials("- the game"), "TG", "punctuation words are skipped");
    assert.equal(initials("doom"), "D");
    assert.equal(initials("1080 snowboarding"), "1S");
    assert.equal(initials(""), "?");
    assert.equal(initials("!!! ???"), "?");
    assert.equal(initials(undefined), "?");
    assert.equal(card({ title: "x" }).querySelector(".spore-gp-cover img"), null, "no image without a cover");
});

test("pageHtml: progress is rounded and kept within 0-100", () => {
    const pct = (progress) => card({ title: "t", progress }).querySelector(".spore-gp-pct").textContent;
    assert.equal(pct(99.5), "100%");
    assert.equal(pct(150), "100%");
    assert.equal(pct(-3), "0%");
    assert.equal(pct("abc"), "0%");
    assert.equal(pct(undefined), "0%");
    assert.equal(pct("12.4"), "12%");
});

test("pageHtml: PlayStation chip, Platinum and Perfect chips, a custom platform label", () => {
    const chips = (game) => Array.from(card(game).querySelectorAll(".spore-gp-chips > *")).map((c) => c.textContent);
    assert.deepEqual(chips(PSN), ["PlayStation", "Platinum"]);
    assert.deepEqual(chips({ title: "x", completed: true }), ["Steam", "Perfect"]);
    assert.deepEqual(chips({ title: "x", platform_label: "Xbox" }), ["Xbox"]);
    assert.ok(card(PSN).querySelectorAll(".spore-gp-chip")[1].classList.contains("is-ok"));
});

test("pageHtml: goals chip shows done / total, or Goals done", () => {
    const chips = (game) => Array.from(card(game).querySelectorAll(".spore-gp-chip")).map((c) => c.textContent);
    assert.deepEqual(chips({ title: "x", goals_total: 5, goals_done: 2 }), ["Steam", "2 / 5 goals"]);
    assert.deepEqual(chips({ title: "x", goals_total: 5, goals_done: 5, goals_complete: true }), ["Steam", "Goals done"]);
    assert.deepEqual(chips({ title: "x", goals_total: 0, goals_done: 0 }), ["Steam"], "no goals, no chip");
});

test("pageHtml: last played chip, unless switched off", () => {
    const game = { title: "x", last_played: NOW - 3 * 86400 };
    const last = (props) => card(game, props).querySelector(".spore-gp-chips").lastChild.textContent;
    assert.equal(last(), "Played 3 days ago");
    assert.equal(last({ show_last_played: "off" }), "Steam");
    assert.equal(card({ title: "x" }).querySelector(".spore-gp-chips").textContent, "Steam", "never played: no chip");
});

test("pageHtml: show_cover off drops the cover; the title colour is applied (escaped)", () => {
    const el = card(STEAM, { show_cover: "no", title_color: 'red" onclick="x' });
    assert.equal(el.querySelector(".spore-gp-cover"), null);
    const html = G.pageHtml(STEAM, cfgOf({ title_color: 'red" onclick="x' }));
    assert.match(html, /style="color:red&quot; onclick=&quot;x"/);
});

test("pageHtml: titles and cover URLs are escaped", () => {
    const html = G.pageHtml({ title: "<img src=x onerror=alert(1)>", cover: 'a.jpg" onload="x' }, DEFAULT);
    assert.doesNotMatch(html, /<img src=x/);
    assert.match(html, /&lt;img src=x onerror=alert\(1\)&gt;/);
    assert.match(html, /src="a\.jpg&quot; onload=&quot;x"/);
});

/* ------------------------------------------------------------------ pageHtml: trophies, runs, goals, dots */

test("pageHtml: PlayStation trophies by grade, best first", () => {
    const grades = card(PSN).querySelectorAll(".spore-gp-grade");
    assert.deepEqual(Array.from(grades).map((g) => g.textContent), ["1", "5", "12", "30"]);
    const fills = Array.from(grades).map((g) => /fill="(#[0-9A-F]+)"/.exec(g.innerHTML)[1]);
    assert.deepEqual(fills, ["#9CC7F0", "#E2B23A", "#BAC4CD", "#C47A45"], "platinum, gold, silver, bronze");
    const none = card({ title: "x", platform: "psn" }).querySelectorAll(".spore-gp-grade");
    assert.deepEqual(Array.from(none).map((g) => g.textContent), ["0", "0", "0", "0"], "no trophies yet still shows the row");
});

test("pageHtml: Steam achievements line only when the game has achievements", () => {
    assert.equal(card(STEAM).querySelector(".spore-gp-grades").textContent, "26 / 63 achievements");
    assert.equal(card({ title: "x", total: 0 }).querySelector(".spore-gp-grades"), null);
    assert.equal(card(STEAM, { show_trophies: "no" }).querySelector(".spore-gp-grades"), null);
    assert.equal(card(PSN, { show_trophies: "no" }).querySelector(".spore-gp-grades"), null);
});

test("pageHtml: speedrun rows with PB, no finished run, and attempts", () => {
    const game = { title: "x", speedruns: [
        { category: "Any%", pb: "1:23:45", attempts: 12, read: true },
        { category: "100%", attempts: 1, read: true },
        { category: "<Glitchless>", pb: "" },
    ] };
    const rows = Array.from(card(game).querySelectorAll(".spore-gp-run"));
    assert.equal(rows.length, 3);
    const cells = rows.map((r) => [".spore-gp-run-cat", ".spore-gp-run-pb", ".spore-gp-run-n"].map((s) => r.querySelector(s).textContent));
    assert.deepEqual(cells, [["Any%", "PB1:23:45", "12 attempts"], ["100%", "No finished run", "1 attempt"], ["<Glitchless>", "", ""]]);
    assert.match(G.pageHtml(game, DEFAULT), /&lt;Glitchless&gt;/);
    assert.equal(card(game, { show_speedrun: "no" }).querySelector(".spore-gp-runs"), null);
    assert.equal(card({ title: "x", speedruns: "nope" }).querySelector(".spore-gp-runs"), null);
});

test("pageHtml: goals with counts, bars, a tick when done and a 'more' line", () => {
    const goals = [
        { name: "Bosses", kind: "count", current: 3, target: 10, progress: 30 },
        { name: "Mapped", kind: "percent", current: 55, target: 100, progress: 55 },
        { name: "Done one", kind: "manual", current: 1, target: 1, progress: 100, completed: true },
        { name: "Odd", kind: "other", progress: 250 },
        { name: "Hidden 1", progress: 0 }, { name: "Hidden 2", progress: 0 },
    ];
    const el = card({ title: "x", goals });
    const rows = Array.from(el.querySelectorAll(".spore-gp-goal"));
    assert.equal(rows.length, 4, "max 4 by default");
    const cells = rows.map((r) => [".spore-gp-goal-name", ".spore-gp-goal-count", ".spore-gp-goal-pct"].map((s) => r.querySelector(s).textContent));
    assert.deepEqual(cells, [["Bosses", "3 / 10", "30%"], ["Mapped", "55% / 100%", "55%"], ["✓ Done one", "1 / 1", "100%"], ["Odd", "", "100%"]]);
    assert.ok(rows[2].classList.contains("is-done"));
    assert.ok(!rows[0].classList.contains("is-done"));
    assert.equal(rows[3].querySelector(".spore-gp-goal-bar > span").getAttribute("style"), "width:100%", "bars are capped");
    assert.equal(el.querySelector(".spore-gp-goal-more").textContent, "+2 more goals");
    assert.equal(card({ title: "x", goals }, { max_goals: "5" }).querySelector(".spore-gp-goal-more").textContent, "+1 more goal");
    assert.equal(card({ title: "x", goals }, { max_goals: "6" }).querySelector(".spore-gp-goal-more"), null);
});

test("pageHtml: goals switched off, max 0 or none at all draw no goals block", () => {
    const goals = [{ name: "a", progress: 10 }];
    assert.equal(card({ title: "x", goals }, { show_goals: "no" }).querySelector(".spore-gp-goals"), null);
    assert.equal(card({ title: "x", goals }, { max_goals: "0" }).querySelector(".spore-gp-goals"), null);
    assert.equal(card({ title: "x" }).querySelector(".spore-gp-goals"), null);
    assert.equal(card({ title: "x", goals: "nope" }).querySelector(".spore-gp-goals"), null);
});

test("pageHtml: goal names are escaped; a negative or missing progress is 0%", () => {
    const html = G.pageHtml({ title: "x", goals: [{ name: "<b>win</b>", progress: -5 }, { name: "n" }] }, DEFAULT);
    assert.match(html, /&lt;b&gt;win&lt;\/b&gt;/);
    assert.equal((html.match(/width:0%/g) || []).length, 3, "the progress bar and both goal bars");
});

test("pageHtml: rotation dots only with more than one game, the current one lit", () => {
    const dots = card(STEAM, null, { count: 3, index: 1 }).querySelectorAll(".spore-gp-dots span");
    assert.deepEqual(Array.from(dots).map((d) => d.classList.contains("is-on")), [false, true, false]);
    assert.equal(card(STEAM, null, { count: 1, index: 0 }).querySelector(".spore-gp-dots"), null);
    assert.equal(card(STEAM).querySelector(".spore-gp-dots"), null);
});

/* ------------------------------------------------------------------ weight */

test("weight: one per goal row, 0.6 for the 'more' line, trophies and runs", () => {
    const goals = (n) => Array.from({ length: n }, (_, i) => ({ name: "g" + i }));
    assert.equal(G.weight({}, DEFAULT), 0);
    assert.equal(G.weight({ goals: goals(3) }, DEFAULT), 3);
    assert.equal(G.weight({ goals: goals(6) }, DEFAULT), 4.6);
    assert.equal(G.weight({ total: 10 }, DEFAULT), 1, "Steam achievements line");
    assert.equal(G.weight({ platform: "psn" }, DEFAULT), 1.1, "the trophy row is a touch taller");
    assert.equal(G.weight({ platform: "psn" }, cfgOf({ show_trophies: "no" })), 0);
    assert.equal(G.weight({ speedruns: [{}, {}] }, DEFAULT), 2);
    assert.equal(G.weight({ speedruns: [{}, {}] }, cfgOf({ show_speedrun: "no" })), 0);
    assert.equal(G.weight({ goals: goals(6) }, cfgOf({ show_goals: "no" })), 0);
    assert.equal(G.weight({ goals: goals(6), total: 5, speedruns: [{}] }, cfgOf({ max_goals: "2" })), 2 + 0.6 + 1 + 1);
});

test("weight: with max goals 0 the hidden goals still count a 'more' line the card doesn't draw", () => {
    // Current behaviour: weight() adds 0.6 while pageHtml() draws no goals block at all.
    const game = { title: "x", goals: [{ name: "a" }, { name: "b" }] };
    const cfg = cfgOf({ max_goals: "0" });
    assert.equal(G.weight(game, cfg), 0.6);
    assert.doesNotMatch(G.pageHtml(game, cfg), /spore-gp-goal-more/);
});

/* ------------------------------------------------------------------ fit */

// A panel element (el) with a host inside; the probe the fit appends reports a height of
// heightAt(fontSizePx) so tests control how the card grows with the font size.
function fitRig(w, h, heightAt, style = {}) {
    const { win, G: gp, doc } = load();
    const el = doc.createElement("div");
    const host = doc.createElement("div");
    el.appendChild(host);
    doc.body.appendChild(el);
    el._rect = { left: 0, top: 0, width: w, height: h };
    Object.assign(el.style, style);
    const probes = [];
    const append = host.appendChild.bind(host);
    host.appendChild = (child) => {
        probes.push({ className: child.className, html: child.innerHTML });
        Object.defineProperty(child, "_rect", { configurable: true, get: () => ({ left: 0, top: 0, width: w, height: heightAt(parseFloat(el.style.fontSize) || 0) }) });
        return append(child);
    };
    return { win, G: gp, el, host, probes };
}

test("fit: does nothing when auto size is off, an element is missing or the box has no size", () => {
    const r = fitRig(400, 200, (fs) => fs * 5);
    assert.equal(r.G.fit(r.el, r.host, [STEAM], cfgOf({ auto_size: "no" })), null);
    assert.equal(r.G.fit(null, r.host, [STEAM], DEFAULT), null);
    assert.equal(r.G.fit(r.el, null, [STEAM], DEFAULT), null);
    assert.equal(r.el.style.fontSize, "");
    const flat = fitRig(400, 0, (fs) => fs * 5);
    assert.equal(flat.G.fit(flat.el, flat.host, [STEAM], DEFAULT), null);
    const thin = fitRig(0, 200, (fs) => fs * 5);
    assert.equal(thin.G.fit(thin.el, thin.host, [STEAM], DEFAULT), null);
});

test("fit: the font size at which the card fills the height, padding included; the probe is removed", () => {
    // 5em of card + 10px padding top and bottom in a 1000 x 200 box: 20px measures 120px -> 33.3px.
    const r = fitRig(1000, 200, (fs) => fs * 5, { paddingTop: "10px", paddingBottom: "10px" });
    const size = r.G.fit(r.el, r.host, [STEAM], DEFAULT);
    assert.equal(size, 33.3);
    assert.equal(r.el.style.fontSize, "33.3px");
    assert.equal(r.host.children.length, 0, "the measuring probe is gone");
    assert.equal(r.probes.length, 1);
    assert.equal(r.probes[0].className, "spore-gp-page is-measure");
});

test("fit: the width caps the size (wider without the cover)", () => {
    const tall = (fs) => fs; // 1em tall: the height alone would allow a huge font
    const withCover = fitRig(190, 2000, tall);
    assert.equal(withCover.G.fit(withCover.el, withCover.host, [STEAM], DEFAULT), 10, "190 / 19em");
    const noCover = fitRig(160, 2000, tall);
    assert.equal(noCover.G.fit(noCover.el, noCover.host, [STEAM], cfgOf({ show_cover: "no" })), 10, "160 / 16em");
});

test("fit: shrinks again when the card grows faster than the font (wrapping chips)", () => {
    // Height grows with the square of the font size: 20px -> 100px, 40px -> 400px.
    const r = fitRig(5000, 200, (fs) => fs * fs / 4);
    assert.equal(r.G.fit(r.el, r.host, [STEAM], DEFAULT), 20);
    assert.equal(r.el.style.fontSize, "20px");
});

test("fit: never below 8px or above 160px", () => {
    const tiny = fitRig(1000, 10, (fs) => fs * 5);
    assert.equal(tiny.G.fit(tiny.el, tiny.host, [STEAM], DEFAULT), 8);
    const huge = fitRig(100000, 100000, (fs) => fs);
    assert.equal(huge.G.fit(huge.el, huge.host, [STEAM], DEFAULT), 160);
});

test("fit: measures the fullest card, with dots when several games rotate", () => {
    const small = { title: "Small one", total: 3 };
    const big = { title: "Big one", goals: [{ name: "a" }, { name: "b" }, { name: "c" }] };
    const r = fitRig(1000, 200, (fs) => fs * 5);
    r.G.fit(r.el, r.host, [small, big, { title: "Empty" }], DEFAULT);
    assert.match(r.probes[0].html, /Big one/);
    assert.match(r.probes[0].html, /spore-gp-dots/);
    assert.equal((r.probes[0].html.match(/<span class="is-on">/g) || []).length, 1);
    const none = fitRig(1000, 200, (fs) => fs * 5);
    none.G.fit(none.el, none.host, [], DEFAULT);
    assert.equal(none.probes[0].html, '<div class="spore-gp-empty">No games</div>');
    const nullGames = fitRig(1000, 200, (fs) => fs * 5);
    assert.equal(typeof nullGames.G.fit(nullGames.el, nullGames.host, null, DEFAULT), "number");
});
