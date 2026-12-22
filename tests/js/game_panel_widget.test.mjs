// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// templates/_boilerplates/spore_data_runtime.js: the Game panel widget (sporePaintGamePanel,
// sporeBindGamePanels) with the shared card from assets/default_assets/spore_studio/game_panel.js:
// asking for its games, painting a game card with goals, live updates from game_tracker_game, the
// backlog / current modes, rotation, the feed "repaint" target and loading game_panel.js on demand.

import test from "node:test";
import assert from "node:assert/strict";
import { loadScript, plain } from "./helpers/env.mjs";
import { setupRuntime } from "./helpers/spore_runtime.mjs";

const GAME_PANEL = "assets/default_assets/spore_studio/game_panel.js";

/* Overlays load game_panel.js on first use; here it is there from the start. */
function setup(opts) {
    return setupRuntime(Object.assign({ before: (win) => loadScript(win, GAME_PANEL, { expose: false }) }, opts));
}

function panelHtml(attrs = "") {
    return '<div id="gp" data-spore-type="game_panel" ' + attrs + '><div class="spore-gp-host"></div></div>';
}

function game(over = {}) {
    return Object.assign({
        key: "psn:NPWR00001_00", platform: "psn", id: "NPWR00001_00", title: "Elden Ring", platform_label: "PS5",
        progress: 78, earned: 40, total: 50, completed: false, last_played: 0, hidden: false,
        grades_earned: { bronze: 30, silver: 6, gold: 4, platinum: 0 }, cover: "/api/game-tracker/cover/psn/NPWR00001_00.jpg",
        goals: [
            { id: "g1", kind: "manual", name: "Get all endings", current: 2, target: 3, progress: 66, completed: false, auto: false },
            { id: "g2", kind: "complete", name: "Platinum", current: 78, target: 100, progress: 78, completed: false, auto: true },
        ],
        goals_total: 2, goals_done: 0, goals_complete: false,
    }, over);
}

function bound(attrs) {
    const s = setup({ html: panelHtml(attrs) });
    const el = s.doc.getElementById("gp");
    s.I.sporeBindGamePanels([el], false);
    return Object.assign(s, { el });
}

test("asks for its chosen games and paints the card with goals", () => {
    const s = bound('data-spore-game-keys="psn:NPWR00001_00, steam:440"');
    assert.deepEqual(plain(s.socket.emitted.filter((e) => e[0] === "game_tracker_request_games")),
        [["game_tracker_request_games", { mode: "selected", keys: ["psn:NPWR00001_00", "steam:440"], element: "gp" }]]);
    assert.equal(s.el.querySelector(".spore-gp-empty").textContent, "Loading games…");
    s.socket._recv("game_tracker_games", { mode: "selected", keys: ["psn:NPWR00001_00", "steam:440"], games: [game()] });
    assert.equal(s.el.querySelector(".spore-gp-title").textContent, "Elden Ring");
    assert.equal(s.el.querySelector(".spore-gp-bar > span").style.width, "78%");
    assert.deepEqual(s.el.querySelectorAll(".spore-gp-goal-name").map((n) => n.textContent), ["Get all endings", "Platinum"]);
    assert.deepEqual(s.el.querySelectorAll(".spore-gp-goal-count").map((n) => n.textContent), ["2 / 3", ""]);
    assert.deepEqual(s.el.querySelectorAll(".spore-gp-goal-pct").map((n) => n.textContent), ["66%", "78%"]);
    assert.equal(s.el.querySelectorAll(".spore-gp-grade").length, 4);
    assert.match(s.el.querySelector(".spore-gp-chips").textContent, /0 \/ 2 goals/);
});

test("a reply for other keys or another mode is ignored", () => {
    const s = bound('data-spore-game-keys="psn:NPWR00001_00"');
    s.socket._recv("game_tracker_games", { mode: "selected", keys: ["steam:440"], games: [game({ key: "steam:440" })] });
    s.socket._recv("game_tracker_games", { mode: "backlog", keys: [], games: [game()] });
    assert.equal(s.el.querySelector(".spore-gp-title"), null);
});

