// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// The paused alerts overlay: when its icon is on screen.

import test from "node:test";
import assert from "node:assert/strict";
import { readSource, run } from "./helpers/env.mjs";
import { openPage } from "./helpers/overlay_runner.mjs";

function open(changes = {}) {
    const { elements } = JSON.parse(readSource("templates/template_configs/pausedalerts.json"));
    const settings = { ...Object.fromEntries(elements.map((e) => [e.id, e.value])), DefaultPaused: false, ...changes };
    const page = openPage(readSource("templates/pausedalerts.html"), settings);
    page.pause = (paused) => page.socket._recv(paused ? "alerts_paused" : "alerts_resumed", { paused });
    page.shown = () => page.doc.getElementById("pauseContainer").style.getPropertyValue("--Displayimg") === "block";
    page.icon = () => page.doc.getElementById("pauseIcon").src;
    return page;
}

test("auto hide takes the pause icon away after its delay", () => {
    for (const EnableAnimations of [true, false]) {
        const page = open({ AutoHide: true, HideDelay: 5, EnableAnimations });
        page.pause(true);
        page.clock.tick(4900);
        assert.equal(page.shown(), true);
        page.clock.tick(200);
        assert.equal(page.shown(), false);
        run(page.win, "updateDisplay();"); // the scene is shown again
        assert.equal(page.shown(), false, "still the same pause");
        page.pause(false);
        page.clock.tick(20000);
        page.pause(true);
        assert.equal(page.shown(), true, "a new pause shows it again");
    }
});

test("resuming after auto hide still says that alerts are back", () => {
    const page = open({ AutoHide: true, HideDelay: 5, EnableAnimations: true });
    page.pause(true);
    page.clock.tick(6000);
    page.pause(false);
    assert.equal(page.shown(), false);
    page.clock.tick(700);
    assert.equal(page.shown(), true);
    assert.match(page.icon(), /PlayBtnDM/);
    page.clock.tick(20000);
    assert.equal(page.shown(), false);
});

test("a delay from an earlier pause doesn't hide the next one", () => {
    const page = open({ AutoHide: true, HideDelay: 5, EnableAnimations: false });
    page.pause(true);
    page.clock.tick(3000);
    page.pause(false);
    page.pause(true);
    page.clock.tick(3000);
    assert.equal(page.shown(), true);
});

test("without auto hide, or once it is turned off, the icon stays", () => {
    const page = open({ AutoHide: false });
    page.pause(true);
    page.clock.tick(600000);
    assert.equal(page.shown(), true);
    const hidden = open({ AutoHide: true, HideDelay: 5 });
    hidden.pause(true);
    hidden.clock.tick(6000);
    run(hidden.win, "applyTemplateConfig({ AutoHide: false });");
    hidden.clock.tick(600000);
    assert.equal(hidden.shown(), true);
});
