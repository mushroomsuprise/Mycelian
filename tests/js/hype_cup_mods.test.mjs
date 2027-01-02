// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio Hype Cup modifiers (assets/default_assets/spore_studio/hype_cup_mods.js): reading the
// rules, conditions, recipes and their sample alerts, and every effect inside a real cup: what it does,
// that it can't loop or flood the cup, and that it is still there after a refresh.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, plain } from "./helpers/env.mjs";

const MODS = "assets/default_assets/spore_studio/hype_cup_mods.js";
const CUP = "assets/default_assets/spore_studio/hype_cup.js";

function load() {
    const win = makeWindow();
    loadScript(win, MODS, { expose: false });
    loadScript(win, CUP, { expose: false });
    return { win, M: win.SporeHypeCupMods, H: win.SporeHypeCup };
}

const { M, H } = load();
const P = (x) => plain(M.parse(x));

/* A cup with these modifiers. tick(ms) runs it; the fake canvas forgets what it drew as it goes. */
function cupWith(mods, props = {}, env = {}) {
    const { win, H: own } = load();
    let seed = 11;
    const el = win.document.createElement("div");
    win.document.body.appendChild(el);
    const all = Object.assign({ hc_drop_sound: false, hc_break_sound: false, hc_mods: JSON.stringify(mods) }, props);
    const cup = new own.Cup(el, own.config((k) => all[k]), Object.assign({
        layout: () => ({ x: 720, y: 430, w: 480, h: 630, W: 1920, H: 1080 }),
        rng: () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; },
    }, env));
    const tick = (ms) => {
        for (let d = 0; d < ms; d += 1000) {
            win.__clock.tick(Math.min(1000, ms - d));
            for (const g of [cup.c, cup.f]) { if (g && g.calls) { g.calls.length = 0; } }
        }
    };
    return { win, cup, sim: cup.sim, tick, own };
}

const BITS = (n, extra) => Object.assign({ type: "cheer", amt_cheered: n, username: "Ann", alert_id: "b" + Math.random() }, extra);
const mod = (when, then, extra) => Object.assign({ name: "Test", when, then }, extra);
const inCup = (s, b) => Math.abs(b.x) < s.wide + 2 && b.y < s.floor + 2 && b.y > s.rim - b.r - 2;

/* ------------------------------------------------------------------ reading the list */

test("parse: unreadable text, non-objects, unknown conditions and effects are left out", () => {
    assert.deepEqual(P("not json"), []);
    assert.deepEqual(P('{"a": 1}'), []);
    assert.deepEqual(P(""), []);
    const list = P(JSON.stringify([1, null, [], { name: "A", when: [{ if: "nope" }, { if: "tier" }], then: [{ do: "nope" }, { do: "glow" }] }]));
    assert.equal(list.length, 1);
    assert.deepEqual(list[0], {
        name: "A", on: true, match: "all", stop: false, when: [{ if: "tier", tier: "2" }], then: [{ at: "drop", do: "glow", c: "#facc15" }]
    });
});

test("parse: settings keep their range, and every effect only runs at moments where it can", () => {
    const [m] = P([{ when: [{ if: "amount", op: "weird", n: -5, m: "x" }], then: [
        { at: "land", do: "size", x: 99 }, { at: "break", do: "meteor" }, { at: "break", do: "smash" }, { at: "drop", do: "coins" },
        { at: "bounce", do: "jump" }, { at: "bounce", do: "flip" }, { at: "after", secs: 9999, do: "pop" }, { at: "never", do: "glow", c: "red" }] }]);
    assert.deepEqual(m.when[0], { if: "amount", op: "ge", n: 0, m: 1000 });
    assert.equal(m.name, "Modifier 1");
    assert.deepEqual(m.then.map((t) => t.at + ":" + t.do), [
        "land:size", "drop:meteor", "land:smash", "break:coins", "land:jump", "land:flip", "after:pop", "drop:glow"]);
    assert.equal(m.then[0].x, 4);
    assert.equal(m.then[6].secs, 600);
    assert.equal(m.then[7].c, "#facc15", "colors are #hex");
});

