// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio Hype Cup (assets/default_assets/spore_studio/hype_cup.js): options, alerts to
// marbles (amounts, sub rules, pictures), the physics (walls, settling, full cups, breaking) and
// the block itself (loop stops when still, saving, late month counts, editor preview).

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { makeWindow, loadScript, plain, ROOT } from "./helpers/env.mjs";

const SRC = "assets/default_assets/spore_studio/hype_cup.js";

function load() {
    const win = makeWindow();
    loadScript(win, SRC, { expose: false });
    return { win, H: win.SporeHypeCup };
}

const { H } = load();
const cfgOf = (props = {}) => H.config((k) => props[k]);
const DEFAULT = cfgOf();
const drops = (payload, props) => plain(H.marblesFor(H.readEvent(payload), cfgOf(props)));
const TIP = (n, extra) => Object.assign({ type: "donation", donation_amount: n, username: "Ann" }, extra);
const CUP_NAMES = ["jar", "mug", "goblet", "bowl"];

/* ------------------------------------------------------------------ options */

test("attrName maps props to data-spore-hc-* attributes", () => {
    assert.equal(H.attrName("hc_cup"), "data-spore-hc-cup");
    assert.equal(H.attrName("hc_gift_month_size"), "data-spore-hc-gift-month-size");
});

test("config: reads props and attribute strings, and keeps the default for anything unusable", () => {
    const c = cfgOf({ hc_break: "false", hc_goal: "true", hc_max_marbles: "40", hc_gravity: "lots", hc_bounce: "", hc_tint: "", hc_cup: "bowl" });
    assert.equal(c.hc_break, false);
    assert.equal(c.hc_goal, true);
    assert.equal(c.hc_max_marbles, 40);
    assert.equal(c.hc_gravity, DEFAULT.hc_gravity);
    assert.equal(c.hc_bounce, DEFAULT.hc_bounce);
    assert.equal(c.hc_cup, "bowl");
});

test("every bundled picture exists", () => {
    const dir = path.join(ROOT, "assets/default_assets/spore_studio/hype_cup");
    for (const name of new Set(Object.values(H.ICONS))) { assert.ok(fs.existsSync(path.join(dir, name + ".svg")), name); }
    for (const n of [1, 100, 1000, 5000, 10000, 100000]) {
        assert.ok(fs.existsSync(path.join(ROOT, "assets/default_assets/images/cheer" + n + ".gif")), String(n));
    }
});

/* ------------------------------------------------------------------ alerts to events */

test("readEvent: live alerts and preview samples give the same event", () => {
    const pairs = [
        [{ type: "cheer", amt_cheered: 100 }, { alert_type: "bit", amt_cheered: 100 }, "bits"],
        [{ type: "bits", amount: 100, amt_cheered: 100, source: "twitch" }, { alert_type: "bits", amount: 100 }, "bits"],
        [{ type: "points", point_cost: 500 }, { alert_type: "point", point_cost: 500 }, "points"],
        [{ type: "hype_train_start", level: 3 }, { alert_type: "hype_train", level: 3 }, "train"],
        [{ type: "hype_train_start", level: 3 }, { alert_type: "hype_train_level", hype_train_level: 3 }, "train"],
        [{ type: "donation", donation_amount: 12.5, source: "streamlabs" }, { alert_type: "donation", amount: "$12.50" }, "tip"],
        [{ type: "sub", tier: 2 }, { alert_type: "sub", tier: "2000" }, "sub"]
    ];
    for (const [live, mock, kind] of pairs) {
        const a = H.readEvent(live), b = H.readEvent(mock);
        assert.equal(a.kind, kind);
        assert.equal(b.kind, kind);
        assert.equal(a.amount, b.amount, kind);
        assert.equal(a.tier, b.tier, kind);
        assert.equal(a.platform, b.platform, kind);
    }
    assert.equal(H.readEvent({ type: "ad_break" }), null);
    assert.equal(H.readEvent(null), null);
});

test("readEvent: where an alert came from", () => {
    const from = (p) => H.readEvent(p).platform;
    assert.equal(from({ type: "follow" }), "twitch");
    assert.equal(from({ type: "follow", source: "kick" }), "kick");
    assert.equal(from({ type: "donation", donation_amount: 1, source: "youtube" }), "youtube");
    assert.equal(from({ type: "donation", donation_amount: 1, source: "streamelements" }), "tips");
    assert.equal(from({ type: "sub", platform: "twitch" }), "twitch");
});

test("mediaUrl: paths from any system become links, special characters included", () => {
    assert.equal(H.mediaUrl("assets/follow", "wave.gif"), "/assets/follow/wave.gif");
    assert.equal(H.mediaUrl("assets\\boo chat\\", "a#1 100%.gif"), "/assets/boo%20chat/a%231%20100%25.gif");
    assert.equal(H.mediaUrl("/assets/a%20b/", "x.png"), "/assets/a%20b/x.png");
    assert.equal(H.mediaUrl("", "https://example.com/x.png"), "https://example.com/x.png");
    assert.equal(H.mediaUrl("assets", ""), "");
});

/* ------------------------------------------------------------------ sources */

test("an event or platform that is off drops nothing and can't break the cup", () => {
    assert.equal(drops(TIP(500)).length, 1);
    assert.deepEqual(drops(TIP(500), { hc_tip_on: false }), []);
    assert.deepEqual(drops(TIP(500), { hc_from_tips: false }), []);
    assert.deepEqual(drops({ type: "follow", source: "kick" }, { hc_from_kick: false }), []);
    assert.equal(drops({ type: "follow" }, { hc_from_kick: false }).length, 1);
});

test("channel points start off, every other event starts on", () => {
    for (const ev of H.EVENTS) { assert.equal(DEFAULT["hc_" + ev + "_on"], ev !== "points", ev); }
});

/* ------------------------------------------------------------------ amounts */

test("one marble: grows in size and weight with the amount, inside the size limits", () => {
    const sizes = [1, 5, 20, 100, 5000].map((n) => drops(TIP(n))[0]);
    for (let i = 1; i < 4; i++) {
        assert.ok(sizes[i].size > sizes[i - 1].size);
        assert.ok(sizes[i].weight > sizes[i - 1].weight);
    }
    assert.equal(sizes[3].size, DEFAULT.hc_max_size);
    assert.equal(sizes[4].size, DEFAULT.hc_max_size);
    assert.equal(drops(TIP(1), { hc_min_size: 90 })[0].size, 90);
    assert.equal(drops(TIP(100), { hc_max_size: 70 })[0].size, 70);
});

test("many marbles: one per set amount, up to the cap, at least one", () => {
    const many = { hc_tip_mode: "many", hc_tip_per: 2, hc_tip_cap: 10 };
    assert.equal(drops(TIP(7), many).length, 3);
    assert.equal(drops(TIP(1), many).length, 1);
    assert.equal(drops(TIP(900), many).length, 10);
    assert.equal(drops(TIP(900), many).filter((m) => m.breaks).length, 1, "only the first one breaks the cup");
});

test("below the minimum amount nothing drops", () => {
    assert.deepEqual(drops(TIP(4.99), { hc_tip_min: 5 }), []);
    assert.equal(drops(TIP(5), { hc_tip_min: 5 }).length, 1);
});

test("amount tiers pick picture, size and weight; empty cells keep the scaled value", () => {
    const tiers = "5 | 60 | 2 | silver\n20 | | 9 | /assets/big.png\nnonsense | 1 | 1 | gold";
    assert.deepEqual(drops(TIP(5), { hc_tip_tiers: tiers })[0].art[0], { t: "icon", n: "coin_silver" });
    assert.equal(drops(TIP(19.99), { hc_tip_tiers: tiers })[0].size, 60);
    const top = drops(TIP(20), { hc_tip_tiers: tiers })[0];
    assert.equal(top.weight, 9);
    assert.equal(top.size, drops(TIP(20), { hc_tip_tiers: "" })[0].size);
    assert.deepEqual(top.art[0], { t: "img", u: "/assets/big.png" });
    assert.deepEqual(drops(TIP(1), { hc_tip_tiers: tiers })[0].art[0], { t: "icon", n: "coin_bronze" });
});

test("tips at or above the set amount break the cup, a cent less doesn't", () => {
    assert.equal(drops(TIP(99.99))[0].breaks, false);
    assert.equal(drops(TIP(100))[0].breaks, true);
    assert.equal(drops(TIP(100), { hc_break: false })[0].breaks, false);
    assert.equal(drops(TIP(100), { hc_tip_break: 0 })[0].breaks, false);
    assert.equal(drops({ type: "cheer", amt_cheered: 9999 })[0].breaks, false);
    assert.equal(drops({ type: "cheer", amt_cheered: 10000 })[0].breaks, true);
    assert.equal(drops({ type: "giftsub", gift_qty: 19 })[0].breaks, false);
    assert.equal(drops({ type: "giftsub", gift_qty: 20 })[0].breaks, true);
    assert.equal(drops({ type: "raid", raider_count: 9000 })[0].breaks, false, "raids start off");
});