test("game_tracker_game updates the shown game live and ignores games it doesn't show", () => {
    const s = bound('data-spore-game-keys="psn:NPWR00001_00"');
    s.socket._recv("game_tracker_games", { mode: "selected", keys: ["psn:NPWR00001_00"], games: [game()] });
    s.socket._recv("game_tracker_game", game({ key: "steam:440", title: "TF2" }));
    assert.equal(s.el.querySelector(".spore-gp-title").textContent, "Elden Ring");
    const done = game({ goals: [{ id: "g1", kind: "manual", name: "Get all endings", current: 3, target: 3, progress: 100, completed: true }],
        goals_total: 1, goals_done: 1, goals_complete: true });
    s.socket._recv("game_tracker_game", done);
    const row = s.el.querySelector(".spore-gp-goal");
    assert.ok(row.classList.contains("is-done"));
    assert.equal(s.el.querySelector(".spore-gp-goal-pct").textContent, "100%");
    assert.match(s.el.querySelector(".spore-gp-chips").textContent, /Goals done/);
});

test("several games rotate on the timer, with page dots", () => {
    const s = bound('data-spore-game-keys="psn:NPWR00001_00,steam:440" data-spore-game-rotate-seconds="5" data-spore-game-rotate-anim="none"');
    const tf2 = game({ key: "steam:440", platform: "steam", title: "TF2", platform_label: "Steam", earned: 10, total: 20 });
    s.socket._recv("game_tracker_games", { mode: "selected", keys: ["psn:NPWR00001_00", "steam:440"], games: [tf2, game()] });
    assert.equal(s.el.querySelector(".spore-gp-title").textContent, "Elden Ring", "keeps the picked order");
    assert.equal(s.el.querySelectorAll(".spore-gp-dots span").length, 2);
    s.clock.tick(5000);
    assert.equal(s.el.querySelector(".spore-gp-title").textContent, "TF2");
    assert.equal(s.el.querySelector(".spore-gp-grade").textContent, "10 / 20 achievements");
    s.clock.tick(5000);
    assert.equal(s.el.querySelector(".spore-gp-title").textContent, "Elden Ring");
    assert.equal(s.el.querySelectorAll(".spore-gp-page").length, 1);
});

test("backlog mode adds games that get goals and drops ones that lose them", () => {
    const s = bound('data-spore-game-source="backlog"');
    assert.equal(plain(s.socket.emitted.find((e) => e[0] === "game_tracker_request_games"))[1].mode, "backlog");
    s.socket._recv("game_tracker_games", { mode: "backlog", keys: [], games: [] });
    assert.equal(s.el.querySelector(".spore-gp-empty").textContent, "No games with goals yet");
    s.socket._recv("game_tracker_game", game());
    assert.equal(s.el.querySelector(".spore-gp-title").textContent, "Elden Ring");
    s.socket._recv("game_tracker_game", game({ goals: [], goals_total: 0 }));
    assert.equal(s.el.querySelector(".spore-gp-empty").textContent, "No games with goals yet");
});

test("current mode follows the most recently played game", () => {
    const s = bound('data-spore-game-source="current"');
    s.socket._recv("game_tracker_games", { mode: "current", keys: [], games: [game({ last_played: 100 })] });
    s.socket._recv("game_tracker_game", game({ key: "steam:440", title: "Older", last_played: 50 }));
    assert.equal(s.el.querySelector(".spore-gp-title").textContent, "Elden Ring");
    s.socket._recv("game_tracker_game", game({ key: "steam:440", title: "Newer", last_played: 200 }));
    assert.equal(s.el.querySelector(".spore-gp-title").textContent, "Newer");
});

test("max goals and the show switches", () => {
    const s = bound('data-spore-game-keys="psn:NPWR00001_00" data-spore-game-max-goals="1" data-spore-game-cover="false" ' +
        'data-spore-game-trophies="false"');
    s.socket._recv("game_tracker_games", { mode: "selected", keys: ["psn:NPWR00001_00"], games: [game()] });
    assert.equal(s.el.querySelectorAll(".spore-gp-goal").length, 1);
    assert.equal(s.el.querySelector(".spore-gp-goal-more").textContent, "+1 more goal");
    assert.equal(s.el.querySelector(".spore-gp-cover"), null);
    assert.equal(s.el.querySelector(".spore-gp-grades"), null);
});

test("titles are escaped", () => {
    const s = bound('data-spore-game-keys="psn:NPWR00001_00"');
    s.socket._recv("game_tracker_games", { mode: "selected", keys: ["psn:NPWR00001_00"], games: [game({ title: "<b>x</b>" })] });
    assert.equal(s.el.querySelector(".spore-gp-title").textContent, "<b>x</b>");
    assert.equal(s.el.querySelector(".spore-gp-title b"), null);
});

