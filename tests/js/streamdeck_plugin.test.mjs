// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Stream Deck plugin (streamdeck-plugin/mycelian/src, TypeScript). The sources are transpiled with
// the plugin's own local TypeScript (node_modules) to CommonJS and run in a vm with a stub
// "@elgato/streamdeck", a fake fetch and a fake clock. Skipped when node_modules is missing.
// The built bundle (bin/plugin.js) is checked for the registered action UUIDs.

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";
import { ROOT, FakeClock, makeFetch } from "./helpers/env.mjs";

const PLUGIN = path.join(ROOT, "streamdeck-plugin", "mycelian");
const SRC = path.join(PLUGIN, "src");
let ts = null;
try { ts = createRequire(path.join(PLUGIN, "package.json"))("typescript"); } catch { ts = null; }
const nodeRequire = createRequire(import.meta.url);
const skip = ts ? false : "streamdeck-plugin/mycelian/node_modules is not installed (no local typescript)";

function transpile(file) {
    const src = fs.readFileSync(file, "utf8");
    return ts.transpileModule(src, {
        fileName: file,
        compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true },
    }).outputText;
}

// Load a source module (path relative to src/, no extension) with stubs; returns {exports, ctx}.
function load(rel, opts = {}) {
    const clock = opts.clock || new FakeClock();
    const fetch = opts.fetch || makeFetch();
    const logs = [];
    const quiet = {};
    for (const k of ["log", "info", "warn", "error", "debug"]) { quiet[k] = (...a) => logs.push([k, a.map(String).join(" ")]); }
    const registered = [];
    const streamdeck = {
        SingletonAction: class SingletonAction {},
        action: (opts2) => (cls) => { cls.manifestUUID = opts2.UUID; return cls; },
        LogLevel: { TRACE: "trace" },
        default: {
            logger: { level: null, setLevel(l) { this.level = l; } },
            actions: { registerAction(a) { registered.push(a); } },
            connected: 0,
            connect() { this.connected++; },
        },
    };
    streamdeck.__esModule = true;
    const ctx = vm.createContext({
        console: quiet, fetch,
        setTimeout: (fn, ms) => clock.setTimeout(fn, ms), clearTimeout: (id) => clock.clear(id),
        setInterval: (fn, ms) => clock.setInterval(fn, ms), clearInterval: (id) => clock.clear(id),
        JSON, Promise, Error,
    });
    const cache = new Map();
    function req(from, spec) {
        if (spec === "@elgato/streamdeck") { return streamdeck; }
        if (spec.startsWith("node:")) { return nodeRequire(spec); }
        const file = path.resolve(path.dirname(from), spec) + ".ts";
        if (cache.has(file)) { return cache.get(file).exports; }
        const module = { exports: {} };
        cache.set(file, module);
        const fn = vm.runInContext("(function (exports, require, module) {" + transpile(file) + "\n})", ctx, { filename: file });
        fn(module.exports, (s) => req(file, s), module);
        return module.exports;
    }
    const exports = req(path.join(SRC, "index.ts"), "./" + rel);
    return { exports, clock, fetch, logs, registered, streamdeck };
}

function fakeAction(settings) {
    return {
        titles: [],
        settingsCalls: 0,
        setTitle(t) { this.titles.push(t); return Promise.resolve(); },
        getSettings() { this.settingsCalls++; return Promise.resolve(settings || {}); },
    };
}
const ev = (action, settings) => ({ action, payload: { settings } });
const flush = async () => { for (let i = 0; i < 10; i++) { await new Promise((r) => setImmediate(r)); } };

/* ---------------------------------------------------------------- server-config */

test("parseServerConfig splits host and port", { skip }, () => {
    const { exports: m } = load("lib/server-config");
    assert.equal(m.DEFAULT_SERVER_URL, "127.0.0.1:5000");
    assert.deepEqual({ ...m.parseServerConfig("192.168.1.5:8080") }, { host: "192.168.1.5", port: 8080 });
    assert.deepEqual({ ...m.parseServerConfig("localhost") }, { host: "localhost", port: 5000 });
    assert.deepEqual({ ...m.parseServerConfig(m.DEFAULT_SERVER_URL) }, { host: "127.0.0.1", port: 5000 });
});

test("parseServerConfig falls back to defaults on extra colons and warns", { skip }, () => {
    const { exports: m, logs } = load("lib/server-config");
    assert.deepEqual({ ...m.parseServerConfig("a:b:5000") }, { host: "127.0.0.1", port: 5000 });
    assert.equal(logs.length, 1);
    assert.equal(logs[0][0], "warn");
    assert.match(logs[0][1], /Invalid server URL format: a:b:5000/);
});

test("parseServerConfig accepts full URLs (scheme and path are ignored)", { skip }, () => {
    const { exports: m, logs } = load("lib/server-config");
    assert.deepEqual({ ...m.parseServerConfig("http://192.168.1.5:6000/") }, { host: "192.168.1.5", port: 6000 });
    assert.deepEqual({ ...m.parseServerConfig(" HTTPS://pc.local ") }, { host: "pc.local", port: 5000 });
    assert.deepEqual({ ...m.parseServerConfig("") }, { host: "127.0.0.1", port: 5000 });
    assert.equal(logs.length, 0);
});

