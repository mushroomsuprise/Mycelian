// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The video player of the Clips window (assets/default_assets/clips_player.js).

import test from "node:test";
import assert from "node:assert/strict";
import { loadScript, makeWindow, plain } from "./helpers/env.mjs";

function setup(state, opts) {
    const win = makeWindow(opts), doc = win.document, sent = [];
    const host = doc.createElement("div");
    host.id = "p";
    doc.body.appendChild(host);
    const onPage = (parent) => Object.defineProperty(host, "offsetParent", { value: parent, configurable: true });
    onPage(doc.body);
    host.addEventListener("clips", (e) => sent.push(plain(e.detail)));
    loadScript(win, "assets/default_assets/clips_player.js", { expose: false });
    assert.equal(win.MycelianClips.mount("p", state), true);
    const player = win.MycelianClips.players.p, video = player.video;
    video.paused = true;
    video.currentTime = 0;
    return {
        win, doc, host, onPage, sent, player, video, clock: win.__clock,
        call: (...a) => win.MycelianClips.call("p", ...a),
        is: (cls) => host.classList.contains(cls),
        q: (sel) => host.querySelector(sel),
        on: (type) => video.dispatchEvent(new win.Event(type)),
        at(t, length = 30) { video.duration = length; video.currentTime = t; this.on("timeupdate"); },
        key(key, target = doc.body, more = {}) {
            const e = new win.KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...more });
            target.dispatchEvent(e);
            return e.defaultPrevented;
        },
    };
}

const CLIP = { id: "A", title: "Great save", sub: "Clipped by Ann", src: "https://v/a.mp4", duration: 30, poster: "https://p/a.jpg",
    prev: true, next: { title: "Oops", picture: "https://p/b.jpg" } };

test("a clip plays and is reported once", () => {
    const p = setup();
    p.call("wait", { ...CLIP, src: "" });
    assert.ok(p.is("is-busy"));
    assert.equal(p.q(".clp-ptitle").textContent, "Great save");
    p.call("load", CLIP);
    assert.equal(p.video.getAttribute("src") || p.video.src, "https://v/a.mp4");
    assert.equal(p.video.paused, false);
    p.on("playing");
    p.on("playing");
    assert.deepEqual(p.sent, [{ do: "played", id: "A" }]);
    assert.equal(p.is("is-busy"), false);
    p.at(12);
    assert.equal(p.q(".clp-time").textContent, "0:12 / 0:30");
    assert.equal(p.q(".clp-seek").value, "400");
});

test("the first and last clip have no neighbor", () => {
    const p = setup();
    p.call("load", { ...CLIP, prev: false, next: null });
    assert.equal(p.player.ui.prev.disabled && p.player.ui.next.disabled, true);
    p.key("n");
    p.key("p");
    assert.deepEqual(p.sent, []);
    p.call("around", true, CLIP.next);
    assert.equal(p.player.ui.prev.disabled || p.player.ui.next.disabled, false);
    p.key("n");
    p.key("p");
    assert.deepEqual(p.sent, [{ do: "next" }, { do: "prev" }]);
});

test("the next clip is announced in the last seconds", () => {
    const p = setup();
    p.call("load", CLIP);
    p.at(20);
    assert.equal(p.is("has-next"), false);
    p.at(26.5);
    assert.ok(p.is("has-next"));
    assert.equal(p.q(".clp-nextcount").textContent, "Next in 4 seconds");
    assert.equal(p.q(".clp-nexttitle").textContent, "Oops");
    p.at(29.5);
    assert.equal(p.q(".clp-nextcount").textContent, "Next in 1 second");
    p.on("ended");
    assert.deepEqual(p.sent, [{ do: "ended" }]);
});

test("Cancel, repeat and Autoplay off stop the next clip", () => {
    for (const stop of [(p) => p.q(".clp-nextcancel").click(), (p) => p.key("r"), (p) => p.call("autoplay", false)]) {
        const p = setup();
        p.call("load", CLIP);
        p.at(28);
        stop(p);
        assert.equal(p.is("has-next"), false);
        p.on("ended");
        assert.deepEqual(p.sent, []);
    }
    const p = setup();
    p.call("load", CLIP);
    p.q(".clp-nextcancel").click();
    p.call("load", { ...CLIP, id: "B" });   // only that one time
    p.at(28);
    assert.ok(p.is("has-next"));
});

test("keys", () => {
    const p = setup({ volume: 0.5 });
    assert.equal(p.key(" "), false, "nothing to play yet");
    p.call("load", CLIP);
    p.at(10);
    assert.equal(p.key(" "), true);
    assert.equal(p.video.paused, true);
    p.key(" ");
    assert.equal(p.video.paused, false);
    p.key("ArrowRight");
    assert.equal(p.video.currentTime, 15);
    p.key("ArrowLeft");
    p.key("ArrowLeft");
    p.key("ArrowLeft");
    p.key("ArrowLeft");
    assert.equal(p.video.currentTime, 0);
    p.key("ArrowUp");
    assert.equal(p.video.volume, 0.55);
    p.key("m");
    assert.equal(p.video.muted, true);
    p.key("ArrowUp");
    assert.equal(p.video.muted, false);
    assert.equal(p.video.volume, 0.05);
    assert.equal(p.key("x"), false);
    assert.equal(p.key("f", p.doc.body, { ctrlKey: true }), false);
    assert.equal(p.key("Enter"), false);
});

