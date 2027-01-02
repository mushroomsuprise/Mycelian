// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/media_field.js: choosing, uploading and playing a picture, sound or video,
// in a block, in a rule action and on a file in Media.

import test from "node:test";
import assert from "node:assert/strict";
import { makeFetch, settle, fire } from "./helpers/env.mjs";
import { makeStudioWindow } from "./helpers/studio.mjs";
import { bootEditor, blankModel, buttonByText } from "./helpers/editor_env.mjs";

const SONG = { kind: "audio", url: "/assets/zz/my%20song.mp3", name: "my song.mp3", rel_path: "my song.mp3" };
const CLIP = { kind: "video", url: "/assets/zz/a.mp4", name: "a.mp4", rel_path: "a.mp4" };
const PIC = { kind: "image", url: "/assets/zz/p.png", name: "p.png", rel_path: "p.png" };

function unit(over = {}, files = [SONG, CLIP, PIC]) {
    const { win } = makeStudioWindow({ scripts: ["media_field.js"], body: "<div id='h'></div>", fetch: makeFetch([]) });
    const made = [];
    const create = win.document.createElement.bind(win.document);
    win.document.createElement = (tag) => {
        const node = create(tag);
        if (tag === "audio" || tag === "video") { made.push(node); node.play = () => { node.paused = false; return over.refuse ? Promise.reject(new Error("no")) : Promise.resolve(); }; }
        return node;
    };
    const got = [];
    const list = files.slice();
    const field = win.SporeMediaField.build(Object.assign({
        kinds: ["audio"], value: "", onChange: (v, f) => got.push([v, f && f.name]),
        files: (kind) => list.filter((f) => f.kind === kind), same: (a, b) => decodeURIComponent(a) === decodeURIComponent(b),
        upload: () => Promise.resolve({ uploaded: [] }), accept: (k) => k.join(","), volume: () => 0.4,
    }, over));
    win.document.getElementById("h").appendChild(field);
    const play = () => field.querySelector(".ss-media-play");
    return { win, field, got, made, list, play, select: field.querySelector("select"), note: () => field.querySelector("[role=status]").textContent };
}

test("Play uses the block's volume, turns into Stop, and only one thing plays", async () => {
    const s = unit({ value: "/assets/zz/my song.mp3" });
    assert.equal(s.select.value, SONG.url, "an address from before, not encoded");
    assert.equal(s.play().textContent, "Play");
    s.play().click();
    await settle();
    assert.equal(s.made[0].volume, 0.4);
    assert.equal(s.play().textContent, "Stop");
    assert.match(s.play().getAttribute("aria-label"), /^Stop/);
    const other = s.win.SporeMediaField.playButton(() => "/x.mp3", { kind: "audio", name: "x.mp3" });
    other.click();
    assert.equal(s.made[0].paused, true);
    assert.equal(s.play().textContent, "Play");
    other.click();
    assert.equal(s.made[1].paused, true);
});