/* ------------------------------------------------------------------ subs */

test("subs: each tier has its own size, weight, count and picture", () => {
    const [t1, t2, t3] = [1, 2, 3].map((tier) => drops({ type: "sub", tier })[0]);
    assert.equal(t1.size, DEFAULT.hc_sub_size);
    assert.equal(t2.size, DEFAULT.hc_sub_size * 1.25);
    assert.equal(t3.size, DEFAULT.hc_sub_size * 1.6);
    assert.deepEqual([t1.weight, t2.weight, t3.weight], [1, 2, 5]);
    const own = { hc_sub_tiers: "prime | 2 | 3 | 4 | crown\n1 | 1 | 1 | 1 |" };
    const prime = drops({ type: "sub", tier: 1, is_prime: true }, own);
    assert.equal(prime.length, 4);
    assert.deepEqual(prime[0].art[0], { t: "icon", n: "crown" });
    assert.equal(drops({ type: "sub", tier: 1 }, own).length, 1);
    assert.equal(drops({ type: "sub", tier: 3 }, own)[0].size, DEFAULT.hc_sub_size, "a tier without a row uses the base values");
});

test("subs: months paid upfront are bigger, more or ignored", () => {
    const six = { type: "sub", tier: 1, duration_months: 6 };
    const big = drops(six)[0];
    assert.ok(Math.abs(big.size - DEFAULT.hc_sub_size * 1.275) < 1e-9);
    assert.equal(big.weight, 6);
    assert.equal(big.tag, "6mo");
    assert.equal(drops(six, { hc_sub_months: "more" }).length, 6);
    assert.deepEqual(drops(six, { hc_sub_months: "ignore" }), drops({ type: "sub", tier: 1 }));
    assert.equal(drops({ type: "sub", duration_months: 36 }, { hc_sub_months: "more" }).length, 12, "up to 12 months");
});

test("gift subs: count, tier and months combine", () => {
    const gift = { type: "giftsub", tier: 2, gift_qty: 5, duration_months: 3 };
    const list = drops(gift);
    assert.equal(list.length, 5);
    assert.ok(Math.abs(list[0].size - DEFAULT.hc_gift_size * 1.25 * 1.11) < 1e-9);
    assert.equal(list[0].tier, 2);
    const one = drops(gift, { hc_gift_count: "bigger" });
    assert.equal(one.length, 1);
    assert.ok(one[0].size > list[0].size && one[0].weight === list[0].weight * 5);
    assert.equal(drops(gift, { hc_gift_count: "ignore" }).length, 1);
    assert.equal(drops(gift, { hc_gift_months: "more" }).length, 15);
    assert.equal(drops({ type: "giftsub", gift_qty: 200 }).length, 50);
    assert.equal(drops({ type: "giftsub", gift_qty: 200 }, { hc_gift_cap: 7 }).length, 7);
});

test("resubs: total months can grow the marble or use steps", () => {
    const r = { type: "resub", tier: 1, cumulative_months: 24 };
    assert.equal(drops(r)[0].size, DEFAULT.hc_resub_size);
    assert.ok(Math.abs(drops(r, { hc_resub_total: "grow" })[0].size - DEFAULT.hc_resub_size * 1.23) < 1e-9);
    const steps = { hc_resub_total: "steps", hc_resub_steps: "6 | 1.2 | 2 |\n24 | 1.5 | 4 | gold" };
    const m = drops(r, steps)[0];
    assert.equal(m.size, DEFAULT.hc_resub_size * 1.5);
    assert.equal(m.weight, 4);
    assert.deepEqual(m.art[0], { t: "icon", n: "coin_gold" });
    assert.equal(drops({ type: "resub", cumulative_months: 3 }, steps)[0].size, DEFAULT.hc_resub_size);
});

/* ------------------------------------------------------------------ pictures */

const LINK = "https://cdn.example/";

test("pictures: the links that come with the alert, then a bundled one", () => {
    const arts = (p, o) => drops(p, o)[0].art;
    const bits = { type: "cheer", amt_cheered: 250, images: { cheermote: LINK + "c.png", cheermote_moving: LINK + "c.gif", avatar: LINK + "ann.png" } };
    assert.deepEqual(arts(bits), [{ t: "url", u: LINK + "c.png", m: LINK + "c.gif" }, { t: "cheer", a: 250 }, { t: "icon", n: "coin_gold" }]);
    assert.deepEqual(arts(bits, { hc_bits_avatar: true })[0], { t: "avatar", u: LINK + "ann.png" });
    assert.deepEqual(arts({ type: "cheer", amt_cheered: 5 })[0], { t: "cheer", a: 5 });
    assert.deepEqual(arts({ type: "bits", amount: 5, platform: "kick", images: { gift: LINK + "g.webp" } }), [{ t: "url", u: LINK + "g.webp" }, { t: "icon", n: "coin_bronze" }]);
    assert.deepEqual(arts({ type: "sub", tier: 1, images: { badge: LINK + "b.png" } }), [{ t: "url", u: LINK + "b.png" }, { t: "icon", n: "star" }]);
    assert.deepEqual(arts({ type: "points", point_cost: 5, images: { reward: LINK + "r.png" } }, { hc_points_on: true })[0], { t: "url", u: LINK + "r.png" });
    assert.deepEqual(arts({ type: "donation", donation_amount: 5, source: "youtube", images: { sticker: LINK + "s.png" } })[0], { t: "url", u: LINK + "s.png" });
    for (const platform of ["twitch", "youtube", "kick"]) {
        assert.deepEqual(arts({ type: "follow", username: "Ann", platform, images: { avatar: LINK + "ann.png" } })[0], { t: "avatar", u: LINK + "ann.png" });
    }
    assert.deepEqual(arts({ type: "follow", username: "Ann" }), [{ t: "icon", n: "heart" }], "no link, no request for one");
    assert.deepEqual(arts({ type: "follow", images: { avatar: LINK + "a.png" } }, { hc_follow_avatar: false }), [{ t: "icon", n: "heart" }]);
    assert.deepEqual(arts({ type: "follow", images: { avatar: "javascript:alert(1)" } }), [{ t: "icon", n: "heart" }]);
    assert.deepEqual(arts(bits, { hc_bits_image: "/assets/x.png" })[0], { t: "img", u: "/assets/x.png" });
    assert.deepEqual(arts(bits, { hc_art: "own", hc_own_image: "/assets/y.png" })[0], { t: "img", u: "/assets/y.png" });
});

test("pictures: alert media, per event or for all, and what to do without it", () => {
    const withMedia = { type: "follow", username: "Ann", images: { avatar: LINK + "ann.png" }, alert_media: { gif_dir: "assets/follow", gif_name: "hi.webm" } };
    const queued = { alert_type: "follow", username: "Ann", gif_dir: "assets/follow", gif_name: "hi.gif" };
    const art = (p, o) => { const l = drops(p, o); return l.length ? l[0].art[0] : null; };
    assert.deepEqual(art(withMedia, { hc_art: "media" }), { t: "media", u: "/assets/follow/hi.webm" });
    assert.deepEqual(art(queued, { hc_follow_art: "media" }), { t: "media", u: "/assets/follow/hi.gif" });
    assert.deepEqual(art(withMedia), { t: "avatar", u: LINK + "ann.png" });
    assert.deepEqual(art({ type: "follow" }, { hc_art: "media" }), { t: "icon", n: "heart" });
    assert.equal(art({ type: "follow" }, { hc_art: "media", hc_no_media: "none" }), null);
    assert.deepEqual(art({ type: "follow" }, { hc_art: "media", hc_no_media: "own", hc_own_image: "gold" }), { t: "icon", n: "coin_gold" });
    assert.deepEqual(art(withMedia, { hc_art: "media", hc_follow_art: "twitch" }), { t: "avatar", u: LINK + "ann.png" });
});

test("where a picture is loaded from", () => {
    const base = "/assets/default_assets/";
    assert.equal(H.artUrl({ t: "cheer", a: 250 }), base + "images/cheer100.gif");
    assert.equal(H.artUrl({ t: "icon", n: "star" }), base + "spore_studio/hype_cup/star.svg");
    assert.equal(H.artUrl({ t: "url", u: LINK + "b.png" }), LINK + "b.png");
});

test("popup text", () => {
    const text = (p, t) => H.popupText(H.readEvent(p), cfgOf(t ? { hc_popup_text: t } : {}));
    assert.equal(text({ type: "cheer", amt_cheered: 100, username: "Ann" }), "Ann +100 bits");
    assert.equal(text({ type: "giftsub", gift_qty: 5, tier: 2, duration_months: 3, username: "Ann" }), "Ann +5 tier 2 gift subs × 3 months");
    assert.equal(text({ type: "donation", donation_amount: 5, donation_text: "$5.00", username: "Ann" }), "Ann +$5.00");
    assert.equal(text({ type: "follow", username: "{amount}" }, "{event}: {username}"), "Follow: followed");
    assert.equal(text({ type: "cheer", amt_cheered: 1, anonymous: true }), "Anonymous +1 bit");
});

