/*
 * Spore Studio Behavior tab: plain-language rule summaries.
 *
 * A "rule" is one entry of an element's `bindings` list (the model and API keep the
 * old name). This file turns a binding into words a streamer can read top to bottom:
 * "When someone follows -> Show this for 5 s -> Wait 1 s -> Then hide this", and lists
 * the starter presets offered by "Add a rule". No DOM and no editor state: editor.js
 * (renderBindings) passes the registry and Stream Deck actions in a context object.
 *
 *   ctx = {
 *     registry: { events: [...], actions: [...] },   // /api/spore-studio/events
 *     streamdeckActions: { id: { name, event } },      // template's streamdeck_options.actions
 *     trigger: "registry" | "streamdeck",              // optional, from editor bindingTrigger()
 *     alertEvent: "next_alert" | "instant_alert",      // presets only: the template's alert system
 *     elementType: "text",                             // presets only
 *     counterId: "subs",                               // presets only: a counter block's id
 *     motion: { anim_in, anim_out },                   // the element's Motion tab (Show-for words)
 *     sourceLabels: { id: "Bits cheered" }             // live value names (counter amounts)
 *   }
 *
 * Public API (window.SporeStudioRules): eventLabel, eventHint, eventGroup, eventGroupOrder,
 * isPlumbingField, eventTitle, actionName, actionLabel, actionHint, argWords, actionFitsType,
 * describeAction, actionIcon, filterSummary, waitLabel, steps, sentence, doSummary, presets,
 * recipes, formatSeconds, humanize.
 *
 * The Behavior tab now lists rules as data feeds (element.data_feed) drawn by editor.js; of
 * this file it uses recipes() (the presets as ready-made feeds) and the event words.
 */
