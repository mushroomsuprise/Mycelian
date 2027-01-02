/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Slideshow: slides with a picture, a text or both, one after another: sponsors, socials, tips.
 *
 * The slides are one setting, one line per slide: "seconds | picture | text" (kit_controls.js has
 * the editor for it). A line without "|" is a slide with only that text, so Source Settings can
 * hold a plain list as well. "\n" in a text starts a new line.
 *
 * It either shows all the time, or for a while every few minutes. In that case the overlay
 * remembers when it last showed, so a refresh doesn't start it again.
 */
(function (root) {
    if (!root || !root.SporeKit) { return; }
    var K = root.SporeKit;

    var MAX_SLIDES = 100;
    var DEFAULT_SLIDES = [" |  | Thanks for watching!", " |  | New here? Press follow to see when I'm live.", " |  | Drink some water and stretch!"].join("\n");

    var FIELDS = [
        { key: "sld_slides", label: "Slides", type: "textarea", control: "slides", default: DEFAULT_SLIDES,
          tooltip: "One slide per line: seconds | picture | text. Leave out what you don't need." },
        { key: "sld_seconds", label: "Seconds per slide", type: "number", default: 8, min: 1, max: 3600, tooltip: "For slides without a time of their own" },
        { key: "sld_order", label: "Order", type: "select", default: "order", options: [
            { value: "order", label: "As listed" }, { value: "shuffle", label: "Shuffled" }], tooltip: "Shuffled shows every slide once before any comes back" },
        { key: "sld_show", label: "Show it", type: "select", default: "always", redraw: true, options: [
            { value: "always", label: "All the time" }, { value: "every", label: "For a while, every few minutes" }], tooltip: "When the block is on screen" },
        { key: "sld_show_s", label: "Show for (seconds)", type: "number", default: 30, min: 1, max: 3600, when: { sld_show: ["every"] }, tooltip: "How long it stays each time" },
        { key: "sld_every_min", label: "Every (minutes)", type: "number", default: 10, min: 0.5, max: 1440, step: 0.5, when: { sld_show: ["every"] },
          tooltip: "From one time it appears to the next. It goes on with the slide that comes next." },
        { key: "sld_transition", label: "Transition", type: "select", default: "fade", redraw: true, options: [
            { value: "fade", label: "Fade" }, { value: "slide", label: "Slide" }, { value: "none", label: "None" }], tooltip: "How one slide makes way for the next" },
        { key: "sld_transition_ms", label: "Transition length (ms)", type: "number", default: 600, min: 100, max: 5000, step: 100, when: { sld_transition: ["fade", "slide"] },
          tooltip: "1000 is one second" },
        { key: "sld_layout", label: "Picture and text", type: "select", default: "above", options: [
            { value: "above", label: "Picture above the text" }, { value: "left", label: "Picture left of the text" }, { value: "over", label: "Text over the picture" }],
          tooltip: "For slides that have both" },
        { key: "sld_fit", label: "Picture fit", type: "select", default: "contain", options: [
            { value: "contain", label: "Show all of it" }, { value: "cover", label: "Fill the space (crops)" }], tooltip: "How a picture fills its space" },
        { key: "sld_align", label: "Text position", type: "select", default: "center", options: [
            { value: "left", label: "Left" }, { value: "center", label: "Center" }, { value: "right", label: "Right" }], tooltip: "Where the text stands in its space" },
        { key: "sld_gap", label: "Space between picture and text (px)", type: "number", default: 12, min: 0, max: 200, tooltip: "Distance from the picture to the text" },
        { key: "sld_radius", label: "Picture corners (px)", type: "number", default: 0, min: 0, max: 300, tooltip: "Rounding of the pictures" },
        { key: "sld_text_bg", label: "Text background", type: "color", default: "", tooltip: "Fill behind the text. Empty for none." }
    ];

    var CSS = ".spore-kit-slideshow { overflow: hidden; transition: opacity .5s; line-height: 1.25; }" +
        ".spore-kit-slideshow.is-away { opacity: 0; }" +
        ".spore-sld { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: stretch; justify-content: center; gap: var(--sld-gap); box-sizing: border-box; padding: .35em; }" +
        ".is-left .spore-sld { flex-direction: row; align-items: center; }" +
        ".spore-sld-pic { flex: 1 1 0; min-height: 0; min-width: 0; display: flex; align-items: center; justify-content: center; }" +
        ".is-left .spore-sld.has-text .spore-sld-pic { flex: 0 1 40%; height: 100%; }" +
        ".spore-sld-pic img { max-width: 100%; max-height: 100%; width: 100%; height: 100%; object-fit: contain; border-radius: var(--sld-radius); }" +
        ".spore-sld-pic.is-cover img { object-fit: cover; }" +
        ".spore-sld-empty { text-align: center; opacity: .5; }" +
        ".spore-sld-text { flex: none; white-space: pre-line; overflow-wrap: anywhere; text-align: var(--sld-align); font-size: calc(1em * var(--sld-scale, 1)); padding: .15em .4em; border-radius: .35em; }" +
        ".is-left .spore-sld-text { flex: 1 1 0; min-width: 0; }" +
        ".is-over .spore-sld.has-pic .spore-sld-pic { position: absolute; inset: .35em; }" +
        ".is-over .spore-sld.has-pic { justify-content: flex-end; }" +
        ".is-over .spore-sld.has-pic .spore-sld-text { position: relative; text-shadow: 0 1px 4px rgba(0, 0, 0, .8); }" +
        ".spore-sld.is-moving { transition: opacity var(--sld-ms) ease, transform var(--sld-ms) ease; }" +
        ".is-fade .spore-sld.is-in, .is-fade .spore-sld.is-out { opacity: 0; }" +
        ".is-sliding .spore-sld.is-in { transform: translateX(100%); }" +
        ".is-sliding .spore-sld.is-out { transform: translateX(-100%); }";

    function isNumber(text) { return /^\d+(\.\d+)?$/.test(text); }
    function isPicture(text) { return /^(https?:\/\/|\/|data:image\/|assets\/)\S/i.test(text) || /\.(png|jpe?g|gif|webp|svg|avif|apng)(\?\S*)?$/i.test(text); }

    /* The setting's lines -> [{seconds ("" = the block's own), picture, text}]. Forgiving: typed by hand in Source Settings. */
    function parse(value) {
        return String(value == null ? "" : value).split(/\r?\n/).filter(function (line) { return line.trim(); }).slice(0, MAX_SLIDES).map(function (line) {
            var bits = line.split("|"), slide = { seconds: "", picture: "", text: "" };
            if (bits.length === 1) {
                if (isPicture(line.trim())) { slide.picture = line.trim(); } else { slide.text = line.trim(); }
            } else {
                var first = bits[0].trim(), timed = isNumber(first) || !first;
                if (timed) { slide.seconds = first; bits.shift(); }
                var next = bits[0].trim();
                if (bits.length > 1 && (timed || isPicture(next))) { slide.picture = next; bits.shift(); }
                var rest = bits.join("|").trim();
                if (bits.length === 1 && !slide.picture && isPicture(rest)) { slide.picture = rest; } else { slide.text = rest; }
            }
            slide.text = slide.text.replace(/\\n/g, "\n");
            return slide;
        });
    }

    /* [{seconds, picture, text}] -> the setting. A "|" in an address would end it. */
    function stringify(slides) {
        return slides.slice(0, MAX_SLIDES).map(function (s) {
            return [String(s.seconds == null ? "" : s.seconds).trim(), String(s.picture || "").trim().replace(/\|/g, "%7C").replace(/\s/g, "%20"),
                String(s.text || "").replace(/\r?\n/g, "\\n")].join(" | ");
        }).join("\n");
    }

    function filled(slide) { return !!(slide.picture || slide.text.trim()); }

    function build(slide, cfg, broken) {
        var node = K.make("div", "spore-sld");
        if (slide.picture) {
            var pic = K.make("div", "spore-sld-pic is-" + cfg.sld_fit), img = K.make("img");
            node.classList.add("has-pic");
            img.alt = "";
            img.onerror = function () {
                if (pic.parentNode) { pic.parentNode.removeChild(pic); }
                node.classList.remove("has-pic");
                if (broken) { broken(); }
            };
            img.onload = function () { fitPicture(node); };
            img.src = slide.picture;
            pic.appendChild(img);
            node.appendChild(pic);
        }
        if (slide.text.trim()) {
            var text = K.make("div", "spore-sld-text", slide.text);
            node.classList.add("has-text");
            text.style.background = cfg.sld_text_bg;
            node.appendChild(text);
        }
        return node;
    }

    /* A whole picture as large as its space allows. Its box gets the picture's own shape, so rounded
     * corners are the picture's. */
    function fitPicture(node) {
        var pic = node.querySelector(".spore-sld-pic.is-contain"), img = pic && pic.querySelector("img");
        if (!img || !img.naturalWidth || !img.naturalHeight || !pic.clientWidth || !pic.clientHeight) { return; }
        var k = Math.min(pic.clientWidth / img.naturalWidth, pic.clientHeight / img.naturalHeight);
        img.style.width = Math.round(img.naturalWidth * k) + "px";
        img.style.height = Math.round(img.naturalHeight * k) + "px";
    }

    function fit(node) {
        fitText(node);
        fitPicture(node);
    }

    /* Smaller letters until the text fits its slide; a picture above keeps at least a third. */
    function fitText(node) {
        var text = node.querySelector(".spore-sld-text"), high = node.clientHeight;
        if (!text || !high) { return; }
        var room = node.classList.contains("has-pic") && !/is-(left|over)/.test(node.parentNode.className) ? high * 0.66 : high - 8;
        for (var scale = 1; scale >= 0.3; scale -= 0.05) {
            node.style.setProperty("--sld-scale", scale.toFixed(2));
            if (text.offsetHeight <= room && text.scrollWidth <= text.clientWidth + 1) { return; }
        }
    }

    function dress(host, cfg) {
        host.classList.toggle("is-left", cfg.sld_layout === "left");
        host.classList.toggle("is-over", cfg.sld_layout === "over");
        host.classList.toggle("is-fade", cfg.sld_transition === "fade");
        host.classList.toggle("is-sliding", cfg.sld_transition === "slide");
        host.style.setProperty("--sld-gap", cfg.sld_gap + "px");
        host.style.setProperty("--sld-radius", cfg.sld_radius + "px");
        host.style.setProperty("--sld-align", cfg.sld_align);
        host.style.setProperty("--sld-ms", cfg.sld_transition_ms + "ms");
    }

    function Show(host, cfg, save) {
        this.host = host;
        this.cfg = cfg;
        this.save = save;
        this.slides = parse(cfg.sld_slides).filter(filled);
        this.every = cfg.sld_show === "every" && cfg.sld_show_s < cfg.sld_every_min * 60;
        this.at = -1;           /* the slide on screen */
        this.bag = [];          /* shuffled: what still has to come this round */
        this.ahead = -1;        /* the slide after this one, its picture is loading already */
        this.bad = {};          /* slides whose picture didn't load */
        this.node = null;
        this.visible = false;
        dress(host, cfg);
        K.hide(host, true);
        host.classList.add("is-away");
    }

    /* Which slide comes after this one. */
    Show.prototype.pick = function () {
        var n = this.slides.length, self = this;
        if (this.cfg.sld_order !== "shuffle") { return (this.at + 1) % n; }
        if (!this.bag.length) {
            this.bag = this.slides.map(function (s, i) { return i; });
            for (var i = n - 1; i > 0; i--) { var j = Math.floor(Math.random() * (i + 1)), t = this.bag[i]; this.bag[i] = this.bag[j]; this.bag[j] = t; }
            /* Not the same slide twice in a row where two rounds meet. */
            if (n > 1 && this.bag[0] === self.at) { this.bag.push(this.bag.shift()); }
        }
        return this.bag.shift();
    };

    /* Loads the next slide's picture while this one shows. */
    Show.prototype.prepare = function () {
        var self = this;
        this.ahead = this.pick();
        var index = this.ahead, url = this.slides[index].picture;
        this.loading = null;
        if (!url) { return; }
        var img = this.loading = K.make("img");
        img.onload = function () { delete self.bad[index]; };
        img.onerror = function () { self.bad[index] = true; };
        img.src = url;
    };

    /* The prepared slide, past those that have nothing to show. */
    Show.prototype.next = function () {
        for (var i = 0; i < this.slides.length; i++) {
            if (this.ahead < 0) { this.prepare(); }
            var index = this.ahead, slide = this.slides[index];
            this.ahead = -1;
            if (!this.bad[index] || slide.text.trim()) { return index; }
            if (this.cfg.sld_order !== "shuffle") { this.at = index; }
        }
        return -1;
    };

    Show.prototype.put = function (index) {
        var self = this, cfg = this.cfg, slide = this.slides[index], old = this.node;
        clearTimeout(this.timer);
        if (index < 0 || !slide) { this.timer = setTimeout(function () { self.step(); }, cfg.sld_seconds * 1000); return; }
        this.at = index;
        var node = this.node = build(slide, cfg, function () {
            self.bad[index] = true;
            if (!slide.text.trim() && self.node === node && self.slides.length > 1) { clearTimeout(self.timer); self.timer = setTimeout(function () { self.step(); }, 250); }
        });
        this.host.appendChild(node);
        K.refit(this.host, function () { if (self.node) { fit(self.node); } });
        this.sweep(old);
        if (old && old !== node && this.visible && cfg.sld_transition !== "none") {
            node.classList.add("is-in");
            void node.offsetWidth;
            node.classList.add("is-moving");
            old.classList.add("is-moving");
            node.classList.remove("is-in");
            old.classList.add("is-out");
            this.leaving = old;
            this.sweeping = setTimeout(function () { self.sweep(null); node.classList.remove("is-moving"); }, cfg.sld_transition_ms + 60);
        } else { this.sweep(null); }
        if (this.slides.length > 1) {
            if (this.ahead >= 0) { this.bag.unshift(this.ahead); }      /* a rule picked another slide: this one still comes */
            this.prepare();
            this.timer = setTimeout(function () { self.step(); }, Math.max(1, Number(slide.seconds) || cfg.sld_seconds) * 1000);
        }
    };

    /* Only the slide on screen stays, and `keep` while it moves out. */
    Show.prototype.sweep = function (keep) {
        var self = this;
        clearTimeout(this.sweeping);
        Array.prototype.slice.call(this.host.children).forEach(function (n) { if (n !== self.node && n !== keep) { self.host.removeChild(n); } });
    };

    Show.prototype.step = function () { this.put(this.next()); };

    /* On screen, from slide `index` (or the next one), for the time it has. left: ms still to go after a refresh. */
    Show.prototype.appear = function (index, left) {
        var self = this, was = this.visible;
        if (!this.slides.length) { return; }
        clearTimeout(this.ending);
        clearTimeout(this.hiding);
        if (!was && this.node) { this.host.removeChild(this.node); this.node = null; }
        this.put(index === undefined ? this.next() : index);
        this.visible = true;
        K.hide(this.host, false);
        this.host.classList.remove("is-away");
        if (!this.every) { return; }
        var stay = left === undefined ? this.cfg.sld_show_s * 1000 : left;
        var since = Date.now() - (this.cfg.sld_show_s * 1000 - stay);
        this.save({ at: since, next: (this.at + 1) % this.slides.length });
        this.ending = setTimeout(function () { self.leave(since); }, stay);
    };

    /* Off screen until it is time again. */
    Show.prototype.leave = function (since) {
        var self = this;
        this.visible = false;
        clearTimeout(this.timer);
        this.save({ at: since, next: (this.at + 1) % this.slides.length });
        this.host.classList.add("is-away");
        this.hiding = setTimeout(function () { K.hide(self.host, true); }, 520);
        this.wait(since);
    };

    Show.prototype.wait = function (since) {
        var self = this;
        clearTimeout(this.ending);
        this.ending = setTimeout(function () { self.appear(); }, Math.max(0, since + this.cfg.sld_every_min * 60000 - Date.now()));
    };

    /* doc: {at, next} of the last time it showed, or null. */
    Show.prototype.start = function (doc) {
        if (this.started) { return; }
        this.started = true;
        var ago = doc && Number(doc.at) > 0 ? Date.now() - Number(doc.at) : -1;
        if (!this.every || ago < 0 || ago >= this.cfg.sld_every_min * 60000) {
            if (this.every && doc) { this.at = this.before(doc.next); }
            this.appear();
            return;
        }
        this.at = this.before(doc.next);
        var left = this.cfg.sld_show_s * 1000 - ago;
        /* Refreshed while it was on screen: it goes on for what was left of its time. */
        if (left > 500) { this.at = this.before(this.at); this.appear(undefined, left); } else { this.wait(Number(doc.at)); }
    };

    Show.prototype.before = function (index) {
        var n = this.slides.length, i = Math.floor(Number(index)) || 0;
        return n ? ((i - 1) % n + n) % n : -1;
    };

    /* What the editor's list is on now, so the canvas shows that slide (kit_controls.js sets it). */
    K.slides = { parse: parse, stringify: stringify, MAX: MAX_SLIDES, focus: null };

    K.define("slideshow", {
        fields: FIELDS,
        css: CSS,
        editor: {
            size: { w: 480, h: 270 },
            style: { font_size: 32, color: "#ffffff", font_family: "Arial", font_weight: "bold" },
            content: ["sld_slides"],
            settings: [["When it shows", ["sld_show", "sld_show_s", "sld_every_min"]], ["Slides", ["sld_seconds", "sld_order"]]],
            design: [["Slide", ["sld_layout", "sld_fit", "sld_align", "sld_gap", "sld_radius", "sld_text_bg"]], ["Transition", ["sld_transition", "sld_transition_ms"]]],
            note: "The canvas shows the slide you work on. Preview plays them all."
        },
        mount: function (host, cfg, ctx) {
            var show = new Show(host, cfg, ctx.save);
            if (show.every) { ctx.load(function (doc) { show.start(doc); }); } else { show.start(null); }
            return {
                show: show,
                action: function (target, item, raw, opt) {
                    show.started = true;
                    if (target === "slide_next") { show.appear(); }
                    if (target === "slide_show") {
                        /* Counted as in the editor's list, where an empty slide has a number too. */
                        var all = parse(cfg.sld_slides), wanted = all[Math.round(Number(opt && opt.slide) || 1) - 1];
                        if (!wanted || !filled(wanted)) { return; }
                        show.appear(all.slice(0, all.indexOf(wanted)).filter(filled).length);
                    }
                }
            };
        },
        sample: function (host, cfg) {
            var slides = parse(cfg.sld_slides), focus = K.slides.focus;
            var slide = (focus && focus.value === stringify(slides) && slides[focus.index]) || slides.filter(filled)[0];
            dress(host, cfg);
            if (!slide || !filled(slide)) { host.appendChild(K.make("div", "spore-sld spore-sld-empty", slide ? "Empty slide" : "No slides yet")); return; }
            var node = build(slide, cfg);
            host.appendChild(node);
            K.refit(host, function () { fit(node); });
        }
    });
})(typeof window !== "undefined" ? window : null);
