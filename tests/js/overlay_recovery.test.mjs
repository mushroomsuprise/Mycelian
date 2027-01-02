// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/overlay_recovery.js: service filtering, recovery callbacks, socket option
// merging, hello on (re)connect, logger attach, chat banner requests, and load order with alert_queue.js.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, makeIo, plain } from "./helpers/env.mjs";

const FILE = "assets/default_assets/overlay_recovery.js";

function setup(url = "http://127.0.0.1:5000/chat") {
    const win = makeWindow({ url });
    const { internals: I } = loadScript(win, FILE, { expose: true });
    return { win, O: win.MycelianOverlay, I };
}

test("matchesService: no filter, no service and global services always match", () => {
    const { I } = setup();
    assert.equal(I.matchesService({ service: "twitch" }, null), true);
    assert.equal(I.matchesService({ service: "twitch" }, []), true);
    assert.equal(I.matchesService(null, ["twitch"]), true);
    assert.equal(I.matchesService({}, ["twitch"]), true);
    assert.equal(I.matchesService({ service: "internet" }, ["twitch"]), true);
    assert.equal(I.matchesService({ service: "web_engine" }, ["twitch"]), true);
    assert.equal(I.matchesService({ service: "twitch" }, ["twitch", "obs"]), true);
    assert.equal(I.matchesService({ service: "spotify" }, ["twitch"]), false);
});

test("mergeSocketOptions starts from the defaults and lets callers override", () => {
    const { I } = setup();
    const defaults = { reconnection: true, reconnectionDelay: 1000, reconnectionDelayMax: 2000, timeout: 20000, transports: ["websocket", "polling"] };
    assert.deepEqual(plain(I.mergeSocketOptions()), defaults);
    assert.deepEqual(plain(I.mergeSocketOptions({})), defaults);
    const merged = plain(I.mergeSocketOptions({ socketOptions: { timeout: 5, query: { a: 1 } } }));
    assert.deepEqual(merged, { ...defaults, timeout: 5, query: { a: 1 } });
    // defaults are not mutated
    assert.equal(I.DEFAULT_SOCKET_OPTS.timeout, 20000);
});

test("a preview page passes its preview token in the socket handshake (not via the shared cookie)", () => {
    const { I } = setup("http://127.0.0.1:5000/giveaway?__preview_token=ss-ab%2Bc&_cb=1");
    assert.equal(I.previewTokenFromUrl(), "ss-ab+c");
    assert.deepEqual(plain(I.mergeSocketOptions()).query, { __preview_token: "ss-ab+c" });
    // A caller's own query wins; a normal overlay (no token) sends none.
    assert.deepEqual(plain(I.mergeSocketOptions({ socketOptions: { query: { a: 1 } } })).query, { a: 1 });
    const plainPage = setup("http://127.0.0.1:5000/giveaway");
    assert.equal(plain(plainPage.I.mergeSocketOptions()).query, undefined);
});

test("a page that only pretends says so in the socket handshake", () => {
    const { I } = setup("http://127.0.0.1:5000/chat?mycelian_embed=1&mycelian_pretend=1&mycelian_volume=50");
    assert.deepEqual(plain(I.mergeSocketOptions()).query, { mycelian_pretend: "1" });
    assert.deepEqual(plain(I.mergeSocketOptions({ socketOptions: { query: { a: 1 } } })).query, { a: 1, mycelian_pretend: "1" });
    assert.equal(plain(setup("http://127.0.0.1:5000/chat?mycelian_pretend=10").I.mergeSocketOptions()).query, undefined);
});

test("runSporeRecovery calls the spore runtime hooks when present", () => {
    const { O, win } = setup();
    const calls = [];
    O.runSporeRecovery();
    win.sporeLoadStatsCache = () => calls.push("stats");
    O.runSporeRecovery();
    win.sporeRefreshAllDataDisplays = () => calls.push("displays");
    O.runSporeRecovery();
    assert.deepEqual(calls, ["stats", "stats", "displays"]);
});

test("runSporeRecovery swallows hook errors with a warning", () => {
    const { O, win } = setup();
    win.sporeLoadStatsCache = () => { throw new Error("x"); };
    assert.doesNotThrow(() => O.runSporeRecovery());
    assert.ok(win.__console.some(([k, a]) => k === "warn" && /spore refresh failed/.test(a[0])));
    win.console = { warn() { throw new Error("console broken"); } };
    assert.doesNotThrow(() => O.runSporeRecovery());
});

test("connect requires Socket.IO", () => {
    const { O, win } = setup();
    win.io = undefined;
    assert.throws(() => O.connect("u"), /Socket.IO client \(io\) is not loaded/);
});