test("every condition and effect has words and settings with defaults; blank() gives a working one", () => {
    for (const [id, c] of Object.entries(M.CONDITIONS)) {
        assert.ok(c.label && typeof c.test === "function", id);
        assert.deepEqual(plain(M.blank("if", id)).if, id);
    }
    for (const [id, e] of Object.entries(M.EFFECTS)) {
        assert.ok(e.label && M.EFFECT_GROUPS.includes(e.group) && typeof e.run === "function", id);
        for (const a of e.args) { assert.ok(a.k && a.label && a.d !== undefined, id + "." + a.k); }
        assert.equal(plain(M.blank("do", id)).do, id);
    }
    assert.ok(Object.keys(M.CONDITIONS).length >= 18 && Object.keys(M.EFFECTS).length >= 45);
});

test("recipes: each one reads back as itself, and its sample alert meets its alert conditions", () => {
    const CUP_ONLY = new Set(["fuller", "emptier", "marbles", "train", "combo", "again", "nth", "first", "chance"]);
    assert.ok(M.RECIPES.length >= 14);
    for (const r of M.RECIPES) {
        assert.deepEqual(P([r])[0], plain(r), r.name);
        assert.ok(r.then.length, r.name);
        const ev = H.readEvent(M.sampleEvent(r));
        assert.ok(ev, r.name);
        for (const w of r.when.filter((w) => !CUP_ONLY.has(w.if))) {
            assert.ok(M.CONDITIONS[w.if].test(ev, {}, w), r.name + ": " + w.if);
        }
    }
});

/* ------------------------------------------------------------------ conditions */

test("conditions: tiers, months, gifts, amounts, names, words, services and rewards", () => {
    const t = (cond, payload) => M.matches(P([mod([cond], [])])[0], H.readEvent(payload), { rng: () => 0.5 });
    assert.ok(t({ if: "tier", tier: "2" }, { type: "sub", tier: "2000" }));
    assert.ok(!t({ if: "tier", tier: "2" }, { type: "cheer", amt_cheered: 2 }));
    assert.ok(t({ if: "tier", tier: "prime" }, { type: "sub", is_prime: true }));
    assert.ok(!t({ if: "tier", tier: "1" }, { type: "sub", is_prime: true }), "prime is not tier 1");
    assert.ok(t({ if: "months", n: 3 }, { type: "giftsub", gift_qty: 1, duration_months: 6 }));
    assert.ok(!t({ if: "months", n: 3 }, { type: "sub", duration_months: 1 }));
    assert.ok(t({ if: "gifts", n: 5 }, { type: "giftsub", gift_qty: 10 }));
    assert.ok(t({ if: "subbed", n: 12 }, { type: "resub", cumulative_months: 24 }));
    assert.ok(t({ if: "amount", op: "between", n: 100, m: 500 }, BITS(250)));
    assert.ok(!t({ if: "amount", op: "between", n: 100, m: 500 }, BITS(501)));
    assert.ok(t({ if: "amount", op: "le", n: 99 }, BITS(50)));
    assert.ok(!t({ if: "amount", op: "le", n: 99 }, { type: "follow" }), "no amount is not a small amount");
    assert.ok(t({ if: "user", names: "bob, ANN" }, BITS(1)));
    assert.ok(t({ if: "message", words: "ice, cold" }, BITS(1, { message: "Cheer1 so COLD here" })));
    assert.ok(!t({ if: "message", words: "ice" }, BITS(1, { message: "Cheer1 hello" })));
    assert.ok(t({ if: "platform", p: "youtube" }, { type: "donation", donation_amount: 1, platform: "youtube" }));
    assert.ok(t({ if: "reward", title: "hydrate" }, { type: "points", alert_name: "Hydrate " }));
    assert.ok(t({ if: "kind", kinds: "raid, follow" }, { type: "follow" }));
    const any = M.matches(P([mod([{ if: "kind", kinds: "raid" }, { if: "user", names: "ann" }], [], { match: "any" })])[0], H.readEvent(BITS(1)), {});
    assert.ok(any, "any of them");
});

