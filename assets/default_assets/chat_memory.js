/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * The memory of a chat overlay (the chat overlay and Spore Studio's Chat box).
 *
 * OBS loads a browser source again on Refresh or when its scene comes back, and the page starts
 * empty. So the page keeps what it shows in the browser's own storage and puts it back. Mycelian
 * stores no messages: it only says whether this is still the same session (it ends once Mycelian
 * and OBS have both been closed, see modules/chat_session.py) and what moderators removed meanwhile.
 *
 * MycelianChatMemory({
 *   socket, key,            key: where in the storage, one per overlay or block
 *   read(),                 what is on screen now, oldest first: [{ event, data, at }]
 *   show(line),             put one of those back, or do a removal { event, data, at } again
 *   waits                   names to wait for before that, such as emotes; see ready()
 * }) gives:
 *   live(fn)                runs fn now, or after the old lines are back
 *   changed()               something on screen changed
 *   ready(name)             one of `waits` is there, or won't come
 */
(function (root) {
    "use strict";
    if (!root) { return; }

    var WAIT_MS = 4000;        /* longest wait for `waits` */
    var LAST_MS = 10000;       /* longest wait for Mycelian's answer */
    var SAVE_MS = 1000;
    var PREFIX = "mycelian_chat_memory:";

    /* A page that only shows what the overlay looks like remembers nothing. */
    function pretends() {
        return /[?&](__preview_token=|mycelian_pretend=1(&|$))/.test((root.location && root.location.search) || "");
    }

    root.MycelianChatMemory = function (opts) {
        var socket = opts.socket, key = PREFIX + opts.key;
        var session = "", held = null, past = [], needs = {}, there = {}, asked = false, timer = null, saving = null;
        var off = !socket || pretends();

        function load() {
            try {
                var doc = JSON.parse(root.localStorage.getItem(key) || "null");
                return doc && Array.isArray(doc.lines) ? doc : { session: "", lines: [] };
            } catch (e) { return { session: "", lines: [] }; }
        }

        /* What overlays remembered in an earlier session, also those that are never opened again. */
        function sweep(sessions) {
            try {
                var keys = [];
                for (var i = 0; i < root.localStorage.length; i++) { keys.push(root.localStorage.key(i)); }
                keys.forEach(function (k) {
                    if (k.indexOf(PREFIX) !== 0) { return; }
                    var doc = null;
                    try { doc = JSON.parse(root.localStorage.getItem(k)); } catch (e) { /* unreadable: goes too */ }
                    if (!doc || sessions.indexOf(doc.session) < 0) { root.localStorage.removeItem(k); }
                });
            } catch (e) { /* no storage */ }
        }

        function save() {
            clearTimeout(saving);
            saving = null;
            if (!session || held) { return; }
            var lines = opts.read();
            for (;;) {
                try { root.localStorage.setItem(key, JSON.stringify({ session: session, lines: lines })); return; } catch (e) {
                    if (!lines.length) { return; }
                    lines = lines.slice(Math.ceil(lines.length / 2));      /* no room: the newest half */
                }
            }
        }

        function changed() {
            if (!off && !held && !saving) { saving = setTimeout(save, SAVE_MS); }
        }

        /* One line that can't be shown doesn't take the others with it. */
        function attempt(run) { try { run(); } catch (e) { console.error("Error showing a chat message:", e); } }

        function resume() {
            var lines = past, todo = held;
            clearTimeout(timer);
            held = null;
            past = [];
            lines.forEach(function (line) { attempt(function () { opts.show(line); }); });
            todo.forEach(attempt);
            changed();
        }

        function check() { if (held && !Object.keys(needs).length) { resume(); } }

        function ask() {
            var again = asked;
            asked = true;
            if (!again) {
                held = [];
                needs = { session: true };
                (opts.waits || []).forEach(function (name) { if (!there[name]) { needs[name] = true; } });
                timer = setTimeout(function () {
                    needs = needs.session ? { session: true } : {};
                    check();
                    if (held) { timer = setTimeout(resume, LAST_MS - WAIT_MS); }
                }, WAIT_MS);
            }
            socket.emit("chat_session_request", { session: session || load().session, alive: again });
        }

        var memory = {
            live: function (run) { if (held) { held.push(run); } else { run(); } },
            changed: changed,
            ready: function (name) { there[name] = true; delete needs[name]; check(); }
        };
        if (off) { memory.ready = function () {}; return memory; }

        socket.on("chat_session", function (data) {
            session = String((data && data.session) || "");
            if (!held) { changed(); return; }
            var saved = load(), now = Date.now(), sessions = (data && data.sessions) || [];
            sweep(sessions);
            if (saved.session && sessions.indexOf(saved.session) >= 0) {
                past = saved.lines.concat(((data && data.removed) || []).map(function (r) {
                    return { event: r.event, data: r.data, at: now - (Number(r.age_s) || 0) * 1000 };
                })).filter(Boolean).sort(function (a, b) { return (a.at || 0) - (b.at || 0); });
            }
            memory.ready("session");
        });
        socket.on("connect", ask);
        if (socket.connected) { ask(); }
        if (root.addEventListener) { root.addEventListener("pagehide", function () { if (saving) { save(); } }); }
        return memory;
    };
})(typeof window !== "undefined" ? window : null);
