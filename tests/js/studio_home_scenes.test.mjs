// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/studio_home_scenes.js: "Your scenes" in All templates: cards
// with a drawing of the boxes, open / duplicate / delete, the shared filter and keys.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

const box = (x, visible = true) => ({ x, y: 0, w: 400, h: 300, visible });
const SCENES = [
    { name: "Zebra", route: "zebra", enabled: false, width: 1280, height: 720, template_count: 0, templates: [], boxes: [] },
    { name: "Main <b>", route: "main", enabled: true, width: 1920, height: 1080, template_count: 2, templates: ["chat", "poll"], boxes: [box(10), box(500, false)] },
];

async function boot(list = SCENES) {
    let answer = { containers: list };
    const s = await bootEditor({
        template: "zz",
        scripts: ["studio_home_scenes.js"],
        routes: [
            ["/api/spore-studio/templates", { spore_templates: ["zz"], legacy_templates: [] }],
            [/\/api\/spore-studio\/model\//, blankModel("zz")],
            ["/api/spore-studio/containers", () => answer],
        ],
    });
    const calls = [];
    const root = s.$("#ss-root");
    let current = "";
    s.win.MycelianContainerEditor = {
        currentRoute: () => current,
        isDirty: () => false,
        setMode: async (mode, route) => {
            calls.push(["mode", mode, route]);
            if (route) { current = route; }
            root.classList.toggle("ss-root--containers", mode === "containers");
            s.doc.dispatchEvent(new s.win.CustomEvent("spore-studio:mode", { detail: { mode } }));
            return true;
        },
        openScene: async (route) => { calls.push(["open", route]); if (route === "gone") { throw new Error("404"); } current = route; return route !== "stay"; },
        newScene: () => calls.push(["new"]),
        duplicateScene: (route, name) => calls.push(["duplicate", route, name]),
        deleteScene: (route) => calls.push(["delete", route]),
    };
    const api = Object.assign(s, {
        calls, answer: (next) => { answer = next; }, home: () => s.win.SporeStudioShell.homeVisible(),
        show: async () => { s.$("#ss-btn-home").click(); await settle(20); },
        cards: () => s.$$(".ss-hm-scene"),
        section: () => s.$$(".ss-hm__section").at(-1),
    });
    await api.show();
    return api;
}

test("one card per scene, A to Z, with size, boxes and a drawing of the visible boxes", async () => {
    const s = await boot();
    assert.deepEqual(s.cards().map((c) => c.querySelector(".ss-hm-card__name").textContent), ["Main <b>", "Zebra"]);
    assert.equal(s.cards()[0].querySelector(".ss-hm-card__sub").textContent, "Scene · 1920×1080 · 2 boxes");
    assert.equal(s.cards()[1].querySelector(".ss-hm-card__badge").textContent, "Off");
    assert.equal(s.section().querySelector(".ss-hm__count").textContent, "2");
    const draw = s.cards()[0].querySelector(".ss-hm-scene__draw");
    assert.equal(draw.getAttribute("viewBox"), "0 0 1920 1080");
    assert.equal(draw.querySelectorAll(".ss-hm-scene__box").length, 1, "hidden boxes aren't drawn");
});

test("no scenes: no empty section; a failed read says so and can be tried again", async () => {
    const s = await boot([]);
    assert.equal(s.section().hidden, true);
    s.answer({ status: 500, body: {} });
    await s.win.SporeHomeScenes.refresh();
    assert.equal(s.section().hidden, false);
    const note = s.section().querySelector(".ss-hm__empty");
    assert.equal(note.hidden, false);
    s.answer({ containers: SCENES });
    note.querySelector("button").click();
    await settle();
    assert.equal(note.hidden, true);
    assert.equal(s.cards().length, 2);
});

test("a card opens its scene from Templates and from Scenes, and goes back to the one that is open", async () => {
    const s = await boot();
    const open = async (i) => { s.cards()[i].querySelector(".ss-hm-card__open").click(); await settle(); };
    await open(0);
    assert.deepEqual(s.calls, [["mode", "containers", "main"]]);
    assert.equal(s.home(), false);
    await s.show();
    assert.equal(s.cards()[0].querySelector(".ss-hm-card__badge").textContent, "Open now");
    await open(0);
    assert.equal(s.calls.length, 1, "already open");
    assert.equal(s.home(), false);
    await s.show();
    await open(1);
    assert.deepEqual(s.calls[1], ["open", "zebra"]);
    assert.equal(s.home(), false);
    // Keep editing on the unsaved-changes question, or a scene that is gone: the home screen stays.
    s.answer({ containers: [Object.assign({}, SCENES[0], { route: "gone" }), Object.assign({}, SCENES[1], { route: "stay" })] });
    await s.show();
    await open(0);
    await open(1);
    assert.equal(s.home(), true);
});

test("the card's menu duplicates and deletes; the list follows", async () => {
    const s = await boot();
    const pick = async (label) => {
        s.cards()[0].querySelector(".ss-hm-card__more").click();
        s.$$(".ss-menu .ss-menu__item").find((b) => b.querySelector(".ss-menu__label").textContent === label).click();
        await settle();
    };
    await pick("Duplicate…");
    await pick("Delete…");
    assert.deepEqual(s.calls, [["duplicate", "main", "Main <b>"], ["delete", "main"]]);
    s.answer({ containers: [SCENES[0]] });
    s.cards()[0].querySelector(".ss-hm-card__more").focus();
    s.doc.dispatchEvent(new s.win.Event("spore-studio:scenes-changed"));
    await settle();
    assert.equal(s.cards().length, 1);
    assert.ok(s.cards()[0].contains(s.doc.activeElement), "focus goes to the card in its place");
});

test("the filter covers scenes too (also by the templates in them); arrow keys walk the cards", async () => {
    const s = await boot();
    const input = s.$("[data-hm='filter']");
    const type = (text) => { input.value = text; input.dispatchEvent(new s.win.Event("input")); };
    type("poll");
    assert.deepEqual(s.cards().map((c) => c.dataset.route), ["main"]);
    type("nothing-like-this");
    assert.equal(s.section().hidden, true);
    type("");
    assert.equal(s.cards().length, 2);
    const opens = s.cards().map((c) => c.querySelector(".ss-hm-card__open"));
    opens[0].focus();
    fire(s.win, opens[0], "keydown", { key: "ArrowRight" });
    assert.equal(s.doc.activeElement, opens[1]);
});

test("New scene goes to Scenes and asks for a name", async () => {
    const s = await boot();
    s.section().querySelector(".ss-hm__bar button").click();
    await settle();
    assert.deepEqual(s.calls, [["mode", "containers", undefined], ["new"]]);
    assert.equal(s.home(), false);
});

test("the scenes follow the order that the home screen has", async () => {
    const s = await boot();
    s.answer({ containers: [Object.assign({}, SCENES[0], { edited: 500 }), Object.assign({}, SCENES[1], { edited: 20 })] });
    s.doc.dispatchEvent(new s.win.Event("spore-studio:scenes-changed"));
    await settle();
    const routes = () => s.cards().map((c) => c.dataset.route);
    assert.deepEqual(routes(), ["main", "zebra"]);
    s.win.SporeHomeScenes.filter("", "edited");
    assert.deepEqual(routes(), ["zebra", "main"]);
});