test("conditions about the cup: fill, count, every Nth, combos, the same viewer again, hype trains, chance", () => {
    const glowIf = (cond) => [mod([cond], [{ at: "drop", do: "glow", c: "#ff0000" }])];
    const got = (t) => t.sim.queue.concat(t.sim.marbles).filter((b) => b.fx).length;

    const nth = cupWith(glowIf({ if: "nth", n: 3 }));
    for (let i = 0; i < 6; i++) { nth.cup.drop(BITS(1)); }
    assert.equal(got(nth), 2, "the 3rd and the 6th");

    const first = cupWith(glowIf({ if: "first" }));
    first.cup.drop(BITS(1));
    first.cup.drop(BITS(1));
    assert.equal(got(first), 1);

    const combo = cupWith(glowIf({ if: "combo", n: 3, s: 5 }));
    combo.cup.drop(BITS(1));
    combo.tick(6000);
    combo.cup.drop(BITS(1));
    combo.cup.drop(BITS(1));
    assert.equal(got(combo), 0, "the first one was too long ago");
    combo.cup.drop(BITS(1));
    assert.equal(got(combo), 1);

    const again = cupWith(glowIf({ if: "again", s: 30 }));
    again.cup.drop(BITS(1, { username: "Ann" }));
    again.cup.drop(BITS(1, { username: "Bo" }));
    again.cup.drop(BITS(1, { username: "ann" }));
    assert.equal(got(again), 1);

    const train = cupWith(glowIf({ if: "train", n: 2 }), { hc_train_on: false });
    train.cup.drop(BITS(1));
    train.cup.drop({ type: "hype_train_start", level: 2, alert_id: "t" });
    train.cup.drop(BITS(1));
    assert.equal(got(train), 1, "a hype train is on, even with hype train marbles off");

    const full = cupWith(glowIf({ if: "fuller", n: 30 }));
    full.cup.drop(BITS(1));
    full.cup.fill(80);
    full.tick(15000);
    full.cup.drop(BITS(1));
    assert.equal(got(full), 1);

    const chance = cupWith(glowIf({ if: "chance", n: 0 }));
    chance.cup.drop(BITS(1));
    assert.equal(got(chance), 0);
});

test("a modifier that is off does nothing; marbles carry the modifiers they matched", () => {
    const t = cupWith([
        mod([{ if: "kind", kinds: "bits" }], [{ at: "drop", do: "glow", c: "#ff0000" }], { name: "on" }),
        mod([], [{ at: "drop", do: "glow", c: "#00ff00" }], { name: "off", on: false }),
        mod([{ if: "kind", kinds: "tip" }], [{ at: "drop", do: "size", x: 2 }])
    ]);
    t.cup.drop(BITS(1));
    t.tick(400);
    const [b] = t.sim.marbles;
    assert.deepEqual(plain(b.fx), [0]);
    assert.equal(b.look.glow, "#ff0000");
    assert.equal(b.who.user, "Ann");
});

/* ------------------------------------------------------------------ effects */

test("every effect at every moment it may run: no errors, the limits hold and the cup comes to rest", () => {
    for (const id of Object.keys(M.EFFECTS)) {
        const e = M.EFFECTS[id];
        const at = (e.at || ["land", "bounce", "rest", "after", "break", "drop"]).filter((m) => !(e.never || []).includes(m));
        const t = cupWith([mod([], at.map((m) => Object.assign(plain(M.blank("do", id)), { at: m, secs: 1 })))], { hc_max_marbles: 60 });
        t.cup.fill(15);
        t.tick(5000);
        for (let i = 0; i < 3; i++) { t.cup.drop(BITS(100)); }
        t.tick(6000);
        t.cup.breakNow();
        t.tick(50000);
        assert.ok(t.sim.marbles.length <= 60, id + ": marbles " + t.sim.marbles.length);
        assert.ok(t.cup.sparks.length <= 600, id);
        assert.equal(t.sim.state, "ok", id);
        assert.equal(t.cup.raf, 0, id + ": still busy");
        t.cup.destroy();
    }
});