test("popup text: each event's own text, the viewer's message, and the amount marked for its color", () => {
    const text = (p, props, marked) => H.popupText(H.readEvent(p), cfgOf(props), marked);
    const cheer = { type: "cheer", amt_cheered: 100, username: "Ann", message: "Cheer100 let's go Cheer1 team" };
    assert.equal(text(cheer, { hc_popup_text: "{username}: {message}" }), "Ann: let's go team", "cheermotes are taken out");
    assert.equal(text(cheer, { hc_popup_text: "{username} {amount}", hc_bits_text: "{username} cheered! {message}" }), "Ann cheered! let's go team");
    assert.equal(text({ type: "follow", username: "Bo" }, { hc_bits_text: "x" }), "Bo followed", "another event's text isn't used");
    assert.equal(text({ type: "donation", donation_amount: 5, username: "Cy", message: "a".repeat(80) }, { hc_popup_text: "{message}", hc_popup_message_max: 10 }),
        "aaaaaaaaaa\u2026");
    assert.equal(text({ type: "donation", donation_amount: 5, username: "Cy", message: "hi" }, { hc_popup_text: "{username}: {message}", hc_popup_message_max: 0 }), "Cy",
        "0 hides the message, and the colon left at the end goes too");
    assert.equal(text({ type: "donation", donation_amount: 5, username: "Cy", donation_message: "from the old field" }, { hc_popup_text: "{message}" }), "from the old field");
    assert.equal(text({ type: "follow", username: "Ev\u0001il\nname" }, {}), "Evilname followed", "no control characters get through");
    assert.equal(text({ type: "cheer", amt_cheered: 5, username: "Di" }, {}, true), "Di \u0001+5 bits\u0002");
    assert.equal(text({ type: "cheer", amt_cheered: 5, username: "Di" }, {}), "Di +5 bits");
});

/* ------------------------------------------------------------------ physics */

const ARENA = { l: -600, r: 600, t: -330, b: 390 };

function sim(cup, opts) {
    const log = [];
    const s = new H.Sim(Object.assign({
        cup: H.CUPS[cup || "jar"], arena: ARENA, rng: H.makeRng(5), on: (type, d) => log.push([type, d])
    }, opts));
    s.log = log;
    s.count = (type) => log.filter((l) => l[0] === type).length;
    return s;
}

function run(s, max = 3000, each) {
    let n = 0;
    while (n < max && s.tick()) { n++; if (each) { each(n); } }
    return n;
}

const small = (rng) => { const r = 11 + rng() * 5; return { r, w: r * r / 200 }; };
const addSmall = (s, n, seed = 3) => { const rng = H.makeRng(seed); for (let i = 0; i < n; i++) { s.add(small(rng)); } };
const inCup = (s, b) => Math.abs(b.x) < s.wide && b.y < s.floor && b.y > s.rim - 40;

/* Distance from a marble's edge to the nearest thing under or beside it (glass or another marble). */
function gap(s, b) {
    let best = Infinity;
    for (const g of s.segs) {
        const u = Math.max(0, Math.min(1, ((b.x - g.x) * g.ex + (b.y - g.y) * g.ey) / g.len2));
        best = Math.min(best, Math.hypot(b.x - g.x - u * g.ex, b.y - g.y - u * g.ey) - b.r - 4);
    }
    for (const o of s.marbles) { if (o !== b) { best = Math.min(best, Math.hypot(o.x - b.x, o.y - b.y) - o.r - b.r); } }
    return best;
}

for (const cup of CUP_NAMES) {
    test(`${cup}: a lone light or heavy marble settles on the floor, then everything stops`, () => {
        for (const d of [{ r: 14, w: 1 }, { r: 45, w: 45 }]) {
            const s = sim(cup, { breakOn: false });
            s.add(d);
            assert.ok(run(s, 1500) < 1500, "never came to rest");
            assert.equal(s.marbles.length, 1);
            const b = s.marbles[0];
            assert.ok(s.floor - 4 - (b.y + b.r) < 4, `${cup}: floats ${s.floor - 4 - b.y - b.r}`);
            assert.equal(s.tick(), false, "nothing left to do");
            s.add({ r: 14, w: 1 });
            assert.equal(s.tick(), true, "a drop starts it again");
        }
    });

    test(`${cup}: marbles stay inside the glass and nothing rests in mid-air`, () => {
        const s = sim(cup, { breakOn: false });
        addSmall(s, 45);
        run(s, 6000);
        assert.ok(s.marbles.length >= 43, `${s.marbles.length} of 45 left`);
        for (const b of s.marbles) {
            assert.ok(inCup(s, b), "outside the cup");
            assert.ok(gap(s, b) < 2.5, "unsupported by " + gap(s, b));
        }
    });

    test(`${cup}: a drop at the set amount always breaks it, full or empty, and the cup comes back`, () => {
        for (const load of [0, 40]) {
            for (const at of [0, -440, 440]) {
                const s = sim(cup, { arena: { l: ARENA.l - at, r: ARENA.r - at, t: ARENA.t, b: ARENA.b } });
                addSmall(s, load);
                run(s, 5000);
                s.add({ r: 46, w: 45, breaks: true });
                let out = 0, late = false;
                for (let i = 0; i < 900 && (s.tick() || s.count("broken") === 0); i++) {
                    if (s.state === "boom" && !late) { late = true; addSmall(s, 4, 9); }
                    for (const b of s.marbles) {
                        if (b.x - b.r < s.arena.l - 0.5 || b.x + b.r > s.arena.r + 0.5 || (b.inside && b.y - b.r < s.arena.t - 0.5)) { out++; }
                    }
                }
                run(s, 3000);
                assert.equal(s.count("boom"), 1, "broke more than once, or not at all");
                assert.equal(s.count("broken"), 1);
                assert.equal(out, 0, "passed a wall");
                assert.equal(s.state, "ok");
                assert.ok(s.marbles.some((b) => b.r > 40 && inCup(s, b)), "the heavy marble is back in the cup");
                assert.ok(s.marbles.filter((b) => b.r < 40).length >= 4, "drops during the break were kept");
            }
        }
    });
}

test("marbles bounce off the empty cup, higher with more bounce", () => {
    const heights = [0, 0.45, 0.8].map((bounce) => {
        const s = sim("jar", { bounce, breakOn: false });
        s.add({ r: 20, w: 2 });
        let landed = false, top = Infinity;
        run(s, 600, () => {
            const b = s.marbles[0];
            if (b.touch && b.y + b.r > s.floor - 12) { landed = true; }
            if (landed) { top = Math.min(top, b.y + b.r); }
        });
        return s.floor - top;
    });
    assert.ok(heights[0] < 15, String(heights));
    assert.ok(heights[1] > 40 && heights[2] > heights[1] * 1.5, String(heights));
});

test("bounciness by weight: Bounce at weight 1, more for light marbles, less for heavy ones", () => {
    const s = sim("jar", { bounce: 0.45, bounceLight: 1.6, bounceHeavy: 0.5, weightLight: 0.5, weightHeavy: 10 });
    assert.ok(Math.abs(s.bounceFor(1) - 0.45) < 1e-9);
    assert.ok(Math.abs(s.bounceFor(0.5) - 0.72) < 1e-9, "full light bounce at Lightest at weight");
    assert.ok(Math.abs(s.bounceFor(0.1) - 0.72) < 1e-9, "and lighter");
    assert.ok(Math.abs(s.bounceFor(10) - 0.225) < 1e-9, "full heavy bounce at Heaviest at weight");
    assert.ok(s.bounceFor(0.7) > 0.45 && s.bounceFor(0.7) < 0.72, "blends in between");
    assert.ok(s.bounceFor(3) < 0.45 && s.bounceFor(3) > 0.225);
    assert.ok(sim("jar", { bounce: 0.85, bounceLight: 3 }).bounceFor(0.1) <= 0.92, "never more than 0.92");
    assert.equal(sim("jar", { bounce: 0.45 }).bounceFor(40), 0.45, "multipliers of 1 keep the old single bounce");

    /* In the cup: a light marble hops higher than a heavy one dropped the same way. */
    const hop = (w) => {
        const t = sim("jar", { bounce: 0.45, bounceLight: 1.6, bounceHeavy: 0.5, breakOn: false });
        t.add({ r: 20, w });
        let landed = false, top = Infinity;
        run(t, 600, () => {
            const b = t.marbles[0];
            if (b.touch && b.y + b.r > t.floor - 12) { landed = true; }
            if (landed) { top = Math.min(top, b.y + b.r); }
        });
        return t.floor - top;
    };
    const [light, normal, heavy] = [0.4, 1, 20].map(hop);
    assert.ok(light > normal * 1.3 && normal > heavy * 1.5, [light, normal, heavy].join(", "));
});

