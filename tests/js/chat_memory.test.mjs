// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// assets/default_assets/chat_memory.js by itself. What the two overlays do with it is in
// chat_page.test.mjs and kit_chat_box.test.mjs.

import test from "node:test";
import assert from "node:assert/strict";
import { loadScript, makeIo, makeWindow, plain } from "./helpers/env.mjs";

const KEY = "mycelian_chat_memory:k";

function open({ url = "http://127.0.0.1:5000/chat", stored = null, waits = [] } = {}) {
    const win = makeWindow({ url });
    loadScript(win, "assets/default_assets/chat_memory.js", { expose: false });
    if (stored) { win.localStorage.setItem(KEY, typeof stored === "string" ? stored : JSON.stringify(stored)); }
    const socket = makeIo()("http://x"), shown = [];
    const memory = win.MycelianChatMemory({ socket, key: "k", waits, read: () => shown.slice(), show: (line) => { if (line.data === "bad") { throw new Error("x"); } shown.push(line); } });
    return { win, socket, memory, shown, clock: win.__clock,
        answer: (more = {}) => socket._recv("chat_session", { session: "b", sessions: ["a", "b"], removed: [], ...more }),
        saved: () => JSON.parse(win.localStorage.getItem(KEY)), texts: () => shown.map((l) => l.data) };
}
const line = (data, at) => ({ event: "line", data, at });

test("old lines come first, in order with the removals, then what waited", () => {
    const p = open({ stored: { session: "a", lines: [line("one", 1), line("bad", 2), line("two", 3)] }, waits: ["emotes"] });
    p.memory.ready("emotes");
    p.socket.connect();
    p.memory.live(() => p.shown.push(line("new", 9)));
    assert.deepEqual(p.texts(), []);
    p.answer({ removed: [{ event: "clear-chat", data: "gone", age_s: 0 }] });
    assert.deepEqual(p.texts(), ["one", "two", "gone", "new"], "one that fails doesn't stop the others");
    p.clock.tick(1100);
    assert.equal(p.saved().session, "b");
});

test("nothing is stored before Mycelian has named the session", () => {
    const p = open();
    p.shown.push(line("x", 1)); p.memory.changed(); p.clock.tick(5000);
    assert.equal(p.win.localStorage.getItem(KEY), null);
});

test("damaged storage counts as empty", () => {
    for (const stored of ["{", "5", '{"session":"a"}', '{"session":"a","lines":[null]}']) {
        const p = open({ stored });
        p.socket.connect(); p.answer();
        assert.deepEqual(p.texts(), []);
    }
});

test("when the storage is full the newest half is kept", () => {
    const p = open();
    p.socket.connect(); p.answer();
    const real = p.win.localStorage.setItem.bind(p.win.localStorage);
    p.win.localStorage.setItem = (k, v) => { if (v.length > 200) { throw new Error("QuotaExceededError"); } real(k, v); };
    for (let i = 0; i < 16; i++) { p.shown.push(line("m" + i, i)); }
    p.memory.changed(); p.clock.tick(1100);
    const kept = p.saved().lines.map((l) => l.data);
    assert.ok(kept.length >= 2 && kept.at(-1) === "m15", kept.join());
});

test("previews and the Scenes canvas remember nothing and ask nothing", () => {
    for (const query of ["?__preview_token=t", "?a=1&mycelian_pretend=1"]) {
        const p = open({ url: "http://127.0.0.1:5000/chat" + query, stored: { session: "a", lines: [line("x", 1)] } });
        p.socket.connect(); p.memory.changed(); p.clock.tick(5000);
        let ran = false;
        p.memory.live(() => { ran = true; });
        assert.ok(ran);
        assert.deepEqual(plain(p.socket.emitted), []);
        assert.equal(p.saved().lines.length, 1);
    }
});
