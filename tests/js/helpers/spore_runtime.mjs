// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Fixture for templates/_boilerplates/spore_data_runtime.js: a window with optional body markup,
// a fake Socket.IO `socket` global (as overlay pages declare one) and a sporeSetText stub that
// records [id, text] in win.__setText.

import { makeWindow, loadScript, makeIo, run } from "./env.mjs";

export const RUNTIME = "templates/_boilerplates/spore_data_runtime.js";
// Overlays get the scripts shared with the editor in front of the runtime (spore_data_codegen.load_data_runtime_js).
export const FEED_CORE = "assets/default_assets/spore_studio/spore_feed_core.js";
export const TIME_CORE = "assets/default_assets/spore_studio/spore_time_core.js";
export const BLOCK_STYLE = "assets/default_assets/spore_studio/block_style.js";

// The server's answer to `wheel_pick`. Without opts.wheelPick it has none, so the page draws for
// itself at once; `wheelPick: false` never answers.
function answerWheelPick(socket, pick) {
    const emit = socket.emit;
    socket.emit = (ev, ...args) => {
        const out = emit(ev, ...args);
        if (ev === "wheel_pick" && pick !== false) { args[1](pick ? pick(args[0]) : null); }
        return out;
    };
}

export function setupRuntime(opts = {}) {
    const win = makeWindow(opts);
    if (opts.html) { win.document.body.innerHTML = opts.html; }
    if (opts.socket !== false) { win.socket = makeIo()("http://x"); win.socket.connected = opts.connected !== false; answerWheelPick(win.socket, opts.wheelPick); }
    win.sporeSetText = (id, text) => {
        const el = win.document.getElementById(id);
        if (el) { el.textContent = text; }
        (win.__setText = win.__setText || []).push([id, text]);
    };
    if (opts.before) { opts.before(win); }
    loadScript(win, FEED_CORE, { expose: false });
    loadScript(win, TIME_CORE, { expose: false });
    loadScript(win, BLOCK_STYLE, { expose: false });
    const { internals: I } = loadScript(win, RUNTIME);
    if (opts.random !== undefined) { run(win, "Math.random = function () { return " + opts.random + "; }"); }
    return { win, I, doc: win.document, clock: win.__clock, socket: win.socket };
}
