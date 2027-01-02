// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio fonts: the canvas follows every pick, and a template's own font files are
// listed first and load from its media folder (editor.js, studio_floatbar.js).
import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

const OWN = "/assets/zz/My%20Hand.ttf";
const files = (...names) => ({ files: names.map((n) => ({ name: n, url: "/assets/zz/" + encodeURIComponent(n), kind: "font" })) });
const faces = (s) => s.$$("style[id^=ss-face-]").map((e) => e.textContent);

async function boot() {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz") } });
    s.E.state.defaultFonts = [
        { filename: "Alfa.ttf", label: "Alfa", name: "Alfa" }, { filename: "Amatic.ttf", label: "Amatic", name: "Amatic" }
    ];
    return s;
}
const fontSelect = (s) => s.$("#ss-properties-host select[data-ss-fonts]");
const pick = (s, sel, v) => { sel.value = v; fire(s.win, sel, "change"); };

test("the canvas follows each font picked for a block", async () => {
    const s = await boot();
    const el = await s.add("text", 10, 10);
    pick(s, fontSelect(s), "Alfa.ttf");
    assert.match(faces(s).join(), /fonts\/Alfa\.ttf/);
    pick(s, fontSelect(s), "Amatic.ttf");
    assert.equal(el.props.font_family, "Amatic.ttf");
    assert.equal(faces(s).length, 1);
    assert.match(faces(s)[0], /fonts\/Amatic\.ttf/);
    assert.doesNotMatch(faces(s)[0], /Alfa/);
});

test("a template's own fonts come first, in the Design tab and on the toolbar", async () => {
    const s = await boot();
    const el = await s.add("text", 10, 10);
    assert.equal(s.$$("#ss-properties-host optgroup").length, 0);
    s.E.renderAssets(files("My Hand.ttf"));
    const sel = fontSelect(s);
    assert.deepEqual(plain(s.$$("#ss-properties-host optgroup").map((g) => g.label)), ["This template's fonts", "Fonts in Mycelian"]);
    assert.equal(sel.value, "Arial", "the font in use stays picked");
    pick(s, sel, OWN);
    assert.equal(el.props.font_family, OWN);
    assert.match(faces(s).join(), /url\("\/assets\/zz\/My%20Hand\.ttf"\)/);
    s.win.SporeStudioFloatbar.update();
    const bar = s.$("#ss-floatbar .ss-floatbar__font");
    assert.equal(bar.value, OWN);
    assert.equal(bar.options.find((o) => o.value === OWN).textContent, "My Hand");
    assert.equal(s.E.appearanceSummary(el).split(" · ")[0], "My Hand");
});

test("typing the file name of an own font uses it; a font in Mycelian with that name wins", async () => {
    const s = await boot();
    s.E.renderAssets(files("My Hand.ttf", "Alfa.ttf"));
    const el = await s.add("text", 10, 10);
    const type = (v) => {
        pick(s, fontSelect(s), "__custom__");
        const input = fontSelect(s).parentNode.querySelector("input");
        input.value = v;
        fire(s.win, input, "change");
        return el.props.font_family;
    };
    assert.equal(type("My Hand.ttf"), OWN);
    assert.equal(type("Alfa.ttf"), "Alfa.ttf");
    assert.equal(type("Georgia"), "Georgia");
});

test("a deleted own font still shows its name", async () => {
    const s = await boot();
    const el = await s.add("text", 10, 10, { font_family: OWN });
    assert.equal(fontSelect(s).value, OWN);
    assert.equal(fontSelect(s).options.find((o) => o.value === OWN).textContent, "My Hand");
    assert.equal(el.props.font_family, OWN);
});