(function () {
    "use strict";

    /* Events in everyday words. Anything not listed falls back to the registry label. */
    var EVENT_WORDS = {
        next_alert: "An alert plays",
        instant_alert: "An alert plays right away",
        stream_started: "Your stream starts",
        stream_ended: "Your stream ends",
        stream_platform_change: "You go live or offline on one platform",
        obs_scene_changed: "OBS switches to another scene",
        obs_recording_started: "OBS starts recording",
        obs_recording_stopped: "OBS stops recording",
        obs_mute_changed: "A microphone is muted or unmuted in OBS",
        timer_tick: "Every few minutes",
        giveaway_start: "A giveaway opens",
        giveaway_entry: "Someone enters the giveaway",
        giveaway_stop: "Giveaway entries close",
        giveaway_clear: "The giveaway is cleared",
        giveaway_sync: "The giveaway state arrives",
        giveaway_winner: "A giveaway winner is drawn",
        hype_train_active: "The hype train changes",
        poll_state: "The poll changes",
        poll_ended: "The poll ends",
        minigame_update: "A chat game changes",
        viewer_queue_update: "The viewer queue changes",
        ad_schedule_update: "The ad schedule changes",
        song_requests_update: "Song requests change",
        heart_rate_update: "Your heart rate updates",
        archipelago_message: "Your Archipelago room has a new message",
        chat_combo: "Viewers send the same emote or word",
        bingo_update: "The stream bingo round changes",
        livesplit_update: "Your speedrun in LiveSplit changes",
        livesplit_event: "Something happens in your speedrun",
        instant_replay: "An instant replay is saved",
        qa_update: "The Q&A queue changes",
        prediction_state: "The prediction changes",
        prediction_ended: "The prediction ends",
        twitch_goal_begin: "A Twitch goal starts",
        twitch_goal_progress: "A Twitch goal moves",
        twitch_goal_end: "A Twitch goal ends",
        twitch_goal_sync: "The Twitch goal state arrives",
        spotify_data_update: "The Spotify song changes",
        steam_data_update: "Your Steam info updates",
        steam_achievement_unlocked: "A Steam achievement unlocks",
        game_tracker_event: "The Games Tracker finds a change",
        game_tracker_game: "A tracked game changes",
        game_tracker_games: "The Games Tracker sends its games",
        game_tracker_update: "The Games Tracker totals change",
        "refresh-alerts": "Alert settings change",
        alerts_paused: "Alerts are paused",
        alerts_resumed: "Alerts resume",
        pause_status_update: "Alerts pause or resume",
        "new-message": "A chat message arrives",
        chat_display_banner: "A chat banner shows",
        chat_add_message: "A connector posts a chat message",
        message_moderation: "A moderator removes a message",
        "twitch-api-response": "The Twitch API answers",
        dock_notify: "The activity feed sends a notice",
        timer_finished: "A timer finishes",
        counter_changed: "A counter changes",
        goal_reached: "A counter reaches a goal",
        poll_result: "A poll result arrives",
        prediction_result: "A prediction result arrives",
        roulette_result: "The roulette wheel lands"
    };

    /* An alert event filtered on one alert type reads as that alert. */
    var ALERT_TYPE_WORDS = {
        follow: "Someone follows",
        sub: "Someone subscribes",
        resub: "Someone resubscribes",
        giftsub: "Someone gifts subs",
        bit: "Someone cheers bits",
        bits: "Someone cheers bits",
        cheer: "Someone cheers bits",
        donation: "Someone donates",
        tip: "Someone donates",
        raid: "Someone raids",
        hype_train: "A hype train alert plays",
        point: "Someone redeems channel points",
        streak: "Someone shares a watch streak"
    };
    var ALERT_EVENTS = { next_alert: true, instant_alert: true };

    var ACTION_ICONS = {
        show: "eye", hide: "eye", toggle: "toggle", show_for: "timer", set_text: "type",
        set_image: "image", play_audio: "volume", set_visual_src: "film", randomize_position: "dice",
        set_transform: "rotate", transform_jitter: "move", flash_class: "sparkles",
        counter_adjust: "hash", timer_start: "timer", timer_pause: "timer", timer_reset: "timer",
        list_add: "list", list_clear: "list", wheel_spin: "wheel", confetti_burst: "sparkles"
    };

    /* Short names for the action pickers (no arguments yet). */
    var ACTION_NAMES = {
        show: "Show this", hide: "Hide this", toggle: "Show or hide this (switch)",
        show_for: "Show for a while, then hide", set_text: "Set the text", set_image: "Change the picture",
        play_audio: "Play the sound", set_visual_src: "Change the GIF or video",
        randomize_position: "Jump to a random spot", set_transform: "Move, turn or resize",
        transform_jitter: "Wiggle at random", flash_class: "Play an animation",
        counter_adjust: "Change a counter", timer_start: "Start the timer", timer_pause: "Pause the timer",
        timer_reset: "Reset the timer", list_add: "Add a list row", list_clear: "Clear the list",
        wheel_spin: "Spin the wheel", confetti_burst: "Burst confetti"
    };

    /* Animation names without a direction: the words add " in" / " out" (slideOut -> "slide out"). */
    var ANIM_WORDS = {
        fade: "fade", slideIn: "slide", slideOut: "slide",
        scaleIn: "scale", scaleOut: "scale", bounce: "bounce", typewriter: "typewriter",
        flip: "flip", zoom: "zoom", spring: "spring", blur: "blur"
    };

    var CLASS_WORDS = { sporeShake: "shake", sporePop: "pop" };

    /*
     * Plain hints under the event picker. The registry's own descriptions are written for
     * template authors (socket names, payload keys); they stay in the tooltip.
     */
    var EVENT_HINTS = {
        next_alert: "An alert from the alert queue: follows, subs, cheers, raids, donations and more. Alerts play one at a time.",
        instant_alert: "An alert that plays right away without waiting its turn: follows, subs, cheers, raids, donations and more.",
        stream_started: "You go live on Twitch, YouTube or Kick. Coming back within 10 minutes of a drop isn't a new stream.",
        stream_ended: "You are no longer live on any platform.",
        stream_platform_change: "Each time Twitch, YouTube or Kick goes live or offline, with which one it was.",
        obs_scene_changed: "OBS shows another scene. You can pick one scene below.",
        obs_recording_started: "A recording starts in OBS.",
        obs_recording_stopped: "A recording stops in OBS.",
        obs_mute_changed: "An audio source in OBS, like your microphone, is muted or unmuted.",
        timer_tick: "Again and again, as often as you set below.",
        giveaway_start: "Giveaway entries open. The keyword is what viewers type to enter.",
        giveaway_entry: "A viewer joins the giveaway.",
        giveaway_stop: "Giveaway entries close. The entries stay until a new giveaway starts.",
        giveaway_clear: "A new giveaway clears the entries and the keyword.",
        giveaway_sync: "The whole giveaway at once: sent when the overlay loads and when someone is removed from it.",
        giveaway_winner: "Winners are drawn. You also get everyone who was entered.",
        hype_train_active: "A Twitch hype train starts, goes up a level or ends.",
        poll_state: "A chat poll starts, gets a vote or changes.",
        poll_ended: "A poll is stopped or its time runs out.",
        minigame_update: "A chat game (trivia, marble race, bar race, plinko) changes: someone joins or answers, or the game moves on.",
        viewer_queue_update: "Someone joins or leaves the viewer queue, viewers are picked, or the queue opens or closes.",
        ad_schedule_update: "The next Twitch ad and any ad break in progress, every few seconds while the ad manager is on.",
        song_requests_update: "A song request is added, starts playing, is skipped or is removed.",
        heart_rate_update: "Your live heart rate, about once a second.",
        archipelago_message: "A line of your Archipelago room's console: an item found or sent, a hint, a goal, chat.",
        chat_combo: "At least two viewers sent the same emote, word or short message within a minute. Runs again for everyone who joins in.",
        bingo_update: "A stream bingo round starts or ends, a square is ticked, or a viewer joins or wins.",
        livesplit_update: "Your whole run in LiveSplit: the timer starts, splits, pauses, ends or resets, and every few seconds in between.",
        livesplit_event: "A moment in your LiveSplit run: started, split, gold, finished, pb or reset. Filter on \u201cWhat happened\u201d to pick one.",
        instant_replay: "Instant replay saves a clip from OBS.",
        qa_update: "The Q&A queue changes: a question is asked, approved, shown or hidden.",
        prediction_state: "A Twitch prediction starts, gets channel points, locks or ends.",
        prediction_ended: "A Twitch prediction is paid out or refunded.",
        game_tracker_event: "The Games Tracker finds a change: a trophy or achievement, a finished game, a new game, a milestone or a goal.",
        game_tracker_game: "One tracked game's progress or goals change.",
        game_tracker_games: "The games a Game panel asked for arrive.",
        game_tracker_update: "The Games Tracker's totals change after a sync.",
        "refresh-alerts": "Your alert settings change.",
        pause_status_update: "Alerts are paused or resumed (also sent when Mycelian starts).",
        "new-message": "Someone sends a message in your Twitch chat.",
        chat_display_banner: "A banner shows on the chat overlay: announcements, the chatbot, giveaways and more.",
        chat_add_message: "A connector, bot or Stream Deck key posts a message into the chat overlay.",
        message_moderation: "A moderator deletes a message or times someone out.",
        "twitch-api-response": "This overlay asks Twitch for information when it loads, and the rule runs when Twitch answers. Set up the question below.",
        dock_notify: "The activity feed sends a notice."
    };

    /* Groups for the event picker, in the order they are listed. */
    var EVENT_GROUP_ORDER = ["Alerts", "Your stream, OBS & timer", "Giveaway", "Polls & predictions", "Chat", "Twitch", "Games, music & more",
        "Your other templates", "Other"];
    var EVENT_GROUPS = {
        next_alert: "Alerts", instant_alert: "Alerts", hype_train_active: "Alerts", "refresh-alerts": "Alerts",
        alerts_paused: "Alerts", alerts_resumed: "Alerts", pause_status_update: "Alerts",
        stream_started: "Your stream, OBS & timer", stream_ended: "Your stream, OBS & timer",
        stream_platform_change: "Your stream, OBS & timer", timer_tick: "Your stream, OBS & timer",
        obs_scene_changed: "Your stream, OBS & timer", obs_recording_started: "Your stream, OBS & timer",
        obs_recording_stopped: "Your stream, OBS & timer", obs_mute_changed: "Your stream, OBS & timer",
        giveaway_start: "Giveaway", giveaway_entry: "Giveaway", giveaway_stop: "Giveaway", giveaway_clear: "Giveaway",
        giveaway_sync: "Giveaway", giveaway_winner: "Giveaway",
        poll_state: "Polls & predictions", poll_ended: "Polls & predictions", prediction_state: "Polls & predictions",
        prediction_ended: "Polls & predictions",
        "new-message": "Chat", chat_display_banner: "Chat", chat_add_message: "Chat", message_moderation: "Chat",
        chat_combo: "Chat", bingo_update: "Chat", minigame_update: "Chat", viewer_queue_update: "Chat", song_requests_update: "Chat", qa_update: "Chat",
        twitch_goal_begin: "Twitch", twitch_goal_progress: "Twitch", twitch_goal_end: "Twitch", twitch_goal_sync: "Twitch",
        ad_schedule_update: "Twitch", "twitch-api-response": "Twitch", instant_replay: "Twitch",
        spotify_data_update: "Games, music & more", steam_data_update: "Games, music & more",
        steam_achievement_unlocked: "Games, music & more", game_tracker_event: "Games, music & more",
        game_tracker_game: "Games, music & more", game_tracker_games: "Games, music & more",
        game_tracker_update: "Games, music & more", heart_rate_update: "Games, music & more",
        archipelago_message: "Games, music & more", livesplit_update: "Games, music & more", livesplit_event: "Games, music & more",
        dock_notify: "Other"
    };

    /*
     * Alert details that only the alert system itself uses (queue bookkeeping, file paths).
     * They are never offered as filters or "use this detail" choices.
     */
    var PLUMBING_FIELDS = { queue_seq: true, queue_holders: true, gif_dir: true, hold_queue_only: true };

    /* What each action does, for the hint under the action picker. */
    var ACTION_HINTS = {
        show: "Makes this block appear.",
        hide: "Makes this block disappear.",
        toggle: "Shows this block if it's hidden, or hides it if it's showing.",
        show_for: "Shows this block, then hides it again after the time below.",
        set_text: "Changes the words in this block.",
        set_image: "Swaps the picture in this block.",
        play_audio: "Plays this block's sound.",
        set_visual_src: "Swaps the GIF or video in this block.",
        randomize_position: "Moves this block to a random spot inside the area below.",
        set_transform: "Moves, turns or resizes this block. Leave a field blank to skip it.",
        transform_jitter: "Gives this block a small random nudge, turn or size change each time.",
        flash_class: "Plays a short animation on this block. Running it again starts it over.",
        counter_adjust: "Adds to, takes from, sets or resets one of this template's counters.",
        timer_start: "Starts this timer, or carries on after a pause.",
        timer_pause: "Pauses this timer.",
        timer_reset: "Puts this timer back to its start.",
        list_add: "Adds a row to this list, using the name or message from the event.",
        list_clear: "Removes every row from this list.",
        wheel_spin: "Spins this wheel. Other blocks can react to where it lands.",
        confetti_burst: "Fires one burst of confetti with this block's own count, colors and length. Bursts can overlap."
    };

    var ENTRANCE_OPTIONS = {
        motion: "Same as Motion tab", none: "None", fade: "Fade", slideIn: "Slide in", scaleIn: "Scale in",
        bounce: "Bounce", typewriter: "Typewriter", flip: "Flip", zoom: "Zoom", spring: "Spring", blur: "Blur"
    };
    var EXIT_OPTIONS = {
        motion: "Same as Motion tab", none: "None", fade: "Fade", slideOut: "Slide out", scaleOut: "Scale out",
        bounce: "Bounce", typewriter: "Typewriter", flip: "Flip", zoom: "Zoom", spring: "Spring", blur: "Blur"
    };

    /*
     * Field words for each action's settings: { label, hint, options: { value: words } }.
     * show(args) hides a field that does nothing with the other settings. Anything not
     * listed falls back to the registry.
     */
    var ARG_WORDS = {
        show_for: {
            seconds: { label: "How long (seconds)" },
            anim_in: { label: "Entrance", options: ENTRANCE_OPTIONS,
                hint: "Same as Motion tab uses the entrance set on this block's Motion tab." },
            anim_out: { label: "Exit", options: EXIT_OPTIONS }
        },
        set_text: {
            from_payload: { label: "Text from the event", hint: "Which detail of the event to show, like the name of who followed." },
            literal: { label: "Your own text", hint: "Shown when no detail of the event is picked above.",
                show: function (a) { return isBlank(a.from_payload); } }
        },
        set_image: {
            from_payload: { label: "Picture from the event" },
            literal: { label: "Picture address (URL)", show: function (a) { return isBlank(a.from_payload); } }
        },
        set_visual_src: {
            from_payload: { label: "GIF or video from the event" },
            literal: { label: "GIF or video address (URL)", show: function (a) { return isBlank(a.from_payload); } }
        },
        play_audio: {
            volume: { label: "Volume (0 to 1)", hint: "Leave blank to use this block's own volume." },
            fade_in_ms: { label: "Fade in (ms)", hint: "Leave blank to use this block's own fade-in." }
        },
        randomize_position: {
            x_min: { label: "Left edge from (px)" },
            x_max: { label: "Left edge up to (px)", hint: "-1 = as far right as the canvas allows." },
            y_min: { label: "Top edge from (px)" },
            y_max: { label: "Top edge up to (px)", hint: "-1 = as far down as the canvas allows." }
        },
        set_transform: {
            translate_x: { label: "Move right (px)" },
            translate_y: { label: "Move down (px)" },
            rotate_deg: { label: "Turn (degrees)" },
            scale: { label: "Size (1 = normal)" }
        },
        transform_jitter: {
            rotate_range: { label: "Turn up to (degrees)" },
            translate_range: { label: "Move up to (px)" },
            scale_min: { label: "Smallest size (1 = normal)" },
            scale_max: { label: "Largest size (1 = normal)" }
        },
        flash_class: {
            class_name: { label: "Animation", options: { sporeShake: "Shake", sporePop: "Pop" }, other: "Other (type its name)" },
            duration_ms: { label: "How long (ms)" }
        },
        counter_adjust: {
            counter_id: { label: "Counter" },
            operation: { label: "Change", options: { increment: "Add", decrement: "Take away", set: "Set to", reset: "Reset to its start" } },
            delta_kind: { label: "Amount", options: { fixed: "A fixed number", random_int: "A random whole number",
                random_float: "A random number", data_source: "A live value" },
                show: function (a) { return str(a.operation) !== "reset"; } },
            delta_value: { label: "Number",
                show: function (a) { var k = str(a.delta_kind || "fixed"); return str(a.operation) !== "reset" && (k === "fixed" || k === "data_source"); },
                hintFor: function (a) { return str(a.delta_kind) === "data_source" ? "Used when the live value is missing." : ""; } },
            delta_source: { label: "Live value",
                show: function (a) { return str(a.operation) !== "reset" && str(a.delta_kind) === "data_source"; } },
            delta_source_id: { label: "Counter to read",
                labelFor: function (a) { return str(a.delta_source) === "stats" ? "Statistic" : "Counter to read"; },
                show: function (a) {
                    var src = str(a.delta_source);
                    return str(a.operation) !== "reset" && str(a.delta_kind) === "data_source" &&
                        (src === "counter" || src === "stats");
                } },
            delta_min: { label: "From",
                show: function (a) { var k = str(a.delta_kind); return str(a.operation) !== "reset" && (k === "random_int" || k === "random_float"); } },
            delta_max: { label: "To",
                show: function (a) { var k = str(a.delta_kind); return str(a.operation) !== "reset" && (k === "random_int" || k === "random_float"); } }
        },
        list_add: {
            text: { label: "Row text", hint: "Used when the event has no name or message to add." }
        }
    };

    /*
     * Tooltips for each action setting, in plain words (the editor adds the setting's
     * technical name at the end). The registry's own descriptions are for template authors.
     */
    var ARG_TIPS = {
        show_for: {
            seconds: "How long this stays on screen before it hides again.",
            anim_in: "How this comes in. Same as Motion tab uses the entrance set on this block's Motion tab.",
            anim_out: "How this leaves. Same as Motion tab uses the exit set on this block's Motion tab."
        },
        set_text: {
            from_payload: "Which detail of the event to show, like the name of who followed. Pick none to use your own text.",
            literal: "The words to show when no detail of the event is picked."
        },
        set_image: {
            from_payload: "Which detail of the event holds the picture to show. Pick none to use a picture address.",
            literal: "Web address of the picture to show when no detail of the event is picked."
        },
        set_visual_src: {
            from_payload: "Which detail of the event holds the GIF or video to show. Pick none to use an address.",
            literal: "Web address of the GIF or video to show when no detail of the event is picked."
        },
        play_audio: {
            volume: "How loud: 0 is silent, 1 is full volume. Leave blank to use this block's own volume.",
            fade_in_ms: "How long the sound takes to fade in, in milliseconds (1000 = 1 second). Leave blank to use this block's own fade-in."
        },
        randomize_position: {
            x_min: "The block's left edge lands at least this many pixels from the left of the canvas.",
            x_max: "The block's left edge lands at most this many pixels from the left. -1 keeps the whole block on the canvas.",
            y_min: "The block's top edge lands at least this many pixels from the top of the canvas.",
            y_max: "The block's top edge lands at most this many pixels from the top. -1 keeps the whole block on the canvas."
        },
        set_transform: {
            translate_x: "Moves this block right by this many pixels (a minus number moves it left). Leave blank to skip.",
            translate_y: "Moves this block down by this many pixels (a minus number moves it up). Leave blank to skip.",
            rotate_deg: "Turns this block clockwise by this many degrees (a minus number turns it the other way). Leave blank to skip.",
            scale: "Makes this block bigger or smaller: 1 is normal, 2 is double, 0.5 is half. Leave blank to skip."
        },
        transform_jitter: {
            rotate_range: "Each time, turns this block a random amount, up to this many degrees either way.",
            translate_range: "Each time, moves this block a random amount, up to this many pixels in any direction.",
            scale_min: "The smallest random size (1 is normal). Leave both sizes blank to keep the size.",
            scale_max: "The largest random size (1 is normal). Leave both sizes blank to keep the size."
        },
        flash_class: {
            class_name: "Which short animation plays. Shake and Pop are built in; Other plays an animation from your Custom code.",
            duration_ms: "How long the animation plays, in milliseconds (1000 = 1 second)."
        },
        counter_adjust: {
            counter_id: "Which of this template's counters to change. Counters are made with Counter blocks.",
            operation: "Add to the counter, take away from it, set it to a number, or put it back to its start.",
            delta_kind: "Where the number comes from: one you type, a random one, or a live value like the bits in a cheer.",
            delta_value: "The number to add, take away or set it to. With a live value, this is used when the value is missing.",
            delta_source: "The live value that gives the number, like the bits in a cheer.",
            delta_source_id: "Which counter in this template, or which session statistic, gives the number.",
            delta_min: "The smallest random number it can pick.",
            delta_max: "The largest random number it can pick."
        },
        list_add: {
            text: "The row's text when the event has no name or message to add."
        }
    };

    /*
     * Block types an action does something on. Not listed = every block. (Counters are
     * picked by name, so "Change a counter" works from any block.)
     */
    var ACTION_TYPES = {
        set_text: ["text", "data_display", "marquee"],
        set_image: ["image"],
        set_visual_src: ["video"],
        play_audio: ["audio", "video"],
        timer_start: ["timer"], timer_pause: ["timer"], timer_reset: ["timer"],
        list_add: ["list"], list_clear: ["list"],
        wheel_spin: ["wheel"],
        confetti_burst: ["confetti"]
    };

    function str(v) { return v == null ? "" : String(v); }

    function isBlank(v) { return v == null || String(v).trim() === ""; }

    /* "giveaway_entry" / "new-message" -> "Giveaway entry" / "New message". */
    function humanize(key) {
        var text = str(key).replace(/[_\-.]+/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").trim();
        if (!text) { return ""; }
        text = text.toLowerCase();
        return text.charAt(0).toUpperCase() + text.slice(1);
    }

    function lowerFirst(text) {
        text = str(text);
        // Keep proper nouns and acronyms ("Twitch", "Q&A", "Stream Deck") as they are.
        if (/^(Twitch|Steam|Spotify|Stream Deck|Games Tracker|Q&A|Your)\b/.test(text)) { return text; }
        if (text.length > 1 && text.charAt(1) === text.charAt(1).toUpperCase() && /[A-Z]/.test(text.charAt(1))) {
            return text;
        }
        return text.charAt(0).toLowerCase() + text.slice(1);
    }

    function quote(text, max) {
        text = str(text);
        max = max || 40;
        if (text.length > max) { text = text.slice(0, max - 1) + "…"; }
        return "“" + text + "”";
    }

    /* Seconds for people: 5 -> "5 s", 0.25 -> "0.25 s", 90 -> "1 min 30 s". */
    function formatSeconds(seconds) {
        var n = Number(seconds);
        if (!isFinite(n) || n < 0) { n = 0; }
        if (n >= 60) {
            var m = Math.floor(n / 60);
            var rest = Math.round((n - m * 60) * 100) / 100;
            return m + " min" + (rest ? " " + rest + " s" : "");
        }
        return (Math.round(n * 100) / 100) + " s";
    }

    function registryList(ctx, kind) {
        var reg = (ctx && ctx.registry) || {};
        return Array.isArray(reg[kind]) ? reg[kind] : [];
    }

    function findEvent(ctx, key) {
        var list = registryList(ctx, "events");
        for (var i = 0; i < list.length; i++) {
            if (list[i] && list[i].event === key) { return list[i]; }
        }
        return null;
    }

    function findAction(ctx, key) {
        var list = registryList(ctx, "actions");
        for (var i = 0; i < list.length; i++) {
            if (list[i] && list[i].action === key) { return list[i]; }
        }
        return null;
    }

    function payloadLabel(ev, key) {
        var fields = (ev && ev.payload) || [];
        for (var i = 0; i < fields.length; i++) {
            if (fields[i] && fields[i].key === key) { return fields[i].label || humanize(key); }
        }
        return humanize(key) || str(key);
    }

    /* Plain name of an event key (never empty). Another template's output names that template. */
    function eventLabel(key, ctx) {
        key = str(key);
        if (!key) { return "No event chosen yet"; }
        var ev = findEvent(ctx, key);
        if (EVENT_WORDS[key]) {
            var from = ev && ev.origin === "template" && Array.isArray(ev.templates) ? ev.templates.filter(Boolean) : [];
            return EVENT_WORDS[key] + (from.length ? " (" + from.join(", ") + ")" : "");
        }
        if (ev && ev.label) { return ev.label; }
        return humanize(key) || key;
    }

    /* The plain hint shown under the event picker ("" when there is nothing to say). */
    function eventHint(key, ctx) {
        key = str(key);
        if (EVENT_HINTS[key]) { return EVENT_HINTS[key]; }
        var ev = findEvent(ctx, key);
        return (ev && ev.description) || "";
    }

    /* Picker group of an event ("Alerts", "Chat", … "Your other templates"). */
    function eventGroup(key, ctx) {
        key = str(key);
        var ev = findEvent(ctx, key);
        if (ev && ev.origin === "template") { return "Your other templates"; }
        return EVENT_GROUPS[key] || "Other";
    }

    function eventGroupOrder() { return EVENT_GROUP_ORDER.slice(); }

    /* An alert-system detail that is never worth filtering on or showing. */
    function isPlumbingField(key) { return PLUMBING_FIELDS[str(key)] === true; }

    function actionHint(action, ctx) {
        action = str(action);
        if (ACTION_HINTS[action]) { return ACTION_HINTS[action]; }
        var act = findAction(ctx, action);
        return (act && act.description) || "";
    }

    /*
     * Words for one action setting: { label, hint, tip, options: {value: words}, other, visible }.
     * tip is the plain tooltip ("" when there is none).
     * args are the step's current settings (some fields only matter for some choices).
     */
    function argWords(action, arg, args) {
        arg = arg || {};
        args = args && typeof args === "object" ? args : {};
        var w = (ARG_WORDS[str(action)] || {})[str(arg.key)] || {};
        var hint = w.hintFor ? w.hintFor(args) : (w.hint != null ? w.hint : "");
        var tip = (ARG_TIPS[str(action)] || {})[str(arg.key)] || hint;
        return {
            label: (w.labelFor && w.labelFor(args)) || w.label || arg.label || humanize(arg.key) || str(arg.key),
            hint: hint,
            tip: tip,
            options: w.options || null,
            other: w.other || "",
            visible: w.show ? !!w.show(args) : true
        };
    }

    /* True when the action does something on this block type (unknown type: yes). */
    function actionFitsType(action, type) {
        var types = ACTION_TYPES[str(action)];
        if (!types || !type) { return true; }
        return types.indexOf(str(type)) >= 0;
    }

    function bindingTrigger(binding, ctx) {
        if (ctx && ctx.trigger) { return ctx.trigger; }
        if (binding && binding.trigger === "streamdeck") { return "streamdeck"; }
        var acts = (ctx && ctx.streamdeckActions) || {};
        if (binding && binding.streamdeck_action && acts[binding.streamdeck_action]) { return "streamdeck"; }
        return "registry";
    }

    /* What starts the rule, as a phrase: "Someone follows", "Stream Deck key “Reset”". */
    function eventTitle(binding, ctx) {
        binding = binding || {};
        if (bindingTrigger(binding, ctx) === "streamdeck") {
            var acts = (ctx && ctx.streamdeckActions) || {};
            var aid = binding.streamdeck_action;
            var spec = aid && acts[aid];
            if (!spec) { return "A Stream Deck key (none chosen yet)"; }
            return "Stream Deck key " + quote(spec.name || aid);
        }
        var filter = binding.filter || {};
        if (ALERT_EVENTS[binding.event] && !isBlank(filter.alert_type)) {
            var t = str(filter.alert_type).trim();
            if (ALERT_TYPE_WORDS[t]) { return ALERT_TYPE_WORDS[t]; }
        }
        return eventLabel(binding.event, ctx);
    }

    /* "only if Sub tier is Tier 3 and Username is bob" ("" when the rule fires every time).
       ctx.filterValueLabel(event, key, value) names a stored value as the filter picker does. */
    function filterSummary(binding, ctx) {
        binding = binding || {};
        if (bindingTrigger(binding, ctx) === "streamdeck") { return ""; }
        var parts = [];
        if (binding.event === "twitch-api-response") {
            (Array.isArray(binding.twitch_filters) ? binding.twitch_filters : []).forEach(function (row) {
                if (!row || isBlank(row.key)) { return; }
                parts.push(isBlank(row.value)
                    ? str(row.key).trim() + " is present"
                    : str(row.key).trim() + " is " + str(row.value));
            });
        } else {
            var ev = findEvent(ctx, binding.event);
            var filter = binding.filter && typeof binding.filter === "object" ? binding.filter : {};
            var titled = ALERT_EVENTS[binding.event] && ALERT_TYPE_WORDS[str(filter.alert_type).trim()];
            Object.keys(filter).forEach(function (key) {
                var v = filter[key];
                if (v == null || v === "") { return; }
                if (key === "alert_type" && titled) { return; }
                var named = ctx && ctx.filterValueLabel ? ctx.filterValueLabel(binding.event, key, v) : null;
                var shown = named || (typeof v === "object" ? JSON.stringify(v) : String(v));
                parts.push(payloadLabel(ev, key) + " is " + shown);
            });
        }
        if (!parts.length) { return ""; }
        return "only if " + parts.join(" and ");
    }

    function actionIcon(action) {
        return ACTION_ICONS[action] || "zap";
    }

    function fromPayloadText(args, ev, what) {
        if (!isBlank(args.from_payload)) {
            return what + " the event’s " + lowerFirst(payloadLabel(ev, str(args.from_payload).trim()));
        }
        return "";
    }

    function numberOrNull(v) {
        if (v == null || v === "") { return null; }
        var n = Number(v);
        return isFinite(n) ? n : null;
    }

    /*
     * A Show-for entrance/exit in words. Blank or "motion" means the block's Motion tab
     * (ctx.motion = the element's animations, when known). { text, motion, known }.
     */
    function animWords(value, dir, ctx) {
        var v = str(value).trim();
        var fromMotion = !v || v === "motion";
        var known = true;
        if (fromMotion) {
            var m = ctx && ctx.motion && typeof ctx.motion === "object" ? ctx.motion : null;
            if (!m) {
                return { text: dir === "in" ? "entrance from the Motion tab" : "exit from the Motion tab", motion: true, known: false };
            }
            v = str(m[dir === "in" ? "anim_in" : "anim_out"] || "none").trim() || "none";
        }
        var text = v === "none"
            ? (dir === "in" ? "no entrance animation" : "no exit animation")
            : (ANIM_WORDS[v] || humanize(v).toLowerCase() || v) + " " + dir;
        return { text: text, motion: fromMotion, known: known };
    }

    /*
     * One action in words. Returns { text, detail } — detail is the small print after
     * the main words ("fade in · fade out"), "" when there is nothing to add.
     */
    function describeAction(action, args, ctx, ev) {
        action = str(action);
        args = args && typeof args === "object" ? args : {};
        var detail = [];
        var text;
        switch (action) {
        case "":
            text = "Nothing chosen yet";
            break;
        case "show":
            text = "Show this";
            break;
        case "hide":
            text = "Hide this";
            break;
        case "toggle":
            text = "Show or hide this (switch)";
            break;
        case "show_for": {
            var secs = numberOrNull(args.seconds);
            text = "Show this for " + formatSeconds(secs == null ? 5 : secs);
            var pIn = animWords(args.anim_in, "in", ctx);
            var pOut = animWords(args.anim_out, "out", ctx);
            if (pIn.motion && pOut.motion) {
                detail.push(pIn.known ? "Motion tab: " + pIn.text + " · " + pOut.text : "entrance and exit from the Motion tab");
            } else {
                detail.push(pIn.text + (pIn.motion ? " (Motion tab)" : ""));
                detail.push(pOut.text + (pOut.motion ? " (Motion tab)" : ""));
            }
            break;
        }
        case "set_text":
            text = !isBlank(args.from_payload)
                ? fromPayloadText(args, ev, "Set text to")
                : (!isBlank(args.literal) ? "Set text to " + quote(args.literal) : "Set the text");
            break;
        case "set_image":
            text = !isBlank(args.from_payload)
                ? fromPayloadText(args, ev, "Change the picture to")
                : "Change the picture";
            if (isBlank(args.from_payload) && !isBlank(args.literal)) { detail.push(quote(args.literal, 32)); }
            break;
        case "set_visual_src":
            text = !isBlank(args.from_payload)
                ? fromPayloadText(args, ev, "Change the GIF or video to")
                : "Change the GIF or video";
            if (isBlank(args.from_payload) && !isBlank(args.literal)) { detail.push(quote(args.literal, 32)); }
            break;
        case "play_audio": {
            text = "Play the sound";
            var vol = numberOrNull(args.volume);
            if (vol != null) { detail.push("volume " + Math.round(vol * 100) + "%"); }
            var fin = numberOrNull(args.fade_in_ms);
            if (fin != null && fin > 0) { detail.push("fade in " + formatSeconds(fin / 1000)); }
            break;
        }
        case "randomize_position":
            text = "Jump to a random spot";
            break;
        case "set_transform": {
            text = "Move, turn or resize this";
            var tx = numberOrNull(args.translate_x);
            var ty = numberOrNull(args.translate_y);
            var rot = numberOrNull(args.rotate_deg);
            var sc = numberOrNull(args.scale);
            if (tx != null || ty != null) { detail.push("move " + (tx || 0) + ", " + (ty || 0) + " px"); }
            if (rot != null) { detail.push("turn " + rot + "°"); }
            if (sc != null) { detail.push("size ×" + sc); }
            break;
        }
        case "transform_jitter":
            text = "Wiggle at random";
            break;
        case "flash_class": {
            var cls = str(args.class_name || "sporeShake").trim();
            text = "Play the " + (CLASS_WORDS[cls] || cls) + " animation";
            var hold = numberOrNull(args.duration_ms);
            detail.push(formatSeconds((hold == null ? 420 : hold) / 1000));
            break;
        }
        case "counter_adjust": {
            var op = str(args.operation || "increment");
            var noCounter = isBlank(args.counter_id);
            var counter = noCounter ? "a counter" : "counter " + quote(args.counter_id, 24);
            var kind = str(args.delta_kind || "fixed");
            var amount;
            if (kind === "random_int" || kind === "random_float") {
                amount = "a random amount (" + str(args.delta_min == null ? 1 : args.delta_min) + "–" +
                    str(args.delta_max == null ? 5 : args.delta_max) + ")";
            } else if (kind === "data_source") {
                var srcId = str(args.delta_source).trim();
                var srcName = srcId && ctx && ctx.sourceLabels && ctx.sourceLabels[srcId];
                var detailId = str(args.delta_source_id).trim();
                if (!srcId) { amount = "a live value (none chosen yet)"; }
                else if (srcId === "counter" || srcId === "stats") {
                    // Which counter or statistic is the second choice.
                    var statName = detailId && ctx && ctx.statLabels && ctx.statLabels[detailId];
                    amount = !detailId ? "the live value of " + quote(srcName || srcId, 32) + " (none chosen yet)"
                        : (srcId === "stats" ? "the session statistic " + quote(statName || detailId, 32)
                            : "the value of counter " + quote(detailId, 24));
                }
                else { amount = "the live value of " + quote(srcName || srcId, 32); }
            } else {
                var dv = numberOrNull(args.delta_value);
                amount = String(dv == null ? 1 : dv);
            }
            if (op === "decrement") { text = "Take " + amount + " off " + counter; }
            else if (op === "set") { text = "Set " + counter + " to " + amount; }
            else if (op === "reset") { text = "Reset " + counter; }
            else { text = "Add " + amount + " to " + counter; }
            if (noCounter) {
                // Reads as broken until a counter is picked (the overlay would do nothing).
                detail.push(op === "decrement" ? "take " + amount + " away"
                    : (op === "set" ? "set to " + amount : (op === "reset" ? "reset" : "add " + amount)));
                text = "No counter chosen yet";
            }
            break;
        }
        case "timer_start":
            text = "Start the timer";
            break;
        case "timer_pause":
            text = "Pause the timer";
            break;
        case "timer_reset":
            text = "Reset the timer";
            break;
        case "list_add":
            text = isBlank(args.text) ? "Add a row to the list" : "Add " + quote(args.text) + " to the list";
            break;
        case "list_clear":
            text = "Clear the list";
            break;
        case "wheel_spin":
            text = "Spin the wheel";
            break;
        case "confetti_burst":
            text = "Burst confetti";
            break;
        default: {
            var act = findAction(ctx, action);
            text = (act && act.label) || humanize(action) || action;
        }
        }
        return { text: text, detail: detail.join(" · ") };
    }

    /* Plain name of an action key for pickers (never empty). */
    function actionName(action, ctx) {
        action = str(action);
        if (!action) { return "Nothing chosen yet"; }
        if (ACTION_NAMES[action]) { return ACTION_NAMES[action]; }
        var act = findAction(ctx, action);
        return (act && act.label) || humanize(action) || action;
    }

    function actionLabel(action, args, ctx, ev) {
        return describeAction(action, args, ctx, ev || null).text;
    }

    function waitLabel(delayMs) {
        var ms = Number(delayMs);
        if (!isFinite(ms) || ms < 0) { ms = 0; }
        return "Wait " + formatSeconds(ms / 1000);
    }

    function trim(text, max) {
        text = str(text);
        return text.length > max ? text.slice(0, max - 1) + "…" : text;
    }

    /*
     * The rule as a list of steps, top to bottom:
     *   { kind: "when"|"do"|"wait"|"then", icon, text, detail, tech, index }
     * index is the chain row for "wait"/"then" (-1 otherwise). Malformed chain rows are skipped.
     */
    function steps(binding, ctx) {
        binding = binding || {};
        var out = [];
        var trig = bindingTrigger(binding, ctx);
        var ev = trig === "streamdeck" ? null : findEvent(ctx, binding.event);
        var whenDetail = filterSummary(binding, ctx);
        var whenTech = str(binding.event);
        if (trig === "streamdeck") {
            whenTech = [str(binding.streamdeck_action), str(binding.event)].filter(Boolean).join(" · ");
        } else if (binding.event === "twitch-api-response" && binding.twitch_api && binding.twitch_api.endpoint) {
            whenDetail = [str(binding.twitch_api.method || "GET") + " " + trim(binding.twitch_api.endpoint, 48), whenDetail]
                .filter(Boolean).join(" · ");
        }
        out.push({
            kind: "when",
            icon: trig === "streamdeck" ? "keypad" : (binding.event === "twitch-api-response" ? "globe" : "zap"),
            text: eventTitle(binding, ctx),
            detail: whenDetail,
            tech: whenTech,
            index: -1
        });
        var first = describeAction(binding.action, binding.args, ctx, ev);
        out.push({
            kind: "do", icon: actionIcon(binding.action), action: str(binding.action),
            text: first.text, detail: first.detail, tech: str(binding.action), index: -1
        });
        (Array.isArray(binding.chain) ? binding.chain : []).forEach(function (row, i) {
            if (!row || typeof row !== "object") { return; }
            var delay = Number(row.delay_ms);
            if (isFinite(delay) && delay > 0) {
                out.push({
                    kind: "wait", icon: "clock", text: waitLabel(delay), short: formatSeconds(delay / 1000), detail: "",
                    tech: Math.round(delay) + " ms", index: i
                });
            }
            var d = describeAction(row.action, row.args, ctx, ev);
            out.push({
                kind: "then", icon: actionIcon(row.action), action: str(row.action),
                text: d.text, detail: d.detail, tech: str(row.action), index: i
            });
        });
        return out;
    }

    var KIND_WORDS = { when: "When", do: "Do", wait: "", then: "Then" };

    /* "When someone follows (only if …) → Show this for 5 s → Wait 1 s → Then hide this". */
    function sentence(binding, ctx) {
        return steps(binding, ctx).map(function (s) {
            var words = s.kind === "wait" ? s.text : KIND_WORDS[s.kind] + " " + lowerFirst(s.text);
            if (s.kind === "when" && s.detail) { words += " (" + s.detail + ")"; }
            return words;
        }).join(" → ");
    }

    /* One line of what a rule does, without the "When" part (compact cards). */
    function doSummary(binding, ctx) {
        return steps(binding, ctx).filter(function (s) { return s.kind !== "when"; }).map(function (s, i) {
            return i === 0 || s.kind === "wait" ? s.text : lowerFirst(s.text);
        }).join(" → ");
    }

    /*
     * Starter rules for "Add a rule". Each build() returns a plain binding; trigger
     * "streamdeck" rows still need the editor to pick a free Stream Deck action.
     */
    function presets(ctx) {
        ctx = ctx || {};
        var alertEvent = ctx.alertEvent === "next_alert" ? "next_alert" : "instant_alert";
        var type = str(ctx.elementType);
        var media = type === "audio" || type === "video";
        var texty = type === "text" || type === "data_display" || type === "marquee";
        function alertRule(alertType, action, args) {
            return function () {
                var a = {};
                Object.keys(args || {}).forEach(function (k) { a[k] = args[k]; });
                return { event: alertEvent, filter: { alert_type: alertType }, action: action, args: a, chain: [] };
            };
        }
        /* "Someone subscribes" is a new sub, a resub or gifted subs. */
        var anySub = ["sub", "resub", "giftsub"];
        var list = [];
        /* Starters that only make sense for this kind of block come first. */
        if (type === "timer") {
            list.push({ id: "timer_follow", icon: "timer", label: "Start on follow",
                description: "Starts this timer when someone follows.", build: alertRule("follow", "timer_start") });
            list.push({ id: "timer_raid", icon: "timer", label: "Restart on raid",
                description: "Puts this timer back to its start when someone raids.", build: alertRule("raid", "timer_reset") });
        } else if (type === "wheel") {
            list.push({ id: "wheel_cheer", icon: "wheel", label: "Spin on cheer",
                description: "Spins this wheel when someone cheers bits.", build: alertRule("bit", "wheel_spin") });
            list.push({ id: "wheel_points", icon: "wheel", label: "Spin on channel points",
                description: "Spins this wheel when someone redeems channel points.", build: alertRule("point", "wheel_spin") });
        } else if (type === "list") {
            list.push({ id: "list_follow", icon: "list", label: "Add each follower",
                description: "Adds a row with the name of everyone who follows.", build: alertRule("follow", "list_add") });
            list.push({ id: "list_sub", icon: "list", label: "Add each sub",
                description: "Adds a row with the name of everyone who subscribes, resubscribes or gifts subs.", build: alertRule(anySub, "list_add") });
        } else if (type === "counter" && !isBlank(ctx.counterId)) {
            var cid = str(ctx.counterId).trim();
            list.push({ id: "count_follow", icon: "hash", label: "Count follows",
                description: "Adds 1 to this counter when someone follows.",
                build: alertRule("follow", "counter_adjust", { counter_id: cid, operation: "increment", delta_kind: "fixed", delta_value: 1 }) });
            list.push({ id: "count_sub", icon: "hash", label: "Count subs",
                description: "Adds 1 to this counter when someone subscribes.",
                build: alertRule("sub", "counter_adjust", { counter_id: cid, operation: "increment", delta_kind: "fixed", delta_value: 1 }) });
        }
        if (type === "confetti") {
            /* A Confetti block only shows something when it bursts, so its starters burst. */
            list.push({ id: "confetti_follow", icon: "sparkles", label: "Confetti on follow",
                description: "Bursts confetti when someone follows.", build: alertRule("follow", "confetti_burst") });
            list.push({ id: "confetti_sub", icon: "sparkles", label: "Confetti on sub",
                description: "Bursts confetti when someone subscribes, resubscribes or gifts subs.", build: alertRule(anySub, "confetti_burst") });
            list.push({ id: "confetti_raid", icon: "sparkles", label: "Confetti on raid",
                description: "Bursts confetti when someone raids.", build: alertRule("raid", "confetti_burst") });
            list.push({ id: "confetti_cheer", icon: "sparkles", label: "Confetti on cheer",
                description: "Bursts confetti when someone cheers bits.", build: alertRule("bit", "confetti_burst") });
        } else if (media) {
            list.push({ id: "play_follow", icon: "volume", label: "Play on follow",
                description: "Plays this when someone follows.", build: alertRule("follow", "play_audio") });
            list.push({ id: "play_sub", icon: "volume", label: "Play on sub",
                description: "Plays this when someone subscribes, resubscribes or gifts subs.", build: alertRule(anySub, "play_audio") });
            list.push({ id: "play_cheer", icon: "volume", label: "Play on cheer",
                description: "Plays this when someone cheers bits.", build: alertRule("bit", "play_audio") });
            list.push({ id: "play_raid", icon: "volume", label: "Play on raid",
                description: "Plays this when someone raids.", build: alertRule("raid", "play_audio") });
        } else {
            list.push({ id: "show_follow", icon: "eye", label: "Show on follow",
                description: "Shows this for 5 seconds when someone follows.",
                build: alertRule("follow", "show_for", { seconds: 5 }) });
            list.push({ id: "show_sub", icon: "eye", label: "Show on sub",
                description: "Shows this for 5 seconds when someone subscribes, resubscribes or gifts subs.",
                build: alertRule(anySub, "show_for", { seconds: 5 }) });
            list.push({ id: "show_cheer", icon: "eye", label: "Show on cheer",
                description: "Shows this for 5 seconds when someone cheers bits.",
                build: alertRule("bit", "show_for", { seconds: 5 }) });
            list.push({ id: "show_raid", icon: "eye", label: "Show on raid",
                description: "Shows this for 5 seconds when someone raids.",
                build: alertRule("raid", "show_for", { seconds: 5 }) });
            list.push({ id: "shake_cheer", icon: "sparkles", label: "Shake on cheer",
                description: "Gives this a quick shake when someone cheers bits.",
                build: alertRule("bit", "flash_class", { class_name: "sporeShake", duration_ms: 420 }) });
        }
        if (texty) {
            list.push({ id: "name_text", icon: "type", label: "Name of whoever triggered any alert",
                description: "Sets this text to the name from each alert.",
                build: function () {
                    return { event: alertEvent, filter: {}, action: "set_text", args: { from_payload: "username" }, chain: [] };
                } });
        }
        /* A Stream Deck key does what suits the block: confetti bursts, sound and video play,
           anything else shows or hides (audio is invisible, confetti only draws on a burst). */
        if (ctx.hasStreamdeck) {
            var keyRule = function (action) {
                return function () { return { trigger: "streamdeck", event: "", filter: {}, action: action, args: {}, chain: [] }; };
            };
            if (type === "confetti") {
                list.push({ id: "streamdeck_confetti", icon: "keypad", label: "Burst confetti with a Stream Deck key",
                    description: "A Stream Deck key fires a burst of confetti.", build: keyRule("confetti_burst") });
            } else if (media) {
                list.push({ id: "streamdeck_play", icon: "keypad", label: "Play with a Stream Deck key",
                    description: "A Stream Deck key plays this.", build: keyRule("play_audio") });
            } else {
                list.push({ id: "streamdeck_toggle", icon: "keypad", label: "Show or hide with a Stream Deck key",
                    description: "A Stream Deck key switches this on and off.", build: keyRule("toggle") });
            }
        }
        return list;
    }

    /* The old rule actions as a rule's (feed's) action targets, for recipes. */
    var RECIPE_TARGETS = {
        show: "show", hide: "hide", toggle: "toggle", show_for: "show_for", flash_class: "flash_class",
        timer_start: "timer_start", timer_pause: "timer_pause", timer_reset: "timer_reset",
        wheel_spin: "wheel_spin", list_add: "list_add", list_clear: "list_clear",
        confetti_burst: "confetti_burst", play_audio: "play_media", set_text: "set_text"
    };
    var RECIPE_ALERT_EVENTS = ["instant_alert", "next_alert"];

    /*
     * The starter rules (presets) as recipes for the Behavior tab's Rules list: one rule in the
     * Source / Filter / Value / Action shape ({id, label, description, icon, feed}). Alert
     * recipes listen to both alert events, so they work whichever way the overlay plays alerts.
     * ctx: elementType, counterId (counter blocks), streamdeckKey (a free Stream Deck key id).
     */
    function recipes(ctx) {
        ctx = ctx || {};
        var key = str(ctx.streamdeckKey).trim();
        return presets({
            alertEvent: "instant_alert",
            elementType: ctx.elementType,
            counterId: ctx.counterId,
            hasStreamdeck: !!key
        }).map(function (p) {
            var b = p.build();
            var action = { target: "", options: {} };
            var value = { number: "", text: "" };
            var args = b.args || {};
            if (b.action === "counter_adjust") {
                action.target = "counter_increment";
                action.amount = "fixed";
                action.fixed = Number(args.delta_value) || 1;
            } else {
                action.target = RECIPE_TARGETS[b.action] || "";
                ["seconds", "class_name", "duration_ms"].forEach(function (k) {
                    if (args[k] != null && args[k] !== "") { action.options[k] = args[k]; }
                });
            }
            if (b.action === "set_text" && args.from_payload) { value.text = "{" + args.from_payload + "}"; }
            if (b.action === "list_add") { value.text = "{username}"; }
            var source = { kind: "event", events: RECIPE_ALERT_EVENTS.slice() };
            var kind = b.filter && b.filter.alert_type;
            if (b.trigger === "streamdeck") { source = { kind: "streamdeck", events: [], streamdeck_action: key }; }
            return {
                id: p.id, label: p.label, description: p.description, icon: p.icon,
                feed: {
                    label: p.label,
                    source: source,
                    filters: { alert_types: kind ? [].concat(kind) : [], rules: [] },
                    value: value,
                    actions: action.target ? [action] : []
                }
            };
        }).filter(function (r) { return r.feed.actions.length > 0; });
    }

    window.SporeStudioRules = {
        eventLabel: eventLabel,
        eventHint: eventHint,
        eventGroup: eventGroup,
        eventGroupOrder: eventGroupOrder,
        isPlumbingField: isPlumbingField,
        actionHint: actionHint,
        argWords: argWords,
        actionFitsType: actionFitsType,
        eventTitle: eventTitle,
        actionName: actionName,
        actionLabel: actionLabel,
        describeAction: describeAction,
        actionIcon: actionIcon,
        filterSummary: filterSummary,
        waitLabel: waitLabel,
        steps: steps,
        sentence: sentence,
        doSummary: doSummary,
        presets: presets,
        recipes: recipes,
        formatSeconds: formatSeconds,
        humanize: humanize
    };
})();
