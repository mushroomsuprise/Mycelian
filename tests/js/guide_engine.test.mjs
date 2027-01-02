// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The guide player (guide_engine.js) in the real Spore Studio editor: every guide played from start
// to finish with every answer, corrections, undo, leaving and going on later, the OBS step, and the
// ways in (home, ⋯ menu, palette, the app).

import test from "node:test";
import assert from "node:assert/strict";
import { blankModel } from "./helpers/editor_env.mjs";
import { fire, settle, plain } from "./helpers/env.mjs";
import { boot, combos, keyOf, playThrough } from "./helpers/guides_env.mjs";

/* ------------------------------------------------------------------ every guide, start to finish */

const guideIds = (await boot()).G.GUIDES.map((g) => g.id);
for (const id of guideIds) {
    test("guide " + id + " builds its overlay with every answer", async () => {
        const probe = await boot();
        for (const answers of combos(probe.G.byId(id))) {
            const label = id + " " + JSON.stringify(answers);
            const models = id === "not_reacting" ? { broken: await brokenOverlay() } : {};
            const s = await boot({ models });
            const given = Object.assign({}, answers, id === "not_reacting" ? { template: "broken" } : {}, id === "starting_soon" ? { scene: "Live" } : {});
            s.R.start(id, given);
            const seen = await playThrough(s);
            const r = s.run();
            assert.ok(r && r.finished, label);
            for (const st of r.steps) { assert.ok(r.sticky[keyOf(st)] || r.was[keyOf(st)], label + " left out " + keyOf(st) + " in " + seen); }
            assert.equal(s.obs.added.length, 1, label);
            if (id === "scene") {
                assert.deepEqual(s.containers[r.scene].slots.map((x) => x.template), ["chat", "alerts"], label);
            } else {
                const made = s.models[r.template];
                assert.ok(made, label + " was saved");
                for (const type of Object.values(probe.G.byId(id).roles || {})) {
                    const wanted = r.steps.some((st) => st.kind === "add" && st.type === type);
                    assert.equal(made.elements.some((e) => e.type === type), wanted, label + " " + type);
                }
                /* What a test event would do is in the saved template, not only on the screen. */
                for (const st of r.steps.filter((x) => x.kind === "rule")) {
                    const el = made.elements.find((e) => e.id === r.roles[st.role]);
                    assert.ok(el.data_feed.some((f) => f.enabled !== false && st.test(f)), label + " saved rule " + st.id);
                }
            }
            assert.ok(s.text().includes("What next?"), label);
        }
    });
}

async function brokenOverlay() {
    const s = await boot({ models: { broken: blankModel("broken") } });
    const E = s.win.SporeStudioEditor;
    const id = E.addBlock("text", {});
    E.addRule(id, "last_follower");
    const m = plain(E.model());
    m.elements[0].data_feed[0].enabled = false;
    m.elements[0].data_feed[0].source.events = ["instant_alert"];
    m.preview_mocks = [{ event: "next_alert", alert_type: "follow", label: "Follow" }];
    return m;
}

/* ------------------------------------------------------------------ doing it by hand, mistakes, undo */

const goal = { what: "sub", gifts: "yes", look: "bar", goal: 50 };
async function upTo(s, key) {
    for (let i = 0; i < 30; i++) {
        await s.tick();
        if (keyOf(s.step()) === key) { return; }
        await s.press("auto");
        if (s.run().test) { s.run().test.hit = true; }
    }
    throw new Error("never reached " + key + ": " + s.text());
}