test("impact: a heavy landing throws the pile up and thuds; a light one doesn't", () => {
    const shove = (w, impact) => {
        const s = sim("jar", { breakOn: false, impact, impactShake: true, weightHeavy: 10 });
        addSmall(s, 30);
        run(s, 5000);
        const pile = new Map(s.marbles.map((b) => [b, b.y]));
        s.add({ r: 30, w });
        let rise = 0, after = 0;
        run(s, 600, () => {
            const big = s.marbles.find((b) => b.r === 30);
            if (!big || !big.touch || ++after > 40) { return; }
            for (const [b, y] of pile) { rise = Math.max(rise, y - b.y); }
        });
        return { rise, thuds: s.count("thud") };
    };
    const heavy = shove(12, 1), light = shove(0.4, 1), off = shove(12, 0);
    assert.ok(heavy.thuds >= 1 && light.thuds === 0 && off.thuds === 0, JSON.stringify([heavy, light, off]));
    assert.ok(heavy.rise > off.rise * 1.4, `${heavy.rise} vs ${off.rise}`);
    const t = sim("jar", { impact: 1 });
    const b = { x: 0, y: 0, r: 20, w: 40 };
    t.marbles.push(b);
    t.thud(b, 2000);
    assert.equal(t.count("thud"), 1);
    t.thud(b, 2000);
    assert.equal(t.count("thud"), 1, "one thud per hit, not one per substep");
});

test("a heavy marble sinks to the bottom of a light pile", () => {
    const s = sim("jar", { breakOn: false });
    addSmall(s, 40);
    run(s, 5000);
    s.add({ r: 40, w: 45 });
    run(s, 3000);
    const big = s.marbles.find((b) => b.r === 40);
    assert.ok(s.floor - (big.y + big.r) < 25, String(s.floor - big.y - big.r));
});

test("breaking: minimum fill, switched off, by weight and speed, Break now", () => {
    let s = sim("jar", { minFill: 0.5 });
    s.add({ r: 46, w: 45, breaks: true });
    run(s);
    assert.equal(s.count("boom"), 0, "nearly empty");
    s = sim("jar", { breakOn: false });
    s.add({ r: 46, w: 45, breaks: true });
    run(s);
    assert.equal(s.count("boom"), 0);
    s = sim("jar", { breakBy: "impact" });
    addSmall(s, 60);
    run(s, 6000);
    s.add({ r: 20, w: 2 });
    run(s);
    assert.equal(s.count("boom"), 0, "too light");
    s.add({ r: 46, w: 45 });
    run(s);
    assert.equal(s.count("boom"), 1);
    s = sim("jar", { minFill: 0.9 });
    s.add({ r: 46, w: 45, breaks: true, force: true });
    run(s);
    assert.equal(s.count("boom"), 1);
    assert.equal(s.marbles.length, 0, "the marble of Break now is only for show");
});

test("after breaking nothing can stay", () => {
    const s = sim("jar", { after: "nothing" });
    s.add({ r: 46, w: 45, breaks: true });
    run(s);
    assert.equal(s.count("broken"), 1);
    assert.equal(s.marbles.length, 0);
});

test("open sides and top: marbles leave for good", () => {
    const s = sim("jar", { sideWalls: false, topWall: false, blast: 3 });
    addSmall(s, 40);
    run(s, 5000);
    s.add({ r: 46, w: 45, breaks: true });
    run(s, 3000);
    assert.equal(s.state, "ok");
    assert.ok(s.marbles.length < 5);
});

test("full cup: spill over, empty and count, drop the oldest, stop", () => {
    const fillUp = (full) => {
        const s = sim("jar", { full, breakOn: false, maxMarbles: 400 });
        for (let i = 0; i < 60; i++) { s.add({ r: 20, w: 2 }); }
        run(s, 20000);
        return s;
    };
    const spill = fillUp("spill");
    assert.equal(spill.count("full"), 1, "one full cup, counted once");
    assert.ok(spill.marbles.length < 60, "the rest fell over the rim");
    const empty = fillUp("empty");
    assert.ok(empty.count("full") >= 1);
    assert.equal(empty.count("emptied"), empty.count("full"));
    assert.ok(empty.marbles.length < spill.marbles.length);
    const stop = fillUp("stop");
    assert.ok(stop.count("missed") > 0);
    assert.equal(stop.count("missed") + stop.count("spawn"), 60);
    const oldest = fillUp("oldest");
    assert.ok(!oldest.marbles.some((b) => b.born < 10), "the first marbles are gone");
});

test("the marble limit holds in every mode", () => {
    for (const full of ["spill", "empty", "oldest", "stop"]) {
        const s = sim("jar", { full, maxMarbles: 12, breakOn: false });
        addSmall(s, 40);
        let most = 0;
        run(s, 9000, () => { most = Math.max(most, s.marbles.length); });
        assert.ok(most <= 12, full);
        assert.equal(s.queue.length, 0, full + " left drops waiting");
    }
});

test("goal line: reached once when marbles stay above it, not by one falling past", () => {
    let s = sim("jar", { goal: true, goalHeight: 0.4, breakOn: false });
    s.add({ r: 12, w: 1 });
    run(s);
    assert.equal(s.count("goal"), 0);
    addSmall(s, 60);
    run(s, 8000);
    assert.equal(s.count("goal"), 1);
    s = sim("jar", { goal: true, goalHeight: 0.4, goalThen: "empty", breakOn: false });
    addSmall(s, 40);
    run(s, 8000);
    assert.equal(s.count("goal"), 1);
    assert.equal(s.count("emptied"), 1);
});

test("a marble that is still falling doesn't make the cup look full", () => {
    const s = sim("jar", { breakOn: false });
    s.add({ r: 20, w: 2 });
    s.tick();
    assert.equal(s.fill(), 0);
    run(s);
    assert.ok(s.fill() > 0.1 && s.fill() < 0.2, String(s.fill()));
});

test("shake keeps most marbles and settles again; empty clears the cup", () => {
    const s = sim("jar", { breakOn: false });
    addSmall(s, 30);
    run(s, 5000);
    s.shake();
    assert.ok(run(s, 3000) < 3000);
    assert.ok(s.marbles.length >= 25);
    s.empty();
    run(s, 1000);
    assert.equal(s.marbles.length, 0);
    assert.equal(s.count("emptied"), 1);
});

test("a cup that hangs over the template's edge keeps its marbles", () => {
    const s = sim("jar", { arena: { l: -20, r: 1180, t: 100, b: 200 }, breakOn: false });
    addSmall(s, 15);
    run(s, 4000);
    assert.equal(s.marbles.length, 15);
});

test("uploaded cups: every inside shape holds marbles", () => {
    for (const shape of ["jar", "straight", "tapered", "round"]) {
        const cup = H.cupFor(cfgOf({ hc_cup: "custom", hc_custom_shape: shape, hc_custom_width: 70 }), 0.8);
        const s = sim("jar", { cup, breakOn: false });
        addSmall(s, 15);
        run(s, 4000);
        assert.equal(s.marbles.length, 15, shape);
        assert.ok(s.marbles.every((b) => inCup(s, b)), shape);
    }
});

/* ------------------------------------------------------------------ the block */

function block(props, env = {}) {
    const { win, H: own } = load();
    let seed = 7;
    const el = win.document.createElement("div");
    win.document.body.appendChild(el);
    const cup = new own.Cup(el, own.config((k) => props[k]), Object.assign({
        layout: () => ({ x: 720, y: 430, w: 480, h: 630, W: 1920, H: 1080 }),
        rng: () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; },
    }, env));
    return { win, own, el, cup, tick: (ms) => win.__clock.tick(ms) };
}

test("block: draws while marbles move, asks for no frame once they lie still, and wakes again", () => {
    const b = block({ hc_drop_sound: false, hc_break_sound: false });
    b.cup.drop(TIP(5, { alert_id: "a" }));
    b.tick(300);
    assert.ok(b.cup.raf, "moving");
    b.tick(15000);
    assert.equal(b.cup.raf, 0, "still: nothing runs");
    assert.equal(b.cup.sim.marbles.length, 1);
    b.cup.drop(TIP(5, { alert_id: "a" }));
    assert.equal(b.cup.raf, 0, "the same alert again drops nothing");
    b.cup.drop(TIP(5, { alert_id: "b" }));
    assert.ok(b.cup.raf);
    b.tick(15000);
    assert.equal(b.cup.sim.marbles.length, 2);
    assert.equal(b.cup.raf, 0);
});