test("parseServerConfig falls back to port 5000 when the port is not a number", { skip }, () => {
    const { exports: m } = load("lib/server-config");
    assert.equal(m.parseServerConfig("localhost:abc").port, 5000);
    assert.equal(m.parseServerConfig("localhost:").port, 5000);
    assert.equal(m.parseServerConfig("localhost:0").port, 5000);
});

test("apiUrl joins host, port and path", { skip }, () => {
    const { exports: m } = load("lib/server-config");
    assert.equal(m.apiUrl({ host: "h", port: 1 }, "/api/x"), "http://h:1/api/x");
});

/* ---------------------------------------------------------------- plugin entry */

test("plugin.ts registers the four actions, sets trace logging and connects", { skip }, () => {
    const { registered, streamdeck } = load("plugin");
    assert.deepEqual(registered.map((a) => a.constructor.manifestUUID), [
        "com.mushroomsuprise.mycelian.togglealerts",
        "com.mushroomsuprise.mycelian.templateaction",
        "com.mushroomsuprise.mycelian.connector",
        "com.mushroomsuprise.mycelian.gamegoal",
    ]);
    assert.equal(streamdeck.default.logger.level, "trace");
    assert.equal(streamdeck.default.connected, 1);
});

/* ---------------------------------------------------------------- game goal action */

function gameGoal(fetchRoutes) {
    const r = load("actions/game-goal", { fetch: makeFetch(fetchRoutes || []) });
    return { ...r, action: new r.exports.GameGoalAction() };
}

function goalAction(settings) {
    const a = fakeAction(settings);
    a.id = "key-1";
    a.alerts = 0;
    a.oks = 0;
    a.showAlert = function () { this.alerts++; return Promise.resolve(); };
    a.showOk = function () { this.oks++; return Promise.resolve(); };
    return a;
}

const GOAL = { id: "g1", name: "Get all endings", current: 2, target: 5, progress: 40, completed: false };

test("game goal: NOT SET without a goal, and a press then does nothing but alert", { skip }, async () => {
    const { action, fetch } = gameGoal();
    const a = goalAction();
    await action.onWillAppear(ev(a, {}));
    await action.onKeyDown(ev(a, {}));
    assert.deepEqual(a.titles, ["GOAL\nNOT SET", "GOAL\nNOT SET"]);
    assert.equal(a.alerts, 1);
    assert.equal(fetch.calls.length, 0);
});

test("game goal: shows the goal's count and keeps it current", { skip }, async () => {
    const { action, fetch, clock } = gameGoal([["/api/streamdeck/get_game_goals", { success: true, games: [{ goals: [GOAL] }] }]]);
    const a = goalAction({ goalId: "g1" });
    await action.onWillAppear(ev(a, { goalId: "g1", operation: "subtract", amount: "2", serverUrl: "10.0.0.2:6000" }));
    assert.equal(fetch.calls[0].url, "http://10.0.0.2:6000/api/streamdeck/get_game_goals?goalId=g1");
    assert.deepEqual(a.titles, ["Get all e…\n2/5\n−2"]);
    fetch.routes[0][1] = { success: true, games: [{ goals: [{ ...GOAL, current: 5, completed: true }] }] };
    clock.tick(15000);
    await flush();
    assert.equal(a.titles.at(-1), "Get all e…\n✓ 5/5\n+1");
    action.onWillDisappear(ev(a, {}));
    const n = fetch.calls.length;
    clock.tick(60000);
    await flush();
    assert.equal(fetch.calls.length, n, "no more refreshes once the key is gone");
});

test("game goal: a press posts the change and shows the new count", { skip }, async () => {
    const { action, fetch } = gameGoal([["/api/streamdeck/adjust_goal", { success: true, goal: { ...GOAL, current: 5, completed: true } }]]);
    const a = goalAction();
    await action.onKeyDown(ev(a, { goalId: "g1", operation: "add", amount: "3" }));
    assert.equal(fetch.calls[0].url, "http://127.0.0.1:5000/api/streamdeck/adjust_goal");
    assert.deepEqual(JSON.parse(fetch.calls[0].body), { goalId: "g1", operation: "add", amount: 3 });
    assert.equal(a.titles[0], "Get all e…\n✓ 5/5\n+3");
    assert.equal(a.oks, 1, "a finished goal flashes OK");
    await action.onKeyDown(ev(a, { goalId: "g1", amount: "nonsense" }));
    assert.deepEqual(JSON.parse(fetch.calls[1].body), { goalId: "g1", operation: "add", amount: 1 });
});

test("game goal: errors and removed goals", { skip }, async () => {
    const { action, fetch } = gameGoal([["/api/streamdeck/adjust_goal", { status: 400, body: { success: false, message: "auto" } }],
        ["/api/streamdeck/get_game_goals", { status: 404, body: { success: false, games: [] } }]]);
    const a = goalAction();
    await action.onKeyDown(ev(a, { goalId: "g1" }));
    assert.deepEqual(a.titles, ["GOAL\nERROR"]);
    assert.equal(a.alerts, 1);
    await action.onDidReceiveSettings(ev(a, { goalId: "g1", goalName: "Get all endings" }));
    assert.equal(a.titles.at(-1), "Get all e…\nGONE");
    fetch.routes.length = 0;
    fetch.on("/api/streamdeck/get_game_goals", new Error("offline"));
    await action.onDidReceiveSettings(ev(a, { goalId: "g1", goalName: "Endings", operation: "subtract" }));
    assert.equal(a.titles.at(-1), "Endings\n−1", "offline: the saved name and what a press does");
});

