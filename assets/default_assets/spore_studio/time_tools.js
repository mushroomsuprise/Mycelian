/*
 * Spore Studio time tools: the Design tab parts of the Clock and Timer blocks (ready-made
 * formats, time zones, countdowns to a clock time or date, what happens at zero).
 *
 * The text itself comes from spore_time_core.js, which the overlay uses too. editor.js hands in
 * a kit of form helpers (see panelKit there), so nothing here knows the editor's state.
 */
(function () {
    "use strict";

    var STC = window.SporeTimeCore;

    /* ------------------------------------------------------------ clock formats */

    /* `text`: what the format is, in front of an example in the clock's own language. */
    var CLOCK_FORMATS = [
        { value: "HH:mm:ss", text: "24 hours, with seconds" },
        { value: "HH:mm", text: "24 hours" },
        { value: "{h}:mm {ampm}", text: "12 hours" },
        { value: "{h}:mm:ss {ampm}", text: "12 hours, with seconds" },
        { value: "{weekday} HH:mm", text: "Weekday and 24 hours" },
        { value: "{weekday} {h}:mm {ampm}", text: "Weekday and 12 hours" },
        { value: "{date}", text: "Date" },
        { value: "{weekday}, {date}", text: "Weekday and date" },
        { value: "{date_short}", text: "Short date" },
        { value: "{weekday}", text: "Weekday" }
    ];
    var CLOCK_TOKEN_HELP = "HH, mm and ss: hours (24), minutes and seconds. {h} or {hh}: hours (12). {ampm}: AM or PM. " +
        "{weekday} {weekday_short} {day} {month} {month_short} {month_number} {year} {date} {date_short}";

    var LANGUAGES = [
        ["", "This computer's language"], ["cs", "Čeština"], ["da", "Dansk"], ["de", "Deutsch"],
        ["en-GB", "English (UK)"], ["en-US", "English (US)"], ["es", "Español"], ["fr", "Français"],
        ["it", "Italiano"], ["hu", "Magyar"], ["nl", "Nederlands"], ["nb", "Norsk"], ["pl", "Polski"],
        ["pt-BR", "Português (Brasil)"], ["pt-PT", "Português (Portugal)"], ["ro", "Română"], ["fi", "Suomi"],
        ["sv", "Svenska"], ["tr", "Türkçe"], ["el", "Ελληνικά"], ["ru", "Русский"], ["uk", "Українська"],
        ["ja", "日本語"], ["ko", "한국어"], ["zh-CN", "中文（简体）"], ["zh-TW", "中文（繁體）"]
    ];

    function usesWords(format) {
        return /\{(weekday|weekday_short|month|month_short|date|date_short)\}/.test(String(format || ""));
    }

    function clockExample(format, language) {
        var d = new Date();
        return STC.clockText({ format: format, language: language },
            new Date(d.getFullYear(), d.getMonth(), d.getDate(), 19, 5, 30));
    }

    /* ------------------------------------------------------------ time zones */

    var COMMON_ZONES = [
        "America/Los_Angeles", "America/Denver", "America/Chicago", "America/New_York", "America/Sao_Paulo",
        "Europe/London", "Europe/Amsterdam", "Europe/Paris", "Europe/Berlin", "Europe/Helsinki",
        "Asia/Dubai", "Asia/Kolkata", "Asia/Singapore", "Asia/Tokyo", "Asia/Seoul", "Australia/Sydney",
        "Pacific/Auckland"
    ];

    function allZones() {
        try {
            if (typeof Intl.supportedValuesOf === "function") { return Intl.supportedValuesOf("timeZone"); }
        } catch (e) { /* an older browser */ }
        return [];
    }

    /* "+02:00" for a zone, at this moment. */
    function zoneOffset(name, at) {
        var p = STC.parts({ timezone: "named", timezone_name: name }, at);
        var min = Math.round((Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) - at.getTime()) / 60000);
        var abs = Math.abs(min);
        var two = function (n) { return (n < 10 ? "0" : "") + n; };
        return (min < 0 ? "-" : "+") + two(Math.floor(abs / 60)) + ":" + two(abs % 60);
    }

    function zoneLabel(name, at) {
        var bits = String(name).split("/");
        var city = bits.pop().replace(/_/g, " ");
        return city + (bits.length ? " (" + bits.join("/").replace(/_/g, " ") + ")" : "") +
            (STC.zoneOk(name) ? ", UTC" + zoneOffset(name, at) : ", unknown");
    }

    /* ------------------------------------------------------------ small builders */

    function option(value, text, current) {
        var op = document.createElement("option");
        op.value = value;
        op.textContent = text;
        if (value === current) { op.selected = true; }
        return op;
    }

    function zoneControl(entry, current, onChange) {
        var sel = document.createElement("select");
        var now = new Date();
        var cur = String(current || "");
        if (!cur) { sel.appendChild(option("", "(pick a time zone)", "")); }
        var known = {};
        function group(label, names) {
            var g = document.createElement("optgroup");
            g.label = label;
            names.forEach(function (n) {
                // A zone in both lists is picked in the first one.
                g.appendChild(option(n, zoneLabel(n, now), known[n] ? null : cur));
                known[n] = true;
            });
            sel.appendChild(g);
        }
        group("Often used", COMMON_ZONES.filter(STC.zoneOk));
        var all = allZones();
        if (all.length) { group("All time zones", all); }
        if (cur && !known[cur]) { sel.insertBefore(option(cur, zoneLabel(cur, now), cur), sel.firstChild); }
        sel.addEventListener("change", function () { onChange(sel.value); });
        return sel;
    }

    /* "Custom" picked while the format still is a ready-made one: a view choice, kept per block. */
    var customClock = {};

    function clockFormatControl(entry, current, onChange, ctx) {
        var wrap = document.createElement("div");
        var id = ctx && ctx.id || "";
        var cur = String(current || "HH:mm:ss");
        var language = ctx && ctx.props && ctx.props.language;
        var known = CLOCK_FORMATS.some(function (f) { return f.value === cur; });
        var sel = document.createElement("select");
        var shown = known && customClock[id] !== cur ? cur : "custom";
        CLOCK_FORMATS.forEach(function (f) {
            sel.appendChild(option(f.value, f.text + ": " + clockExample(f.value, language), shown));
        });
        sel.appendChild(option("custom", "Custom", shown));
        var input = document.createElement("input");
        input.type = "text";
        input.value = cur;
        input.setAttribute("aria-label", "Custom format");
        input.style.marginTop = "6px";
        var help = document.createElement("p");
        help.className = "ss-form-row__note";
        help.textContent = CLOCK_TOKEN_HELP;
        function showCustom(on) { input.hidden = help.hidden = !on; }
        showCustom(shown === "custom");
        sel.addEventListener("change", function () {
            if (sel.value === "custom") {
                customClock[id] = cur;
                showCustom(true);
                input.focus();
                return;
            }
            delete customClock[id];
            onChange(sel.value);
        });
        input.addEventListener("change", function () {
            delete customClock[id];
            onChange(input.value.trim() ? input.value : "HH:mm:ss");
        });
        wrap.appendChild(sel);
        wrap.appendChild(input);
        wrap.appendChild(help);
        return wrap;
    }

    function languageControl(entry, current, onChange) {
        var sel = document.createElement("select");
        var cur = String(current || "");
        LANGUAGES.forEach(function (l) { sel.appendChild(option(l[0], l[1], cur)); });
        if (cur && !LANGUAGES.some(function (l) { return l[0] === cur; })) { sel.appendChild(option(cur, cur, cur)); }
        sel.addEventListener("change", function () { onChange(sel.value); });
        return sel;
    }

    /* Controls for schema entries, by entry type (appendSchemaProperty). */
    var CONTROLS = { clock_format: clockFormatControl, time_zone: zoneControl, date_language: languageControl };

    var CLOCK_SCHEMA = [
        { key: "format", label: "Format", type: "clock_format", redraw: true,
          tooltip: "How the time or date is written. Custom lets you write your own." },
        { key: "language", label: "Language", type: "date_language", redraw: true,
          shown: function (p) { return usesWords(p.format); },
          tooltip: "The language of the weekday, month and date" },
        { key: "timezone", label: "Timezone", type: "select", redraw: true,
          tooltip: "This computer: the time on the PC running OBS, so every viewer sees the same time. " +
              "Another place: that place's own time, with its summer time. " +
              "UTC: universal time. UTC + offset: UTC plus the minutes below.",
          options: [{ value: "local", label: "This computer" }, { value: "named", label: "Another place" },
              { value: "utc", label: "UTC" }, { value: "offset", label: "UTC + offset" }] },
        { key: "timezone_name", label: "Place", type: "time_zone", redraw: true, when: { timezone: ["named"] },
          tooltip: "The city whose time the clock shows. It follows summer time there by itself." },
        { key: "timezone_offset_minutes", label: "Offset (min)", type: "number",
          tooltip: "Minutes added to UTC, e.g. 60 for UTC+1 or -300 for UTC-5" }
    ];

    /* ------------------------------------------------------------ timer */

    var TIMER_FORMATS = [
        { value: "{mm}:{ss}", label: "MM:SS" },
        { value: "{hh}:{mm}:{ss}", label: "HH:MM:SS" },
        { value: "{m}:{ss}", label: "M:SS" },
        { value: "{d}d {hours_in_day}:{mm}:{ss}", label: "Days and HH:MM:SS" },
        { value: "{total}", label: "Total seconds" }
    ];

    var TIMER_MODES = [
        { value: "count_down", label: "Count down" },
        { value: "count_up", label: "Count up" },
        { value: "to_time", label: "Count down to a clock time" },
        { value: "to_date", label: "Count down to a date" }
    ];

    var AT_ZERO = [
        { value: "stay", label: "Stay at zero" },
        { value: "text", label: "Show a text" },
        { value: "hide", label: "Hide this block" }
    ];

    /* What a timer setting is when an overlay saved before it existed doesn't have it. */
    var TIMER_DEFAULTS = {
        until_time: "", until_date: "", stay_hours: 4, at_zero: "stay", zero_text: "", remember: false
    };

    function ensureTimer(p) {
        Object.keys(TIMER_DEFAULTS).forEach(function (k) { if (p[k] === undefined) { p[k] = TIMER_DEFAULTS[k]; } });
    }

    function isMode(mode) { return TIMER_MODES.some(function (m) { return m.value === mode; }); }

    function two(n) { return (n < 10 ? "0" : "") + n; }

    function inputDay(d) { return d.getFullYear() + "-" + two(d.getMonth() + 1) + "-" + two(d.getDate()); }

    /* A new countdown to a time or date starts with one that is ahead. */
    function startTarget(p, now) {
        if (p.mode === "to_time" && STC.parseTime(p.until_time) == null) { p.until_time = "19:00"; }
        if (p.mode === "to_date" && !STC.parseDay(p.until_date)) {
            p.until_date = inputDay(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 7));
            if (STC.parseTime(p.until_time) == null) { p.until_time = "19:00"; }
            if (p.format === "{mm}:{ss}") { p.format = "{d}d {hours_in_day}:{mm}:{ss}"; }
        }
        if (p.mode === "to_time" && p.format === "{mm}:{ss}") { p.format = "{hh}:{mm}:{ss}"; }
    }

    function spanWords(seconds) {
        var min = Math.ceil(seconds / 60);
        var d = Math.floor(min / 1440), h = Math.floor((min % 1440) / 60), m = min % 60;
        var out = [];
        if (d) { out.push(d + (d === 1 ? " day" : " days")); }
        if (h) { out.push(h + " h"); }
        if (m && !d) { out.push(m + " min"); }
        return out.join(" ") || "less than a minute";
    }

    function dayWords(at, now) {
        var d = new Date(at);
        var days = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) -
            new Date(now.getFullYear(), now.getMonth(), now.getDate())) / 86400000);
        var time = two(d.getHours()) + ":" + two(d.getMinutes());
        if (days === 0) { return "today at " + time; }
        if (days === 1) { return "tomorrow at " + time; }
        if (days === -1) { return "yesterday at " + time; }
        return STC.clockText({ format: "{weekday} {day} {month} {year}", language: "en-GB" }, d) + " at " + time;
    }

    /* One line under the time: when the countdown really ends. */
    function targetWords(p, now) {
        var at = STC.target(p, now.getTime());
        if (at == null) {
            return p.mode === "to_date" ? "Pick the day it counts down to." : "Type a clock time, such as 19:00.";
        }
        if (now.getTime() < at) {
            return "Counts down to " + dayWords(at, now) + " (in " + spanWords((at - now.getTime()) / 1000) + ").";
        }
        if (p.mode === "to_date") { return "This moment has passed (" + dayWords(at, now) + "), so the timer is at zero."; }
        var stay = Number(p.stay_hours);
        var on = new Date(at + (isFinite(stay) ? stay : STC.STAY_HOURS) * 3600000);
        return "It was " + dayWords(at, now) + ", so the timer is at zero. At " + two(on.getHours()) + ":" + two(on.getMinutes()) +
            " it starts counting down to the next day.";
    }

    /* The seconds a timer shows after running `elapsed` seconds, and whether it is over. */
    function timerState(p, elapsed, now) {
        if (STC.isTarget(p.mode)) {
            var at = STC.target(p, now);
            return { shown: STC.secondsLeft(at, now), over: at != null && now >= at };
        }
        var total = Math.max(0, Math.floor(elapsed));
        var start = Math.max(0, parseInt(p.start_seconds, 10) || 0);
        var limit = Math.max(0, parseInt(p.limit_seconds, 10) || 0);
        if (p.mode === "count_up") { return { shown: total, over: limit > 0 && total >= limit }; }
        return { shown: Math.max(0, start - total), over: start > 0 && total >= start };
    }

    /* What the canvas shows. A block that hides at zero stays in view here, to be edited. */
    function timerCanvasText(p, elapsed, now) {
        var st = timerState(p, elapsed, now);
        if (st.over && p.at_zero === "text") { return String(p.zero_text || ""); }
        return STC.timerText(p.format, st.shown);
    }

    /* "Count down to 19:00", for the block's one-line summary; "" for the plain modes. */
    function timerSummary(p) {
        if (p.mode === "to_time") { return "Count down to " + (p.until_time || "a clock time"); }
        if (p.mode === "to_date") { return "Count down to " + (p.until_date || "a date"); }
        return "";
    }

    /* The rows between Mode and Format for a countdown to a clock time or date. */
    function targetRows(host, p, kit) {
        var note = document.createElement("p");
        note.className = "ss-form-row__note";
        note.setAttribute("role", "status");
        note.style.marginBottom = "10px";
        function refresh() { note.textContent = targetWords(p, new Date()); }
        function field(type, key) {
            var i = kit.input(type, p[key] || "", function (v) {
                p[key] = String(v || "").trim();
                refresh();
                kit.changed();
            });
            return i;
        }
        if (p.mode === "to_date") {
            host.appendChild(kit.row("until_date", "Date", field("date", "until_date"), "The day the countdown ends"));
        }
        // An older or typed value ("7:30 pm") shows in the box as the browser wants it: 19:30.
        var time = field("time", "until_time");
        var min = STC.parseTime(p.until_time);
        time.value = min == null ? "" : two(Math.floor(min / 60)) + ":" + two(min % 60);
        host.appendChild(kit.row("until_time", p.mode === "to_date" ? "Time" : "Counts down to", time,
            "The clock time the countdown ends, on the PC running OBS"));
        if (p.mode === "to_time") {
            host.appendChild(kit.row("stay_hours", "Stay at zero for (hours)", kit.number(p.stay_hours, function (v) {
                var n = parseFloat(v);
                p.stay_hours = isFinite(n) ? Math.min(23, Math.max(0, Math.round(n))) : TIMER_DEFAULTS.stay_hours;
                refresh();
                kit.changed();
            }), "After this many hours it starts counting down to the same time on the next day. " +
                "Until then an overlay that loads again stays at zero."));
        }
        refresh();
        host.appendChild(note);
    }

    /* "At zero": for a countdown, and for a count up with a limit. */
    function zeroRows(host, p, kit) {
        var up = p.mode === "count_up";
        if (up && !(Number(p.limit_seconds) > 0)) { return; }
        host.appendChild(kit.row("at_zero", up ? "At the limit" : "At zero", kit.select(AT_ZERO.map(function (o) {
            return { value: o.value, label: up && o.value === "stay" ? "Stay at the limit" : o.label };
        }), p.at_zero || "stay", function (v) {
            p.at_zero = v;
            kit.changed(true);
        }), "What this block does when its time is up. Hiding uses its exit animation; starting it again shows it."));
        if (p.at_zero === "text") {
            host.appendChild(kit.row("zero_text", up ? "Text at the limit" : "Text at zero", kit.input("text", p.zero_text || "", function (v) {
                p.zero_text = v;
                kit.changed();
            }), "Shown in place of the time, for example: We're live!"));
        }
    }

    function rememberRow(host, p, kit) {
        if (STC.isTarget(p.mode)) { return; }
        host.appendChild(kit.row("remember", "Remember the time", kit.toggle(!!p.remember, function (on) {
            p.remember = on;
            kit.changed();
        }), "When the overlay loads again, a running timer goes on at the right time and one that ended stays ended. " +
            "Reset it to start over. When off, it starts from the beginning each time the overlay loads."));
    }

    /* ------------------------------------------------------------ subathon timer on the canvas */

    /* The time a Subathon timer shows `elapsed` seconds after it started, without added time. */
    function subathonText(p, elapsed) {
        var secs = Math.max(0, (Number(p.initial_s) || 0) - Math.floor(elapsed || 0));
        if (!secs && elapsed > 0) { return String(p.ended_text || "Subathon over!"); }
        var h = Math.floor(secs / 3600), m = Math.floor((secs % 3600) / 60), s = Math.floor(secs % 60);
        var format = String(p.time_format || "{h}:{mm}:{ss}");
        var two = function (n) { return (n < 10 ? "0" : "") + n; };
        /* Like the overlay: without hours in the format they count as minutes, without
           minutes as seconds. */
        if (!/\{(hh?|d|hours_in_day)\}/.test(format)) {
            m = Math.floor(secs / 60);
            if (!/\{(mm?|total_minutes)\}/.test(format)) { s = Math.floor(secs); }
        }
        return format.replace(/\{h\}/g, h).replace(/\{mm\}/g, two(m)).replace(/\{ss\}/g, two(s)).replace(/\{m\}/g, m).replace(/\{s\}/g, s)
            .replace(/\{d\}/g, Math.floor(secs / 86400)).replace(/\{hh\}/g, two(h)).replace(/\{hours_in_day\}/g, two(h % 24))
            .replace(/\{total_minutes\}/g, Math.floor(secs / 60));
    }

    /* How to start it, and buttons that run it on the canvas. `preview`: {running, elapsed},
       kept outside the model; `repaint` draws the canvas again. */
    function subathonRows(host, p, preview, repaint) {
        var note = document.createElement("div");
        note.className = "ss-binding-row__hint ss-subathon-note";
        note.textContent = p.subathon_autostart
            ? "It starts by itself the first time the overlay loads. After that you start and stop it in Mycelian's Source Controls tab or with a Stream Deck key."
            : "It stands still until you start it: press Start in Mycelian's Source Controls tab, use a Stream Deck key, or turn on “Start on first load” below.";
        host.appendChild(note);
        var row = document.createElement("div");
        row.className = "ss-btn-row";
        [["Start", "Run it on the canvas to see it count. Your live overlay doesn't start."], ["Pause", "Pause it on the canvas"],
            ["Reset", "Put the canvas back to the starting time"]].forEach(function (b) {
            var button = document.createElement("button");
            button.type = "button";
            button.className = "ss-btn";
            button.textContent = b[0];
            button.title = b[1];
            button.setAttribute("aria-label", b[0] + " on the canvas");
            button.addEventListener("click", function () {
                preview.running = b[0] === "Start";
                if (b[0] === "Reset") { preview.elapsed = 0; }
                repaint();
            });
            row.appendChild(button);
        });
        host.appendChild(row);
    }

    window.SporeTimeTools = {
        CLOCK_FORMATS: CLOCK_FORMATS, CLOCK_SCHEMA: CLOCK_SCHEMA, CONTROLS: CONTROLS, COMMON_ZONES: COMMON_ZONES, LANGUAGES: LANGUAGES,
        TIMER_FORMATS: TIMER_FORMATS, TIMER_MODES: TIMER_MODES, TIMER_DEFAULTS: TIMER_DEFAULTS, AT_ZERO: AT_ZERO,
        ensureTimer: ensureTimer, isMode: isMode, startTarget: startTarget, targetWords: targetWords, timerState: timerState,
        timerCanvasText: timerCanvasText, timerSummary: timerSummary, targetRows: targetRows, zeroRows: zeroRows,
        rememberRow: rememberRow, zoneLabel: zoneLabel, subathonText: subathonText, subathonRows: subathonRows
    };
})();
