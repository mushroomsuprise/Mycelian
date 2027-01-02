// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The "How do I…?" guides themselves (guides.js): matching a question, and the guides' data.

import test from "node:test";
import assert from "node:assert/strict";
import { blankModel } from "./helpers/editor_env.mjs";
import { plain } from "./helpers/env.mjs";
import { boot, combos, keyOf } from "./helpers/guides_env.mjs";

/* ------------------------------------------------------------------ matching */

test("questions find their guide; unknown ones only get the closest", async () => {
    const s = await boot();
    const ids = (q) => s.G.match(q).results.map((r) => r.guide.id);
    for (const [q, id] of [
        ["how can I make a sub goal?", "sub_goal"], ["follow goal", "sub_goal"], ["bits goal bar", "sub_goal"], ["How do I make a follow alert", "follow_alert"],
        ["popup when someone subscribes", "follow_alert"], ["show latest follower", "latest_follower"], ["starting soon screen", "starting_soon"],
        ["brb timer", "starting_soon"], ["let chat vote", "chat_poll"], ["show my chat", "chat_box"], ["rotating sponsors", "slideshow"], ["show my socials", "slideshow"], ["twitch chat box", "chat_box"], ["confetti on raids", "raid_confetti"], ["confeti when raided", "raid_confetti"],
        ["death counter", "death_counter"], ["subathon clock", "subathon"], ["heart rate graph", "heart_rate"], ["show my bpm", "heart_rate"],
        ["giveaway wheel", "giveaway"], ["chat and alerts in one scene", "scene"], ["my overlay doesn't react", "not_reacting"], ["nothing happens", "not_reacting"],
    ]) {
        const m = s.G.match(q);
        assert.equal(ids(q)[0], id, q);
        assert.ok(m.sure, q + " should be a real match");
    }
    for (const q of ["philharmonic orchestra", "how do I bake bread", "vtuber avatar", "translate captions"]) {
        const m = s.G.match(q);
        assert.equal(m.sure, false, q);
        assert.ok(m.results.length > 0, q);
    }
    assert.equal(s.G.match("").results.length, s.G.GUIDES.length);
    assert.equal(s.G.match("sub goal 250").results[0].answers.goal, 250);
    for (const [q, answers] of [["1,000 follower goal", { what: "follow", goal: 1000 }], ["10k follower goal", { what: "follow", goal: 10000 }],
        ["90 minute subathon timer", { hours: 1.5 }], ["2h subathon that adds 5 minutes per sub", { hours: 2 }], ["subathon that adds 5 minutes per sub", {}],
        ["1.5 hour subathon", { hours: 1.5 }], ["2 hour starting soon timer", { minutes: 120 }], ["10-minute brb screen", { minutes: 10, title: "Be right back" }],
        ["90 second starting soon timer", { minutes: 2 }], ["heart rate chart 3 hours", {}]]) {
        const m = s.G.match(q);
        assert.deepEqual(plain(m.results[0].answers), answers, q);
        assert.ok(m.sure, q);
    }
    assert.equal(s.G.byId("subathon").steps(s.G.defaults(s.G.byId("subathon"), { hours: 1.5 })).filter((x) => x.id === "start")[0].say.match(/to (\d+)/)[1], "5400");
    assert.equal(s.G.match("raid alert").results[0].answers.kind, "raid");
});

test("guide data: known block types, recipes, next guides and unique steps", async () => {
    const s = await boot({ models: { zz: blankModel("zz") } });
    const E = s.win.SporeStudioEditor;
    for (const g of s.G.GUIDES) {
        for (const n of g.next) { assert.ok(s.G.byId(n), g.id + " next " + n); }
        for (const type of Object.values(g.roles || {})) { assert.ok(E.propSchema(type).length, g.id + " block " + type); }
        for (const answers of combos(g)) {
            const steps = g.steps(s.G.defaults(g, Object.assign({ template: "zz" }, answers)));
            const keys = steps.map(keyOf);
            assert.equal(new Set(keys).size, keys.length, g.id + " has two steps named the same: " + keys);
            for (const st of steps) {
                assert.ok(s.R._internals.KINDS[st.kind], g.id + " kind " + st.kind);
                if (st.kind === "rule" && st.recipe) {
                    const id = E.addBlock(g.roles[st.role], {});
                    const recipe = E.ruleRecipes().find((r) => r.id === st.recipe);
                    assert.ok(recipe, g.id + ": no recipe " + st.recipe);
                    assert.equal(recipe.label, st.recipeName, g.id);
                    assert.ok(id);
                }
            }
        }
    }
});