/* ---------------------------------------------------------------- connector action */

function connector(fetchRoutes) {
    const r = load("actions/connector-action", { fetch: makeFetch(fetchRoutes || []) });
    return { ...r, action: new r.exports.ConnectorAction() };
}

test("connector: title shows NOT SET without a connector and the (wrapped) name otherwise", { skip }, async () => {
    const { action } = connector();
    const a = fakeAction();
    await action.onWillAppear(ev(a, {}));
    await action.onWillAppear(ev(a, { connectorId: "c1" }));
    await action.onWillAppear(ev(a, { connectorId: "c1", connectorName: "Short" }));
    await action.onDidReceiveSettings(ev(a, { connectorId: "c1", connectorName: "A very long connector name" }));
    assert.deepEqual(a.titles, ["NOT SET", "Connector", "Short", "A very long\nconnector n…"]);
});

test("connector: updateButtonTitle reads settings from the action when none are given", { skip }, async () => {
    const { action } = connector();
    const a = fakeAction({ connectorId: "x", connectorName: "From SD" });
    await action.updateButtonTitle(a);
    assert.equal(a.settingsCalls, 1);
    assert.deepEqual(a.titles, ["From SD"]);
    const broken = fakeAction();
    broken.getSettings = () => Promise.reject(new Error("gone"));
    await action.updateButtonTitle(broken);
    assert.deepEqual(broken.titles, ["ERROR"]);
});

test("connector: key press without an id says NOT SET and makes no request", { skip }, async () => {
    const { action, fetch } = connector();
    const a = fakeAction();
    a.alerts = 0;
    a.showAlert = () => { a.alerts++; return Promise.resolve(); };
    await action.onKeyDown(ev(a, {}));
    assert.deepEqual(a.titles, ["NOT SET"]);
    assert.equal(a.alerts, 1);
    assert.equal(fetch.calls.length, 0);
});

test("connector: key press posts the id and shows Stream Deck's OK mark", { skip }, async () => {
    const { action, fetch } = connector([["/api/streamdeck/trigger_connector", { success: true }]]);
    const a = fakeAction();
    a.oks = 0;
    a.showOk = () => { a.oks++; return Promise.resolve(); };
    const settings = { connectorId: "abc", connectorName: "A connector name that is long", serverUrl: "10.0.0.2:6000" };
    await action.onKeyDown(ev(a, settings));
    assert.equal(fetch.calls.length, 1);
    assert.equal(fetch.calls[0].url, "http://10.0.0.2:6000/api/streamdeck/trigger_connector");
    assert.equal(fetch.calls[0].method, "POST");
    assert.deepEqual(JSON.parse(fetch.calls[0].body), { connectorId: "abc" });
    assert.equal(fetch.calls[0].init.headers["Content-Type"], "application/json");
    assert.deepEqual(a.titles, ["A connector\nname that i…"]);
    assert.equal(a.oks, 1);
});

test("connector: short default name works without showOk", { skip }, async () => {
    const { action } = connector([["trigger_connector", { success: true }]]);
    const a = fakeAction();
    await action.onKeyDown(ev(a, { connectorId: "abc" }));
    assert.deepEqual(a.titles, ["Connector"]);
});

for (const [label, reply, title] of [
    ["HTTP error", { status: 500, body: { success: false } }, "Connector\nERROR"],
    ["success false", { success: false, message: "nope" }, "Connector\nERROR"],
    ["success false without message", { success: false }, "Connector\nERROR"],
    ["not JSON", { status: 502, text: "<html>" }, "Connector\nERROR"],
    ["switched off", { status: 400, body: { success: false, reason: "disabled" } }, "Connector\nOFF"],
    ["deleted", { status: 404, body: { success: false, reason: "not_found" } }, "Connector\nGONE"],
    ["404 without reason", { status: 404, body: {} }, "Connector\nGONE"],
    ["not ready", { status: 503, body: { success: false, reason: "not_ready" } }, "Connector\nWAIT"],
    ["wrong trigger", { status: 400, body: { success: false, reason: "wrong_trigger" } }, "Connector\nNOT SD"],
    ["network failure", new Error("ECONNREFUSED"), "Connector\nERROR"],
]) {
    test("connector: " + label + " shows " + title.split("\n")[1] + ", alerts, then restores the name", { skip }, async () => {
        const { action, logs, clock } = connector([["trigger_connector", reply]]);
        const a = fakeAction();
        a.alerts = 0;
        a.showAlert = () => { a.alerts++; return Promise.resolve(); };
        await action.onKeyDown(ev(a, { connectorId: "abc" }));
        assert.deepEqual(a.titles, [title]);
        assert.equal(a.alerts, 1);
        assert.ok(logs.some(([k, msg]) => k === "error" && /Failed to trigger connector/.test(msg)));
        clock.tick(2500);
        await flush();
        assert.deepEqual(a.titles, [title, "Connector"]);
    });
}

test("connector: a 401 asks for the pairing code", { skip }, async () => {
    const { action } = connector([["trigger_connector", { status: 401, body: {} }]]);
    const a = fakeAction();
    await action.onKeyDown(ev(a, { connectorId: "abc" }));
    assert.deepEqual(a.titles, ["PAIR\nCODE?"]);
});

