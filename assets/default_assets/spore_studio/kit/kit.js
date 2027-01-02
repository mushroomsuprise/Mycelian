/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Spore Studio "kit" blocks: blocks that live in one file each (kit/<type>.js) and are drawn by
 * the same code in the overlay and in the editor.
 *
 * An overlay only holds an empty element with data-spore-kit="<type>" and one data-spore-*
 * attribute per setting. The shared runtime (spore_data_runtime.js, sporeKitBlock) loads this
 * file, which loads the block's own file and mounts it. So a fix to a block reaches every saved
 * overlay at once: nothing has to be saved again.
 *
 * A block file calls SporeKit.define(type, {
 *     fields: [...],          its settings, in the editor's property schema plus `default`
 *     editor: {...},          size, style, content / settings / design groups (editor.js reads it)
 *     css: "...",             rules under .spore-kit-<type>
 *     mount: function (host, cfg, ctx) -> { action(target, item, raw, options) }
 *     sample: function (host, cfg, size)   a still picture for the editor's canvas
 * });
 *
 * ctx: { el, socket (null in tests without one), preview, helix(endpoint, params, cb),
 *        drives(target), emit(event, data), load(cb), save(doc) }
 *
 * modules/spore_studio/kit_blocks.py holds the same settings for the exporter (tests compare them).
 */
