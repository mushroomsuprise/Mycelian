// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The overlays of the packs that come with Mycelian, made with the real Spore Studio editor (the one the
// tests boot), so every block has exactly the settings a hand-made one would have.
//
//   python scripts/packs/build.py     runs this and writes assets/default_assets/packs/*.mycelian

import fs from "node:fs";
import { bootEditor, blankModel } from "../../tests/js/helpers/editor_env.mjs";

/* One template. blocks: [id, type, x, y, w, h, props, more]
   more: { rules: [[recipe id or null, change(feed)]], edit(element), in: animation, loop: [effect, ms, gap ms] } */
async function template(name, width, height, blocks) {
    const s = await bootEditor({ template: name, models: { [name]: blankModel(name, { alert_system: "instant", design: { width, height } }) } });
    const E = s.win.SporeStudioEditor;
    for (const [id, type, x, y, w, h, props, more = {}] of blocks) {
        const made = E.addBlock(type, { x, y, props });
        if (!made) { throw new Error(name + ": no block " + type); }
        E.editElement(made, (el) => {
            el.position = { x, y };
            el.size = { w, h };
            if (more.rules) { el.data_feed = []; }
            if (more.in) { Object.assign(el.animations, { anim_in: more.in, anim_in_ms: 700 }); }
            if (more.loop) {
                const [effect, ms, gap] = more.loop;
                Object.assign(el.animations, { anim_chain: [{ effect, ms }], anim_chain_loop: true, anim_chain_gap_ms: gap });
            }
            if (more.edit) { more.edit(el); }
        });
        for (const [recipe, change] of more.rules || []) {
            if (!E.addRule(made, recipe, change)) { throw new Error(name + ": no rule " + recipe + " on " + type); }
        }
        E.editModel((m) => {
            const el = m.elements.find((e) => e.id === made);
            el.id = id;
            if (el.counter) { el.counter.counter_id = el.counter.database_key = id; }
            // The buttons in Source Controls name the block they work on.
            if (m.dynamic_controls) { m.dynamic_controls = JSON.parse(JSON.stringify(m.dynamic_controls).split(made).join(id)); }
        });
    }
    return JSON.parse(JSON.stringify(E.model()));
}

const onEvent = (label, events, value) => (feed) => {
    feed.label = label;
    feed.source.kind = "event";
    feed.source.events = events;
    Object.assign(feed.value, value);
};
const slot = (id, name, x, y, w, h) => ({ id, template: name, x, y, w, h, fit: "scale", design_width: w, design_height: h });
const scene = (name, route, slots) => ({ version: 1, name, route, width: 1920, height: 1080, background: "transparent", spacing: 0, snap: 10, enabled: true, slots });

/* ------------------------------------------------------------------ speedrun */

async function speedrun() {
    const panel = "rgba(13,17,28,0.96)", line = "#38bdf8", soft = "#94a3b8";
    const box = { font_family: "TitilliumWeb-Bold.ttf", color: "#f8fafc" };
    const card = { ...box, icon: "", label_color: soft, value_color: "#f8fafc", background_color: "rgba(56,189,248,0.10)", border_radius: 10, font_size: 34 };
    return {
        templates: [await template("speedrun_layout", 1920, 1080, [
            ["side", "shape", 0, 0, 480, 810, { background_color: panel, border_radius: 0 }],
            ["bottom", "shape", 480, 810, 1440, 270, { background_color: panel, border_radius: 0 }],
            ["edge_side", "shape", 476, 0, 4, 1080, { background_color: line, border_radius: 0 }],
            ["edge_bottom", "shape", 0, 806, 1920, 4, { background_color: line, border_radius: 0 }],
            ["splits", "splits", 16, 16, 444, 774, { ...box, font_size: 25, background_color: "transparent", spl_sub: "{category}", spl_rows: 10, spl_hide: false, spl_current: "rgba(56,189,248,0.24)" }],
            ["game", "data_display", 512, 830, 860, 74, { ...box, font_size: 50, vertical_align: "center" }, {
                edit: (el) => { el.data_display = Object.assign({}, el.data_display, { default_text: "Your game", format: "{value}" }); },
                rules: [[null, onEvent("Show the game", ["livesplit_update"], { text: "{game}" })]] }],
            ["category", "data_display", 512, 900, 860, 44, { ...box, font_size: 28, color: line, vertical_align: "center" }, {
                edit: (el) => { el.data_display = Object.assign({}, el.data_display, { default_text: "Category", format: "{value}" }); },
                rules: [[null, onEvent("Show the category", ["livesplit_update"], { text: "{category}" })]] }],
            ["best", "stat_card", 512, 962, 270, 98, { ...card, label: "Personal best" }, {
                rules: [[null, onEvent("Show the personal best", ["livesplit_update"], { text: "{best_time}" })]] }],
            ["attempts", "stat_card", 802, 962, 270, 98, { ...card, label: "Attempts" }, {
                rules: [[null, onEvent("Show the attempts", ["livesplit_update"], { text: "{attempts}" })]] }],
            ["delta", "stat_card", 1092, 962, 270, 98, { ...card, label: "Last split" }, {
                rules: [[null, onEvent("Show ahead or behind", ["livesplit_update"], { text: "{delta}" })]] }],
            ["heart", "live_chart", 1392, 830, 510, 230, { ...box, chart_title: "Heart rate", accent_color: "#f43f5e", font_size: 24 }, { rules: [["heart_chart"]] }],
        ])],
    };
}