test("a step done by hand counts, and the ring follows what is needed next", async () => {
    const s = await boot();
    s.R.start("sub_goal", goal);
    await settle(12);
    assert.ok(s.$('[data-create-action="create"]'), "the form opens by itself");
    assert.equal(s.$('[data-create="name"]').value, "sub_goal");
    await s.tick();
    assert.equal(s.run().target, s.$('[data-create-action="create"]'));
    s.$('[data-create-action="create"]').click();
    await settle(20);
    await s.tick();
    assert.equal(keyOf(s.step()), "add:count");
    const palette = s.$('#ss-blocks-list .ss-block[data-block-type="counter"]');
    palette._rect = { left: 80, top: 200, width: 90, height: 60 };
    s.win.SporeStudioShell.collapsePanel();
    await s.tick();
    assert.equal(s.run().target.id, "ss-rail-add");
    s.win.SporeStudioShell.openPanel("add");
    await s.tick();
    assert.equal(s.run().target, palette);
    assert.equal(s.$(".ss-guide-ring").style.left, "75px");
    const id = s.win.SporeStudioEditor.addBlock("counter", {});
    await s.tick();
    assert.equal(keyOf(s.step()), "rule:count_them");
    assert.equal(s.run().roles.count, id);
    s.win.SporeStudioShell.showInspectorTab("design");
    await s.tick();
    assert.equal(s.run().target.getAttribute("data-tab"), "bindings");
    s.win.SporeStudioShell.showInspectorTab("behavior");
    await s.tick();
    assert.equal(s.run().target.getAttribute("data-recipe"), "count_subs");
    s.run().target.click();
    await settle(12);
    await s.tick();
    assert.ok(s.win.SporeStudioEditor.ruleWindow(), "the recipe opens the rule window");
    assert.match(s.text(), /Press Save rule/);
    assert.equal(s.run().target.getAttribute("data-fd"), "save");
    s.run().target.click();
    await settle(12);
    await s.tick();
    assert.equal(keyOf(s.step()), "set:text");
});

test("gifts left out: the guide leads to the filter, and corrects a saved rule", async () => {
    const s = await boot();
    s.R.start("sub_goal", Object.assign({}, goal, { gifts: "no", look: "number" }));
    await upTo(s, "rule:count_them");
    const E = s.win.SporeStudioEditor;
    E.selectElement(s.run().roles.count);
    s.win.SporeStudioShell.showInspectorTab("behavior");
    E.startRuleRecipe("count_subs");
    await settle(12);
    await s.tick();
    assert.match(s.text(), /turn Gift sub off/);
    assert.equal(s.run().target.getAttribute("data-step"), "filter");
    s.run().target.click();
    await settle(8);
    await s.tick();
    assert.equal(s.run().target.getAttribute("data-kind"), "giftsub");
    s.$('[data-fd="save"]').click();
    await settle(12);
    await s.tick();
    assert.equal(keyOf(s.step()), "rule:count_them", "a rule that counts gifts isn't what was asked for");
    assert.match(s.text(), /counts gifted subs too/);
    const el = () => E.model().elements.find((e) => e.id === s.run().roles.count);
    assert.equal(el().data_feed.length, 1);
    await s.press("auto");
    assert.equal(el().data_feed.length, 1, "the rule is corrected, not joined by another");
    assert.equal(keyOf(s.step()), "set:text");
});

test("Stream Deck rule by hand: the ring goes from the key to the exact action", async () => {
    const s = await boot();
    s.R.start("death_counter", { how: "deck" });
    await upTo(s, "rule:press");
    s.win.SporeStudioEditor.selectElement(s.run().roles.count);
    s.win.SporeStudioShell.showInspectorTab("behavior");
    const seen = [];
    for (let i = 0; i < 12 && keyOf(s.step()) === "rule:press"; i++) {
        await s.tick();
        const t = s.run().target;
        if (keyOf(s.step()) !== "rule:press") { break; }
        assert.ok(t, "nothing ringed: " + s.text());
        seen.push(t.getAttribute("data-target") || t.getAttribute("data-fd") || t.getAttribute("data-step") || t.getAttribute("data-tab") || t.textContent);
        t.click();
        await settle(12);
    }
    assert.deepEqual(seen.slice(-3), ["action", "counter_increment", "save"], seen.join(" > "));
    assert.notEqual(keyOf(s.step()), "rule:press");
});