test("a file that can't be played says so; volume 0 says so; a rule's {field} has nothing to play", async () => {
    let s = unit({ value: SONG.url, refuse: true });
    s.play().click();
    await settle();
    assert.match(s.note(), /can't be played/);
    assert.equal(s.play().textContent, "Play");
    s = unit({ value: SONG.url, volume: () => 0 });
    s.play().click();
    assert.match(s.note(), /volume is 0/);
    s.field.show("/assets/zz/{username}.mp3");
    assert.equal(s.play().disabled, true);
    assert.equal(unit().play().disabled, true, "nothing chosen");
});

test("a video plays under the field; its pictures have no Play", async () => {
    const s = unit({ kinds: ["video", "image"], value: CLIP.url });
    assert.deepEqual(s.select.querySelectorAll("optgroup").map((g) => g.label), ["Videos", "Pictures"]);
    const screen = s.field.querySelector(".ss-media-field__screen");
    s.play().click();
    assert.ok(screen.contains(s.made[0]) && !screen.hidden);
    s.select.value = PIC.url;
    s.select.dispatchEvent(new s.win.Event("change"));
    assert.deepEqual(s.got, [[PIC.url, "p.png"]]);
    assert.ok(screen.hidden);
    assert.equal(s.play().disabled, true);
});

test("Upload puts the new file in the field; a file of another kind stays in Media", async () => {
    let entry = { kind: "audio", url: "/assets/zz/new.mp3", name: "new.mp3" };
    const s = unit({ upload: (files) => { s.list.push(entry); return Promise.resolve({ uploaded: [{ file: files[0], entry }] }); } }, []);
    assert.match(s.select.textContent, /No sounds yet/);
    const input = s.field.querySelector("input[type=file]");
    const give = async () => { input.files = [{ name: entry.name }]; input.dispatchEvent(new s.win.Event("change")); await settle(); };
    await give();
    assert.deepEqual(s.got, [["/assets/zz/new.mp3", "new.mp3"]]);
    assert.equal(s.select.value, "/assets/zz/new.mp3");
    entry = PIC;
    await give();
    assert.equal(s.got.length, 1);
    assert.match(s.note(), /isn't a sound/);
});

test("new files appear in an open field, but not while its list has the focus", () => {
    const s = unit();
    s.list.push({ kind: "audio", url: "/b.mp3", name: "b.mp3" });
    s.select.focus();
    s.win.SporeMediaField.refresh();
    assert.ok(!/b\.mp3/.test(s.select.textContent));
    s.play().focus();
    s.win.SporeMediaField.refresh();
    assert.match(s.select.textContent, /b\.mp3/);
});

/* ------------------------------------------------------------------ in the editor */

const zz = () => bootEditor({ template: "zz", models: { zz: blankModel("zz") }, routes: [[/\/api\/spore-studio\/assets\/[^/]+$/, { files: [SONG, CLIP, PIC] }]] });
const prop = (s, key) => s.$('#ss-properties-host .ss-form-prop[data-prop="' + key + '"]');
const pick = (s, root, value) => { const sel = root.querySelector("select"); sel.value = value; fire(s.win, sel, "change"); };

test("an Audio block: pick a sound, Play when the overlay loads and Loop, off unless they are used", async () => {
    const s = await zz();
    const el = await s.add("audio");
    assert.ok(!("autoplay" in el.props) && !("loop" in el.props), "not in the model until they are used");
    pick(s, prop(s, "src"), SONG.url);
    assert.equal(el.props.src, SONG.url);
    const box = prop(s, "autoplay").querySelector(".ss-toggle__input");
    assert.equal(box.checked, false);
    box.checked = true;
    fire(s.win, box, "change");
    assert.equal(el.props.autoplay, true);
    el.props.fade_in_ms = 9000;
    assert.equal(s.E.elementTimelineMs(el), 0, "music isn't part of an alert");
    el.props.autoplay = false;
    assert.equal(s.E.elementTimelineMs(el), 9000);
});

test("a Video block: the kind follows the file; its own volume and fades show while it isn't muted", async () => {
    const s = await zz();
    const el = await s.add("video");
    pick(s, prop(s, "src"), PIC.url);
    assert.equal(el.props.visual_kind, "image");
    assert.equal(prop(s, "video_volume"), null);
    pick(s, prop(s, "src"), CLIP.url);
    assert.equal(el.props.visual_kind, "video");
    assert.equal(prop(s, "video_volume"), null, "muted");
    const muted = prop(s, "muted").querySelector(".ss-toggle__input");
    muted.checked = false;
    fire(s.win, muted, "change");
    const loud = prop(s, "video_volume").querySelector("input[type=number]");
    assert.equal(loud.value, "");
    assert.equal(loud.placeholder, "1");
    loud.value = "7";
    fire(s.win, loud, "change");
    assert.equal(el.props.video_volume, 1, "no louder than full");
    el.props.video_fade_in_ms = 2000;
    el.props.video_fade_out_ms = 1000;
    assert.equal(s.E.elementTimelineMs(el), 3000);
});

test("Media: sounds and videos have Play, pictures don't; Play doesn't put the file on the canvas", async () => {
    const s = await zz();
    const card = (name) => s.$$("#ss-asset-grid .ss-asset").find((c) => c.textContent.includes(name));
    assert.equal(card("p.png").querySelector(".ss-asset__play"), null);
    const play = card("my song.mp3").querySelector(".ss-asset__play");
    assert.equal(play.getAttribute("aria-label"), "Play my song.mp3");
    const n = s.E.state.model.elements.length;
    play.click();
    fire(s.win, play, "keydown", { key: "Enter" });
    assert.equal(s.E.state.model.elements.length, n);
    assert.equal(play.getAttribute("aria-label"), "Stop my song.mp3");
});
