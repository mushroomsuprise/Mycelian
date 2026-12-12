/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Spore Studio Archipelago feed: the console of an Archipelago multiworld room (who found which
 * item for whom, hints, goals…). Shared by overlays (spore_data_runtime.js feeds it live
 * archipelago_message events from modules/archipelago_service.py) and the editor's canvas
 * preview, so both draw exactly the same rows.
 *
 *   SporeArchipelagoFeed.config(get)          options from get(key) (block props, or data-spore-ap-*
 *                                             attributes through attrName(key))
 *   SporeArchipelagoFeed.passes(msg, cfg)     whether the block's message toggles let msg through
 *   SporeArchipelagoFeed.push(el, msg, cfg)   adds one row (animation, max lines, line lifetime)
 *   SporeArchipelagoFeed.fill(el, msgs, cfg)  replaces every row (backlog after a refresh)
 *   SporeArchipelagoFeed.applyVars(el, cfg)   colors and spacing as CSS custom properties
 *
 * Server text only ever reaches the page through textContent.
 */
(function (root) {
    if (!root || root.SporeArchipelagoFeed) { return; }

    /* Block defaults. Keep in step with DEFAULT_PROPS.archipelago_feed (editor.js) and
       _AP_FIELDS (template_codegen.py); tests compare the three. JSON between the markers. */
    /* AP-DEFAULTS-BEGIN */
    var DEFAULTS = {
        "ap_show_items": true,
        "ap_show_self_items": true,
        "ap_show_hints": true,
        "ap_show_goals": true,
        "ap_show_countdown": true,
        "ap_show_chat": false,
        "ap_show_joins": false,
        "ap_show_server": false,
        "ap_show_cheats": false,
        "ap_only_mine": false,
        "ap_min_class": "all",
        "ap_hide_traps": false,
        "ap_line_format": "client",
        "ap_show_location": true,
        "ap_show_time": false,
        "ap_max_lines": 10,
        "ap_newest": "bottom",
        "ap_line_lifetime_s": 0,
        "ap_animation": "slide",
        "ap_wrap": true,
        "ap_row_padding": 4,
        "ap_row_gap": 0,
        "ap_row_radius": 0,
        "ap_row_background": "",
        "ap_row_alt_background": "",
        "ap_separator": true,
        "ap_separator_color": "#1b2a4a",
        "ap_separator_width": 2,
        "ap_text_effect": "none",
        "ap_effect_color": "#000000",
        "ap_self_color": "#ee00ee",
        "ap_player_color": "#fafad2",
        "ap_progression_color": "#af99ef",
        "ap_useful_color": "#6d8be8",
        "ap_filler_color": "#00eeee",
        "ap_trap_color": "#fa8072",
        "ap_location_color": "#00ff7f",
        "ap_entrance_color": "#6495ed",
        "ap_progression_bold": false
    };
    /* AP-DEFAULTS-END */

    /* Looks the editor's "Look" picker fills in (only these props change). */
    var PRESETS = {
        text_client: {
            label: "Text Client",
            props: { background_color: "rgba(0,0,0,0.85)", ap_row_background: "", ap_row_alt_background: "",
                ap_separator: true, ap_separator_color: "#1b2a4a", ap_separator_width: 2, ap_row_radius: 0,
                ap_row_gap: 0, ap_row_padding: 4, ap_text_effect: "none", ap_animation: "slide",
                ap_progression_bold: false }
        },
        clean: {
            label: "Clean",
            props: { background_color: "", ap_row_background: "rgba(10,14,28,0.72)", ap_row_alt_background: "",
                ap_separator: false, ap_row_radius: 8, ap_row_gap: 6, ap_row_padding: 8,
                ap_text_effect: "shadow", ap_effect_color: "#000000", ap_animation: "slide", ap_progression_bold: true }
        },
        cards: {
            label: "Cards",
            props: { background_color: "", ap_row_background: "rgba(30,27,75,0.88)", ap_row_alt_background: "rgba(23,37,84,0.88)",
                ap_separator: false, ap_row_radius: 14, ap_row_gap: 8, ap_row_padding: 10,
                ap_text_effect: "none", ap_animation: "pop", ap_progression_bold: true }
        },
        outline: {
            label: "Outline only",
            props: { background_color: "", ap_row_background: "", ap_row_alt_background: "", ap_separator: false,
                ap_row_radius: 0, ap_row_gap: 2, ap_row_padding: 2, ap_text_effect: "outline",
                ap_effect_color: "#000000", ap_animation: "fade", ap_progression_bold: true }
        }
    };

    /* What the editor preview (and an empty overlay in the editor) shows. */
    var SAMPLES = [
        { type: "ItemSend", category: "item", sender: "Mossling", receiver: "Brightcap", item: "Glowberry Tonic", item_class: "filler",
          item_flags: 0, location: "Mossy Hollow Chest", sender_self: true, receiver_self: false, involves_self: true },
        { type: "ItemSend", category: "self_item", sender: "Inkcap", receiver: "Inkcap", item: "Lantern Shard", item_class: "progression",
          item_flags: 1, location: "Tidepool Cave Ledge", self_find: true, involves_self: false },
        { type: "ItemSend", category: "self_item", sender: "Mossling", receiver: "Mossling", item: "Copper Compass", item_class: "useful",
          item_flags: 2, location: "Lantern Tower Rooftop", self_find: true, sender_self: true, receiver_self: true, involves_self: true },
        { type: "ItemSend", category: "item", sender: "Brightcap", receiver: "Mossling", item: "Sleepy Spore Trap", item_class: "trap",
          item_flags: 4, location: "Fern Gully Shrine", sender_self: false, receiver_self: true, involves_self: true },
        { type: "Hint", category: "hint", involves_self: true, segments: [
            { text: "[Hint]: ", kind: "text" }, { text: "Mossling", kind: "player", self: true }, { text: "'s ", kind: "text" },
            { text: "Sunstone Key", kind: "item", "class": "progression", flags: 1 }, { text: " is at ", kind: "text" },
            { text: "Old Mill Cellar", kind: "location" }, { text: " in ", kind: "text" },
            { text: "Inkcap", kind: "player", self: false }, { text: "'s World. ", kind: "text" },
            { text: "(priority)", kind: "hint_status", status: "priority" }] },
        { type: "Goal", category: "goal", segments: [{ text: "Brightcap (Team #1) has completed their goal.", kind: "text" }] }
    ];

    var CSS = [
        ".spore-archipelago_feed { display: flex; flex-direction: column; box-sizing: border-box; overflow: hidden; line-height: 1.25; }",
        ".spore-ap-rows { display: flex; flex-direction: column; flex: 1 1 auto; min-height: 0; overflow: hidden; gap: var(--ap-row-gap, 0px); }",
        ".spore-archipelago_feed[data-spore-ap-newest=\"bottom\"] .spore-ap-rows { justify-content: flex-end; }",
        ".spore-ap-row { flex: 0 0 auto; box-sizing: border-box; padding: var(--ap-row-pad, 4px) calc(var(--ap-row-pad, 4px) * 1.5);",
        "  background: var(--ap-row-bg, transparent); border-radius: var(--ap-row-radius, 0px); overflow: hidden; }",
        ".spore-ap-row.is-alt { background: var(--ap-row-alt, var(--ap-row-bg, transparent)); }",
        ".spore-archipelago_feed.ap-sep .spore-ap-row { border-bottom: var(--ap-sep-w, 2px) solid var(--ap-sep, #1b2a4a); }",
        ".spore-archipelago_feed.ap-nowrap .spore-ap-row { white-space: nowrap; text-overflow: ellipsis; }",
        ".spore-archipelago_feed.ap-fx-shadow .spore-ap-row { text-shadow: 0 2px 4px var(--ap-fx, #000); }",
        ".spore-archipelago_feed.ap-fx-glow .spore-ap-row { text-shadow: 0 0 6px var(--ap-fx, #000), 0 0 12px var(--ap-fx, #000); }",
        ".spore-archipelago_feed.ap-fx-outline .spore-ap-row { -webkit-text-stroke: 0.12em var(--ap-fx, #000); paint-order: stroke fill; }",
        ".spore-ap-time { opacity: 0.6; margin-right: 0.4em; font-variant-numeric: tabular-nums; }",
        ".spore-ap-player { color: var(--ap-player, #fafad2); }",
        ".spore-ap-player.is-self { color: var(--ap-self, #ee00ee); }",
        ".spore-ap-item { color: var(--ap-filler, #00eeee); }",
        ".spore-ap-item.is-progression { color: var(--ap-prog, #af99ef); }",
        ".spore-archipelago_feed.ap-prog-bold .spore-ap-item.is-progression { font-weight: bold; }",
        ".spore-ap-item.is-useful { color: var(--ap-useful, #6d8be8); }",
        ".spore-ap-item.is-trap { color: var(--ap-trap, #fa8072); }",
        ".spore-ap-location { color: var(--ap-loc, #00ff7f); }",
        ".spore-ap-entrance { color: var(--ap-ent, #6495ed); }",
        ".spore-ap-hint.is-found { color: var(--ap-loc, #00ff7f); }",
        ".spore-ap-hint.is-priority { color: var(--ap-prog, #af99ef); }",
        ".spore-ap-hint.is-avoid { color: var(--ap-trap, #fa8072); }",
        ".spore-ap-hint.is-no_priority { color: var(--ap-useful, #6d8be8); }",
        ".spore-ap-row.ap-in-fade { animation: sporeApFade 0.35s ease both; }",
        ".spore-ap-row.ap-in-slide { animation: sporeApSlide 0.35s ease-out both; }",
        ".spore-ap-row.ap-in-pop { animation: sporeApPop 0.35s cubic-bezier(.2,1.4,.4,1) both; }",
        ".spore-ap-row.ap-leaving { animation: sporeApOut 0.3s ease both; }",
        "@keyframes sporeApFade { from { opacity: 0; } to { opacity: 1; } }",
        "@keyframes sporeApSlide { from { opacity: 0; transform: translateX(-1.5em); } to { opacity: 1; transform: none; } }",
        "@keyframes sporeApPop { from { opacity: 0; transform: scale(0.85); } to { opacity: 1; transform: none; } }",
        "@keyframes sporeApOut { from { opacity: 1; } to { opacity: 0; } }"
    ].join("\n");

    var NAMED_COLORS = { black: 1, red: 1, green: 1, yellow: 1, blue: 1, magenta: 1, cyan: 1, white: 1 };
    var CLASS_RANK = { trap: 1, filler: 1, useful: 2, progression: 3 };
    var CATEGORY_KEYS = {
        item: "ap_show_items", self_item: "ap_show_self_items", hint: "ap_show_hints", goal: "ap_show_goals",
        countdown: "ap_show_countdown", chat: "ap_show_chat", join: "ap_show_joins", server: "ap_show_server",
        cheat: "ap_show_cheats"
    };
    var ITEM_CATEGORIES = { item: 1, self_item: 1, hint: 1, cheat: 1 };

    function ensureStyles(doc) {
        doc = doc || root.document;
        if (!doc || doc.getElementById("spore-archipelago-feed-css")) { return; }
        var style = doc.createElement("style");
        style.id = "spore-archipelago-feed-css";
        style.textContent = CSS;
        (doc.head || doc.documentElement || doc.body).appendChild(style);
    }

    /* data-spore-ap-* attribute for a prop: ap_show_items -> data-spore-ap-show-items. */
    function attrName(key) {
        return "data-spore-ap-" + String(key).replace(/^ap_/, "").replace(/_/g, "-");
    }

    function isOn(raw, fallback) {
        if (raw === undefined || raw === null || raw === "") { return fallback; }
        if (typeof raw === "boolean") { return raw; }
        var v = String(raw).toLowerCase();
        return v !== "false" && v !== "0" && v !== "no" && v !== "off";
    }

    function num(raw, fallback, min, max) {
        var n = parseFloat(raw);
        if (!isFinite(n)) { return fallback; }
        return Math.min(max, Math.max(min, n));
    }

    function pick(raw, allowed, fallback) {
        var v = String(raw == null ? "" : raw).toLowerCase();
        return allowed.indexOf(v) >= 0 ? v : fallback;
    }

    function str(raw, fallback) {
        return raw === undefined || raw === null ? fallback : String(raw);
    }

    /* get(key) returns a prop value or attribute string (undefined when unset). */
    function config(get) {
        var cfg = { show: {} };
        Object.keys(CATEGORY_KEYS).forEach(function (cat) {
            var key = CATEGORY_KEYS[cat];
            cfg.show[cat] = isOn(get(key), DEFAULTS[key]);
        });
        cfg.onlyMine = isOn(get("ap_only_mine"), false);
        cfg.minClass = pick(get("ap_min_class"), ["all", "useful", "progression"], "all");
        cfg.hideTraps = isOn(get("ap_hide_traps"), false);
        cfg.format = pick(get("ap_line_format"), ["client", "arrow", "receiver"], "client");
        cfg.showLocation = isOn(get("ap_show_location"), true);
        cfg.showTime = isOn(get("ap_show_time"), false);
        cfg.maxLines = Math.round(num(get("ap_max_lines"), DEFAULTS.ap_max_lines, 1, 200));
        cfg.newest = pick(get("ap_newest"), ["bottom", "top"], "bottom");
        cfg.lifetime = num(get("ap_line_lifetime_s"), 0, 0, 86400);
        cfg.animation = pick(get("ap_animation"), ["none", "fade", "slide", "pop"], "slide");
        cfg.wrap = isOn(get("ap_wrap"), true);
        cfg.rowPadding = num(get("ap_row_padding"), DEFAULTS.ap_row_padding, 0, 200);
        cfg.rowGap = num(get("ap_row_gap"), 0, 0, 200);
        cfg.rowRadius = num(get("ap_row_radius"), 0, 0, 400);
        cfg.rowBackground = str(get("ap_row_background"), "");
        cfg.rowAltBackground = str(get("ap_row_alt_background"), "");
        cfg.separator = isOn(get("ap_separator"), true);
        cfg.separatorColor = str(get("ap_separator_color"), "") || DEFAULTS.ap_separator_color;
        cfg.separatorWidth = num(get("ap_separator_width"), DEFAULTS.ap_separator_width, 0, 40);
        cfg.effect = pick(get("ap_text_effect"), ["none", "shadow", "outline", "glow"], "none");
        cfg.effectColor = str(get("ap_effect_color"), "") || DEFAULTS.ap_effect_color;
        cfg.progressionBold = isOn(get("ap_progression_bold"), false);
        cfg.colors = {};
        ["self", "player", "progression", "useful", "filler", "trap", "location", "entrance"].forEach(function (name) {
            var key = "ap_" + name + "_color";
            cfg.colors[name] = str(get(key), "") || DEFAULTS[key];
        });
        return cfg;
    }

    function passes(msg, cfg) {
        if (!msg || typeof msg !== "object") { return false; }
        var cat = String(msg.category || "server");
        if (!CATEGORY_KEYS[cat]) { cat = "server"; }
        if (!cfg.show[cat]) { return false; }
        if (ITEM_CATEGORIES[cat]) {
            if (cfg.onlyMine && !msg.involves_self) { return false; }
            if (msg.item_class) {
                if (cfg.hideTraps && (Number(msg.item_flags) & 4)) { return false; }
                var rank = CLASS_RANK[msg.item_class] || 1;
                if (cfg.minClass === "useful" && rank < 2) { return false; }
                if (cfg.minClass === "progression" && rank < 3) { return false; }
            }
        }
        return true;
    }

    /* Rows for an item send in the block's line format; other messages keep the server's words. */
    function itemSegments(msg, cfg) {
        var sender = { text: msg.sender || "", kind: "player", self: !!msg.sender_self };
        var receiver = { text: msg.receiver || "", kind: "player", self: !!msg.receiver_self };
        var item = { text: msg.item || "", kind: "item", "class": msg.item_class || "filler" };
        var own = !!msg.self_find || msg.sender === msg.receiver;
        var t = function (text) { return { text: text, kind: "text" }; };
        var out;
        if (cfg.format === "arrow") {
            out = own ? [sender, t(" → "), item] : [sender, t(" → "), item, t(" → "), receiver];
        } else if (cfg.format === "receiver" && !own) {
            out = [receiver, t(" got "), item, t(" from "), sender];
        } else {
            out = own ? [sender, t(" found their "), item] : [sender, t(" sent "), item, t(" to "), receiver];
        }
        if (cfg.showLocation && msg.location) {
            var loc = { text: msg.location, kind: "location" };
            out = out.concat(cfg.format === "arrow" ? [t("  · "), loc] : [t(" ("), loc, t(")")]);
        }
        return out;
    }

    function segmentsFor(msg, cfg) {
        if ((msg.type === "ItemSend") && msg.item) { return itemSegments(msg, cfg); }
        if (Array.isArray(msg.segments) && msg.segments.length) { return msg.segments; }
        return [{ text: String(msg.text || ""), kind: "text" }];
    }

    function clock(ts) {
        var d = new Date((Number(ts) || 0) * 1000);
        if (!isFinite(d.getTime())) { return ""; }
        var h = d.getHours(), m = d.getMinutes();
        return (h < 10 ? "0" : "") + h + ":" + (m < 10 ? "0" : "") + m;
    }

    function rowNode(doc, msg, cfg) {
        var row = doc.createElement("div");
        row.className = "spore-ap-row ap-cat-" + String(msg.category || "server").replace(/[^a-z_]/g, "");
        if (cfg.showTime && msg.ts) {
            var time = doc.createElement("span");
            time.className = "spore-ap-time";
            time.textContent = clock(msg.ts);
            row.appendChild(time);
        }
        segmentsFor(msg, cfg).forEach(function (seg) {
            if (!seg || seg.text === undefined || seg.text === null || seg.text === "") { return; }
            var span = doc.createElement("span");
            var kind = String(seg.kind || "text");
            if (kind === "player") {
                span.className = "spore-ap-player" + (seg.self ? " is-self" : "");
            } else if (kind === "item") {
                var cls = String(seg["class"] || "filler").replace(/[^a-z]/g, "");
                span.className = "spore-ap-item is-" + cls;
            } else if (kind === "location") {
                span.className = "spore-ap-location";
            } else if (kind === "entrance") {
                span.className = "spore-ap-entrance";
            } else if (kind === "hint_status") {
                span.className = "spore-ap-hint is-" + String(seg.status || "unspecified").replace(/[^a-z_]/g, "");
            } else {
                span.className = "spore-ap-text";
                String(seg.color || "").split(";").forEach(function (c) {
                    if (c === "bold") { span.style.fontWeight = "bold"; }
                    else if (c === "underline") { span.style.textDecoration = "underline"; }
                    else if (NAMED_COLORS[c]) { span.style.color = c; }
                });
            }
            span.textContent = String(seg.text);
            row.appendChild(span);
        });
        return row;
    }

    function applyVars(el, cfg) {
        var s = el.style;
        var set = function (name, value) { if (s.setProperty) { s.setProperty(name, value); } };
        set("--ap-self", cfg.colors.self);
        set("--ap-player", cfg.colors.player);
        set("--ap-prog", cfg.colors.progression);
        set("--ap-useful", cfg.colors.useful);
        set("--ap-filler", cfg.colors.filler);
        set("--ap-trap", cfg.colors.trap);
        set("--ap-loc", cfg.colors.location);
        set("--ap-ent", cfg.colors.entrance);
        set("--ap-row-bg", cfg.rowBackground || "transparent");
        set("--ap-row-alt", cfg.rowAltBackground || cfg.rowBackground || "transparent");
        set("--ap-sep", cfg.separatorColor);
        set("--ap-sep-w", cfg.separatorWidth + "px");
        set("--ap-row-pad", cfg.rowPadding + "px");
        set("--ap-row-gap", cfg.rowGap + "px");
        set("--ap-row-radius", cfg.rowRadius + "px");
        set("--ap-fx", cfg.effectColor);
        var cl = el.classList;
        if (cl) {
            cl.toggle("ap-sep", cfg.separator && cfg.separatorWidth > 0);
            cl.toggle("ap-nowrap", !cfg.wrap);
            cl.toggle("ap-prog-bold", cfg.progressionBold);
            ["shadow", "outline", "glow"].forEach(function (fx) { cl.toggle("ap-fx-" + fx, cfg.effect === fx); });
        }
        if (el.setAttribute) { el.setAttribute("data-spore-ap-newest", cfg.newest); }
    }

    function rowsHost(el) {
        var host = el.querySelector ? el.querySelector(".spore-ap-rows") : null;
        if (!host) {
            host = (el.ownerDocument || root.document).createElement("div");
            host.className = "spore-ap-rows";
            el.appendChild(host);
        }
        return host;
    }

    function liveRows(host) {
        return Array.prototype.filter.call(host.children, function (r) {
            return !r.classList.contains("ap-leaving");
        });
    }

    function drop(row, animate) {
        if (!row || !row.parentNode) { return; }
        if (!animate) {
            row.parentNode.removeChild(row);
            return;
        }
        row.classList.add("ap-leaving");
        setTimeout(function () { if (row.parentNode) { row.parentNode.removeChild(row); } }, 320);
    }

    function restripe(host, cfg) {
        var rows = liveRows(host);
        /* Stripe from the newest row so a row keeps its shade while older ones scroll away. */
        for (var i = 0; i < rows.length; i++) {
            var fromNewest = cfg.newest === "bottom" ? rows.length - 1 - i : i;
            rows[i].classList.toggle("is-alt", fromNewest % 2 === 1);
        }
    }

    /* opts.quiet: no entry animation (backlog, preview). Returns the row, or null when filtered out. */
    function push(el, msg, cfg, opts) {
        if (!passes(msg, cfg)) { return null; }
        var quiet = !!(opts && opts.quiet);
        var host = rowsHost(el);
        var row = rowNode(el.ownerDocument || root.document, msg, cfg);
        if (!quiet && cfg.animation !== "none") { row.classList.add("ap-in-" + cfg.animation); }
        if (cfg.newest === "bottom") { host.appendChild(row); }
        else { host.insertBefore(row, host.firstChild); }
        var live = liveRows(host);
        while (live.length > cfg.maxLines) {
            drop(cfg.newest === "bottom" ? live.shift() : live.pop(), !quiet && cfg.animation !== "none");
        }
        restripe(host, cfg);
        if (cfg.lifetime > 0) {
            var age = msg.ts ? Math.max(0, Date.now() / 1000 - Number(msg.ts)) : 0;
            var left = cfg.lifetime - age;
            if (left <= 0) { drop(row, false); restripe(host, cfg); return null; }
            setTimeout(function () { drop(row, cfg.animation !== "none"); }, left * 1000);
        }
        return row;
    }

    /* Replace every row with msgs (oldest first), without entry animations. */
    function fill(el, msgs, cfg) {
        var host = rowsHost(el);
        host.textContent = "";
        (msgs || []).forEach(function (msg) { push(el, msg, cfg, { quiet: true }); });
    }

    root.SporeArchipelagoFeed = {
        css: CSS,
        DEFAULTS: DEFAULTS,
        PRESETS: PRESETS,
        SAMPLES: SAMPLES,
        ensureStyles: ensureStyles,
        attrName: attrName,
        config: config,
        passes: passes,
        segmentsFor: segmentsFor,
        rowNode: rowNode,
        applyVars: applyVars,
        push: push,
        fill: fill
    };
    ensureStyles(root.document);
})(typeof window !== "undefined" ? window : null);