test("wrong block, undone step, deleted block", async () => {
    const s = await boot();
    const E = s.win.SporeStudioEditor;
    s.R.start("sub_goal", goal);
    await upTo(s, "set:text");
    const other = E.addBlock("shape", {});
    await s.tick();
    assert.match(s.text(), /different block/);
    await s.press("act");
    assert.equal(E.selectedElement().id, s.run().roles.count);
    assert.ok(other);
    await s.press("auto");
    assert.equal(keyOf(s.step()), "set:remember");
    E.editElement(s.run().roles.count, (el) => { el.data_feed = []; });
    await s.tick();
    assert.equal(keyOf(s.step()), "rule:count_them");
    assert.match(s.text(), /got undone/);
    await s.press("auto");
    assert.equal(keyOf(s.step()), "set:remember", "what was done after it still counts");
    E.selectElement(s.run().roles.count);
    E.deleteSelected();
    await s.tick();
    assert.equal(keyOf(s.step()), "add:count");
});

test("another overlay, home and Scenes: the guide holds its place and leads back", async () => {
    const s = await boot({ models: { mine: blankModel("mine") } });
    const E = s.win.SporeStudioEditor;
    s.R.start("raid_confetti", {});
    await upTo(s, "save:");
    await s.press("auto");
    await s.tick();
    assert.equal(keyOf(s.step()), "obs:");
    await E.openTemplate("mine");
    await s.tick();
    assert.match(s.text(), /different overlay is open/);
    assert.equal(keyOf(s.step()), "obs:");
    await s.press("act");
    assert.equal(E.model().template_name, "raid_confetti");
    s.win.SporeStudioShell.showHome();
    await s.tick();
    assert.match(s.text(), /waiting in the editor/);
    await s.press("act");
    await s.win.MycelianContainerEditor.setMode("containers");
    await s.tick();
    assert.match(s.text(), /not in Scenes/);
    await s.press("act");
    await s.tick();
    assert.match(s.text(), /Put it on stream/);
    delete s.models.raid_confetti;
    await E.openTemplate("mine");
    s.E.state.templates.spore = ["mine"];
    await s.tick();
    assert.match(s.text(), /is gone/);
});

test("adding to the open overlay leaves its own blocks alone", async () => {
    const mine = blankModel("mine");
    const s0 = await boot({ models: { mine } });
    s0.win.SporeStudioEditor.addBlock("counter", {});
    const s = await boot({ models: { mine: plain(s0.win.SporeStudioEditor.model()) } });
    const old = s.win.SporeStudioEditor.model().elements[0].id;
    s.R.ask({ id: "sub_goal" });
    s.$('[data-ask="where"] [data-value="open"]').click();
    s.$('[data-ask-do="start"]').click();
    await settle(8);
    await s.tick();
    assert.equal(s.run().template, "mine");
    assert.equal(keyOf(s.step()), "add:count", "the counter that was there isn't taken for the new one");
    await playThrough(s);
    assert.ok(s.run().finished);
    assert.notEqual(s.run().roles.count, old);
    assert.equal(s.models.mine.elements.filter((e) => e.type === "counter").length, 2);
});

/* ------------------------------------------------------------------ testing and OBS */

test("a test nobody sees react asks, and looks for the reason", async () => {
    const s = await boot();
    s.R.start("latest_follower", {});
    await upTo(s, "try:");
    await s.press("auto");
    assert.equal(s.sent.length, 1);
    assert.equal(s.sent[0].alert_type, "follow");
    assert.match(s.text(), /Watch the preview/);
    s.clock.tick(8000);
    await settle(8);
    assert.match(s.text(), /Did it react/);
    s.$('.ss-guide [data-guide="act"]').click();
    await settle(12);
    await s.tick();
    assert.equal(s.run().guide.id, "not_reacting");
    assert.equal(s.run().template, "latest_follower");
    await playThrough(s);
    assert.match(s.text(), /Every check passed/);
    await s.press("finish");
    assert.equal(s.run().guide.id, "latest_follower", "back to the guide that sent you there");
    assert.equal(keyOf(s.step()), "try:");
});

