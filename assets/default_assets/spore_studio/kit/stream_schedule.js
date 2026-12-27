/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Stream schedule block: the next streams from the Twitch schedule. Mycelian reads and caches it
 * (modules/twitch_overlay_data.py); the block asks on load, after a reconnect and every ten minutes.
 */
(function (root) {
    var K = root && root.SporeKit;
    if (!K || K.get("stream_schedule")) { return; }

    var REFRESH_MS = 600000, REPAINT_MS = 30000;

    var FIELDS = [
        { key: "sch_title", label: "Title", type: "text", default: "Stream schedule", tooltip: "Heading above the streams. Empty hides it." },
        { key: "sch_empty", label: "When nothing is planned", type: "text", default: "No streams planned yet",
          tooltip: "Shown when your Twitch schedule has no coming streams. Empty hides the whole block." },
        { key: "sch_vacation", label: "On vacation", type: "text", default: "On a break until {date}",
          tooltip: "Shown while Vacation Mode is on in your Twitch schedule. {date} is the day it ends." },
        { key: "sch_layout", label: "Layout", type: "select", default: "list",
          options: [{ value: "list", label: "List" }, { value: "cards", label: "Cards side by side" }, { value: "next", label: "Only the next stream" }],
          tooltip: "Rows under each other, cards next to each other, or one big line for the next stream" },
        { key: "sch_count", label: "Streams shown", type: "number", default: 5, min: 1, max: 20, tooltip: "How many coming streams to list" },
        { key: "sch_show_title", label: "Show stream titles", type: "checkbox", default: true, tooltip: "The title you gave the stream in your Twitch schedule" },
        { key: "sch_show_category", label: "Show categories", type: "checkbox", default: true, tooltip: "The game or category" },
        { key: "sch_countdown", label: "Show how long until the next one", type: "checkbox", default: true, tooltip: "Adds \u201cin 2 h 5 min\u201d to the next stream" },
        { key: "sch_cancelled", label: "Show cancelled streams", type: "checkbox", default: false, tooltip: "On: cancelled streams stay in the list, crossed out" },
        { key: "sch_day", label: "Day", type: "select", default: "short",
          options: [{ value: "short", label: "Mon" }, { value: "long", label: "Monday" }, { value: "date", label: "Mon, Jan 5" }],
          tooltip: "How the day is written. Today and tomorrow always read \u201cToday\u201d and \u201cTomorrow\u201d." },
        { key: "sch_clock", label: "Time", type: "select", default: "auto",
          options: [{ value: "auto", label: "Like this computer" }, { value: "12", label: "7:30 PM" }, { value: "24", label: "19:30" }],
          tooltip: "12 or 24 hour clock" },
        { key: "sch_zone", label: "Show the time zone", type: "checkbox", default: true,
          tooltip: "Times are in this computer's time zone. This adds its name, so viewers elsewhere can work out theirs." },
        { key: "sch_accent", label: "Highlight color", type: "color", default: "#a855f7", tooltip: "Day names and the next stream" },
        { key: "sch_row_bg", label: "Row background", type: "color", default: "rgba(255,255,255,0.08)", tooltip: "Fill behind each stream. Empty for none." },
        { key: "sch_radius", label: "Row corners (px)", type: "number", default: 10, min: 0, max: 100, tooltip: "Rounds the corners of each stream's row" }
    ];

    var CSS = ".spore-kit-stream_schedule { display: flex; flex-direction: column; gap: .5em; overflow: hidden; box-sizing: border-box; padding: .7em .8em; }\n" +
        ".spore-sch-title { font-weight: 800; font-size: 1.25em; display: flex; align-items: baseline; gap: .6em; }\n" +
        ".spore-sch-title small { font-size: .5em; font-weight: 600; opacity: .7; }\n" +
        ".spore-sch-rows { display: flex; flex-direction: column; gap: .4em; min-height: 0; }\n" +
        ".spore-sch-row { display: flex; align-items: center; gap: .8em; padding: .45em .7em; border-left: .2em solid transparent; box-sizing: border-box; min-width: 0; }\n" +
        ".spore-sch-row.is-next { border-left-color: var(--sch-accent); }\n" +
        ".spore-sch-when { flex: none; min-width: 6.2em; }\n" +
        ".spore-sch-when b { display: block; color: var(--sch-accent); }\n" +
        ".spore-sch-when span { font-variant-numeric: tabular-nums; }\n" +
        ".spore-sch-what { min-width: 0; flex: 1; }\n" +
        ".spore-sch-what > * { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }\n" +
        ".spore-sch-what small { font-size: .8em; opacity: .75; }\n" +
        ".spore-sch-in { flex: none; font-size: .8em; font-weight: 700; color: var(--sch-accent); white-space: nowrap; }\n" +
        ".spore-kit-stream_schedule.is-off { visibility: hidden; }\n" +
        ".spore-sch-row.is-off .spore-sch-when, .spore-sch-row.is-off .spore-sch-what { text-decoration: line-through; opacity: .5; }\n" +
        ".is-cards .spore-sch-rows { flex-direction: row; flex: 1; }\n" +
        ".is-cards .spore-sch-row { flex: 1 1 0; flex-direction: column; align-items: flex-start; border-left: 0; border-top: .2em solid transparent; gap: .4em; }\n" +
        ".is-cards .spore-sch-row.is-next { border-top-color: var(--sch-accent); }\n" +
        ".is-cards .spore-sch-what { flex: none; max-width: 100%; }\n" +
        ".is-cards .spore-sch-what > * { white-space: normal; }\n" +
        ".is-next-only .spore-sch-row { font-size: 1.25em; }\n" +
        ".spore-sch-empty { opacity: .8; }";

    function sameDay(a, b) { return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate(); }

    function dayText(date, now, style) {
        var tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
        if (sameDay(date, now)) { return "Today"; }
        if (sameDay(date, tomorrow)) { return "Tomorrow"; }
        /* A week or more away, a day name alone would be read as this week's. */
        var far = date - new Date(now.getFullYear(), now.getMonth(), now.getDate()) >= 7 * 86400000;
        if (style === "date" || far) { return date.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" }); }
        return date.toLocaleDateString(undefined, { weekday: style === "long" ? "long" : "short" });
    }

    function timeText(date, clock) {
        var opt = { hour: "numeric", minute: "2-digit" };
        if (clock === "12") { opt.hour12 = true; }
        if (clock === "24") { opt.hour = "2-digit"; opt.hourCycle = "h23"; }
        return date.toLocaleTimeString(undefined, opt);
    }

    function untilText(ms) {
        var min = Math.max(1, Math.round(ms / 60000));
        if (min < 60) { return "in " + min + " min"; }
        var h = Math.floor(min / 60);
        if (h < 24) { return "in " + h + " h" + (min % 60 ? " " + (min % 60) + " min" : ""); }
        var d = Math.floor(h / 24);
        return "in " + d + (d === 1 ? " day" : " days");
    }

    function zoneName(date) {
        try {
            var part = new Intl.DateTimeFormat(undefined, { timeZoneName: "short" }).formatToParts(date)
                .filter(function (p) { return p.type === "timeZoneName"; })[0];
            return part ? part.value : "";
        } catch (e) { return ""; }
    }

    /* The streams to list at this moment: not over yet, soonest first. */
    function coming(data, cfg, now) {
        return ((data && data.segments) || []).map(function (s) {
            var start = new Date(s.start), end = s.end ? new Date(s.end) : new Date(start.getTime() + 4 * 3600000);
            return { start: start, end: end, title: s.title || "", category: s.category || "", cancelled: !!s.cancelled };
        }).filter(function (s) { return s.end > now && (cfg.sch_cancelled || !s.cancelled); })
            .sort(function (a, b) { return a.start - b.start; })
            .slice(0, cfg.sch_layout === "next" ? 1 : cfg.sch_count);
    }

    function paint(host, cfg, data, now) {
        K.clear(host);
        host.style.setProperty("--sch-accent", cfg.sch_accent || "inherit");
        host.classList.toggle("is-cards", cfg.sch_layout === "cards");
        host.classList.toggle("is-next-only", cfg.sch_layout === "next");
        var list = coming(data, cfg, now);
        var away = data && data.vacation && new Date(data.vacation.end) > now && new Date(data.vacation.start) <= now;
        K.hide(host, !(data && (list.length || away || cfg.sch_empty)));
        if (!data) { return; }
        if (cfg.sch_title) {
            var head = K.make("div", "spore-sch-title", cfg.sch_title);
            if (cfg.sch_zone && list.length && zoneName(list[0].start)) { head.appendChild(K.make("small", "", zoneName(list[0].start))); }
            host.appendChild(head);
        }
        if (away || !list.length) {
            host.appendChild(K.make("div", "spore-sch-empty", away
                ? K.format(cfg.sch_vacation, { date: new Date(data.vacation.end).toLocaleDateString(undefined, { month: "long", day: "numeric" }) })
                : cfg.sch_empty));
            return;
        }
        var rows = K.make("div", "spore-sch-rows"), next = list.filter(function (s) { return !s.cancelled; })[0];
        list.forEach(function (s) {
            var row = K.make("div", "spore-sch-row" + (s === next ? " is-next" : "") + (s.cancelled ? " is-off" : ""));
            row.style.background = cfg.sch_row_bg;
            row.style.borderRadius = cfg.sch_radius + "px";
            var when = K.make("div", "spore-sch-when");
            when.appendChild(K.make("b", "", dayText(s.start, now, cfg.sch_day)));
            var zone = cfg.sch_zone && !cfg.sch_title ? zoneName(s.start) : "";
            when.appendChild(K.make("span", "", timeText(s.start, cfg.sch_clock) + (zone ? " " + zone : "")));
            row.appendChild(when);
            var what = K.make("div", "spore-sch-what");
            var title = cfg.sch_show_title ? s.title : "", category = cfg.sch_show_category ? s.category : "";
            if (title || category) { what.appendChild(K.make("span", "", title || category)); }
            if (title && category) { what.appendChild(K.make("small", "", category)); }
            row.appendChild(what);
            if (s === next && cfg.sch_countdown) {
                row.appendChild(K.make("div", "spore-sch-in", s.start <= now ? "now" : untilText(s.start - now)));
            }
            rows.appendChild(row);
        });
        host.appendChild(rows);
    }

    K.define("stream_schedule", {
        fields: FIELDS,
        css: CSS,
        editor: {
            size: { w: 640, h: 380 },
            style: { font_size: 22, color: "#ffffff", font_family: "Arial", background_color: "rgba(15,15,25,0.86)" },
            content: ["sch_title", "sch_empty", "sch_vacation"],
            settings: [["Streams", ["sch_count", "sch_show_title", "sch_show_category", "sch_countdown", "sch_cancelled"]],
                ["Date and time", ["sch_day", "sch_clock", "sch_zone"]]],
            design: [["Layout", ["sch_layout", "sch_radius"]], ["Colors", ["sch_accent", "sch_row_bg", "background_color"]]],
            note: "Preview shows sample streams. The overlay shows your Twitch schedule."
        },
        mount: function (host, cfg, ctx) {
            var data = null;
            function draw() { paint(host, cfg, data, new Date()); }
            function ask() { if (ctx.socket) { ctx.socket.emit("stream_schedule_request", {}); } }
            draw();
            if (ctx.socket) {
                ctx.socket.on("stream_schedule_update", function (d) {
                    /* Twitch out of reach: keep what is on screen. */
                    if (d && d.ok) { data = d; draw(); }
                });
                ctx.socket.on("connect", ask);
                setInterval(ask, REFRESH_MS);
                setInterval(draw, REPAINT_MS);
                ask();
            }
            return { action: function (target) { if (target === "schedule_refresh") { ask(); } } };
        },
        sample: function (host, cfg) {
            var now = new Date(), day = function (n, h, m) { return new Date(now.getFullYear(), now.getMonth(), now.getDate() + n, h, m).toISOString(); };
            var shows = [[1, 19, 30, "Cozy farming with chat", "Stardew Valley"], [3, 19, 30, "Boss rush night", "Elden Ring"],
                [5, 14, 0, "Drawing your requests", "Art"], [8, 19, 30, "Community game night", "Just Chatting"], [10, 19, 30, "New release first look", "Games + Demos"]];
            paint(host, cfg, { segments: shows.map(function (s) {
                return { start: day(s[0], s[1], s[2]), end: day(s[0], s[1] + 3, s[2]), title: s[3], category: s[4] };
            }) }, now);
        }
    });
})(typeof window !== "undefined" ? window : null);
