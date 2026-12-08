// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The arrow-key forwarder modules/uiwindows/spore_studio/editor_view.py injects into the app
// window: after a click in the Spore Studio editor iframe, arrows that land on the app page go to
// the editor; a tab strip focused afterwards (clicked or reached with Tab) keeps its arrows.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, readSource, run, fire, plain } from "./helpers/env.mjs";

function injectedScript() {
    const src = readSource("modules/uiwindows/spore_studio/editor_view.py");
    const m = /ui\.run_javascript\(\s*"""([\s\S]*?)"""/.exec(src);
    assert.ok(m, "the forwarder script is in editor_view.py");
    return m[1];
}

function setup() {
    const win = makeWindow({ url: "http://127.0.0.1:8080/" });
    const doc = win.document;
    doc.body.innerHTML = '<div class="q-tabs"><div class="q-tab" tabindex="0">Spore Studio</div></div>' +
        '<input id="search"><div class="spore-studio-host"><iframe></iframe></div>';
    const frame = { posted: [], postMessage(data) { this.posted.push(data); } };
    Object.defineProperty(doc.querySelector("iframe"), "contentWindow", { value: frame });
    run(win, injectedScript());
    run(win, injectedScript()); // injected once per page
    const editorClick = (source = frame) => win.dispatchEvent(Object.assign(new win.Event("message"),
        { data: { source: "mycelian-spore-editor", type: "spore-pointer" }, source }));
    const arrow = (target, init = {}) => fire(win, target, "keydown", Object.assign({ key: "ArrowRight" }, init));
    return { win, doc, frame, editorClick, arrow, tab: doc.querySelector(".q-tab") };
}

test("arrows are forwarded only after a click in the editor, from the page itself", () => {
    const { win, doc, frame, editorClick, arrow, tab } = setup();
    // nothing clicked in the editor yet: arrows stay with the page
    assert.equal(arrow(doc.body).defaultPrevented, false);
    assert.equal(frame.posted.length, 0);
    // a click in the editor leaves focus on the tab strip: it is moved off, arrows go to the editor
    tab.focus();
    editorClick();
    assert.equal(doc.activeElement, doc.body, "focus left the tab strip");
    const ev = arrow(doc.body, { shiftKey: true });
    assert.equal(ev.defaultPrevented, true);
    assert.deepEqual(plain(frame.posted), [{ source: "mycelian-host", type: "spore-nudge", key: "ArrowRight", shiftKey: true }]);
    // modifiers and other keys are not forwarded
    arrow(doc.body, { ctrlKey: true });
    fire(win, doc.body, "keydown", { key: "a" });
    assert.equal(frame.posted.length, 1);
});

test("a tab focused afterwards keeps its arrow keys; fields and other frames never forward", () => {
    const { win, doc, frame, editorClick, arrow, tab } = setup();
    editorClick();
    // keyboard: Tab to the tab strip
    fire(win, doc.body, "keydown", { key: "Tab" });
    tab.focus();
    assert.equal(arrow(tab).defaultPrevented, false);
    // mouse: a click anywhere on the app page
    editorClick();
    fire(win, tab, "pointerdown");
    assert.equal(arrow(doc.body).defaultPrevented, false);
    // even right after an editor click, a tab or a field holding focus keeps the arrows
    editorClick();
    assert.equal(arrow(tab).defaultPrevented, false);
    assert.equal(arrow(doc.getElementById("search")).defaultPrevented, false);
    // a message from some other window doesn't count as an editor click
    fire(win, tab, "pointerdown");
    editorClick({ postMessage() {} });
    assert.equal(arrow(doc.body).defaultPrevented, false);
    // the Spore Studio tab hidden: nothing to forward to
    editorClick();
    doc.querySelector(".spore-studio-host").remove();
    assert.equal(arrow(doc.body).defaultPrevented, false);
    assert.equal(frame.posted.length, 0);
});