/* ------------------------------------------------------------------ subathon */

async function subathon() {
    const panel = "rgba(24,16,48,0.90)", pink = "#f472b6", gold = "#facc15";
    const box = { font_family: "TitilliumWeb-Bold.ttf", color: "#ffffff" };
    const slices = [["+2 min", "#7c3aed"], ["+5 min", "#db2777"], ["+3 min", "#2563eb"], ["+10 min", "#d97706"], ["+2 min", "#7c3aed"], ["+5 min", "#db2777"], ["+1 min", "#0d9488"], ["+30 min", "#ca8a04"]];
    const clock = await template("subathon_clock", 520, 190, [
        ["panel", "shape", 0, 0, 520, 190, { background_color: panel, border_radius: 22 }],
        ["clock", "subathon_timer", 20, 14, 480, 162, { ...box, font_family: "Anton-Regular.ttf", font_size: 92, subathon_label: "Time left", initial_s: 7200 }, {
            rules: [["any_sub_time"], ["bits_time"], ["tip_time"], [null, (feed) => {
                feed.label = "The wheel adds time";
                feed.source.kind = "template_output";
                feed.source.events = [];
                feed.source.template_output = { template: "subathon_wheel", event: "wheel_result", match: { elementId: "wheel" } };
                feed.value.number = "pick({index}, 0:2, 1:5, 2:3, 3:10, 4:2, 5:5, 6:1, 7:30, else:0)";
                feed.actions = [Object.assign({}, feed.actions[0], { target: "subathon_add", unit: "min" })];
            }]] }],
    ]);
    const goal = await template("subathon_goal", 520, 120, [
        ["panel", "shape", 0, 0, 520, 120, { background_color: panel, border_radius: 22 }],
        ["label", "text", 24, 14, 240, 44, { ...box, text: "Sub goal", font_size: 28, color: pink, vertical_align: "center" }],
        ["subs", "counter", 256, 14, 240, 44, { ...box, font_size: 28, text_align: "right", vertical_align: "center", text: "{value} / 100" }, {
            edit: (el) => { Object.assign(el.counter, { format: "{value} / 100", persist: true }); }, rules: [["count_subs"]] }],
        ["bar", "progress_bar", 24, 66, 472, 32, { fill_color: pink, track_color: "rgba(255,255,255,0.14)", border_radius: 16, near_goal_effect: "shimmer" }, {
            edit: (el) => { el.progress_source = { counter_id: "subs", max_kind: "fixed", max: 100, max_counter_id: "" }; } }],
    ]);
    const gifters = await template("subathon_gifters", 520, 330, [
        ["panel", "shape", 0, 0, 520, 330, { background_color: panel, border_radius: 22 }],
        ["top", "leaderboard", 24, 18, 472, 296, { ...box, lb_title: "Top gifters", metric: "gift_subs", period: "month", max_rows: 5, font_size: 28, first_color: gold, empty_text: "Gift a sub to get on the board" }],
    ]);
    const wheel = await template("subathon_wheel", 460, 560, [
        ["wheel", "wheel", 20, 10, 420, 540, { background_color: "transparent", spin_ms: 6000, result_font_family: "Anton-Regular.ttf", result_font_size: 44, result_color: gold, result_hold_s: 8 }, {
            edit: (el) => { el.wheel_segments = slices.map(([label, color]) => ({ label, color })); },
            rules: [[null, (feed) => {
                feed.label = "Spin for 5 or more gifted subs";
                feed.source.kind = "event";
                feed.source.events = ["next_alert", "instant_alert"];
                feed.filters.alert_types = ["giftsub"];
                feed.filters.rules = [{ field: "gift_qty", op: "gte", value: "5" }];
                feed.actions = [Object.assign({}, feed.actions[0], { target: "wheel_spin", options: {} })];
            }]] }],
    ]);
    return {
        templates: [clock, goal, gifters, wheel],
        scenes: [scene("Subathon", "subathon", [slot("clock", "subathon_clock", 1370, 30, 520, 190), slot("goal", "subathon_goal", 1370, 236, 520, 120),
            slot("gifters", "subathon_gifters", 1370, 372, 520, 330), slot("wheel", "subathon_wheel", 30, 500, 460, 560)])],
    };
}

