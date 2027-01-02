// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
/*
 * Spore Studio Hype Cup: modifiers. If/then rules for marbles.
 *
 * A modifier is { name, on, match: "all" | "any", when: [condition], then: [effect] }.
 * A condition is { if: id, ...its args }; an effect is { at: moment, do: id, secs (for "after"), ...its args }.
 * When an alert's conditions match, its marbles carry the modifier (b.fx: indexes into the list) and its
 * effects run at their moment: as the marble drops, when it first lands, on every hard bounce, when it
 * comes to rest, some seconds later, or when the cup breaks.
 *
 * CONDITIONS, MOMENTS, EFFECTS and RECIPES are plain tables: the editor, the preview's Test buttons and
 * the tests are all built from them, so a new effect is one entry here.
 *
 * hype_cup.js works without this file (no modifiers). Loaded before it on overlays and in the editor.
 */
(function (root) {
    'use strict';

    function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
    function num(v, fallback) {
        var n = typeof v === 'number' ? v : parseFloat(v);
        return isFinite(n) ? n : fallback;
    }
    function words(text) {
        return String(text || '').split(/[,\n]/).map(function (s) { return s.trim().toLowerCase(); }).filter(Boolean);
    }
    var SUBS = { sub: 1, resub: 1, gift: 1 };

    /* ----- Samples: an alert that meets the conditions, for the Test buttons ----- */

    var SAMPLE_KIND = {
        sub: { type: 'sub', tier: 1 }, resub: { type: 'resub', tier: 1, cumulative_months: 6 }, gift: { type: 'giftsub', tier: 1, gift_qty: 1 },
        bits: { type: 'cheer', amt_cheered: 100 }, tip: { type: 'donation', donation_amount: 5, currency: 'USD' }, follow: { type: 'follow' },
        raid: { type: 'raid', raider_count: 20 }, points: { type: 'points', point_cost: 500, alert_name: 'Test reward' },
        streak: { type: 'streak', streak_count: 5 }, train: { type: 'hype_train_start', level: 1 }
    };
    var AMOUNT_FIELD = {
        cheer: 'amt_cheered', donation: 'donation_amount', raid: 'raider_count', points: 'point_cost', giftsub: 'gift_qty',
        streak: 'streak_count', sub: 'duration_months', resub: 'cumulative_months', hype_train_start: 'level'
    };
    function sampleKind(p, kind) {
        var s = SAMPLE_KIND[kind];
        if (!s) { return; }
        Object.keys(p).forEach(function (k) { if (k !== 'username' && k !== 'platform' && k !== 'message') { delete p[k]; } });
        Object.assign(p, s);
    }
    function subish(p) { if (!SUBS[{ sub: 'sub', resub: 'resub', giftsub: 'gift' }[p.type]]) { sampleKind(p, 'sub'); } }
    function setAmount(p, v) {
        if (!p.type || !AMOUNT_FIELD[p.type]) { sampleKind(p, 'bits'); }
        p[AMOUNT_FIELD[p.type]] = Math.max(1, v);
    }

    /* ----- WHEN: conditions -----
       args: { k, label, t: number | text | select | color | kinds, d: default, o: select options, min, max, show: {key: [values]} } */

    var TIERS = [['prime', 'Prime'], ['1', 'Tier 1'], ['2', 'Tier 2'], ['3', 'Tier 3']];
    var KIND_NAMES = [['sub', 'Sub'], ['resub', 'Resub'], ['gift', 'Gift subs'], ['bits', 'Bits'], ['tip', 'Tip'], ['follow', 'Follow'],
        ['raid', 'Raid'], ['points', 'Channel points'], ['streak', 'Watch streak'], ['train', 'Hype train']];
    var N = function (label, d, min, max) { return { k: 'n', label: label, t: 'number', d: d, min: min === undefined ? 0 : min, max: max }; };

    var CONDITIONS = {
        kind: {
            label: 'Event is', args: [{ k: 'kinds', label: 'Any of', t: 'kinds', d: 'sub' }],
            test: function (ev, c, a) { return words(a.kinds).indexOf(ev.kind) >= 0; },
            sample: function (a, p) { sampleKind(p, words(a.kinds)[0]); }
        },
        tier: {
            label: 'Sub tier is', args: [{ k: 'tier', label: 'Tier', t: 'select', d: '2', o: TIERS }],
            test: function (ev, c, a) { return !!SUBS[ev.kind] && (a.tier === 'prime' ? ev.prime : !ev.prime && String(ev.tier) === String(a.tier)); },
            sample: function (a, p) {
                subish(p);
                if (a.tier === 'prime') { sampleKind(p, 'sub'); p.is_prime = true; } else { p.tier = num(a.tier, 1); }
            }
        },
        months: {
            label: 'Months paid at once', args: [N('At least', 3, 1)],
            test: function (ev, c, a) { return !!SUBS[ev.kind] && ev.months >= a.n; },
            sample: function (a, p) { subish(p); p.duration_months = Math.max(1, a.n); }
        },
        gifts: {
            label: 'Gift subs at once', args: [N('At least', 5, 1)],
            test: function (ev, c, a) { return ev.kind === 'gift' && ev.qty >= a.n; },
            sample: function (a, p) { if (p.type !== 'giftsub') { sampleKind(p, 'gift'); } p.gift_qty = Math.max(1, a.n); }
        },
        subbed: {
            label: 'Months subscribed', args: [N('At least', 12, 1)],
            test: function (ev, c, a) { return !!SUBS[ev.kind] && Math.max(ev.total, ev.months) >= a.n; },
            sample: function (a, p) { sampleKind(p, 'resub'); p.cumulative_months = Math.max(1, a.n); }
        },
        amount: {
            label: 'Amount (bits, $, viewers, points…)',
            args: [{ k: 'op', label: 'Is', t: 'select', d: 'ge', o: [['ge', 'at least'], ['le', 'at most'], ['between', 'between']] },
                { k: 'n', label: 'Amount', t: 'number', d: 100, min: 0 }, { k: 'm', label: 'and', t: 'number', d: 1000, min: 0, show: { op: ['between'] } }],
            test: function (ev, c, a) {
                var v = ev.amount;
                if (!(v > 0)) { return false; }
                return a.op === 'le' ? v <= a.n : (a.op === 'between' ? v >= Math.min(a.n, a.m) && v <= Math.max(a.n, a.m) : v >= a.n);
            },
            sample: function (a, p) { setAmount(p, a.op === 'between' ? Math.min(a.n, a.m) : (a.op === 'le' ? Math.max(1, Math.min(a.n, 1)) : a.n)); }
        },
        user: {
            label: 'Viewer is', args: [{ k: 'names', label: 'Names (commas)', t: 'text', d: '' }],
            test: function (ev, c, a) { return words(a.names).indexOf(String(ev.user).toLowerCase()) >= 0; },
            sample: function (a, p) { p.username = words(a.names)[0] || p.username; }
        },
        message: {
            label: 'Message has a word', args: [{ k: 'words', label: 'Any of (commas)', t: 'text', d: 'boom' }],
            test: function (ev, c, a) {
                var m = String(ev.message || '').toLowerCase();
                return words(a.words).some(function (w) { return m.indexOf(w) >= 0; });
            },
            sample: function (a, p) { p.message = words(a.words)[0] || 'boom'; }
        },
        platform: {
            label: 'Comes from', args: [{ k: 'p', label: 'Service', t: 'select', d: 'twitch', o: [['twitch', 'Twitch'], ['youtube', 'YouTube'], ['kick', 'Kick'], ['tips', 'Tips']] }],
            test: function (ev, c, a) { return ev.platform === a.p; },
            sample: function (a, p) { if (a.p === 'tips') { sampleKind(p, 'tip'); } else { p.platform = a.p; } }
        },
        reward: {
            label: 'Channel point reward is', args: [{ k: 'title', label: 'Title (empty: any)', t: 'text', d: '' }],
            test: function (ev, c, a) {
                return ev.kind === 'points' && (!a.title || String(ev.reward && ev.reward.title || '').trim().toLowerCase() === a.title.trim().toLowerCase());
            },
            sample: function (a, p) { sampleKind(p, 'points'); p.alert_name = a.title || 'Test reward'; }
        },
        fuller: {
            label: 'Cup is at least … full', args: [N('Percent', 50, 0, 100)],
            test: function (ev, c, a) { return c.fill * 100 >= a.n; }
        },
        emptier: {
            label: 'Cup is less than … full', args: [N('Percent', 30, 0, 100)],
            test: function (ev, c, a) { return c.fill * 100 < a.n; }
        },
        marbles: {
            label: 'Marbles in the cup', args: [N('At least', 50, 0)],
            test: function (ev, c, a) { return c.count >= a.n; }
        },
        train: {
            label: 'A hype train is on', args: [N('Level at least', 1, 1)],
            test: function (ev, c, a) { return c.train >= a.n; }
        },
        combo: {
            label: 'Combo: alerts close together', args: [N('Alerts', 5, 2), { k: 's', label: 'Within (s)', t: 'number', d: 10, min: 1 }],
            test: function (ev, c, a) {
                return c.recent.filter(function (t) { return c.now - t <= a.s * 1000; }).length >= a.n;
            }
        },
        again: {
            label: 'Same viewer again', args: [{ k: 's', label: 'Within (s)', t: 'number', d: 60, min: 1 }],
            test: function (ev, c, a) { return c.prevBy !== undefined && c.now - c.prevBy <= a.s * 1000; }
        },
        nth: {
            label: 'Every Nth alert', args: [N('N', 100, 1)],
            test: function (ev, c, a) { return a.n >= 1 && c.nth % Math.round(a.n) === 0; }
        },
        first: {
            label: 'First marble in an empty cup', args: [],
            test: function (ev, c) { return c.count === 0; }
        },
        chance: {
            label: 'Random chance', args: [N('Percent', 10, 0, 100)],
            test: function (ev, c, a) { return c.rng() * 100 < a.n; }
        }
    };

    /* ----- AT: moments ----- */

    var MOMENTS = [['drop', 'As it drops'], ['land', 'When it first lands'], ['bounce', 'On every hard bounce'],
        ['rest', 'When it comes to rest'], ['after', 'Some seconds later'], ['break', 'When the cup breaks']];
    var MOMENT_IDS = {};
    MOMENTS.forEach(function (m) { MOMENT_IDS[m[0]] = 1; });

    /* ----- THEN: effects -----
       run(E, b, a): E the cup's modifier engine, b the marble, a the effect's args. */

    var COLORS = { gold: '#facc15', silver: '#e2e8f0', pink: '#f472b6', blue: '#60a5fa', purple: '#a855f7', green: '#4ade80', red: '#f87171' };
    var SECS = function (d) { return { k: 's', label: 'Seconds', t: 'number', d: d, min: 0.2, max: 120 }; };
    var X = function (label, d, min, max) { return { k: 'x', label: label, t: 'number', d: d, min: min, max: max }; };
    var SMASH_CHOICES = [['random', 'Surprise me'], ['wreck', 'Wrecking ball'], ['hammer', 'Giant hammer'], ['lightning', 'Lightning strike'], ['coin', 'Heavy coin']];
    var BURSTS = [['confetti', 'Confetti'], ['sparks', 'Sparks'], ['fireworks', 'Fireworks'], ['hearts', 'Hearts'], ['coins', 'Coins'], ['stars', 'Stars'], ['snow', 'Snowflakes']];
    var DROP_ONLY = ['drop'];
    var NOT_ON_BOUNCE = ['bounce'];   // more energy, more bounces, more energy…
    var BREAK_ONLY = ['break'];

    var EFFECTS = {
        /* Body */
        size: { group: 'Body', label: 'Size ×', args: [X('Times', 1.5, 0.2, 4)], run: function (E, b, a) { E.resize(b, b.r * a.x); } },
        weight: { group: 'Body', label: 'Weight ×', args: [X('Times', 3, 0.05, 20)], run: function (E, b, a) { b.w = Math.max(0.05, b.w * a.x); b.e = undefined; } },
        bouncy: { group: 'Body', label: 'Bounciness ×', args: [X('Times', 2, 0, 5)], run: function (E, b, a) { b.eMul = (b.eMul || 1) * a.x; b.e = undefined; } },
        gravity: {
            group: 'Body', label: 'Gravity ×', hint: 'Below 0 it floats up and bobs under the rim',
            args: [X('Times', -0.4, -2, 4)], run: function (E, b, a) { b.g = a.x; }
        },
        rubber: {
            group: 'Body', label: 'Super bouncy for a while', args: [N('Bounces', 6, 1, 50)],
            run: function (E, b, a) { if (!b.rubber) { b.eKeep = b.eMul || 1; } b.rubber = Math.round(a.n); b.eMul = 9; b.e = undefined; }
        },
        ghost: {
            group: 'Body', label: 'Ghost: passes through marbles', args: [SECS(4)],
            run: function (E, b, a) { b.ghost = Math.round(a.s * 60); E.live(b); }
        },
        magnet: {
            group: 'Body', label: 'Magnet',
            args: [{ k: 'mode', label: 'Marbles', t: 'select', d: 'pull', o: [['pull', 'Pull in'], ['push', 'Push away']] },
                { k: 'p', label: 'Strength (%)', t: 'number', d: 100, min: 10, max: 400 }, { k: 'reach', label: 'Reach', t: 'number', d: 130, min: 30, max: 400 }, SECS(8)],
            run: function (E, b, a) { b.magnet = { sign: a.mode === 'push' ? -1 : 1, p: a.p / 100, reach: a.reach, t: Math.round(a.s * 60) }; E.live(b); }
        },
        heartbeat: {
            group: 'Body', label: 'Heartbeat (pulses)', args: [SECS(6)],
            run: function (E, b, a) { b.beat = { r0: b.beat ? b.beat.r0 : b.r, t: Math.round(a.s * 60) }; E.live(b); }
        },
        spin: {
            group: 'Body', label: 'Spin', args: [{ k: 'x', label: 'Speed', t: 'number', d: 10, min: -40, max: 40 }],
            run: function (E, b, a) { b.spin = a.x / 60; E.live(b); }
        },

        /* Look */
        glow: { group: 'Look', label: 'Glow', args: [{ k: 'c', label: 'Color', t: 'color', d: '#facc15' }], run: function (E, b, a) { E.look(b).glow = a.c; } },
        trail: {
            group: 'Look', label: 'Trail',
            args: [{ k: 'style', label: 'Style', t: 'select', d: 'rainbow', o: [['rainbow', 'Rainbow'], ['fire', 'Fire'], ['sparkle', 'Sparkle'], ['smoke', 'Smoke'], ['color', 'One color']] },
                { k: 'c', label: 'Color', t: 'color', d: '#60a5fa', show: { style: ['color'] } }],
            run: function (E, b, a) { var l = E.look(b); l.trail = a.style; l.tc = a.c; E.live(b); }
        },
        hue: {
            group: 'Look', label: 'Recolor', args: [{ k: 'x', label: 'Hue shift (°)', t: 'number', d: 180, min: -360, max: 360 }],
            run: function (E, b, a) { E.look(b).hue = a.x; }
        },
        rainbow: { group: 'Look', label: 'Rainbow colors', args: [], run: function (E, b) { E.look(b).rainbow = 1; E.live(b); } },
        picture: {
            group: 'Look', label: 'Swap the picture', args: [{ k: 'pic', label: 'Picture (gold, star, heart, crown… or a link)', t: 'text', d: 'gold' }],
            run: function (E, b, a) {
                var art = E.I.pictureArt(a.pic);
                if (!art) { return; }
                b.art = [art].concat((b.art || []).filter(function (x) { return x.t === 'icon'; }).slice(-1));
                b.artKey = undefined;
                E.I.pictureFor(b.art);
            }
        },
        mystery: {
            group: 'Look', label: 'Mystery marble', hint: 'A “?” until it lands, then it shows itself',
            args: [], run: function (E, b) { if (!b.hit) { E.look(b).mystery = 1; } }
        },

        /* Drop style */
        meteor: {
            group: 'Drop style', label: 'Meteor', hint: 'Comes in fast and on fire, and hits hard', at: DROP_ONLY, args: [],
            run: function (E, b) {
                var side = E.rng() < 0.5 ? -1 : 1, x0 = side * E.sim.neck * (2.6 + E.rng()), T = 0.42;
                E.aim(b, x0, b.y, (E.rng() - 0.5) * E.sim.neck * 0.4, E.sim.rim + b.r, T);
                var l = E.look(b);
                if (!l.trail) { l.trail = 'fire'; }
                b.meteor = 1;
                E.live(b);
            }
        },
        chute: {
            group: 'Drop style', label: 'Parachute', hint: 'Floats down gently', at: DROP_ONLY, args: [],
            run: function (E, b) { b.chute = 1; b.gKeep = b.g; b.g = 0.07; E.live(b); }
        },
        cannon: {
            group: 'Drop style', label: 'Cannon', at: DROP_ONLY,
            args: [{ k: 'side', label: 'From', t: 'select', d: 'random', o: [['random', 'Either side'], ['left', 'The left'], ['right', 'The right']] }],
            run: function (E, b, a) {
                var A = E.sim.arena, side = a.side === 'left' ? -1 : (a.side === 'right' ? 1 : (E.rng() < 0.5 ? -1 : 1));
                var x0 = side < 0 ? Math.max(A.l + b.r + 4, -E.sim.wide * 4) : Math.min(A.r - b.r - 4, E.sim.wide * 4);
                var y0 = E.sim.rim - 40;
                b.x = x0;
                b.y = y0;
                E.lob(b, x0, y0, (E.rng() - 0.5) * E.sim.neck * 0.3);
                E.burst(x0, y0, 'smoke', 14);
                E.burst(x0, y0, 'sparks', 16);
            }
        },
        portal: {
            group: 'Drop style', label: 'Portal', hint: 'Appears inside the cup', at: DROP_ONLY, args: [],
            run: function (E, b) {
                var S = E.sim, x = (E.rng() - 0.5) * S.wide * 0.9, y = S.rim + (S.floor - S.rim) * 0.3;
                b.x = x;
                b.y = y;
                b.vx = b.vy = 0;
                b.incup = true;
                b.grow = b.r;
                b.r = 4;
                E.ring(x, y, '#c084fc', 70);
                E.ring(x, y, '#22d3ee', 45);
                E.burst(x, y, 'sparks', 20, '#c084fc');
            }
        },
        clones: {
            group: 'Drop style', label: 'Clones', at: DROP_ONLY, args: [N('Marbles in all', 3, 2, 12)],
            run: function (E, b, a) {
                if (b.clone) { return; }
                for (var i = 1; i < Math.round(a.n); i++) { E.sim.add(E.copy(b, { clone: 1 })); }
            }
        },

        /* Boom */
        explode: {
            group: 'Boom', label: 'Explode into marbles',
            args: [N('Marbles (0: one per month or gift)', 6, 0, 24), { k: 'size', label: 'Their size (%)', t: 'number', d: 45, min: 10, max: 90 },
                { k: 'levels', label: 'They explode again', t: 'select', d: '0', o: [['0', 'No'], ['1', 'Once'], ['2', 'Twice']] }],
            run: function (E, b, a) { E.explode(b, a); }
        },
        shockwave: {
            group: 'Boom', never: NOT_ON_BOUNCE, label: 'Shockwave', args: [{ k: 'p', label: 'Power (%)', t: 'number', d: 100, min: 10, max: 400 }],
            run: function (E, b, a) { E.shockwave(b.x, b.y + b.r * 0.5, a.p / 100, b); }
        },
        jump: {
            group: 'Boom', never: NOT_ON_BOUNCE, label: 'Jump', args: [{ k: 'p', label: 'Power (%)', t: 'number', d: 100, min: 10, max: 300 }],
            run: function (E, b, a) { b.vy = -E.sim.upTo(b, 1000 * a.p / 100); E.sim.lidFor(60); E.sim.wake(); }
        },
        burst: {
            group: 'Boom', label: 'Burst', args: [{ k: 'kind', label: 'Of', t: 'select', d: 'confetti', o: BURSTS }, N('How many', 40, 1, 150)],
            run: function (E, b, a) { E.burst(b.x, b.y, a.kind, a.n); }
        },
        freeze: {
            group: 'Boom', label: 'Freeze nearby marbles', args: [{ k: 'reach', label: 'Reach', t: 'number', d: 100, min: 20, max: 400 }, SECS(6)],
            run: function (E, b, a) {
                E.near(b, a.reach, true).forEach(function (m) { m.frozen = Math.round(a.s * 60); E.live(m); });
                E.burst(b.x, b.y, 'snow', 26);
                E.ring(b.x, b.y, '#bae6fd', a.reach);
            }
        },
        blackhole: {
            group: 'Boom', label: 'Black hole', hint: 'Swallows the nearest marbles, then pops', args: [N('Marbles', 8, 1, 40)],
            run: function (E, b, a) { if (!b.hole) { b.hole = { n: Math.round(a.n), eaten: 0, t: 0 }; b.gHeld = b.g; b.g = 0; E.live(b); } }
        },
        transmute: {
            group: 'Boom', label: 'Nearby marbles take its picture', args: [{ k: 'reach', label: 'Reach', t: 'number', d: 110, min: 20, max: 400 }],
            run: function (E, b, a) {
                E.near(b, a.reach, false).forEach(function (m) {
                    m.art = b.art;
                    m.artKey = undefined;
                    E.burst(m.x, m.y, 'stars', 5);
                });
            }
        },
        mitosis: {
            group: 'Boom', label: 'Split in two', args: [N('Times at most', 3, 1, 5)],
            run: function (E, b, a) { E.split(b, Math.round(a.n)); }
        },
        inflate: {
            group: 'Boom', label: 'Grow… and pop', args: [X('Up to × its size', 2.5, 1.1, 6), SECS(3)],
            run: function (E, b, a) { if (!b.inflate) { b.inflate = { to: Math.min(E.sim.maxRadius(), b.r * a.x), t: Math.round(a.s * 60), r0: b.r, k: 0 }; E.live(b); } }
        },
        pop: { group: 'Boom', label: 'Pop', args: [], run: function (E, b) { E.pop(b); } },
        hatch: {
            group: 'Boom', label: 'Hatch into marbles', args: [N('Marbles', 4, 1, 12)],
            run: function (E, b, a) { E.hatch(b, Math.round(a.n)); }
        },
        fade: {
            group: 'Boom', label: 'Fade away', args: [SECS(2)],
            run: function (E, b, a) { if (!b.fading) { b.fading = { t: Math.round(a.s * 60), T: Math.round(a.s * 60) }; E.live(b); } }
        },
        popup: {
            group: 'Boom', label: 'Popup text', args: [{ k: 'text', label: 'Text ({username})', t: 'text', d: '{username} went boom!' }],
            run: function (E, b, a) { E.cup.popup(E.I.fillIn(a.text, b.who && b.who.user, '')); }
        },
        sound: {
            group: 'Boom', label: 'Play a sound',
            args: [{ k: 'file', label: 'Sound', t: 'sound', d: '' }, { k: 'v', label: 'Volume (%)', t: 'number', d: 80, min: 0, max: 100 }],
            run: function (E, b, a) { if (a.file) { E.I.playFile(a.file, a.v); } else { E.I.clink(a.v, -1); } }
        },
        crack: {
            group: 'Boom', label: 'Crack the glass', hint: 'Damages the cup (its hit points, or toward breaking it); used up, it breaks', never: BREAK_ONLY,
            args: [{ k: 'p', label: 'Damage (% of the cup)', t: 'number', d: 10, min: 1, max: 100 }, { k: 'style', label: 'Then', t: 'select', d: 'random', o: SMASH_CHOICES }],
            run: function (E, b, a) { E.crack(b, a); }
        },
        repair: {
            group: 'Whole cup', label: 'Repair the cup', hint: 'Takes back damage: cracks close, hit points come back',
            args: [{ k: 'p', label: 'Repair (% of the cup)', t: 'number', d: 25, min: 1, max: 100 }],
            run: function (E, b, a) { E.sim.repair(a.p / 100); E.burst(b.x, b.y, 'sparks', 14); E.cup.wake(); }
        },
        smash: {
            group: 'Boom', label: 'Smash the cup', never: BREAK_ONLY, args: [{ k: 'style', label: 'With', t: 'select', d: 'random', o: SMASH_CHOICES }],
            run: function (E, b, a) { E.smash(a.style, b); }
        },

        /* The whole cup */
        shake: { group: 'Whole cup', never: NOT_ON_BOUNCE, label: 'Shake the cup', args: [X('Strength', 1, 0.2, 3)], run: function (E, b, a) { E.cup.act('shake', { amount: a.x, now: true }); } },
        quake: { group: 'Whole cup', never: NOT_ON_BOUNCE, label: 'Earthquake', args: [SECS(2)], run: function (E, b, a) { E.cup.act('quake', { amount: a.s, now: true }); } },
        launch: {
            group: 'Whole cup', never: NOT_ON_BOUNCE, label: 'Launch every marble', args: [{ k: 'p', label: 'Power (%)', t: 'number', d: 100, min: 10, max: 300 }],
            run: function (E, b, a) { E.cup.act('launch', { amount: a.p, now: true }); }
        },
        float: { group: 'Whole cup', never: NOT_ON_BOUNCE, label: 'Low gravity', args: [SECS(5)], run: function (E, b, a) { E.cup.act('float', { amount: a.s, now: true }); } },
        zerog: {
            group: 'Whole cup', never: NOT_ON_BOUNCE, label: 'Zero gravity', args: [SECS(4)],
            run: function (E, b, a) { E.gravity(0.02, a.s); E.sim.launch(0.15); }
        },
        flip: {
            group: 'Whole cup', never: NOT_ON_BOUNCE, label: 'Gravity flip', hint: 'The pile heaves and the top marbles (Knocked out) fall up and out', args: [SECS(3)],
            run: function (E, b, a) { E.gravity(-0.7, a.s); E.sim.launch(0.45); }
        },
        slowmo: { group: 'Whole cup', label: 'Slow motion', args: [SECS(3)], run: function (E, b, a) { E.cup.act('slowmo', { amount: a.s }); } },
        party: { group: 'Whole cup', label: 'Confetti party', args: [], run: function (E) { E.cup.party(); E.cup.wake(); } },

        /* When the cup breaks */
        survive: {
            group: 'When the cup breaks', label: 'Lands in the new cup too', at: BREAK_ONLY, args: [],
            run: function (E, b) { if (!b.again) { E.sim.add(E.copy(b, { again: 1, re: true })); } }
        },
        coins: {
            group: 'When the cup breaks', label: 'Leaves coins in the new cup', at: BREAK_ONLY, args: [N('Coins', 5, 1, 30)],
            run: function (E, b, a) {
                for (var i = 0; i < Math.round(a.n); i++) {
                    E.sim.add({ r: Math.max(5, b.r * 0.45), w: 1.5, art: [{ t: 'icon', n: 'coin_gold' }], tier: 1, tag: '', re: true, at: Date.now(), pour: true });
                }
            }
        }
    };
    var EFFECT_GROUPS = ['Body', 'Look', 'Drop style', 'Boom', 'Whole cup', 'When the cup breaks'];

    /* ----- Reading and writing the list ----- */

    function normArgs(specs, src) {
        var out = {};
        (specs || []).forEach(function (s) {
            var v = src ? src[s.k] : undefined;
            if (s.t === 'number') {
                v = num(v, s.d);
                if (s.min !== undefined) { v = Math.max(s.min, v); }
                if (s.max !== undefined) { v = Math.min(s.max, v); }
            } else if (s.t === 'select') {
                v = String(v === undefined || v === null ? s.d : v);
                if (!s.o.some(function (o) { return o[0] === v; })) { v = s.d; }
            } else if (s.t === 'color') {
                v = /^#[0-9a-f]{3,8}$/i.test(String(v || '')) ? String(v) : s.d;
            } else {
                v = v === undefined || v === null ? s.d : String(v).slice(0, 300);
            }
            out[s.k] = v;
        });
        return out;
    }

    function normCond(c) {
        var spec = c && CONDITIONS[c.if];
        return spec ? Object.assign({ if: c.if }, normArgs(spec.args, c)) : null;
    }

    function normThen(t) {
        var spec = t && EFFECTS[t.do];
        if (!spec) { return null; }
        var at = MOMENT_IDS[t.at] ? t.at : 'drop';
        if (spec.at && spec.at.indexOf(at) < 0) { at = spec.at[0]; }
        if (spec.never && spec.never.indexOf(at) >= 0) { at = 'land'; }  // a loop: a break that breaks the next cup, a bounce that bounces
        var out = Object.assign({ at: at, do: t.do }, normArgs(spec.args, t));
        if (at === 'after') { out.secs = clamp(num(t.secs, 5), 0.1, 600); }
        return out;
    }

    function normMod(m, i) {
        if (!m || typeof m !== 'object' || Array.isArray(m)) { return null; }
        return {
            name: String(m.name || 'Modifier ' + (i + 1)).slice(0, 60), on: m.on !== false, match: m.match === 'any' ? 'any' : 'all',
            stop: m.stop === true,
            when: (Array.isArray(m.when) ? m.when : []).slice(0, 12).map(normCond).filter(Boolean),
            then: (Array.isArray(m.then) ? m.then : []).slice(0, 16).map(normThen).filter(Boolean)
        };
    }

    /* The block's modifiers from its setting (JSON text), cleaned up. Anything unreadable is left out. */
    function parse(text) {
        var raw = text;
        if (typeof text === 'string' || text === undefined || text === null) {
            try { raw = JSON.parse(String(text || '').trim() || '[]'); } catch (e) { return []; }
        }
        if (!Array.isArray(raw)) { return []; }
        return raw.filter(function (m) { return m && typeof m === 'object' && !Array.isArray(m); }).slice(0, 50).map(normMod).map(ownName);
    }

    /* Rewards find a modifier by its name, in any case: a name that is taken gets a number ("Glow 2"). */
    function nameKey(name) {
        return String(name || '').replace(/\|/g, '/').split(',').map(function (p) { return p.trim().toLowerCase(); }).join(',');
    }

    function freeName(name, taken) {
        var keys = taken.map(nameKey), out = name;
        for (var n = 2; keys.indexOf(nameKey(out)) >= 0; n++) { out = name.slice(0, 59 - String(n).length).trim() + ' ' + n; }
        return out;
    }

    function ownName(mod, i, list) {
        var names = list.map(function (m) { return m.name; });
        if (names.slice(0, i).map(nameKey).indexOf(nameKey(mod.name)) >= 0) { mod.name = freeName(mod.name, names); }
        return mod;
    }

    function serialize(list) { return JSON.stringify(parse(list)); }

    /* A new condition or effect with its defaults. */
    function blank(kind, id) { return kind === 'if' ? normCond({ if: id }) : normThen({ do: id, at: (EFFECTS[id] && EFFECTS[id].at || ['drop'])[0] }); }

    function matches(mod, ev, c) {
        if (!mod.when.length) { return true; }
        var one = function (w) { try { return !!CONDITIONS[w.if].test(ev, c, w); } catch (e) { return false; } };
        return mod.match === 'any' ? mod.when.some(one) : mod.when.every(one);
    }

    /* An alert that meets the modifier's own alert conditions (cup conditions can't be faked). */
    function sampleEvent(mod) {
        var p = { username: 'TestViewer', platform: 'twitch' }, m = normMod(mod, 0) || { when: [], match: 'all' };
        var list = m.match === 'any' ? m.when.slice(0, 1) : m.when;
        list.forEach(function (w) { var s = CONDITIONS[w.if]; if (s.sample) { s.sample(w, p); } });
        if (!p.type) { sampleKind(p, 'bits'); }
        return p;
    }

    /* ----- Recipes: ready-made modifiers ----- */

    var RECIPES = [
        { name: 'Tier 2 rubber', when: [{ if: 'tier', tier: '2' }], then: [{ at: 'drop', do: 'bouncy', x: 2.2 }, { at: 'drop', do: 'glow', c: COLORS.silver }] },
        {
            name: 'Tier 3 royal smash', when: [{ if: 'tier', tier: '3' }, { if: 'fuller', n: 50 }],
            then: [{ at: 'drop', do: 'glow', c: COLORS.gold }, { at: 'drop', do: 'trail', style: 'sparkle' }, { at: 'land', do: 'burst', kind: 'fireworks', n: 40 },
                { at: 'land', do: 'smash', style: 'random' }]
        },
        {
            name: 'Gift bomb', when: [{ if: 'kind', kinds: 'gift' }, { if: 'months', n: 2 }],
            then: [{ at: 'land', do: 'explode', n: 0, size: 45, levels: '0' }, { at: 'land', do: 'burst', kind: 'sparks', n: 30 }]
        },
        {
            name: 'Meteor raid', when: [{ if: 'kind', kinds: 'raid' }, { if: 'amount', op: 'ge', n: 50 }],
            then: [{ at: 'drop', do: 'meteor' }, { at: 'land', do: 'shockwave', p: 160 }, { at: 'land', do: 'quake', s: 1.5 }, { at: 'land', do: 'burst', kind: 'sparks', n: 50 }]
        },
        {
            name: 'Bit balloons', when: [{ if: 'kind', kinds: 'bits' }, { if: 'amount', op: 'le', n: 99 }],
            then: [{ at: 'drop', do: 'gravity', x: -0.35 }, { at: 'drop', do: 'glow', c: COLORS.pink }, { at: 'after', secs: 20, do: 'pop' }]
        },
        {
            name: 'Hype train frenzy', when: [{ if: 'train', n: 1 }],
            then: [{ at: 'drop', do: 'trail', style: 'rainbow' }, { at: 'drop', do: 'size', x: 1.3 }, { at: 'land', do: 'burst', kind: 'confetti', n: 30 }]
        },
        {
            name: 'Golden 100th', when: [{ if: 'nth', n: 100 }],
            then: [{ at: 'drop', do: 'picture', pic: 'gold' }, { at: 'drop', do: 'glow', c: COLORS.gold }, { at: 'drop', do: 'size', x: 1.4 },
                { at: 'land', do: 'burst', kind: 'coins', n: 40 }, { at: 'land', do: 'popup', text: '{username} dropped the golden marble!' }]
        },
        {
            name: 'Black hole tip', when: [{ if: 'kind', kinds: 'tip' }, { if: 'amount', op: 'ge', n: 25 }],
            then: [{ at: 'drop', do: 'glow', c: COLORS.purple }, { at: 'rest', do: 'blackhole', n: 10 }]
        },
        {
            name: 'Combo chain', when: [{ if: 'combo', n: 5, s: 10 }],
            then: [{ at: 'drop', do: 'trail', style: 'fire' }, { at: 'bounce', do: 'mitosis', n: 2 }, { at: 'land', do: 'burst', kind: 'sparks', n: 20 }]
        },
        {
            name: 'Ice cold', when: [{ if: 'message', words: 'ice, cold, freeze' }],
            then: [{ at: 'drop', do: 'hue', x: 160 }, { at: 'drop', do: 'glow', c: '#bae6fd' }, { at: 'land', do: 'freeze', reach: 120, s: 8 }]
        },
        { name: 'Mystery marble', when: [{ if: 'chance', n: 10 }], then: [{ at: 'drop', do: 'mystery' }, { at: 'land', do: 'burst', kind: 'stars', n: 30 }, { at: 'land', do: 'jump', p: 80 }] },
        {
            name: 'Gravity flip', when: [{ if: 'kind', kinds: 'bits' }, { if: 'amount', op: 'ge', n: 1000 }],
            then: [{ at: 'drop', do: 'glow', c: COLORS.blue }, { at: 'land', do: 'flip', s: 4 }]
        },
        { name: 'Durability cup', when: [{ if: 'kind', kinds: 'sub, resub, gift' }], then: [{ at: 'land', do: 'crack', p: 10, style: 'lightning' }] },
        { name: 'Follower repairs', when: [{ if: 'kind', kinds: 'follow' }], then: [{ at: 'land', do: 'repair', p: 5 }, { at: 'drop', do: 'glow', c: '#4ade80' }] },
        { name: 'Portal follows', when: [{ if: 'kind', kinds: 'follow' }], then: [{ at: 'drop', do: 'portal' }, { at: 'drop', do: 'glow', c: '#c084fc' }] },
        { name: 'Prime ghosts', when: [{ if: 'tier', tier: 'prime' }], then: [{ at: 'drop', do: 'ghost', s: 6 }, { at: 'drop', do: 'hue', x: 200 }] },
        {
            name: 'Cannon cheers', when: [{ if: 'kind', kinds: 'bits' }, { if: 'amount', op: 'ge', n: 500 }],
            then: [{ at: 'drop', do: 'cannon', side: 'random' }, { at: 'land', do: 'shockwave', p: 80 }]
        },
        { name: 'Streak eggs', when: [{ if: 'kind', kinds: 'streak' }], then: [{ at: 'after', secs: 8, do: 'hatch', n: 4 }, { at: 'drop', do: 'heartbeat', s: 8 }] },
        {
            name: 'Big tipper magnet', when: [{ if: 'kind', kinds: 'tip' }, { if: 'amount', op: 'ge', n: 50 }],
            then: [{ at: 'land', do: 'magnet', mode: 'pull', p: 140, reach: 160, s: 8 }, { at: 'drop', do: 'rainbow' }, { at: 'drop', do: 'spin', x: 14 }]
        }
    ].map(normMod);

    /* ----- The engine: one per cup ----- */

    var BUDGET_PER_TICK = 40;      // effect runs
    var SPAWNS_PER_SECOND = 60;    // fragments, clones and hatchlings
    var MAX_PARTICLES = 600;

    function Engine(cup, I) {
        this.cup = cup;
        this.I = I;
        this.sim = cup.sim;
        this.list = parse(cup.cfg.hc_mods);
        this.T = 0;
        this.runs = 0;
        this.timers = [];
        this.recent = [];
        this.lastBy = {};
        this.byCount = 0;
        this.train = 0;
        this.trainUntil = 0;
        this.nth = 0;
        this.resumed = 0;
        this.made = [];
        this.lives = [];
        this.trash = [];
    }

    Engine.prototype.rng = function () { return this.sim.rng(); };

    /* Every alert, dropping marbles or not: hype trains. */
    Engine.prototype.note = function (ev) {
        if (ev.kind === 'train') {
            this.train = Math.max(ev.amount || 1, Date.now() < this.trainUntil ? this.train : 0);
            this.trainUntil = Date.now() + 5 * 60000;
        }
    };

    /* The marbles of an alert: every modifier whose conditions it meets goes on each of them, in
       order, so they stack; one marked Stop here keeps the ones after it off. only: index or
       indexes to use instead (a test or a reward that runs modifiers). */
    Engine.prototype.onDrop = function (ev, list, only) {
        if (!list.length) { return list; }
        var now = Date.now(), sim = this.sim, key = String(ev.user || '').toLowerCase(), self = this;
        var hits = [], i;
        if (only === undefined || only === null) {
            this.recent.push(now);
            if (this.recent.length > 200) { this.recent.shift(); }
            this.nth++;
            var prev = key ? this.lastBy[key] : undefined;
            if (key) {
                if (++this.byCount > 500) { this.lastBy = {}; this.byCount = 0; }
                this.lastBy[key] = now;
            }
            var c = {
                fill: sim.fill(), count: sim.marbles.length + sim.queue.length, nth: this.nth, recent: this.recent, now: now, prevBy: prev,
                train: now < this.trainUntil ? this.train : 0, rng: sim.rng
            };
            for (i = 0; i < this.list.length; i++) {
                if (this.list[i].on && matches(this.list[i], ev, c)) {
                    hits.push(i);
                    if (this.list[i].stop) { break; }
                }
            }
        } else {
            [].concat(only).forEach(function (n) { if (self.list[n] && hits.indexOf(n) < 0) { hits.push(n); } });
        }
        if (!hits.length) { return list; }
        var who = { user: ev.user, kind: ev.kind, amount: ev.amount, months: ev.months, qty: ev.qty, tier: ev.tier };
        return list.map(function (m) {
            m.extra = Object.assign({}, m.extra, { fx: hits.slice(), who: who });
            return m;
        });
    };

    /* What the simulation tells the cup. */
    Engine.prototype.event = function (type, b) {
        if (type === 'boom') {
            var self = this;
            this.sim.marbles.slice().forEach(function (m) { if (m.fx) { self.run(m, 'break'); } });
            return;
        }
        if (!b || !b.fx) { return; }
        if (type === 'spawn') {
            this.spawned(b);
        } else if (type === 'land') {
            this.landed(b);
            this.run(b, 'land');
        } else if (type === 'bounce') {
            if (b.bounceAt !== undefined && this.T - b.bounceAt < 6) { return; }
            b.bounceAt = this.T;
            if (b.rubber > 0 && --b.rubber === 0) { b.eMul = b.eKeep; b.e = undefined; }
            this.run(b, 'bounce');
        } else if (type === 'rest') {
            this.run(b, 'rest');
        }
    };

    Engine.prototype.spawned = function (b) {
        /* One that fell before a refresh (since) had its effects for falling in. */
        if (!b.again && b.since === undefined) { this.run(b, 'drop'); }
        if (b.since === undefined) { b.since = Date.now(); }
        this.countDown(b, 0);
    };

    /* A marble back in the cup after a refresh: its "some seconds later" effects go on counting. Overdue
       ones come one by one, or the limit per tick would swallow some. */
    Engine.prototype.resume = function (b) {
        if (b.fx && b.since) { this.countDown(b, 1500 + 60 * this.resumed++); }
    };

    /* The effects that run some seconds after the marble fell in, not sooner than wait from now. */
    Engine.prototype.countDown = function (b, wait) {
        var self = this, gone = Date.now() - b.since;
        if (!b.since) { return; }
        (b.fx || []).forEach(function (i) {
            var mod = self.list[i];
            (mod ? mod.then : []).forEach(function (t, n) {
                if (t.at !== 'after' || (b.did || []).indexOf(i + ':' + n) >= 0) { return; }
                self.later(Math.max(wait, t.secs * 1000 - gone), function () {
                    b.did = (b.did || []).concat([i + ':' + n]);
                    if (b.gone || self.sim.marbles.indexOf(b) < 0) { return; }
                    self.runOne(b, t);
                    self.cup.wake();
                });
            });
        });
    };

    Engine.prototype.landed = function (b) {
        if (b.look && b.look.mystery) {
            b.look.mystery = 0;
            this.burst(b.x, b.y, 'stars', 18);
        }
        if (b.chute) { b.chute = 0; b.g = b.gKeep; }
        if (b.meteor) {
            b.meteor = 0;
            this.shockwave(b.x, b.y + b.r * 0.6, 1.2, b);
            this.burst(b.x, b.y + b.r, 'smoke', 16);
            this.cup.act('shake', { amount: 0.8, now: true });
        }
    };

    Engine.prototype.run = function (b, moment) {
        var list = this.list, self = this;
        (b.fx || []).forEach(function (i) {
            var mod = list[i];
            if (!mod) { return; }
            mod.then.forEach(function (t) { if (t.at === moment && !b.gone) { self.runOne(b, t); } });
        });
    };

    Engine.prototype.runOne = function (b, t) {
        if (this.runs >= BUDGET_PER_TICK) { return; }
        this.runs++;
        try { EFFECTS[t.do].run(this, b, t); } catch (e) { /* one broken effect never stops the cup */ }
        this.sim.wake();
    };

    Engine.prototype.later = function (ms, fn) {
        var self = this, id = setTimeout(function () {
            self.timers = self.timers.filter(function (x) { return x !== id; });
            if (!self.dead) { fn(); }
        }, ms);
        this.timers.push(id);
    };

    Engine.prototype.destroy = function () {
        this.dead = true;
        this.timers.forEach(clearTimeout);
        this.timers = [];
    };

    /* ----- Helpers for effects ----- */

    Engine.prototype.look = function (b) { return b.look || (b.look = {}); };

    /* A marble with something going on every tick. */
    Engine.prototype.live = function (b) { if (!b.live) { b.live = true; this.lives.push(b); } };

    Engine.prototype.resize = function (b, r) {
        r = clamp(r, 3, this.sim.maxRadius());
        if (b.touch && r > b.r) { b.grow = r; } else { b.r = r; }
    };

    /* Start a marble so it flies from (x0, y0) to (x1, y1) in T seconds: a first guess, corrected by
       flying it the way the simulation will (its steps lose a little speed every time). */
    Engine.prototype.aim = function (b, x0, y0, x1, y1, T) {
        var g = this.I.GRAVITY * this.sim.o.gravity * this.sim.gScale * (b.g === undefined ? 1 : Math.max(0, b.g));
        var vx = (x1 - x0) / T, vy = (y1 - y0 - 0.5 * g * T * T) / T, steps = Math.round(T * 60);
        for (var round = 0; round < 4; round++) {
            var x = x0, y = y0, ux = vx, uy = vy;
            for (var i = 0; i < steps; i++) {
                var v2 = ux * ux + uy * uy, subs = v2 < 40000 ? 2 : (v2 < 490000 ? 3 : 4), dt = 1 / 60 / subs;
                for (var j = 0; j < subs; j++) {
                    uy += g * dt;
                    x += ux * dt;
                    y += uy * dt;
                    ux *= 0.998;
                    uy *= 0.998;
                }
            }
            vx += (x1 - x) / T;
            vy += (y1 - y) / T;
        }
        b.x = x0;
        b.y = y0;
        b.vx = vx;
        b.vy = vy;
    };

    /* Where a launch goes: its highest point, and where it is as it falls past the rim. */
    Engine.prototype.flight = function (b, steps) {
        var g = this.I.GRAVITY * this.sim.o.gravity * this.sim.gScale * (b.g === undefined ? 1 : Math.max(0, b.g));
        var x = b.x, y = b.y, ux = b.vx, uy = b.vy, top = y, atRim = null, rim = this.sim.rim;
        for (var i = 0; i < steps; i++) {
            var v2 = ux * ux + uy * uy, subs = v2 < 40000 ? 2 : (v2 < 490000 ? 3 : 4), dt = 1 / 60 / subs;
            for (var j = 0; j < subs; j++) {
                uy += g * dt; x += ux * dt; y += uy * dt; ux *= 0.998; uy *= 0.998;
                if (y < top) { top = y; }
                if (atRim === null && uy > 0 && y >= rim - b.r) { atRim = x; }
            }
        }
        return { top: top, atRim: atRim };
    };

    /* An arc into the cup: the longest flight that stays under the template's top (a solid top would
       bounce it back) and clears the rim on the way down. */
    Engine.prototype.lob = function (b, x0, y0, x1) {
        var S = this.sim, y1 = S.rim + (S.floor - S.rim) * 0.35, ceiling = S.arena.t + b.r + 8, room = S.neck - b.r - 4;
        var times = [1.3, 1.15, 1, 0.85, 0.72, 0.6, 0.5], best = null;
        for (var i = 0; i < times.length; i++) {
            this.aim(b, x0, y0, x1, y1, times[i]);
            var f = this.flight(b, Math.round(times[i] * 60));
            var ok = f.top >= ceiling && f.atRim !== null && Math.abs(f.atRim) <= room;
            if (ok) { return; }
            if (!best && f.top >= ceiling) { best = times[i]; }
        }
        this.aim(b, x0, y0, x1, y1, best || 0.6);
    };

    /* A marble's own gravity, without what a black hole or a parachute does to it for now. */
    function ownGravity(b) { return b.hole || b.sucked ? b.gHeld : b.chute ? b.gKeep : b.g; }

    Engine.prototype.copy = function (b, more) {
        return Object.assign({
            r: b.grow || b.r, w: b.w, art: b.art, tier: b.tier, tag: b.tag, id: b.id, at: b.at || Date.now(), fx: b.fx, who: b.who,
            look: b.look ? Object.assign({}, b.look, { mystery: 0 }) : undefined, eMul: b.eMul, g: ownGravity(b)
        }, more || {});
    };

    Engine.prototype.near = function (b, reach, self) {
        return this.sim.marbles.filter(function (m) {
            if (m === b) { return self; }
            var dx = m.x - b.x, dy = m.y - b.y;
            return dx * dx + dy * dy <= (reach + m.r) * (reach + m.r);
        });
    };

    Engine.prototype.canSpawn = function () {
        var T = this.T;
        this.made = this.made.filter(function (t) { return T - t < 60; });
        if (this.made.length >= SPAWNS_PER_SECOND || this.sim.marbles.length >= this.sim.o.maxMarbles) { return false; }
        this.made.push(T);
        return true;
    };

    /* A new marble starts small and grows to its size, so it eases its neighbors aside instead of
       being shoved out of them (and out of the cup) in one step. */
    Engine.prototype.spawn = function (d, x, y, vx, vy) {
        if (!this.canSpawn()) { return null; }
        var full = clamp(d.r, 3, this.sim.maxRadius());
        if (vy < 0) { vy = -this.sim.upTo({ y: y, r: full }, -vy); }
        d.r = Math.max(3, full * 0.35);
        d.grow = full > d.r ? full : 0;
        return this.sim.spawnAt(d, x, y, vx, vy);
    };

    /* Gone at the end of this tick (the simulation may be looping over its marbles right now). */
    Engine.prototype.remove = function (b) {
        if (b.gone) { return; }
        b.gone = true;
        b.ghost = 1e9;
        this.trash.push(b);
        this.sim.wake();
    };

    Engine.prototype.empty = function () {
        if (!this.trash.length) { return; }
        var gone = this.trash;
        this.trash = [];
        this.sim.marbles = this.sim.marbles.filter(function (b) { return gone.indexOf(b) < 0; });
    };

    Engine.prototype.gravity = function (scale, secs) {
        var S = this.sim;
        S.setGravity(scale);
        S.gTimer = Math.max(S.gTimer, Math.round(clamp(secs, 0.2, 60) * 60));
        S.lidFor(S.gTimer);
        S.wake();
    };

    Engine.prototype.smash = function (style, b) {
        var user = b && b.who ? b.who.user : '';
        if (style === 'coin') { this.cup.breakNow(); } else { this.cup.act('smash', { style: style, user: user }); }
    };

    Engine.prototype.explode = function (b, a) {
        var depth = b.depth || 0, levels = num(a.levels, 0), who = b.who || {};
        var n = a.n > 0 ? a.n : (who.months > 1 ? who.months : (who.qty > 1 ? who.qty : 6));
        n = clamp(Math.round(n), 2, 24);
        var k = clamp(a.size, 10, 90) / 100, r = Math.max(4, b.r * k), self = this;
        var x = b.x, y = b.y;
        this.remove(b);
        if (b.incup) { this.sim.lidFor(45); }
        this.burst(x, y, 'sparks', 16);
        this.shockwave(x, y, 0.6, null);
        for (var i = 0; i < n; i++) {
            var ang = Math.PI * 2 * i / n + this.rng() * 0.5, sp = 380 + this.rng() * 380;
            var piece = self.copy(b, { r: r, w: Math.max(0.05, b.w * k * k), depth: depth + 1, fx: depth + 1 <= levels ? b.fx : undefined, clone: 1, again: 1 });
            if (piece.look) { piece.look = { glow: piece.look.glow, hue: piece.look.hue, rainbow: piece.look.rainbow }; }
            var m = this.spawn(piece, x + Math.cos(ang) * b.r * 0.5, y + Math.sin(ang) * b.r * 0.5, Math.cos(ang) * sp, Math.sin(ang) * sp - 150);
            if (m && (m.look || m.fx)) { this.live(m); }
        }
    };

    Engine.prototype.split = function (b, most) {
        if ((b.gen || 0) >= most || b.gone) { return; }
        var r = Math.max(4, (b.grow || b.r) / Math.SQRT2);
        b.gen = (b.gen || 0) + 1;
        b.r = r;
        b.grow = 0;
        b.w = Math.max(0.05, b.w / 2);
        b.e = undefined;
        var twin = this.spawn(this.copy(b, { r: r, gen: b.gen, clone: 1, again: 1 }), b.x + r * 0.6, b.y, -b.vx + 160, b.vy - 120);
        b.x -= r * 0.6;
        if (twin) { twin.hit = true; twin.touch = true; this.burst(b.x, b.y, 'sparks', 8); }
    };

    Engine.prototype.hatch = function (b, n) {
        var x = b.x, y = b.y;
        this.remove(b);
        this.burst(x, y, 'stars', 14);
        this.sim.lidFor(60);
        for (var i = 0; i < n; i++) {
            var ang = Math.PI * 2 * i / n;
            this.spawn(this.copy(b, { r: Math.max(4, b.r * 0.5), w: Math.max(0.05, b.w / n), fx: undefined, look: undefined, clone: 1, again: 1 }),
                x + Math.cos(ang) * b.r * 0.45, y + Math.sin(ang) * b.r * 0.45, Math.cos(ang) * 160, -150 - this.rng() * 200);
        }
    };

    Engine.prototype.pop = function (b) {
        if (b.gone) { return; }
        this.remove(b);
        this.burst(b.x, b.y, 'sparks', 22, b.look && b.look.glow);
        this.ring(b.x, b.y, b.look && b.look.glow || '#ffffff', b.r * 2.4);
        this.I.clink(60, -1);
    };

    Engine.prototype.shockwave = function (x, y, power, except) {
        var reach = 170 * power, B = this.sim.marbles;
        for (var i = 0; i < B.length; i++) {
            var m = B[i];
            if (m === except) { continue; }
            var dx = m.x - x, dy = m.y - y, d = Math.sqrt(dx * dx + dy * dy);
            if (d > reach + m.r || d < 1e-6) { continue; }
            var push = 950 * power * (1 - Math.max(0, d - m.r) / reach) / Math.sqrt(Math.max(0.3, m.w));
            m.vx += dx / d * push;
            m.vy += (dy / d - 0.5) * push;
        }
        this.sim.lidFor(60);
        this.sim.wobble = Math.max(this.sim.wobble, 12);
        this.ring(x, y, '#fde68a', reach);
        this.sim.wake();
    };

    /* Damage toward the cup's own durability (its cracks stay until it breaks); used up, it breaks. */
    Engine.prototype.crack = function (b, a) {
        var S = this.sim;
        if (!S.o.breakOn || S.state !== 'ok') { return; }
        if (S.hurt(clamp(num(a.p, 10), 1, 100) / 100, b && b.y > S.rim ? b : null, 1)) { this.smash(a.style, b); }
        this.cup.wake();
    };

    /* ----- Particles: kept in the cup's own list, moved and drawn here ----- */

    var PALETTE = ['#f472b6', '#facc15', '#4ade80', '#60a5fa', '#c084fc', '#fb923c'];

    Engine.prototype.add = function (p) {
        var list = this.cup.sparks;
        if (list.length >= MAX_PARTICLES) { return; }
        list.push(p);
        this.cup.wake();
    };

    Engine.prototype.ring = function (x, y, color, reach) {
        this.add({ k: 'ring', x: x, y: y, vx: 0, vy: 0, r: 6, vr: Math.max(2, reach / 18), life: 18, max: 18, c: color, g: 0 });
    };

    Engine.prototype.burst = function (x, y, kind, n, color) {
        n = Math.round(clamp(num(n, 20), 1, 150));
        var rng = this.rng.bind(this), i, a, sp;
        for (i = 0; i < n; i++) {
            a = rng() * Math.PI * 2;
            sp = 150 + rng() * 550;
            var p = { x: x, y: y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp - 250, a: rng() * 6, life: 40 + rng() * 40, max: 80 };
            if (kind === 'confetti') {
                p.c = PALETTE[i % PALETTE.length];          // the cup's own confetti
                p.vy -= 250;
            } else if (kind === 'sparks') {
                p.k = 'dot'; p.r = 1.6 + rng() * 2.2; p.c = color || (rng() < 0.5 ? '#fff7c2' : '#fbbf24'); p.g = 0.5; p.glow = 1; p.life = 22 + rng() * 22;
            } else if (kind === 'fireworks') {
                if (i >= Math.max(2, Math.round(n / 12))) { break; }
                p.k = 'rocket'; p.r = 2.5; p.c = PALETTE[Math.floor(rng() * PALETTE.length)]; p.vx = (rng() - 0.5) * 360; p.vy = -900 - rng() * 400;
                p.g = 1; p.life = 34 + rng() * 14; p.glow = 1;
            } else if (kind === 'hearts') {
                p.k = 'heart'; p.r = 6 + rng() * 5; p.c = rng() < 0.5 ? '#f472b6' : '#fb7185'; p.g = -0.25; p.vy = -200 - rng() * 300; p.life = 60 + rng() * 30;
            } else if (kind === 'coins') {
                p.k = 'coin'; p.r = 6 + rng() * 3; p.c = '#facc15'; p.g = 1; p.vy -= 400; p.va = 0.25 + rng() * 0.2; p.life = 60 + rng() * 30;
            } else if (kind === 'stars') {
                p.k = 'star'; p.r = 4 + rng() * 5; p.c = rng() < 0.5 ? '#fde68a' : '#ffffff'; p.g = 0.3; p.glow = 1; p.life = 35 + rng() * 25;
            } else if (kind === 'snow') {
                p.k = 'star'; p.r = 3 + rng() * 3; p.c = rng() < 0.5 ? '#e0f2fe' : '#7dd3fc'; p.g = 0.15; p.drag = 0.94; p.life = 50 + rng() * 30;
            } else if (kind === 'smoke') {
                p.k = 'smoke'; p.r = 8 + rng() * 8; p.vr = 0.7; p.c = 'rgba(180,180,190,'; p.g = -0.1; p.drag = 0.9; p.vx *= 0.5; p.vy = -80 - rng() * 120; p.life = 40 + rng() * 20;
            } else {
                continue;
            }
            p.max = p.life;
            this.add(p);
        }
    };

    /* One tick of a particle of ours. False when it is gone. */
    Engine.prototype.stepParticle = function (p, list) {
        var drag = p.drag || 1;
        p.vy += 1000 / 60 * (p.g === undefined ? 1 : p.g);
        p.vx *= drag;
        p.vy *= drag;
        p.x += p.vx / 60;
        p.y += p.vy / 60;
        p.a += p.va || 0.12;
        if (p.vr) { p.r += p.vr; }
        if (p.k === 'rocket' && p.life % 2 === 0 && list.length < MAX_PARTICLES) {
            list.push({ k: 'dot', x: p.x, y: p.y, vx: 0, vy: 0, r: 1.4, c: '#ffe8b0', g: 0.2, life: 10, max: 10, a: 0, glow: 1 });
        }
        if (--p.life > 0) { return true; }
        if (p.k === 'rocket') {
            for (var i = 0; i < 36 && list.length < MAX_PARTICLES; i++) {
                var a = Math.PI * 2 * i / 36, sp = 260 + this.rng() * 260;
                list.push({ k: 'dot', x: p.x, y: p.y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, r: 2.2, c: p.c, g: 0.35, drag: 0.96, life: 40, max: 40, a: 0, glow: 1 });
            }
            this.I.clink(40, -0.6);
        }
        return false;
    };

    function star(c, r, points) {
        c.beginPath();
        for (var i = 0; i < points * 2; i++) {
            var rr = i % 2 ? r * 0.45 : r, a = Math.PI * i / points - Math.PI / 2;
            if (i) { c.lineTo(Math.cos(a) * rr, Math.sin(a) * rr); } else { c.moveTo(Math.cos(a) * rr, Math.sin(a) * rr); }
        }
        c.closePath();
    }

    function heart(c, r) {
        c.beginPath();
        c.moveTo(0, r * 0.9);
        c.bezierCurveTo(-r * 1.6, -r * 0.2, -r * 0.6, -r * 1.3, 0, -r * 0.45);
        c.bezierCurveTo(r * 0.6, -r * 1.3, r * 1.6, -r * 0.2, 0, r * 0.9);
        c.closePath();
    }

    Engine.prototype.drawParticle = function (f, s, V) {
        var k = V.k, al = Math.min(1, s.life / Math.min(20, s.max || 20));
        f.setTransform(k, 0, 0, k, V.ox + s.x * k, V.oy + s.y * k);
        f.globalAlpha = al;
        if (s.glow) { f.globalCompositeOperation = 'lighter'; }
        f.fillStyle = s.c;
        if (s.k === 'dot' || s.k === 'rocket') {
            f.beginPath();
            f.arc(0, 0, s.r, 0, 7);
            f.fill();
        } else if (s.k === 'ring') {
            f.globalAlpha = s.life / s.max;
            f.strokeStyle = s.c;
            f.lineWidth = 3;
            f.beginPath();
            f.arc(0, 0, s.r, 0, 7);
            f.stroke();
        } else if (s.k === 'smoke') {
            f.globalAlpha = 1;
            f.fillStyle = s.c + (0.3 * s.life / s.max).toFixed(3) + ')';
            f.beginPath();
            f.arc(0, 0, s.r, 0, 7);
            f.fill();
        } else if (s.k === 'coin') {
            f.transform(Math.abs(Math.cos(s.a)) + 0.08, 0, 0, 1, 0, 0);
            f.beginPath();
            f.arc(0, 0, s.r, 0, 7);
            f.fill();
            f.strokeStyle = '#b45309';
            f.lineWidth = 1.5;
            f.stroke();
        } else if (s.k === 'star') {
            f.rotate(s.a);
            star(f, s.r, 5);
            f.fill();
        } else if (s.k === 'heart') {
            heart(f, s.r);
            f.fill();
        }
        f.globalCompositeOperation = 'source-over';
        f.globalAlpha = 1;
        V.reach(s.x, s.y, (s.r || 4) + 3);
    };

    /* ----- Every tick: what goes on in modified marbles ----- */

    Engine.prototype.tick = function () {
        this.T++;
        this.runs = 0;
        this.empty();
        var busy = false, S = this.sim, self = this, T = this.T;
        this.lives = this.lives.filter(function (b) { return !b.gone && b.live; });
        this.lives.forEach(function (b) {
            if (S.marbles.indexOf(b) < 0 && S.queue.indexOf(b) < 0) { b.live = false; return; }
            var on = false;
            if (b.look && b.look.trail && S.marbles.indexOf(b) >= 0) {
                var pts = b.trailPts || (b.trailPts = []);
                pts.push(b.x, b.y);
                if (pts.length > 28) { pts.splice(0, 2); }
                on = true;
            }
            if (b.ghost > 0) {
                b.ghost--;
                if (!b.ghost && self.overlaps(b)) { b.ghost = 1; }
                on = true;
            }
            if (b.spin) { b.a += b.spin; on = true; }
            if (b.magnet && b.magnet.t > 0) { self.pull(b); b.magnet.t--; busy = true; on = true; }
            if (b.beat && b.beat.t > 0) {
                b.beat.t--;
                b.r = b.beat.t ? b.beat.r0 * (1 + 0.13 * Math.pow(Math.max(0, Math.sin(T * 0.21)), 6)) : b.beat.r0;
                busy = on = true;
            }
            if (b.frozen > 0) { b.frozen--; b.vx *= 0.75; b.vy *= 0.75; busy = on = true; }
            if (b.chute && !b.hit) { b.vx = b.vx * 0.9 + Math.sin(T * 0.06 + b.born) * 9; busy = on = true; }
            if (b.meteor) { busy = on = true; }
            if (b.hole) { self.swallow(b); busy = on = true; }
            if (b.sucked && b.sucked.gone) { self.letGo(b); busy = on = true; }
            if (b.inflate) {
                var f = b.inflate;
                f.k++;
                b.r = f.r0 + (f.to - f.r0) * Math.min(1, f.k / Math.max(1, f.t));
                if (f.k >= f.t) { self.pop(b); }
                busy = on = true;
            }
            if (b.fading) {
                if (--b.fading.t <= 0) { self.remove(b); }
                busy = on = true;
            }
            if (b.look && b.look.rainbow) { on = true; }
            if (!on) { b.live = false; }
        });
        this.empty();
        if (busy) { S.wake(); }
        return busy;
    };

    Engine.prototype.overlaps = function (b) {
        return this.sim.marbles.some(function (m) {
            if (m === b || m.ghost) { return false; }
            var dx = m.x - b.x, dy = m.y - b.y, r = m.r + b.r - 1;
            return dx * dx + dy * dy < r * r;
        });
    };

    Engine.prototype.pull = function (b) {
        var mg = b.magnet, B = this.sim.marbles;
        for (var i = 0; i < B.length; i++) {
            var m = B[i];
            if (m === b) { continue; }
            var dx = b.x - m.x, dy = b.y - m.y, d = Math.sqrt(dx * dx + dy * dy);
            if (d > mg.reach + m.r || d < b.r + m.r) { continue; }
            var f = mg.sign * mg.p * 70 * (1 - d / (mg.reach + m.r)) / Math.sqrt(Math.max(0.3, m.w));
            m.vx += dx / d * f;
            m.vy += dy / d * f;
        }
        this.sim.lidFor(10);
    };

    /* Out of a black hole again, also when the hole itself was taken away (a full cup that empties,
       a smash): a marble still held would hang in the air and hold up every drop after it. */
    Engine.prototype.letGo = function (b) {
        b.sucked = null;
        b.ghost = 1;
        b.g = b.gHeld;
    };

    /* A black hole pulls its nearest marbles in, shrinking them away, then pops. */
    Engine.prototype.swallow = function (b) {
        var h = b.hole, self = this;
        h.t++;
        b.vx *= 0.85;
        b.vy *= 0.85;
        if (!h.prey) {
            h.prey = this.sim.marbles.filter(function (m) { return m !== b && !m.hole && !m.sucked; }).sort(function (p, q) {
                return Math.hypot(p.x - b.x, p.y - b.y) - Math.hypot(q.x - b.x, q.y - b.y);
            }).slice(0, h.n);
            h.prey.forEach(function (m) { m.sucked = b; m.ghost = 9999; m.gHeld = m.g; m.g = 0; self.live(m); });
        }
        h.prey.forEach(function (m) {
            if (m.gone) { return; }
            var dx = b.x - m.x, dy = b.y - m.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
            var step = Math.min(d, 2 + h.t * 0.25);
            m.x += dx / d * step - dy / d * step * 0.6;
            m.y += dy / d * step + dx / d * step * 0.6;
            m.px = m.x;
            m.py = m.y;
            m.vx = m.vy = 0;
            m.r *= 0.975;
            if (d < b.r * 0.5 || m.r < 3.5) {
                self.remove(m);
                h.eaten++;
                b.r = Math.min(self.sim.maxRadius(), b.r * 1.02);
            }
        });
        if (h.eaten >= h.prey.length || h.t > 300) {
            h.prey.forEach(function (m) { if (!m.gone) { self.letGo(m); } });
            b.hole = null;
            this.burst(b.x, b.y, 'sparks', 40, '#c084fc');
            this.ring(b.x, b.y, '#a855f7', 140);
            this.shockwave(b.x, b.y, 0.7, b);
            this.remove(b);
        }
    };

    /* ----- Drawing ----- */

    function rgbaOf(hex, a) {
        var h = String(hex || '#ffffff').replace('#', '');
        if (h.length === 3) { h = h.split('').map(function (x) { return x + x; }).join(''); }
        var n = parseInt(h.slice(0, 6), 16) || 0;
        return 'rgba(' + (n >> 16 & 255) + ',' + (n >> 8 & 255) + ',' + (n & 255) + ',' + a + ')';
    }

    function at(V, x, y) { return [V.ox + (x * V.sx + V.dx) * V.k, V.oy + (V.fy + (y - V.fy) * V.sy + V.dy) * V.k]; }

    /* Under the marbles: trails, glows and black holes. */
    Engine.prototype.drawUnder = function (c, V) {
        var T = this.T, B = this.sim.marbles;
        c.setTransform(1, 0, 0, 1, 0, 0);
        for (var i = 0; i < B.length; i++) {
            var b = B[i], l = b.look;
            if (!l && !b.hole) { continue; }
            var p = at(V, b.x, b.y), R = b.r * V.k;
            if (l && l.trail && b.trailPts && b.trailPts.length > 2) { this.drawTrail(c, b, l, V); }
            if (l && (l.glow || l.rainbow) && !(l.mystery && !b.hit)) {
                var color = l.rainbow ? 'hsla(' + ((T * 5 + b.born * 40) % 360) + ',100%,62%,' : null;
                var g = c.createRadialGradient(p[0], p[1], R * 0.6, p[0], p[1], R * 1.9);
                g.addColorStop(0, color ? color + '0.75)' : rgbaOf(l.glow, 0.75));
                g.addColorStop(1, color ? color + '0)' : rgbaOf(l.glow, 0));
                c.fillStyle = g;
                c.fillRect(p[0] - R * 2, p[1] - R * 2, R * 4, R * 4);
                V.reach(b.x, b.y, b.r * 2.1);
            }
            if (b.hole) {
                var hg = c.createRadialGradient(p[0], p[1], R * 0.3, p[0], p[1], R * 2.6);
                hg.addColorStop(0, 'rgba(0,0,0,0.95)');
                hg.addColorStop(0.5, 'rgba(76,29,149,0.55)');
                hg.addColorStop(1, 'rgba(76,29,149,0)');
                c.fillStyle = hg;
                c.fillRect(p[0] - R * 2.7, p[1] - R * 2.7, R * 5.4, R * 5.4);
                c.strokeStyle = 'rgba(196,181,253,0.7)';
                c.lineWidth = 2;
                for (var j = 0; j < 3; j++) {
                    c.beginPath();
                    c.arc(p[0], p[1], R * (1.3 + j * 0.45), T * 0.12 + j * 2, T * 0.12 + j * 2 + 1.6);
                    c.stroke();
                }
                V.reach(b.x, b.y, b.r * 2.8);
            }
        }
    };

    Engine.prototype.drawTrail = function (c, b, l, V) {
        var pts = b.trailPts, n = pts.length / 2, T = this.T;
        c.globalCompositeOperation = l.trail === 'smoke' ? 'source-over' : 'lighter';
        for (var j = 0; j < n - 1; j++) {
            var u = (j + 1) / n, p = at(V, pts[j * 2], pts[j * 2 + 1]), r = b.r * V.k * (0.25 + 0.6 * u);
            if (l.trail === 'rainbow') { c.fillStyle = 'hsla(' + ((T * 6 + j * 24) % 360) + ',100%,60%,' + (0.55 * u).toFixed(3) + ')'; } else if (l.trail === 'fire') {
                c.fillStyle = 'rgba(255,' + Math.round(90 + 140 * u) + ',' + Math.round(30 * u) + ',' + (0.6 * u).toFixed(3) + ')';
            } else if (l.trail === 'smoke') { c.fillStyle = 'rgba(160,160,170,' + (0.28 * u).toFixed(3) + ')'; r *= 1.5 - u * 0.5; } else if (l.trail === 'sparkle') {
                c.fillStyle = 'rgba(255,250,220,' + (0.85 * u).toFixed(3) + ')';
                r = (1 + ((j * 7 + T) % 3)) * V.k;
                p[0] += Math.sin(j * 12.9 + T * 0.3) * b.r * 0.6 * V.k;
                p[1] += Math.cos(j * 7.3 + T * 0.3) * b.r * 0.6 * V.k;
            } else { c.fillStyle = rgbaOf(l.tc, (0.5 * u).toFixed(3)); }
            c.beginPath();
            c.arc(p[0], p[1], Math.max(0.5, r), 0, 7);
            c.fill();
            V.reach(pts[j * 2], pts[j * 2 + 1], b.r * 1.6);
        }
        c.globalCompositeOperation = 'source-over';
    };

    /* A marble drawn its own way: a "?", see-through (ghost, fading) or recolored. False: draw it as usual. */
    Engine.prototype.drawMarble = function (c, b, sp, mx, my, k, half) {
        var l = b.look || {}, alpha = 1;
        if (l.mystery && !b.hit) {
            c.setTransform(k, 0, 0, k, mx, my);
            var g = c.createRadialGradient(-b.r * 0.3, -b.r * 0.3, b.r * 0.1, 0, 0, b.r);
            g.addColorStop(0, '#c4b5fd');
            g.addColorStop(1, '#4c1d95');
            c.fillStyle = g;
            c.beginPath();
            c.arc(0, 0, b.r, 0, 7);
            c.fill();
            c.fillStyle = '#ffffff';
            c.font = 'bold ' + Math.round(b.r * 1.3) + 'px sans-serif';
            c.textAlign = 'center';
            c.textBaseline = 'middle';
            c.fillText('?', 0, b.r * 0.06);
            return true;
        }
        if (b.ghost > 0 && !b.sucked) { alpha = 0.45; }
        if (b.fading) { alpha = Math.max(0, b.fading.t / b.fading.T); }
        var hue = l.rainbow ? (this.T * 5 + b.born * 40) % 360 : (l.hue || 0);
        if (alpha === 1 && !hue) { return false; }
        var cos = Math.cos(b.a) * k, sin = Math.sin(b.a) * k;
        c.globalAlpha = alpha;
        if (hue) { c.filter = 'hue-rotate(' + Math.round(hue) + 'deg) saturate(1.3)'; }
        c.setTransform(cos, sin, -sin, cos, mx, my);
        c.drawImage(sp.img, -half, -half, half * 2, half * 2);
        if (hue) { c.filter = 'none'; }
        c.globalAlpha = 1;
        return true;
    };

    /* Over the marbles: frost and parachutes. */
    Engine.prototype.drawOver = function (f, V) {
        var B = this.sim.marbles;
        for (var i = 0; i < B.length; i++) {
            var b = B[i];
            if (!b.frozen && !(b.chute && !b.hit)) { continue; }
            var p = at(V, b.x, b.y), R = b.r * V.k;
            f.setTransform(1, 0, 0, 1, 0, 0);
            if (b.frozen) {
                f.fillStyle = 'rgba(186,230,253,' + (0.45 * Math.min(1, b.frozen / 30)).toFixed(3) + ')';
                f.strokeStyle = 'rgba(255,255,255,0.85)';
                f.lineWidth = 1.5;
                f.beginPath();
                f.arc(p[0], p[1], R * 1.05, 0, 7);
                f.fill();
                f.stroke();
            }
            if (b.chute && !b.hit) {
                var top = p[1] - R * 3.2, w = R * 2.6;
                f.fillStyle = 'rgba(248,113,113,0.92)';
                f.beginPath();
                f.ellipse(p[0], top, w, R * 1.4, 0, Math.PI, 0);
                f.fill();
                f.strokeStyle = 'rgba(255,255,255,0.8)';
                f.lineWidth = 1;
                f.beginPath();
                f.moveTo(p[0] - w, top); f.lineTo(p[0] - R * 0.7, p[1] - R * 0.7);
                f.moveTo(p[0] + w, top); f.lineTo(p[0] + R * 0.7, p[1] - R * 0.7);
                f.moveTo(p[0], top); f.lineTo(p[0], p[1] - R);
                f.stroke();
                V.reach(b.x, b.y - b.r * 3, b.r * 3.2);
            }
        }
    };

    /* ----- Saving: what a marble keeps after a refresh ----- */

    Engine.prototype.keep = function (b, placed) {
        if (!b.fx && !b.look && b.eMul === undefined && b.g === undefined) { return null; }
        var l = b.look ? { glow: b.look.glow, trail: b.look.trail, tc: b.look.tc, hue: b.look.hue, rainbow: b.look.rainbow } : undefined;
        return { f: b.fx, l: l, e: b.rubber ? b.eKeep : b.eMul, g: ownGravity(b), u: b.who ? b.who.user : undefined,
            t: placed ? b.since || 0 : b.since, d: b.did };
    };

    Engine.prototype.unkeep = function (b, o, placed) {
        var list = this.list;
        /* When it fell in. A cup saved before this was kept only knows when it was dropped (at). */
        if (typeof o.t === 'number') { b.since = o.t; } else if (placed) { b.since = b.at; }
        if (Array.isArray(o.d)) { b.did = o.d.map(String); }
        if (Array.isArray(o.f)) {
            b.fx = o.f.filter(function (i) { return typeof i === 'number' && !!list[i]; });
            if (!b.fx.length) { b.fx = undefined; }
        }
        if (o.l && typeof o.l === 'object') { b.look = o.l; if (o.l.trail || o.l.rainbow) { this.live(b); } }
        if (typeof o.e === 'number') { b.eMul = o.e; }
        if (typeof o.g === 'number') { b.g = o.g; }
        if (o.u) { b.who = { user: String(o.u) }; }
    };

    function attach(cup, inner) { return new Engine(cup, inner); }

    root.SporeHypeCupMods = {
        CONDITIONS: CONDITIONS, MOMENTS: MOMENTS, EFFECTS: EFFECTS, EFFECT_GROUPS: EFFECT_GROUPS, RECIPES: RECIPES, KIND_NAMES: KIND_NAMES,
        parse: parse, serialize: serialize, freeName: freeName, blank: blank, matches: matches, sampleEvent: sampleEvent, attach: attach, Engine: Engine
    };
}(typeof window !== 'undefined' ? window : this));