(function (root) {
    if (!root || root.SporeKit) { return; }

    var BASE = "/assets/default_assets/spore_studio/kit/";
    var EMOTE_CDN = "https://static-cdn.jtvnw.net/emoticons/v2/";
    var blocks = {};
    var waiting = {};

    function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }

    function define(type, spec) {
        blocks[type] = spec;
        var list = waiting[type] || [];
        delete waiting[type];
        list.forEach(function (fn) { fn(spec); });
    }

    function get(type) { return has(blocks, type) ? blocks[type] : null; }

    /* Calls done(spec) once the block's file is in. */
    function load(type, done) {
        if (get(type)) { done(blocks[type]); return; }
        if (!/^[a-z_]+$/.test(String(type || ""))) { return; }
        if (waiting[type]) { waiting[type].push(done); return; }
        waiting[type] = [done];
        var tag = document.createElement("script");
        tag.src = BASE + type + ".js";
        tag.onerror = function () { delete waiting[type]; };
        (document.head || document.body).appendChild(tag);
    }

    function attrName(key) { return "data-spore-" + String(key).replace(/_/g, "-"); }

    function isOn(v) { return typeof v === "string" ? !/^(false|0|no|off|)$/i.test(v.trim()) : !!v; }

    /* The block's settings as usable values; read(key) gives a prop or an attribute's text. */
    function config(type, read) {
        var cfg = {};
        ((get(type) || {}).fields || []).forEach(function (f) {
            var raw = read(f.key);
            if (f.type === "checkbox") {
                cfg[f.key] = raw === undefined || raw === null || raw === "" ? f.default : isOn(raw);
            } else if (f.type === "number") {
                var n = raw === undefined || raw === null || raw === "" ? NaN : Number(raw);
                if (!isFinite(n)) { n = f.default; }
                if (f.min != null) { n = Math.max(f.min, n); }
                if (f.max != null) { n = Math.min(f.max, n); }
                cfg[f.key] = n;
            } else if (f.type === "select") {
                var known = f.options.some(function (o) { return o.value === String(raw); });
                cfg[f.key] = known ? String(raw) : f.default;
            } else {
                cfg[f.key] = raw === undefined || raw === null ? f.default : String(raw);
            }
        });
        return cfg;
    }

    function defaults(type) {
        var out = {};
        ((get(type) || {}).fields || []).forEach(function (f) { out[f.key] = f.default; });
        return out;
    }

    function styles(type) {
        var id = "spore-kit-css-" + type, spec = get(type);
        if (!spec || !spec.css || document.getElementById(id)) { return; }
        var tag = document.createElement("style");
        tag.id = id;
        tag.textContent = spec.css;
        (document.head || document.body).appendChild(tag);
    }

    /* A fresh layer that fills the block, so the block's own element keeps its style and handles. */
    function host(node, type) {
        styles(type);
        Array.prototype.slice.call(node.children || []).forEach(function (c) {
            if (c.classList && c.classList.contains("spore-kit-host")) { node.removeChild(c); }
        });
        var h = make("div", "spore-kit-host spore-kit-" + type);
        h.style.position = "relative";
        h.style.width = "100%";
        h.style.height = "100%";
        node.appendChild(h);
        return h;
    }

    /* Overlay: calls done(block) with the mounted block, mounting it the first time. */
    function mount(el, ctx, done) {
        if (!el) { return; }
        if (el._sporeKit) { if (done) { done(el._sporeKit); } return; }
        var type = el.getAttribute("data-spore-kit");
        load(type, function (spec) {
            if (!el._sporeKit) {
                var cfg = config(type, function (key) {
                    var v = el.getAttribute(attrName(key));
                    return v == null ? undefined : v;
                });
                el._sporeKit = spec.mount(host(el, type), cfg, ctx) || {};
            }
            if (done) { done(el._sporeKit); }
        });
    }

    /* Editor: a still sample. */
    function preview(node, type, props, size) {
        var spec = get(type);
        if (!spec) { return false; }
        var h = host(node, type);
        h.style.pointerEvents = "none";
        spec.sample(h, config(type, function (key) { return (props || {})[key]; }), { w: Number((size || {}).w) || 400, h: Number((size || {}).h) || 300 });
        return true;
    }

    /* ----- Helpers for the blocks ----- */

    function make(tag, cls, text) {
        var n = document.createElement(tag);
        if (cls) { n.className = cls; }
        if (text !== undefined && text !== null) { n.textContent = String(text); }
        return n;
    }

    /* Hides a block with nothing to show, its background too: that is on the element around it. The
     * element's own visibility is left to the overlay's rules. */
    function hide(h, on) {
        var id = "spore-kit-css-away";
        if (!document.getElementById(id)) {
            var tag = document.createElement("style");
            tag.id = id;
            tag.textContent = ".spore-kit-away { background: none !important; border-color: transparent !important; box-shadow: none !important; backdrop-filter: none !important; }";
            (document.head || document.body).appendChild(tag);
        }
        h.classList.toggle("is-off", !!on);
        if (h.parentNode && h.parentNode.classList) { h.parentNode.classList.toggle("spore-kit-away", !!on); }
    }

    /* Runs fit() now, and again when the block gets another size or a font arrives: for blocks that
     * measure what fits. Calling it again replaces the function. */
    function refit(host, fit) {
        var first = !host._kitFit;
        host._kitFit = fit;
        fit();
        if (!first) { return; }
        function again() { host._kitFit(); }
        if (root.ResizeObserver) { new root.ResizeObserver(again).observe(host); }
        if (document.fonts && document.fonts.ready && document.fonts.ready.then) { document.fonts.ready.then(again); }
    }

    function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }

    function format(template, tokens) {
        return String(template == null ? "" : template).replace(/\{(\w+)\}/g, function (whole, key) {
            return has(tokens, key) ? (tokens[key] == null ? "" : String(tokens[key])) : whole;
        });
    }

    function emoteUrl(id) {
        var text = String(id == null ? "" : id).trim();
        if (!text) { return ""; }
        if (/^(https?:|data:|\/|assets\/)/i.test(text)) { return text; }
        return EMOTE_CDN + encodeURIComponent(text) + "/default/dark/3.0";
    }

    /* A chat message in pieces: {text} or {text, url} for an emote. */
    function chatParts(raw) {
        raw = raw || {};
        var message = String(raw.message || ""), out = [];
        if (Array.isArray(raw.fragments) && raw.fragments.length) {
            raw.fragments.forEach(function (f) {
                if (!f) { return; }
                var text = String(f.text || f.emote_name || "");
                var url = f.type === "emote" && f.emote_id ? emoteUrl(f.emote_id) : (f.type === "gif" && f.url ? String(f.url) : "");
                if (url) { out.push({ text: text, url: url }); } else if (text) { out.push({ text: text }); }
            });
            return out;
        }
        /* The IRC string: "id:0-4,6-10/id2:12-16", counted in characters (not UTF-16 units). */
        var chars = Array.from(message), spots = [];
        String(typeof raw.emotes === "string" ? raw.emotes : "").split("/").forEach(function (part) {
            var bits = part.split(":");
            if (bits.length < 2) { return; }
            bits[1].split(",").forEach(function (range) {
                var ends = range.split("-").map(Number);
                if (isFinite(ends[0]) && isFinite(ends[1])) { spots.push({ from: ends[0], to: ends[1] + 1, id: bits[0] }); }
            });
        });
        spots.sort(function (a, b) { return a.from - b.from; });
        var at = 0;
        spots.forEach(function (s) {
            if (s.from < at || s.to > chars.length) { return; }
            if (s.from > at) { out.push({ text: chars.slice(at, s.from).join("") }); }
            out.push({ text: chars.slice(s.from, s.to).join(""), url: emoteUrl(s.id) });
            at = s.to;
        });
        if (at < chars.length) { out.push({ text: chars.slice(at).join("") }); }
        return out;
    }

    /* Pictures of emotes only come from the emote services themselves. */
    function emoteHost(url) {
        return /^https:\/\/(static-cdn\.jtvnw\.net|files\.kick\.com|cdn\.7tv\.app|cdn\.betterttv\.net|cdn\.frankerfacez\.com)\//.test(String(url || ""));
    }

    /* chatParts, with the emotes only Mycelian knows (emote_parts, modules/chat_emotes.py):
     * {text, url, over}. `over`: drawn on top of the one before it. on: {kick, "7tv", bttv, ffz};
     * the emotes of a service that is off stay words. */
    function messageParts(raw, on) {
        var given = (raw || {}).emote_parts;
        if (!Array.isArray(given) || !(on && (on.kick || on["7tv"] || on.bttv || on.ffz))) { return chatParts(raw); }
        var out = [];
        given.forEach(function (p) {
            if (!p) { return; }
            var text = String(p.text || ""), last = out[out.length - 1];
            var own = p.service === "twitch" || p.service === "gif";
            if (p.url && (own || (on[p.service] === true && emoteHost(p.url)))) {
                out.push({ text: text, url: p.service === "twitch" ? String(p.url).replace(/\/2\.0$/, "/3.0") : String(p.url), over: !!p.over });
            } else if (text) {
                if (last && !last.url) { last.text += text; } else { out.push({ text: text }); }
            }
        });
        return out;
    }

    /* The same small number for the same text every time (colors, shapes). */
    function hash(text) {
        var h = 2166136261;
        String(text || "").split("").forEach(function (c) { h = Math.imul(h ^ c.charCodeAt(0), 16777619) >>> 0; });
        return h;
    }

    function names(text) {
        return String(text || "").toLowerCase().split(/[\s,]+/).map(function (n) { return n.replace(/^@/, ""); }).filter(Boolean);
    }

    root.SporeKit = {
        define: define, get: get, load: load, config: config, defaults: defaults, attrName: attrName, styles: styles,
        mount: mount, preview: preview, types: function () { return Object.keys(blocks); },
        make: make, clear: clear, hide: hide, refit: refit, format: format, emoteUrl: emoteUrl, chatParts: chatParts, messageParts: messageParts,
        emoteHost: emoteHost, hash: hash, names: names
    };
})(typeof window !== "undefined" ? window : null);