test("connector: appearing picks up a rename or a deleted connector", { skip }, async () => {
    const list = { success: true, connectors: [{ connector_id: "abc", name: "New name", enabled: false }] };
    const { action, fetch } = connector([["get_connectors", list]]);
    const a = fakeAction();
    a.saved = [];
    a.setSettings = (s) => { a.saved.push(s); return Promise.resolve(); };
    await action.onWillAppear(ev(a, { connectorId: "abc", connectorName: "Old name" }));
    assert.ok(fetch.calls[0].url.endsWith("/api/streamdeck/get_connectors?include_off=1"));
    assert.deepEqual(a.titles, ["Old name", "New name"]);
    assert.equal(a.saved[0].connectorName, "New name");
    fetch.routes.length = 0;
    fetch.on("get_connectors", { success: true, connectors: [] });
    await action.onWillAppear(ev(a, { connectorId: "abc", connectorName: "Old name" }));
    assert.equal(a.titles.at(-1), "Old name\nGONE");
    fetch.routes.length = 0;
    fetch.on("get_connectors", new Error("offline"));
    await action.onWillAppear(ev(a, { connectorId: "abc", connectorName: "Old name" }));
    assert.equal(a.titles.at(-1), "Old name", "offline: keeps the saved name");
});

test("connector: connectorTitle wraps on a space and ends long names with an ellipsis", { skip }, () => {
    const { exports: m } = load("actions/connector-action");
    assert.equal(m.connectorTitle(""), "Connector");
    assert.equal(m.connectorTitle("Twelve chars"), "Twelve chars");
    assert.equal(m.connectorTitle("Supercalifragilistic"), "Supercalifra\ngilistic");
    assert.equal(m.connectorTitle("Raid shoutout and scene"), "Raid\nshoutout an…");
});

/* ---------------------------------------------------------------- template action */

function templateAction(fetchRoutes) {
    const r = load("actions/template-action", { fetch: makeFetch(fetchRoutes || []) });
    return { ...r, action: new r.exports.TemplateAction() };
}

test("template action: titles truncate template and action names to 8 characters", { skip }, async () => {
    const { action } = templateAction();
    const a = fakeAction();
    await action.onWillAppear(ev(a, {}));
    await action.onWillAppear(ev(a, { selectedTemplate: "poll" }));
    await action.onWillAppear(ev(a, { selectedTemplate: "poll", selectedAction: "start" }));
    await action.onDidReceiveSettings(ev(a, { selectedTemplate: "subcounter", selectedAction: "increment_all" }));
    await action.onDidReceiveSettings(ev(a, { selectedTemplate: "12345678", selectedAction: "abcdefgh" }));
    assert.deepEqual(a.titles, ["TEMPLATE\nNOT SET", "TEMPLATE\nNOT SET", "poll\nstart", "subcount...\nincremen...", "12345678\nabcdefgh"]);
});

test("template action: updateButtonTitle falls back to getSettings and handles failures", { skip }, async () => {
    const { action } = templateAction();
    const a = fakeAction({ selectedTemplate: "t", selectedAction: "a" });
    await action.updateButtonTitle(a);
    assert.deepEqual(a.titles, ["t\na"]);
    const broken = fakeAction();
    broken.getSettings = () => Promise.reject(new Error("x"));
    await action.updateButtonTitle(broken);
    assert.deepEqual(broken.titles, ["TEMPLATE\nERROR"]);
});

test("template action: unconfigured key press says NOT SET without a request", { skip }, async () => {
    const { action, fetch } = templateAction();
    const a = fakeAction();
    await action.onKeyDown(ev(a, { selectedTemplate: "poll" }));
    assert.deepEqual(a.titles, ["TEMPLATE\nNOT SET"]);
    assert.equal(fetch.calls.length, 0);
});

test("template action: key press posts template, action and data then resets the title", { skip }, async () => {
    const { action, fetch, clock } = templateAction([["/api/streamdeck/template_action", { success: true }]]);
    const a = fakeAction();
    const settings = { selectedTemplate: "poll", selectedAction: "start", actionData: { seconds: 30 } };
    await action.onKeyDown(ev(a, settings));
    assert.equal(fetch.calls[0].url, "http://127.0.0.1:5000/api/streamdeck/template_action");
    assert.equal(fetch.calls[0].method, "POST");
    assert.deepEqual(JSON.parse(fetch.calls[0].body), { templateName: "poll", actionName: "start", actionData: { seconds: 30 } });
    assert.deepEqual(a.titles, ["poll\nstart\n✓"]);
    clock.tick(150);
    await flush();
    assert.deepEqual(a.titles, ["poll\nstart\n✓", "poll\nstart"]);
});

test("template action: missing actionData is sent as an empty object", { skip }, async () => {
    const { action, fetch } = templateAction([["template_action", { success: true }]]);
    await action.onKeyDown(ev(fakeAction(), { selectedTemplate: "t", selectedAction: "a", serverUrl: "h:1" }));
    assert.equal(fetch.calls[0].url, "http://h:1/api/streamdeck/template_action");
    assert.deepEqual(JSON.parse(fetch.calls[0].body).actionData, {});
});

