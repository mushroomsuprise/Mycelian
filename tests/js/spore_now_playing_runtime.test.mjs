// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// "Hide when nothing plays" of the Now playing block (templates/_boilerplates/spore_data_runtime.js).

import test from "node:test";
import assert from "node:assert/strict";
import { setupRuntime as setup } from "./helpers/spore_runtime.mjs";

const html = (attrs = "") => '<div id="n" data-spore-type="now_playing" ' + attrs + '><img class="spore-np-art"><div class="spore-np-title"></div>' +
    '<div class="spore-np-artist"></div><div class="spore-np-bar"><div class="spore-np-fill"></div></div></div>';
const ON = 'data-spore-np-hide-idle="true"';
const SONG = { track_name: "Song", artist_name: "Band", is_playing: true, progress_percentage: 10 };

function page(attrs) {
    const s = setup({ html: html(attrs) });
    const el = s.doc.getElementById("n");
    s.calls = [];
    s.win.sporeShow = () => { s.calls.push("show"); el.removeAttribute("data-spore-hidden"); };
    s.win.sporeHide = () => { s.calls.push("hide"); el.setAttribute("data-spore-hidden", "true"); };
    s.hidden = () => el.getAttribute("data-spore-hidden") === "true";
    s.play = (d) => s.socket._recv("spotify_data_update", d);
    s.el = el;
    s.win.sporeInitWidgets();
    return s;
}

test("off, as before: the block always shows", () => {
    for (const attrs of ["", 'data-spore-np-hide-idle="false"']) {
        const s = page(attrs);
        s.play({ track_name: "Nothing playing", is_playing: false });
        s.clock.tick(10000);
        assert.ok(!s.hidden());
        assert.deepEqual(s.calls, []);
    }
});

test("on: hidden at load, comes with a song, and leaves 3 seconds after the music stops", () => {
    const s = page(ON);
    assert.ok(s.hidden());
    assert.deepEqual(s.calls, [], "no exit animation at load");
    s.play(SONG);
    s.play(SONG);
    assert.deepEqual(s.calls, ["show"]);
    s.play(Object.assign({}, SONG, { is_playing: false }));
    s.clock.tick(2900);
    assert.ok(!s.hidden());
    s.clock.tick(200);
    assert.deepEqual(s.calls, ["show", "hide"]);
    s.play(SONG);
    assert.deepEqual(s.calls, ["show", "hide", "show"]);
});

test("the gap between two songs doesn't hide it", () => {
    const s = page(ON);
    s.play(SONG);
    s.play({ track_name: "Nothing playing", is_playing: false });
    s.clock.tick(2000);
    s.play(Object.assign({}, SONG, { track_name: "Next" }));
    s.clock.tick(10000);
    assert.deepEqual(s.calls, ["show"]);
});

test("a block that starts hidden, or that a rule hid, isn't shown by music", () => {
    const s = page(ON + ' data-spore-hidden="true"');
    s.play(SONG);
    assert.ok(s.hidden());
    const ruled = page(ON);
    ruled.play(SONG);
    ruled.win.sporeHide("n");
    ruled.calls.length = 0;
    ruled.play({ track_name: "", is_playing: false });
    ruled.clock.tick(5000);
    ruled.play(SONG);
    assert.deepEqual(ruled.calls, []);
});
