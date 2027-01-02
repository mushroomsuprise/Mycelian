/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Splits block: a live speedrun from LiveSplit. The run is read by modules/livesplit_service.py and
 * arrives as a livesplit_update (names, times, the timer at that moment); between updates the block
 * counts the time itself.
 */
(function (root) {
    var K = root && root.SporeKit;
    if (!K || K.get("splits")) { return; }

    var TICK_MS = 40;

    var FIELDS = [
        { key: "spl_title", label: "Title", type: "text", default: "{game}", tooltip: "Heading. {game}, {category} and {attempts} come from LiveSplit. Empty hides it." },
        { key: "spl_sub", label: "Second line", type: "text", default: "{category} \u00b7 Attempt {attempts}", tooltip: "Smaller line under the title. Same fields as the title." },
        { key: "spl_foot", label: "Line under the timer", type: "text", default: "Personal best {best_time}",
          tooltip: "{best_time} is your record, {sum_of_best} all your best splits added up, {last_split} how the last split went. Empty hides it." },
        { key: "spl_rows", label: "Splits shown", type: "number", default: 8, min: 0, max: 60, tooltip: "The list moves along with your run, and shows fewer when they don't fit the block. 0 shows no splits, only the timer." },
        { key: "spl_last", label: "Keep the last split in view", type: "checkbox", default: true, tooltip: "The final split stays at the bottom of a list that moves" },
        { key: "spl_deltas", label: "Show ahead and behind", type: "checkbox", default: true, tooltip: "How far each split is from your personal best" },
        { key: "spl_timer", label: "Show the timer", type: "checkbox", default: true, tooltip: "The big running clock" },
        { key: "spl_digits", label: "Timer shows", type: "select", default: "2",
          options: [{ value: "2", label: "Hundredths (12:34.56)" }, { value: "1", label: "Tenths (12:34.5)" }, { value: "0", label: "Whole seconds (12:34)" }],
          tooltip: "How exact the running clock is" },
        { key: "spl_hide", label: "Hide without LiveSplit", type: "checkbox", default: true, tooltip: "Off: the last run stays on screen when LiveSplit is closed" },
        { key: "spl_ahead", label: "Ahead color", type: "color", default: "#22c55e", tooltip: "Faster than your personal best" },
        { key: "spl_behind", label: "Behind color", type: "color", default: "#f87171", tooltip: "Slower than your personal best" },
        { key: "spl_gold", label: "Gold color", type: "color", default: "#facc15", tooltip: "Your fastest ever for a split, and a new personal best" },
        { key: "spl_current", label: "Current split background", type: "color", default: "rgba(96,165,250,0.28)", tooltip: "Behind the split you are on" },
        { key: "spl_timer_size", label: "Timer size (%)", type: "number", default: 230, min: 50, max: 800, tooltip: "Compared with the block's text size" }
    ];

    var CSS = ".spore-kit-splits { display: flex; flex-direction: column; gap: .45em; padding: .7em .8em; box-sizing: border-box; overflow: hidden; font-variant-numeric: tabular-nums; transition: opacity .35s ease; }\n" +
        ".spore-kit-splits.is-off { opacity: 0; }\n" +
        ".spore-spl-title { font-weight: 800; font-size: 1.2em; line-height: 1.15; text-align: center; }\n" +
        ".spore-spl-sub { font-size: .8em; opacity: .8; text-align: center; margin-top: -.3em; }\n" +
        ".spore-spl-rows { display: flex; flex-direction: column; min-height: 0; flex: 1; overflow: hidden; }\n" +
        ".spore-spl-row { display: flex; align-items: center; gap: .7em; padding: .28em .5em; border-radius: .3em; min-width: 0; }\n" +
        ".spore-spl-row.is-current { background: var(--spl-current); }\n" +
        ".spore-spl-row.is-apart { margin-top: .25em; box-shadow: 0 -1px 0 rgba(255,255,255,.25); border-radius: 0 0 .3em .3em; }\n" +
        ".spore-spl-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }\n" +
        ".spore-spl-delta { flex: none; font-weight: 700; font-size: .9em; }\n" +
        ".spore-spl-time { flex: none; min-width: 4.4em; text-align: right; }\n" +
        ".spore-spl-row:not(.is-done) .spore-spl-time { opacity: .65; }\n" +
        ".spore-spl-timer { font-weight: 800; line-height: 1; text-align: right; white-space: nowrap; }\n" +
        ".spore-spl-foot { font-size: .8em; opacity: .85; text-align: right; }\n" +
        ".spore-kit-splits .is-ahead { color: var(--spl-ahead); }\n" +
        ".spore-kit-splits .is-behind { color: var(--spl-behind); }\n" +
        ".spore-kit-splits .is-gold { color: var(--spl-gold); }";

    function two(n) { return n < 10 ? "0" + n : String(n); }

    /* 754560 -> "12:34.56"; cut off, not rounded, so the clock never shows a second too early. */
    function clock(ms, digits) {
        if (ms === null || ms === undefined || !isFinite(ms)) { return ""; }
        var sign = ms < 0 ? "-" : "", n = Math.floor(Math.abs(ms));
        var h = Math.floor(n / 3600000), m = Math.floor(n / 60000) % 60, s = Math.floor(n / 1000) % 60;
        var out = h ? h + ":" + two(m) + ":" + two(s) : m + ":" + two(s);
        if (digits > 0) { out += "." + String(1000 + n % 1000).slice(1, 1 + digits); }
        return sign + out;
    }

    /* "-1.2" ahead, "+1:05" behind. */
    function delta(ms) {
        var n = Math.abs(ms), sign = ms < 0 ? "-" : "+";
        return sign + (n < 60000 ? Math.floor(n / 1000) + "." + Math.floor(n % 1000 / 100) : clock(n, 0));
    }

    function has(v) { return v !== null && v !== undefined; }

    /* Which splits to list: indexes, moving along with the run. */
    function visible(count, index, rows, keepLast) {
        var all = [], i;
        if (rows <= 0) { return all; }
        if (count <= rows) {
            for (i = 0; i < count; i++) { all.push(i); }
            return all;
        }
        var pinned = keepLast && rows > 1, room = pinned ? rows - 1 : rows, end = pinned ? count - 1 : count;
        /* One split still to come stays in view under the current one. */
        var from = Math.max(0, Math.min(index - Math.max(0, room - 2), end - room));
        for (i = from; i < from + room; i++) { all.push(i); }
        if (pinned) { all.push(count - 1); }
        return all;
    }

    function toneOf(ms, gold) { return gold ? "is-gold" : ms < 0 ? "is-ahead" : ms > 0 ? "is-behind" : ""; }

    function block(host, cfg) {
        var run = null, at = 0, timerNode = null, liveNode = null, ticking = null;

        function now() { return run.time_ms + (run.running ? Date.now() - at : 0); }

        function stop() { if (ticking) { root.clearInterval(ticking); ticking = null; } }

        function tick() {
            if (!run) { return; }
            var ms = now(), splits = run.splits || [], cur = splits[run.index];
            var done = splits.filter(function (s) { return has(s.delta_ms); }), last = done[done.length - 1];
            var off = last ? last.delta_ms : 0;
            if (cur && has(cur.pb_ms) && ms - cur.pb_ms > off) { off = Math.max(off, ms - cur.pb_ms); }
            if (timerNode) {
                timerNode.textContent = clock(ms, Number(cfg.spl_digits));
                var end = run.phase === "Ended" ? splits[splits.length - 1] : null;
                timerNode.className = "spore-spl-timer " + (run.phase === "NotRunning" ? "" :
                    end && has(end.delta_ms) ? toneOf(end.delta_ms, end.delta_ms < 0) : toneOf(off, false));
            }
            /* Losing time shows before the split is done. */
            if (liveNode && cur && has(cur.pb_ms)) {
                var behind = ms - cur.pb_ms;
                liveNode.textContent = behind > 0 ? delta(behind) : "";
                liveNode.className = "spore-spl-delta is-behind";
            }
        }

        function row(i, apart) {
            var s = run.splits[i], done = has(s.time_ms), current = i === run.index && run.phase !== "NotRunning";
            var node = K.make("div", "spore-spl-row" + (done ? " is-done" : "") + (current ? " is-current" : "") + (apart ? " is-apart" : ""));
            node.appendChild(K.make("span", "spore-spl-name", s.name));
            if (cfg.spl_deltas) {
                var d = K.make("span", "spore-spl-delta " + (has(s.delta_ms) ? toneOf(s.delta_ms, s.gold) : ""), has(s.delta_ms) ? delta(s.delta_ms) : "");
                node.appendChild(d);
                if (current && !done) { liveNode = d; }
            }
            node.appendChild(K.make("span", "spore-spl-time", clock(done ? s.time_ms : s.pb_ms, 0) || "\u2013"));
            return node;
        }

        function paint(data) {
            stop();
            var off = !data || !data.splits || (data.connected === false && (cfg.spl_hide || !(data.splits.length || run)));
            K.hide(host, off);
            if (off) { return; }
            if (data.connected === false && run && !data.splits.length) {
                data = Object.assign({}, run, { running: false, time_ms: now() });
            } else if (data.connected === false) {
                /* LiveSplit is gone: its last run stays as it was, on the split it was on. */
                data = Object.assign({}, data, { running: false, phase: data.last_phase || (run && run.phase) || data.phase });
            }
            run = data;
            at = Date.now();
            timerNode = liveNode = null;
            K.clear(host);
            ["ahead", "behind", "gold", "current"].forEach(function (c) { host.style.setProperty("--spl-" + c, cfg["spl_" + c] || "inherit"); });
            var splits = run.splits, best = 0, bestKnown = splits.length > 0, lastDone = null;
            splits.forEach(function (s) {
                if (has(s.best_ms)) { best += s.best_ms; } else { bestKnown = false; }
                if (has(s.delta_ms)) { lastDone = s; }
            });
            var tokens = {
                game: run.game, category: run.category, attempts: run.attempts, best_time: run.best_time || "\u2013",
                sum_of_best: bestKnown ? clock(best, 2) : "\u2013", last_split: lastDone ? delta(lastDone.delta_ms) : "\u2013"
            };
            function line(cls, text) {
                text = K.format(text, tokens).trim();
                if (text) { host.appendChild(K.make("div", cls, text)); }
            }
            line("spore-spl-title", cfg.spl_title);
            line("spore-spl-sub", cfg.spl_sub);
            var list = null;
            function fill(rows) {
                var show = visible(splits.length, run.phase === "NotRunning" ? 0 : run.index, rows, cfg.spl_last);
                liveNode = null;
                K.clear(list);
                show.forEach(function (i, n) { list.appendChild(row(i, n > 0 && i - show[n - 1] > 1)); });
                return show.length;
            }
            if (splits.length && cfg.spl_rows > 0) {
                list = K.make("div", "spore-spl-rows");
                host.appendChild(list);
                fill(cfg.spl_rows);
            }
            if (cfg.spl_timer) {
                timerNode = K.make("div", "spore-spl-timer");
                timerNode.style.fontSize = cfg.spl_timer_size / 100 + "em";
                host.appendChild(timerNode);
            }
            line("spore-spl-foot", cfg.spl_foot);
            K.refit(host, function () {
                if (!list) { return; }
                /* Fewer rows than asked for when the block is too low, so the current split stays in view. */
                for (var n = fill(cfg.spl_rows); n > 1 && list.clientHeight && list.scrollHeight > list.clientHeight + 1; n = fill(n - 1)) { /* one less */ }
                tick();
            });
            tick();
            if (run.running && (timerNode || liveNode)) { ticking = root.setInterval(tick, TICK_MS); }
        }

        return { paint: paint };
    }

    function sampleRun() {
        var names = ["Forgotten Crossroads", "Greenpath", "Fungal Wastes", "Mantis Lords", "City of Tears", "Soul Master", "Resting Grounds", "The Hollow Knight"];
        var pb = [182000, 401000, 655000, 868000, 1175000, 1420000, 1733000, 2121000], off = [-1400, -3200, 2100];
        return {
            connected: true, phase: "Running", running: false, index: 3, time_ms: 862340, game: "Hollow Knight", category: "Any%", attempts: 128, best_time: "35:21.00",
            splits: names.map(function (name, i) {
                return { name: name, pb_ms: pb[i], best_ms: pb[i] - (i ? pb[i - 1] : 0) - 1500, time_ms: i < 3 ? pb[i] + off[i] : null, delta_ms: i < 3 ? off[i] : null, gold: i === 1 };
            })
        };
    }

    K.define("splits", {
        fields: FIELDS,
        css: CSS,
        editor: {
            size: { w: 420, h: 520 },
            style: { font_size: 22, color: "#ffffff", font_family: "Arial", background_color: "rgba(15,15,25,0.86)" },
            content: ["spl_title", "spl_sub", "spl_foot"],
            settings: [["Splits", ["spl_rows", "spl_last", "spl_deltas"]], ["Timer", ["spl_timer", "spl_digits"]], ["Options", ["spl_hide"]]],
            design: [["Timer", ["spl_timer_size"]], ["Colors", ["spl_ahead", "spl_behind", "spl_gold", "spl_current", "background_color"]]],
            note: "Preview shows a sample run. Turn on LiveSplit in Settings \u2192 LiveSplit, and start its TCP server."
        },
        mount: function (host, cfg, ctx) {
            var view = block(host, cfg);
            view.paint(null);
            if (ctx.socket) {
                var ask = function () { ctx.socket.emit("livesplit_request_state", {}); };
                if (!ctx.drives("splits_show")) { ctx.socket.on("livesplit_update", view.paint); }
                /* The answer to this overlay's own question, whatever its rules do. */
                ctx.socket.on("livesplit_state", view.paint);
                ctx.socket.on("connect", ask);
                ask();
            }
            return { action: function (target, item, raw) { if (target === "splits_show") { view.paint(raw); } } };
        },
        sample: function (host, cfg) { block(host, cfg).paint(sampleRun()); }
    });
})(typeof window !== "undefined" ? window : null);