test("connect merges options, installs handlers and attaches the template logger", () => {
    const { O, win } = setup("http://h/chat");
    const attached = [];
    win.MycelianLog = { attachSocket: (s) => attached.push(s) };
    const s = O.connect("http://h", { socketOptions: { timeout: 1 } });
    assert.equal(s.url, "http://h");
    assert.equal(s.opts.timeout, 1);
    assert.equal(s.opts.reconnection, true);
    assert.deepEqual(attached, [s]);
    assert.ok(s._handlers.has("overlay-recovery"));
    assert.ok(s._handlers.has("connect"));
    assert.ok(s._handlers.has("disconnect"));
    win.MycelianLog = { attachSocket: "nope" };
    assert.doesNotThrow(() => O.connect("u2"));
    assert.equal(O.connect("u3", null).url, "u3");
});

test("connect says hello with the page path on every connect and calls onConnect", () => {
    const { O, win } = setup("http://h/boo%20chat");
    let connects = 0;
    const s = O.connect("u", { onConnect: () => connects++ });
    s.connect();
    s.connect();
    assert.deepEqual(plain(s.emitted), [["overlay_hello", { path: "/boo%20chat" }], ["overlay_hello", { path: "/boo%20chat" }]]);
    assert.equal(connects, 2);
    win.location = null;
    s.connect();
    assert.deepEqual(plain(s.emitted[2]), ["overlay_hello", { path: "" }]);
});

test("installHandlers says hello at once for an already connected socket", () => {
    const { O, win } = setup("http://h/title");
    const s = makeIo()("u");
    s.connected = true;
    assert.equal(O.installHandlers(s), s);
    assert.deepEqual(plain(s.emitted), [["overlay_hello", { path: "/title" }]]);
    win.location = undefined;
    const s2 = makeIo()("u");
    s2.connected = true;
    O.installHandlers(s2, {});
    assert.deepEqual(plain(s2.emitted), [["overlay_hello", { path: "" }]]);
});

test("hello emit failures are swallowed", () => {
    const { O } = setup();
    const s = makeIo()("u");
    s.connected = true;
    s.emit = () => { throw new Error("closed"); };
    assert.doesNotThrow(() => O.installHandlers(s));
    assert.doesNotThrow(() => s._recv("connect"));
});

test("installHandlers ignores missing or handler-less sockets", () => {
    const { O } = setup();
    assert.equal(O.installHandlers(null), null);
    const odd = { emit() {} };
    assert.equal(O.installHandlers(odd), odd);
});

test("overlay-recovery runs the spore refresh then options.onRecovery (not the global hook)", () => {
    const { O, win } = setup();
    const calls = [];
    win.sporeLoadStatsCache = () => calls.push("stats");
    win.onMycelianOverlayRecovery = (d) => calls.push(["global", d.service]);
    const s = O.installHandlers(makeIo()("u"), { services: ["twitch"], onRecovery: (d) => calls.push(["opt", d.service]) });
    s._recv("overlay-recovery", { service: "twitch" });
    s._recv("overlay-recovery", { service: "spotify" });
    assert.deepEqual(calls, ["stats", ["opt", "twitch"]]);
    assert.ok(win.__console.some(([k, a]) => k === "log" && a[0] === "[overlay-recovery] sync"));
});

test("overlay-recovery falls back to window.onMycelianOverlayRecovery", () => {
    const { O, win } = setup();
    const got = [];
    const s = O.installHandlers(makeIo()("u"));
    s._recv("overlay-recovery", { service: "obs" });
    win.onMycelianOverlayRecovery = (d) => got.push(d.service);
    s._recv("overlay-recovery", { service: "obs" });
    assert.deepEqual(got, ["obs"]);
    win.console = { log() { throw new Error("no console"); }, warn() {} };
    s._recv("overlay-recovery", { service: "obs" });
    assert.deepEqual(got, ["obs", "obs"]);
});

test("disconnect calls onDisconnect with the reason", () => {
    const { O } = setup();
    const reasons = [];
    const s = O.installHandlers(makeIo()("u"), { onDisconnect: (r) => reasons.push(r) });
    s._recv("disconnect", "transport close");
    O.installHandlers(makeIo()("u"))._recv("disconnect", "x");
    assert.deepEqual(reasons, ["transport close"]);
});

test("requestChatBanner emits the payload (or {}) only on real sockets", () => {
    const { O } = setup();
    const s = makeIo()("u");
    O.requestChatBanner(s, { id: 1 });
    O.requestChatBanner(s);
    O.requestChatBanner(null, {});
    O.requestChatBanner({}, {});
    assert.deepEqual(plain(s.emitted), [["chat_banner_request", { id: 1 }], ["chat_banner_request", {}]]);
});

test("loaded before alert_queue.js, connect() gets the handshake guard", () => {
    const win = makeWindow({ url: "http://h/follow" });
    loadScript(win, FILE);
    loadScript(win, "assets/default_assets/alert_queue.js");
    const s = win.MycelianOverlay.connect("u");
    assert.equal(s.__mycelianHandshakeGuarded, true);
    assert.ok(win.MycelianOverlay.alertQueue);
    s.emit("alert_complete", { queue_seq: 1 });
    assert.equal(s.emitted.length, 0, "spectator route must not emit handshake events");
});