for (const [label, reply, logged] of [
    ["HTTP error logs the body", { status: 404, text: "no such template" }, /no such template/],
    ["success false", { success: false, message: "bad action" }, /bad action/],
    ["success false without message", { success: false }, /Unknown error/],
    ["network failure", new Error("down"), /down/],
]) {
    test("template action: " + label + " shows TEMPLATE ERROR", { skip }, async () => {
        const { action, logs } = templateAction([["template_action", reply]]);
        const a = fakeAction();
        await action.onKeyDown(ev(a, { selectedTemplate: "t", selectedAction: "a" }));
        assert.deepEqual(a.titles, ["TEMPLATE\nERROR"]);
        assert.ok(logs.some(([k, msg]) => k === "error" && logged.test(msg)), JSON.stringify(logs));
    });
}

/* ---------------------------------------------------------------- toggle alerts */

function toggle(fetchRoutes) {
    const r = load("actions/toggle-alerts", { fetch: makeFetch(fetchRoutes || []) });
    return { ...r, action: new r.exports.ToggleAlerts() };
}
const status = (action, key) => action.keys.get(key.id)?.status;

test("toggle: appearing fetches the status, shows it and starts polling", { skip }, async () => {
    const { action, fetch, clock } = toggle([["get_pause_status", { paused: true, success: true }]]);
    const a = fakeAction();
    await action.onWillAppear(ev(a, { serverUrl: "h:7" }));
    assert.deepEqual(a.titles, ["TGL ALERTS\nPAUSED"]);
    assert.equal(fetch.calls[0].url, "http://h:7/api/streamdeck/get_pause_status");
    assert.equal(status(action, a), "PAUSED");
    assert.ok(action.keys.get(a.id).timer);
    assert.equal(clock.pending(), 1);
    // polling with an unchanged status does not retitle
    clock.tick(12000);
    await flush();
    assert.equal(fetch.calls.length, 2);
    assert.deepEqual(a.titles, ["TGL ALERTS\nPAUSED"]);
});

test("toggle: polling retitles only when the status changes", { skip }, async () => {
    let paused = false;
    const { action, clock } = toggle([["get_pause_status", () => ({ paused, success: true })]]);
    const a = fakeAction();
    await action.onWillAppear(ev(a, {}));
    assert.deepEqual(a.titles, ["TGL ALERTS\nACTIVE"]);
    paused = true;
    clock.tick(12000);
    await flush();
    assert.deepEqual(a.titles, ["TGL ALERTS\nACTIVE", "TGL ALERTS\nPAUSED"]);
});

test("toggle: a failed first status shows ERROR and polling keeps ERROR until the server answers", { skip }, async () => {
    let up = false;
    const { action, clock, logs } = toggle([["get_pause_status", () => (up ? { paused: false } : { status: 503 })]]);
    const a = fakeAction();
    await action.onWillAppear(ev(a, {}));
    assert.deepEqual(a.titles, ["TGL ALERTS\nERROR"]);
    assert.equal(status(action, a), "ERROR");
    clock.tick(12000);
    await flush();
    assert.deepEqual(a.titles, ["TGL ALERTS\nERROR", "TGL ALERTS\nERROR"]);
    // warning is not repeated while already in the error state
    assert.equal(logs.filter(([k]) => k === "warn").length, 0);
    up = true;
    clock.tick(12000);
    await flush();
    assert.deepEqual(a.titles.at(-1), "TGL ALERTS\nACTIVE");
});

test("toggle: polling error before any status sets ERROR and ignores setTitle failures", { skip }, async () => {
    const { action, logs } = toggle([["get_pause_status", new Error("down")]]);
    const a = fakeAction();
    a.setTitle = () => Promise.reject(new Error("deck gone"));
    await action.pollStatus({ host: "h", port: 1 }, a);
    assert.equal(status(action, a), "ERROR");
    assert.ok(logs.some(([k]) => k === "warn"));
});

test("toggle: repeated polling failures after ACTIVE show ERROR", { skip },
    async () => {
        let up = true;
        const { action, clock } = toggle([["get_pause_status", () => (up ? { paused: false } : new Error("down"))]]);
        const a = fakeAction();
        await action.onWillAppear(ev(a, {}));
        up = false;
        clock.tick(12000);
        await flush();
        assert.equal(a.titles.at(-1), "TGL ALERTS\nACTIVE", "one failed poll is not enough");
        for (let i = 0; i < 2; i++) { clock.tick(12000); await flush(); }
        assert.equal(a.titles.at(-1), "TGL ALERTS\nERROR");
    });

test("toggle: key press posts a toggle, shows the new status and restarts polling", { skip }, async () => {
    const { action, fetch, clock } = toggle([["toggle_alerts", { paused: true, success: true }], ["get_pause_status", { paused: true }]]);
    const a = fakeAction();
    await action.onKeyDown(ev(a, { serverUrl: "h:9" }));
    const post = fetch.calls.find((c) => c.url.endsWith("/api/streamdeck/toggle_alerts"));
    assert.equal(post.url, "http://h:9/api/streamdeck/toggle_alerts");
    assert.equal(post.method, "POST");
    assert.deepEqual(a.titles, ["TGL ALERTS\nPAUSED"]);
    assert.equal(status(action, a), "PAUSED");
    assert.equal(clock.pending(), 1);
    const first = action.keys.get(a.id).timer;
    await action.onKeyDown(ev(a, {}));
    assert.notEqual(action.keys.get(a.id).timer, first, "polling restarted");
    assert.equal(clock.pending(), 1, "old timer cleared");
});

