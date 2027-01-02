/*
 * Spore Studio: the rule window's fields for rules that follow the stream itself.
 *
 *   - live values that update themselves: your channel's numbers, OBS, your own variables
 *   - events of the stream, OBS (with "which scene") and "Every few minutes"
 *   - one line that says what is missing: no account connected, OBS off, an unknown variable
 *
 * What is connected and which scenes, audio sources and variables exist comes from
 * /api/spore-studio/live-info. It is asked again while such a field is on screen, so the line goes
 * away by itself once OBS runs. editor.js passes its form helpers once: SporeLiveRules.use({...}).
 */
(function () {
    "use strict";

    var INFO_URL = "/api/spore-studio/live-info";
    var FRESH_MS = 10000;
    var PLATFORM = { twitch: "Twitch", youtube: "YouTube", kick: "Kick" };
    /* Numbers of several platforms add up; of words, the first platform that has one is shown. */
    var ADDS_UP = { followers: true, subs: true, sub_points: true, viewers: true, chat_messages: true };
    var EVENT_CHECKS = {
        obs_scene_changed: { field: "scene", list: "scenes", label: "Only for this scene", what: "scene", every: "Every scene" },
        obs_mute_changed: { field: "input", list: "inputs", label: "Only for this audio source", what: "audio source", every: "Every audio source" }
    };
    var STREAM_EVENTS = ["stream_started", "stream_ended", "stream_platform_change"];

    var H = {};
    var info = null;
    var askedAt = 0;
    var asking = null;
    var watchers = [];
    var timer = null;
    var seq = 0;

    function use(helpers) { H = helpers || {}; }

    /* ---------------------------------------------------------------- what is connected */

    function ask() {
        if (asking || (info && Date.now() - askedAt < FRESH_MS)) { return asking || Promise.resolve(info); }
        asking = fetch(INFO_URL).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; })
            .then(function (got) {
                asking = null;
                askedAt = Date.now();
                // A failed question keeps what was known: better than claiming nothing is connected.
                if (got && typeof got === "object") { info = got; }
                repaint();
                return info;
            });
        return asking;
    }

    function repaint() {
        watchers = watchers.filter(function (w) { return w.node.isConnected !== false; });
        watchers.forEach(function (w) { w.paint(); });
        clearTimeout(timer);
        timer = null;
        if (watchers.length) { timer = setTimeout(ask, FRESH_MS + 50); }
    }

    /* paint() now and every time the answer changes, for as long as node is on the page. */
    function watch(node, paint) {
        paint();
        setTimeout(function () {
            watchers.push({ node: node, paint: paint });
            ask().then(repaint);
        }, 0);
    }

    function accounts() { return (info && info.accounts) || []; }
    function offers(key) { return (info && info.offers && info.offers[key]) || null; }
    function obs() { return (info && info.obs) || {}; }
    function variables() { return (info && info.variables) || []; }
    function names(ids) {
        var words = ids.map(function (p) { return PLATFORM[p] || p; });
        return words.length > 1 ? words.slice(0, -1).join(", ") + " or " + words[words.length - 1] : words[0] || "";
    }
    function blank(v) { return !String(v == null ? "" : v).trim(); }

    /* ---------------------------------------------------------------- live values */

    function owns(sourceId) { return /^(channel\.|obs\.|variable$)/.test(String(sourceId || "")); }
    function channelKey(spec) {
        var s = String((spec && spec.source) || "");
        return s.indexOf("channel.") === 0 ? s.slice(8) : "";
    }

    /* Why a live value can't be read at all: {text, fix}, or null. Same words as the server's check. */
    function problem(spec) {
        var s = String((spec && spec.source) || "");
        if (!blank(spec && spec.source_id)) { return null; }
        if (s === "obs.in_scene") { return { text: "No OBS scene is picked for the live value.", fix: "pick the scene on the Source step." }; }
        if (s === "obs.muted") { return { text: "No audio source is picked for the live value.", fix: "pick the audio source on the Source step." }; }
        if (s === "variable") { return { text: "No variable is picked for the live value.", fix: "pick the variable on the Source step." }; }
        return null;
    }

    /* Which one, in words: the platform, scene, audio source or variable. */
    function words(spec) {
        var id = String((spec && spec.source_id) || "").trim();
        return channelKey(spec) ? (PLATFORM[id] || id) : id;
    }

    /* A believable value for the test event. undefined: editor.js has its own. */
    function sample(spec) {
        var s = String((spec && spec.source) || "");
        if (s === "channel.is_live" || s === "obs.in_scene" || s === "obs.recording" || s === "obs.muted") { return true; }
        if (s === "obs.scene") { return (obs().scenes || [])[0] || "Gameplay"; }
        if (s === "variable") {
            var mine = variables().filter(function (v) { return same(v.name, spec.source_id); })[0];
            return mine ? mine.value : "sample";
        }
        return undefined;
    }

    /* A button of Preview's own that changes this value (preview_mocks.py), or "". */
    function hasTestButton(spec) {
        var s = String((spec && spec.source) || "");
        if (s === "channel.is_live" || s === "channel.uptime") { return "You are live"; }
        if (s === "obs.scene" || s === "obs.in_scene") { return "OBS: another scene"; }
        return "";
    }

    function same(a, b) { return String(a == null ? "" : a).trim().toLowerCase() === String(b == null ? "" : b).trim().toLowerCase(); }

    /* ---------------------------------------------------------------- what is missing */

    var NO_ACCOUNT = "No Twitch, YouTube or Kick account is connected, so Mycelian can't tell when you are live. Connect one in Mycelian's Settings.";

    function obsMissing() {
        if (!obs().enabled) { return "OBS isn't set up in Mycelian yet. Turn it on in Settings \u2192 OBS."; }
        if (!obs().connected) { return "OBS isn't connected right now. Start OBS, or check Settings \u2192 OBS."; }
        return "";
    }

    function missingForValue(spec) {
        if (!info) { return ""; }
        var s = String((spec && spec.source) || "");
        var id = String((spec && spec.source_id) || "").trim();
        if (s.indexOf("obs.") === 0) {
            var off = obsMissing();
            if (off || !id) { return off; }
            if (s === "obs.in_scene" && !has(obs().scenes, id)) { return "OBS has no scene called \u201c" + id + "\u201d right now."; }
            if (s === "obs.muted" && !has(obs().inputs, id)) { return "OBS has no audio source called \u201c" + id + "\u201d right now."; }
            return "";
        }
        if (s === "variable") {
            if (id && !variables().some(function (v) { return same(v.name, id); })) {
                return "There is no variable called \u201c" + id + "\u201d yet. It shows up here as soon as a chatbot command or a connector sets it.";
            }
            return "";
        }
        var key = channelKey(spec);
        if (!key) { return ""; }
        if (id && accounts().indexOf(id) < 0) {
            return (PLATFORM[id] || id) + " isn't connected. Connect it in Mycelian's Settings.";
        }
        if (!accounts().length) {
            return key === "is_live" || key === "uptime" ? NO_ACCOUNT
                : "No Twitch, YouTube or Kick account is connected. Connect one in Mycelian's Settings.";
        }
        var who = offers(key);
        if (who && who.length && !who.some(function (p) { return accounts().indexOf(p) >= 0; })) {
            return "Only " + names(who) + " can tell this, and that isn't connected. Connect it in Mycelian's Settings.";
        }
        return "";
    }

    function has(list, name) { return (list || []).some(function (x) { return String(x) === String(name); }); }

    function missingForEvents(feed) {
        if (!info) { return ""; }
        var events = (feed.source && feed.source.events) || [];
        var any = function (list) { return events.some(function (e) { return list.indexOf(e) >= 0; }); };
        var t = feed.source.timer;
        var out = [];
        if (!accounts().length && (any(STREAM_EVENTS) || (any(["timer_tick"]) && t && t.only_live))) { out.push(NO_ACCOUNT); }
        if (events.some(function (e) { return e.indexOf("obs_") === 0; })) {
            var off = obsMissing();
            if (off) { out.push(off); }
        }
        return out.join(" ");
    }

    function missingLine(text) {
        var box = document.createElement("div");
        box.className = "ss-callout ss-callout--warn ss-live-missing";
        box.setAttribute("role", "status");
        box.setAttribute("data-fd", "missing");
        var said = null;
        watch(box, function () {
            var now = text();
            if (now === said) { return; }
            said = now;
            box.hidden = !now;
            box.textContent = now;
        });
        return box;
    }

    /* ---------------------------------------------------------------- fields */

    /* A text box with the known names to pick from; a name that isn't known (OBS is closed) stays typed. */
    function namePicker(current, list, placeholder, onChange) {
        var wrap = document.createElement("div");
        var input = H.inputEl("text", current || "", function (v) { onChange(String(v || "").trim()); });
        var dl = document.createElement("datalist");
        dl.id = "ss-live-names-" + (seq += 1);
        input.setAttribute("list", dl.id);
        input.setAttribute("data-fd", "live-name");
        input.placeholder = placeholder;
        input.style.width = "100%";
        wrap.appendChild(input);
        wrap.appendChild(dl);
        var shown = "";
        watch(wrap, function () {
            var rows = list();
            if (rows.join("\n") === shown) { return; }
            shown = rows.join("\n");
            dl.textContent = "";
            rows.forEach(function (name) {
                var op = document.createElement("option");
                op.value = name;
                dl.appendChild(op);
            });
        });
        return wrap;
    }

    /* The rows under "Live value" for the sources this file owns. */
    function detail(host, spec, onChange, redraw) {
        var s = String(spec.source || "");
        var set = function (v) {
            if (blank(v)) { delete spec.source_id; } else { spec.source_id = String(v); }
            onChange();
            if (redraw) { redraw(); }
        };
        var key = channelKey(spec);
        if (key && key !== "chat_messages") {
            var from = document.createElement("div");
            var drawn = null;
            watch(from, function () {
                var who = offers(key) || (key === "is_live" || key === "uptime" ? Object.keys(PLATFORM) : null) || Object.keys(PLATFORM);
                if (who.join() === drawn) { return; }
                drawn = who.join();
                from.textContent = "";
                if (who.length < 2 && blank(spec.source_id)) { return; }
                var all = ADDS_UP[key] ? "All my accounts together"
                    : key === "is_live" || key === "uptime" ? "Any of my accounts" : "The first one that has it";
                var sel = H.buildChoiceSelect(spec.source_id || "", [{ id: "", label: all }].concat(who.map(function (p) {
                    return { id: p, label: PLATFORM[p] || p };
                })), set);
                sel.setAttribute("data-fd", "live-from");
                from.appendChild(H.formRow("From", sel, "Which platform to read it from"));
            });
            host.appendChild(from);
        } else if (s === "obs.in_scene") {
            host.appendChild(H.formRow("OBS scene", namePicker(spec.source_id, function () { return obs().scenes || []; }, "Scene name in OBS", set),
                "Pick a scene of the list, or type its name as it is in OBS"));
        } else if (s === "obs.muted") {
            host.appendChild(H.formRow("Audio source", namePicker(spec.source_id, function () { return obs().inputs || []; }, "Like Mic/Aux", set),
                "Pick an audio source of the list, or type its name as it is in OBS"));
        } else if (s === "variable") {
            host.appendChild(H.formRow("Variable", namePicker(spec.source_id, function () {
                return variables().map(function (v) { return String(v.name); });
            }, "deaths", function (v) { set(v.replace(/^\{?\s*(global\.)?|\s*\}?$/gi, "")); }),
                "The name between {global. and } in a chatbot command or connector"));
        }
        host.appendChild(missingLine(function () { return missingForValue(spec); }));
    }

    /* ---------------------------------------------------------------- events */

    function checkRow(feed, field) {
        return ((feed.filters && feed.filters.rules) || []).filter(function (r) {
            return r && r.field === field && (r.op || "eq") === "eq";
        })[0] || null;
    }

    /* "Only for this scene": one ordinary check of the Filter step, set from here. */
    function setCheck(feed, field, value) {
        var rules = feed.filters.rules;
        var row = checkRow(feed, field);
        if (blank(value)) {
            if (row) { rules.splice(rules.indexOf(row), 1); }
        } else if (row) {
            row.value = value;
        } else {
            rules.push({ field: field, op: "eq", value: value });
        }
    }

    function fillTimer(feed, defaults) {
        var s = feed.source;
        if ((s.events || []).indexOf("timer_tick") < 0) { return; }
        var d = defaults || {};
        var t = s.timer && typeof s.timer === "object" ? s.timer : (s.timer = {});
        var minutes = Number(t.minutes);
        t.minutes = minutes > 0 ? Math.min(d.max_minutes || 1440, Math.max(0.1, minutes)) : (d.minutes || 15);
        t.spread = Math.min(t.minutes / 2, Math.max(0, Number(t.spread) || 0));
        t.only_live = !!t.only_live;
    }

    function num(n) { return String(Math.round(Number(n) * 100) / 100); }

    /* "Every 15 minutes, give or take 2, while you are live" */
    function timerWords(t) {
        t = t || {};
        var m = Number(t.minutes) > 0 ? Number(t.minutes) : 15;
        return (m === 1 ? "Every minute" : "Every " + num(m) + " minutes") +
            (Number(t.spread) > 0 ? ", give or take " + num(t.spread) : "") + (t.only_live ? ", while you are live" : "");
    }

    /* The scene or audio source an event rule waits for, for summaries ("OBS scene changes: Gameplay"). */
    function eventWords(name, feed) {
        if (name === "timer_tick") { return timerWords(feed.source && feed.source.timer); }
        var c = EVENT_CHECKS[name];
        var row = c && feed.filters ? checkRow(feed, c.field) : null;
        return row && !blank(row.value) ? String(row.value) : "";
    }

    /* The rows under the event cards for the events this file owns. */
    function eventFields(host, feed, onChange, redraw) {
        var events = feed.source.events || [];
        var mine = events.filter(function (e) {
            return e === "timer_tick" || e.indexOf("obs_") === 0 || STREAM_EVENTS.indexOf(e) >= 0;
        });
        if (!mine.length) { return; }
        var box = document.createElement("div");
        box.className = "ss-live-fields";
        if (mine.indexOf("timer_tick") >= 0) {
            fillTimer(feed);
            var t = feed.source.timer;
            var number = function (label, key, min, step, tip) {
                var input = H.numberEl(t[key], function (v) {
                    t[key] = Number(v);
                    fillTimer(feed);
                    onChange();
                    if (redraw) { redraw(); }
                    return t[key];
                });
                input.min = String(min);
                input.step = String(step);
                input.setAttribute("data-fd", "timer-" + key);
                box.appendChild(H.formRow(label, input, tip));
            };
            number("Every (minutes)", "minutes", 0.1, 1, "How long to wait between two runs. 0.5 is 30 seconds.");
            number("Give or take (minutes)", "spread", 0, 1,
                "Makes it less regular: 15 with give or take 5 runs after 10 to 20 minutes. 0 is always the same. At most half the time above.");
            var live = H.formRowCheckbox("Only while you are live", t.only_live, function (on) {
                t.only_live = !!on;
                onChange();
                if (redraw) { redraw(); }
            }, "Counts from the start of your stream and stops when it ends");
            var cb = live.querySelector("input");
            if (cb) { cb.setAttribute("data-fd", "timer-live"); }
            box.appendChild(live);
        }
        Object.keys(EVENT_CHECKS).forEach(function (name) {
            if (mine.indexOf(name) < 0) { return; }
            var c = EVENT_CHECKS[name];
            var row = checkRow(feed, c.field);
            box.appendChild(H.formRow(c.label, namePicker(row ? row.value : "", function () { return obs()[c.list] || []; }, c.every, function (v) {
                setCheck(feed, c.field, v);
                onChange();
                if (redraw) { redraw(); }
            }), "Pick one of the list, or type its name as it is in OBS. Leave it empty for every " + c.what + "."));
            if (row && events.length > 1) {
                var note = document.createElement("div");
                note.className = "ss-binding-row__hint";
                note.textContent = "The other events have no " + c.what + ", so they don't run this rule now. Make a second rule for them.";
                box.appendChild(note);
            }
        });
        box.appendChild(missingLine(function () { return missingForEvents(feed); }));
        host.appendChild(box);
    }

    window.SporeLiveRules = {
        use: use, ask: ask, owns: owns, problem: problem, words: words, sample: sample, hasTestButton: hasTestButton, detail: detail,
        eventFields: eventFields, eventWords: eventWords, fillTimer: fillTimer, timerWords: timerWords,
        missingForValue: missingForValue, missingForEvents: missingForEvents,
        info: function () { return info; }
    };
})();