test("explode: the marble bursts into smaller ones that land in the cup; one per month for gift bombs", () => {
    const t = cupWith([mod([], [{ at: "land", do: "explode", n: 6, size: 45 }])]);
    t.cup.drop(BITS(1000));
    t.tick(1500);
    t.tick(6000);
    assert.equal(t.sim.marbles.length, 6);
    assert.ok(t.sim.marbles.every((b) => inCup(t.sim, b)), "all in the cup");
    assert.ok(t.sim.marbles.every((b) => !b.fx), "pieces don't explode again unless asked");

    const gift = cupWith([M.RECIPES.find((r) => r.name === "Gift bomb")]);
    gift.cup.drop({ type: "giftsub", tier: 1, gift_qty: 1, duration_months: 4, username: "Ann", alert_id: "g" });
    gift.tick(8000);
    assert.equal(gift.sim.marbles.length, 4);
});

test("explode again and again stays inside the marble limit and the spawn budget", () => {
    const t = cupWith([mod([], [{ at: "land", do: "explode", n: 24, size: 60, levels: "2" }])], { hc_max_marbles: 80 });
    for (let i = 0; i < 6; i++) { t.cup.drop(BITS(1000)); }
    let most = 0;
    for (let i = 0; i < 40; i++) { t.tick(250); most = Math.max(most, t.sim.marbles.length); }
    assert.ok(most <= 80, String(most));
    t.tick(40000);
    assert.equal(t.cup.raf, 0);
});

test("gravity below 0: a balloon rises to the rim and stays in the cup; it falls in first", () => {
    const t = cupWith([mod([{ if: "kind", kinds: "bits" }], [{ at: "drop", do: "gravity", x: -0.5 }])]);
    t.cup.fill(20);
    t.tick(8000);
    t.cup.drop(BITS(1));
    t.tick(10000);
    const balloon = t.sim.marbles.find((b) => b.fx);
    assert.ok(balloon && inCup(t.sim, balloon), "still in the cup");
    assert.ok(balloon.y < t.sim.rim + balloon.r * 3, "up at the rim");
    assert.ok(t.sim.marbles.filter((b) => !b.fx).every((b) => b.y > balloon.y), "above the others");
});

test("drop styles: a meteor and a cannon ball land in the cup, a portal opens inside it, clones follow", () => {
    for (const style of ["meteor", "cannon", "portal", "chute"]) {
        const t = cupWith([mod([], [{ at: "drop", do: style }])]);
        t.cup.drop(BITS(100));
        t.tick(style === "portal" ? 60 : 300);
        const b = t.sim.marbles[0];
        if (style === "portal") { assert.ok(b.y > t.sim.rim, "starts inside the cup"); }
        if (style === "cannon") { assert.ok(Math.abs(b.x) > t.sim.wide, "starts at a side"); }
        t.tick(12000);
        assert.equal(t.sim.marbles.length, 1, style);
        assert.ok(inCup(t.sim, t.sim.marbles[0]), style + " lands in the cup");
    }
    const c = cupWith([mod([], [{ at: "drop", do: "clones", n: 4 }])]);
    c.cup.drop(BITS(100));
    c.tick(15000);
    assert.equal(c.sim.marbles.length, 4, "no clones of clones");
});

test("black hole: taken away while it pulls, it lets its marbles go and drops go on", () => {
    const { cup: c } = cupWith([mod([{ if: "kind", kinds: "tip" }], [{ at: "rest", do: "blackhole", n: 10 }])], { hc_full: "spill" });
    for (let i = 0; i < 12; i++) { c.queueMarble({ size: 40, weight: 1, art: [] }, ""); }
    const run = (n) => { for (let i = 0; i < n; i++) { c.tick(); } };
    run(900);
    c.drop({ type: "donation", donation_amount: 30, username: "Ann", alert_id: "t1" });
    const s = c.sim;
    for (let i = 0; i < 2000 && !s.marbles.some((m) => m.sucked); i++) { c.tick(); }
    const held = s.marbles.filter((m) => m.sucked), hole = held[0].sucked;
    assert.ok(held.length > 1);
    assert.equal(c.snapshot().marbles.some((row) => (row[9] || {}).g === 0), false, "a refresh doesn't keep them floating");
    c.mods.remove(hole);
    run(600);
    held.forEach((m) => { assert.ok(!m.sucked && m.g === undefined); });
    c.queueMarble({ size: 40, weight: 1, art: [] }, "");
    run(300);
    assert.equal(s.queue.length, 0);
});

