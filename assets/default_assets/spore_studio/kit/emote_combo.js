/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Emote combo block: when several viewers send the same emote or word, it pops up with a counter
 * that grows with every new viewer. Mycelian counts the viewers (modules/chat_pulse.py) and sends
 * a chat_combo event for each message that at least two viewers have in common.
 */
(function (root) {
    var K = root && root.SporeKit;
    if (!K || K.get("emote_combo")) { return; }

    var FIELDS = [
        { key: "ec_min", label: "Viewers needed", type: "number", default: 3, min: 2, max: 200,
          tooltip: "How many different viewers have to send it before it shows" },
        { key: "ec_window_s", label: "Within (seconds)", type: "number", default: 10, min: 1, max: 60,
          tooltip: "Their messages have to come this close together" },
        { key: "ec_words", label: "Count words too", type: "checkbox", default: true,
          tooltip: "On: short messages like GG count as well. Off: only emotes." },
        { key: "ec_ignore", label: "Never count", type: "text", default: "",
          tooltip: "Words or emotes that never show, separated by commas" },
        { key: "ec_kick", label: "Kick emotes", type: "checkbox", default: false, tooltip: "On: an emote from Kick shows as its picture. Off: it counts as a word." },
        { key: "ec_7tv", label: "7TV emotes", type: "checkbox", default: false, tooltip: "On: a 7TV emote shows as its picture. Off: it counts as a word." },
        { key: "ec_bttv", label: "BetterTTV emotes", type: "checkbox", default: false, tooltip: "On: a BetterTTV emote shows as its picture. Off: it counts as a word." },
        { key: "ec_ffz", label: "FrankerFaceZ emotes", type: "checkbox", default: false, tooltip: "On: a FrankerFaceZ emote shows as its picture. Off: it counts as a word." },
        { key: "ec_label", label: "Label", type: "text", default: "COMBO", tooltip: "Small text under the number. Empty hides it." },
        { key: "ec_format", label: "Counter", type: "text", default: "x{viewers}",
          tooltip: "{viewers} is how many viewers joined in, {text} is the word or emote's name" },
        { key: "ec_show_name", label: "Show the emote's name", type: "checkbox", default: false,
          tooltip: "Words always show; this adds an emote's name next to its picture" },
        { key: "ec_hold_s", label: "Stays for (seconds)", type: "number", default: 5, min: 1, max: 60,
          tooltip: "How long it stays after the last message that joined in" },
        { key: "ec_rows", label: "Combos at once", type: "number", default: 1, min: 1, max: 5,
          tooltip: "How many different combos can show together. The biggest ones stay." },
        { key: "ec_grow", label: "Grows with the combo", type: "checkbox", default: true,
          tooltip: "The picture and number get bigger with every viewer who joins in" },
        { key: "ec_hit", label: "Each new viewer", type: "select", default: "pop",
          options: [{ value: "pop", label: "Pops" }, { value: "shake", label: "Shakes" }, { value: "none", label: "Only changes the number" }],
          tooltip: "What the combo does when someone joins in" },
        { key: "ec_accent", label: "Number color", type: "color", default: "#facc15", tooltip: "Color of the counter" }
    ];

    var CSS = ".spore-kit-emote_combo { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: .3em; }\n" +
        ".spore-ec { display: flex; align-items: center; gap: .35em; max-width: 100%; line-height: 1; transition: opacity .3s ease, transform .3s ease; }\n" +
        ".spore-ec.is-out { opacity: 0; transform: translateY(.3em) scale(.9); }\n" +
        ".spore-ec-in { display: flex; align-items: center; gap: .35em; min-width: 0; transition: transform .25s cubic-bezier(.2, 1.6, .4, 1); }\n" +
        ".spore-ec img { height: 1.7em; width: auto; max-width: 5em; object-fit: contain; }\n" +
        ".spore-ec-text { font-weight: 800; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }\n" +
        ".spore-ec-count { display: flex; flex-direction: column; align-items: flex-start; }\n" +
        ".spore-ec-count b { font-weight: 900; font-size: 1.15em; white-space: nowrap; font-variant-numeric: tabular-nums; }\n" +
        ".spore-ec-count small { font-size: .38em; font-weight: 800; letter-spacing: .14em; opacity: .9; }\n" +
        ".spore-ec.is-pop .spore-ec-in { animation: sporeEcPop .32s ease-out; }\n" +
        ".spore-ec.is-shake .spore-ec-in { animation: sporeEcShake .32s linear; }\n" +
        "@keyframes sporeEcPop { 0%, 100% { transform: scale(var(--ec-size)); } 35% { transform: scale(calc(var(--ec-size) * 1.25)); } }\n" +
        "@keyframes sporeEcShake { 0%, 100% { transform: scale(var(--ec-size)); } 25% { transform: scale(var(--ec-size)) rotate(-7deg); } 60% { transform: scale(var(--ec-size)) rotate(6deg); } 80% { transform: scale(var(--ec-size)) rotate(-3deg); } }";

    function scaleFor(cfg, viewers) {
        return cfg.ec_grow ? Math.min(1.6, 1 + Math.max(0, viewers - cfg.ec_min) * 0.04) : 1;
    }

    function row(cfg) {
        var node = K.make("div", "spore-ec");
        var inner = K.make("div", "spore-ec-in");
        var img = K.make("img");
        img.alt = "";
        var count = K.make("div", "spore-ec-count");
        count.appendChild(K.make("b"));
        count.appendChild(K.make("small", "", cfg.ec_label));
        count.children[1].style.display = cfg.ec_label ? "" : "none";
        count.style.color = cfg.ec_accent;
        inner.appendChild(img);
        inner.appendChild(K.make("span", "spore-ec-text"));
        inner.appendChild(count);
        node.appendChild(inner);
        return node;
    }

    function paint(node, cfg, combo) {
        var inner = node.children[0], img = inner.children[0], text = inner.children[1];
        if (combo.url && img.getAttribute("src") !== combo.url) { img.setAttribute("src", combo.url); }
        img.style.display = combo.url ? "" : "none";
        text.textContent = combo.text;
        text.style.display = !combo.url || cfg.ec_show_name ? "" : "none";
        inner.children[2].children[0].textContent = K.format(cfg.ec_format, { viewers: combo.viewers, text: combo.text });
        var size = scaleFor(cfg, combo.viewers).toFixed(2);
        inner.style.setProperty("--ec-size", size);
        inner.style.transform = "scale(" + size + ")";
    }

    /* How many viewers the message's combo has inside the block's own time window. */
    function within(raw, seconds) {
        return 1 + (Array.isArray(raw.recent_ages) ? raw.recent_ages : []).filter(function (age) { return Number(age) <= seconds; }).length;
    }

    function Combos(host, cfg) {
        this.host = host;
        this.cfg = cfg;
        this.active = Object.create(null);      // key -> {text, url, viewers, since, last, node, timer}
        this.pictures = Object.create(null);    // emote name -> picture
        this.pictureCount = 0;
        this.ignore = cfg.ec_ignore.split(",").map(function (t) { return t.trim().toLowerCase(); }).filter(Boolean);
    }

    /* Chat messages say which picture belongs to an emote's name. */
    Combos.prototype.learn = function (raw) {
        var self = this, cfg = this.cfg;
        K.messageParts(raw, { kick: cfg.ec_kick, "7tv": cfg.ec_7tv, bttv: cfg.ec_bttv, ffz: cfg.ec_ffz }).forEach(function (p) {
            var key = String(p.text || "").trim().toLowerCase();
            if (!p.url || !key || self.pictures[key] === p.url) { return; }
            if (self.pictureCount > 500) { self.pictures = Object.create(null); self.pictureCount = 0; }
            self.pictures[key] = p.url;
            self.pictureCount++;
            var combo = self.active[key];
            if (combo && !combo.url) { combo.url = p.url; paint(combo.node, self.cfg, combo); }
        });
    };

    Combos.prototype.add = function (raw) {
        raw = raw || {};
        var self = this, cfg = this.cfg;
        var text = String(raw.text || "").trim(), key = text.toLowerCase();
        if (!key || this.ignore.indexOf(key) >= 0) { return; }
        var url = raw.picture ? K.emoteUrl(raw.picture) : (this.pictures[key] || "");
        var emote = !!(url || raw.emote);
        if (!emote && !cfg.ec_words) { return; }
        var now = Date.now(), count = within(raw, cfg.ec_window_s), combo = this.active[key];
        if (combo) {
            /* Someone who already joined in doesn't count twice. */
            var own = raw.own_age == null ? Infinity : Number(raw.own_age) * 1000;
            var fresh = now - own < combo.since - cfg.ec_window_s * 1000;
            var before = combo.viewers;
            combo.viewers = Math.max(count, before + (fresh ? 1 : 0));
            combo.last = now;
            combo.url = combo.url || url;
            paint(combo.node, cfg, combo);
            if (combo.viewers > before) { this.hit(combo); }
        } else {
            if (count < cfg.ec_min || !this.room(count)) { return; }
            combo = this.active[key] = { text: text, url: url, viewers: count, since: now, last: now, node: row(cfg) };
            paint(combo.node, cfg, combo);
            this.host.appendChild(combo.node);
            this.hit(combo);
        }
        clearTimeout(combo.timer);
        combo.timer = setTimeout(function () { self.drop(key); }, cfg.ec_hold_s * 1000);
    };

    /* Is there a place for a combo this big? The smallest one makes way for a bigger one. */
    Combos.prototype.room = function (viewers) {
        var self = this, keys = Object.keys(this.active);
        if (keys.length < this.cfg.ec_rows) { return true; }
        var smallest = keys.sort(function (a, b) { return self.active[a].viewers - self.active[b].viewers; })[0];
        if (this.active[smallest].viewers >= viewers) { return false; }
        this.drop(smallest, true);
        return true;
    };

    Combos.prototype.hit = function (combo) {
        var kind = this.cfg.ec_hit;
        if (kind === "none") { return; }
        combo.node.classList.remove("is-" + kind);
        void combo.node.offsetWidth;
        combo.node.classList.add("is-" + kind);
    };

    Combos.prototype.drop = function (key, now) {
        var combo = this.active[key];
        if (!combo) { return; }
        delete this.active[key];
        clearTimeout(combo.timer);
        var remove = function () { if (combo.node.parentNode) { combo.node.parentNode.removeChild(combo.node); } };
        if (now) { remove(); return; }
        combo.node.classList.add("is-out");
        setTimeout(remove, 320);
    };

    K.define("emote_combo", {
        fields: FIELDS,
        css: CSS,
        editor: {
            size: { w: 420, h: 160 },
            style: { font_size: 64, color: "#ffffff", font_family: "Arial", font_weight: "bold" },
            content: ["ec_label", "ec_format"],
            settings: [["When it shows", ["ec_min", "ec_window_s", "ec_words", "ec_ignore"]],
                ["More emotes", ["ec_kick", "ec_7tv", "ec_bttv", "ec_ffz"]],
                ["On screen", ["ec_hold_s", "ec_rows", "ec_show_name"]]],
            start: { ec_kick: true, ec_7tv: true, ec_bttv: true, ec_ffz: true },
            design: [["Counter", ["ec_accent", "ec_grow", "ec_hit"]]],
            note: "Preview shows a sample. The overlay shows it when viewers send the same emote or word."
        },
        mount: function (host, cfg, ctx) {
            var combos = new Combos(host, cfg);
            if (ctx.socket) {
                ctx.socket.on("new-message", function (raw) { combos.learn(raw); });
                if (!ctx.drives("combo_show")) { ctx.socket.on("chat_combo", function (raw) { combos.add(raw); }); }
            }
            return {
                combos: combos,
                action: function (target, item, raw) {
                    if (target === "combo_show") { combos.add(raw); }
                    if (target === "combo_clear") { Object.keys(combos.active).forEach(function (k) { combos.drop(k); }); }
                }
            };
        },
        sample: function (host, cfg) {
            [["Kappa", "25", 12], ["GG", "", 5], ["PogChamp", "305954156", 4], ["LUL", "425618", 3], ["nice", "", 3]].slice(0, cfg.ec_rows).forEach(function (s) {
                var node = row(cfg);
                paint(node, cfg, { text: s[0], url: K.emoteUrl(s[1]), viewers: Math.max(cfg.ec_min, s[2]) });
                host.appendChild(node);
            });
        }
    });
})(typeof window !== "undefined" ? window : null);
