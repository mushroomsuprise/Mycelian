/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * The Hype Cup block's settings in Spore Studio: its property schema and groups (read by
 * editor.js like every other block's), and the controls only this block has: the cup picker, the
 * picture list, the tier tables and the All on / All off buttons. Defaults come from hype_cup.js.
 */
(function (root) {
    var HC = root && root.SporeHypeCup;
    if (!root || !HC || root.SporeHypeCupEditor) { return; }

    var ON = [true];

    function opts(pairs) { return pairs.map(function (p) { return { value: p[0], label: p[1] }; }); }

    /* label: the group's title. many: "the bits", unit: in labels ("From bits"). */
    var EVENTS = {
        follow: { label: "Follows" },
        sub: { label: "New subs", amount: "months", breakLabel: "Breaks the cup at (months paid upfront)" },
        resub: { label: "Resubs", amount: "months", breakLabel: "Breaks the cup at (months subscribed)" },
        gift: { label: "Gift subs", amount: "gifts", breakLabel: "Breaks the cup at (gifts)" },
        bits: { label: "Bits", amount: "bits", breakLabel: "Breaks the cup at (bits)" },
        tip: { label: "Tips", amount: "money", breakLabel: "Breaks the cup at (amount)" },
        raid: { label: "Raids", amount: "viewers", breakLabel: "Breaks the cup at (viewers)" },
        points: { label: "Channel points", amount: "points", breakLabel: "Breaks the cup at (points)" },
        streak: { label: "Watch streaks", amount: "streams", breakLabel: "Breaks the cup at (streams in a row)" },
        train: { label: "Hype trains", amount: "level", breakLabel: "Breaks the cup at (level)" }
    };

    var SCHEMA = [];
    var SETTINGS = [];
    var GROUPS = [];
    var OFF_WHEN = {};

    function group(list, title, rows) {
        rows.forEach(function (r) { SCHEMA.push(r); });
        list.push([title, rows.map(function (r) { return r.key; })]);
    }

    function row(key, label, type, tooltip, extra) {
        return Object.assign({ key: key, label: label, type: type, tooltip: tooltip || "" }, extra || {});
    }

    var PICTURE_OPTIONS = opts([["twitch", "The service's own picture"], ["media", "The alert's own image or GIF"], ["own", "My own picture"]]);

    /* ----- Sources ----- */
    var SOURCES = "What drops marbles";
    group(SETTINGS, SOURCES, HC.EVENTS.map(function (e) {
        return row("hc_" + e + "_on", EVENTS[e].label, "checkbox", "Off: " + EVENTS[e].label.toLowerCase() + " drop nothing and can't break the cup", { redraw: true });
    }).concat([
        row("hc_from_twitch", "From Twitch", "checkbox", "Follows, subs, bits, raids and more from Twitch"),
        row("hc_from_youtube", "From YouTube", "checkbox", "Memberships, Super Chats and more from YouTube"),
        row("hc_from_kick", "From Kick", "checkbox", "Follows, subs and more from Kick"),
        row("hc_from_tips", "From tip services", "checkbox", "Tips from Streamlabs, StreamElements and others")
    ]));

    /* ----- One group per event ----- */
    HC.EVENTS.forEach(function (e) {
        var ev = EVENTS[e], p = "hc_" + e + "_", D = HC.DEFAULTS, rows = [];
        var sub = e === "sub" || e === "resub" || e === "gift";
        rows.push(row(p + "art", "Marble picture", "select", "What these marbles show. “Same as the others” follows Marble pictures in Style.",
            { options: opts([["same", "Same as the others"]]).concat(PICTURE_OPTIONS) }));
        rows.push(row(p + "image", "Own picture", "hc_picture", "Shown instead of the service's picture. Empty keeps that one."));
        rows.push(row(p + "avatar", "Show the viewer's profile picture", "checkbox", "The picture that comes with the event from Twitch, YouTube, Kick or a tip service. Without one the marble shows its usual picture."));
        rows.push(row(p + "size", "Size (px)", "number", "How wide a marble is when the cup has its stock size (480 x 630). Marbles grow and shrink with the cup.", { min: 10, max: 400 }));
        rows.push(row(p + "weight", "Weight", "number", "Heavy marbles push light ones aside and sink. 1 is normal, 10 is heavy.", { min: 0.1, max: 200, step: 0.1 }));
        if (D[p + "mode"] !== undefined) {
            rows.push(row(p + "min", "Smallest amount", "number", "Below this nothing drops. 0 is no minimum.", { min: 0, step: "any" }));
            rows.push(row(p + "mode", "The amount becomes", "select", "One marble that is bigger and heavier for a bigger amount, or several marbles",
                { options: opts([["one", "One marble, bigger and heavier"], ["many", "Many marbles"]]), redraw: true }));
            rows.push(row(p + "max_at", "Biggest marble at", "number", "From this amount the marble is as big as Largest marble allows", { min: 0, step: "any", when: pair(p + "mode", ["one"]) }));
            rows.push(row(p + "per", "One marble per", "number", "100 drops a marble for every 100", { min: 0.01, step: "any", when: pair(p + "mode", ["many"]) }));
        }
        if (D[p + "tiers"] !== undefined && !sub) {
            rows.push(row(p + "tiers", "Amount tiers", "hc_table", "From each amount on: its own picture, size and weight. Leave a box empty to keep the usual value.",
                { columns: [{ label: "From", kind: "number" }, { label: "Size (px)", kind: "number" }, { label: "Weight", kind: "number" }, { label: "Picture", kind: "picture" }], max_rows: 6 }));
        }
        if (sub) {
            rows.push(row(p + "tiers", "By sub tier", "hc_table", "Size and weight multiply the values above: 2 is twice as big. Marbles is how many drop.",
                { columns: [{ label: "Tier", kind: "fixed" }, { label: "Size ×", kind: "number" }, { label: "Weight ×", kind: "number" },
                    { label: "Marbles", kind: "number" }, { label: "Picture", kind: "picture" }],
                fixed: (e === "sub" ? [["prime", "Prime"]] : []).concat([["1", "Tier 1"], ["2", "Tier 2"], ["3", "Tier 3"]]) }));
            rows.push(row(p + "months", "Several months paid upfront", "select", "When someone pays for (or gifts) more than one month at once",
                { options: opts([["bigger", "Bigger and heavier"], ["more", "One marble per month"], ["ignore", "Makes no difference"]]), redraw: true }));
            rows.push(row(p + "month_size", "Bigger per extra month (%)", "number", "5.5 makes a 12 month sub about 60% bigger", { min: 0, max: 100, step: 0.5, when: pair(p + "months", ["bigger"]) }));
            rows.push(row(p + "month_max", "Most months counted", "number", "More months than this count as this many", { min: 1, max: 120, when: pair(p + "months", ["bigger", "more"]) }));
        }
        if (e === "gift") {
            rows.push(row("hc_gift_count", "Several gifts at once", "select", "What a gift of 5 subs drops",
                { options: opts([["more", "One marble per gift"], ["bigger", "One bigger marble"], ["ignore", "Makes no difference"]]) }));
        }
        if (e === "resub") {
            rows.push(row("hc_resub_total", "Total months subscribed", "select", "The sub badge already changes with the months. This can change the marble too.",
                { options: opts([["ignore", "Makes no difference"], ["grow", "A little bigger each month"], ["steps", "Steps you set"]]), redraw: true }));
            rows.push(row("hc_resub_total_size", "Bigger per month (%)", "number", "1 makes a 24 month resub about 23% bigger", { min: 0, max: 50, step: 0.1, when: pair("hc_resub_total", ["grow"]) }));
            rows.push(row("hc_resub_steps", "Steps", "hc_table", "From each number of months on", { max_rows: 8, when: pair("hc_resub_total", ["steps"]),
                columns: [{ label: "Months", kind: "number" }, { label: "Size ×", kind: "number" }, { label: "Weight ×", kind: "number" }, { label: "Picture", kind: "picture" }] }));
        }
        if (e !== "follow") {
            rows.push(row(p + "cap", "Most marbles per event", "number", "However big the event is, no more marbles than this", { min: 1, max: 200 }));
            rows.push(row(p + "break", ev.breakLabel, "number", "At this amount or more the cup always breaks. 0 is never.", { min: 0, step: "any", when: { hc_break: ON, hc_break_by: ["amount"] } }));
        }
        rows.push(row(p + "text", "Popup text", "text", "Only for " + ev.label.toLowerCase() + ". Empty uses the text in Name popup (Style).",
            { redraw: true, when: { hc_popup: ON } }));
        group(SETTINGS, ev.label, rows);
        OFF_WHEN[ev.label] = p + "on";
    });

    /* ----- The rest ----- */
    group(SETTINGS, "When full", [
        row("hc_full", "A full cup", "select", "What happens once the marbles reach the rim",
            { options: opts([["spill", "Spills over the rim"], ["empty", "Empties, and counts a full cup"], ["oldest", "Drops the oldest marbles"], ["stop", "Takes no more marbles"]]) }),
        row("hc_max_marbles", "Most marbles at once", "number", "Fewer is lighter on your computer. The oldest go first.", { min: 1, max: 400 }),
        row("hc_marble_minutes", "Remove marbles after (minutes)", "number", "0 keeps them", { min: 0, max: 10080 })
    ]);
    group(SETTINGS, "Breaking", [
        row("hc_break", "Big drops break the cup", "checkbox", "The cup cracks and bursts, marbles fly, and a new cup drops in", { redraw: true }),
        row("hc_break_by", "What breaks it", "select", "Set amounts are in each event's group (a tip of 100 by default)",
            { options: opts([["amount", "A set amount per event"], ["impact", "Weight and speed of the marble"]]), redraw: true, when: { hc_break: ON } }),
        row("hc_break_strength", "Weight × speed needed", "number", "Lower breaks sooner. 22 takes a heavy marble into a half full cup.", { min: 1, max: 500, when: { hc_break: ON, hc_break_by: ["impact"] } }),
        row("hc_break_min_fill", "Only when this full (%)", "number", "0 lets an empty cup break too", { min: 0, max: 100, when: { hc_break: ON } }),
        row("hc_blast", "Blast force (%)", "number", "How hard marbles and glass fly", { min: 10, max: 300, when: { hc_break: ON } }),
        row("hc_shards", "Pieces of glass", "number", "", { min: 8, max: 120, when: { hc_break: ON } }),
        row("hc_break_flash", "Flash", "checkbox", "A flash of light and a shockwave", { when: { hc_break: ON } }),
        row("hc_break_shake", "Shake", "checkbox", "The cup shakes for a moment", { when: { hc_break: ON } }),
        row("hc_after", "What stays", "select", "", { options: opts([["marble", "The marble that broke it lands in the new cup"], ["nothing", "Nothing, the new cup is empty"]]), when: { hc_break: ON } })
    ]);
    group(SETTINGS, "Fill goal", [
        row("hc_goal", "Show a goal line", "checkbox", "A line on the cup that marbles should reach", { redraw: true }),
        row("hc_goal_height", "Height (%)", "number", "0 is the bottom of the cup, 100 the rim", { min: 5, max: 100, when: { hc_goal: ON } }),
        row("hc_goal_label", "Label", "text", "", { when: { hc_goal: ON } }),
        row("hc_goal_color", "Color", "color", "", { when: { hc_goal: ON } }),
        row("hc_goal_party", "Celebrate", "checkbox", "Confetti when the line is reached", { when: { hc_goal: ON } }),
        row("hc_goal_then", "Then", "select", "", { options: opts([["nothing", "Keep the marbles"], ["empty", "Empty the cup"]]), when: { hc_goal: ON } })
    ]);
    group(SETTINGS, "Physics & limits", [
        row("hc_min_size", "Smallest marble (px)", "number", "No marble is smaller, whatever the event. Sized like Size (px): marbles grow and shrink with the cup.", { min: 10, max: 400 }),
        row("hc_max_size", "Largest marble (px)", "number", "No marble is bigger. Marbles too wide for the rim are made to fit.", { min: 10, max: 400 }),
        row("hc_gravity", "Gravity (%)", "number", "Lower floats, higher slams", { min: 10, max: 400 }),
        row("hc_bounce", "Bounce", "number", "0 lands flat, 0.45 is lively, 0.85 is rubber", { min: 0, max: 0.85, step: 0.05 }),
        row("hc_heavy_bounce", "Bounce of heavy marbles (×)", "number", "Multiplies Bounce for marbles of weight 8 and up", { min: 0, max: 3, step: 0.1 }),
        row("hc_friction", "Friction (%)", "number", "How fast rolling marbles come to rest", { min: 0, max: 100 }),
        row("hc_drop_gap", "Time between drops (ms)", "number", "A drop also waits until the one before is out of the way", { min: 0, max: 10000 }),
        row("hc_drop_from", "Drop from", "select", "", { options: opts([["center", "Above the middle"], ["random", "Anywhere across the rim"]]) }),
        row("hc_fps", "Frames per second", "select", "30 uses about half as much of your computer while marbles move. A still cup uses nothing.", { options: opts([["60", "60 (smooth)"], ["30", "30 (lighter)"]]) })
    ]);
    group(SETTINGS, "Template edges", [
        row("hc_side_walls", "Solid sides", "checkbox", "Marbles bounce off the left and right edge of the template"),
        row("hc_top_wall", "Solid top", "checkbox", "Marbles bounce off the top edge once they are in. The bottom is always open."),
        row("hc_wall_bounce", "Bounce off the edges", "number", "", { min: 0, max: 0.95, step: 0.05 })
    ]);
    group(SETTINGS, "Sound", [
        row("hc_drop_sound", "Landing sound", "checkbox", "A clink when a marble lands", { redraw: true }),
        row("hc_drop_file", "Landing sound file", "text", "A file like /assets/sounds/clink.mp3, or a link. Empty uses the built-in clink.", { when: { hc_drop_sound: ON } }),
        row("hc_drop_volume", "Landing volume (%)", "number", "", { min: 0, max: 100, when: { hc_drop_sound: ON } }),
        row("hc_break_sound", "Breaking sound", "checkbox", "Glass breaking when the cup bursts", { redraw: true }),
        row("hc_break_file", "Breaking sound file", "text", "A file like /assets/sounds/crash.mp3, or a link. Empty uses the built-in sound.", { when: { hc_break_sound: ON } }),
        row("hc_break_volume", "Breaking volume (%)", "number", "", { min: 0, max: 100, when: { hc_break_sound: ON } })
    ]);
    group(SETTINGS, "Saving", [
        row("hc_keep", "Keep marbles after a refresh", "checkbox", "The cup comes back as it was when the overlay reloads or you switch scenes", { redraw: true }),
        row("hc_reset_hours", "Start empty after (hours)", "number", "When nothing happened for this long, the next stream starts with an empty cup. 0 is never.", { min: 0, max: 720, when: { hc_keep: ON } })
    ]);

    group(GROUPS, "Cup", [
        row("hc_cup", "Cup", "hc_cup_picker", "", { redraw: true }),
        row("hc_tint", "Glass tint", "color", "Empty keeps the cup's own color", { when: { hc_cup: ["jar", "mug", "goblet", "bowl"] } }),
        row("hc_outline_color", "Outline color", "color", "Empty keeps the cup's own color", { when: { hc_cup: ["jar", "mug", "goblet", "bowl"] } }),
        row("hc_glass", "Glass strength (%)", "number", "0 is an outline only", { min: 0, max: 400, when: { hc_cup: ["jar", "mug", "goblet", "bowl"] } }),
        row("hc_outline_width", "Outline width", "number", "", { min: 0, max: 40, when: { hc_cup: ["jar", "mug", "goblet", "bowl"] } }),
        row("hc_custom_back", "Picture behind the marbles", "hc_asset", "The back of your cup", { when: { hc_cup: ["custom"] } }),
        row("hc_custom_front", "Picture in front of the marbles", "hc_asset", "See-through glass or just the outline, or the marbles are hidden", { when: { hc_cup: ["custom"] } }),
        row("hc_custom_shape", "Inside shape", "select", "The pink dashed line on the canvas. It isn't in the overlay.",
            { options: opts([["straight", "Straight"], ["tapered", "Narrow at the bottom"], ["jar", "Jar"], ["round", "Round"]]), when: { hc_cup: ["custom"] } }),
        row("hc_custom_width", "Inside width (%)", "number", "", { min: 10, max: 100, when: { hc_cup: ["custom"] } }),
        row("hc_custom_rim", "Rim, from the top (%)", "number", "", { min: 0, max: 90, when: { hc_cup: ["custom"] } }),
        row("hc_custom_floor", "Floor, from the bottom (%)", "number", "", { min: 0, max: 90, when: { hc_cup: ["custom"] } })
    ]);
    group(GROUPS, "Marble pictures", [
        row("hc_art", "Marbles show", "select", "The service's own picture is the cheermote, sub badge, reward icon, sticker or profile picture that came with the event. Used by every event set to “Same as the others”.", { options: PICTURE_OPTIONS, redraw: true }),
        row("hc_own_image", "My picture", "hc_picture", "Used where My own picture is chosen and the event has no picture of its own"),
        row("hc_no_media", "Alerts without an image", "select", "When marbles show the alert's own image but the alert has none",
            { options: opts([["twitch", "Show the service's own picture"], ["own", "Show my picture"], ["none", "Drop nothing"]]) }),
        row("hc_crop", "Alert images and own pictures", "select", "", { options: opts([["round", "Cut to a circle"], ["whole", "Show the whole picture"]]) }),
        row("hc_look", "Marble look", "select", "", { options: opts([["art", "Just the picture"], ["glass", "The picture inside a clear marble"]]) }),
        row("hc_tier_ring", "Ring for tier 2 and 3 subs", "checkbox", "Silver for tier 2, gold for tier 3"),
        row("hc_month_tag", "Months tag", "checkbox", "A small tag such as 6mo on subs paid for several months"),
        row("hc_animate", "Animate cheermotes and GIFs", "checkbox", "Plays them while a marble moves. Uses more of your computer.")
    ]);
    var POPUP = { hc_popup: ON };
    group(GROUPS, "Name popup", [
        row("hc_popup", "Show who it was", "checkbox", "A name pops up with each drop. The canvas shows a sample.", { redraw: true }),
        row("hc_popup_text", "Message", "text", "{username}, {amount} (“+100 bits”), {event} and {message}, the viewer's own words. Each event can have its own in its group.",
            { redraw: true, when: POPUP }),
        row("hc_popup_message_max", "Longest viewer message", "number", "Characters of {message} shown; longer ones end in …. 0 hides it.",
            { min: 0, max: 500, redraw: true, when: POPUP }),
        row("hc_popup_size", "Size (px)", "number", "On the stock cup (480 x 630). It grows and shrinks with the cup.", { min: 4, max: 400, redraw: true, when: POPUP }),
        row("hc_popup_lines", "Names at once", "number", "Earlier names move a line away from the cup; past this many the oldest goes.",
            { min: 1, max: 20, when: POPUP }),
        row("hc_popup_color", "Color", "color", "Empty uses the color under Text", { redraw: true, when: POPUP }),
        row("hc_popup_amount_color", "Amount color", "color", "For {amount}. Empty is the same as the rest.", { redraw: true, when: POPUP }),
        row("hc_popup_bg", "Background", "color", "A rounded box behind each name. Empty is none.", { redraw: true, when: POPUP }),
        row("hc_popup_place", "Place", "select", "", { options: opts([["above", "Above the cup"], ["middle", "Over the cup"], ["below", "Below the cup"]]),
            redraw: true, when: POPUP }),
        row("hc_popup_x", "Move right (px)", "number", "Negative moves left. On the stock cup, like Size.", { min: -4000, max: 4000, redraw: true, when: POPUP }),
        row("hc_popup_y", "Move down (px)", "number", "Negative moves up. On the stock cup, like Size.", { min: -4000, max: 4000, redraw: true, when: POPUP }),
        row("hc_popup_anim", "Animation", "select", "", { options: opts([["pop", "Pop"], ["slide", "Slide"], ["fade", "Fade"], ["zoom", "Zoom"],
            ["bounce", "Bounce"], ["none", "None"]]), when: POPUP }),
        row("hc_popup_dir", "Direction", "select", "Which way names move as they come and go",
            { options: opts([["up", "Up"], ["down", "Down"], ["left", "Left"], ["right", "Right"]]), when: { hc_popup: ON, hc_popup_anim: ["pop", "slide", "fade", "zoom", "bounce"] } }),
        row("hc_popup_seconds", "For (seconds)", "number", "", { min: 0.5, max: 30, step: 0.5, when: POPUP })
    ]);
    group(GROUPS, "Counters", [
        row("hc_show_count", "Count the marbles", "checkbox", "A line under the cup", { redraw: true }),
        row("hc_count_text", "Marble counter", "text", "{count} in the cup now, {total} dropped so far", { when: { hc_show_count: ON } }),
        row("hc_show_filled", "Count full cups", "checkbox", "", { redraw: true }),
        row("hc_filled_text", "Full cups counter", "text", "{filled}", { when: { hc_show_filled: ON } }),
        row("hc_show_broken", "Count broken cups", "checkbox", "", { redraw: true }),
        row("hc_broken_text", "Broken cups counter", "text", "{broken}", { when: { hc_show_broken: ON } })
    ]);

    function pair(key, values) { var o = {}; o[key] = values; return o; }

    /* ----- Controls ----- */

    function node(tag, cls, text) {
        var n = root.document.createElement(tag);
        if (cls) { n.className = cls; }
        if (text) { n.textContent = text; }
        return n;
    }

    var PICTURE_NAMES = [["bronze", "Bronze coin"], ["silver", "Silver coin"], ["gold", "Gold coin"], ["heart", "Heart"], ["star", "Star"],
        ["gift", "Gift"], ["crown", "Crown"], ["flame", "Flame"], ["raid", "Raid"], ["points", "Points"], ["train", "Train"]];

    /* Bundled marbles, the pictures in your assets, or any link. "" is the usual picture. */
    function pictureControl(current, onChange, deps, blank) {
        var wrap = node("div", "ss-hc-picture"), sel = node("select"), own = node("input");
        var cur = String(current || ""), known = cur === "";
        function add(parent, value, label) {
            var o = node("option", "", label);
            o.value = value;
            if (value === cur) { o.selected = true; known = true; }
            parent.appendChild(o);
        }
        add(sel, "", blank || "(usual picture)");
        var built = node("optgroup");
        built.label = "Mycelian";
        PICTURE_NAMES.forEach(function (p) { add(built, p[0], p[1]); });
        sel.appendChild(built);
        var files = deps.images();
        if (files.length) {
            var mine = node("optgroup");
            mine.label = "Your assets";
            files.forEach(function (f) { add(mine, f.url, f.rel_path || f.name); });
            sel.appendChild(mine);
        }
        add(sel, "__link__", "Another file or link…");
        own.type = "text";
        own.placeholder = "/assets/… or https://…";
        own.value = known ? "" : cur;
        own.hidden = known;
        if (!known) { sel.value = "__link__"; }
        sel.addEventListener("change", function () {
            own.hidden = sel.value !== "__link__";
            if (sel.value === "__link__") { own.focus(); } else { onChange(sel.value); }
        });
        own.addEventListener("change", function () { onChange(own.value.trim()); });
        wrap.appendChild(sel);
        wrap.appendChild(own);
        return wrap;
    }

    /* A table setting: one row of boxes per line of its text. */
    function tableControl(entry, current, onChange, deps) {
        var wrap = node("div", "ss-hc-table");
        var rows = HC.parseRows(current);
        if (entry.fixed) {
            rows = entry.fixed.map(function (f) {
                return rows.filter(function (r) { return r[0].toLowerCase() === f[0]; })[0] || [f[0]];
            });
        }
        function save() {
            onChange(rows.filter(function (r) { return r.some(function (c) { return c; }); }).map(function (r) {
                return entry.columns.map(function (c, i) { return r[i] || ""; }).join(" | ").trim();
            }).join("\n"));
        }
        function draw() {
            wrap.textContent = "";
            rows.forEach(function (r, ri) {
                var card = node("div", "ss-hc-table__row");
                entry.columns.forEach(function (col, ci) {
                    if (col.kind === "fixed") {
                        card.appendChild(node("div", "ss-hc-table__name", entry.fixed[ri][1]));
                        return;
                    }
                    var cell = node("label", "ss-hc-table__cell ss-hc-table__cell--" + col.kind);
                    cell.appendChild(node("span", "", col.label));
                    if (col.kind === "picture") {
                        cell.appendChild(pictureControl(r[ci], function (v) { r[ci] = v; save(); }, deps));
                    } else {
                        var box = node("input");
                        box.type = "number";
                        box.min = 0;
                        box.step = "any";
                        box.value = r[ci] || "";
                        box.addEventListener("change", function () { r[ci] = box.value; save(); });
                        cell.appendChild(box);
                    }
                    card.appendChild(cell);
                });
                if (!entry.fixed) {
                    var rm = node("button", "ss-btn ss-btn--ghost ss-hc-table__remove", "✕");
                    rm.type = "button";
                    rm.setAttribute("aria-label", "Remove this row");
                    rm.addEventListener("click", function () { rows.splice(ri, 1); save(); draw(); });
                    card.appendChild(rm);
                }
                wrap.appendChild(card);
            });
            if (!entry.fixed && rows.length < (entry.max_rows || 6)) {
                var add = node("button", "ss-btn ss-btn--ghost", "+ Add a row");
                add.type = "button";
                add.addEventListener("click", function () { rows.push(entry.columns.map(function () { return ""; })); draw(); });
                wrap.appendChild(add);
            }
        }
        draw();
        return wrap;
    }

    var CUP_NAMES = [["jar", "Jar"], ["mug", "Mug"], ["goblet", "Trophy"], ["bowl", "Bowl"], ["custom", "My own"]];

    function cupPicker(current, onChange, props) {
        var wrap = node("div", "ss-hc-cups");
        CUP_NAMES.forEach(function (c) {
            var b = node("button", "ss-hc-cup");
            b.type = "button";
            b.setAttribute("aria-pressed", String(c[0] === (current || "jar")));
            if (c[0] === "custom") { b.appendChild(node("span", "ss-hc-cup__plus", "+")); } else {
                var pic = HC.cupThumb(c[0], 52, 60, props);
                if (pic) { b.appendChild(pic); }
            }
            b.appendChild(node("span", "", c[1]));
            b.addEventListener("click", function () { onChange(c[0]); });
            wrap.appendChild(b);
        });
        return wrap;
    }

    /* deps: {images() -> [{url, name, rel_path}], imagePicker(value, onChange), props} */
    var CONTROLS = {
        hc_picture: function (entry, current, onChange, deps) { return pictureControl(current, onChange, deps); },
        hc_asset: function (entry, current, onChange, deps) { return deps.imagePicker(current || "", onChange); },
        hc_table: tableControl,
        hc_cup_picker: function (entry, current, onChange, deps) { return cupPicker(current, onChange, deps.props); }
    };

    /* What a group shows above its fields: the sources group has All on and All off. */
    function groupHead(name, setAll) {
        if (name !== SOURCES) { return null; }
        var wrap = node("div", "ss-hc-all");
        [["All on", true], ["All off", false]].forEach(function (x) {
            var b = node("button", "ss-btn ss-btn--ghost", x[0]);
            b.type = "button";
            b.addEventListener("click", function () { setAll(HC.EVENTS.map(function (e) { return "hc_" + e + "_on"; }), x[1]); });
            wrap.appendChild(b);
        });
        return wrap;
    }

    root.SporeHypeCupEditor = {
        SCHEMA: SCHEMA, SETTINGS: SETTINGS, GROUPS: GROUPS, OFF_WHEN: OFF_WHEN, CONTROLS: CONTROLS, groupHead: groupHead
    };
}(typeof window !== "undefined" ? window : this));