test("toggle: failed key press shows ERROR", { skip }, async () => {
    const { action } = toggle([["toggle_alerts", { status: 500 }]]);
    const a = fakeAction();
    await action.onKeyDown(ev(a, {}));
    assert.deepEqual(a.titles, ["TGL ALERTS\nERROR"]);
});

test("toggle: after a failed press the next poll that works puts the status back", { skip }, async () => {
    const { action, clock } = toggle([["toggle_alerts", new Error("restarting")], ["get_pause_status", { paused: false }]]);
    const a = fakeAction();
    await action.onWillAppear(ev(a, {}));
    await action.onKeyDown(ev(a, {}));
    assert.equal(a.titles.at(-1), "TGL ALERTS\nERROR");
    clock.tick(12000);
    await flush();
    assert.equal(a.titles.at(-1), "TGL ALERTS\nACTIVE");
});

test("toggle: every visible key is kept up to date, each from its own server", { skip }, async () => {
    const paused = { one: false, two: false };
    const { action, clock } = toggle([["get_pause_status", (url) => ({ paused: url.includes("//one:") ? paused.one : paused.two })]]);
    const a = Object.assign(fakeAction(), { id: "a" });
    const b = Object.assign(fakeAction(), { id: "b" });
    await action.onWillAppear(ev(a, { serverUrl: "one:1" }));
    await action.onWillAppear(ev(b, { serverUrl: "two:2" }));
    paused.one = true;
    clock.tick(12000);
    await flush();
    assert.deepEqual([a.titles.at(-1), b.titles.at(-1)], ["TGL ALERTS\nPAUSED", "TGL ALERTS\nACTIVE"]);
    await action.onWillDisappear(ev(b, {}));
    paused.one = false;
    clock.tick(12000);
    await flush();
    assert.equal(a.titles.at(-1), "TGL ALERTS\nACTIVE", "the other key going away changes nothing");
    assert.equal(clock.pending(), 1);
});

test("toggle: disappearing stops polling; stopping twice is harmless", { skip }, async () => {
    const { action, clock, logs } = toggle([["get_pause_status", { paused: false }]]);
    await action.onWillAppear(ev(fakeAction(), {}));
    assert.equal(clock.pending(), 1);
    await action.onWillDisappear(ev(fakeAction(), {}));
    assert.equal(clock.pending(), 0);
    action.stopPolling();
    assert.equal(logs.filter(([, m]) => m === "Stopped status polling").length, 1);
});

test("toggle: new settings restart polling against the new server", { skip }, async () => {
    const { action, fetch, clock } = toggle([["get_pause_status", { paused: false }]]);
    const a = fakeAction();
    await action.onDidReceiveSettings(ev(a, { serverUrl: "new:1" }));
    assert.equal(fetch.calls[0].url, "http://new:1/api/streamdeck/get_pause_status");
    assert.deepEqual(a.titles, ["TGL ALERTS\nACTIVE"]);
    clock.tick(12000);
    await flush();
    assert.equal(fetch.calls[1].url, "http://new:1/api/streamdeck/get_pause_status");
});

test("toggle: forcePaused skips the request", { skip }, async () => {
    const { action, fetch } = toggle();
    const a = fakeAction();
    await action.updateButtonTitle(ev(a, {}), true);
    await action.updateButtonTitle(ev(a, {}), false);
    assert.deepEqual(a.titles, ["TGL ALERTS\nPAUSED", "TGL ALERTS\nACTIVE"]);
    assert.equal(fetch.calls.length, 0);
});

/* ---------------------------------------------------------------- built bundle */

test("built bin/plugin.js bundles every action UUID from the sources", () => {
    const uuids = [];
    for (const f of fs.readdirSync(path.join(SRC, "actions"))) {
        const m = /UUID:\s*"([^"]+)"/.exec(fs.readFileSync(path.join(SRC, "actions", f), "utf8"));
        if (m) { uuids.push(m[1]); }
    }
    assert.equal(uuids.length, 4);
    for (const dir of [path.join(PLUGIN, "com.mushroomsuprise.mycelian.sdPlugin"), path.join(ROOT, "sd_plugin", "com.mushroomsuprise.mycelian.sdPlugin")]) {
        const bundle = fs.readFileSync(path.join(dir, "bin", "plugin.js"), "utf8");
        for (const u of uuids) { assert.ok(bundle.includes(u), dir + " lacks " + u); }
        assert.ok(bundle.includes("/api/streamdeck/toggle_alerts"));
        assert.ok(bundle.includes("/api/streamdeck/trigger_connector"));
        assert.ok(bundle.includes("/api/streamdeck/template_action"));
        assert.ok(bundle.includes("/api/streamdeck/adjust_goal"));
        assert.ok(bundle.includes("/api/streamdeck/get_game_goals"));
        assert.match(bundle, /^import /, "ES module bundle (bin/package.json says type: module)");
        assert.equal(JSON.parse(fs.readFileSync(path.join(dir, "bin", "package.json"), "utf8")).type, "module");
    }
});

/* ---------------------------------------------------------------- settings pages */