/* ------------------------------------------------------------------ themes */

/* Three screens in one style. t: { key, title font, body font, colors, back stops, decor(kind) → blocks } */
async function screens(t) {
    const title = { font_family: t.titleFont, color: t.title, font_weight: "normal", text_align: t.align, vertical_align: "center", letter_spacing: t.spacing || 0 };
    const sub = { font_family: t.bodyFont, color: t.sub, font_weight: "normal", text_align: t.align, vertical_align: "center" };
    const x = t.align === "left" ? 160 : 160, w = 1600;
    const back = ["back", "gradient", 0, 0, 1920, 1080, { angle: t.angle, color_stops: t.back }];
    const songX = t.align === "left" ? 160 : 640;
    const song = [bar("song_card", songX, 906, 640, 104, t.card, t.radius),
        ["song", "now_playing", songX + 22, 922, 596, 72, { font_family: t.bodyFont, title_color: t.text, artist_color: t.sub, bar_color: t.accent, color: t.text, background_color: "transparent", font_size: 24 }]];
    const clock = (y, size, seconds) => ["countdown", "timer", x, y, w, size * 1.35, { ...title, letter_spacing: 0, font_family: t.clockFont, color: t.accent, font_size: size,
        start_seconds: seconds, duration_seconds: seconds, mode: "count_down", auto_start: true, format: "{mm}:{ss}" }];
    return [
        await template(t.key + "_starting", 1920, 1080, [back, ...t.decor("starting"),
            ["title", "text", x, 270, w, 190, { ...title, text: t.words.starting[0], font_size: t.size }, { in: "fadeIn" }],
            clock(480, 170, 300), ["subtitle", "text", x, 740, w, 70, { ...sub, text: t.words.starting[1], font_size: 42 }], ...song]),
        await template(t.key + "_break", 1920, 1080, [back, ...t.decor("break"),
            ["title", "text", x, 330, w, 190, { ...title, text: t.words.break[0], font_size: t.size }, { in: "fadeIn" }],
            clock(540, 120, 300), ["subtitle", "text", x, 730, w, 70, { ...sub, text: t.words.break[1], font_size: 42 }], ...song]),
        await template(t.key + "_ending", 1920, 1080, [back, ...t.decor("ending"),
            ["title", "text", x, 70, w, 160, { ...title, text: t.words.ending[0], font_size: Math.round(t.size * 0.72) }, { in: "fadeIn" }],
            ["credits", "credits", t.align === "left" ? 160 : 460, 250, 1000, 700, { font_family: t.bodyFont, color: t.text, heading_color: t.accent, font_size: 30, heading_size: 38,
                end_text: t.words.ending[2], loop: true }],
            ["subtitle", "text", x, 975, w, 60, { ...sub, text: t.words.ending[1], font_size: 34 }]]),
    ];
}

const dot = (id, x, y, size, color, more) => [id, "shape", x, y, size, size, { shape_kind: "ellipse", background_color: color, border_radius: 0 }, more];
const oval = (id, x, y, w, h, color) => [id, "shape", x, y, w, h, { shape_kind: "ellipse", background_color: color, border_radius: 0 }];
const bar = (id, x, y, w, h, color, radius = 0, more) => [id, "shape", x, y, w, h, { background_color: color, border_radius: radius }, more];