test("block: the sound device opens soon after loading, not during a break, and rests between sounds", () => {
    const audio = (props) => {
        const b = block(props), log = [];
        const node = () => ({ connect() {}, start() {}, stop() {}, type: "", frequency: {}, gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} } });
        b.win.AudioContext = class {
            constructor() { log.push("open"); this.state = "running"; this.currentTime = 0; this.sampleRate = 100; }
            resume() { log.push("resume"); this.state = "running"; }
            suspend() { log.push("rest"); this.state = "suspended"; }
            createBuffer(c, n) { return { getChannelData: () => new Array(n) }; }
            createBufferSource() { return node(); }
            createBiquadFilter() { return node(); }
            createOscillator() { return node(); }
            createGain() { return node(); }
        };
        return { b, log };
    };
    const on = audio({ hc_break_sound: true });
    on.b.tick(5000);
    assert.deepEqual(on.log, ["open", "rest"]);
    on.b.cup.drop(TIP(100, { alert_id: "big" }));
    on.b.tick(20000);
    assert.equal(on.b.cup.stats.broken, 1);
    assert.deepEqual(on.log, ["open", "rest", "resume", "rest"]);
    const off = audio({ hc_drop_sound: false, hc_break_sound: false });
    off.b.tick(5000);
    assert.deepEqual(off.log, []);
});

test("block: marbles grow and shrink with the cup, so a resized cup looks the same", () => {
    for (const cup of [...CUP_NAMES, "custom"]) {
        const at = (w, h) => block({ hc_cup: cup, hc_drop_sound: false, hc_break_sound: false }, { layout: () => ({ x: 100, y: 40, w, h, W: 1920, H: 1080 }) });
        const stock = at(480, 630), big = at(960, 1260), small = at(240, 315);
        for (const b of [stock, big, small]) {
            b.cup.drop(TIP(5, { alert_id: "a" }));
            b.cup.drop({ type: "cheer", amt_cheered: 100, alert_id: "b" });
            b.tick(15000);
        }
        const r = (b) => Array.from(b.cup.sim.marbles, (m) => m.r.toFixed(6)).sort();
        assert.deepEqual(r(big), r(stock), cup + ": same size inside the cup");
        assert.deepEqual(r(small), r(stock), cup);
        assert.ok(Math.abs(big.cup.s / stock.cup.s - 2) < 1e-9 && Math.abs(small.cup.s / stock.cup.s - 0.5) < 1e-9, cup + ": drawn twice and half as big");
        const sizes = (b) => Array.from(b.cup.snapshot().marbles, (m) => m[0]).sort();
        assert.deepEqual(sizes(big), sizes(stock), cup + ": saved as sizes on the stock cup");
        assert.equal(stock.cup.popups.style.fontSize, "42px", cup + ": names at their size on the stock cup");
        assert.equal(big.cup.popups.style.fontSize, "84px", cup + ": and twice as big on a cup twice the size");
        assert.equal(small.cup.popups.style.fontSize, "21px", cup);
        assert.ok(Math.abs(stock.cup.radius(44) * 2 * stock.cup.s - 44) < 1e-9, cup + ": a 44 px marble is 44 px on the stock cup");
    }
});

test("block: name popups take their place, size, colors, animation and direction from the settings", () => {
    const at = (props, w = 480, h = 630) => block(Object.assign({ hc_drop_sound: false, hc_break_sound: false }, props),
        { layout: () => ({ x: 100, y: 200, w, h, W: 1920, H: 2160 }) });
    const host = (b) => b.cup.popups;
    const px = (v) => parseFloat(v);
    const above = at({}), middle = at({ hc_popup_place: "middle" }), below = at({ hc_popup_place: "below" });
    assert.ok(px(host(above).style.top) < px(host(middle).style.top) && px(host(middle).style.top) < px(host(below).style.top));
    assert.ok(px(host(below).style.top) >= 630, "below the block");
    assert.ok(host(middle).className.includes("spore-hc-at-middle"));
    const moved = at({ hc_popup_x: 30, hc_popup_y: -20 }), movedBig = at({ hc_popup_x: 30, hc_popup_y: -20 }, 960, 1260), big = at({}, 960, 1260);
    assert.equal(px(host(moved).style.left) - px(host(above).style.left), 30);
    assert.equal(px(host(moved).style.top) - px(host(above).style.top), -20);
    assert.equal(px(host(movedBig).style.left) - px(host(big).style.left), 60, "offsets grow with the cup too");
    const look = at({ hc_popup_size: 30, hc_popup_color: "#ff0000", hc_popup_amount_color: "#00ff00", hc_popup_bg: "#000000",
        hc_popup_anim: "slide", hc_popup_dir: "left", hc_popup_lines: 2 });
    assert.equal(host(look).style.fontSize, "30px");
    assert.equal(host(look).style.color, "#ff0000");
    assert.equal(host(look).style.getPropertyValue("--hc-anim"), "spore-hc-slide");
    assert.deepEqual([host(look).style.getPropertyValue("--mx"), host(look).style.getPropertyValue("--my")], ["-1", "0"]);
    for (const id of ["a", "b", "c"]) { look.cup.drop({ type: "cheer", amt_cheered: 100, username: "Ann", alert_id: id }); look.tick(400); }
    const shown = host(look).children;
    assert.equal(shown.length, 2, "no more names at once than set");
    const inner = shown[1].children[0];
    assert.ok(inner.className.includes("spore-hc-boxed"));
    assert.equal(inner.style.background, "#000000");
    const amount = inner.children.find((n) => n.className === "spore-hc-popup__amount");
    assert.equal(amount.textContent, "+100 bits");
    assert.equal(amount.style.color, "#00ff00");
    assert.equal(inner.textContent, "Ann +100 bits");
    assert.ok(px(shown[0].style.bottom) > 0, "the earlier name moved up a line");
    below.cup.drop({ type: "follow", username: "Ann", alert_id: "a" }); below.tick(400);
    below.cup.drop({ type: "follow", username: "Bo", alert_id: "b" }); below.tick(400);
    assert.ok(px(host(below).children[0].style.top) > 0 && !host(below).children[0].style.bottom, "below the cup, earlier names move down");
    look.tick(5000);
    assert.equal(host(look).children.length, 0, "gone after their time");
    assert.equal(host(at({ hc_popup_anim: "none" })).style.getPropertyValue("--hc-anim"), "none");
    assert.equal(host(at({ hc_popup_place: "nowhere", hc_popup_anim: "spin", hc_popup_dir: "sideways" })).className.includes("spore-hc-at-above"), true,
        "unknown values fall back");
});

test("editor preview: a sample name sits where the popup will be, and stays", () => {
    const { win, H: own } = load();
    const el = win.document.createElement("div");
    win.document.body.appendChild(el);
    const cup = own.paintPreview(el, own.config((k) => ({ hc_popup_place: "below", hc_popup_size: 20 })[k]), { w: 480, h: 630 });
    assert.ok(cup.popups.className.includes("spore-hc-still"));
    assert.equal(cup.popups.style.fontSize, "20px");
    assert.match(cup.popups.textContent, /Mossling \+100 bits/);
    win.__clock.tick(60000);
    assert.equal(cup.popups.children.length, 1);
    const off = own.paintPreview(el, own.config((k) => ({ hc_popup: false })[k]), { w: 480, h: 630 });
    assert.equal(off.popups.children.length, 0);
});

test("block: one loop at a time, even when something wakes the cup during a frame", () => {
    const b = block({ hc_drop_sound: false, hc_break_sound: false });
    let calls = 0;
    const frame = b.cup.frame;
    b.cup.frame = function (now) { calls++; return frame.call(this, now); };
    const dust = b.cup.dust;
    let woken = 0;
    b.cup.dust = function () { woken++; return dust.apply(this, arguments); };
    for (let i = 0; i < 12; i++) { b.cup.drop(TIP(5, { alert_id: "l" + i })); }
    b.tick(1000);
    calls = 0;
    b.tick(1000);
    assert.ok(woken > 0, "landings woke the cup during frames");
    assert.ok(calls <= 63, "no more than one frame per screen frame (16 ms here): " + calls);
    b.tick(20000);
    assert.equal(b.cup.raf, 0, "and it still comes to rest");
});

test("block: marbles, waiting drops and counts come back after a refresh; an old cup starts empty", () => {
    let saved = null;
    const a = block({}, { save: (doc) => { saved = JSON.parse(JSON.stringify(doc)); } });
    a.cup.drop(TIP(5, { alert_id: "a", images: { avatar: "https://cdn.example/a.png" } }));
    a.cup.drop({ type: "giftsub", gift_qty: 4, alert_id: "b" });
    a.tick(20000);
    assert.equal(saved.marbles.length, 5);
    const again = (doc, props) => block(props || {}, { load: (cb) => cb(doc) }).cup;
    const back = again(saved);
    assert.equal(back.sim.marbles.length, 5);
    assert.deepEqual(plain(back.sim.marbles.map((m) => m.art)), plain(a.cup.sim.marbles.map((m) => m.art)));
    assert.equal(back.stats.total, a.cup.stats.total);
    assert.equal(again(Object.assign({}, saved, { saved: saved.saved - 9 * 3600000 })).sim.marbles.length, 0);
    assert.equal(again(saved, { hc_keep: false }).sim.marbles.length, 0);
    for (const junk of [null, 5, {}, { marbles: "x" }, { marbles: [[]], arts: 3 }]) { again(junk); }
});