test("the test waits for the preview page, and one that never loads or never got it isn't watched", async () => {
    const s = await boot({ previewUp: false });
    s.R.start("latest_follower", {});
    await upTo(s, "save:").catch(() => {});
    assert.equal(keyOf(s.step()), "try:");
    s.$('.ss-guide [data-guide="auto"]').click();
    await settle(12);
    s.clock.tick(3000);
    await settle(12);
    assert.match(s.text(), /Loading the preview/);
    assert.equal(s.sent.length, 0, "nothing is sent to a page that isn't there yet");
    assert.ok(!s.run().test);
    s.page.up = true;
    for (let i = 0; i < 5; i++) { s.clock.tick(200); await settle(8); }
    assert.equal(s.sent.length, 1);
    assert.equal(s.run().test.state, "watching");
    s.doc.dispatchEvent(new s.win.CustomEvent("spore-studio:test-failed", { detail: {} }));
    assert.equal(s.run().test, null, "a test event that never arrived isn't waited for");

    const t = await boot({ previewUp: false });
    t.R.start("latest_follower", {});
    await upTo(t, "save:").catch(() => {});
    t.$('.ss-guide [data-guide="auto"]').click();
    for (let i = 0; i < 110; i++) { t.clock.tick(130); await settle(3); }
    await t.tick();
    assert.equal(t.run().busy, false);
    assert.match(t.text(), /Press the “Follow” test button/);
});

test("a subathon clock that only ticks hasn't reacted; its added time has", async () => {
    const s = await boot();
    s.R.start("subathon", { hours: 1, bits: "no" });
    await upTo(s, "try:");
    const page = s.doc.createElement("div");
    page.innerHTML = '<div class="spore-subathon-time">1:00:00</div><div class="spore-subathon-added"></div>';
    s.$("#ss-preview-iframe").contentDocument = { body: page, getElementById: (id) => (id === s.run().roles.clock ? page : null) };
    await s.press("auto");
    assert.equal(s.run().test.nodes.map((n) => n.className).join(), "spore-subathon-added");
});

test("a check that finds nothing gives tips and goes on, without starting itself again", async () => {
    const m = await brokenOverlay();
    m.elements[0].data_feed[0].enabled = true;
    m.elements[0].data_feed[0].source.events = ["next_alert"];
    const s = await boot({ models: { broken: m } });
    s.R.start("not_reacting", { template: "broken" });
    await upTo(s, "try:");
    await s.press("auto");
    s.clock.tick(8000);
    await settle(8);
    await s.press("act");
    assert.match(s.text(), /press ▶ on the rule/);
    assert.equal(s.run().back, null);
    await s.press("act");
    assert.equal(keyOf(s.step()), "obs:");
    await playThrough(s);
    assert.match(s.text(), /One thing is left/);
    assert.doesNotMatch(s.text(), /Every check passed/);
});

test("closing a finished check keeps the guide that sent you there", async () => {
    const s = await boot();
    s.R.start("latest_follower", {});
    await upTo(s, "try:");
    await s.press("auto");
    s.clock.tick(8000);
    await settle(8);
    await s.press("act");
    await playThrough(s);
    s.$(".ss-guide__x").click();
    await settle(5);
    assert.equal(s.R._internals.left().id, "latest_follower");
});

test("an overlay with Stream Deck keys of its own gets a new key for the guide", async () => {
    const spin = { name: "Spin the wheel", description: "", event: "mine_spin", default_data: {} };
    const s = await boot({ models: { mine: blankModel("mine", { streamdeck_options: { description: "", actions: { action_1: spin } } }) } });
    s.R.start("death_counter", { how: "deck", label: "Deaths" }, { useOpen: true, template: "mine" });
    await upTo(s, "key:count");
    await upTo(s, "try:");
    const m = s.win.SporeStudioEditor.model();
    assert.deepEqual(plain(m.streamdeck_options.actions.action_1), spin);
    assert.equal(m.streamdeck_options.actions.action_2.name, "Deaths +1");
    assert.equal(m.elements[0].data_feed[0].source.streamdeck_action, "action_2");
    await s.press("auto");
    assert.equal(s.sent[0].event, m.streamdeck_options.actions.action_2.event);
});

