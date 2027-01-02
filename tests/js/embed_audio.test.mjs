// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/embed_audio.js: a box's volume on top of everything its
// template plays. The browser parts are small stand-ins that remember what really reached them.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript } from "./helpers/env.mjs";

const FILE = "assets/default_assets/spore_studio/embed_audio.js";

function browser(level, markup = "") {
    class HTMLMediaElement {
        constructor() { this._v = 1; this._m = false; this.plays = 0; }
        get volume() { return this._v; }
        set volume(v) { if (!(v >= 0 && v <= 1)) { throw new RangeError("volume"); } this._v = v; }
        get muted() { return this._m; }
        set muted(v) { this._m = !!v; }
        play() { this.plays += 1; return "playing"; }
    }
    class AudioNode {
        constructor(context) { this.context = context; this.to = []; }
        connect(target, ...rest) { this.to.push([target, ...rest]); return target; }
        disconnect(target) { this.to = target ? this.to.filter((t) => t[0] !== target) : []; }
    }
    class AudioDestinationNode extends AudioNode {}
    class AudioContext {
        constructor() { this.destination = new AudioDestinationNode(this); this.gains = []; }
        createGain() { const g = new AudioNode(this); g.gain = { value: 1 }; this.gains.push(g); return g; }
        createMediaElementSource(el) { const n = new AudioNode(this); n.el = el; return n; }
    }
    class OfflineAudioContext extends AudioContext {}
    class SpeechSynthesis {
        constructor() { this.said = []; this.cancels = 0; }
        speak(line) { this.said.push(line.volume); }
        cancel() { this.cancels += 1; }
    }
    const win = makeWindow({ extra: { HTMLMediaElement, AudioNode, AudioDestinationNode, AudioContext, OfflineAudioContext, SpeechSynthesis } });
    win.Audio = class extends HTMLMediaElement { constructor(src) { super(); this.src = src; } };
    win.__mycelianEmbedLevel = level;
    win.document.body.innerHTML = markup;
    loadScript(win, FILE, { expose: false });
    return { win, sound: win.MycelianEmbedAudio, HTMLMediaElement, AudioContext, OfflineAudioContext, AudioNode, SpeechSynthesis };
}

test("the page's own volume counts on top of the box's, also while it fades", () => {
    const { win } = browser(0.5);
    const clip = new win.Audio("x.mp3");
    assert.equal(clip._v, 0.5);
    clip.volume = 0.4;
    assert.deepEqual([clip.volume, clip._v], [0.4, 0.2], "the page reads back what it set");
    for (let i = 0; i < 3; i += 1) { clip.volume = Math.max(0, clip.volume - 0.1); }
    assert.ok(Math.abs(clip._v - 0.05) < 1e-9);
    assert.throws(() => { clip.volume = 2; }, RangeError);
    assert.equal(clip.play(), "playing");
});

test("a muted box silences everything; the page's own mute survives an audible box", () => {
    const muted = browser(0);
    const clip = new muted.win.Audio("x.mp3");
    clip.muted = false;
    assert.deepEqual([clip.muted, clip._m, clip._v], [false, true, 0]);
    const { win, sound } = browser(1);
    const video = new win.Audio("bg.mp4");
    video.muted = true;
    video.play();
    assert.equal(video._m, true, "a video the template mutes stays muted");
    sound.setLevel(0);
    sound.setLevel(0.25);
    assert.deepEqual([video._m, video._v], [true, 0.25]);
    video.muted = false;
    assert.equal(video._m, false);
});

test("Web Audio goes through one volume knob per context, and can be disconnected", () => {
    const { win, sound, AudioContext, OfflineAudioContext, AudioNode } = browser(0.3);
    const ctx = new AudioContext();
    const a = new AudioNode(ctx);
    const b = new AudioNode(ctx);
    assert.equal(a.connect(ctx.destination), ctx.destination);
    b.connect(ctx.destination, 0);
    assert.equal(ctx.gains.length, 1);
    const knob = ctx.gains[0];
    assert.equal(knob.gain.value, 0.3);
    assert.deepEqual([a.to[0][0], b.to[0]], [knob, [knob, 0]]);
    assert.equal(knob.to[0][0], ctx.destination);
    sound.setLevel(0.8);
    assert.equal(knob.gain.value, 0.8);
    a.disconnect(ctx.destination);
    assert.equal(a.to.length, 0);
    const second = new AudioContext();
    new AudioNode(second).connect(second.destination);
    assert.equal(second.gains.length, 1, "a second context gets its own");
    const offline = new OfflineAudioContext();
    new AudioNode(offline).connect(offline.destination);
    assert.equal(offline.gains.length, 0, "rendering to a buffer isn't sound yet");
    const el = new win.Audio("x.mp3");
    ctx.createMediaElementSource(el);
    el.volume = 0.5;
    assert.equal(el._v, 0.5, "turned down once, by the knob");
});

test("the browser's voice: turned down once per line, and only pretended in a muted box", () => {
    const { win, sound, SpeechSynthesis } = browser(0.5);
    const voice = new SpeechSynthesis();
    const line = Object.assign(new win.EventTarget(), { volume: 0.8, text: "Hello" });
    voice.speak(line);
    voice.speak(line);
    assert.deepEqual(voice.said, [0.4, 0.4], "saying it again isn't quieter");
    sound.setLevel(0);
    const heard = [];
    const silent = Object.assign(new win.EventTarget(), { volume: 1, text: "Hello" });
    silent.addEventListener("start", () => heard.push("start"));
    silent.addEventListener("end", () => heard.push("end"));
    voice.speak(silent);
    win.__clock.tick(5000);
    assert.deepEqual([voice.said.length, heard], [2, ["start", "end"]], "a template waiting for the end goes on");
    voice.speak(silent);
    voice.cancel();
    win.__clock.tick(5000);
    assert.deepEqual([heard.length, voice.cancels], [2, 1]);
});

test("players of other websites can only be muted", () => {
    const html = '<iframe id="t" src="https://clips.twitch.tv/embed?clip=x&muted=false"></iframe>' +
        '<iframe id="y" src="https://www.youtube-nocookie.com/embed/abc"></iframe>' +
        '<iframe id="o" src="https://example.com/a"></iframe>';
    const src = (b, id) => b.win.document.getElementById(id).getAttribute("src");
    const muted = browser(0, html);
    assert.match(src(muted, "t"), /clip=x&muted=true$/);
    assert.match(src(muted, "y"), /\?mute=1$/);
    assert.equal(src(muted, "o"), "https://example.com/a");
    const quiet = browser(0.2, html);
    assert.match(src(quiet, "t"), /muted=false$/);
    quiet.sound.setLevel(0);
    assert.match(src(quiet, "t"), /muted=true$/);
});

test("a wrong level plays at full volume, and loading twice changes nothing", () => {
    const { win, sound } = browser("loud");
    assert.equal(sound.level(), 1);
    loadScript(win, FILE, { expose: false });
    assert.equal(win.MycelianEmbedAudio, sound);
    sound.setLevel(7);
    assert.equal(sound.level(), 1);
});