test("exports the public API", () => {
    const { O } = setup();
    assert.deepEqual(Object.keys(O).sort(), ["connect", "installHandlers", "reloadWhenIdle", "requestChatBanner", "runSporeRecovery"]);
});

test("hello reports the page revision and whether the page is inside a container", () => {
    const { O, win } = setup("http://h/alerts");
    win.__MYCELIAN_REV__ = { html: "h1", config: "c1" };
    const s = O.connect("u");
    s.connect();
    assert.deepEqual(plain(s.emitted[0]), ["overlay_hello", { path: "/alerts", html: "h1", config: "c1" }]);
    win.top = {};
    s.connect();
    assert.equal(s.emitted[1][1].embed, true);
});

function timed(url) {
    const ctx = setup(url);
    const timers = [];
    ctx.win.setTimeout = (fn, ms) => { timers.push({ fn, ms }); return timers.length; };
    ctx.reloads = [];
    ctx.win.location.reload = () => ctx.reloads.push(1);
    const store = new Map();
    Object.defineProperty(ctx.win, "sessionStorage", { configurable: true, value: { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, v) } });
    ctx.run = () => timers.splice(0).forEach((t) => t.fn());
    ctx.timers = timers;
    return ctx;
}

test("only a reconnect runs recovery, and Mycelian's startup message right after is skipped", () => {
    const { O, run } = timed();
    const got = [];
    const s = O.connect("u", { onRecovery: (d) => got.push(d.reason) });
    s.connect();
    run();
    assert.deepEqual(got, []);
    s._recv("disconnect", "transport close");
    s.connect();
    run();
    s._recv("overlay-recovery", { service: "web_engine", reason: "startup" });
    assert.deepEqual(got, ["reconnect"]);
    s._recv("overlay-recovery", { service: "internet", reason: "restored" });
    assert.deepEqual(got, ["reconnect", "restored"]);
});

test("a socket the server closed is opened again", () => {
    const { O, run, timers } = timed();
    const s = O.connect("u");
    let opened = 0;
    s.connect = () => { opened++; };
    s._recv("disconnect", "transport close");
    assert.equal(timers.length, 0, "Socket.IO retries this one by itself");
    s._recv("disconnect", "io server disconnect");
    run();
    assert.equal(opened, 1);
});

test("overlay_reload reloads once per revision and ignores the one already shown", () => {
    const { O, win, run, reloads } = timed();
    win.__MYCELIAN_REV__ = { html: "h1", config: "c1" };
    const s = O.connect("u");
    s._recv("overlay_reload", { rev: "h1" });
    s._recv("overlay_reload", {});
    run();
    assert.equal(reloads.length, 0);
    s._recv("overlay_reload", { rev: "h2" });
    s._recv("overlay_reload", { rev: "h2" });
    run();
    s._recv("overlay_reload", { rev: "h2" });
    run();
    assert.equal(reloads.length, 1, "no reload loop");
    s._recv("overlay_reload", { rev: "h3" });
    run();
    assert.equal(reloads.length, 2);
});

test("a reload waits for a playing alert, and previews never reload", () => {
    const { O, win, run, reloads } = timed();
    const s = O.connect("u");
    O.busy = true;
    s._recv("overlay_reload", { rev: "h2" });
    run();
    run();
    assert.equal(reloads.length, 0);
    O.busy = false;
    run();
    assert.equal(reloads.length, 1);
    const preview = timed("http://h/chat?__preview_token=t");
    preview.O.connect("u")._recv("overlay_reload", { rev: "h2" });
    preview.run();
    assert.equal(preview.reloads.length, 0);
    assert.ok(win);
});

test("a scene waits for an alert playing in one of its templates", () => {
    const { O, win, run, reloads } = timed();
    win.document.body.innerHTML = '<iframe id="web"></iframe><iframe id="alerts"></iframe>';
    const other = win.document.getElementById("web");
    Object.defineProperty(other, "contentWindow", { get() { throw new Error("another website"); } });
    const child = { MycelianOverlay: { busy: true } };
    win.document.getElementById("alerts").contentWindow = child;
    O.connect("u")._recv("overlay_reload", { rev: "h2" });
    run();
    assert.equal(reloads.length, 0);
    child.MycelianOverlay.busy = false;
    run();
    assert.equal(reloads.length, 1);
});

test("a settings event for this page updates the revision it reports", () => {
    const { O, win } = setup("http://h/Chat.html");
    win.__MYCELIAN_REV__ = { html: "h1", config: "c1" };
    const s = O.connect("u");
    s._recv("template_config_updated", { template: "alerts", config_rev: "zz" });
    assert.equal(win.__MYCELIAN_REV__.config, "c1");
    s._recv("template_config_updated", { template: "chat", config_rev: "c2" });
    assert.equal(win.__MYCELIAN_REV__.config, "c2");
});