test("doing the step for you closes an open rule window, so it can't undo it", async () => {
    const s = await boot();
    s.R.start("sub_goal", Object.assign({}, goal, { gifts: "no" }));
    await upTo(s, "rule:count_them");
    const E = s.win.SporeStudioEditor;
    E.addRule(s.run().roles.count, "count_subs");
    await s.tick();
    s.$('.ss-feed [data-feed-btn="edit"]').click();
    await settle(6);
    await s.tick();
    assert.ok(E.ruleWindow());
    await s.press("auto");
    assert.equal(E.ruleWindow(), null);
    assert.notEqual(keyOf(s.step()), "rule:count_them");
});

test("OBS: not connected shows the address and ends by itself once OBS loads it", async () => {
    const s = await boot({ obs: { connected: false, enabled: false, scenes: [], url: "http://127.0.0.1:5000/raid_confetti", width: 1920, height: 1080 } });
    s.R.start("raid_confetti", {});
    await upTo(s, "save:");
    await s.press("auto");
    await s.tick();
    assert.match(s.text(), /add it by hand/);
    assert.match(s.text(), /Width to 1920 and Height to 1080/);
    assert.equal(s.$(".ss-guide__copy input").value, "http://127.0.0.1:5000/raid_confetti");
    s.obs.open = true;
    s.clock.tick(3500);
    await settle(12);
    await s.tick();
    assert.ok(s.run().finished);
});