test("block: months that Twitch reports late resize the marbles, or drop the extra ones", () => {
    const gift = { type: "giftsub", gift_qty: 2, tier: 1, alert_id: "g" };
    const bigger = block({});
    bigger.cup.drop(gift);
    bigger.tick(12000);
    const before = bigger.cup.sim.marbles[0].r;
    bigger.cup.setMonths("g", 6);
    bigger.tick(5000);
    assert.equal(bigger.cup.sim.marbles.length, 2);
    assert.ok(bigger.cup.sim.marbles.every((m) => m.r > before * 1.1));
    const more = block({ hc_gift_months: "more" });
    more.cup.drop(gift);
    more.cup.setMonths("g", 3);
    more.cup.setMonths("unknown", 3);
    more.tick(20000);
    assert.equal(more.cup.sim.marbles.length, 6);
});

test("block: pictures that arrive late go on that alert's marbles only", () => {
    const b = block({});
    b.cup.drop({ type: "follow", username: "Ann", alert_id: "f1" });
    b.cup.drop({ type: "follow", username: "Bob", alert_id: "f2" });
    b.tick(10000);
    b.cup.setImages("f1", { avatar: "https://cdn.example/ann.png", junk: 5 });
    b.cup.setImages("nobody", { avatar: "https://cdn.example/x.png" });
    const art = plain(b.cup.sim.marbles.map((m) => m.art[0]));
    assert.deepEqual(art, [{ t: "avatar", u: "https://cdn.example/ann.png" }, { t: "icon", n: "heart" }]);
});

test("block: a hidden page pauses; drops from then land when it is back", () => {
    const b = block({});
    b.win.document.visibilityState = "hidden";
    b.cup.drop(TIP(5, { alert_id: "a" }));
    b.tick(10000);
    assert.equal(b.cup.sim.marbles.length, 0);
    b.win.document.visibilityState = "visible";
    b.win.document.dispatchEvent(new b.win.Event("visibilitychange"));
    b.tick(15000);
    assert.equal(b.cup.sim.marbles.length, 1);
});

test("block: a set amount breaks it and is told to other templates; preview cups tell nobody", () => {
    const sent = [];
    const b = block({ hc_tip_break: 25 }, { emit: (e, d) => sent.push([e, d.count]) });
    b.cup.drop(TIP(24.99, { alert_id: "a" }));
    b.tick(15000);
    assert.deepEqual(sent, []);
    b.cup.drop(TIP(25, { alert_id: "b" }));
    b.tick(25000);
    assert.deepEqual(sent, [["cup_broken", 1]]);
    assert.equal(b.cup.stats.broken, 1);
    assert.equal(b.cup.raf, 0, "still again after the break");
    b.cup.drop(TIP(5, { alert_id: "c" }));
    b.cup.destroy();
    assert.equal(b.cup.raf, 0);
});

test("block: what breaks the cup goes ahead of waiting marbles, and Fill pours quickly without spilling", () => {
    const b = block({});
    b.cup.fill(40);
    b.tick(4000);
    assert.equal(b.cup.sim.queue.length, 0, "40 marbles poured in 4 s");
    b.tick(8000);
    assert.equal(b.cup.sim.marbles.length, 40);
    for (let i = 0; i < 30; i++) { b.cup.drop(TIP(1, { alert_id: "s" + i })); }
    b.cup.drop(TIP(100, { alert_id: "big" }));
    b.tick(2500);
    assert.equal(b.cup.sim.state !== "ok" || b.cup.stats.broken === 1, true);
    b.tick(40000);
    assert.equal(b.cup.stats.broken, 1);
    assert.equal(b.cup.sim.queue.length, 0, "the waiting ones still land in the new cup");
    assert.ok(b.cup.sim.marbles.length >= 25);
});

/* ------------------------------------------------------------------ channel point actions */

const POINTS = (title, extra) => Object.assign({ type: "points", alert_name: title, point_cost: 500, username: "Ann" }, extra);

test("reward rows: each line is a reward and what it does; an unknown action shakes", () => {
    const rows = plain(H.rewardRows(cfgOf({ hc_rewards: "Smash | r1 | smash | hammer |  | 30 | yes\nWobble |  | dance | | 2\n | x | quake" })));
    assert.deepEqual(rows, [
        { i: 0, title: "Smash", id: "r1", action: "smash", option: "hammer", amount: 0, cooldown: 30, drop: true },
        { i: 1, title: "Wobble", id: "", action: "shake", option: "", amount: 2, cooldown: 0, drop: false },
    ]);
});

test("reward matching: a row's id wins over its title; every row of one reward counts, top to bottom (KITCUP-GAP-2)", () => {
    const cfg = cfgOf({ hc_rewards: "Smash the cup | r1 | smash\nSmash the cup | r2 | quake\nFloaty |  | float\nSmash the cup | r1 | slowmo" });
    const rows = (p) => plain(H.matchRewards(H.readEvent(p), cfg)).map((r) => r.action);
    assert.deepEqual(rows(POINTS("renamed", { twitch_reward_id: "r2" })), ["quake"], "the id wins over the title");
    assert.deepEqual(rows(POINTS("x", { twitch_reward_id: "r1" })), ["smash", "slowmo"], "two rows, one reward");
    assert.deepEqual(rows(POINTS("smash THE cup ")), ["smash", "quake", "slowmo"], "no id: the title, any case");
    assert.deepEqual(rows(POINTS("Smash the cup", { twitch_reward_id: "other" })), [], "another reward with the same title");
    assert.deepEqual(rows(POINTS("floaty", { twitch_reward_id: "r9" })), ["float"], "a row without an id matches by title");
    assert.deepEqual(rows(TIP(5)), [], "only channel points");
});

test("fillIn: {username} and {reward}, and no dangling 'by' without a viewer", () => {
    assert.equal(H.fillIn("SMASHED BY {username}", "Ann"), "SMASHED BY Ann");
    assert.equal(H.fillIn("SMASHED BY {username}", ""), "SMASHED");
    assert.equal(H.fillIn("{username} used {reward}", "Bo", "Quake"), "Bo used Quake");
});

test("block: a reward acts even with channel points off, cools down, and drops its marble only when asked", () => {
    const sent = [];
    const b = block({ hc_rewards: "Wobble |  | shake | | 2 | 30 | no\nPlink |  | shake | | 1 | 0 | yes", hc_points_on: true },
        { emit: (e, d) => sent.push([e, plain(d)]) });
    assert.equal(b.cup.drop(POINTS("Wobble", { alert_id: "a" })), 0, "no marble");
    assert.deepEqual(sent, [["cup_reward_used", { reward: "Wobble", action: "shake", username: "Ann" }]]);
    b.tick(1000);
    b.cup.drop(POINTS("Wobble", { alert_id: "b" }));
    assert.equal(sent.length, 1, "cooling down");
    b.cup.drop(POINTS("Wobble", { alert_id: "b" }));
    assert.equal(sent.length, 1);
    b.win.__clock.tick(31000);
    b.cup.drop(POINTS("Wobble", { alert_id: "c" }));
    assert.equal(sent.length, 2, "ready again");
    assert.equal(b.cup.drop(POINTS("Plink", { alert_id: "d" })), 1, "also drops");
    const off = block({ hc_rewards: "Plink |  | shake | | 1 | 0 | yes", hc_points_on: false });
    assert.equal(off.cup.drop(POINTS("Plink", { alert_id: "e" })), 0, "acts, but points marbles are off");
});

for (const style of ["wreck", "hammer", "lightning"]) {
    test(`smash: ${style} swings in, breaks the cup, stamps the viewer's name on it and settles`, () => {
        const sent = [];
        const b = block({ hc_drop_sound: false, hc_break_sound: false }, { emit: (e, d) => sent.push([e, plain(d)]) });
        b.cup.fill(30);
        b.tick(12000);
        const states = new Set();
        b.cup.act("smash", { style, user: "Ann", reward: "Smash" });
        for (let i = 0; i < 400; i++) { b.tick(50); states.add(b.cup.sim.state); }
        assert.ok(states.has("smash") && states.has("boom"), [...states].join());
        assert.deepEqual(sent.filter((s) => s[0] === "cup_smashed"), [["cup_smashed", { style, username: "Ann" }]]);
        assert.equal(b.cup.stats.broken, 1);
        const stamp = b.el.querySelector(".spore-hc-stamp");
        assert.ok(!stamp || stamp.textContent === "SMASHED BY Ann");
        b.tick(30000);
        assert.equal(b.cup.sim.state, "ok");
        assert.equal(b.cup.sim.sm, null);
        assert.equal(b.cup.raf, 0, "still again");
    });
}