test("a feed's repaint takes a game or a list of games", () => {
    const s = setup({ html: panelHtml('data-spore-game-source="backlog"') });
    const el = s.doc.getElementById("gp");
    s.I.sporeGamePanelRepaint(el, { games: [game()] });
    assert.equal(el.querySelector(".spore-gp-title").textContent, "Elden Ring");
    s.I.sporeGamePanelRepaint(el, game({ title: "Renamed" }));
    assert.equal(el.querySelector(".spore-gp-title").textContent, "Renamed");
});

test("game_panel.js is loaded on first use when the overlay doesn't have it yet", () => {
    const s = setupRuntime({ html: panelHtml('data-spore-game-keys="psn:NPWR00001_00"') });
    const el = s.doc.getElementById("gp");
    s.I.sporeBindGamePanels([el], false);
    const tag = s.doc.querySelector('script[src="/assets/default_assets/spore_studio/game_panel.js"]');
    assert.ok(tag, "script tag added");
    assert.equal(s.socket.emitted.filter((e) => e[0] === "game_tracker_request_games").length, 0, "waits for the script");
    loadScript(s.win, GAME_PANEL, { expose: false });
    tag.onload();
    assert.equal(s.socket.emitted.filter((e) => e[0] === "game_tracker_request_games").length, 1);
    s.socket._recv("game_tracker_games", { mode: "selected", keys: ["psn:NPWR00001_00"], games: [game()] });
    assert.equal(el.querySelector(".spore-gp-title").textContent, "Elden Ring");
    assert.ok(s.doc.getElementById("spore-game-panel-css"), "the card's styles are added once");
});

test("the shared config reads props and attributes alike", () => {
    const s = setup({ html: panelHtml() });
    const cfg = s.win.SporeGamePanel.config((k) => ({ game_keys: ["a", " b "], show_goals: false, auto_size: "false",
        max_goals: "2", rotate_animation: "slide vertical" })[k]);
    assert.deepEqual(plain(cfg.keys), ["a", "b"]);
    assert.equal(cfg.showGoals, false);
    assert.equal(cfg.autoSize, false);
    assert.equal(cfg.maxGoals, 2);
    assert.equal(cfg.anim, "slide_vertical");
    assert.equal(cfg.showCover, true);
    const GP = s.win.SporeGamePanel;
    assert.ok(GP.weight(game(), GP.config(() => undefined)) > GP.weight(game(), cfg), "fewer rows shown, lighter card");
});

test("speedrun info: a line per category, hidden by its switch", () => {
    const runs = [{ category: "Any%", pb: "1:36:25.55", attempts: 72, finished: 8, read: true },
        { category: "<b>100%</b>", pb: "", attempts: 1, finished: 0, read: true }];
    const s = bound('data-spore-game-keys="psn:NPWR00001_00"');
    s.socket._recv("game_tracker_games", { mode: "selected", keys: ["psn:NPWR00001_00"], games: [game({ speedruns: runs })] });
    assert.deepEqual(s.el.querySelectorAll(".spore-gp-run-cat").map((n) => n.textContent), ["Any%", "<b>100%</b>"]);
    assert.deepEqual(s.el.querySelectorAll(".spore-gp-run-pb").map((n) => n.textContent), ["PB1:36:25.55", "No finished run"]);
    assert.deepEqual(s.el.querySelectorAll(".spore-gp-run-n").map((n) => n.textContent), ["72 attempts", "1 attempt"]);
    const GP = s.win.SporeGamePanel;
    const on = GP.config(() => undefined);
    const off = GP.config((k) => (k === "show_speedrun" ? "false" : undefined));
    assert.equal(Math.round(GP.weight(game({ speedruns: runs }), on) - GP.weight(game({ speedruns: runs }), off)), 2, "rows count toward auto size");
    const s2 = bound('data-spore-game-keys="psn:NPWR00001_00" data-spore-game-speedrun="false"');
    s2.socket._recv("game_tracker_games", { mode: "selected", keys: ["psn:NPWR00001_00"], games: [game({ speedruns: runs })] });
    assert.equal(s2.el.querySelector(".spore-gp-runs"), null);
});