/* The chat and alerts settings a theme changes (setting ids of templates/template_configs). */
function looks(t) {
    return {
        chat: {
            FontName: t.chatFont || t.bodyFont, FontColor: t.chat.text, MessageBG: t.chat.card, MessageRadius: t.chat.radius, MessagePadding: 8, MessageMargin: 4, MessageBorder: t.chat.border ? 2 : 0,
            MessageBorderColor: t.chat.border || "transparent", MessageAnimation: t.chat.animation, UsernameColor: t.chat.name, DefaultUsernameColor: t.chat.name, UsernameTextShadow: t.chat.shadow,
            UsernameFontWeight: "bold", EventFontName: t.chatFont || t.bodyFont, EventBG: t.chat.eventCard, EventColor: t.chat.eventText, EventBorderColor: t.accent, EventBorderWidth: 5,
            BannerBG: t.accent, BannerFontColor: t.chat.onAccent, BannerFontName: t.chatFont || t.bodyFont, ReplyColor: t.chat.soft, TimestampColor: t.chat.soft,
            AlertEventFontName: t.chatFont || t.bodyFont, AlertEventBG: t.chat.eventCard, AlertEventColor: t.chat.eventText, AlertEventBorderColor: t.accent, AlertEventBorderRadius: t.chat.radius,
        },
        alerts: {
            Font: t.alertFont, BackgroundColor: t.alert.card, BackgroundOpacity: 0.95, BorderColor: t.accent, BorderWidth: 3, BorderRadius: t.alert.radius, GifBackgroundColor: "transparent",
            UsernameColor: t.alert.name, UsernameShadow: t.alert.shadow, UsernameFontSize: 24 + (t.alert.bigger || 0), TextColor: t.alert.text, TextShadow: t.alert.shadow, TextFontSize: 22 + (t.alert.bigger || 0),
            MessageColor: t.alert.text, MessageShadow: "none", MessageFontSize: 18 + (t.alert.bigger || 0), ContainerAnimationIn: t.alert.in, ContainerAnimationOut: t.alert.out,
        },
    };
}