test("smash: the stamp sits on the middle of the cup, and can be switched off", () => {
    const stampAfter = (props) => {
        const b = block(Object.assign({ hc_drop_sound: false, hc_break_sound: false }, props));
        b.cup.act("smash", { style: "lightning", user: "Ann" });
        for (let i = 0; i < 60; i++) {
            b.tick(50);
            const s = b.el.querySelector(".spore-hc-stamp");
            if (s) { return s; }
        }
        return null;
    };
    const s = stampAfter({});
    assert.ok(s, "stamped");
    assert.equal(s.textContent, "SMASHED BY Ann");
    assert.equal(parseFloat(s.style.left), 240, "the middle of the cup across");
    assert.equal(stampAfter({ hc_smash_stamp: false }), null);
});

test("smash: a second smash during the first waits its turn; an unknown style picks one", () => {
    const b = block({ hc_drop_sound: false, hc_break_sound: false });
    b.cup.act("smash", { style: "hammer" });
    b.tick(100);
    b.cup.act("smash", { style: "nope" });
    assert.equal(b.cup.sim.waiting.length, 1);
    b.tick(60000);
    assert.equal(b.cup.stats.broken, 2);
    assert.equal(b.cup.sim.waiting.length, 0);
    assert.ok(H.SMASH_STYLES.includes("wreck"));
});

test("quake, launch, float and slow motion all end and let the cup rest", () => {
    const b = block({ hc_drop_sound: false, hc_spill: 0 });
    b.cup.fill(25);
    b.tick(12000);
    const y0 = b.cup.sim.marbles.reduce((a, m) => a + m.y, 0);
    b.cup.act("launch", { amount: 150 });
    b.tick(150);
    assert.ok(b.cup.sim.marbles.reduce((a, m) => a + m.y, 0) < y0, "thrown up");
    b.cup.act("quake", { amount: 2 });
    b.cup.act("float", { amount: 3 });
    assert.ok(b.cup.sim.gScale < 1);
    b.cup.act("slowmo", { amount: 1 });
    b.tick(40000);
    assert.equal(b.cup.sim.gScale, 1);
    assert.equal(b.cup.raf, 0);
    assert.equal(b.cup.sim.marbles.length, 25, "nothing fell out");
});

/* ----- Durability ----- */

test("durability by weight: a heavy enough marble breaks it, a lighter one cracks it, cracks add up", () => {
    let s = sim("jar", { breakBy: "weight", breakWeight: 8, crackWeight: 3, cracksToBreak: 2 });
    s.add({ r: 30, w: 9 });
    run(s);
    assert.equal(s.count("boom"), 1, "heavy enough");
    s = sim("jar", { breakBy: "weight", breakWeight: 8, crackWeight: 3, cracksToBreak: 2 });
    s.add({ r: 20, w: 1 });
    run(s);
    assert.equal(s.damage, 0, "too light to crack");
    s.add({ r: 24, w: 4 });
    run(s);
    assert.equal(s.damage, 0.5);
    assert.ok(s.scarred && s.cells, "cracked glass");
    s.add({ r: 24, w: 4 });
    run(s);
    assert.equal(s.count("boom"), 1, "the second crack breaks it");
    assert.equal(s.damage, 0, "the new cup is whole");
});

test("durability by impact: with no number of cracks set, cracks only show and never break it", () => {
    const s = sim("jar", { breakBy: "impact", breakStrength: 500, crackStrength: 0.5, cracksToBreak: 0 });
    for (let i = 0; i < 20; i++) { s.add({ r: 22, w: 3 }); run(s); }
    assert.equal(s.count("boom"), 0);
    assert.ok(s.damage > 0.5 && s.damage < 1);
});

test("hit points: every marble does damage by its setting; used up, the cup breaks", () => {
    let s = sim("jar", { breakBy: "hp", hp: 100, hpDamage: "marble" });
    for (let i = 0; i < 3; i++) { s.add({ r: 18, w: 1 }); run(s); }
    assert.ok(Math.abs(s.damage - 0.3) < 1e-9);
    assert.equal(s.count("damage"), 3);
    for (let i = 0; i < 7; i++) { s.add({ r: 18, w: 1 }); run(s); }
    assert.equal(s.count("boom"), 1);
    s = sim("jar", { breakBy: "hp", hp: 100, hpDamage: "value" });
    s.add({ r: 18, w: 1, val: 0.25 });
    run(s);
    assert.equal(s.damage, 0.25, "a quarter of its break amount takes a quarter");
    s = sim("jar", { breakBy: "hp", hp: 100, hpDamage: "weight" });
    s.add({ r: 18, w: 2 });
    run(s);
    assert.ok(Math.abs(s.damage - 0.2) < 1e-9);
    s = sim("jar", { breakBy: "hp", hp: 10, hpDamage: "marble", minFill: 0.9 });
    s.add({ r: 18, w: 1 });
    run(s);
    assert.equal(s.damage, 1);
    assert.equal(s.count("boom"), 0, "waits at no hit points until it is full enough");
    s.repair(0.5);
    assert.equal(s.damage, 0.5);
});

test("an unbreakable cup: no smash, no damage, no Break now", () => {
    const s = sim("jar", { breakOn: false, breakBy: "hp", hp: 10, hpDamage: "marble" });
    s.smash("hammer");
    assert.equal(s.state, "ok");
    s.add({ r: 18, w: 1 });
    run(s);
    assert.equal(s.damage, 0);
    const b = block({ hc_break: false, hc_drop_sound: false });
    b.cup.breakNow();
    b.cup.act("damage", { amount: 100, style: "coin" });
    b.cup.act("smash", { style: "wreck" });
    b.tick(20000);
    assert.equal(b.cup.stats.broken, 0);
    assert.equal(b.cup.sim.queue.length + b.cup.sim.marbles.length, 0);
});

test("hit points in the overlay: damage numbers, an HP bar, the rules' output, repairs over time", () => {
    const sent = [];
    const b = block({ hc_drop_sound: false, hc_break_by: "hp", hc_hp: 200, hc_hp_damage: "marble", hc_heal: 50 },
        { emit: (e, d) => sent.push([e, plain(d)]) });
    b.cup.drop({ type: "cheer", amt_cheered: 100, username: "Ann", alert_id: "a" });
    b.tick(1500);
    assert.equal(b.cup.sim.damage, 0.05);
    assert.ok(b.cup.numbers.length === 1 && b.cup.numbers[0].text === "-10");
    assert.deepEqual(sent.find((x) => x[0] === "cup_damaged"), ["cup_damaged", { hp: 190, max: 200, percent: 95, repaired: false }]);
    b.cup.c.calls.length = 0;
    b.cup.draw();
    assert.ok(b.cup.c.calls.some((c) => c[0] === "fillText" && c[1][0] === "HP 190 / 200"));
    b.tick(20000);
    assert.ok(b.cup.sim.damage < 0.05, "repairs half the cup a minute");
    b.cup.act("damage", { amount: 30, style: "coin" });
    assert.ok(b.cup.sim.damage > 0.29);
    b.cup.act("repair", {});
    assert.equal(b.cup.sim.damage, 0);
});

test("damage stays after a refresh, unless Damage stays after a refresh is off", () => {
    for (const keep of [true, false]) {
        const b = block({ hc_drop_sound: false, hc_break_by: "hp", hc_hp: 100, hc_damage_keep: keep });
        b.cup.act("damage", { amount: 40 });
        const doc = JSON.parse(JSON.stringify(b.cup.snapshot()));
        const again = block({ hc_drop_sound: false, hc_break_by: "hp", hc_hp: 100, hc_damage_keep: keep }, { load: (cb) => cb(doc) });
        assert.equal(again.cup.sim.damage, keep ? 0.4 : 0, String(keep));
    }
});

test("knocked out: at 0 a launch keeps every marble in; at 100 some fly out of the cup", () => {
    const inside = (s) => s.marbles.filter((m) => Math.abs(m.x) < s.wide && m.y > s.rim && m.y < s.floor).length;
    for (const spill of [0, 100]) {
        const b = block({ hc_drop_sound: false, hc_spill: spill });
        b.cup.fill(40);
        b.tick(12000);
        assert.equal(inside(b.cup.sim), 40);
        b.cup.act("launch", { amount: 300 });
        b.tick(15000);
        if (spill) { assert.ok(inside(b.cup.sim) < 40, "some spilled"); } else { assert.equal(inside(b.cup.sim), 40); }
    }
});

test("small poured marbles (Fill, Drop small marbles) don't wear the cup down", () => {
    const b = block({ hc_drop_sound: false, hc_break_by: "hp", hc_hp: 50, hc_hp_damage: "marble" });
    b.cup.fill(40);
    b.tick(12000);
    assert.equal(b.cup.sim.damage, 0);
    assert.equal(b.cup.stats.broken, 0);
});

/* ------------------------------------------------------------------ bug hunt: KITCUP-1, 3, 18-22 */