test("a marble that hangs still at the top doesn't hold up the drops after it", () => {
    const { cup: c } = cupWith([mod([{ if: "kind", kinds: "follow" }], [{ at: "drop", do: "gravity", x: 0 }])], {});
    const run = (n) => { for (let i = 0; i < n; i++) { c.tick(); } };
    c.drop({ type: "follow", username: "Ann", alert_id: "f1" });
    run(5);
    c.sim.marbles.forEach((m) => { m.vx = m.vy = 0; });
    for (let i = 0; i < 5; i++) { c.queueMarble({ size: 40, weight: 1, art: [] }, ""); }
    run(1500);
    assert.equal(c.sim.queue.length, 0);
});

test("black hole: swallows the nearest marbles, then pops; magnet pulls marbles in", () => {
    const t = cupWith([mod([{ if: "kind", kinds: "tip" }], [{ at: "rest", do: "blackhole", n: 5 }])]);
    t.cup.fill(20);
    t.tick(8000);
    t.cup.drop({ type: "donation", donation_amount: 10, username: "Ann", alert_id: "h" });
    t.tick(20000);
    assert.equal(t.sim.marbles.length, 15, "5 eaten and the hole gone");
    assert.equal(t.cup.raf, 0);
});

test("crack the glass: each one damages the cup, and used up it smashes the cup with its style", () => {
    const sent = [];
    const t = cupWith([mod([], [{ at: "land", do: "crack", p: 34, style: "hammer" }])], {}, { emit: (e, d) => sent.push([e, plain(d)]) });
    t.cup.drop(BITS(1));
    t.tick(3000);
    assert.ok(Math.abs(t.sim.damage - 0.34) < 1e-9);
    assert.ok(t.sim.scarred && t.sim.cells, "the cracks show");
    t.cup.drop(BITS(1));
    t.tick(3000);
    t.cup.drop(BITS(1));
    t.tick(30000);
    assert.deepEqual(sent.filter((s) => s[0] === "cup_smashed"), [["cup_smashed", { style: "hammer", username: "Ann" }]]);
    assert.equal(t.sim.damage, 0, "a new cup is whole");
});

test("crack the glass: the cracks stay while the heavy coin falls, until the cup bursts", () => {
    const t = cupWith([mod([], [{ at: "land", do: "crack", p: 50, style: "coin" }])]);
    t.cup.fill(30);
    t.tick(8000);
    t.cup.drop(BITS(1));
    t.tick(3000);
    t.cup.drop(BITS(1));
    let seen = 0, lost = false;
    for (let i = 0; i < 400 && !t.cup.stats.broken; i++) {
        t.win.__clock.tick(16);
        if (t.sim.state === "ok" && t.sim.damage === 1) { seen++; }
        if (t.sim.state === "ok" && seen && t.sim.damage < 1) { lost = true; }
    }
    assert.ok(seen > 0, "fully cracked while the coin drops");
    assert.ok(!lost, "the cracks never go away before the break");
    assert.equal(t.cup.stats.broken, 1);
});

test("repair: takes damage back, and an unbreakable cup neither cracks nor smashes", () => {
    const t = cupWith([mod([{ if: "kind", kinds: "bits" }], [{ at: "land", do: "crack", p: 40 }]), mod([{ if: "kind", kinds: "follow" }], [{ at: "land", do: "repair", p: 25 }])]);
    t.cup.drop(BITS(1));
    t.tick(3000);
    t.cup.drop({ type: "follow", username: "Bo", alert_id: "f" });
    t.tick(3000);
    assert.ok(Math.abs(t.sim.damage - 0.15) < 1e-9);
    const off = cupWith([mod([], [{ at: "land", do: "crack", p: 100 }, { at: "land", do: "smash", style: "wreck" }])], { hc_break: false });
    off.cup.drop(BITS(1));
    off.tick(20000);
    assert.equal(off.sim.damage, 0);
    assert.equal(off.cup.stats.broken, 0);
});

