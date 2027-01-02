/*
 * Spore Studio home screen ("All templates"): starters that open the New template dialog
 * with a size filled in (and add a few blocks once the template exists), the user's
 * templates as cards (mini preview, kind, size, ⋯ menu: Open / Duplicate / Delete) with a
 * filter box, and a way into Scenes.
 *
 * studio_shell.js owns #ss-home (showHome / hideHome) and calls SporeStudioHome.render(node)
 * whenever it shows or the editor changes; editor.js does the real work through
 * window.SporeStudioEditor (openTemplate, confirmLeave, openCreateDialog, addBlocks,
 * deleteTemplateByName, templates, model, dirty).
 *
 * Order: A to Z (Spore templates, then legacy ones) or last edited first; the choice is kept and
 * counts for the scenes too.
 */
(function () {
    "use strict";

    /* The rules the Alert starter's blocks come with, as rule recipes ({ label, feed }). */
    var ALERT_KINDS = ["follow", "sub", "resub", "giftsub", "raid"];

    function onAlert(label, kinds, actions, words) {
        return { label: label, feed: {
            source: { kind: "event", events: ["instant_alert", "next_alert"] },
            filters: { alert_types: kinds },
            value: { text: words || "" },
            actions: actions
        } };
    }

    function wordsFor(label, kind, words) {
        return onAlert(label, [kind], [{ target: "set_text" }, showFor5()], words);
    }

    function showFor5() { return { target: "show_for", options: { seconds: 5 } }; }

    /* Starters. blocks: what is added once the template exists (design pixels), with its rules. */
    var PRESETS = [
        {
            key: "alert", name: "Alert", desc: "Pops up on follows, subs and raids.",
            w: 800, h: 200, alert: "queue", suggest: "my_alert", title: "New alert",
            blocks: [
                { type: "image", x: 24, y: 24, w: 152, h: 152, category: "Alert",
                    rules: [onAlert("Show the picture", ALERT_KINDS, [showFor5()])] },
                { type: "text", x: 200, y: 40, w: 576, h: 64, category: "Alert",
                    props: { text: "Viewer name", font_size: 44, vertical_align: "center" },
                    rules: [onAlert("Show the name", ALERT_KINDS, [{ target: "set_text" }, showFor5()], "{username}")] },
                { type: "text", x: 200, y: 108, w: 576, h: 44, category: "Alert",
                    props: { text: "just followed!", font_size: 26, color: "#c4b5fd", vertical_align: "center" },
                    rules: [
                        wordsFor("Words for a follow", "follow", "just followed!"),
                        wordsFor("Words for a new sub", "sub", "just subscribed!"),
                        wordsFor("Words for a resub", "resub", "subscribed for {cumulative_months|plural:month,months}!"),
                        wordsFor("Words for gift subs", "giftsub", "gifted {gift_qty|plural:sub,subs}!"),
                        wordsFor("Words for a raid", "raid", "is raiding with {raider_count|plural:viewer,viewers}!")
                    ] },
                { type: "audio", x: 656, y: 156, w: 120, h: 32, category: "Alert",
                    rules: [onAlert("Play the sound", ALERT_KINDS, [{ target: "play_media" }])] }
            ]
        },
        {
            key: "lowerthird", name: "Lower third", desc: "A name or banner along the bottom.",
            w: 1280, h: 200, alert: "instant", suggest: "lower_third", title: "New lower third",
            blocks: [
                { type: "shape", x: 24, y: 40, w: 760, h: 128, category: "Banner",
                    props: { background_color: "#7c3aed", border_radius: 14 } },
                { type: "text", x: 56, y: 58, w: 700, h: 52, category: "Banner",
                    props: { text: "Your name", font_size: 42, vertical_align: "center" } },
                { type: "text", x: 56, y: 112, w: 700, h: 40, category: "Banner",
                    props: { text: "Tagline or social handle", font_size: 24, color: "#ede9fe", vertical_align: "center" } }
            ]
        },
        {
            key: "widget", name: "Widget", desc: "A small panel, like a chat poll or queue.",
            w: 440, h: 620, alert: "instant", suggest: "my_widget", title: "New widget",
            blocks: [
                { type: "shape", x: 0, y: 0, w: 440, h: 620, category: "Panel",
                    props: { background_color: "#151826", border_radius: 18 } },
                { type: "text", x: 28, y: 28, w: 384, h: 52, category: "Panel",
                    props: { text: "Widget title", font_size: 34, vertical_align: "center" } }
            ]
        },
        {
            key: "scene", name: "Full scene", desc: "A whole 1920×1080 screen, like Starting soon.",
            w: 1920, h: 1080, alert: "instant", suggest: "my_scene", title: "New full scene",
            blocks: [
                { type: "gradient", x: 0, y: 0, w: 1920, h: 1080, category: "Background" },
                { type: "text", x: 360, y: 450, w: 1200, h: 180, category: "Title",
                    props: { text: "Starting soon", font_size: 120, text_align: "center", vertical_align: "center" } }
            ]
        },
        {
            key: "vertical", name: "Vertical", desc: "1080×1920, for TikTok, Shorts and Reels.",
            w: 1080, h: 1920, alert: "instant", suggest: "my_vertical", title: "New vertical overlay",
            blocks: [
                { type: "gradient", x: 0, y: 0, w: 1080, h: 1920, category: "Background" },
                /* Above the buttons and the caption of the apps. */
                { type: "text", x: 90, y: 560, w: 900, h: 220, category: "Title",
                    props: { text: "Starting soon", font_size: 120, text_align: "center", vertical_align: "center" } }
            ]
        },
        {
            key: "blank", name: "Blank", desc: "Start from nothing.",
            w: 800, h: 200, alert: "queue", suggest: "", title: "New template", blocks: []
        }
    ];

    /* Canvas sizes with a name (the same list as the New template dialog). */
    var SIZE_NAMES = [
        { w: 800, h: 200, name: "Alert" },
        { w: 1280, h: 200, name: "Lower third" },
        { w: 440, h: 620, name: "Widget" },
        { w: 1280, h: 720, name: "720p" },
        { w: 1920, h: 1080, name: "1080p" },
        { w: 1080, h: 1920, name: "Vertical" }
    ];
    var FETCH_AT_ONCE = 4;
    var TEXT_TYPES = { text: true, marquee: true, counter: true, data_display: true };

    var state = {
        root: null,
        query: "",
        info: {},          /* name -> { gen, w, h, legacy, count, elements } or { gen, error } */
        gen: 0,            /* bumps on every show: cards re-read their template once per visit */
        queue: [],
        running: 0,
        sig: "",
        shownWith: null,   /* the template open when home appeared (null while hidden) */
        scenesFromEmpty: false, /* Scenes was entered with nothing open: home returns with Templates */
        pendingFocus: -1,
        tourHidHome: false
    };

    function $(sel, root) { return (root || document).querySelector(sel); }
    function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
    function editor() { return window.SporeStudioEditor || null; }
    function shell() { return window.SporeStudioShell || null; }
    function ui() { return window.SporeUI || null; }
    function icon(name) { var U = ui(); return U && U.icon ? U.icon(name) : ""; }
    function typeIcon(type) { var U = ui(); return U && U.typeIcon ? U.typeIcon(type) : icon("box"); }
    function model() { var E = editor(); return E && E.model ? E.model() : null; }
    function currentName() { var m = model(); return m ? String(m.template_name || "") : ""; }
    function isDirty() { var E = editor(); return !!(E && E.dirty && E.dirty()); }
    function inScenes() {
        var r = document.getElementById("ss-root");
        return !!(r && r.classList.contains("ss-root--containers"));
    }

    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) { node.className = cls; }
        if (text != null) { node.textContent = text; }
        return node;
    }

    function button(cls, html, label) {
        var b = el("button", cls);
        b.type = "button";
        if (html) { b.innerHTML = html; }
        if (label) { b.setAttribute("aria-label", label); }
        return b;
    }

    function tip(node, text) {
        if (!node) { return; }
        /* Already bound: the tooltip reads the attribute when it shows. */
        if (node.getAttribute("data-ss-tip")) { node.setAttribute("data-ss-tip", text); return; }
        if (window.SporeStudioTips && window.SporeStudioTips.bind) { window.SporeStudioTips.bind(node, text); }
        else { node.title = text; }
    }

    function templateLists() {
        var E = editor();
        if (E && E.templates) {
            var t = E.templates();
            return { spore: (t.spore || []).slice(), legacy: (t.legacy || []).slice(), edited: t.edited || {} };
        }
        /* Older editor: read the switcher's options. */
        var out = { spore: [], legacy: [] };
        var sel = document.getElementById("ss-template-select");
        $$("option", sel || document.createElement("select")).forEach(function (opt) {
            var legacy = opt.parentNode && opt.parentNode.tagName === "OPTGROUP";
            (legacy ? out.legacy : out.spore).push(opt.value);
        });
        return out;
    }

    function byName(a, b) { return a.toLowerCase().localeCompare(b.toLowerCase()); }

    var SORT_KEY = "mycelian-spore-home-sort";

    /* "name" (A to Z) or "edited" (last edited first). */
    function sortBy() {
        var E = editor();
        return E && E.pref && E.pref(SORT_KEY) === "edited" ? "edited" : "name";
    }

    function sortChoice() {
        var select = el("select", "ss-hm__sort ss-hm__sortpick");
        select.setAttribute("aria-label", "Order of your templates and scenes");
        [["name", "A to Z"], ["edited", "Last edited"]].forEach(function (o) {
            var option = el("option", "", o[1]);
            option.value = o[0];
            select.appendChild(option);
        });
        select.value = sortBy();
        select.addEventListener("change", function () {
            var E = editor();
            if (E && E.pref) { E.pref(SORT_KEY, select.value); }
            renderGrid(true);
        });
        return select;
    }

    /* Every template: A to Z (Spore ones first) or last edited first. */
    function allTemplates() {
        var t = templateLists();
        if (sortBy() === "edited") {
            var when = t.edited || {};
            return t.spore.map(function (n) { return { name: n, legacy: false }; })
                .concat(t.legacy.map(function (n) { return { name: n, legacy: true }; }))
                .sort(function (a, b) { return (Number(when[b.name]) || 0) - (Number(when[a.name]) || 0) || byName(a.name, b.name); });
        }
        return t.spore.slice().sort(byName).map(function (n) { return { name: n, legacy: false }; })
            .concat(t.legacy.slice().sort(byName).map(function (n) { return { name: n, legacy: true }; }));
    }

    function sizeName(w, h) {
        for (var i = 0; i < SIZE_NAMES.length; i++) {
            if (SIZE_NAMES[i].w === Number(w) && SIZE_NAMES[i].h === Number(h)) { return SIZE_NAMES[i].name; }
        }
        return "";
    }

    /* A free name based on `base`: base, base2, base3… */
    function freeName(base) {
        if (!base) { return ""; }
        var t = templateLists();
        var taken = {};
        t.spore.concat(t.legacy).forEach(function (n) { taken[String(n).toLowerCase()] = true; });
        var candidate = base;
        for (var i = 2; taken[candidate.toLowerCase()] && i < 1000; i++) { candidate = base + i; }
        return candidate;
    }

    /* ------------------------------------------------------------ template details */

    function infoFromModel(m) {
        var d = (m && m.design) || {};
        return {
            gen: state.gen,
            w: Number(d.width) || 0,
            h: Number(d.height) || 0,
            legacy: !!(m && m.legacy),
            alert: m && m.alert_system ? String(m.alert_system) : "",
            count: Array.isArray(m && m.elements) ? m.elements.length : 0,
            elements: Array.isArray(m && m.elements) ? m.elements : []
        };
    }

    /* The open template's card shows the editor's copy (unsaved size changes included). */
    function infoFor(name) {
        if (name && name === currentName()) { return infoFromModel(model()); }
        return state.info[name] || null;
    }

    function wantInfo(name) {
        if (!name || name === currentName()) { return; }
        var have = state.info[name];
        if (have && (have.gen === state.gen || have.loading)) { return; }
        if (have) { have.loading = true; } else { state.info[name] = { gen: -1, loading: true }; }
        state.queue.push(name);
        pump();
    }

    function pump() {
        while (state.running < FETCH_AT_ONCE && state.queue.length) {
            fetchInfo(state.queue.shift());
        }
    }

    function fetchInfo(name) {
        state.running += 1;
        var gen = state.gen;
        var done = function (info) {
            state.running -= 1;
            info.gen = gen;
            state.info[name] = info;
            updateCard(name);
            pump();
        };
        var request;
        try {
            request = window.fetch("/api/spore-studio/model/" + encodeURIComponent(name), { cache: "no-store" });
        } catch (err) {
            request = Promise.reject(err);
        }
        Promise.resolve(request)
            .then(function (res) {
                if (!res || !res.ok) { throw new Error("HTTP " + (res && res.status)); }
                return res.json();
            })
            .then(function (m) {
                if (!m || typeof m !== "object" || m.error || !Array.isArray(m.elements)) { throw new Error("bad model"); }
                done(infoFromModel(m));
            })
            .catch(function () {
                var prev = state.info[name] || {};
                /* Keep what an earlier visit read; say so only when there is nothing. */
                done(prev.w ? { w: prev.w, h: prev.h, legacy: prev.legacy, alert: prev.alert, count: prev.count, elements: prev.elements || [] }
                    : { error: true });
            });
    }

    /* ------------------------------------------------------------ mini preview */

    function safeColor(value) {
        var v = String(value == null ? "" : value).trim();
        return /^[#a-zA-Z0-9(),.%\s-]{1,60}$/.test(v) ? v : "";
    }

    function gradientCss(p) {
        var stops = Array.isArray(p.color_stops) ? p.color_stops : [];
        var parts = stops.map(function (s) {
            var c = safeColor(s && s.color);
            var at = Number(s && s.stop);
            return c ? c + (isFinite(at) ? " " + at + "%" : "") : "";
        }).filter(Boolean);
        if (parts.length < 2) { return ""; }
        var angle = Number(p.angle);
        if (p.gradient_kind === "radial") { return "radial-gradient(circle, " + parts.join(", ") + ")"; }
        return "linear-gradient(" + (isFinite(angle) ? angle : 90) + "deg, " + parts.join(", ") + ")";
    }

    /* Counters show their format ("{value}/{max}"): draw the numbers the canvas shows instead. */
    function miniText(raw, counter) {
        var c = counter || {};
        var goals = Array.isArray(c.goals) ? c.goals : [];
        var max = c.max != null && c.max !== "" ? c.max : (goals.length ? goals[0] : "");
        var num = function (v) { return v == null ? "" : String(v); };
        return raw
            .replace(/\{value\}/g, c.initial_value != null ? String(c.initial_value) : "0")
            .replace(/\{min\}/g, num(c.min))
            .replace(/\{max\}/g, num(max))
            .replace(/\{goal\}/g, num(goals.length ? goals[0] : max))
            /* Other placeholders ({progress}, {user}…) have no value until it runs. */
            .replace(/\{[a-z_]+\}/gi, "");
    }

    /* Whether paintElement draws something you can see (an unfilled box draws nothing). */
    function paintsSomething(e) {
        var p = e.props || {};
        if (e.type !== "container") { return true; }
        var fill = safeColor(p.background_color).toLowerCase().replace(/\s+/g, "");
        /* "transparent", rgba(…, 0) and #rrggbb00 fill nothing either. */
        return !!fill && fill !== "transparent" && !/,0(\.0*)?\)$/.test(fill) && !/^#[0-9a-f]{6}00$/.test(fill);
    }

    function paintElement(e) {
        var p = e.props || {};
        var node = el("div", "ss-hm-mini__el");
        var pos = e.position || {};
        var size = e.size || {};
        node.style.left = (Number(pos.x) || 0) + "px";
        node.style.top = (Number(pos.y) || 0) + "px";
        node.style.width = Math.max(1, Number(size.w) || 100) + "px";
        node.style.height = Math.max(1, Number(size.h) || 30) + "px";
        var radius = Number(p.border_radius);
        if (isFinite(radius) && radius > 0) { node.style.borderRadius = radius + "px"; }
        var opacity = Number(p.opacity);
        if (isFinite(opacity) && opacity >= 0 && opacity < 1) { node.style.opacity = String(opacity); }
        if (TEXT_TYPES[e.type]) {
            node.classList.add("is-text");
            var raw = String(p.text != null && p.text !== "" ? p.text : (e.type === "counter" ? "0" : "Text"));
            var span = el("span", "", miniText(raw, e.counter));
            node.appendChild(span);
            var fs = Number(p.font_size);
            node.style.fontSize = (isFinite(fs) && fs > 0 ? Math.min(fs, 400) : 32) + "px";
            var color = safeColor(p.color);
            if (color) { node.style.color = color; }
            if (p.font_family && /^[\w .,'"-]{1,80}$/.test(String(p.font_family))) {
                node.style.fontFamily = String(p.font_family).replace(/\.(ttf|otf|woff2?)$/i, "") + ", sans-serif";
            }
            var align = { left: "flex-start", center: "center", right: "flex-end" }[p.text_align];
            if (align) { node.style.justifyContent = align; }
            var valign = { top: "flex-start", center: "center", middle: "center", bottom: "flex-end" }[p.vertical_align];
            if (valign) { node.style.alignItems = valign; }
            var bg = safeColor(p.background_color);
            if (bg) { node.style.background = bg; }
        } else if (e.type === "shape" || e.type === "container") {
            node.classList.add(e.type === "shape" ? "is-shape" : "is-box");
            var fill = safeColor(p.background_color);
            if (fill) { node.style.background = fill; }
            if (p.shape_kind === "circle" || p.shape_kind === "ellipse") { node.style.borderRadius = "50%"; }
        } else if (e.type === "gradient") {
            node.classList.add("is-shape");
            var g = gradientCss(p);
            if (g) { node.style.background = g; }
        } else if (e.type === "progress_bar") {
            node.classList.add("is-bar");
            var track = safeColor(p.track_color);
            if (track) { node.style.background = track; }
            var bar = el("span", "ss-hm-mini__fill");
            var fillColor = safeColor(p.fill_color);
            if (fillColor) { bar.style.background = fillColor; }
            node.appendChild(bar);
        } else if (e.type === "divider") {
            node.classList.add("is-shape");
            var line = safeColor(p.color);
            if (line) { node.style.background = line; }
        } else {
            node.classList.add("is-block");
            var ic = el("span", "ss-hm-mini__icon");
            ic.innerHTML = typeIcon(e.type);
            var side = Math.max(12, Math.min(Number(size.w) || 100, Number(size.h) || 30) * 0.5);
            ic.style.width = side + "px";
            ic.style.height = side + "px";
            node.appendChild(ic);
        }
        return node;
    }

    /* A scaled-down drawing of the canvas: plain boxes, text and colours (no scripts, no frames). */
    function buildMini(info) {
        var w = info.w || 0;
        var h = info.h || 0;
        var elements = (info.elements || []).filter(function (e) {
            return e && e.position && e.size && typeof e.position === "object";
        });
        if (!w || !h || !elements.length) { return null; }
        /* Nothing visible (only empty boxes): the card shows its placeholder icon instead. */
        if (!elements.some(paintsSomething)) { return null; }
        var mini = el("div", "ss-hm-mini");
        mini.style.width = w + "px";
        mini.style.height = h + "px";
        mini.setAttribute("data-w", String(w));
        mini.setAttribute("data-h", String(h));
        var byId = {};
        elements.forEach(function (e) { if (e.id) { byId[e.id] = e; } });
        var nodes = {};
        var drawn = 0;
        elements.forEach(function (e) {
            if (drawn >= 150) { return; }
            nodes[e.id] = paintElement(e);
            drawn += 1;
        });
        elements.forEach(function (e) {
            var node = nodes[e.id];
            if (!node) { return; }
            var parent = e.parent_id && byId[e.parent_id] && byId[e.parent_id].type === "container" ? nodes[e.parent_id] : null;
            (parent && parent !== node ? parent : mini).appendChild(node);
        });
        return mini;
    }

    /* Fit each mini drawing into its card (needs layout, so after the home screen shows). */
    function fitMinis() {
        if (!state.root) { return; }
        $$(".ss-hm-card__thumb", state.root).forEach(fitMini);
    }

    function fitMini(thumb) {
        var mini = thumb.querySelector(".ss-hm-mini");
        if (!mini) { return; }
        var tw = thumb.clientWidth;
        var th = thumb.clientHeight;
        var w = Number(mini.getAttribute("data-w")) || 1;
        var h = Number(mini.getAttribute("data-h")) || 1;
        if (!tw || !th) { return; }
        var k = Math.min((tw - 20) / w, (th - 20) / h);
        if (!(k > 0)) { return; }
        mini.style.transform = "scale(" + k + ")";
        mini.style.left = Math.round((tw - w * k) / 2) + "px";
        mini.style.top = Math.round((th - h * k) / 2) + "px";
        mini.classList.add("is-fitted");
    }

    /* ------------------------------------------------------------ building */

    function build(node) {
        node.innerHTML = "";
        var wrap = el("div", "ss-hm");
        state.root = wrap;

        var head = el("div", "ss-hm__head");
        var titles = el("div", "ss-hm__titles");
        titles.appendChild(el("h1", "ss-hm__title", "All templates"));
        titles.appendChild(el("p", "ss-hm__sub", "Start something new, or open one of your templates."));
        head.appendChild(titles);
        head.appendChild(el("span", "ss-hm__spacer"));
        var back = button("ss-btn ss-hm__back", icon("chevron_left") + '<span class="ss-hm__backtext"></span>');
        back.setAttribute("data-hm", "back");
        back.addEventListener("click", goBack);
        head.appendChild(back);
        wrap.appendChild(head);

        /* "How do I…?": guides that build an overlay with you (guide_engine.js). */
        if (window.SporeGuideRunner) {
            var askSec = el("section", "ss-hm__section");
            askSec.setAttribute("aria-labelledby", "ss-hm-ask-title");
            var askTitle = el("h2", "ss-hm__h2", "How do I…?");
            askTitle.id = "ss-hm-ask-title";
            askSec.appendChild(askTitle);
            var askHost = el("div", "ss-hm-ask");
            askSec.appendChild(askHost);
            wrap.appendChild(askSec);
            window.SporeGuideRunner.renderHome(askHost);
        }

        var newSec = el("section", "ss-hm__section");
        newSec.setAttribute("aria-labelledby", "ss-hm-new-title");
        var h2 = el("h2", "ss-hm__h2", "Start something new");
        h2.id = "ss-hm-new-title";
        newSec.appendChild(h2);
        var presets = el("div", "ss-hm__presets");
        PRESETS.forEach(function (p) { presets.appendChild(presetCard(p)); });
        newSec.appendChild(presets);
        var scenes = button("ss-hm-scenes",
            '<span class="ss-hm-scenes__icon">' + icon("scenes") + "</span>" +
            '<span class="ss-hm-scenes__text"><b>Scenes: combine overlays</b>' +
            "<small>Put several templates on one page, then add that one page to OBS.</small></span>" +
            '<span class="ss-hm-scenes__chev">' + icon("chevron") + "</span>");
        scenes.setAttribute("data-hm", "scenes");
        scenes.addEventListener("click", goScenes);
        newSec.appendChild(scenes);
        /* The window with packs belongs to the app: a browser tab has no way to show it. */
        if (editor() && editor().inApp && editor().inApp()) {
            var packs = button("ss-hm-scenes",
                '<span class="ss-hm-scenes__icon">' + icon("layers") + "</span>" +
                '<span class="ss-hm-scenes__text"><b>Template packs: ready-made overlays</b>' +
                "<small>Install themes, layouts and scenes other people made, or share yours.</small></span>" +
                '<span class="ss-hm-scenes__chev">' + icon("chevron") + "</span>");
            packs.setAttribute("data-hm", "packs");
            packs.addEventListener("click", function () { editor().openPacks(); });
            newSec.appendChild(packs);
        }
        wrap.appendChild(newSec);

        var listSec = el("section", "ss-hm__section");
        listSec.setAttribute("aria-labelledby", "ss-hm-list-title");
        var bar = el("div", "ss-hm__bar");
        var h2b = el("h2", "ss-hm__h2");
        h2b.id = "ss-hm-list-title";
        h2b.appendChild(document.createTextNode("Your templates "));
        h2b.appendChild(el("span", "ss-hm__count", "0"));
        bar.appendChild(h2b);
        bar.appendChild(sortChoice());
        bar.appendChild(el("span", "ss-hm__spacer"));
        /* Picking the file is the app's job, like the packs window. */
        if (editor() && editor().inApp && editor().inApp() && editor().importTemplate) {
            var bring = button("ss-btn ss-btn--sm", icon("upload") + "<span>Import</span>");
            bring.setAttribute("data-hm", "import");
            tip(bring, "Add a template or pack from a file (.mycelian or .zip)");
            bring.addEventListener("click", function () { editor().importTemplate(); });
            bar.appendChild(bring);
        }
        var search = el("label", "ss-hm__search");
        search.innerHTML = icon("search");
        var input = el("input");
        input.type = "search";
        input.placeholder = "Filter templates and scenes";
        input.setAttribute("aria-label", "Filter your templates and scenes by name");
        input.setAttribute("data-hm", "filter");
        input.autocomplete = "off";
        input.spellcheck = false;
        input.value = state.query;
        input.addEventListener("input", function () {
            state.query = input.value;
            renderGrid(true);
        });
        input.addEventListener("keydown", function (ev) {
            /* Esc clears the filter first; a second Esc leaves the home screen. */
            if (ev.key === "Escape" && input.value) {
                ev.preventDefault();
                ev.stopPropagation();
                input.value = "";
                state.query = "";
                renderGrid(true);
            } else if (ev.key === "ArrowDown") {
                var first = $(".ss-hm-card__open", state.root);
                if (first) { ev.preventDefault(); first.focus(); }
            }
        });
        search.appendChild(input);
        bar.appendChild(search);
        listSec.appendChild(bar);
        var grid = el("div", "ss-hm__grid");
        grid.setAttribute("role", "list");
        grid.addEventListener("keydown", onGridKey);
        listSec.appendChild(grid);
        var empty = el("div", "ss-hm__empty");
        empty.hidden = true;
        listSec.appendChild(empty);
        wrap.appendChild(listSec);
        if (window.SporeHomeScenes) { wrap.appendChild(window.SporeHomeScenes.section(onGridKey)); }
        if (window.SporeHomeBin) { wrap.appendChild(window.SporeHomeBin.section()); }

        node.appendChild(wrap);
        state.sig = "";
    }

    function presetCard(p) {
        var b = button("ss-hm-preset");
        b.setAttribute("data-preset", p.key);
        var art = el("span", "ss-hm-preset__art");
        var shape = el("span", "ss-hm-preset__shape" + (p.key === "blank" ? " is-blank" : ""));
        /* The outline has the starter's proportions, fitted into a 76×44 box. */
        var k = Math.min(76 / p.w, 44 / p.h);
        shape.style.width = Math.max(10, Math.round(p.w * k)) + "px";
        shape.style.height = Math.max(8, Math.round(p.h * k)) + "px";
        art.appendChild(shape);
        b.appendChild(art);
        b.appendChild(el("b", "ss-hm-preset__name", p.name));
        b.appendChild(el("small", "ss-hm-preset__desc", p.desc));
        b.appendChild(el("span", "ss-hm-preset__size", p.w + " × " + p.h));
        b.setAttribute("aria-label", "New " + p.name.toLowerCase() + ", " + p.w + " by " + p.h + ". " + p.desc);
        b.addEventListener("click", function () { startPreset(p); });
        return b;
    }

    /* The kind word the topbar switcher and the summary card use too (studio_shell.js). */
    function kindOf(entry, info) {
        var S = shell();
        if (S && S.templateKind) { return S.templateKind({ legacy: entry.legacy, alert_system: info ? info.alert : "" }); }
        return entry.legacy ? "Legacy" : "Template";
    }

    function cardSub(entry, info) {
        if (!info || info.loading && !info.w) { return entry.legacy ? "Legacy" : "Template"; }
        if (info.error) { return kindOf(entry, info) + " · couldn't read its size"; }
        var parts = [kindOf(entry, info)];
        if (info.w && info.h) { parts.push(info.w + "×" + info.h); }
        var n = info.count || 0;
        /* A legacy template's "blocks" are its settings: the count says little and cut the line short. */
        if (!entry.legacy) { parts.push(n + " " + (n === 1 ? "block" : "blocks")); }
        return parts.join(" · ");
    }

    function fillThumb(thumb, info, entry) {
        thumb.innerHTML = "";
        var mini = null;
        if (info && !info.error) {
            try { mini = buildMini(info); } catch (err) { mini = null; }
        }
        if (mini) {
            thumb.appendChild(mini);
            fitMini(thumb);
        } else {
            var ph = el("span", "ss-hm-card__ph" + (info && info.loading && !info.w ? " is-loading" : ""));
            ph.innerHTML = icon(entry.legacy ? "code" : "file");
            thumb.appendChild(ph);
        }
    }

    function buildCard(entry, current, dirty) {
        var card = el("div", "ss-hm-card" + (entry.name === current ? " is-current" : "") + (entry.legacy ? " is-legacy" : ""));
        card.setAttribute("role", "listitem");
        card.setAttribute("data-name", entry.name);
        var open = button("ss-hm-card__open");
        var thumb = el("span", "ss-hm-card__thumb");
        thumb.setAttribute("aria-hidden", "true");
        open.appendChild(thumb);
        var meta = el("span", "ss-hm-card__meta");
        meta.appendChild(el("b", "ss-hm-card__name", entry.name));
        meta.appendChild(el("small", "ss-hm-card__sub"));
        open.appendChild(meta);
        open.addEventListener("click", function () { openTemplate(entry.name); });
        card.appendChild(open);
        if (entry.name === current) {
            card.appendChild(el("span", "ss-hm-card__badge", dirty ? "Open · unsaved" : "Open now"));
        }
        var more = button("ss-hm-card__more", icon("dots"), "More actions for " + entry.name);
        more.setAttribute("aria-haspopup", "menu");
        more.setAttribute("aria-expanded", "false");
        tip(more, "Open, duplicate, rename or delete");
        more.addEventListener("click", function () { cardMenu(more, entry); });
        card.appendChild(more);
        updateCardNode(card, entry);
        return card;
    }

    function updateCardNode(card, entry) {
        var info = infoFor(entry.name);
        var sub = card.querySelector(".ss-hm-card__sub");
        var text = cardSub(entry, info);
        if (sub) { sub.textContent = text; }
        var label = "Open " + entry.name + " (" + text + ")";
        if (card.classList.contains("is-current")) { label += ", open now"; }
        card.querySelector(".ss-hm-card__open").setAttribute("aria-label", label);
        fillThumb(card.querySelector(".ss-hm-card__thumb"), info, entry);
    }

    function updateCard(name) {
        if (!state.root) { return; }
        $$(".ss-hm-card", state.root).forEach(function (card) {
            if (card.getAttribute("data-name") !== name) { return; }
            updateCardNode(card, { name: name, legacy: card.classList.contains("is-legacy") });
        });
    }

    function matches(entry, q) {
        if (!q) { return true; }
        var info = infoFor(entry.name);
        var hay = (entry.name + " " + (entry.legacy ? "legacy" : "spore") + " " + (info && !info.error ? kindOf(entry, info) : "") + " " +
            (info && info.w ? sizeName(info.w, info.h) + " " + info.w + "x" + info.h : "")).toLowerCase();
        return q.toLowerCase().split(/\s+/).filter(Boolean).every(function (word) { return hay.indexOf(word) >= 0; });
    }

    /* Rebuild the cards when the list, the open template or the filter changed. */
    function renderGrid(force) {
        if (!state.root) { return; }
        var grid = $(".ss-hm__grid", state.root);
        var empty = $(".ss-hm__empty", state.root);
        var list = allTemplates();
        var current = currentName();
        var dirty = isDirty();
        var sig = JSON.stringify([list, current, dirty, state.query]);
        var countNode = $(".ss-hm__count", state.root);
        if (countNode) { countNode.textContent = String(list.length); }
        if (!force && sig === state.sig) { return; }
        state.sig = sig;
        if (window.SporeHomeScenes) { window.SporeHomeScenes.filter(state.query, sortBy()); }
        /* A card that had focus (its ⋯ menu, a deleted card) hands it to the card in its place. */
        var active = document.activeElement;
        var focusIndex = -1;
        var focusMore = false;
        if (active && grid.contains(active)) {
            var cards = $$(".ss-hm-card", grid);
            var owner = active.closest(".ss-hm-card");
            focusIndex = cards.indexOf(owner);
            focusMore = active.classList.contains("ss-hm-card__more");
        }
        var lostFocus = !active || active === document.body;
        grid.innerHTML = "";
        var shown = list.filter(function (entry) { return matches(entry, state.query); });
        shown.forEach(function (entry) { grid.appendChild(buildCard(entry, current, dirty)); });
        if (!list.length) {
            empty.hidden = false;
            empty.innerHTML = "";
            empty.appendChild(el("b", "", "No templates yet"));
            empty.appendChild(el("span", "", "Pick a starter above to make your first one."));
        } else if (!shown.length) {
            empty.hidden = false;
            empty.innerHTML = "";
            empty.appendChild(el("b", "", "No templates match “" + state.query + "”"));
            var clear = button("ss-btn ss-btn--ghost", "<span>Clear the filter</span>");
            clear.addEventListener("click", function () {
                state.query = "";
                var input = $("[data-hm='filter']", state.root);
                if (input) { input.value = ""; input.focus(); }
                renderGrid(true);
            });
            empty.appendChild(clear);
        } else {
            empty.hidden = true;
        }
        var pending = typeof state.pendingFocus === "number" ? state.pendingFocus : -1;
        if (focusIndex < 0 && pending >= 0 && (lostFocus || !state.root.contains(active))) { focusIndex = pending; }
        if (focusIndex >= 0) {
            var after = $$(".ss-hm-card", grid);
            var at = Math.min(focusIndex, after.length - 1);
            var target = at >= 0 ? after[at].querySelector(focusMore ? ".ss-hm-card__more" : ".ss-hm-card__open") : null;
            if (!target) { target = $("[data-hm='filter']", state.root); }
            if (target) { try { target.focus({ preventScroll: true }); } catch (err) { target.focus(); } }
        }
        state.pendingFocus = -1;
        if (shell() && shell().homeVisible && shell().homeVisible()) { requestInfos(); }
    }

    /* Read the size and blocks of every card on show (once per visit, a few at a time). */
    function requestInfos() {
        if (!state.root) { return; }
        $$(".ss-hm-card", state.root).forEach(function (card) { wantInfo(card.getAttribute("data-name")); });
    }

    function renderHead() {
        if (!state.root) { return; }
        var back = $("[data-hm='back']", state.root);
        var name = currentName();
        /* Over Scenes, Back returns to the scene (whatever template is open behind it). */
        var scenes = inScenes();
        back.hidden = !name && !scenes;
        var text = $(".ss-hm__backtext", back);
        if (text) { text.textContent = scenes ? "Back to the scene" : (name ? "Back to “" + name + "”" : ""); }
        back.setAttribute("aria-label", scenes ? "Back to the scene" : (name ? "Back to the editor (" + name + ")" : "Back to the editor"));
        /* The focus target studio_shell.js picks when the home screen opens. */
        $$("[data-home-focus]", state.root).forEach(function (n) { n.removeAttribute("data-home-focus"); });
        var first = name ? $(".ss-hm-card.is-current .ss-hm-card__open", state.root) : $(".ss-hm-preset", state.root);
        (first || back).setAttribute("data-home-focus", "");
    }

    /* ------------------------------------------------------------ public render (studio_shell.js) */

    function render(node) {
        if (!node) { return; }
        if (!state.root || state.root.parentNode !== node) { build(node); }
        var home = shell();
        var visible = !!(home && home.homeVisible && home.homeVisible());
        /* A template opened while home showed (a starter, the switcher): show the editor. */
        if (visible && state.shownWith !== null && currentName() && currentName() !== state.shownWith) {
            state.shownWith = null;
            home.hideHome();
            return;
        }
        /* The kept choice can arrive after the page was built. */
        var pick = $(".ss-hm__sortpick", state.root);
        if (pick && pick.value !== sortBy()) { pick.value = sortBy(); renderGrid(true); } else { renderGrid(false); }
        renderHead();
        if (visible) { syncTopbar(true); }
    }

    function canClose() {
        var root = document.getElementById("ss-root");
        if (root && root.classList.contains("ss-root--containers")) { return true; }
        return !!currentName();
    }

    /* ------------------------------------------------------------ actions */

    /* focusTo "canvas": a template was opened; otherwise the topbar button that opened home. */
    function hide(focusTo) {
        var home = shell();
        if (home && home.hideHome) { home.hideHome(); }
        settleFocus(focusTo);
    }

    /* Focus left on the hidden home screen (or nowhere) goes somewhere you can see. */
    function settleFocus(focusTo) {
        var active = document.activeElement;
        var node = document.getElementById("ss-home");
        if (active && active !== document.body && !(node && node.contains(active))) { return; }
        var E = editor();
        if (focusTo === "canvas" && !inScenes() && E && E.focusCanvas) { E.focusCanvas(); return; }
        var btn = document.getElementById("ss-btn-home");
        if (btn) { try { btn.focus({ preventScroll: true }); } catch (err) { btn.focus(); } }
    }

    /*
     * Home shows over Scenes too. Opening or making a template there goes back to Templates
     * first, through Scenes' own unsaved-changes question. Resolves true once in Templates.
     */
    function leaveScenes() {
        if (!inScenes()) { return Promise.resolve(true); }
        var C = window.MycelianContainerEditor;
        if (C && C.setMode) {
            return Promise.resolve(C.setMode("templates")).then(function (ok) { return !!ok && !inScenes(); });
        }
        var btn = document.getElementById("ss-mode-templates");
        if (btn) { btn.click(); }
        return Promise.resolve(!inScenes());
    }

    function goBack() { if (canClose()) { hide(); } }

    function openTemplate(name) {
        var E = editor();
        if (!E || !E.openTemplate) { return; }
        leaveScenes().then(function (left) {
            if (!left) { return; }
            if (name === currentName()) { hide("canvas"); return; }
            return E.openTemplate(name).then(function (opened) {
                if (opened) { hide("canvas"); return; }
                /* "Keep editing" on the unsaved-changes question: back to that template. */
                if (isDirty() && canClose()) { hide("canvas"); }
            });
        });
    }

    function duplicate(name) {
        var E = editor();
        if (!E || !E.openCreateDialog) { return; }
        leaveScenes().then(function (left) {
            if (!left) { return; }
            /* The open template: the same path as ⋯ → Duplicate template (it keeps unsaved edits). */
            if (name === currentName() && E.duplicateTemplate) { E.duplicateTemplate(); return; }
            /* Another template: the copy opens once made, so unsaved edits here would go. */
            var leave = E.confirmLeave ? E.confirmLeave() : Promise.resolve(true);
            leave.then(function (ok) { if (ok) { E.openCreateDialog({ copyFrom: name }); } });
        });
    }

    function remove(name) {
        var E = editor();
        if (!E || !E.deleteTemplateByName) { return; }
        /* After the delete, focus goes to the card that takes this one's place. */
        var cards = state.root ? $$(".ss-hm-card", state.root) : [];
        var at = -1;
        cards.forEach(function (card, i) { if (card.getAttribute("data-name") === name) { at = i; } });
        state.pendingFocus = at >= 0 ? at : 0;
        E.deleteTemplateByName(name);
    }

    function cardMenu(anchor, entry) {
        var home = shell();
        if (!home || !home.menu) { return; }
        /* The press that started this click already closed the menu (shared menu's mousedown). */
        if (anchor.__ssMenuClosedAt && Date.now() - anchor.__ssMenuClosedAt < 400) { return; }
        if (home.menuOpen && home.menuOpen() && anchor.getAttribute("aria-expanded") === "true") { home.closeMenu(); return; }
        var legacyWhy = "Legacy templates can't be copied or deleted here";
        var backToIt = entry.name === currentName() && !inScenes();
        home.menu(anchor, [
            { label: backToIt ? "Back to editing" : "Open", icon: "file", onSelect: function () { openTemplate(entry.name); } },
            { label: "Duplicate…", icon: "copy", disabled: entry.legacy, title: entry.legacy ? legacyWhy : "",
                onSelect: function () { duplicate(entry.name); } },
            { label: "Rename…", icon: "type", disabled: entry.legacy, title: entry.legacy ? "Rename it in Source Settings" : "",
                onSelect: function () { var E = editor(); if (E && E.renameTemplate) { E.renameTemplate(entry.name); } } },
            "-",
            { label: "Delete…", icon: "trash", danger: true, disabled: entry.legacy, title: entry.legacy ? legacyWhy : "",
                onSelect: function () { remove(entry.name); } }
        ], { align: "end", label: "Actions for " + entry.name });
    }

    function startPreset(p) {
        var E = editor();
        if (!E || !E.openCreateDialog) { return; }
        leaveScenes().then(function (left) {
            if (!left) { return; }
            var leave = E.confirmLeave ? E.confirmLeave() : Promise.resolve(true);
            return leave.then(function (ok) {
                if (!ok) { return; }
                E.openCreateDialog({
                    width: p.w,
                    height: p.h,
                    alertSystem: p.alert,
                    name: freeName(p.suggest),
                    title: p.title,
                    /* A starter makes a new template: no "Start from" copy choice. */
                    starter: true,
                    /* Blank adds no blocks: the dialog says so. */
                    starterEmpty: !p.blocks.length,
                    onCreated: function () { addStarterBlocks(p); }
                });
            });
        });
    }

    /* The starter's blocks, scaled from the starter's size to the size chosen in the dialog. */
    function starterSpecs(p, w, h) {
        var kx = w > 0 ? w / p.w : 1;
        var ky = h > 0 ? h / p.h : 1;
        var k = Math.min(kx, ky);
        return p.blocks.map(function (b) {
            var copy = {};
            for (var key in b) { copy[key] = key === "props" ? JSON.parse(JSON.stringify(b.props)) : b[key]; }
            if (kx === 1 && ky === 1) { return copy; }
            copy.x = Math.round(b.x * kx);
            copy.y = Math.round(b.y * ky);
            copy.w = Math.max(8, Math.round(b.w * kx));
            copy.h = Math.max(8, Math.round(b.h * ky));
            if (copy.props) {
                if (copy.props.font_size) { copy.props.font_size = Math.max(8, Math.round(copy.props.font_size * k)); }
                if (copy.props.border_radius) { copy.props.border_radius = Math.round(copy.props.border_radius * k); }
            }
            return copy;
        });
    }

    function addStarterBlocks(p) {
        var E = editor();
        if (!p.blocks.length || !E || !E.addBlocks) { return; }
        var d = (model() && model().design) || {};
        var specs = starterSpecs(p, Number(d.width) || p.w, Number(d.height) || p.h);
        /* The new template is already on disk; save again so it holds the starter blocks too
           (otherwise leaving it would ask to discard changes nobody made). */
        Promise.resolve(E.addBlocks(specs)).then(function (added) {
            if (!added || !added.length) { return; }
            var save = document.getElementById("ss-btn-save");
            if (!save || save.disabled || !E.dirty || !E.dirty()) { return; }
            if (window.SporeObsOffer) { window.SporeObsOffer.wait(); }    /* the app's own save: nothing to show on stream yet */
            save.click();
        });
    }

    function goScenes() {
        state.scenesFromEmpty = !currentName();
        hide();
        var item = document.querySelector('.ss-rail__item[data-rail="scenes"]') || document.getElementById("ss-mode-containers");
        if (item) {
            item.click();
            if (item.classList.contains("ss-rail__item")) { try { item.focus({ preventScroll: true }); } catch (err) { item.focus(); } }
        }
    }

    /* Left / Right / Up / Down move between cards (a grid of buttons). */
    function onGridKey(ev) {
        var keys = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: "up", ArrowDown: "down", Home: "home", End: "end" };
        var step = keys[ev.key];
        if (step === undefined || ev.altKey || ev.ctrlKey || ev.metaKey) { return; }
        var opens = $$(".ss-hm-card__open", ev.currentTarget);
        var at = opens.indexOf(document.activeElement);
        if (at < 0) { return; }
        var cols = 1;
        if (opens.length > 1) {
            var top0 = opens[0].getBoundingClientRect().top;
            cols = opens.filter(function (b) { return Math.abs(b.getBoundingClientRect().top - top0) < 2; }).length || 1;
        }
        var to = at;
        if (step === "up") { to = at - cols; }
        else if (step === "down") { to = at + cols; }
        else if (step === "home") { to = 0; }
        else if (step === "end") { to = opens.length - 1; }
        else { to = at + step; }
        if (to < 0 || to >= opens.length) {
            if (step === "up" || to < 0) {
                var filter = $("[data-hm='filter']", state.root);
                if (filter && step === "up") { ev.preventDefault(); filter.focus(); }
            }
            return;
        }
        ev.preventDefault();
        opens[to].focus();
    }

    /* ------------------------------------------------------------ wiring */

    function onHome(ev) {
        var visible = !!(ev && ev.detail && ev.detail.visible);
        if (visible) {
            state.gen += 1;
            state.shownWith = currentName();
            requestInfos();
            if (window.SporeHomeScenes) { window.SporeHomeScenes.refresh(); }
            if (window.SporeHomeBin) { window.SporeHomeBin.refresh(); }
            renderHead();
            /* Layout exists now: fit the drawings, then again once fonts settle. */
            fitMinis();
            setTimeout(fitMinis, 60);
        } else {
            state.shownWith = null;
        }
        syncTopbar(visible);
    }

    /* The topbar home button reads "Back to editor" while home shows (hidden when nothing is open). */
    function syncTopbar(visible) {
        var btn = document.getElementById("ss-btn-home");
        if (btn) {
            var span = btn.querySelector("span:not(.ss-ic)");
            var scenes = inScenes();
            var label = visible ? (scenes ? "Back to the scene" : "Back to the editor") : "All templates";
            if (span) { span.textContent = visible ? (scenes ? "Back to scene" : "Back to editor") : "All templates"; }
            /* A grid for "all my templates" (a lone ‹ in a narrow window reads as the browser's Back);
               the arrow only while it leads back. */
            var want = visible ? "chevron_left" : "grid";
            var ic = btn.querySelector(".ss-ic");
            if (ic && btn.getAttribute("data-hm-icon") !== want && icon(want)) {
                ic.insertAdjacentHTML("beforebegin", icon(want));
                ic.parentNode.removeChild(ic);
                btn.setAttribute("data-hm-icon", want);
            }
            btn.setAttribute("aria-pressed", visible ? "true" : "false");
            btn.classList.toggle("is-home-nothing-open", visible && !currentName());
            tip(btn, visible ? label : "All templates: see and open your templates");
        }
    }

    function onResize() {
        var home = shell();
        if (home && home.homeVisible && home.homeVisible()) { fitMinis(); }
    }

    /* Back in Templates with nothing open (Scenes was entered from an empty home screen). */
    function onMode(ev) {
        var m = ev && ev.detail && ev.detail.mode;
        var root = document.getElementById("ss-root");
        var inScenes = m ? m === "containers" : !!(root && root.classList.contains("ss-root--containers"));
        if (inScenes) {
            var home = shell();
            if (home && home.homeVisible && home.homeVisible()) {
                state.scenesFromEmpty = !currentName();
                home.hideHome();
            }
            return;
        }
        var fromEmpty = state.scenesFromEmpty;
        state.scenesFromEmpty = false;
        if (fromEmpty && !currentName()) { showIfNothingOpen(); }
    }

    function showIfNothingOpen() {
        var home = shell();
        if (home && home.showHome && !home.homeVisible() && !currentName()) { home.showHome(); }
    }

    /* The tour points at the editor: get the home screen out of its way, and back after. */
    function onTourClick() {
        var home = shell();
        if (home && home.homeVisible && home.homeVisible()) {
            home.hideHome();
            state.tourHidHome = true;
        }
    }

    function watchTourEnd() {
        if (!window.MutationObserver || !document.body) { return; }
        new MutationObserver(function () {
            if (!state.tourHidHome || document.body.classList.contains("ss-tour-running")) { return; }
            state.tourHidHome = false;
            if (!currentName()) { showIfNothingOpen(); }
        }).observe(document.body, { attributes: true, attributeFilter: ["class"] });
    }

    function init() {
        document.addEventListener("spore-studio:home", onHome);
        document.addEventListener("spore-studio:mode", onMode);
        window.addEventListener("resize", onResize);
        var tour = document.getElementById("ss-btn-tour");
        if (tour) { tour.addEventListener("click", onTourClick, true); }
        watchTourEnd();
        syncTopbar(false);
    }

    window.SporeStudioHome = {
        render: render,
        canClose: canClose,
        /* A text's format as the canvas shows it: "{value}/{max}" -> "0/75" (the palette's rows too). */
        shownText: miniText,
        presets: function () { return PRESETS.map(function (p) { return { key: p.key, name: p.name, w: p.w, h: p.h }; }); },
        startPreset: function (key) {
            var p = PRESETS.filter(function (x) { return x.key === key; })[0];
            if (p) { startPreset(p); }
        },
        _internals: { PRESETS: PRESETS, freeName: freeName, allTemplates: allTemplates, buildMini: buildMini, fitMini: fitMini, state: state,
            starterSpecs: starterSpecs, miniText: miniText, cardSub: cardSub }
    };

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
