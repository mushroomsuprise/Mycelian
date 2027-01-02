/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Chat box: the messages of Twitch, YouTube and Kick chat as rows that come and go.
 *
 * It gets the same messages as the Chat overlay ("new-message", with emote_parts from
 * modules/chat_emotes.py) and follows the same moderation: deleted messages, timeouts, bans and a
 * cleared chat. Everything a viewer wrote goes in as text nodes, never as HTML; pictures only come
 * from the services' own addresses.
 *
 * It runs for hours in a busy chat: messages wait in a list no longer than the box and are drawn a
 * few times a second, and every other list here has a fixed length.
 */
(function (root) {
    if (!root || !root.SporeKit) { return; }
    var K = root.SporeKit;

    var FIELDS = [
        { key: "cb_twitch", label: "Twitch chat", type: "checkbox", default: true, tooltip: "Show messages from Twitch chat" },
        { key: "cb_youtube", label: "YouTube chat", type: "checkbox", default: true, tooltip: "Show messages from YouTube chat. Enable YouTube Chat has to be on in the Chat overlay's settings." },
        { key: "cb_kick", label: "Kick chat", type: "checkbox", default: true, tooltip: "Show messages from Kick chat. Enable Kick Chat has to be on in the Chat overlay's settings." },
        { key: "cb_max", label: "Most messages", type: "number", default: 12, min: 1, max: 100, tooltip: "The oldest message goes when there are more" },
        { key: "cb_newest", label: "Newest message", type: "select", default: "bottom", options: [
            { value: "bottom", label: "At the bottom" }, { value: "top", label: "At the top" }], tooltip: "Where a new message comes in" },
        { key: "cb_fade_s", label: "Fade out after (seconds)", type: "number", default: 0, min: 0, max: 3600, tooltip: "0 keeps a message until newer ones push it out" },
        { key: "cb_keep", label: "Keep messages after a refresh", type: "checkbox", default: true,
          tooltip: "When OBS loads the overlay again, everything in the box is still there. It starts empty once Mycelian and OBS have both been closed." },
        { key: "cb_filter", label: "Hide who the Chat overlay hides", type: "checkbox", default: true,
          tooltip: "Uses the names under Filtered Usernames in the Chat overlay's settings, such as your bots" },
        { key: "cb_hide", label: "Also hide", type: "text", default: "", tooltip: "More names that never show, separated by commas" },
        { key: "cb_commands", label: "Hide commands", type: "checkbox", default: true, tooltip: "Leaves out messages that start with !" },
        { key: "cb_notices", label: "Show channel notices", type: "checkbox", default: true, tooltip: "Lines that Twitch writes in chat itself, such as watch streaks" },
        { key: "cb_replies", label: "Show what a reply answers", type: "checkbox", default: true, tooltip: "A small line with the message it answers" },
        { key: "cb_mark", label: "Platform mark", type: "select", default: "others", options: [
            { value: "others", label: "YouTube and Kick only" }, { value: "always", label: "Every message" }, { value: "never", label: "Never" }],
          tooltip: "A small logo that shows where a message comes from" },
        { key: "cb_badges", label: "Show badges", type: "checkbox", default: true, tooltip: "Moderator, VIP, subscriber and other chat badges" },
        { key: "cb_avatars", label: "Show profile pictures", type: "checkbox", default: false, tooltip: "The viewer's picture next to the message" },
        { key: "cb_time", label: "Show the time", type: "select", default: "off", options: [
            { value: "off", label: "No" }, { value: "24", label: "24 hours (19:30)" }, { value: "12", label: "12 hours (7:30 PM)" }], tooltip: "When the message was sent" },
        { key: "cb_emotes", label: "Emotes as pictures", type: "select", default: "all", options: [
            { value: "all", label: "All, with 7TV, BetterTTV and FrankerFaceZ" }, { value: "own", label: "Only from Twitch and Kick" }, { value: "none", label: "None, show their names" }],
          tooltip: "Which emotes show as a picture" },
        { key: "cb_emote_size", label: "Emote size (%)", type: "number", default: 150, min: 50, max: 500, tooltip: "100 is as high as the letters" },
        { key: "cb_layout", label: "Name and message", type: "select", default: "inline", options: [
            { value: "inline", label: "On one line" }, { value: "below", label: "Message under the name" }], tooltip: "How a row is laid out" },
        { key: "cb_name_color", label: "Name color", type: "color", default: "", tooltip: "Empty gives every viewer their own chat color" },
        { key: "cb_readable", label: "Keep names readable", type: "checkbox", default: true, tooltip: "Makes name colors lighter or darker when they are hard to read" },
        { key: "cb_msg_bg", label: "Message background", type: "color", default: "", tooltip: "Fill behind each message. Empty for none." },
        { key: "cb_notice_color", label: "Notice color", type: "color", default: "#a78bfa", tooltip: "Color of channel notices and lines added by a rule" },
        { key: "cb_gap", label: "Space between messages (px)", type: "number", default: 6, min: 0, max: 100, tooltip: "Distance from one message to the next" },
        { key: "cb_pad", label: "Message padding (px)", type: "number", default: 4, min: 0, max: 100, tooltip: "Space around the text of a message" },
        { key: "cb_radius", label: "Message corners (px)", type: "number", default: 8, min: 0, max: 100, tooltip: "Rounding of the message background" },
        { key: "cb_anim", label: "New message", type: "select", default: "slide", options: [
            { value: "slide", label: "Slides in" }, { value: "fade", label: "Fades in" }, { value: "pop", label: "Pops in" }, { value: "none", label: "No animation" }],
          tooltip: "How a message comes in" }
    ];

    function svg(box, inner) { return 'url("data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + box + '">' + inner + "</svg>") + '")'; }

    var MARKS = { twitch: "Twitch", youtube: "YouTube", kick: "Kick" };
    /* Badges every platform has. Twitch's own pictures replace them on Twitch once they are known. */
    var BADGES = {
        broadcaster: ["#e11d2e", '<path d="M4 6h6v6H4zM11 8l3-2v6l-3-2z"/>'],
        moderator: ["#15933a", '<path d="M14 3l-1 3-6 6-1-1 6-6zM4 9l5 5-1 1-2-2-2 2-1-1 2-2-2-2z"/>'],
        vip: ["#c2188f", '<path d="M5 4h8l3 4-7 7-7-7z"/>'],
        subscriber: ["#6d4ae0", '<path d="M9 3l1.8 3.8 4.2.5-3.1 2.9.8 4.1L9 12.3l-3.7 2 .8-4.1L3 7.3l4.2-.5z"/>']
    };
    var CSS = ".spore-kit-chat_box { display: flex; flex-direction: column; justify-content: flex-end; overflow: hidden; line-height: 1.35; text-align: left; }" +
        ".spore-kit-chat_box.is-top { justify-content: flex-start; }" +
        ".spore-cb-row { position: relative; flex: none; display: flex; gap: .5em; align-items: flex-start; box-sizing: border-box; max-width: 100%;" +
        " margin-top: var(--cb-gap); padding: var(--cb-pad) calc(var(--cb-pad) * 1.5); border-radius: var(--cb-radius); background: var(--cb-bg); }" +
        ".spore-cb-row:first-child { margin-top: 0; }" +
        ".spore-cb-main { flex: 1; min-width: 0; overflow-wrap: anywhere; }" +
        ".spore-cb-face { flex: none; width: 1.9em; height: 1.9em; border-radius: 50%; overflow: hidden; display: flex; align-items: center; justify-content: center; color: #fff; text-shadow: none; }" +
        ".spore-cb-face img { width: 100%; height: 100%; object-fit: cover; }" +
        ".spore-cb-reply { display: block; font-size: .72em; opacity: .75; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }" +
        ".spore-cb-time { font-size: .75em; opacity: .7; margin-right: .4em; font-variant-numeric: tabular-nums; }" +
        ".spore-cb-mark, .spore-cb-badge { display: inline-block; width: 1em; height: 1em; margin-right: .25em; vertical-align: -.13em; border-radius: .15em; background: center / contain no-repeat; }" +
        ".spore-cb-mark.is-twitch { background-image: " + svg("18 18", '<path fill="#9146ff" d="M3 1h13v9l-4 4H9l-3 3v-3H2V4z"/><path fill="#fff" d="M8 5h1.6v4H8zM12 5h1.6v4H12z"/>') + "; }" +
        ".spore-cb-mark.is-youtube { background-image: " + svg("18 18", '<rect y="3" width="18" height="12" rx="3.5" fill="#f00"/><path fill="#fff" d="M7 6l5 3-5 3z"/>') + "; }" +
        ".spore-cb-mark.is-kick { background-image: " + svg("18 18", '<rect width="18" height="18" rx="2" fill="#53fc18"/><path fill="#111" d="M4 3h4v4h1V6h1V5h1V4h4v4h-2v1h-1v1h1v1h2v4h-4v-1h-1v-1H9v-1H8v3H4z"/>') + "; }" +
        Object.keys(BADGES).map(function (name) {
            return ".spore-cb-badge.is-" + name + " { background-image: " + svg("18 18", '<rect width="18" height="18" rx="2" fill="' + BADGES[name][0] + '"/><g fill="#fff">' + BADGES[name][1] + "</g>") + "; }";
        }).join("") +
        ".spore-cb-name { font-weight: 700; unicode-bidi: isolate; }" +
        ".spore-cb-text { unicode-bidi: isolate; }" +
        ".is-below .spore-cb-text { display: block; }" +
        ".spore-cb-emote { position: relative; display: inline-block; vertical-align: middle; margin: -.2em .05em; }" +
        ".spore-cb-emote img { display: block; height: var(--cb-emote); width: auto; max-width: calc(var(--cb-emote) * 4); object-fit: contain; }" +
        ".spore-cb-emote img + img { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); }" +
        ".spore-cb-row.is-notice { color: var(--cb-notice); font-style: italic; }" +
        ".spore-cb-row.is-slide { animation: spore-cb-slide .28s ease-out; }" +
        ".spore-cb-row.is-fade { animation: spore-cb-fade .35s ease-out; }" +
        ".spore-cb-row.is-pop { animation: spore-cb-pop .28s ease-out; }" +
        ".spore-cb-row.is-out { opacity: 0; transition: opacity .4s; }" +
        "@keyframes spore-cb-slide { from { opacity: 0; transform: translateX(-1.5em); } }" +
        "@keyframes spore-cb-fade { from { opacity: 0; } }" +
        "@keyframes spore-cb-pop { from { opacity: 0; transform: scale(.8); } 70% { transform: scale(1.03); } }";

    var COLORS = ["#ff6b6b", "#4dabf7", "#51cf66", "#ffa94d", "#cc5de8", "#22b8cf", "#fcc419", "#f783ac", "#748ffc", "#20c997"];
    var DRAW_MS = 80;          /* how often waiting messages are drawn */
    var LETTERS = 600;         /* longest message shown */
    var SEEN = 1000;           /* message ids remembered, so nothing shows twice */
    var FACES = 500;           /* profile pictures remembered */
    var ASK_AGAIN = 300000;    /* ms before a viewer without a picture is asked about again */
    var BADGES_AGAIN = 60000;  /* ms before badges are asked for again while Twitch hasn't given any */
    var MEMORY = "/assets/default_assets/chat_memory.js";
    var GIF_HOST = /^https:\/\/([\w-]+\.)*(giphy\.com|tenor\.com|jtvnw\.net)\//;

    /* ----- Colors ----- */

    function rgb(text) {
        var hex = /^#([0-9a-f]{3,8})$/i.exec(String(text || "").trim());
        if (hex) {
            var h = hex[1].length < 6 ? hex[1].replace(/./g, "$&$&") : hex[1];
            return [0, 2, 4].map(function (i) { return parseInt(h.substr(i, 2), 16); }).concat(h.length > 6 ? parseInt(h.substr(6, 2), 16) / 255 : 1);
        }
        var n = /^rgba?\(/i.test(String(text || "")) ? String(text).match(/[\d.]+/g).map(Number) : null;
        return n && n.length >= 3 ? [n[0], n[1], n[2], n.length > 3 ? n[3] : 1] : null;
    }

    function light(c) {
        var v = [0, 1, 2].map(function (i) { var s = c[i] / 255; return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4); });
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
    }

    /* The same color, mixed with white or black until it stands out from what is behind it. */
    function readable(color, behind) {
        var c = rgb(color);
        if (!c || !behind) { return color; }
        var back = light(behind), to = back < 0.18 ? 255 : 0;
        for (var i = 0; i <= 10; i++) {
            var mixed = [0, 1, 2].map(function (k) { return Math.round(c[k] + (to - c[k]) * i / 10); });
            var a = light(mixed), contrast = (Math.max(a, back) + 0.05) / (Math.min(a, back) + 0.05);
            if (contrast >= 4.5) { return i ? "rgb(" + mixed.join(", ") + ")" : color; }
        }
        return to ? "#ffffff" : "#000000";
    }

    /* What names are read against: the message's own fill, the block's, or a guess from the text
     * color when both are see-through (light letters are meant for a dark picture). */
    function backdrop(host, fill) {
        var css = root.getComputedStyle ? function (n) { return root.getComputedStyle(n); } : function () { return {}; };
        var solid = [rgb(fill), host.parentNode && rgb(css(host.parentNode).backgroundColor)].filter(function (c) { return c && c[3] >= 0.5; })[0];
        if (solid) { return solid; }
        var text = rgb(css(host).color);
        return text && light(text) < 0.18 ? [255, 255, 255, 1] : [24, 24, 27, 1];
    }

    /* Calls done(MycelianChatMemory), or done(null) when its script can't be loaded. */
    function withMemory(done) {
        if (root.MycelianChatMemory) { done(root.MycelianChatMemory); return; }
        var tag = document.createElement("script");
        tag.src = MEMORY;
        tag.onload = tag.onerror = function () { done(root.MycelianChatMemory || null); };
        (document.head || document.body).appendChild(tag);
    }

    /* ----- The box ----- */

    function keyOf(name) { return String(name || "").trim().replace(/^@/, "").toLowerCase(); }

    function platformOf(raw) {
        var p = String(raw.platform || raw.source || "twitch").toLowerCase();
        return has(MARKS, p) ? p : "twitch";
    }

    function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }

    /* Letters stacked on one another ("zalgo") stay within their line. */
    function calm(text) { return String(text).replace(/([\u0300-\u036f\u0483-\u0489\u1ab0-\u1aff\u20d0-\u20ff]{2})[\u0300-\u036f\u0483-\u0489\u1ab0-\u1aff\u20d0-\u20ff]+/g, "$1"); }

    /* Seconds since 1970 as 19:30 or 7:30 PM. */
    function clock(seconds, half) {
        var at = new Date(Number(seconds) > 0 ? Number(seconds) * 1000 : Date.now()), h = at.getHours(), m = at.getMinutes();
        var text = (half ? h % 12 || 12 : (h < 10 ? "0" : "") + h) + ":" + (m < 10 ? "0" : "") + m;
        return half ? text + (h < 12 ? " AM" : " PM") : text;
    }

    function Box(host, cfg) {
        this.host = host;
        this.cfg = cfg;
        this.rows = [];             /* oldest first: {node, id, user, name, platform, at, face} */
        this.queue = [];            /* waiting to be drawn, never more than fit */
        this.seen = Object.create(null);
        this.order = [];            /* what is in `seen`, oldest first */
        this.hidden = Object.create(null);
        this.own = K.names(cfg.cb_hide);
        this.badges = null;
        this.faces = new Map();     /* platform:name -> {url, at} */
        this.wanted = Object.create(null);
        this.ask = null;            /* function (platform, names) */
        this.changed = function () {};
        this.still = false;         /* the editor's picture: no animation, no timers */
        host.classList.toggle("is-top", cfg.cb_newest === "top");
        host.classList.toggle("is-below", cfg.cb_layout === "below");
        var s = host.style;
        s.setProperty("--cb-gap", cfg.cb_gap + "px");
        s.setProperty("--cb-pad", cfg.cb_pad + "px");
        s.setProperty("--cb-radius", cfg.cb_radius + "px");
        s.setProperty("--cb-bg", cfg.cb_msg_bg || "transparent");
        s.setProperty("--cb-emote", (cfg.cb_emote_size / 100).toFixed(2) + "em");
        s.setProperty("--cb-notice", cfg.cb_notice_color || "inherit");
    }

    /* The Chat overlay's own list of hidden names. */
    Box.prototype.filters = function (config) {
        var values = {}, hidden = Object.create(null);
        ((config && config.elements) || []).forEach(function (e) { if (e && e.id) { values[e.id] = e.value; } });
        if (!/^(false|0)$/i.test(String(values.EnableUsernameFiltering))) {
            String(values.FilteredUsernames || "").split("\n").forEach(function (n) { if (keyOf(n)) { hidden[keyOf(n)] = true; } });
        }
        this.hidden = hidden;
    };

    function wordsOf(raw) { return String(raw.message || raw.message_text || raw.text || "").trim(); }

    Box.prototype.wants = function (raw) {
        var cfg = this.cfg;
        if (!wordsOf(raw)) { return false; }
        if (raw.added) { return true; }                       /* by a rule or a connector, not by a viewer */
        if (!cfg["cb_" + platformOf(raw)]) { return false; }
        if (raw.type === "event") { return cfg.cb_notices; }
        var names = [keyOf(raw.username), keyOf(raw.user_login)].filter(Boolean), self = this;
        if (names.some(function (n) { return self.own.indexOf(n) >= 0 || (cfg.cb_filter && self.hidden[n]); })) { return false; }
        return !(cfg.cb_commands && wordsOf(raw).charAt(0) === "!");
    };

    /* One message arrives. `at`: when it came, for one that was here before a refresh. */
    Box.prototype.add = function (raw, at) {
        raw = raw || {};
        var old = at != null;
        at = old ? Number(at) || 0 : Date.now();
        var id = String(raw.id || raw.twmsgid || ""), mark = (raw.type === "event" ? "event " : "") + id;
        if (id) {
            if (this.seen[mark]) { return; }
            this.seen[mark] = true;
            this.order.push(mark);
            if (this.order.length > SEEN) { delete this.seen[this.order.shift()]; }
        }
        if (!this.wants(raw) || (this.cfg.cb_fade_s && Date.now() - at >= this.cfg.cb_fade_s * 1000)) { return; }
        this.queue.push({ raw: raw, id: id, at: at, old: old });
        if (this.queue.length > this.cfg.cb_max) { this.queue.shift(); }
        var self = this;
        if (!this.drawing) { this.drawing = setTimeout(function () { self.draw(); }, DRAW_MS); }
    };

    Box.prototype.draw = function () {
        var self = this, part = document.createDocumentFragment(), top = this.cfg.cb_newest === "top";
        this.drawing = null;
        this.queue.splice(0).forEach(function (m) {
            var row = self.row(m.raw);
            row.id = m.id;
            row.at = m.at;
            row.raw = m.raw;
            if (!self.still && !m.old && self.cfg.cb_anim !== "none") { row.node.classList.add("is-" + self.cfg.cb_anim); }
            if (top) { part.insertBefore(row.node, part.firstChild); } else { part.appendChild(row.node); }
            self.rows.push(row);
        });
        if (top) { this.host.insertBefore(part, this.host.firstChild); } else { this.host.appendChild(part); }
        while (this.rows.length > this.cfg.cb_max) { this.remove(this.rows[0]); }
        this.expire();
        this.changed();
    };

    /* One timer, for the oldest message. */
    Box.prototype.expire = function () {
        var self = this, stay = this.cfg.cb_fade_s * 1000, now = Date.now();
        clearTimeout(this.fading);
        this.fading = null;
        if (!stay || this.still) { return; }
        while (this.rows.length && now - this.rows[0].at >= stay) { this.remove(this.rows[0], true); }
        if (this.rows.length) { this.fading = setTimeout(function () { self.expire(); }, Math.max(50, this.rows[0].at + stay - now)); }
    };

    Box.prototype.remove = function (row, slowly) {
        var at = this.rows.indexOf(row), node = row.node;
        if (at >= 0) { this.rows.splice(at, 1); }
        this.changed();
        function gone() { if (node.parentNode) { node.parentNode.removeChild(node); } }
        if (!slowly) { gone(); return; }
        node.classList.add("is-out");
        setTimeout(gone, 420);
    };

    /* What is in the box, for chat_memory.js. Simulated chat is not worth remembering. */
    Box.prototype.lines = function () {
        return this.rows.concat(this.queue).filter(function (r) { return !r.raw.simulated; })
            .map(function (r) { return { event: "line", data: r.raw, at: r.at }; });
    };

    /* Takes away what test(row) says, also what still waits to be drawn. */
    Box.prototype.drop = function (test) {
        var self = this;
        this.queue = this.queue.filter(function (m) {
            return !test({ id: m.id, user: String(m.raw.userid || m.raw.user_id || ""), name: keyOf(m.raw.username), login: keyOf(m.raw.user_login), platform: platformOf(m.raw) });
        });
        this.rows.slice().forEach(function (row) { if (test(row)) { self.remove(row); } });
        this.changed();
    };

    Box.prototype.clear = function (platform) {
        platform = String(platform || "").toLowerCase();
        this.drop(function (row) { return !platform || row.platform === platform; });
    };

    Box.prototype.moderate = function (data) {
        var act = (data && data.actions) || {}, platform = String((data && data.platform) || "").toLowerCase();
        if (act.delete && act.delete.message_id) {
            var id = String(act.delete.message_id);
            this.drop(function (row) { return row.id === id; });
        }
        [act.timeout, act.ban].forEach(function (t) {
            if (!t) { return; }
            var user = String(t.user_id || ""), name = keyOf(t.user_name);
            if (!user && !name) { return; }
            this.drop(function (row) {
                if (platform && row.platform !== platform) { return false; }
                return user && row.user ? row.user === user : !!name && (row.name === name || row.login === name);
            });
        }, this);
    };

    /* ----- One row ----- */

    /* The message in pieces, without "/me" and without the name a reply starts with. */
    Box.prototype.parts = function (raw) {
        var shown = this.cfg.cb_emotes, all = shown === "all", message = wordsOf(raw), parts;
        if (shown === "none") { parts = [{ text: message }]; } else {
            parts = K.messageParts(raw.message ? raw : { message: message }, { kick: true, "7tv": all, bttv: all, ffz: all });
        }
        var first = parts[0], last = parts[parts.length - 1], me = raw.is_action === true;
        if (first && !first.url) {
            if (/^\s*(\u0001ACTION |\/me )/i.test(first.text)) { me = true; first.text = first.text.replace(/^\s*\S+\s+/, ""); }
            var reply = raw.reply || {};
            [reply.parent_user_login, reply.parent_user_name].filter(Boolean).some(function (name) {
                var start = "@" + String(name).toLowerCase(), text = first.text.replace(/^\s+/, "");
                if (text.toLowerCase().indexOf(start) !== 0 || /^[\w]/.test(text.slice(start.length))) { return false; }
                first.text = text.slice(start.length).replace(/^[\s,:]+/, "");
                return true;
            });
        }
        if (last && !last.url) { last.text = last.text.replace(/\u0001\s*$/, ""); }
        return { list: parts, me: me };
    };

    function safePicture(url) { return K.emoteHost(url) || GIF_HOST.test(String(url || "")); }

    function write(node, parts) {
        var left = LETTERS, stack = null, space = null;
        parts.forEach(function (p) {
            if (left <= 0) { return; }
            if (p.url && safePicture(p.url)) {
                var img = K.make("img");
                img.alt = p.text;
                img.decoding = "async";
                img.referrerPolicy = "no-referrer";
                img.src = p.url;
                left -= 2;
                if (p.over && stack) {          /* drawn on top of the emote before it */
                    if (space) { node.removeChild(space); space = null; }
                    if (stack.childNodes.length < 6) { stack.appendChild(img); }
                    return;
                }
                stack = K.make("span", "spore-cb-emote");
                stack.appendChild(img);
                node.appendChild(stack);
                space = null;
                return;
            }
            var chars = Array.from(calm(p.text || ""));
            var text = chars.length > left ? chars.slice(0, left).join("") + "\u2026" : chars.join("");
            left -= chars.length;
            if (!text) { return; }
            var words = document.createTextNode(text);
            node.appendChild(words);
            if (text.trim()) { stack = null; space = null; } else { space = words; }
        });
    }

    Box.prototype.nameColor = function (raw) {
        var cfg = this.cfg;
        if (cfg.cb_name_color) { return cfg.cb_name_color; }
        var given = String(raw.color || "").trim();
        var color = /^#[0-9a-f]{6}$/i.test(given) ? given : COLORS[K.hash(keyOf(raw.username)) % COLORS.length];
        if (!cfg.cb_readable) { return color; }
        if (!this.behind) { this.behind = backdrop(this.host, cfg.cb_msg_bg); }
        return readable(color, this.behind);
    };

    /* "subscriber/12": the picture of 12 months, or of the highest step below it. */
    Box.prototype.badgePicture = function (set, version) {
        var of = this.badges && has(this.badges, set) ? this.badges[set] : null;
        if (!of) { return ""; }
        var url = has(of, version) ? of[version] : "";
        if (!url) {
            var steps = Object.keys(of).map(Number).filter(isFinite).sort(function (a, b) { return a - b; });
            var below = steps.filter(function (n) { return n <= Number(version); });
            url = of[String(below.length ? below[below.length - 1] : steps[0])] || "";
        }
        return /^https:\/\/static-cdn\.jtvnw\.net\//.test(String(url)) ? String(url) : "";
    };

    Box.prototype.addBadges = function (node, raw, platform) {
        var self = this;
        String(raw.badges || "").split(",").slice(0, 8).forEach(function (badge) {
            var bits = badge.trim().split("/"), set = bits[0];
            if (!set) { return; }
            /* Another platform's subscriber badge is not Twitch's: it gets the plain star. */
            var url = platform === "twitch" ? self.badgePicture(set, bits[1] || "1") : "", mark;
            if (url) {
                mark = K.make("img", "spore-cb-badge");
                mark.src = url;
                mark.alt = set.replace(/[_-]+/g, " ");
            } else if (has(BADGES, set)) {
                mark = K.make("span", "spore-cb-badge is-" + set);
                mark.setAttribute("role", "img");
                mark.setAttribute("aria-label", set);
            } else { return; }
            node.appendChild(mark);
        });
    };

    Box.prototype.row = function (raw) {
        var cfg = this.cfg, node = K.make("div", "spore-cb-row"), main = K.make("div", "spore-cb-main"), platform = platformOf(raw);
        var row = { node: node, id: "", user: String(raw.userid || raw.user_id || ""), name: keyOf(raw.username), login: keyOf(raw.user_login), platform: platform, at: 0, face: null, from: "" };
        if (raw.type === "event" || raw.type === "line") {
            node.classList.add("is-notice");
            write(main, [{ text: wordsOf(raw) }]);
            node.appendChild(main);
            return row;
        }
        if (cfg.cb_avatars) { this.portray(row, raw); }
        if (cfg.cb_replies && raw.reply && raw.reply.parent_user_name) {
            var body = Array.from(calm(String(raw.reply.parent_message_body || ""))).slice(0, 120).join("");
            main.appendChild(K.make("span", "spore-cb-reply", "\u21B3 @" + raw.reply.parent_user_name + (body ? ": " + body : "")));
        }
        if (cfg.cb_time !== "off") { main.appendChild(K.make("span", "spore-cb-time", clock(raw.timestamp, cfg.cb_time === "12"))); }
        if (cfg.cb_mark === "always" || (cfg.cb_mark === "others" && platform !== "twitch")) {
            var mark = K.make("span", "spore-cb-mark is-" + platform);
            mark.setAttribute("role", "img");
            mark.setAttribute("aria-label", MARKS[platform]);
            main.appendChild(mark);
        }
        if (cfg.cb_badges) { this.addBadges(main, raw, platform); }
        var color = this.nameColor(raw), parts = this.parts(raw);
        var name = K.make("span", "spore-cb-name", calm(raw.username || ""));
        name.style.color = color;
        main.appendChild(name);
        if (cfg.cb_layout !== "below") { main.appendChild(document.createTextNode(parts.me ? " " : ": ")); }
        var text = K.make("span", "spore-cb-text");
        if (parts.me) { text.style.color = color; }
        write(text, parts.list);
        main.appendChild(text);
        node.appendChild(main);
        return row;
    };

    /* ----- Profile pictures ----- */

    Box.prototype.portray = function (row, raw) {
        var face = K.make("div", "spore-cb-face", Array.from(String(raw.username || "?"))[0].toUpperCase());
        face.style.background = COLORS[K.hash(row.name) % COLORS.length];
        row.node.appendChild(face);
        row.face = face;
        if (raw.avatar) { this.show(row, raw.avatar); return; }
        if (!this.ask || raw.simulated || row.platform === "youtube") { return; }
        var login = row.login || row.name, key = row.platform + ":" + login, known = this.faces.get(key), self = this;
        if (!login) { return; }
        row.from = key;
        if (known && (known.url || Date.now() - known.at < ASK_AGAIN)) { this.show(row, known.url); return; }
        this.remember(key, "");
        (this.wanted[row.platform] = this.wanted[row.platform] || Object.create(null))[login] = true;
        if (this.asking) { return; }
        this.asking = setTimeout(function () {
            var wanted = self.wanted;
            self.asking = null;
            self.wanted = Object.create(null);
            Object.keys(wanted).forEach(function (p) { self.ask(p, Object.keys(wanted[p]).slice(-100)); });
        }, 200);
    };

    Box.prototype.remember = function (key, url) {
        this.faces.delete(key);
        this.faces.set(key, { url: url, at: Date.now() });
        if (this.faces.size > FACES) { this.faces.delete(this.faces.keys().next().value); }
    };

    Box.prototype.show = function (row, url) {
        if (!row.face || !/^https:\/\//i.test(String(url || ""))) { return; }
        var face = row.face, img = K.make("img");
        img.alt = "";
        img.referrerPolicy = "no-referrer";
        img.onload = function () { K.clear(face); face.appendChild(img); };
        img.src = String(url);
    };

    /* The answer: { platform, pictures: { name: link } } */
    Box.prototype.learn = function (data) {
        var self = this, platform = String((data && data.platform) || "").toLowerCase(), found = (data && data.pictures) || {};
        Object.keys(found).forEach(function (name) {
            var key = platform + ":" + keyOf(name), url = String(found[name] || "");
            if (!self.faces.has(key)) { return; }
            self.remember(key, url);
            self.rows.forEach(function (row) { if (row.from === key) { self.show(row, url); } });
        });
    };

    var KAPPA = "https://static-cdn.jtvnw.net/emoticons/v2/25/default/dark/3.0";
    var SAMPLES = [
        { username: "MossyMika", color: "#ef4444", badges: "moderator/1", message: "Welcome in everyone!" },
        { username: "SporeKid", color: "#22c55e", badges: "subscriber/3", message: "That jump was so close Kappa", emote_parts: [{ text: "That jump was so close " }, { text: "Kappa", url: KAPPA, service: "twitch" }] },
        { username: "GlowShroom", platform: "youtube", message: "Hello from YouTube, love the new look" },
        { type: "event", message: "PixelPip watched 5 streams in a row!" },
        { username: "Capella", platform: "kick", color: "#3b82f6", badges: "vip/1", message: "@SporeKid one more try",
          reply: { parent_user_name: "SporeKid", parent_user_login: "sporekid", parent_message_body: "That jump was so close Kappa" } }
    ];

    K.define("chat_box", {
        fields: FIELDS,
        css: CSS,
        editor: {
            size: { w: 460, h: 520 },
            style: { font_size: 22, color: "#ffffff", font_family: "Arial" },
            settings: [["Messages from", ["cb_twitch", "cb_youtube", "cb_kick"]],
                ["Messages", ["cb_max", "cb_newest", "cb_fade_s", "cb_keep", "cb_emotes"]],
                ["Next to the message", ["cb_badges", "cb_mark", "cb_avatars", "cb_time", "cb_replies", "cb_notices"]],
                ["Leave out", ["cb_filter", "cb_hide", "cb_commands"]]],
            design: [["Names", ["cb_name_color", "cb_readable"]],
                ["Messages", ["cb_layout", "cb_emote_size", "cb_msg_bg", "cb_notice_color", "cb_gap", "cb_pad", "cb_radius"]],
                ["Animation", ["cb_anim"]]],
            note: "Preview shows sample messages. The overlay shows your own chat."
        },
        mount: function (host, cfg, ctx) {
            var box = new Box(host, cfg), socket = ctx.socket;
            function filters() {
                if (!cfg.cb_filter || !root.fetch) { return Promise.resolve(); }
                return root.fetch("/api/template-config/chat", { credentials: "same-origin" }).then(function (r) { return r.ok ? r.json() : null; })
                    .then(function (config) { if (config) { box.filters(config); } }).catch(function () { /* keeps the names it has */ });
            }
            /* Badge pictures can't be read while Twitch isn't connected, so it asks again later. */
            var asked = 0;
            function badges() {
                if (!cfg.cb_badges || box.badges || Date.now() - asked < BADGES_AGAIN) { return false; }
                asked = Date.now();
                socket.emit("chat_badges_request", {});
                return true;
            }
            /* After a refresh everything that was in the box comes back, once the hidden names and the
             * badge pictures are known. Until then what happens in chat waits. */
            var early = [], there = [], memory = { live: function (run) { early.push(run); }, changed: function () {}, ready: function () {} };
            function live(run) { memory.live(run); }
            function ready(name) { there.push(name); memory.ready(name); }
            function connectMemory(make) {
                var page = String(root.__sporeTemplateName || "overlay") + "/" + ((ctx.el && ctx.el.id) || "chat");
                memory = make && socket ? make({ socket: socket, key: page, read: function () { return box.lines(); }, show: showAgain, waits: ["names", "badges"] })
                    : { live: function (run) { run(); }, changed: function () {}, ready: function () {} };
                box.changed = memory.changed;
                early.splice(0).forEach(live);
                there.forEach(memory.ready);
            }
            function connectorLine(raw) {
                raw = raw || {};
                return { username: raw.username, message: wordsOf(raw), badges: raw.is_moderator ? "moderator/1" : "", type: raw.username ? "chat" : "line", added: true, simulated: raw.simulated };
            }
            function takeOut(event, data) {
                if (event === "remove-messages") {
                    var gone = (Array.isArray(data) ? data : []).map(String);
                    box.drop(function (row) { return !!row.id && gone.indexOf(row.id) >= 0; });
                }
                if (event === "message_moderation") { box.moderate(data); }
                if (event === "clear-chat") { box.clear(data && data.platform); }
            }
            function showAgain(line) {
                if (line.event === "line") { box.add(line.data, line.at); } else { takeOut(line.event, line.data); }
            }
            if (!cfg.cb_keep || ctx.preview || !socket) { connectMemory(null); } else { withMemory(connectMemory); }
            filters().then(function () { ready("names"); });
            if (ctx.preview) { SAMPLES.forEach(function (raw) { box.add(raw); }); }
            if (socket) {
                if (!badges()) { ready("badges"); }
                socket.on("connect", function () { filters(); badges(); });
                socket.on("overlay-recovery", function () { asked = 0; badges(); });
                socket.on("chat_badges", function (data) {
                    var found = data && data.badges;
                    if (found && Object.keys(found).length) { box.badges = found; }
                    ready("badges");
                });
                socket.on("template_config_updated", function (data) { if (!data || !data.template || data.template === "chat") { filters(); } });
                if (!ctx.preview) {
                    box.ask = function (platform, names) { socket.emit("viewer_pictures_request", { platform: platform, names: names }); };
                    socket.on("viewer_pictures", function (data) { box.learn(data); });
                }
                socket.on("new-message", function (raw) { badges(); live(function () { box.add(raw); }); });
                socket.on("chat_add_message", function (raw) { live(function () { box.add(connectorLine(raw)); }); });
                ["remove-messages", "message_moderation", "clear-chat"].forEach(function (event) {
                    socket.on(event, function (data) { live(function () { takeOut(event, data); }); });
                });
            }
            return {
                box: box,
                action: function (target, item, raw) {
                    if (target === "chat_line") {
                        live(function () { box.add({ type: "line", added: true, message: String((item && item.text) || ""), simulated: !!(raw && raw.simulated) }); });
                    }
                    if (target === "chat_clear") { live(function () { box.clear(); }); }
                }
            };
        },
        sample: function (host, cfg) {
            var box = new Box(host, cfg);
            box.still = true;
            SAMPLES.forEach(function (raw) { box.add(raw); });
            clearTimeout(box.drawing);
            box.draw();
        }
    });
})(typeof window !== "undefined" ? window : null);