test("OBS: a refused source says why and can be tried again; no answer too", async () => {
    let status = { error: "x" };
    const s = await boot({ obsAdd: { status: 400, body: { error: "OBS isn't connected. Open OBS, then try again." } } });
    s.R.start("raid_confetti", {});
    await upTo(s, "save:");
    await s.press("auto");
    await s.tick();
    await s.press("obs-add");
    assert.match(s.text(), /Open OBS, then try again/);
    assert.ok(!s.run().finished);
    const t = await boot({ obsStatus: () => ({ status: 500, body: { error: "OBS didn't answer." } }) });
    t.R.start("raid_confetti", {});
    await upTo(t, "save:");
    await t.press("auto");
    await t.tick();
    assert.match(t.text(), /OBS didn't answer/);
    assert.ok(status);
});

/* ------------------------------------------------------------------ leaving and going on */

test("a guide goes on after the editor was closed", async () => {
    const s = await boot();
    s.R.start("sub_goal", Object.assign({}, goal, { goal: 75 }));
    await upTo(s, "set:text");
    s.win.SporeStudioEditor.saveNow();
    await settle(10);
    s.doc.querySelector(".ss-guide__x").click();
    await settle(6);
    assert.equal(s.card(), null);
    assert.match(s.$(".ss-guide-pill").textContent, /Continue: Make a sub, follow or bits goal/);
    s.clock.tick(1000);
    await settle(6);
    const kept = plain(s.uiPrefs);
    assert.ok(JSON.stringify(kept["mycelian-spore-guide"]).length < 4000);
    const again = await boot({ models: plain(s.models), boot: { uiPrefs: kept } });
    again.clock.tick(50);
    await settle(10);
    again.$('.ss-guide-pill [data-guide="resume"]').click();
    await settle(20);
    await again.tick();
    assert.equal(keyOf(again.step()), "set:text");
    assert.equal(again.run().answers.goal, 75);
    await playThrough(again);
    assert.ok(again.run().finished);
    await again.press("finish");
    assert.equal(again.R.running(), false);
    assert.ok(again.$(".ss-guide-pill").hidden);
});

test("what next opens the related guide's questions; forgetting drops the offer", async () => {
    const s = await boot();
    s.R.start("chat_poll", {});
    await playThrough(s);
    s.$('.ss-guide [data-next="giveaway"]').click();
    await settle(6);
    assert.equal(s.$(".ss-ask .ss-modal__title").textContent, "Make a giveaway screen");
    s.$('[data-ask-do="start"]').click();
    await settle(12);
    assert.equal(s.run().guide.id, "giveaway");
    s.R._internals.pause();
    s.$('.ss-guide-pill [aria-label="Forget this guide"]').click();
    assert.ok(s.$(".ss-guide-pill").hidden);
    assert.equal(s.R._internals.left(), null);
});

/* ------------------------------------------------------------------ the ways in */

test("the ask window: search, closest guides, questions, bad numbers", async () => {
    const s = await boot();
    s.R.ask();
    assert.equal(s.$$(".ss-ask__row").length, s.G.GUIDES.length);
    const input = s.$(".ss-ask__input");
    const type = (v) => { input.value = v; input.dispatchEvent(new s.win.Event("input", { bubbles: true })); };
    type("bake bread");
    assert.match(s.$(".ss-ask__note").textContent, /no guide for exactly that/);
    type("how can I make a sub goal of 120?");
    assert.equal(s.$(".ss-ask__row").getAttribute("data-guide-id"), "sub_goal");
    s.$(".ss-ask__row").click();
    assert.equal(s.$("#ss-ask-goal").value, "120");
    assert.ok(s.$('[data-ask="gifts"]'));
    s.$('[data-ask="what"] [data-value="follow"]').click();
    assert.equal(s.$('[data-ask="gifts"]'), null, "gifts only make sense for subs");
    s.$("#ss-ask-goal").value = "-4";
    s.$("#ss-ask-goal").dispatchEvent(new s.win.Event("input", { bubbles: true }));
    s.$('[data-ask-do="start"]').click();
    assert.equal(s.$("#ss-ask-goal").getAttribute("aria-invalid"), "true");
    assert.equal(s.R.running(), false);
    s.$("#ss-ask-goal").value = "80";
    s.$("#ss-ask-goal").dispatchEvent(new s.win.Event("input", { bubbles: true }));
    s.$('[data-ask-do="start"]').click();
    await settle(8);
    assert.equal(s.run().answers.goal, 80);
    assert.equal(s.$('[data-create="name"]').value, "follow_goal");
});

test("the ask window: the Enter that opens a guide doesn't also start it", async () => {
    const s = await boot();
    s.R.ask();
    const input = s.$(".ss-ask__input");
    input.value = "sub goal";
    input.dispatchEvent(new s.win.Event("input", { bubbles: true }));
    fire(s.win, input, "keydown", { key: "Enter" });
    await settle(8);
    assert.ok(s.$('[data-ask="what"]'), "its questions are shown");
    assert.equal(s.R.running(), false);
    fire(s.win, s.$("#ss-ask-goal"), "keydown", { key: "Enter" });
    await settle(8);
    assert.equal(s.R.running(), true, "a second Enter starts it");
});

test("test buttons and counters go by the names they have on screen", async () => {
    let s = await boot();
    s.R.start("death_counter", { how: "deck" });
    await upTo(s, "key:count");
    s.win.SporeStudioEditor.editModel((m) => {
        m.streamdeck_options.actions.action_1 = { name: "New key", description: "", event: "death_counter_action_1", default_data: {} };
    });
    await upTo(s, "try:");
    s.win.SporeStudioEditor.openPreview();
    await settle(12);
    await s.tick();
    assert.match(s.text(), /Press the “New key” test button/);

    s = await boot({ models: { mine: Object.assign({}, blankModel("mine"), { elements: [
        { id: "counter1", type: "counter", props: { text: "{value}" }, counter: { counter_id: "counter1", format: "{value}" }, position: { x: 0, y: 0 }, size: { w: 100, h: 40 } }] }) } });
    s.R.ask({ id: "sub_goal" });
    s.$('[data-ask="where"] [data-value="open"]').click();
    s.$('[data-ask-do="start"]').click();
    await settle(8);
    await upTo(s, "set:fill");
    const label = s.E.listCountersInModel().find((c) => c.id !== "counter1").label;
    s.win.SporeStudioEditor.selectElement(s.run().roles.bar);
    s.win.SporeStudioShell.showInspectorTab("design");
    await s.tick();
    s.run().target.closest("details").setAttribute("open", "");
    await s.tick();
    assert.match(s.text(), new RegExp("Pick “" + label + "” here"));
});

test("home, the ⋯ menu, the palette and the app all lead to the guides", async () => {
    const s = await boot({ models: { zz: blankModel("zz") } });
    s.win.SporeStudioShell.showHome();
    const form = s.$("#ss-home .ss-hm-ask__form");
    form.querySelector("input").value = "death counter";
    form.dispatchEvent(new s.win.Event("submit", { bubbles: true, cancelable: true }));
    assert.equal(s.$(".ss-ask__row").getAttribute("data-guide-id"), "death_counter");
    s.$(".ss-ask [data-modal-close]").click();
    assert.equal(s.$(".ss-ask"), null);
    s.win.SporeStudioShell.hideHome();
    s.$("#ss-btn-more").click();
    const item = s.$$(".ss-menu__item").find((n) => /How do I/.test(n.textContent));
    item.click();
    assert.ok(s.$(".ss-ask"));
    s.$(".ss-ask [data-modal-close]").click();
    s.$("#ss-cmdk-open").click();
    const q = s.$(".ss-pal input");
    q.value = "how can i make a sub goal?";
    q.dispatchEvent(new s.win.Event("input", { bubbles: true }));
    const first = s.$(".ss-pal__item");
    assert.match(first.textContent, /How do I make a sub goal/);
    first.click();
    s.clock.tick(50);
    await settle(6);
    assert.equal(s.$(".ss-ask .ss-modal__title").textContent, "Make a sub, follow or bits goal");
    s.$(".ss-ask [data-modal-close]").click();
    const linked = await boot({ models: { zz: blankModel("zz") }, boot: { url: "http://127.0.0.1:5000/spore-studio?template=zz&guide=subathon" } });
    linked.clock.tick(600);
    await settle(6);
    assert.equal(linked.$(".ss-ask .ss-modal__title").textContent, "Make a subathon timer");
});

test("scene guide: goes on in its own scene, asks before dropping edits, follows a new web address", async () => {
    const scene = (route) => ({ name: route, route, width: 1920, height: 1080, background: "transparent", spacing: 0, snap: 10, enabled: true, slots: [] });
    const s = await boot({ containers: { a_first: scene("a_first"), mine: scene("mine") } });
    const C = s.win.MycelianContainerEditor;
    s.R.start("scene", {});
    await settle(10);
    s.run().scene = "mine";
    s.R._internals.pause();
    await C.setMode("templates");
    s.$('[data-guide="resume"]').click();
    await settle(30);
    assert.equal(C.currentRoute(), "mine");

    C.addTemplate("chat");
    await settle(10);
    assert.ok(C.isDirty());
    const answer = C.openScene("a_first");
    await settle(6);
    const keep = s.$$(".ss-modal__foot .ss-btn").find((b) => b.textContent.trim() === "Keep editing");
    assert.ok(keep, "asks before unsaved edits are dropped");
    keep.click();
    await settle(6);
    assert.equal(await answer, false);
    assert.equal(C.currentRoute(), "mine");
    assert.ok(C.isDirty());

    s.doc.dispatchEvent(new s.win.CustomEvent("spore-studio:scene-renamed", { detail: { from: "mine", to: "main_scene" } }));
    assert.equal(s.run().scene, "main_scene");
});

test("scene guide: a scene that was there already isn't taken for the new one", async () => {
    const old = { name: "Old", route: "old", width: 1920, height: 1080, background: "transparent", spacing: 0, snap: 10, enabled: true, slots: [] };
    const s = await boot({ containers: { old } });
    s.R.start("scene", {});
    await settle(6);
    await s.press("auto");
    await settle(12);
    await s.tick();
    assert.equal(s.win.MycelianContainerEditor.currentRoute(), "old");
    assert.equal(s.run().scene, "");
    assert.equal(s.step().kind, "scene_new");
    assert.match(s.text(), /Use the open scene/);
    await s.press("act");
    assert.equal(s.run().scene, "old");
    assert.equal(keyOf(s.step()), "scene_add:add_chat");
});

test("unsaved work is asked about once before a guide starts its overlay", async () => {
    const s = await boot({ models: { zz: blankModel("zz") } });
    s.win.SporeStudioEditor.addBlock("text", {});
    s.R.start("chat_poll", {});
    await settle(8);
    await s.tick();
    assert.match(s.text(), /unsaved changes/);
    await s.press("auto");
    await s.press("auto");
    assert.equal(s.$$(".ss-create-overlay").length, 1);
});