test("a cup at the top of a small template: every drop gets through and the cup comes to rest (KITCUP-1)", () => {
    for (const [w, h, W, HH] of [[480, 630, 480, 630], [480, 630, 1920, 1080], [300, 200, 800, 200]]) {
        for (const full of ["spill", "empty", "oldest", "stop"]) {
            const b = block({ hc_full: full, hc_break: false, hc_drop_sound: false }, { layout: () => ({ x: (W - w) / 2, y: 0, w, h, W, H: HH }) });
            for (let i = 0; i < 90; i++) { b.cup.queueMarble({ size: 60, weight: 2, art: [] }, ""); }
            b.cup.wake();
            for (let i = 0; i < 30 && (b.cup.raf || b.cup.sim.queue.length); i++) { b.tick(5000); }
            const at = `${w}x${h} in ${W}x${HH}, ${full}`;
            assert.equal(b.cup.sim.queue.length, 0, at + ": drops still waiting");
            assert.equal(b.cup.raf, 0, at + ": still drawing");
            b.cup.destroy();
        }
    }
});

test("low gravity and floating marbles don't count as a full cup or a reached goal (KITCUP-3)", () => {
    const b = block({ hc_goal: true, hc_goal_height: 60, hc_drop_sound: false, hc_spill: 0 });
    b.cup.fill(12);
    b.tick(12000);
    assert.ok(b.cup.sim.fill() < 0.6);
    b.cup.act("float", { amount: 20 });
    b.tick(40000);
    assert.deepEqual([b.cup.stats.filled, b.cup.sim.goalDone], [0, false]);
    const s = sim("jar", { breakOn: false });
    s.add({ r: 20, w: 1, g: -0.5 });
    run(s, 1500);
    assert.ok(s.marbles.length === 1 && s.marbles[0].y < s.rim + 60, "it floats under the rim");
    assert.equal(s.fill(), 0);
    assert.equal(s.count("full"), 0);
});

test("a cheer keeps the words that only look like cheermotes (KITCUP-18)", () => {
    const said = (p) => H.readEvent(Object.assign({ type: "cheer", amt_cheered: 100 }, p)).message.replace(/\s+/g, " ").trim();
    assert.equal(said({ message: "Cheer100 GTA6 on PS5 in 2027 w00t" }), "GTA6 on PS5 in 2027 w00t");
    assert.equal(said({ message: "Cheer50 nice Cheer50 4k60" }), "nice 4k60");
    assert.equal(said({ message: "4Head100 lol" }), "lol");
    assert.equal(said({ message: "mossy50 hi mossy50 PS5" }), "hi PS5", "a channel's own cheermote");
    assert.equal(said({ message: "mossy60 hi other40" }), "hi", "two of them that make up the cheer");
    assert.equal(said({ message: "mossy60 PS5" }), "mossy60 PS5", "not sure: nothing is taken away");
    assert.equal(said({ message: "My50 PS5", fragments: [{ type: "cheermote", text: "My50" }, { type: "text", text: " PS5" }] }), "PS5");
    assert.equal(said({ message: "GTA6 rocks", platform: "kick", source: "kick", amt_cheered: 6 }), "GTA6 rocks", "Kick has no cheermotes");
});

test("breaking by impact: Only when this full is the whole rule, without a hidden 45% (KITCUP-19)", () => {
    const hit = (minFill) => {
        const s = sim("jar", { breakBy: "impact", breakStrength: 22, minFill });
        s.add({ r: 46, w: 45 });
        run(s);
        return s.count("boom");
    };
    assert.equal(hit(0), 1);
    assert.equal(hit(0.5), 0);
});

test("damage from a rule or reward breaks the cup when breaking goes by amount or hit points too (KITCUP-20)", () => {
    for (const by of ["amount", "hp"]) {
        const b = block({ hc_break_by: by, hc_cracks_to_break: 0, hc_drop_sound: false, hc_break_sound: false });
        for (let i = 0; i < 10; i++) { b.cup.act("damage", { amount: 10, style: "coin" }); }
        b.tick(20000);
        assert.equal(b.cup.stats.broken, 1, by);
    }
    for (const by of ["impact", "weight"]) {
        const b = block({ hc_break_by: by, hc_cracks_to_break: 0, hc_drop_sound: false, hc_break_sound: false });
        for (let i = 0; i < 20; i++) { b.cup.act("damage", { amount: 10, style: "coin" }); }
        b.tick(20000);
        assert.equal(b.cup.stats.broken, 0, by + ": with no number of cracks set, cracks only show");
    }
});

test("a goal at 100% is reached by a full cup, also when it empties at once (KITCUP-21)", () => {
    for (const full of ["spill", "empty"]) {
        const s = sim("jar", { full, goal: true, goalHeight: 1, breakOn: false, maxMarbles: 400 });
        for (let i = 0; i < 60; i++) { s.add({ r: 20, w: 2 }); }
        run(s, 20000, () => { if (s.count("full")) { s.queue = []; } });
        assert.ok(s.count("full") >= 1, full);
        assert.ok(s.count("goal") >= 1, full);
    }
});

test("actions for a busy cup wait for their turn, in order, and a smash waits with them (KITCUP-22)", () => {
    const b = block({ hc_drop_sound: false, hc_break_sound: false });
    for (let i = 0; i < 10; i++) { b.cup.act("smash", { style: "hammer" }); }
    b.cup.act("damage", { amount: 30 });
    b.cup.act("damage", { amount: 30 });
    b.cup.act("repair", { amount: 20 });
    b.tick(200000);
    assert.equal(b.cup.stats.broken, 10);
    assert.ok(Math.abs(b.cup.sim.damage - 0.4) < 1e-9, String(b.cup.sim.damage));
    assert.equal(b.cup.raf, 0);
    b.cup.breakNow();
    b.cup.act("damage", { amount: 50, style: "coin" });
    b.cup.act("damage", { amount: 50, style: "coin" });
    b.tick(60000);
    assert.equal(b.cup.stats.broken, 12, "the coin breaks the old cup, the damage the new one");
    b.cup.fill(10);
    b.tick(8000);
    b.cup.empty();
    b.cup.empty();
    b.cup.shake();
    assert.equal(b.cup.sim.waiting.length, 1, "emptying twice is once");
    b.tick(20000);
    assert.equal(b.cup.sim.marbles.length, 0);
    assert.equal(b.cup.raf, 0);
});

test("a reward with two rows does both, says its name once and cools down per row (KITCUP-GAP-2)", () => {
    const sent = [];
    const b = block({ hc_rewards: "Chaos | r1 | slowmo |  | 2\nChaos | r1 | drop |  | 3 | 60", hc_drop_sound: false }, { emit: (n, d) => sent.push([n, d]) });
    const use = (id) => b.cup.drop({ type: "points", alert_name: "Chaos", twitch_reward_id: "r1", username: "Ann", alert_id: id });
    use("a");
    assert.ok(b.cup.slowUntil > 0);
    assert.equal(b.cup.sim.queue.length, 3);
    use("b");
    assert.equal(b.cup.sim.queue.length, 3, "the second row is cooling down");
    const used = sent.filter((x) => x[0] === "cup_reward_used").map((x) => x[1].action);
    assert.deepEqual(used, ["slowmo, drop", "slowmo"]);
});

test("names stay inside the template: with no room above or below the cup they stand at its edge (KITCUP-2)", () => {
    const at = (y, H, props, W = 480) => block(Object.assign({ hc_drop_sound: false }, props), { layout: () => ({ x: 0, y, w: 480, h: 630, W, H }) });
    const top = (b) => parseFloat(b.cup.popups.style.top);
    const tight = at(0, 630), roomy = at(300, 1080);
    assert.equal(top(tight), 0);
    assert.ok(tight.cup.popups.className.includes("spore-hc-at-below"), "stacks down from the top edge");
    assert.ok(roomy.cup.popups.className.includes("spore-hc-at-above"));
    assert.equal(top(at(450, 1080, { hc_popup_place: "above" })), top(roomy), "unchanged where there is room");
    const under = at(0, 630, { hc_popup_place: "below" });
    assert.equal(top(under), 630);
    assert.ok(under.cup.popups.className.includes("spore-hc-at-above"), "stacks up from the bottom edge");
    assert.equal(top(at(0, 630, { hc_popup_place: "middle", hc_popup_y: -2000 })) > 0, true, "moved out by hand: back in");
    tight.cup.popup("Ann"); tight.cup.popup("Bo");
    assert.ok(parseFloat(tight.cup.popups.children[0].style.top) > 0, "the earlier name moves down");
});

test("editor preview: the sample name moves in like the overlay's when the editor says where the cup stands (KITCUP-2)", () => {
    const { win, H: own } = load();
    const top = (at) => {
        const el = win.document.createElement("div");
        win.document.body.appendChild(el);
        return parseFloat(own.paintPreview(el, own.config(() => undefined), { w: 480, h: 630, at }).popups.style.top);
    };
    assert.ok(top(undefined) < 0);
    assert.equal(top({ x: 0, y: 0, W: 480, H: 630 }), 0);
    assert.equal(top({ x: 0, y: 300, W: 1920, H: 1080 }), top(undefined));
});
