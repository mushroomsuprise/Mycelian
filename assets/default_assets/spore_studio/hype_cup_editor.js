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
            rows.push(row(p + "break", ev.breakLabel, "number", "At this amount or more the cup always breaks (Hit points by value: it takes all the HP). 0 is never.",
                { min: 0, step: "any", when: { hc_break: ON, hc_break_by: ["amount", "hp"] } }));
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
        row("hc_marble_minutes", "Remove marbles after (minutes)", "number", "0 keeps them", { min: 0, max: 10080 }),
        row("hc_spill", "Knocked out of the cup (%)", "number", "How many marbles a quake, launch, flip or shockwave may throw out of the cup. 0 keeps every marble in.", { min: 0, max: 100 })
    ]);
    var HITS = ["impact", "weight"];
    group(SETTINGS, "Durability", [
        row("hc_break", "The cup can break", "checkbox", "Off: an unbreakable cup. Nothing cracks or breaks it, and smashes do nothing.", { redraw: true }),
        row("hc_break_by", "What breaks it", "select", "",
            { options: opts([["amount", "A big alert (a set amount per event)"], ["impact", "A hard hit (weight × speed)"], ["weight", "A heavy marble (its weight)"],
                ["hp", "Hit points: every marble does damage"]]), redraw: true, when: { hc_break: ON } }),
        row("hc_break_strength", "Weight × speed that breaks it", "number", "Lower breaks sooner. 22 takes a heavy marble that falls fast.", { min: 0.1, max: 500, step: "any", when: { hc_break: ON, hc_break_by: ["impact"] } }),
        row("hc_break_weight", "Weight that breaks it", "number", "A marble at least this heavy breaks the cup when it lands", { min: 0.05, max: 500, step: "any", when: { hc_break: ON, hc_break_by: ["weight"] } }),
        row("hc_crack_strength", "Weight × speed that cracks it", "number", "A lighter hit than that cracks the glass. 0: no cracks.", { min: 0, max: 500, step: "any", when: { hc_break: ON, hc_break_by: ["impact"] } }),
        row("hc_crack_weight", "Weight that cracks it", "number", "A lighter marble than that cracks the glass. 0: no cracks.", { min: 0, max: 500, step: "any", when: { hc_break: ON, hc_break_by: ["weight"] } }),
        row("hc_cracks_to_break", "Cracks that break it", "number", "0: cracks only show, and only a big enough hit breaks it", { min: 0, max: 500, when: { hc_break: ON, hc_break_by: HITS } }),
        row("hc_hp", "Hit points", "number", "A normal marble does about 10", { min: 1, max: 10000000, when: { hc_break: ON, hc_break_by: ["hp"] } }),
        row("hc_hp_damage", "Damage by", "select", "Value: an alert's amount against its Breaks the cup at amount (in each event's group)",
            { options: opts([["impact", "Weight × speed"], ["weight", "Weight"], ["marble", "The same for every marble"], ["value", "The alert's value"]]), when: { hc_break: ON, hc_break_by: ["hp"] } }),
        row("hc_hp_bar", "HP bar", "select", "", { options: opts([["below", "Under the cup"], ["above", "Over the rim"], ["off", "None"]]), redraw: true, when: { hc_break: ON, hc_break_by: ["hp"] } }),
        row("hc_hp_numbers", "Damage numbers", "checkbox", "Each hit shows how much it took", { when: { hc_break: ON, hc_break_by: ["hp"] } }),
        row("hc_heal", "Repairs (% per minute)", "number", "Cracks close and hit points come back over time. 0: the damage stays until the cup breaks.",
            { min: 0, max: 100, step: "any", when: { hc_break: ON, hc_break_by: ["impact", "weight", "hp"] } }),
        row("hc_damage_keep", "Damage stays after a refresh", "checkbox", "With Keep marbles after a refresh (Saving)", { when: { hc_break: ON } }),
        row("hc_break_min_fill", "Only when this full (%)", "number", "0 lets an empty cup break too", { min: 0, max: 100, when: { hc_break: ON } }),
        row("hc_blast", "Blast force (%)", "number", "How hard marbles and glass fly", { min: 10, max: 300, when: { hc_break: ON } }),
        row("hc_shards", "Pieces of glass", "number", "", { min: 8, max: 120, when: { hc_break: ON } }),
        row("hc_break_flash", "Flash", "checkbox", "A flash of light and a shockwave", { when: { hc_break: ON } }),
        row("hc_break_shake", "Shake", "checkbox", "The cup shakes for a moment", { when: { hc_break: ON } }),
        row("hc_after", "What stays", "select", "", { options: opts([["marble", "The marble that broke it lands in the new cup"], ["nothing", "Nothing, the new cup is empty"]]), when: { hc_break: ON } })
    ]);
    group(SETTINGS, "Channel point actions", [
        row("hc_rewards", "Rewards", "hc_rewards", "When a viewer redeems one of these rewards the cup does its action, even with channel points off under What drops marbles."),
        row("hc_reward_text", "Popup when used", "text", "{username} and {reward}. Empty shows nothing.", { when: { hc_popup: ON } }),
        row("hc_smash_stamp", "Stamp on the cup", "checkbox", "A smash slams a stamp onto the middle of the cup, wherever the cup is", { redraw: true }),
        row("hc_smash_text", "Stamp text", "text", "{username} and {reward}. Without a name, a last “by” is left out.", { when: { hc_smash_stamp: ON } }),
        row("hc_smash_color", "Stamp color", "color", "", { when: { hc_smash_stamp: ON } }),
        row("hc_smash_slowmo", "Smash in slow motion", "checkbox", "The moment of the hit plays slowly")
    ]);
    group(SETTINGS, "Modifiers", [
        row("hc_mods", "Modifiers", "hc_mods", "If this, then that, for marbles: what an alert's marbles do when it meets the conditions. Try each with the preview's Modifiers buttons.")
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
        row("hc_friction", "Friction (%)", "number", "How fast rolling marbles come to rest", { min: 0, max: 100 }),
        row("hc_drop_gap", "Time between drops (ms)", "number", "A drop also waits until the one before is out of the way", { min: 0, max: 10000 }),
        row("hc_drop_from", "Drop from", "select", "", { options: opts([["center", "Above the middle"], ["random", "Anywhere across the rim"]]) }),
        row("hc_fps", "Frames per second", "select", "30 uses about half as much of your computer while marbles move. A still cup uses nothing.", { options: opts([["60", "60 (smooth)"], ["30", "30 (lighter)"]]) })
    ]);
    group(SETTINGS, "Bounciness", [
        row("hc_bounce", "Bounce (weight 1)", "number", "How much speed a marble of weight 1 keeps when it bounces. 0 lands flat, 0.45 is lively, 0.85 is rubber.",
            { min: 0, max: 0.85, step: 0.05 }),
        row("hc_bounce_light", "Light marbles bounce (×)", "number", "Multiplies Bounce for the lightest marbles. 1.6 makes them hop around; 1 is the same as weight 1.",
            { min: 0, max: 3, step: 0.1 }),
        row("hc_bounce_heavy", "Heavy marbles bounce (×)", "number", "Multiplies Bounce for the heaviest marbles. 0.5 makes them land with a thud.",
            { min: 0, max: 3, step: 0.1 }),
        row("hc_weight_light", "Lightest at weight", "number", "Marbles this light or lighter get the full light bounce. Weights in between blend.",
            { min: 0.05, max: 0.99, step: 0.05 }),
        row("hc_weight_heavy", "Heaviest at weight", "number", "Marbles this heavy or heavier get the full heavy bounce and impact.",
            { min: 1.1, max: 500, step: 0.5 }),
        row("hc_impact", "Impact of heavy marbles (%)", "number", "Where a heavy marble lands it shoves the marbles around it. 0 is off, 300 is a bowling ball.",
            { min: 0, max: 300 }),
        row("hc_impact_shake", "Heavy landings shake the cup", "checkbox", "A short wobble, bigger for a harder hit"),
        row("hc_impact_dust", "Dust where heavy marbles land", "checkbox", "A puff that rolls out from the landing")
    ]);
    group(SETTINGS, "Template edges", [
        row("hc_side_walls", "Solid sides", "checkbox", "Marbles bounce off the left and right edge of the template"),
        row("hc_top_wall", "Solid top", "checkbox", "Marbles bounce off the top edge once they are in. The bottom is always open."),
        row("hc_wall_bounce", "Bounce off the edges", "number", "", { min: 0, max: 0.95, step: 0.05 })
    ]);
    group(SETTINGS, "Sound", [
        row("hc_drop_sound", "Landing sound", "checkbox", "A clink when a marble lands", { redraw: true }),
        row("hc_drop_file", "Landing sound file", "hc_sound", "A sound from your assets, another file like /assets/sounds/clink.mp3, or a link", { when: { hc_drop_sound: ON } }),
        row("hc_drop_volume", "Landing volume (%)", "number", "", { min: 0, max: 100, when: { hc_drop_sound: ON } }),
        row("hc_break_sound", "Breaking sound", "checkbox", "Glass breaking when the cup bursts", { redraw: true }),
        row("hc_break_file", "Breaking sound file", "hc_sound", "A sound from your assets, another file like /assets/sounds/crash.mp3, or a link", { when: { hc_break_sound: ON } }),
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

    /* The template's sounds, or any file or link, with a button to hear it. "" is the built-in one.
       builtIn: {name, play(volume)}; volume(): 0 to 100. */
    var heard = null;   // what Play started, so pressing it again doesn't pile up
    function soundControl(current, onChange, deps, builtIn, volume) {
        var wrap = node("div", "ss-hc-picture"), line = node("div", "ss-hc-sound"), sel = node("select"), own = node("input");
        var play = node("button", "ss-btn ss-btn--ghost", "Play"), note = node("p", "ss-hc-note");
        var cur = String(current || ""), known = cur === "";
        function plain(url) { try { return decodeURIComponent(url); } catch (e) { return url; } }
        function add(parent, value, label) {
            var o = node("option", "", label);
            o.value = value;
            if (plain(value) === plain(cur)) { o.selected = true; known = true; }
            parent.appendChild(o);
        }
        function say(text) { note.textContent = text; note.hidden = !text; }
        add(sel, "", "(" + builtIn.name + ")");
        var files = deps && deps.sounds ? deps.sounds() : [];
        if (files.length) {
            var mine = node("optgroup");
            mine.label = "Your assets";
            files.forEach(function (f) { add(mine, f.url, f.rel_path || f.name); });
            sel.appendChild(mine);
        }
        add(sel, "__link__", "Another file or link…");
        own.type = "text";
        own.placeholder = "/assets/… or https://…";
        own.setAttribute("aria-label", "File or link");
        own.value = known ? "" : cur;
        own.hidden = known;
        if (!known) { sel.value = "__link__"; }
        sel.addEventListener("change", function () {
            own.hidden = sel.value !== "__link__";
            say("");
            if (sel.value === "__link__") { own.focus(); } else { onChange(sel.value); }
        });
        own.addEventListener("change", function () { say(""); onChange(own.value.trim()); });
        play.type = "button";
        play.title = "Hear this sound at its volume";
        play.setAttribute("aria-label", "Play this sound");
        play.addEventListener("click", function () {
            var url = sel.value === "__link__" ? own.value.trim() : sel.value, loud = Math.max(0, Math.min(100, Number(volume()) || 0));
            if (heard && heard.pause) { heard.pause(); }
            heard = null;
            say(loud ? "" : "The volume is 0.");
            if (!url) { builtIn.play(loud); return; }
            var mineNow = heard = HC.INNER.playFile(url, loud, function () {
                if (heard === mineNow) { say("This sound can't be played. Check the file or the link."); }
            });
        });
        note.setAttribute("role", "status");
        say("");
        line.appendChild(sel);
        line.appendChild(play);
        wrap.appendChild(line);
        wrap.appendChild(own);
        wrap.appendChild(note);
        return wrap;
    }

    var CLINK = { name: "built-in clink", play: function (v) { HC.INNER.clink(v, 0); } };
    var CRASH = { name: "built-in glass", play: function (v) { HC.INNER.crash(v); } };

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

    /* ----- Channel point rewards: one card per reward ----- */

    var ACTIONS = [["shake", "Shake the cup"], ["quake", "Earthquake"], ["smash", "Smash the cup"], ["launch", "Launch the marbles"],
        ["float", "Low gravity"], ["slowmo", "Slow motion"], ["drop", "Drop small marbles"], ["empty", "Empty the cup"],
        ["break", "Break the cup (heavy coin)"], ["damage", "Damage the cup"], ["repair", "Repair the cup"], ["mod", "Run modifiers"]];
    /* What the amount box means for an action: [label, placeholder]. */
    var AMOUNTS = { shake: ["Strength (1 to 3)", "1"], quake: ["Seconds", "3"], launch: ["Power (%)", "100"], float: ["Seconds", "5"],
        slowmo: ["Seconds", "3"], drop: ["Marbles", "30"], damage: ["Damage (% of the cup)", "10"], repair: ["Repair (% of the cup)", "100"] };
    var STYLES = [["random", "Surprise me"], ["wreck", "Wrecking ball"], ["hammer", "Giant hammer"], ["lightning", "Lightning strike"]];
    var COLS = 7; // title | id | action | option | amount | cooldown | also drop

    /* The channel's rewards, asked for once per editor: [{id, title, cost}]. */
    var rewards = { list: null, status: "", waiting: [] };
    function loadRewards(done) {
        if (rewards.list) { done(); return; }
        rewards.waiting.push(done);
        if (rewards.waiting.length > 1) { return; }
        function finish(list, status) {
            rewards.list = list;
            rewards.status = status;
            var w = rewards.waiting;
            rewards.waiting = [];
            w.forEach(function (fn) { fn(); });
        }
        if (!root.fetch) { finish([], "error"); return; }
        root.fetch("/api/spore-studio/point-rewards").then(function (r) { return r.json(); }).then(function (d) {
            finish(Array.isArray(d && d.rewards) ? d.rewards : [], (d && d.status) || "error");
        }, function () { finish([], "error"); });
    }

    function select(pairs, value, onChange) {
        var sel = node("select");
        pairs.forEach(function (p) {
            var o = node("option", "", p[1]);
            o.value = p[0];
            if (p[0] === value) { o.selected = true; }
            sel.appendChild(o);
        });
        sel.addEventListener("change", function () { onChange(sel.value); });
        return sel;
    }

    function cell(label, control, kind) {
        var c = node("label", "ss-hc-table__cell" + (kind ? " ss-hc-table__cell--" + kind : ""));
        c.appendChild(node("span", "", label));
        c.appendChild(control);
        return c;
    }

    /* Names of the block's modifiers, for "Run a modifier". */
    function modNames(props) {
        var M = root.SporeHypeCupMods;
        return M && M.parse ? M.parse(props && props.hc_mods).map(function (m) { return m.name; }).filter(Boolean) : [];
    }

    function rewardRows(text) {
        return HC.parseRows(text).map(function (r) { while (r.length < COLS) { r.push(""); } return r; });
    }

    function rewardText(rows) {
        return rows.filter(function (r) { return r[0]; }).map(function (r) {
            return r.slice(0, COLS).map(function (c) { return String(c || "").replace(/\|/g, "/").replace(/[\r\n]+/g, " ").trim(); }).join(" | ").trim();
        }).join("\n");
    }

    /* Rewards name their modifiers: the ones that run modifier ``mi`` of ``before`` get its new name. */
    function renameInRewards(rows, before, mi, name) {
        rows.forEach(function (r) {
            if (r[2] !== "mod") { return; }
            var at = HC.findMods(r[3], before);
            if (at.indexOf(mi) >= 0) { r[3] = at.map(function (i) { return i === mi ? name : before[i]; }).join(", "); }
        });
    }

    /* Rewards that run a modifier by a name no modifier has: [{reward, modifier}]. */
    function lostModifiers(props) {
        var names = modNames(props), lost = [];
        rewardRows(props && props.hc_rewards).forEach(function (r) {
            if (r[2] !== "mod") { return; }
            var left = "," + clean(r[3]) + ",";
            HC.findMods(r[3], names).map(function (i) { return "," + clean(names[i]) + ","; })
                .sort(function (a, b) { return b.length - a.length; })
                .forEach(function (n) { left = left.replace(n, ","); });
            left.split(",").forEach(function (part) {
                if (!part) { return; }
                var asTyped = String(r[3]).split(",").map(function (p) { return p.trim(); })
                    .filter(function (p) { return p.toLowerCase() === part; })[0];
                lost.push({ reward: r[0], modifier: asTyped || part });
            });
        });
        return lost;
    }

    function clean(text) {
        return String(text || "").replace(/\|/g, "/").split(",").map(function (p) { return p.trim().toLowerCase(); }).join(",");
    }

    /* The Rewards list on screen: it shows modifier names, which change under Modifiers. */
    var rewardView = null;

    function rewardControl(entry, current, onChange, deps) {
        var wrap = node("div", "ss-hc-table");
        var rows = rewardRows(current), chips = [];
        function save() { onChange(rewardText(rows)); }
        function rewardPicker(r) {
            var box = node("div", "ss-hc-picture"), list = rewards.list || [], typed = node("input");
            var pairs = [["", list.length ? "(pick a reward)" : "(type its title below)"]];
            var known = false;
            list.forEach(function (w) {
                var id = String(w.id || ""), on = r[1] ? r[1] === id : (r[0] && r[0].toLowerCase() === String(w.title || "").toLowerCase());
                if (on) { known = true; r[1] = id; }
                pairs.push(["id:" + id, String(w.title || id) + (w.cost ? " (" + Number(w.cost).toLocaleString() + ")" : "")]);
            });
            pairs.push(["__type__", "Type a title…"]);
            var value = known ? "id:" + r[1] : (r[0] ? "__type__" : "");
            var sel = select(pairs, value, function (v) {
                typed.hidden = v !== "__type__";
                if (v.indexOf("id:") === 0) {
                    var w = list.filter(function (x) { return "id:" + String(x.id) === v; })[0];
                    r[0] = String(w.title || "");
                    r[1] = String(w.id || "");
                    save();
                } else if (v === "__type__") { r[1] = ""; typed.focus(); }
            });
            typed.type = "text";
            typed.placeholder = "The reward's title, as on Twitch";
            typed.value = known ? "" : r[0];
            typed.hidden = value !== "__type__" && !!list.length;
            typed.addEventListener("change", function () { r[0] = typed.value.trim(); r[1] = ""; save(); });
            box.appendChild(sel);
            box.appendChild(typed);
            return box;
        }
        /* Modifier names as chips: a reward can run several on one marble. */
        function modPicker(r) {
            var names = modNames(deps.props), box = node("div", "ss-hc-kinds");
            var on = HC.findMods(r[3], names);
            lostModifiers({ hc_mods: deps.props && deps.props.hc_mods, hc_rewards: rewardText([r]) }).forEach(function (lost) {
                box.appendChild(node("p", "ss-hc-note", "“" + lost.modifier + "” doesn't exist any more. Pick what this reward should run."));
            });
            if (!names.length) { box.appendChild(node("p", "ss-hc-note", "Add modifiers first (Modifiers)")); }
            names.forEach(function (n, i) {
                var chip = node("button", "ss-hc-kind", n);
                chip.type = "button";
                chip.setAttribute("aria-pressed", String(on.indexOf(i) >= 0));
                chip.addEventListener("click", function () {
                    var at = on.indexOf(i);
                    if (at >= 0) { on.splice(at, 1); } else { on.push(i); }
                    chip.setAttribute("aria-pressed", String(at < 0));
                    box.querySelectorAll(".ss-hc-note").forEach(function (n) { n.remove(); });  // what is saved now exists
                    r[3] = on.map(function (x) { return names[x]; }).join(", ");
                    save();
                });
                chips.push({ at: i, names: names, node: chip });
                box.appendChild(chip);
            });
            return box;
        }
        function draw() {
            wrap.textContent = "";
            chips = [];
            rows.forEach(function (r, ri) {
                var card = node("div", "ss-hc-table__row"), action = r[2] || "shake";
                card.appendChild(cell("Reward", rewardPicker(r), "wide"));
                card.appendChild(cell("Does", select(ACTIONS, action, function (v) { r[2] = v; r[3] = ""; r[4] = ""; save(); draw(); }), "wide"));
                if (action === "smash") {
                    card.appendChild(cell("Style", select(STYLES, r[3] || "random", function (v) { r[3] = v; save(); }), "wide"));
                }
                if (action === "damage") {
                    card.appendChild(cell("When it breaks", select(STYLES.concat([["coin", "Heavy coin"]]), r[3] || "random", function (v) { r[3] = v; save(); }), "wide"));
                }
                if (action === "mod") { card.appendChild(cell("Modifiers (one marble gets them all)", modPicker(r), "wide")); }
                if (AMOUNTS[action]) {
                    var amount = node("input");
                    amount.type = "number";
                    amount.min = 0;
                    amount.step = "any";
                    amount.placeholder = AMOUNTS[action][1];
                    amount.value = r[4];
                    amount.addEventListener("change", function () { r[4] = amount.value; save(); });
                    card.appendChild(cell(AMOUNTS[action][0], amount));
                }
                var cool = node("input");
                cool.type = "number";
                cool.min = 0;
                cool.step = "any";
                cool.placeholder = "0";
                cool.value = r[5];
                cool.addEventListener("change", function () { r[5] = cool.value; save(); });
                card.appendChild(cell("Cooldown (s)", cool));
                var drop = node("input"), dropCell = node("label", "ss-hc-table__cell ss-hc-table__cell--check");
                drop.type = "checkbox";
                drop.checked = /^(yes|true|on|1)$/i.test(r[6]);
                drop.addEventListener("change", function () { r[6] = drop.checked ? "yes" : ""; save(); });
                dropCell.appendChild(drop);
                dropCell.appendChild(node("span", "", "Also drop its marble (when channel points drop marbles)"));
                card.appendChild(dropCell);
                var rm = node("button", "ss-btn ss-btn--ghost ss-hc-table__remove", "✕");
                rm.type = "button";
                rm.setAttribute("aria-label", "Remove this reward");
                rm.addEventListener("click", function () { rows.splice(ri, 1); save(); draw(); });
                card.appendChild(rm);
                wrap.appendChild(card);
            });
            if (rewards.list && rewards.status !== "ok") {
                wrap.appendChild(node("p", "ss-hc-note", rewards.status === "not_unlocked"
                    ? "This channel has no channel points yet. You can still type a reward's title."
                    : "Connect Twitch to pick from your rewards. You can type a reward's title instead."));
            }
            var add = node("button", "ss-btn ss-btn--ghost", "+ Add a reward");
            add.type = "button";
            add.addEventListener("click", function () { var r = ["", "", "smash", "random", "", "", ""]; rows.push(r); draw(); });
            wrap.appendChild(add);
        }
        draw();
        rewardView = {
            props: deps.props,
            redraw: draw,
            /* In place: a click on a chip may be what ended the typing. */
            rename: function (before, mi, name) {
                renameInRewards(rows, before, mi, name);
                chips.forEach(function (c) { if (c.at === mi) { c.names[mi] = name; c.node.textContent = name; } });
            }
        };
        loadRewards(function () { if (wrap.isConnected !== false) { draw(); } });
        return wrap;
    }

    /* ----- Modifiers: a card per if/then rule ----- */

    /* A select with option groups: groups [[label, [[value, text], …]], …]. */
    function groupedSelect(groups, value, onChange) {
        var sel = node("select");
        groups.forEach(function (g) {
            var box = node("optgroup");
            box.label = g[0];
            g[1].forEach(function (p) {
                var o = node("option", "", p[1]);
                o.value = p[0];
                if (p[0] === value) { o.selected = true; }
                box.appendChild(o);
            });
            sel.appendChild(box);
        });
        sel.addEventListener("change", function () { onChange(sel.value); });
        return sel;
    }

    function smallButton(text, label, onClick) {
        var b = node("button", "ss-btn ss-btn--ghost ss-hc-mod__btn", text);
        b.type = "button";
        if (label) { b.setAttribute("aria-label", label); b.title = label; }
        b.addEventListener("click", onClick);
        return b;
    }

    /* The inputs for a condition's or an effect's settings; changes go into row[spec.k]. */
    function argCells(M, specs, row, save, redraw, deps) {
        var out = [];
        (specs || []).forEach(function (spec) {
            if (spec.show && Object.keys(spec.show).some(function (k) { return spec.show[k].indexOf(String(row[k])) < 0; })) { return; }
            var input;
            if (spec.t === "select") {
                input = select(spec.o, String(row[spec.k]), function (v) { row[spec.k] = v; save(); redraw(); });
            } else if (spec.t === "kinds") {
                input = node("div", "ss-hc-kinds");
                var on = String(row[spec.k] || "").split(",").map(function (x) { return x.trim(); }).filter(Boolean);
                M.KIND_NAMES.forEach(function (kind) {
                    var chip = node("button", "ss-hc-kind", kind[1]);
                    chip.type = "button";
                    chip.setAttribute("aria-pressed", String(on.indexOf(kind[0]) >= 0));
                    chip.addEventListener("click", function () {
                        var at = on.indexOf(kind[0]);
                        if (at >= 0) { on.splice(at, 1); } else { on.push(kind[0]); }
                        row[spec.k] = on.join(", ");
                        save();
                        redraw();
                    });
                    input.appendChild(chip);
                });
            } else if (spec.t === "sound") {
                input = soundControl(row[spec.k], function (v) { row[spec.k] = v; save(); }, deps, CLINK, function () { return row.v; });
            } else {
                input = node("input");
                input.type = spec.t === "number" ? "number" : (spec.t === "color" ? "color" : "text");
                if (spec.t === "number") {
                    input.step = "any";
                    if (spec.min !== undefined) { input.min = spec.min; }
                    if (spec.max !== undefined) { input.max = spec.max; }
                }
                input.value = row[spec.k] === undefined ? "" : String(row[spec.k]);
                input.addEventListener("change", function () { row[spec.k] = spec.t === "number" ? Number(input.value) : input.value; save(); });
            }
            out.push(cell(spec.label, input, spec.t === "kinds" || spec.t === "text" || spec.t === "sound" ? "wide" : ""));
        });
        return out;
    }

    function modsControl(entry, current, onChange, deps) {
        var M = root.SporeHypeCupMods, wrap = node("div", "ss-hc-mods");
        if (!M) { wrap.appendChild(node("p", "ss-hc-note", "Modifiers did not load. Reload the editor.")); return wrap; }
        var list = M.parse(current), open = [];   // open: the unfolded modifiers
        function save() { onChange(M.serialize(list)); }
        /* A name no other modifier has (rewards find them by it). */
        function freeName(name, but) {
            return M.freeName(name.slice(0, 60), list.filter(function (m) { return m !== but; }).map(function (m) { return m.name; }));
        }
        function shownRewards() { return rewardView && deps && rewardView.props === deps.props ? rewardView : null; }
        /* Modifiers added, moved or taken away: the Rewards list offers them by name. */
        function relist() {
            save();
            draw();
            if (shownRewards()) { rewardView.redraw(); }
        }
        function rename(mod, mi, name) {
            var before = list.map(function (m) { return m.name; });
            mod.name = name;
            if (deps && deps.props && deps.props.hc_rewards) {
                var rows = rewardRows(deps.props.hc_rewards);
                renameInRewards(rows, before, mi, name);
                deps.props.hc_rewards = rewardText(rows);
            }
            save();
            if (shownRewards()) { rewardView.rename(before, mi, name); }
        }
        var condPairs = Object.keys(M.CONDITIONS).map(function (id) { return [id, M.CONDITIONS[id].label]; });
        function effectGroups(moment) {
            return M.EFFECT_GROUPS.map(function (g) {
                return [g, Object.keys(M.EFFECTS).filter(function (id) {
                    var e = M.EFFECTS[id];
                    return e.group === g && (!e.at || e.at.indexOf(moment) >= 0) && !(e.never && e.never.indexOf(moment) >= 0);
                }).map(function (id) { return [id, M.EFFECTS[id].label]; })];
            }).filter(function (g) { return g[1].length; });
        }
        function section(title) {
            var s = node("div", "ss-hc-mod__part");
            s.appendChild(node("div", "ss-hc-mod__title", title));
            return s;
        }
        function line(parts, onRemove, label) {
            var l = node("div", "ss-hc-table__row ss-hc-mod__line");
            parts.forEach(function (p) { l.appendChild(p); });
            l.appendChild(smallButton("✕", label, onRemove));
            return l;
        }
        function card(mod, mi) {
            var c = node("div", "ss-hc-mod" + (mod.on ? "" : " ss-hc-mod--off")), unfolded = open.indexOf(mod) >= 0;
            var head = node("div", "ss-hc-mod__head");
            var on = node("input");
            on.type = "checkbox";
            on.checked = mod.on;
            on.setAttribute("aria-label", "Use this modifier");
            on.addEventListener("change", function () { mod.on = on.checked; save(); draw(); });
            var name = node("input", "ss-hc-mod__name");
            name.type = "text";
            name.value = mod.name;
            name.setAttribute("aria-label", "Name");
            name.addEventListener("change", function () {
                rename(mod, mi, freeName(name.value.trim().slice(0, 60).trim() || "Modifier " + (mi + 1), mod));
                name.value = mod.name;
            });
            var more = smallButton(unfolded ? "▾" : "▸", unfolded ? "Fold" : "Unfold", function () {
                if (unfolded) { open.splice(open.indexOf(mod), 1); } else { open.push(mod); }
                draw();
            });
            head.appendChild(more);
            head.appendChild(on);
            head.appendChild(name);
            head.appendChild(smallButton("↑", "Move up", function () { if (mi > 0) { list.splice(mi - 1, 0, list.splice(mi, 1)[0]); relist(); } }));
            head.appendChild(smallButton("↓", "Move down", function () { if (mi < list.length - 1) { list.splice(mi + 1, 0, list.splice(mi, 1)[0]); relist(); } }));
            head.appendChild(smallButton("⧉", "Duplicate", function () {
                var copy = JSON.parse(JSON.stringify(mod));
                copy.name = freeName(mod.name + " (copy)");
                list.splice(mi + 1, 0, copy);
                open.push(copy);
                relist();
            }));
            head.appendChild(smallButton("✕", "Remove this modifier", function () { list.splice(mi, 1); relist(); }));
            c.appendChild(head);
            if (!unfolded) {
                c.appendChild(node("p", "ss-hc-note", summary(mod)));
                return c;
            }
            var when = section("When");
            if (mod.when.length > 1) {
                when.appendChild(cell("Needs", select([["all", "All of these"], ["any", "Any of these"]], mod.match, function (v) { mod.match = v; save(); }), "wide"));
            }
            if (!mod.when.length) { when.appendChild(node("p", "ss-hc-note", "Every marble.")); }
            mod.when.forEach(function (w, wi) {
                var spec = M.CONDITIONS[w.if];
                var pick = cell("If", select(condPairs, w.if, function (v) { mod.when[wi] = M.blank("if", v); save(); draw(); }), "wide");
                when.appendChild(line([pick].concat(argCells(M, spec.args, w, save, draw, deps)), function () { mod.when.splice(wi, 1); save(); draw(); }, "Remove this condition"));
            });
            when.appendChild(smallButton("+ Condition", "", function () { mod.when.push(M.blank("if", "kind")); save(); draw(); }));
            c.appendChild(when);
            var then = section("Then");
            mod.then.forEach(function (t, ti) {
                var spec = M.EFFECTS[t.do], parts = [];
                parts.push(cell("At", select(M.MOMENTS, t.at, function (v) {
                    var ok = effectGroups(v).some(function (g) { return g[1].some(function (p) { return p[0] === t.do; }); });
                    var next = ok ? Object.assign({}, t, { at: v }) : Object.assign(M.blank("do", effectGroups(v)[0][1][0][0]), { at: v });
                    if (v === "after" && !next.secs) { next.secs = 5; }
                    mod.then[ti] = next;
                    save();
                    draw();
                })));
                if (t.at === "after") {
                    var secs = node("input");
                    secs.type = "number";
                    secs.min = 0.1;
                    secs.step = "any";
                    secs.value = t.secs;
                    secs.addEventListener("change", function () { t.secs = Number(secs.value) || 5; save(); });
                    parts.push(cell("Seconds later", secs));
                }
                parts.push(cell("Do", groupedSelect(effectGroups(t.at), t.do, function (v) {
                    mod.then[ti] = Object.assign(M.blank("do", v), { at: t.at, secs: t.secs });
                    save();
                    draw();
                }), "wide"));
                if (spec.hint) { parts.push(node("p", "ss-hc-note ss-hc-table__cell--wide", spec.hint)); }
                then.appendChild(line(parts.concat(argCells(M, spec.args, t, save, draw, deps)), function () { mod.then.splice(ti, 1); save(); draw(); }, "Remove this effect"));
            });
            then.appendChild(smallButton("+ Effect", "", function () { mod.then.push(M.blank("do", "glow")); save(); draw(); }));
            c.appendChild(then);
            var stop = node("label", "ss-hc-mod__stop"), box = node("input");
            box.type = "checkbox";
            box.checked = !!mod.stop;
            box.addEventListener("change", function () { mod.stop = box.checked; save(); });
            stop.appendChild(box);
            stop.appendChild(node("span", "", "Stop here: when this one matches, the modifiers below it don't add to the same alert"));
            c.appendChild(stop);
            return c;
        }
        function summary(mod) {
            var w = mod.when.map(function (x) { return M.CONDITIONS[x.if].label; }).join(mod.match === "any" ? " or " : " and ");
            var t = mod.then.map(function (x) { return M.EFFECTS[x.do].label; }).join(", ");
            return (w ? "When " + w : "Every marble") + (t ? ": " + t : ": nothing yet");
        }
        function draw() {
            wrap.textContent = "";
            if (list.length > 1) { wrap.appendChild(node("p", "ss-hc-note", "Every modifier whose conditions an alert meets runs, top to bottom, so they stack on the same marble.")); }
            list.forEach(function (mod, mi) { wrap.appendChild(card(mod, mi)); });
            var foot = node("div", "ss-hc-mods__foot");
            foot.appendChild(smallButton("+ New modifier", "", function () {
                list.push({ name: freeName("Modifier " + (list.length + 1)), on: true, match: "all", when: [M.blank("if", "kind")], then: [M.blank("do", "glow")] });
                open.push(list[list.length - 1]);
                relist();
            }));
            var recipes = [["", "Add a recipe…"]].concat(M.RECIPES.map(function (r, i) { return [String(i), r.name]; }));
            foot.appendChild(select(recipes, "", function (v) {
                if (v === "") { return; }
                var made = JSON.parse(JSON.stringify(M.RECIPES[Number(v)]));
                made.name = freeName(made.name);
                list.push(made);
                open.push(list[list.length - 1]);
                relist();
            }));
            wrap.appendChild(foot);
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

    /* deps: {images() and sounds() -> [{url, name, rel_path}], imagePicker(value, onChange), props} */
    var CONTROLS = {
        hc_picture: function (entry, current, onChange, deps) { return pictureControl(current, onChange, deps); },
        hc_asset: function (entry, current, onChange, deps) { return deps.imagePicker(current || "", onChange); },
        hc_sound: function (entry, current, onChange, deps) {
            var key = entry.key.replace("_file", "_volume");
            return soundControl(current, onChange, deps, entry.key === "hc_break_file" ? CRASH : CLINK,
                function () { var v = (deps.props || {})[key]; return v === undefined ? HC.DEFAULTS[key] : v; });
        },
        hc_table: tableControl,
        hc_rewards: rewardControl,
        hc_mods: modsControl,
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
        SCHEMA: SCHEMA, SETTINGS: SETTINGS, GROUPS: GROUPS, OFF_WHEN: OFF_WHEN, CONTROLS: CONTROLS, groupHead: groupHead,
        lostModifiers: lostModifiers
    };
}(typeof window !== "undefined" ? window : this));
