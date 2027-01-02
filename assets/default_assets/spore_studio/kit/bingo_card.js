/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Stream bingo block: the shared board of a bingo round. The round lives in modules/bingo.py and
 * arrives as a bingo_update; viewers get their squares in chat with !bingo.
 */
(function (root) {
    var K = root && root.SporeKit;
    if (!K || K.get("bingo_card")) { return; }

    var FIELDS = [
        { key: "bng_title", label: "Title", type: "text", default: "", tooltip: "Empty shows the round's own name (Bingo window). A space hides the title." },
        { key: "bng_join", label: "How to play", type: "text", default: "Type {command} to get your squares",
          tooltip: "Line under the board. {command} is the chat command, {players} how many viewers play. Empty hides it." },
        { key: "bng_numbers", label: "Show square numbers", type: "checkbox", default: true, tooltip: "Viewers get their squares as numbers, so they need to see them" },
        { key: "bng_winners", label: "Show the winners", type: "checkbox", default: true, tooltip: "Names of the viewers who filled their squares, under the board" },
        { key: "bng_hide", label: "Hide when no round is on", type: "checkbox", default: true, tooltip: "Off: the last board stays on screen" },
        { key: "bng_mark", label: "Ticked squares", type: "select", default: "stamp",
          options: [{ value: "stamp", label: "Get a round stamp" }, { value: "cross", label: "Get a cross" }, { value: "fill", label: "Fill with the color" }],
          tooltip: "What a square looks like once it happened" },
        { key: "bng_color", label: "Tick color", type: "color", default: "#22c55e", tooltip: "Color of the stamp, cross or fill" },
        { key: "bng_square", label: "Square color", type: "color", default: "rgba(255,255,255,0.1)", tooltip: "Fill of each square" },
        { key: "bng_gap", label: "Space between squares (px)", type: "number", default: 8, min: 0, max: 60, tooltip: "Gap between the squares" },
        { key: "bng_radius", label: "Square corners (px)", type: "number", default: 10, min: 0, max: 200, tooltip: "Rounds each square's corners" }
    ];

    var CSS = ".spore-kit-bingo_card { display: flex; flex-direction: column; gap: .5em; padding: .8em; box-sizing: border-box; transition: opacity .35s ease, transform .35s ease; }\n" +
        ".spore-kit-bingo_card.is-off { opacity: 0; transform: translateY(12px); }\n" +
        ".spore-bng-title { font-weight: 800; font-size: 1.5em; text-align: center; line-height: 1.1; }\n" +
        ".spore-bng-board { flex: 1; min-height: 0; display: grid; }\n" +
        ".spore-bng-sq { position: relative; overflow: hidden; display: flex; align-items: center; justify-content: center; text-align: center; padding: .35em; box-sizing: border-box; min-width: 0; min-height: 0; transition: background .3s ease; }\n" +
        ".spore-bng-sq > span { position: relative; z-index: 1; line-height: 1.15; overflow-wrap: anywhere; font-size: var(--bng-fit, .85em); font-weight: 600; }\n" +
        ".spore-bng-sq > small { position: absolute; z-index: 1; left: .5em; top: .3em; font-size: .65em; font-weight: 800; opacity: .7; }\n" +
        ".spore-bng-sq.is-new { animation: sporeBngNew .5s ease-out; }\n" +
        "@keyframes sporeBngNew { 0%, 100% { transform: scale(1); } 40% { transform: scale(1.12); } }\n" +
        ".is-stamp .spore-bng-sq.is-done::before { content: ''; position: absolute; width: 74%; aspect-ratio: 1; max-height: 90%; border-radius: 50%; background: var(--bng); opacity: .55; }\n" +
        ".is-cross .spore-bng-sq.is-done::before { content: ''; position: absolute; inset: 8%; opacity: .75; background: linear-gradient(to top right, transparent 47%, var(--bng) 47% 53%, transparent 53%), linear-gradient(to bottom right, transparent 47%, var(--bng) 47% 53%, transparent 53%); }\n" +
        ".is-fill .spore-bng-sq.is-done { background: var(--bng) !important; }\n" +
        ".spore-bng-foot { text-align: center; font-size: .8em; opacity: .9; min-height: 1.2em; }\n" +
        ".spore-bng-foot b { color: #facc15; }";

    /* A text too long for its square gets smaller until it fits. */
    function fitTexts(board) {
        var left = Array.prototype.slice.call(board.children).map(function (sq) { return { sq: sq, text: sq.lastChild, size: 0.85 }; });
        left.forEach(function (x) { x.text.style.removeProperty("--bng-fit"); });
        for (var go = 0; go < 12 && left.length; go++) {
            /* All measured, then all changed: the page is laid out once per round. */
            left = left.filter(function (x) { return x.size > 0.4 && x.sq.clientHeight && x.text.offsetHeight > x.sq.clientHeight - 2; });
            left.forEach(function (x) {
                x.size = Math.max(0.4, x.size * 0.92);
                x.text.style.setProperty("--bng-fit", x.size.toFixed(3) + "em");
            });
        }
    }

    function paint(host, cfg, data) {
        var before = host._bngDone || null, done = {};
        /* After a round its last board, also for an overlay that loads later. */
        if (data && data.state === "idle" && data.last_board && !cfg.bng_hide) { data = Object.assign({}, data, data.last_board); }
        /* The round ended: without "Hide when no round is on" its last board stays. */
        if (before && !cfg.bng_hide && data && data.state === "idle" && !(data.squares || []).length) { return; }
        var idle = !data || !data.squares || !data.squares.length || (data.state === "idle" && cfg.bng_hide);
        K.hide(host, idle);
        if (idle) { host._bngDone = null; return; }
        K.clear(host);
        ["stamp", "cross", "fill"].forEach(function (m) { host.classList.toggle("is-" + m, cfg.bng_mark === m); });
        host.style.setProperty("--bng", cfg.bng_color || "transparent");
        var title = (cfg.bng_title || data.title || "").trim();
        if (cfg.bng_title && !cfg.bng_title.trim()) { title = ""; }
        if (title) { host.appendChild(K.make("div", "spore-bng-title", title)); }
        var size = data.size || Math.round(Math.sqrt(data.squares.length)) || 1;
        var board = K.make("div", "spore-bng-board");
        board.style.gridTemplateColumns = "repeat(" + size + ", minmax(0, 1fr))";
        board.style.gridAutoRows = "minmax(0, 1fr)";
        board.style.gap = cfg.bng_gap + "px";
        data.squares.forEach(function (sq) {
            var node = K.make("div", "spore-bng-sq" + (sq.done ? " is-done" : ""));
            if (sq.done) { done[sq.n] = true; }
            if (sq.done && before && !before[sq.n]) { node.className += " is-new"; }
            node.style.background = cfg.bng_square;
            node.style.borderRadius = cfg.bng_radius + "px";
            if (cfg.bng_numbers) { node.appendChild(K.make("small", "", sq.n)); }
            node.appendChild(K.make("span", "", sq.text));
            board.appendChild(node);
        });
        host.appendChild(board);
        host._bngDone = done;
        var winners = (data.winners || []).map(function (w) { return w.name; });
        var foot = K.make("div", "spore-bng-foot");
        if (winners.length && cfg.bng_winners) {
            foot.appendChild(K.make("b", "", "BINGO! "));
            foot.appendChild(document.createTextNode(winners.join(", ")));
        } else if (cfg.bng_join && data.state === "open") {
            foot.textContent = K.format(cfg.bng_join, { command: data.command || "!bingo", players: data.players || 0 });
        }
        if (foot.childNodes.length) { host.appendChild(foot); }
        K.refit(host, function () { fitTexts(board); });
    }

    K.define("bingo_card", {
        fields: FIELDS,
        css: CSS,
        editor: {
            size: { w: 640, h: 640 },
            style: { font_size: 22, color: "#ffffff", font_family: "Arial", background_color: "rgba(15,15,25,0.86)" },
            content: ["bng_title", "bng_join"],
            settings: [["Options", ["bng_numbers", "bng_winners", "bng_hide"]]],
            design: [["Squares", ["bng_mark", "bng_gap", "bng_radius"]], ["Colors", ["bng_color", "bng_square", "background_color"]]],
            note: "Preview shows a sample board. Set up your squares and start a round in the Bingo window (Chatbot tab in Mycelian)."
        },
        mount: function (host, cfg, ctx) {
            paint(host, cfg, null);
            if (ctx.socket) {
                var ask = function () { ctx.socket.emit("bingo_request_state", {}); };
                if (!ctx.drives("bingo_show")) { ctx.socket.on("bingo_update", function (d) { paint(host, cfg, d); }); }
                /* The answer to this overlay's own question, whatever its rules do. */
                ctx.socket.on("bingo_state", function (d) { paint(host, cfg, d); });
                ctx.socket.on("connect", ask);
                ask();
            }
            return { action: function (target, item, raw) { if (target === "bingo_show") { paint(host, cfg, raw); } } };
        },
        sample: function (host, cfg) {
            var texts = ["Dies to fall damage", "Someone gifts a sub", "\u201cOne more game\u201d", "Cat on camera", "Forgets to unmute", "Raid!",
                "Chat says F", "Rage laugh", "Drinks water"];
            paint(host, Object.assign({}, cfg, { bng_hide: false }), { state: "open", title: "Stream bingo", size: 3, command: "!bingo", players: 14, winners: [],
                squares: texts.map(function (t, i) { return { n: i + 1, text: t, done: i === 1 || i === 4 || i === 8 }; }) });
        }
    });
})(typeof window !== "undefined" ? window : null);