// Runs a settings page's own scripts and mycelian-pi.js. The sdpi fields work like those of
// sdpi-components v4: empty until Stream Deck has sent the settings, they fire "valuechange" (never
// "change"), and each changed field saves the settings as a whole. There is no $SD.
async function openPage(page, saved, answers) {
    const ui = path.join(PLUGIN, "com.mushroomsuprise.mycelian.sdPlugin", "ui");
    const src = fs.readFileSync(path.join(ui, page), "utf8");
    const clock = new FakeClock();
    const out = { clock, saves: [], requests: [], byId: {}, fields: {} };
    const subs = { settings: [], messages: [] };
    let store = null;
    const el = (tag) => ({
        tag, style: {}, dataset: {}, options: [], children: [], listeners: {}, _value: "",
        classList: { add() {}, remove() {} },
        addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
        fire(t) { for (const f of this.listeners[t] || []) { f.call(this); } },
        appendChild(c) { this.children.push(c); if (c.tag === "option") { this.options.push(c); } },
        set innerHTML(v) { this.children = []; this.options = []; this._value = ""; },
        set value(v) { this._value = this.tag === "select" && !this.options.some((o) => o.value === v) ? "" : v; },
        get value() { return this._value; },
        get selectedIndex() { return this.options.findIndex((o) => o.value === this._value); },
    });
    const sdpiField = (setting) => {
        const f = el("sdpi-textfield");
        Object.defineProperty(f, "value", {
            get() { return f._value; },
            set(v) {
                if (v === f._value) { return; }
                f._value = v;
                f.fire("valuechange");
                if (store && store[setting] !== v) { store[setting] = v; out.saves.push(structuredClone({ ...store })); }
            },
        });
        f._value = undefined;
        out.fields[setting] = f;
        return f;
    };
    for (const [tag, name] of [...src.matchAll(/<([\w-]+)[^>]*>/g)]) {
        const attr = (a) => (new RegExp("\\b" + a + '="([^"]*)"').exec(tag) || [])[1];
        const node = name === "sdpi-textfield" && !/ global/.test(tag) ? sdpiField(attr("setting")) : el(name);
        if (attr("id")) { out.byId[attr("id")] = node; }
    }
    let ready;
    const document = {
        getElementById: (id) => out.byId[id] || null,
        querySelector: (q) => out.fields[/setting="(\w+)"/.exec(q)[1]] || null,
        createElement: el, head: el("head"),
        addEventListener: (t, f) => { ready = f; },
    };
    const client = {
        getSettings() { return opened.then(() => ({ settings: structuredClone(saved) })); },
        setSettings(s) { out.saves.push(JSON.parse(JSON.stringify(s))); },
        didReceiveSettings: { subscribe: (f) => subs.settings.push(f) },
        sendToPropertyInspector: { subscribe: (f) => subs.messages.push(f) },
        send(_event, msg) {
            out.requests.push(msg.serverUrl + msg.path);
            const data = Object.entries(answers).find(([p]) => msg.path.includes(p))?.[1] || { success: true };
            for (const f of subs.messages) { f({ payload: { event: "mycelianFetchResult", id: msg.id, ok: true, status: 200, data } }); }
        },
    };
    let connect;
    const opened = new Promise((resolve) => { connect = resolve; });
    const ctx = { document, console, Event: class {}, SDPIComponents: { streamDeckClient: client },
        setTimeout: (f, ms) => clock.setTimeout(f, ms), clearTimeout: (id) => clock.clear(id) };
    ctx.window = ctx;
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(ui, "mycelian-pi.js"), "utf8"), ctx);
    for (const m of src.matchAll(/<script>([\s\S]*?)<\/script>/g)) { vm.runInContext(m[1], ctx); }
    ready();
    await flush();
    store = structuredClone(saved);  // Stream Deck connects: the library fills its fields
    for (const [k, f] of Object.entries(out.fields)) { f.value = store[k]; }
    connect();
    await flush();
    clock.tick(5000);
    await flush();
    return out;
}

const TEMPLATE_KEY = { serverUrl: "192.168.1.5:5000", selectedTemplate: "counter", selectedAction: "add", resolvedEvent: "counter_add" };
const TEMPLATES = { get_template_actions: { success: true, actions: [
    { template_name: "counter", action_key: "add", action_name: "Add", event: "counter_add", default_data: { amount: 1 } },
    { template_name: "poll", action_key: "show", action_name: "Show", event: "poll_show", default_data: {} }] } };
const shownParams = (p) => p.byId["action-config"].children.map((row) => row.children[1].value);

for (const actionData of [{ amount: 5 }, '{"amount": 5}']) {
    test(`template action page shows the saved key and changes nothing (parameters as ${typeof actionData})`, async () => {
        const p = await openPage("template-action.html", { ...TEMPLATE_KEY, actionData }, TEMPLATES);
        assert.equal(p.byId["template-select"].value, "counter");
        assert.equal(p.byId["action-select"].value, "add");
        assert.deepEqual(shownParams(p), [5]);
        assert.equal(p.fields.serverUrl.value, "192.168.1.5:5000");
        assert.ok(p.requests.length && p.requests.every((r) => r.startsWith("192.168.1.5:5000/")), p.requests.join());
        assert.deepEqual(p.saves, []);
    });
}

test("template action page saves a changed parameter next to the server address", async () => {
    const p = await openPage("template-action.html", { ...TEMPLATE_KEY, actionData: { amount: 5 } }, TEMPLATES);
    const input = p.byId["action-config"].children[0].children[1];
    input.value = "7";
    input.fire("input");
    assert.deepEqual(p.saves.at(-1), { ...TEMPLATE_KEY, actionData: { amount: 7 } });
});