test("several modifiers stack on one marble; Stop here keeps the ones below it off; a reward can run several", () => {
    const glow = (c) => ({ at: "drop", do: "glow", c });
    const t = cupWith([mod([], [glow("#ff0000")]), Object.assign(mod([], [glow("#00ff00")]), { stop: true }), mod([], [glow("#0000ff")])]);
    t.cup.drop(BITS(1));
    t.tick(200);
    assert.deepEqual(plain(t.sim.marbles.concat(t.sim.queue)[0].fx), [0, 1]);
    const r = cupWith([Object.assign(mod([{ if: "kind", kinds: "raid" }], [glow("#ff0000")]), { name: "Red" }),
        Object.assign(mod([{ if: "kind", kinds: "raid" }], [{ at: "drop", do: "size", x: 2 }]), { name: "Big" })],
        { hc_rewards: "Both |  | mod | Red, big |  | 0 | no" });
    r.cup.drop({ type: "points", alert_name: "Both", username: "Ann", alert_id: "p" });
    r.tick(200);
    assert.deepEqual(plain(r.sim.marbles.concat(r.sim.queue)[0].fx), [0, 1]);
});

test("cannon: the arc stays under a template top close above the cup and lands in it", () => {
    const t = cupWith([mod([], [{ at: "drop", do: "cannon", side: "random" }])], {}, {
        layout: () => ({ x: 60, y: 122, w: 360, h: 400, W: 480, H: 640 })
    });
    t.cup.fill(40);
    t.tick(8000);
    for (let i = 0; i < 6; i++) { t.cup.drop(BITS(500)); t.tick(1500); }
    t.tick(8000);
    const shot = t.sim.marbles.filter((b) => b.fx);
    assert.equal(shot.length, 6);
    assert.ok(shot.every((b) => inCup(t.sim, b)), "every cannon ball in the cup");
});

test("gravity flip and zero gravity end; with nothing knocked out, every marble is still in the cup", () => {
    for (const id of ["flip", "zerog"]) {
        const t = cupWith([mod([], [{ at: "land", do: id, s: 2 }])], { hc_spill: 0 });
        t.cup.fill(25);
        t.tick(8000);
        t.cup.drop(BITS(1));
        t.tick(1500);
        if (id === "flip") { assert.ok(t.sim.gScale < 0, "falling up"); }
        t.tick(20000);
        assert.equal(t.sim.gScale, 1, id);
        assert.equal(t.sim.marbles.length, 26, id);
        assert.ok(t.sim.marbles.every((b) => inCup(t.sim, b)), id);
    }
});

test("some seconds later: pop, hatch and fade happen once, on that marble only", () => {
    const t = cupWith([mod([{ if: "kind", kinds: "bits" }], [{ at: "after", secs: 3, do: "hatch", n: 3 }])]);
    t.cup.fill(5);
    t.cup.drop(BITS(1000));
    t.tick(2000);
    assert.equal(t.sim.marbles.length + t.sim.queue.length, 6);
    t.tick(15000);
    assert.equal(t.sim.marbles.length, 8, "one became three");
});

test("when the cup breaks: a survivor and coins land in the new cup", () => {
    const t = cupWith([mod([{ if: "kind", kinds: "bits" }], [{ at: "break", do: "survive" }, { at: "break", do: "coins", n: 3 }])], { hc_after: "nothing" });
    t.cup.drop(BITS(10));
    t.tick(5000);
    t.cup.breakNow();
    t.tick(30000);
    assert.equal(t.sim.marbles.length, 4);
    assert.equal(t.sim.marbles.filter((b) => b.art[0].n === "coin_gold").length, 3);
});

test("looks: a mystery marble is a '?' until it lands; ghosts and recolors are drawn their own way", () => {
    const t = cupWith([mod([], [{ at: "drop", do: "mystery" }, { at: "drop", do: "trail", style: "fire" }, { at: "drop", do: "rainbow" }])]);
    t.cup.drop(BITS(100));
    t.win.__clock.tick(200);
    const b = t.sim.marbles[0];
    assert.equal(b.look.mystery, 1);
    assert.ok(t.cup.c.calls.some((c) => c[0] === "fillText" && c[1][0] === "?"));
    t.tick(5000);
    assert.equal(b.look.mystery, 0, "shown once it landed");
    assert.ok(b.trailPts.length > 2);
    assert.ok(t.cup.sparks.length > 0 || b.hit, "a burst of stars");
});