const THEMES = {
    neon: {
        key: "neon", radius: 6, titleFont: "Monoton-Regular.ttf", clockFont: "Anton-Regular.ttf", bodyFont: "TitilliumWeb-Bold.ttf", alertFont: "TitilliumWeb-Bold.ttf", size: 150, align: "center", angle: 165,
        back: [{ color: "#0a0118", stop: 0 }, { color: "#1b0540", stop: 60 }, { color: "#4a0d5c", stop: 100 }],
        title: "#ff5cc8", accent: "#22e4f5", sub: "#c9b6ff", text: "#ffffff", card: "rgba(12,2,34,0.72)",
        words: { starting: ["Starting soon", "Insert coin. The stream loads in a moment"], break: ["Be right back", "Game paused. Don't touch that dial"],
            ending: ["Game over", "Follow for the next round", "Thanks for playing!"] },
        decor: (kind) => [
            dot("sun", 660, kind === "ending" ? 620 : 560, 600, "rgba(255,46,151,0.16)"),
            ...[0, 1, 2, 3, 4].map((i) => bar("line" + (i + 1), 0, 846 + i * i * 14 + i * 8, 1920, 2, "rgba(34,228,245," + (0.18 + i * 0.09).toFixed(2) + ")")),
            bar("top", 0, 0, 1920, 8, "#ff2e97"), bar("foot", 0, 1072, 1920, 8, "#22e4f5"),
        ],
        chat: { text: "#ffffff", card: "rgba(18,4,46,0.82)", radius: 4, border: "", animation: "slideInLeft", name: "#22e4f5", shadow: "none", soft: "#a99ad6", eventCard: "rgba(74,13,92,0.88)", eventText: "#ffd6f2", onAccent: "#0a0118" },
        alert: { card: "#14042f", radius: 6, name: "#ff5cc8", text: "#ffffff", shadow: "2px 2px 0px #0a0118", in: "slideInRight", out: "slideOutRight" },
    },
    forest: {
        key: "forest", radius: 28, titleFont: "LuckiestGuy-Regular.ttf", clockFont: "LuckiestGuy-Regular.ttf", bodyFont: "DeliciousHandrawn-Regular.ttf", alertFont: "DeliciousHandrawn-Regular.ttf", chatFont: "TitilliumWeb-Bold.ttf", size: 150, align: "center", angle: 180,
        back: [{ color: "#17332c", stop: 0 }, { color: "#2c5a45", stop: 70 }, { color: "#5b7f4d", stop: 100 }],
        title: "#fbf1da", accent: "#ff8a5c", sub: "#d5e3bd", text: "#fbf1da", card: "rgba(20,42,35,0.82)",
        words: { starting: ["Starting soon", "Put the kettle on and find a cozy spot"], break: ["Back in a bit", "Gone to look for mushrooms"],
            ending: ["Thanks for stopping by", "Follow the path back here next time", "Sleep well, little sprouts"] },
        decor: (kind) => [
            dot("hill1", -260, 880, 1100, "#234a3a"), dot("hill2", 1020, 850, 1300, "#1f4335"),
            ...(kind === "ending" ? [] : [
                bar("stem_big", 236, 800, 74, 172, "#f1e3c6", 34), oval("cap_big", 138, 716, 270, 150, "#d9482f"),
                oval("spot1", 184, 768, 46, 34, "#fbf1da"), oval("spot2", 262, 736, 54, 36, "#fbf1da"), oval("spot3", 326, 782, 40, 30, "#fbf1da"),
                bar("stem_small", 426, 884, 44, 104, "#f1e3c6", 22), oval("cap_small", 370, 836, 156, 88, "#ff8a5c"),
                oval("spot4", 402, 864, 28, 20, "#fbf1da"), oval("spot5", 454, 852, 32, 22, "#fbf1da"),
            ]),
            dot("fly1", 330, kind === "ending" ? 330 : 170, 14, "#ffe08a", { loop: ["pulse", 1800, 900] }), dot("fly2", 1560, kind === "ending" ? 300 : 190, 18, "#ffe08a", { loop: ["pulse", 2200, 1300] }), dot("fly3", 1650, 520, 12, "#ffe08a", { loop: ["pulse", 1500, 1700] }),
            dot("fly4", 250, 560, 16, "#ffe08a", { loop: ["pulse", 2000, 600] }),
        ],
        chat: { text: "#fbf1da", card: "rgba(23,51,44,0.86)", radius: 14, border: "", animation: "bounceIn", name: "#ffb38a", shadow: "none", soft: "#a9bf98", eventCard: "rgba(91,60,40,0.90)", eventText: "#ffe9c9", onAccent: "#2b1408" },
        alert: { card: "#1c3d33", bigger: 8, radius: 24, name: "#ff8a5c", text: "#fbf1da", shadow: "none", in: "bounceIn", out: "bounceOut" },
    },
    paper: {
        key: "paper", radius: 0, titleFont: "Anton-Regular.ttf", clockFont: "Anton-Regular.ttf", bodyFont: "Roboto-Bold.ttf", alertFont: "Roboto-Bold.ttf", size: 190, align: "left", angle: 90,
        back: [{ color: "#efece4", stop: 0 }, { color: "#efece4", stop: 100 }],
        title: "#16181d", accent: "#e5431f", sub: "#50545e", text: "#16181d", card: "rgba(22,24,29,0.07)",
        words: { starting: ["STARTING SOON", "Settle in. We go live in a few minutes"], break: ["SHORT BREAK", "Back in a moment"],
            ending: ["THAT'S A WRAP", "Follow to catch the next one", "See you next time"] },
        decor: (kind) => [
            bar("slab", 1500, 0, 420, 1080, "#16181d"), bar("tab", 1500, kind === "break" ? 420 : kind === "ending" ? 780 : 60, 420, 240, "#e5431f"), bar("rule", 160, kind === "ending" ? 236 : 880, 560, 6, "#16181d"),
        ],
        chat: { text: "#16181d", card: "rgba(239,236,228,0.95)", radius: 2, border: "", animation: "fadeIn", name: "#c22f10", shadow: "none", soft: "#6b7080", eventCard: "#16181d", eventText: "#efece4", onAccent: "#ffffff" },
        alert: { card: "#efece4", radius: 0, name: "#c22f10", text: "#16181d", shadow: "none", in: "slideInLeft", out: "slideOutLeft" },
    },
};

const theme = async (key) => ({ templates: await screens(THEMES[key]), looks: looks(THEMES[key]) });
const only = process.argv[3];
const jobs = { speedrun, subathon, neon: () => theme("neon"), forest: () => theme("forest"), paper: () => theme("paper") };
const out = {};
for (const [key, make] of Object.entries(jobs)) { if (!only || only === key) { out[key] = await make(); } }
fs.writeFileSync(process.argv[2], JSON.stringify(out));
process.exit(0);
