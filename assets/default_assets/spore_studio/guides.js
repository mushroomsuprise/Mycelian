/*
 * Spore Studio "How do I…?" guides: what each guide builds, the questions it asks first, its
 * steps, and how a typed question finds its guide. Data only: guide_engine.js plays them.
 *
 * A guide: id, question, icon, about, words (other ways to ask), must (a word the question
 * needs before the guide counts as a real match), ask (questions), size (canvas and alert
 * system of the template it makes), name (template name), steps(answers), tips(answers), next.
 *
 * Step kinds (see guide_engine.js KINDS): create, add, set, rule, look, key, control, try, save,
 * obs, scene_open, scene_new, scene_add, scene_save, check. A step is done when the template
 * really has what it asks for, so doing it another way counts too.
 *
 * Matching is offline: words, synonyms and one-letter typos. Nothing is sent anywhere.
 */
(function (root) {
    "use strict";

    /* ------------------------------------------------------------ helpers for rules */

    function kindsOf(feed) {
        var f = (feed && feed.filters) || {};
        var kinds = Array.isArray(f.alert_types) ? f.alert_types.slice() : [];
        if (f.alert_type && f.alert_type !== "any" && kinds.indexOf(f.alert_type) < 0) { kinds.push(f.alert_type); }
        return kinds;
    }

    function does(feed, target) {
        return ((feed && feed.actions) || []).some(function (a) { return a && a.target === target; });
    }

    function listensTo(feed, event) {
        var s = (feed && feed.source) || {};
        return (s.kind || "event") === "event" && (s.events || []).indexOf(event) >= 0;
    }

    function onAlerts(feed) { return listensTo(feed, "next_alert") || listensTo(feed, "instant_alert"); }

    /* The rule runs on this kind of alert (a rule with no kinds runs on all of them). */
    function onKind(feed, kind) {
        var kinds = kindsOf(feed);
        return onAlerts(feed) && (!kinds.length || kinds.indexOf(kind) >= 0);
    }

    /* ------------------------------------------------------------ words used in several guides */

    var ALERTS = {
        follow: { who: "someone follows", words: "{username} just followed!", recipe: "last_follower", name: "Latest follower", test: "Follow" },
        sub: { who: "someone subscribes", words: "{username} just subscribed!", recipe: "last_sub", name: "Latest sub", test: "Sub" },
        bit: { who: "someone cheers bits", words: "{username} cheered {value|number} bits!", recipe: "last_cheer", name: "Latest cheer", test: "Bits" },
        raid: { who: "a channel raids you", words: "{username} is raiding!", recipe: "last_raid", name: "Latest raid", test: "Raid" }
    };
    var ALERT_OPTIONS = [
        { value: "follow", label: "A new follower" },
        { value: "sub", label: "A new sub" },
        { value: "bit", label: "A cheer (bits)" },
        { value: "raid", label: "A raid" }
    ];
    var SHOW_RECIPES = { follow: ["show_follow", "Show on follow"], sub: ["show_sub", "Show on sub"],
        bit: ["show_cheer", "Show on cheer"], raid: ["show_raid", "Show on raid"] };
    var CONFETTI_RECIPES = { raid: ["raid_confetti", "Confetti on raids"], follow: ["confetti_follow", "Confetti on follow"],
        sub: ["confetti_sub", "Confetti on sub"], bit: ["confetti_cheer", "Confetti on cheer"] };

    function whole(v, fallback) {
        var n = Math.round(Number(v));
        return isFinite(n) && n > 0 ? n : fallback;
    }

    /*
     * The numbers in a question: [{ n, unit }], unit "h", "min", "s" or "". "1,000" is a thousand and
     * "10k" ten thousand. Left out: a number that says how much something adds ("5 minutes per sub").
     */
    function numbersIn(text) {
        var out = [];
        var re = /(^|[^a-z0-9.,])(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d{1,2})?)(?:[\s-]*(k|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s))?(?![a-z0-9])/g;
        var t = String(text || "").toLowerCase();
        var m;
        while ((m = re.exec(t))) {
            var n = /^\d{1,3}([.,]\d{3})+$/.test(m[2]) ? Number(m[2].replace(/[.,]/g, "")) : Number(m[2].replace(",", "."));
            var u = m[3] || "";
            var each = /\b(adds?|adding|gains?|plus)\s*$/.test(t.slice(0, m.index + m[1].length)) || /^\s*(per|each|every|for (each|every))\b/.test(t.slice(re.lastIndex));
            if (n > 0 && !each) { out.push({ n: u === "k" ? n * 1000 : n, unit: u === "k" ? "" : u.charAt(0) === "m" ? "min" : u.charAt(0) }); }
        }
        return out;
    }

    /* The first number that isn't a time, as a whole number; 0 without one. */
    function countIn(numbers) {
        var hit = numbers.filter(function (x) { return !x.unit; })[0];
        return hit ? Math.round(hit.n) : 0;
    }

    /* The first number as minutes; ``bare``: what a number without a unit means ("min" or "h"). 0 without one. */
    function minutesIn(numbers, bare) {
        var hit = numbers[0];
        return hit ? hit.n * { h: 60, min: 1, s: 1 / 60 }[hit.unit || bare] : 0;
    }

    function minutesPrefill(numbers, most) {
        var n = Math.ceil(minutesIn(numbers, "min"));
        return n && n <= most ? { minutes: n } : null;
    }

    /* The three steps every build ends with: only done once it is on stream. */
    function finish(tryStep) {
        return [tryStep, { kind: "save" }, { kind: "obs" }];
    }

    /* A counter's text shows "{value} / 50" (typed, or through its own Max). */
    function showsGoal(el, goal) {
        var c = el.counter || {};
        var f = String(c.format || "");
        if (f.indexOf("{value}") < 0) { return false; }
        return f.replace("{value}", "").indexOf(String(goal)) >= 0 || (f.indexOf("{max}") >= 0 && Number(c.max) === goal);
    }

    var REMEMBER = {
        kind: "set", id: "remember", role: "count", section: "Content", field: { label: "Remember the value" },
        title: "Keep the count between streams",
        say: "Turn on “Remember the value”.",
        why: "Without it, the count starts over every time OBS reloads the overlay.",
        test: function (el) { return !!(el.counter && el.counter.persist); },
        put: function (el) { el.counter.persist = true; }
    };

    /* ------------------------------------------------------------ the guides */

    var GUIDES = [
        {
            id: "follow_alert", icon: "party",
            title: "Make a follow, sub, cheer or raid alert",
            question: "How do I make a follow alert?",
            about: "Text that pops up with the viewer's name, then goes away again.",
            words: ["alert when someone follows", "follower popup", "new follower notification", "sub alert", "raid alert", "bits alert",
                "cheer alert", "show a message when someone subscribes", "pop up text on follow"],
            must: ["alert"],
            size: { w: 800, h: 200, alert: "queue" }, name: "follow_alert",
            ask: [
                { key: "kind", label: "What should set it off?", type: "choice", options: ALERT_OPTIONS, value: "follow" },
                { key: "sound", label: "Play a sound too?", type: "choice", value: "no",
                    options: [{ value: "no", label: "No" }, { value: "yes", label: "Yes, I'll pick a sound" }] }
            ],
            prefill: function (t) { return t.follow ? { kind: "follow" } : t.raid ? { kind: "raid" } : t.bit ? { kind: "bit" } : t.sub ? { kind: "sub" } : {}; },
            templateName: function (a) { return a.kind === "bit" ? "cheer_alert" : a.kind + "_alert"; },
            roles: { words: "text", sound: "audio" },
            steps: function (a) {
                var k = ALERTS[a.kind];
                var show = SHOW_RECIPES[a.kind];
                var out = [
                    { kind: "create" },
                    { kind: "add", role: "words", type: "text", why: "This is what viewers read." },
                    { kind: "rule", id: "name", role: "words", recipe: k.recipe, recipeName: k.name,
                        title: "Put the viewer's name in it",
                        why: "A rule changes the block when something happens on stream. This one writes the name each time " + k.who + ".",
                        inside: function () {
                            return { say: "This recipe is ready to use. Want your own words? Go to Value and write around {username}, like “" +
                                k.words + "”. Then press Save rule." };
                        },
                        test: function (f) { return does(f, "set_text") && onKind(f, a.kind) && /\{username/.test(String((f.value || {}).text || "")); },
                        adjust: function (f) { f.value.text = k.words; } },
                    { kind: "rule", id: "show", role: "words", recipe: show[0], recipeName: show[1],
                        title: "Show it only when it happens",
                        why: "With this rule the text starts hidden, appears for 5 seconds, then hides again.",
                        test: function (f) { return (does(f, "show_for") || does(f, "show")) && onKind(f, a.kind); } }
                ];
                if (a.sound === "yes") {
                    out.push({ kind: "add", role: "sound", type: "audio", why: "It is invisible on stream. It only makes the noise." });
                    out.push({ kind: "set", id: "file", role: "sound", section: "Content", field: { prop: "src" }, skip: true,
                        title: "Pick the sound file", say: "Choose a sound here. Upload one if the list is empty.",
                        test: function (el) { return !!(el.props && el.props.src); } });
                    out.push({ kind: "rule", id: "play", role: "sound", recipe: { follow: "play_follow", sub: "play_sub", bit: "play_cheer", raid: "play_raid" }[a.kind] || "play_follow",
                        recipeName: { follow: "Play on follow", sub: "Play on sub", bit: "Play on cheer", raid: "Play on raid" }[a.kind] || "Play on follow",
                        title: "Play it at the same moment",
                        why: "The sound needs its own rule, so it knows when to play.",
                        test: function (f) { return does(f, "play_media") && onKind(f, a.kind); },
                        adjust: function (f) { if (a.kind !== "sub") { f.filters.alert_types = [a.kind]; f.filters.alert_type = a.kind; } } });
                }
                return out.concat(finish({ kind: "try", watch: ["words"], alert: a.kind, button: k.test,
                    expect: "Your text should pop up with a made-up name." }));
            },
            tips: function () { return ["Change how it moves on the Motion tab.", "Real alerts wait their turn, so two follows never cover each other."]; },
            next: ["raid_confetti", "latest_follower", "scene"]
        },
        {
            id: "sub_goal", icon: "progress",
            title: "Make a sub, follow or bits goal",
            question: "How do I make a sub goal?",
            about: "Counts toward a number you pick, as a bar or as plain numbers.",
            words: ["sub counter", "subscriber goal bar", "subscriber progress bar", "count subs toward a target", "goal bar", "goal tracker", "sub count",
                "follow goal", "follower goal", "bits goal", "count followers"],
            must: ["goal", "sub", "progress"],
            size: { w: 800, h: 160, alert: "instant" }, name: "sub_goal",
            ask: [
                { key: "what", label: "What are you counting?", type: "choice", value: "sub",
                    options: [{ value: "sub", label: "Subs" }, { value: "follow", label: "Follows" }, { value: "bit", label: "Bits" }] },
                { key: "goal", label: "How many is the goal?", type: "number", value: 50, min: 1, max: 100000000 },
                { key: "gifts", label: "Count gifted subs too?", type: "choice", value: "yes", when: function (a) { return a.what === "sub"; },
                    options: [{ value: "yes", label: "Yes, each gift counts" }, { value: "no", label: "No, only people who sub themselves" }] },
                { key: "look", label: "How should it look?", type: "choice", value: "bar",
                    options: [{ value: "bar", label: "A bar that fills up" }, { value: "number", label: "Just the numbers" }] }
            ],
            prefill: function (t, n) {
                var o = t.sub ? { what: "sub" } : t.follow ? { what: "follow" } : t.bit ? { what: "bit" } : {};
                if (countIn(n)) { o.goal = countIn(n); }
                return o;
            },
            templateName: function (a) { return { sub: "sub_goal", follow: "follow_goal", bit: "bits_goal" }[a.what]; },
            roles: { count: "counter", bar: "progress_bar" },
            steps: function (a) {
                var goal = whole(a.goal, 50);
                var gifts = a.gifts !== "no";
                var c = {
                    sub: { plural: "subs", when: "someone subscribes", recipe: "count_subs", name: "Count subs (gifts count each)", title: "Count every sub", test: "Sub" },
                    follow: { plural: "follows", when: "someone follows", recipe: "count_follows", name: "Count follows", title: "Count every follow", test: "Follow" },
                    bit: { plural: "bits", when: "someone cheers", recipe: "count_bits", name: "Add up bits", title: "Add up the bits", test: "Bits" }
                }[a.what];
                var subs = a.what === "sub";
                var out = [
                    { kind: "create" },
                    { kind: "add", role: "count", type: "counter", why: "A counter remembers a number. Yours will hold how many " + c.plural + " you have." },
                    { kind: "rule", id: "count_them", role: "count", recipe: c.recipe, recipeName: c.name,
                        title: c.title,
                        why: "This rule adds to the number each time " + c.when + (subs && gifts ? ", and once for every gifted sub." : "."),
                        inside: function (f) {
                            return subs && !gifts && kindsOf(f).indexOf("giftsub") >= 0
                                ? { say: "This recipe counts gifted subs too. Under Filter, turn Gift sub off, then press Save rule.", step: "filter", kind: "giftsub" } : null;
                        },
                        wrong: function (f) {
                            return does(f, "counter_increment") && subs && !gifts && onKind(f, "sub") && onKind(f, "giftsub")
                                ? "This rule counts gifted subs too, and you asked for none. Open it with Edit, go to Filter and turn Gift sub off." : "";
                        },
                        test: function (f) { return does(f, "counter_increment") && onKind(f, a.what) && (!subs || onKind(f, "giftsub") === gifts); },
                        adjust: function (f) { if (subs && !gifts) { f.filters.alert_types = ["sub", "resub"]; } } },
                    { kind: "set", id: "text", role: "count", section: "Content", field: { prop: "text" },
                        title: "Show the goal next to the count",
                        say: "Change Format to:  {value} / " + goal,
                        why: "{value} is swapped for the real count, so viewers read “12 / " + goal + "”.",
                        test: function (el) { return showsGoal(el, goal); },
                        put: function (el) { el.counter.format = "{value} / " + goal; el.props.text = el.counter.format; } },
                    REMEMBER
                ];
                if (a.look !== "number") {
                    out.push({ kind: "add", role: "bar", type: "progress_bar", why: "The bar shows how close you are." });
                    out.push({ kind: "set", id: "fill", role: "bar", section: "Content", field: { label: "Counter that fills the bar" },
                        title: "Connect the bar to the count",
                        say: function (ctx) { var c = ctx.el("count"); return c ? "Pick " + ctx.counterName(c) + " here." : "Pick your counter here."; },
                        why: "Now the bar grows each time the counter goes up.",
                        test: function (el, ctx) {
                            var c = ctx.el("count");
                            return !!(c && el.progress_source && el.progress_source.counter_id === c.counter.counter_id);
                        },
                        put: function (el, ctx) { el.progress_source.counter_id = ctx.el("count").counter.counter_id; } });
                    out.push({ kind: "set", id: "full", role: "bar", section: "Content", field: { prop: "max" },
                        title: "Say when the bar is full",
                        say: "Set Max value to " + goal + ".",
                        test: function (el) { var p = el.progress_source || {}; return (p.max_kind || "fixed") === "fixed" && Number(p.max) === goal; },
                        put: function (el) { el.progress_source.max_kind = "fixed"; el.progress_source.max = goal; } });
                    out.push({ kind: "look", id: "place", role: "bar", title: "Put them where you like",
                        say: "Drag the numbers and the bar so they don't cover each other. Pull a corner to make one bigger.",
                        test: function (el, ctx) { return !ctx.overlap("count", "bar"); },
                        put: function (el, ctx) { ctx.place("count", 24, 12, 752, 56); ctx.place("bar", 24, 84, 752, 44); } });
                }
                return out.concat(finish({ kind: "try", watch: a.look === "number" ? ["count"] : ["count", "bar"], alert: a.what, button: c.test,
                    expect: a.look === "number" ? "The count should go up." : "The count should go up and the bar should grow." }));
            },
            tips: function () {
                return ["Already have some? Put your current number in the counter's Initial value before you save.",
                    "Test events never change your real count."];
            },
            next: ["raid_confetti", "subathon", "scene"]
        },
        {
            id: "latest_follower", icon: "tag",
            title: "Show the latest follower",
            question: "How do I show my latest follower?",
            about: "A line of text with the name of the last person who followed, subbed, cheered or raided.",
            words: ["newest follower name", "last follower", "most recent follower label", "latest sub name", "latest cheerer", "last sub", "recent follower", "follower label"],
            must: ["latest", "follow", "label"],
            size: { w: 600, h: 80, alert: "instant" }, name: "latest_follower",
            ask: [{ key: "kind", label: "Whose name?", type: "choice", value: "follow", options: [
                { value: "follow", label: "Latest follower" }, { value: "sub", label: "Latest sub" },
                { value: "bit", label: "Latest cheer" }, { value: "raid", label: "Latest raid" }] }],
            prefill: function (t) { return t.sub ? { kind: "sub" } : t.bit ? { kind: "bit" } : t.raid ? { kind: "raid" } : {}; },
            templateName: function (a) { return { follow: "latest_follower", sub: "latest_sub", bit: "latest_cheer", raid: "latest_raid" }[a.kind]; },
            roles: { name: "text" },
            steps: function (a) {
                var k = ALERTS[a.kind];
                return [
                    { kind: "create" },
                    { kind: "add", role: "name", type: "text", why: "The name goes in here." },
                    { kind: "set", id: "first", role: "name", section: "Content", field: { prop: "text" },
                        title: "Choose what it says before the first one",
                        say: "Replace “Hello” with your own words, like “Could be you!”.",
                        why: "This shows until someone new comes along, and again after OBS restarts.",
                        test: function (el) { return String((el.props || {}).text || "").trim() !== "Hello"; },
                        put: function (el) { el.props.text = "Could be you!"; } },
                    { kind: "rule", id: "write", role: "name", recipe: k.recipe, recipeName: k.name,
                        title: "Change it by itself",
                        why: "From now on the text becomes the newest name each time " + k.who + ".",
                        inside: function () { return { say: "Ready to use. Press Save rule. To add words, like “Latest: {username}”, use the Value step first." }; },
                        test: function (f) { return does(f, "set_text") && onKind(f, a.kind) && kindsOf(f).length > 0; } }
                ].concat(finish({ kind: "try", watch: ["name"], alert: a.kind, button: k.test, expect: "The text should change to a made-up name." }));
            },
            tips: function () { return ["Want the last few names instead of one? Use a List block with the “Recent followers” recipe."]; },
            next: ["follow_alert", "sub_goal", "scene"]
        },
        {
            id: "starting_soon", icon: "timer",
            title: "Make a “Starting soon” countdown",
            question: "How do I make a starting soon countdown?",
            about: "A full screen with a title and a timer that counts down to zero.",
            words: ["countdown timer", "starting soon screen", "stream starting timer", "be right back timer", "brb screen", "intro countdown", "waiting screen", "count down"],
            must: ["timer", "starting", "screen"],
            size: { w: 1920, h: 1080, alert: "instant" }, name: "starting_countdown",
            ask: [
                { key: "minutes", label: "How many minutes?", type: "number", value: 5, min: 1, max: 600 },
                { key: "title", label: "What should it say?", type: "text", value: "Starting soon" },
                { key: "scene", label: "Switch to an OBS scene at zero? (its exact name, or leave empty)", type: "text", value: "", optional: true }
            ],
            prefill: function (t, n) {
                var o = minutesPrefill(n, 600) || {};
                if (t.brb) { o.title = "Be right back"; }
                return o;
            },
            roles: { back: "gradient", title: "text", clock: "timer" },
            steps: function (a) {
                var secs = whole(a.minutes, 5) * 60;
                var title = String(a.title || "Starting soon").trim() || "Starting soon";
                var scene = String(a.scene || "").trim();
                var out = [
                    { kind: "create" },
                    { kind: "add", role: "back", type: "gradient", why: "A background, so the screen isn't empty.", box: [0, 0, 1920, 1080] },
                    { kind: "look", id: "cover", role: "back", title: "Fill the whole screen",
                        say: "Drag the corners of the background until it covers the canvas.",
                        test: function (el, ctx) { var d = ctx.model().design; return el.size.w >= d.width * 0.95 && el.size.h >= d.height * 0.95; },
                        put: function (el, ctx) { var d = ctx.model().design; ctx.place("back", 0, 0, d.width, d.height); } },
                    { kind: "add", role: "title", type: "text", why: "Tells people who arrive early what is going on.", box: [360, 330, 1200, 170] },
                    { kind: "set", id: "words", role: "title", section: "Content", field: { prop: "text" },
                        title: "Write the title", say: "Type “" + title + "”, or any words you like.",
                        test: function (el) { var t = String((el.props || {}).text || "").trim(); return !!t && t !== "Hello"; },
                        put: function (el) { el.props.text = title; el.props.font_size = Math.max(110, Number(el.props.font_size) || 0); el.props.text_align = "center"; } },
                    { kind: "add", role: "clock", type: "timer", why: "Counts down by itself as soon as the overlay loads.", box: [660, 540, 600, 200] },
                    { kind: "set", id: "length", role: "clock", section: "Content", field: { prop: "start_seconds" },
                        title: "Set how long it runs", say: "Set Start (seconds) to " + secs + ". That is " + (secs / 60) + (secs === 60 ? " minute." : " minutes."),
                        test: function (el) { return Number((el.props || {}).start_seconds) === secs && (el.props.mode || "count_down") === "count_down"; },
                        put: function (el) { el.props.mode = "count_down"; el.props.start_seconds = secs; el.props.duration_seconds = secs; el.props.font_size = Math.max(140, Number(el.props.font_size) || 0); } }
                ];
                if (scene) {
                    out.push({ kind: "set", id: "scene", role: "clock", section: "Content", field: { prop: "end_scene" },
                        title: "Switch scenes at zero", say: "Type “" + scene + "” in “Switch OBS scene at zero”.",
                        why: "It has to match the scene's name in OBS exactly, and OBS must be connected to Mycelian.",
                        test: function (el) { return String((el.props || {}).end_scene || "").trim() === scene; },
                        put: function (el) { el.props.end_scene = scene; } });
                }
                return out.concat(finish({ kind: "try", watch: ["clock"], expect: "The timer should already be counting down." }));
            },
            tips: function () { return ["The countdown restarts each time OBS loads the overlay, so it starts fresh when you switch to its scene.",
                "To count down to a clock time instead, such as 19:00, pick “Count down to a clock time” as the timer's Mode."]; },
            next: ["chat_poll", "scene", "follow_alert"]
        },
        {
            id: "chat_poll", icon: "poll",
            title: "Run a chat poll on screen",
            question: "How do I run a poll that chat votes on?",
            about: "Viewers vote by typing in chat and the bars move live.",
            words: ["chat vote", "let chat decide", "voting overlay", "poll overlay", "viewers vote", "chat voting"],
            must: ["poll"],
            size: { w: 500, h: 620, alert: "instant" }, name: "chat_vote",
            ask: [{ key: "title", label: "What are you asking chat?", type: "text", value: "What should I play?" }],
            roles: { poll: "poll" },
            steps: function (a) {
                var title = String(a.title || "").trim() || "What should I play?";
                return [
                    { kind: "create" },
                    { kind: "add", role: "poll", type: "poll", why: "It already listens to polls. You don't need to add a rule.", box: [20, 20, 460, 580] },
                    { kind: "set", id: "title", role: "poll", section: "Content", field: { prop: "title" },
                        title: "Write your question", say: "Type “" + title + "” as the title.",
                        test: function (el) { return !!String((el.props || {}).title || "").trim(); },
                        put: function (el) { el.props.title = title; } }
                ].concat(finish({ kind: "try", watch: ["poll"], event: "poll_state", button: "Poll update", expect: "The bars should fill with made-up votes." }));
            },
            tips: function () { return ["Last thing: open Chatbot → Polls in Mycelian, pick this template, type the choices and press Start. Chat votes with the words shown under each choice."]; },
            next: ["giveaway", "scene", "starting_soon"]
        },
        {
            id: "chat_box", icon: "chatbox",
            title: "Show my chat on screen",
            question: "How do I show my chat on screen?",
            about: "Your own chat box, with badges and emotes from Twitch, YouTube and Kick.",
            words: ["chat box", "chat overlay", "show chat on stream", "chat messages on screen", "live chat", "twitch chat on screen", "custom chat", "youtube chat", "kick chat"],
            must: ["chat"],
            size: { w: 500, h: 700, alert: "instant" }, name: "my_chat",
            ask: [{ key: "fade", label: "How many seconds should a message stay? 0 keeps it until newer ones push it out.", type: "number", value: 30, min: 0, max: 3600 }],
            roles: { chat: "chat_box" },
            steps: function (a) {
                var secs = Number(a.fade) === 0 ? 0 : whole(a.fade, 30);
                return [
                    { kind: "create" },
                    { kind: "add", role: "chat", type: "chat_box", why: "It gets your chat by itself. You don't need to add a rule.", box: [20, 20, 460, 660] },
                    { kind: "set", id: "fade", role: "chat", section: "Content", field: { prop: "cb_fade_s" },
                        title: "Choose how long messages stay", say: "Set “Fade out after (seconds)” to " + secs + ".",
                        test: function (el) { return Number((el.props || {}).cb_fade_s) === secs; },
                        put: function (el) { el.props.cb_fade_s = secs; } }
                ].concat(finish({ kind: "try", watch: ["chat"], event: "new-message", button: "Chat message (Twitch)", expect: "Each press should add a made-up message." }));
            },
            tips: function () { return ["Colors, emote size and the space between messages are in the block's Style section.",
                "For YouTube and Kick, turn on Enable YouTube Chat and Enable Kick Chat in the Chat overlay's settings."]; },
            next: ["scene", "chat_poll", "follow_alert"]
        },
        {
            id: "slideshow", icon: "slides",
            title: "Show sponsors or socials in turn",
            question: "How do I show my sponsors or socials one after another?",
            about: "Slides with a picture, a text or both that take turns on screen.",
            words: ["sponsor slideshow", "rotating sponsors", "social media rotation", "logo carousel", "show my socials", "discord and instagram on stream", "rotate messages", "show a message every 10 minutes", "slide show"],
            must: ["sponsor", "social", "slideshow"],
            size: { w: 520, h: 310, alert: "instant" }, name: "my_slides",
            ask: [{ key: "when", label: "When should it show?", type: "choice", value: "always",
                options: [{ value: "always", label: "All the time" }, { value: "every", label: "For a while, every few minutes" }] }],
            roles: { slides: "slideshow" },
            steps: function (a) {
                var out = [
                    { kind: "create" },
                    { kind: "add", role: "slides", type: "slideshow", why: "It starts with three slides you can change.", box: [20, 20, 480, 270] },
                    { kind: "look", id: "fill", role: "slides", title: "Fill in your slides",
                        say: "Under Content, each card is a slide. Type its text, pick a picture, or both. “+ Add a slide” makes more, and the arrows change the order.", button: "My slides are ready" }
                ];
                if (a.when === "every") {
                    out.push({ kind: "set", id: "when", role: "slides", section: "Content", field: { prop: "sld_show" },
                        title: "Choose when it shows", say: "Set “Show it” to “For a while, every few minutes”. The two settings under it say how long and how often.",
                        test: function (el) { return (el.props || {}).sld_show === "every"; },
                        put: function (el) { el.props.sld_show = "every"; } });
                }
                return out.concat(finish({ kind: "try", watch: ["slides"], expect: "The slides should take turns." }));
            },
            tips: function () { return ["Add your pictures under Media first, then they are in each slide's picture list.",
                "The Next slide and Show a slide actions let an alert or a Stream Deck key change the slide."]; },
            next: ["scene", "starting_soon", "chat_box"]
        },
        {
            id: "raid_confetti", icon: "sparkles",
            title: "Throw confetti on a raid",
            question: "How do I throw confetti when I get raided?",
            about: "A burst of confetti over your whole stream.",
            words: ["celebrate raids", "confetti on sub", "confetti on follow", "celebration effect", "particles on raid", "fireworks"],
            must: ["confetti"],
            size: { w: 1920, h: 1080, alert: "instant" }, name: "raid_confetti",
            ask: [{ key: "kind", label: "When should it burst?", type: "choice", value: "raid", options: [
                { value: "raid", label: "On a raid" }, { value: "sub", label: "On a sub" },
                { value: "follow", label: "On a follow" }, { value: "bit", label: "On a cheer (bits)" }] }],
            prefill: function (t) { return t.raid ? { kind: "raid" } : t.sub ? { kind: "sub" } : t.follow ? { kind: "follow" } : t.bit ? { kind: "bit" } : {}; },
            templateName: function (a) { return { raid: "raid_confetti", sub: "sub_confetti", follow: "follow_confetti", bit: "cheer_confetti" }[a.kind]; },
            roles: { confetti: "confetti" },
            steps: function (a) {
                var r = CONFETTI_RECIPES[a.kind];
                return [
                    { kind: "create" },
                    { kind: "add", role: "confetti", type: "confetti", why: "You see nothing until it bursts. The box shows where it lives." },
                    { kind: "rule", id: "burst", role: "confetti", recipe: r[0], recipeName: r[1],
                        title: "Tell it when to burst",
                        why: "It comes with a rule for giveaway winners. Add this one so it bursts when " + ALERTS[a.kind].who + ".",
                        test: function (f) { return does(f, "confetti_burst") && onKind(f, a.kind); } }
                ].concat(finish({ kind: "try", watch: ["confetti"], page: true, alert: a.kind, button: ALERTS[a.kind].test, expect: "Confetti should fly across the preview." }));
            },
            tips: function () { return ["In OBS, keep this source above your game and camera so the confetti falls in front of them."]; },
            next: ["follow_alert", "sub_goal", "scene"]
        },
        {
            id: "death_counter", icon: "hash",
            title: "Make a death counter with a button",
            question: "How do I make a death counter?",
            about: "A number that goes up when you press a button.",
            words: ["count deaths", "death tracker", "count my deaths with a key", "win counter", "counter with a button", "stream deck counter", "manual counter", "fail counter"],
            must: ["death", "counter"],
            size: { w: 500, h: 100, alert: "instant" }, name: "death_counter",
            ask: [
                { key: "label", label: "What are you counting?", type: "text", value: "Deaths" },
                { key: "how", label: "What will you press?", type: "choice", value: "app", options: [
                    { value: "app", label: "A button in Mycelian" }, { value: "deck", label: "A Stream Deck key" }] }
            ],
            prefill: function (t) { var o = {}; if (t.win) { o.label = "Wins"; } if (t.deck) { o.how = "deck"; } return o; },
            roles: { count: "counter" },
            steps: function (a) {
                var label = String(a.label || "").trim() || "Deaths";
                var out = [
                    { kind: "create" },
                    { kind: "add", role: "count", type: "counter", why: "A counter holds the number.", box: [16, 20, 468, 60] },
                    { kind: "set", id: "text", role: "count", section: "Content", field: { prop: "text" },
                        title: "Say what it counts", say: "Change Format to:  " + label + ": {value}",
                        why: "{value} is swapped for the number.",
                        test: function (el) { var f = String((el.counter || {}).format || ""); return f.indexOf("{value}") >= 0 && f.trim() !== "{value}"; },
                        put: function (el) { el.counter.format = label + ": {value}"; el.props.text = el.counter.format; } },
                    REMEMBER
                ];
                if (a.how === "deck") {
                    out.push({ kind: "key", role: "count", name: label + " +1" });
                    out.push({ kind: "rule", id: "press", role: "count", source: "streamdeck",
                        title: "Make the key add 1",
                        why: "The key only sends a signal. This rule says what the signal does.",
                        test: function (f) { return does(f, "counter_increment") && (f.source || {}).kind === "streamdeck" && !!f.source.streamdeck_action; } });
                } else {
                    out.push({ kind: "control", role: "count", label: label });
                }
                return out.concat(finish(a.how === "deck"
                    ? { kind: "try", watch: ["count"], key: true, button: label + " +1", expect: "The number should go up by 1." }
                    : { kind: "try", watch: [], confirm: "The preview only shows how it looks. You'll press the real button in a moment.", expect: "Check that you like how it reads." }));
            },
            tips: function (a) {
                return [a.how === "deck"
                    ? "In the Stream Deck app, drag Mycelian's “Template Action” onto a key, then pick this template and your key's name."
                    : "Your + and − buttons are in Mycelian's Source Controls tab, under this template's name. The overlay has to be showing in OBS."];
            },
            next: ["sub_goal", "scene", "not_reacting"]
        },
        {
            id: "subathon", icon: "hourglass",
            title: "Make a subathon timer",
            question: "How do I make a subathon timer?",
            about: "A clock that counts down, and gains time when people sub or cheer.",
            words: ["marathon timer", "timer that adds time on subs", "subathon clock", "donation timer", "add time when someone subs", "extend stream timer"],
            must: ["subathon", "marathon", "add"],
            size: { w: 800, h: 220, alert: "instant" }, name: "subathon_clock",
            ask: [
                { key: "hours", label: "How many hours does it start with?", type: "number", value: 2, min: 0.1, max: 1000, part: true },
                { key: "bits", label: "Should cheers add time too?", type: "choice", value: "yes",
                    options: [{ value: "yes", label: "Yes, 30 seconds per 100 bits" }, { value: "no", label: "No, only subs" }] }
            ],
            prefill: function (t, n) {
                var hours = Math.round(minutesIn(n, "h") / 0.6) / 100;
                return hours >= 0.1 && hours <= 1000 ? { hours: hours } : {};
            },
            roles: { clock: "subathon_timer" },
            steps: function (a) {
                var secs = whole(Number(a.hours) * 3600, 7200);
                var out = [
                    { kind: "create" },
                    { kind: "add", role: "clock", type: "subathon_timer", why: "It remembers its time, even if OBS or Mycelian restarts.", box: [20, 20, 760, 180] },
                    { kind: "set", id: "start", role: "clock", section: "Content", field: { prop: "initial_s" },
                        title: "Set the starting time", say: "Set Starting time (seconds) to " + secs + ". That is " + (secs / 3600) + (secs === 3600 ? " hour." : " hours."),
                        test: function (el) { return Number((el.props || {}).initial_s) === secs; },
                        put: function (el) { el.props.initial_s = secs; } },
                    { kind: "rule", id: "subs", role: "clock", recipe: "any_sub_time", recipeName: "Any sub adds a minute (gifts count each)",
                        title: "Add time for subs",
                        why: "The timer starts with a rule for this. Open it if you want a different amount.",
                        test: function (f) { return does(f, "subathon_add") && onKind(f, "sub"); } }
                ];
                if (a.bits !== "no") {
                    out.push({ kind: "rule", id: "bits", role: "clock", recipe: "bits_time", recipeName: "Bits add time",
                        title: "Add time for cheers", why: "Every 100 bits adds 30 seconds. You can change the amount in the rule's Value step.",
                        test: function (f) { return does(f, "subathon_add") && onKind(f, "bit"); } });
                }
                return out.concat(finish({ kind: "try", watch: ["clock"], alert: "sub", button: "Sub", expect: "The clock should gain time." }));
            },
            tips: function () { return ["The clock waits for you. Start, pause and add time by hand in Mycelian's Source Controls tab."]; },
            next: ["sub_goal", "raid_confetti", "scene"]
        },
        {
            id: "heart_rate", icon: "chart",
            title: "Chart my heart rate",
            question: "How do I show my heart rate as a chart?",
            about: "A live line of your heart rate while you play.",
            words: ["heart rate monitor overlay", "bpm graph", "pulse on stream", "heartbeat chart", "show my bpm", "heart rate graph"],
            must: ["heart"],
            size: { w: 700, h: 300, alert: "instant" }, name: "heart_chart",
            ask: [{ key: "minutes", label: "How many minutes should fit on the chart?", type: "number", value: 5, min: 1, max: 60 }],
            prefill: function (t, n) { return minutesPrefill(n, 60) || {}; },
            roles: { chart: "live_chart" },
            steps: function (a) {
                var secs = whole(a.minutes, 5) * 60;
                return [
                    { kind: "create" },
                    { kind: "add", role: "chart", type: "live_chart", why: "It is set up for heart rate already.", box: [20, 20, 660, 260] },
                    { kind: "set", id: "window", role: "chart", section: "Content", field: { prop: "window_s" },
                        title: "Choose how much it shows", say: "Set the seconds on the chart to " + secs + ".",
                        test: function (el) { return Number((el.props || {}).window_s) === secs; },
                        put: function (el) { el.props.window_s = secs; } },
                    { kind: "rule", id: "plot", role: "chart", recipe: "heart_chart", recipeName: "Plot my heart rate",
                        title: "Feed it your heart rate", why: "This rule adds a point each time your monitor sends a new number.",
                        test: function (f) { return does(f, "chart_add") && listensTo(f, "heart_rate_update"); } }
                ].concat(finish({ kind: "try", watch: ["chart"], event: "heart_rate_update", button: "Heart rate update", expect: "A point should appear. Press it a few times to draw a line." }));
            },
            tips: function () { return ["Connect your monitor in Mycelian under Settings → Heart Rate. The line starts as soon as it sends a number."]; },
            next: ["death_counter", "scene", "sub_goal"]
        },
        {
            id: "giveaway", icon: "wheel",
            title: "Make a giveaway screen",
            question: "How do I make a giveaway screen?",
            about: "A wheel with everyone who entered. It lands on the real winner, whose name shows underneath.",
            words: ["giveaway wheel", "raffle screen", "draw a winner on stream", "spin a wheel for a winner", "prize draw", "pick a random viewer", "winner wheel"],
            must: ["giveaway", "wheel", "winner"],
            size: { w: 900, h: 1000, alert: "instant" }, name: "giveaway_screen",
            ask: [{ key: "confetti", label: "Confetti for the winner?", type: "choice", value: "yes",
                options: [{ value: "yes", label: "Yes" }, { value: "no", label: "No" }] }],
            roles: { wheel: "wheel", winner: "text", confetti: "confetti" },
            steps: function (a) {
                var out = [
                    { kind: "create" },
                    { kind: "add", role: "wheel", type: "wheel", why: "Everyone who enters gets a slice.", box: [100, 40, 700, 700] },
                    { kind: "rule", id: "spin", role: "wheel", recipe: "giveaway_spin", recipeName: "Spin for the giveaway winner",
                        title: "Connect it to your giveaway",
                        why: "Mycelian draws the winner fairly. The wheel fills with the people who entered and stops on that name.",
                        test: function (f) { return does(f, "wheel_spin") && listensTo(f, "giveaway_winner"); } },
                    { kind: "add", role: "winner", type: "text", why: "Shows the winner's name in big letters.", box: [100, 800, 700, 120] },
                    { kind: "rule", id: "name", role: "winner", recipe: "giveaway_name", recipeName: "Giveaway winner's name",
                        title: "Write the winner's name", why: "The text changes to the name when the winner is drawn.",
                        test: function (f) { return does(f, "set_text") && listensTo(f, "giveaway_winner"); } }
                ];
                if (a.confetti !== "no") {
                    out.push({ kind: "add", role: "confetti", type: "confetti", why: "It already bursts when a giveaway winner is drawn, so there is no rule to add." });
                }
                return out.concat(finish({ kind: "try", watch: ["wheel", "winner"], event: "giveaway_winner", button: "Giveaway winner", expect: "The wheel should spin and stop on a made-up name." }));
            },
            tips: function () { return ["Run the giveaway from Chatbot → Giveaways in Mycelian. The wheel spins when you draw the winner.",
                "To keep the name a secret until the wheel stops, add a wait to the text's rule (Action step)."]; },
            next: ["raid_confetti", "chat_poll", "scene"]
        },
        {
            id: "scene", icon: "scenes", where: "scene",
            title: "Put chat and alerts in one scene",
            question: "How do I put chat and alerts together?",
            about: "One page that holds several overlays, so OBS needs only one browser source.",
            words: ["combine overlays", "one browser source for everything", "scene with chat and alerts", "put overlays together", "several overlays on one source",
                "chat overlay", "show chat on stream", "chat box"],
            must: ["scene", "chat", "together"],
            ask: [{ key: "name", label: "What should the scene be called?", type: "text", value: "Stream overlay" }],
            steps: function (a) {
                return [
                    { kind: "scene_open" },
                    { kind: "scene_new", name: String(a.name || "").trim() || "Stream overlay" },
                    { kind: "scene_add", id: "add_chat", template: "chat", what: "chat", why: "Mycelian's own chat overlay." },
                    { kind: "scene_add", id: "add_alerts", template: "alerts", what: "alerts", why: "Your alerts play here, with the look you set up in Alerts." },
                    { kind: "look", id: "place", scene: true, title: "Put them where you want",
                        say: "Drag a box to move it and pull its handles to resize it. The canvas is your whole stream picture.", button: "Looks good" },
                    { kind: "scene_save" },
                    { kind: "obs" }
                ];
            },
            tips: function () { return ["Remove your old separate chat and alert sources from OBS. Otherwise alerts play twice.",
                "Anything you make with a guide shows up in the scene's list too. Click it to add it."]; },
            next: ["follow_alert", "sub_goal", "starting_soon"]
        },
        {
            id: "not_reacting", icon: "alert", where: "check",
            title: "My overlay doesn't react",
            question: "Why doesn't my overlay react?",
            about: "Checks one of your overlays step by step until the problem turns up.",
            words: ["overlay not working", "nothing happens", "alert not showing", "overlay broken", "doesn't show in obs", "rule not working", "nothing shows up", "fix my overlay",
                "not updating", "stopped working"],
            must: ["broken"],
            ask: [{ key: "template", label: "Which overlay?", type: "template" }],
            steps: function () {
                return [
                    { kind: "check", id: "open", check: "open" },
                    { kind: "check", id: "has_rule", check: "has_rule" },
                    { kind: "check", id: "rules_on", check: "rules_on" },
                    { kind: "check", id: "right_alert", check: "right_alert" },
                    { kind: "save" },
                    { kind: "try", watch: "any", any: true, expect: "The overlay should change." },
                    { kind: "obs" }
                ];
            },
            tips: function () {
                return ["If it reacts in the preview and OBS shows it, the event isn't reaching Mycelian. Check that your account is connected in Settings, and that this alert type is switched on under Alerts.",
                    "Use the Test button on the Alerts page to send a full test through OBS."];
            },
            next: ["follow_alert", "scene", "sub_goal"]
        }
    ];

    /* ------------------------------------------------------------ matching a question */

    var STOP = ("a an the i im my me we you your it its is are be do does did done how can could would should will to of for on in at by from with and or so that this " +
        "make makes making create creating build building set setup up get getting want need like have has please help way new some something someone when whenever " +
        "stream streaming twitch overlay overlays obs spore studio mycelian widget block guide show showing display put use using if add adding").split(" ");
    /* Everyday words -> the word the guides use. */
    var SAME = {
        subs: "sub", subscriber: "sub", subscribers: "sub", subscribe: "sub", subscribes: "sub", subscribed: "sub", subscription: "sub", subscriptions: "sub", subbing: "sub", resub: "sub",
        follower: "follow", followers: "follow", follows: "follow", followed: "follow", following: "follow",
        bits: "bit", cheer: "bit", cheers: "bit", cheerer: "bit", cheered: "bit", cheering: "bit",
        raids: "raid", raided: "raid", raider: "raid", raiders: "raid", raiding: "raid",
        alerts: "alert", notification: "alert", notifications: "alert", popup: "alert", popups: "alert", pop: "alert",
        goals: "goal", target: "goal", milestone: "goal", bar: "progress", bars: "progress",
        last: "latest", newest: "latest", recent: "latest", name: "label", names: "label", text: "label",
        countdown: "timer", clock: "timer", timers: "timer", count: "counter", counting: "counter", counts: "counter", counters: "counter", tracker: "counter", tally: "counter",
        start: "starting", starts: "starting", soon: "starting", intro: "starting", waiting: "starting", brb: "brb", break: "brb",
        page: "screen", vote: "poll", votes: "poll", voting: "poll", polls: "poll", decide: "poll",
        celebrate: "confetti", celebration: "confetti", fireworks: "confetti", particles: "confetti",
        deaths: "death", died: "death", die: "death", dying: "death", fail: "death", fails: "death", wins: "win",
        subathons: "subathon", extend: "marathon", raffle: "giveaway", raffles: "giveaway", giveaways: "giveaway", prize: "giveaway", draw: "winner", winners: "winner", spin: "wheel", roulette: "wheel",
        heartrate: "heart", heartbeat: "heart", bpm: "heart", pulse: "heart", hr: "heart", graph: "chart",
        sponsors: "sponsor", socials: "social", slides: "slideshow", carousel: "slideshow", rotating: "rotate", rotation: "rotate",
        scenes: "scene", combine: "together", combined: "together", several: "together", multiple: "together", merge: "together", chatbox: "chat",
        broke: "broken", fix: "broken", nothing: "broken", problem: "broken", stuck: "broken", not: "broken", doesnt: "broken", isnt: "broken", dont: "broken", wont: "broken", stopped: "broken", why: "broken", react: "broken", reacting: "broken",
        streamdeck: "deck", hotkey: "deck", key: "deck", hours: "hour", minutes: "minute", mins: "minute"
    };

    function tokens(text) {
        var out = [];
        String(text || "").toLowerCase().replace(/[’']/g, "").split(/[^a-z0-9]+/).forEach(function (w) {
            if (!w || STOP.indexOf(w) >= 0) { return; }
            w = SAME[w] || w;
            if (out.indexOf(w) < 0) { out.push(w); }
        });
        return out;
    }

    /* One letter wrong, missing, extra or swapped ("confeti", "gaol"); short words must be exact. */
    function near(a, b) {
        if (a === b) { return true; }
        if (Math.min(a.length, b.length) < 4 || Math.abs(a.length - b.length) > 1) { return false; }
        var i = 0;
        while (i < a.length && a.charAt(i) === b.charAt(i)) { i += 1; }
        var ra = a.slice(i);
        var rb = b.slice(i);
        if (ra.slice(1) === rb.slice(1) || ra.slice(1) === rb || ra === rb.slice(1)) { return true; }
        return ra.length > 1 && rb.length > 1 && ra.charAt(0) === rb.charAt(1) && ra.charAt(1) === rb.charAt(0) && ra.slice(2) === rb.slice(2);
    }

    var index = null;
    /* guide id -> { word: weight }: the question's own words count most, and words few guides share. */
    function wordIndex() {
        if (index) { return index; }
        index = { guides: {}, spread: {} };
        GUIDES.forEach(function (g) {
            var w = {};
            (g.words || []).forEach(function (t) { tokens(t).forEach(function (k) { w[k] = Math.max(w[k] || 0, 1); }); });
            tokens(g.question + " " + g.title).forEach(function (k) { w[k] = Math.max(w[k] || 0, 1.5); });
            (g.must || []).forEach(function (k) { w[k] = 2; });
            index.guides[g.id] = w;
            Object.keys(w).forEach(function (k) { index.spread[k] = (index.spread[k] || 0) + 1; });
        });
        return index;
    }

    /*
     * Rank the guides for a question. { sure, results: [{ guide, score, answers }] }. sure: the
     * first result is about what was asked; otherwise they are only the closest ones, and the
     * window says so. An empty question lists every guide.
     */
    function match(text) {
        var words = tokens(text);
        var known = {};
        if (!words.length) {
            return { sure: false, empty: true, results: GUIDES.map(function (g) { return { guide: g, score: 0, answers: {} }; }) };
        }
        var idx = wordIndex();
        var numbers = numbersIn(text);
        var asked = words.filter(function (w) { return !/^\d+(k|h|hrs?|m|mins?|s|secs?)?$/.test(w); });
        var rows = GUIDES.map(function (g) {
            var table = idx.guides[g.id];
            var score = 0;
            var hits = 0;
            var must = false;
            asked.forEach(function (w) {
                /* A word of another guide isn't a typo ("chat" and "chart"). */
                var key = Object.prototype.hasOwnProperty.call(table, w) ? w : Object.prototype.hasOwnProperty.call(idx.spread, w) ? "" : Object.keys(table).filter(function (k) { return near(w, k); })[0];
                if (!key) { return; }
                known[key] = true;
                hits += 1;
                score += table[key] * (1 + 2 / idx.spread[key]) * (key === w ? 1 : 0.8);
                if ((g.must || []).indexOf(key) >= 0) { must = true; }
            });
            var share = asked.length ? hits / asked.length : 0;
            return { guide: g, score: score * (0.5 + share / 2), share: share, must: must, answers: {} };
        }).sort(function (a, b) { return b.score - a.score || GUIDES.indexOf(a.guide) - GUIDES.indexOf(b.guide); });
        rows.forEach(function (r) {
            if (r.guide.prefill) { r.answers = r.guide.prefill(known, numbers) || {}; }
        });
        var best = rows[0];
        var sure = !!(best && best.must && best.share >= 0.5);
        var keep = rows.filter(function (r) { return r.score > 0 && (!sure || r.score >= best.score * 0.45); });
        /* Nothing in common at all: the most asked-for guides, still marked as "closest". */
        if (!keep.length) { keep = rows.slice(0, 4); }
        return { sure: sure, results: keep.slice(0, 5) };
    }

    function byId(id) { return GUIDES.filter(function (g) { return g.id === id; })[0] || null; }

    /* The answers a guide starts with: its defaults, then what the question already said. */
    function defaults(guide, given) {
        var out = {};
        (guide.ask || []).forEach(function (q) { out[q.key] = given && given[q.key] != null ? given[q.key] : q.value; });
        return out;
    }

    root.SporeGuides = {
        GUIDES: GUIDES, byId: byId, match: match, defaults: defaults,
        _internals: { tokens: tokens, near: near, kindsOf: kindsOf, does: does, onKind: onKind, listensTo: listensTo, numbersIn: numbersIn, showsGoal: showsGoal }
    };
})(typeof window !== "undefined" ? window : this);