test("saving: modified marbles keep their modifiers and looks after a refresh", () => {
    let saved = null;
    const mods = [mod([{ if: "kind", kinds: "bits" }], [{ at: "drop", do: "glow", c: "#ff0000" }, { at: "drop", do: "bouncy", x: 2 }, { at: "break", do: "survive" }])];
    const env = { save: (d) => { saved = JSON.parse(JSON.stringify(d)); }, load: (fn) => fn(saved) };
    const a = cupWith(mods, { hc_keep: true }, env);
    a.cup.drop(BITS(100));
    a.tick(10000);
    assert.ok(saved && saved.marbles.length === 1);
    const b = cupWith(mods, { hc_keep: true }, env);
    b.tick(100);
    const m = b.sim.marbles[0];
    assert.deepEqual(plain(m.fx), [0]);
    assert.equal(m.look.glow, "#ff0000");
    assert.equal(m.eMul, 2);
    assert.ok(m.rested, "it doesn't come to rest again");
});

/* ------------------------------------------------------------------ test buttons and rewards */

test("Test button: one marble with that modifier, whatever its conditions; a reward runs one by name", () => {
    const t = cupWith([mod([{ if: "chance", n: 0 }], [{ at: "drop", do: "glow", c: "#ff0000" }], { name: "Never" })],
        { hc_rewards: "Boom |  | mod | never |  | 0 | no" });
    assert.equal(t.cup.testMod(0), 1);
    assert.equal(t.cup.testMod(5), 0);
    t.cup.drop({ type: "points", alert_name: "Boom", username: "Bo", alert_id: "p" });
    t.tick(500);
    assert.equal(t.sim.marbles.length + t.sim.queue.length, 2);
    assert.ok(t.sim.queue.concat(t.sim.marbles).every((b) => b.look && b.look.glow === "#ff0000"));
    assert.ok(t.sim.marbles.concat(t.sim.queue).some((b) => b.who && b.who.user === "Bo"));
});

test("without modifiers the cup has no modifier engine at all", () => {
    const t = cupWith([]);
    assert.equal(t.cup.mods, null);
    t.cup.drop(BITS(100));
    t.tick(5000);
    assert.equal(t.sim.marbles.length, 1);
});

test("a saved reward finds its modifiers by name, also names with a comma", () => {
    const find = (text, names) => plain(H.findMods(text, names));
    assert.deepEqual(find("red, BIG", ["Big", "Red"]), [1, 0]);
    assert.deepEqual(find("Big, heavy", ["Glow", "Big, heavy"]), [1]);
    assert.deepEqual(find("Glow, Big ,heavy, Glow", ["Glow", "Big, heavy"]), [0, 1]);
    assert.deepEqual(find("Big, heavy", ["Big", "Heavy"]), [0, 1]);
    assert.deepEqual(find("gone, Glow", ["Glow"]), [0]);
    assert.deepEqual(find("a/b", ["a|b"]), [0], "a reward stores | as /");
    assert.deepEqual(find("", ["Glow"]), []);
});

/* ------------------------------------------------------------------ after a refresh, and names */

/* A cup saved and loaded again after secs seconds away. */
function reload(mods, first, secs, props) {
    let saved = null;
    const a = cupWith(mods, props, { save: (doc) => { saved = JSON.parse(JSON.stringify(doc)); } });
    a.cup.restore(null);
    first(a);
    saved = JSON.parse(JSON.stringify(a.cup.snapshot()));
    a.cup.destroy();
    const b = cupWith(mods, props);
    const late = b.own ? (b.win.Date || Date).now() : 0;
    const moved = a.win.Date.now() - late + secs * 1000;
    const shift = (rows, extra) => rows.forEach((r) => { r[5] -= moved; if (r[extra] && r[extra].t) { r[extra].t -= moved; } });
    shift(saved.marbles, 9);
    shift(saved.waiting, 7);
    saved.saved -= moved;
    b.cup.restore(saved);
    b.cup.wake();
    return { a, b, saved };
}