test("typing and other buttons keep their keys", () => {
    const p = setup();
    p.call("load", CLIP);
    const input = p.doc.createElement("input"), button = p.doc.createElement("button"), menu = p.doc.createElement("div");
    p.doc.body.append(input, button);
    assert.equal(p.key("m", input), false);
    assert.equal(p.key(" ", button), false);
    assert.equal(p.key("ArrowDown", button), false);
    menu.className = "clp-menu";
    p.doc.body.appendChild(menu);
    assert.equal(p.key("m"), false);
    menu.remove();
    p.onPage(null);   // back in the grid
    assert.equal(p.key("m"), false);
});

test("full screen on and off, Esc only leaves full screen", () => {
    const p = setup();
    p.call("load", CLIP);
    assert.equal(p.key("Escape"), false, "the window closes itself");
    p.key("f");
    p.call("setFull", true);
    assert.ok(p.is("is-full"));
    assert.equal(p.key("Escape"), true);
    assert.equal(p.is("is-full"), false);
    p.video.dispatchEvent(new p.win.MouseEvent("dblclick", { bubbles: true }));
    assert.deepEqual(p.sent, [{ do: "full", on: true }, { do: "full", on: false }, { do: "full", on: true }]);
});

test("volume, speed and mute are saved together after a moment", () => {
    const p = setup({ volume: 0.4, speed: 1.5 });
    p.call("load", CLIP);
    assert.equal(p.video.playbackRate, 1.5);
    p.q(".clp-speed").click();
    p.q(".clp-speed").click();
    assert.equal(p.q(".clp-speed").textContent, "0.5x");
    const slider = p.q(".clp-volume");
    slider.value = "0";
    slider.dispatchEvent(new p.win.Event("input"));
    assert.equal(p.player.ui.mute.getAttribute("aria-label"), "Sound on (M)");
    p.player.ui.mute.click();
    assert.equal(p.video.volume, 0.5);
    assert.deepEqual(p.sent, []);
    p.clock.tick(1000);
    assert.deepEqual(p.sent, [{ do: "state", volume: 0.5, muted: false, speed: 0.5 }]);
});

test("the position can be dragged", () => {
    const p = setup();
    const seek = p.q(".clp-seek");
    seek.value = "500";
    seek.dispatchEvent(new p.win.Event("input"));   // no video yet
    p.call("load", CLIP);
    p.at(1, 40);
    seek.value = "500";
    seek.dispatchEvent(new p.win.Event("input"));
    assert.equal(p.video.currentTime, 20);
});

test("without a link Twitch's own player is used", () => {
    const p = setup({}, { url: "http://127.0.0.1:8080/" });
    p.call("load", { ...CLIP, id: "A&b", src: "" });
    const frame = p.q("iframe");
    assert.ok(p.is("is-frame"));
    assert.equal(frame.src, "https://clips.twitch.tv/embed?clip=A%26b&parent=127.0.0.1&parent=localhost&autoplay=true&muted=false");
    frame.dispatchEvent(new p.win.Event("load"));
    assert.deepEqual(p.sent, [{ do: "played", id: "A&b" }]);
    p.call("load", CLIP);
    assert.equal(p.q("iframe"), null, "one sound at a time");
    assert.equal(p.is("is-frame"), false);
});

test("a video that doesn't load is reported, an empty player isn't", () => {
    const p = setup();
    p.on("error");
    p.call("load", CLIP);
    p.on("error");
    assert.deepEqual(p.sent, [{ do: "failed", id: "A" }]);
});

test("not allowed to start by itself: the play button stays", async () => {
    const p = setup();
    p.video.play = () => Promise.reject(new Error("NotAllowedError"));
    p.call("load", CLIP);
    await new Promise((r) => setImmediate(r));
    assert.equal(p.is("is-busy"), false);
    assert.ok(p.is("is-paused"));
});

test("controls rest while the video plays", () => {
    const p = setup();
    p.call("load", CLIP);
    p.clock.tick(3000);
    assert.ok(p.is("is-quiet"));
    p.host.dispatchEvent(new p.win.MouseEvent("mousemove"));
    assert.equal(p.is("is-quiet"), false);
    p.video.pause();
    p.clock.tick(3000);
    assert.equal(p.is("is-quiet"), false);
});

test("closing stops the sound and the keys", () => {
    const p = setup();
    p.call("load", CLIP);
    p.call("destroy");
    assert.equal(p.video.paused, true);
    assert.equal(p.video.hasAttribute("src"), false);
    assert.equal(p.key("m"), false);
    p.call("load", CLIP);   // a late answer for a window that is gone
    assert.deepEqual(Object.keys(p.win.MycelianClips.players), []);
    assert.equal(p.win.MycelianClips.mount("gone"), false);
});

test("a page that lost the player drops its keys by itself", () => {
    const p = setup();
    p.call("load", CLIP);
    p.host.remove();
    assert.equal(p.key("m"), false);
    assert.deepEqual(Object.keys(p.win.MycelianClips.players), []);
});

test("loading the script twice keeps the player", () => {
    const p = setup(), first = p.win.MycelianClips;
    loadScript(p.win, "assets/default_assets/clips_player.js", { expose: false });
    assert.equal(p.win.MycelianClips, first);
    assert.equal(first.clock(125.9) + first.clock(-3) + first.clock("x"), "2:050:000:00");
});