test("template action page uses a newly typed server address", async () => {
    const p = await openPage("template-action.html", { ...TEMPLATE_KEY, actionData: { amount: 5 } }, TEMPLATES);
    p.requests.length = 0;
    p.fields.serverUrl.value = "10.0.0.9:5000";
    p.clock.tick(1000);
    await flush();
    assert.ok(p.requests.length && p.requests.every((r) => r.startsWith("10.0.0.9:5000/")), p.requests.join());
    assert.deepEqual(p.saves.at(-1), { ...TEMPLATE_KEY, serverUrl: "10.0.0.9:5000", actionData: { amount: 5 } });
});

test("game goal page shows the saved game and goal", async () => {
    const saved = { serverUrl: "192.168.1.5:5000", gameKey: "g1", gameTitle: "Game", goalId: "7", goalName: "Endings" };
    const games = [{ key: "g1", title: "Game", platform_label: "PC", goals: [{ id: "7", name: "Endings", current: 2, target: 5 }] }];
    const p = await openPage("game-goal.html", saved, { get_game_goals: { success: true, games } });
    assert.equal(p.byId["game-select"].value, "g1");
    assert.equal(p.byId["goal-select"].value, "7");
    assert.deepEqual(p.requests, ["192.168.1.5:5000/api/streamdeck/get_game_goals"]);
    assert.deepEqual(p.saves, []);
});

test("connector page tests and loads from a newly typed server address", async () => {
    const saved = { serverUrl: "192.168.1.5:5000", connectorId: "c1", connectorName: "Scene" };
    const p = await openPage("connector-action.html", saved, { get_connectors: { success: true, connectors: [{ connector_id: "c1", name: "Scene" }] } });
    assert.equal(p.byId["connector-select"].value, "c1");
    p.requests.length = 0;
    p.fields.serverUrl.value = "10.0.0.9:5000";
    p.byId["test-connection"].fire("click");
    p.clock.tick(1000);
    await flush();
    assert.ok(p.requests.length >= 2 && p.requests.every((r) => r.startsWith("10.0.0.9:5000/")), p.requests.join());
});

/* ---------------------------------------------------------------- pairing */

test("mycelianFetch sends the pairing code, the typed code wins over the file", { skip }, async () => {
    const { exports: http, fetch } = load("lib/mycelian-http", { fetch: makeFetch([["get_pause_status", { paused: false }]]) });
    const server = { host: "h", port: 1 };
    await http.mycelianFetch(server, "/api/streamdeck/get_pause_status");
    assert.equal(fetch.calls[0].init.headers[http.PAIRING_HEADER], undefined, "no header without a code");
    http.setFilePairingCode("FILE-CODE");
    await http.mycelianFetch(server, "/api/streamdeck/get_pause_status", { headers: { "Content-Type": "application/json" } });
    assert.equal(fetch.calls[1].init.headers[http.PAIRING_HEADER], "FILE-CODE");
    assert.equal(fetch.calls[1].init.headers["Content-Type"], "application/json");
    http.setTypedPairingCode("  TYPE-CODE ");
    await http.mycelianFetch(server, "/api/streamdeck/get_pause_status");
    assert.equal(fetch.calls[2].init.headers[http.PAIRING_HEADER], "TYPE-CODE");
    http.setTypedPairingCode("");
    assert.equal(http.pairingCode(), "FILE-CODE");
});

test("a 401 from Mycelian becomes a PairingError and a PAIR title", { skip }, async () => {
    const { exports: http } = load("lib/mycelian-http", { fetch: makeFetch([["trigger", { status: 401, body: {} }]]) });
    await assert.rejects(() => http.mycelianFetch({ host: "h", port: 1 }, "/api/streamdeck/trigger_connector"),
        (err) => err.name === "PairingError");
    assert.equal(http.titleForError(new http.PairingError(), "ERROR"), "PAIR\nCODE?");
    assert.equal(http.titleForError(new Error("x"), "ERROR"), "ERROR");
});

test("settings-page relay only reaches Stream Deck routes and reports pairing", { skip }, async () => {
    const fetch = makeFetch([
        ["get_connectors", { success: true, connectors: [{ connector_id: "a" }] }],
        ["get_game_goals", { status: 401, body: {} }],
    ]);
    const { exports: relay } = load("lib/pi-relay", { fetch });
    assert.equal(relay.isPiFetchRequest({ event: "mycelianFetch", id: 1, path: "/x" }), true);
    assert.equal(relay.isPiFetchRequest({ event: "other", path: "/x" }), false);
    const blocked = await relay.runPiFetch({ event: "mycelianFetch", id: 1, path: "/api/spore-studio/save" });
    assert.equal(blocked.status, 400);
    assert.equal(fetch.calls.length, 0);
    const ok = await relay.runPiFetch({ event: "mycelianFetch", id: 2, serverUrl: "10.0.0.5:5000", path: "/api/streamdeck/get_connectors" });
    assert.equal(ok.ok, true);
    assert.equal(ok.id, 2);
    assert.equal(ok.data.connectors[0].connector_id, "a");
    assert.equal(fetch.calls[0].url, "http://10.0.0.5:5000/api/streamdeck/get_connectors");
    const pair = await relay.runPiFetch({ event: "mycelianFetch", id: 3, path: "/api/streamdeck/get_game_goals" });
    assert.equal(pair.pairing, true);
    assert.equal(pair.status, 401);
});