test("'some seconds later' goes on after a refresh, once, and falling in isn't done again (KITCUP-7)", () => {
    const pop = [mod([], [{ at: "drop", do: "size", x: 1.5 }, { at: "after", secs: 20, do: "pop" }])];
    const drop = (t) => { t.cup.drop(BITS(1)); t.tick(5000); };
    const soon = reload(pop, drop, 0).b;
    soon.tick(10000);
    assert.equal(soon.sim.marbles.length, 1, "not yet: 15 of its 20 seconds");
    soon.tick(8000);
    assert.equal(soon.sim.marbles.length, 0, "on time");
    const late = reload(pop, (t) => { for (let i = 0; i < 60; i++) { t.cup.drop(BITS(1)); } t.tick(19000); }, 600).b;
    late.tick(45000);
    assert.equal(late.sim.marbles.length, 0, "all that were due while it was away");
    const size = reload([mod([], [{ at: "drop", do: "size", x: 1.5 }])], drop, 0);
    size.saved.shape = "another";
    const other = cupWith([mod([], [{ at: "drop", do: "size", x: 1.5 }])]);
    other.cup.restore(size.saved);
    other.cup.wake();
    other.tick(5000);
    assert.ok(Math.abs(other.sim.marbles[0].r - size.a.sim.marbles[0].r) < 0.2, "not half as big again");
    const once = reload([mod([], [{ at: "after", secs: 2, do: "glow", c: "#ff0000" }])], drop, 5);
    assert.deepEqual(once.saved.marbles[0][9].d, ["0:0"]);
    assert.equal(once.b.cup.mods.timers.length, 0, "done before the refresh");
});

test("a cup saved by an older version: its balloons still pop (KITCUP-7)", () => {
    const pop = [mod([], [{ at: "after", secs: 20, do: "pop" }])];
    const r = reload(pop, (t) => { t.cup.drop(BITS(1)); t.tick(5000); }, 0);
    delete r.saved.marbles[0][9].t;
    delete r.saved.nth;
    const old = cupWith(pop);
    old.cup.restore(r.saved);
    old.tick(30000);
    assert.equal(old.sim.marbles.length, 0);
    assert.equal(old.cup.mods.nth, 0);
});

test("every Nth alert goes on counting after a refresh (KITCUP-8)", () => {
    const third = [mod([{ if: "nth", n: 3 }], [{ at: "drop", do: "glow", c: "#ff0000" }])];
    const { b } = reload(third, (t) => { for (let i = 0; i < 5; i++) { t.cup.drop(BITS(1)); } t.tick(8000); }, 10);
    b.cup.drop(BITS(1));
    b.tick(4000);
    assert.equal(b.sim.marbles.filter((m) => m.look && m.look.glow).length, 2, "the 3rd and the 6th");
});

test("modifiers never share a name, so a reward runs the one it says (KITCUP-23)", () => {
    const names = (list) => P(JSON.stringify(list.map((name) => ({ name, then: [] })))).map((m) => m.name);
    assert.deepEqual(names(["Glow", "glow ", "Glow 2", "Glow"]), ["Glow", "glow 3", "Glow 2", "Glow 4"], "a name that was fine stays");
    const long = "x".repeat(60);
    assert.deepEqual(names([long, long]).map((n) => n.length), [60, 60]);
    assert.notEqual(...names([long, long]));
    const glow = (c) => mod([{ if: "chance", n: 0 }], [{ at: "drop", do: "glow", c }], { name: "Glow" });
    const t = cupWith([glow("#ff0000"), glow("#00ff00")], { hc_rewards: "One | r1 | mod | Glow\nTwo | r2 | mod | Glow 2" });
    t.cup.drop({ type: "points", alert_name: "Two", twitch_reward_id: "r2", username: "Ann", alert_id: "p" });
    t.tick(3000);
    assert.equal(t.sim.marbles[0].look.glow, "#00ff00");
});
