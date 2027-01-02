/*
 * Spore Studio command palette (Ctrl+K on Windows / Linux, ⌘K on macOS, or the topbar's
 * "Search or jump to…" box, which fires "spore-studio:cmdk").
 *
 * One list, in sections: Recent (empty query), Actions, Elements on canvas, Add a block,
 * Settings (inspector sections of the selected element, Template settings sections and a
 * few named fields), Templates, and in Scenes mode scene actions and Scenes. Fuzzy match
 * with highlighted letters; arrows / Home / End / Enter / Esc, mouse hover and click.
 * ARIA: the input is a combobox that owns a listbox (aria-activedescendant).
 *
 * Everything runs through what already exists: the topbar / zoom bar / ⋯ menu buttons
 * (clicked, so their own guards and dirty checks apply), window.SporeStudioShell and
 * window.SporeStudioEditor.
 */
(function () {
    "use strict";

    var IS_MAC = /Mac|iPhone|iPad/.test((window.navigator && navigator.platform) || "");
    var RECENT_KEY = "mycelian-spore-cmdk-recent";
    var RECENT_MAX = 6;
    var PER_SECTION = 8;       /* with a query: the best few of each section */
    var SECTION_ORDER = ["recent", "actions", "elements", "boxes", "blocks", "recipes", "guides", "settings", "templates", "scenes"];
    var SECTION_TITLES = {
        recent: "Recent", actions: "Actions", elements: "Elements on canvas", boxes: "Boxes in this scene", blocks: "Add a block",
        recipes: "Rule recipes", guides: "Guides: build it step by step", settings: "Settings", templates: "Templates", scenes: "Scenes"
    };
    /* Template settings fields worth finding by name: [section, label, words, field id or selector]. */
    var SHEET_FIELDS = [
        ["general", "Canvas size", "width height resolution dimensions pixels px vertical portrait phone tiktok shorts reels", "ss-canvas-w"],
        ["general", "How long it stays on screen", "duration seconds time length hold", "ss-duration-seconds"],
        ["general", "When an alert is already playing", "alert system queue instant wait turn right away next_alert instant_alert",
            "#ss-gen-alert-cards [role=radio][aria-checked=true], #ss-gen-alert-cards [role=radio]"],
        ["general", "Page title", "browser tab title heading", "ss-template-title"],
        ["share", "Overlay address for OBS", "url link browser source copy obs web address", "ss-share-copy"],
        ["share", "Export template as a file", "export download save mycelian bundle backup share file move computer", "ss-share-export"],
        ["code", "Advanced JS", "javascript script custom code js", ""],
        ["streamdeck", "Stream Deck sample data", "keys buttons actions json elgato", ""]
    ];
    /* Everyday words for the selected block's Design fields: a word in the field's label -> more words. */
    var FIELD_WORDS = {
        color: "colour colors colours tint fill", colour: "color", font: "typeface family style",
        size: "big small bigger smaller scale", bold: "weight heavy thick strong", italic: "slant slanted oblique",
        underline: "underlined line", strikethrough: "strike crossed", align: "alignment center centre left right justify middle",
        spacing: "gap tracking kerning", "line height": "leading", background: "bg backdrop fill behind colour color",
        highlight: "accent emphasis", opacity: "transparency transparent alpha see-through fade",
        border: "outline stroke edge frame", radius: "rounded round corners", shadow: "glow drop depth",
        padding: "inset margin space spacing", gap: "spacing space", image: "picture photo", source: "file url link"
    };
    /* Scene settings worth finding by name: [section key, label, words, field label]. */
    var SCENE_FIELDS = [
        ["general", "Scene name", "title rename", "Name"],
        ["general", "Scene web address", "route url link obs browser source path address", "Web address"],
        ["general", "Scene is on", "enabled on off disable", "Scene is on"],
        ["canvas", "Scene size", "width height resolution dimensions canvas pixels", "Width"],
        ["canvas", "Scene background", "transparent color colour solid fill bg", "Background"],
        ["canvas", "Snap grid", "snap grid align pixels", "Snap grid (px)"],
        ["spaces", "Gap between boxes in a shared space", "spacing gutter shared space", "Gap between boxes in a shared space"]
    ];
    var SCENE_SECTIONS = [["general", "General", "route"], ["canvas", "Canvas", "dimensions"],
        ["spaces", "Shared spaces", "share stack leftover"]];

    var pal = null;   /* the open palette: { overlay, input, list, items, shown, active, release } */

    function $(sel, root) { return (root || document).querySelector(sel); }
    function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
    function byId(id) { return document.getElementById(id); }
    function editor() { return window.SporeStudioEditor || null; }
    function shell() { return window.SporeStudioShell || null; }
    function ui() { return window.SporeUI || null; }
    function icon(name) { var U = ui(); return U && U.icon ? U.icon(name) : ""; }
    function typeIcon(type) { var U = ui(); return U && U.typeIcon ? U.typeIcon(type) : icon("box"); }
    function model() { var E = editor(); return E && E.model ? E.model() : null; }

    function mode() {
        var r = byId("ss-root");
        return r && r.classList.contains("ss-root--containers") ? "containers" : "templates";
    }

    function homeVisible() { var S = shell(); return !!(S && S.homeVisible && S.homeVisible()); }

    /* Shortcut hints the way this computer names them (one helper for the whole editor). */
    function keys(text) {
        var U = ui();
        if (U && U.shortcut) { return U.shortcut(text); }
        if (!IS_MAC) { return text; }
        return text.replace(/Ctrl\+Shift\+/g, "⇧⌘").replace(/Ctrl\+/g, "⌘").replace(/Shift\+/g, "⇧").replace(/^Del$/, "⌫");
    }

    function prefs() {
        if (window.SporeUiPrefs) { return window.SporeUiPrefs; }
        return {
            get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
            set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) { /* session only */ } }
        };
    }

    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) { node.className = cls; }
        if (text != null) { node.textContent = text; }
        return node;
    }

    function quote(text) { return "“" + text + "”"; }

    /* ------------------------------------------------------------ recent */

    function readRecent() {
        try {
            var list = JSON.parse(prefs().get(RECENT_KEY) || "[]");
            return Array.isArray(list) ? list.filter(function (x) { return typeof x === "string"; }) : [];
        } catch (err) { return []; }
    }

    function remember(id) {
        if (!id) { return; }
        var list = readRecent().filter(function (x) { return x !== id; });
        list.unshift(String(id).slice(0, 120));
        prefs().set(RECENT_KEY, JSON.stringify(list.slice(0, RECENT_MAX)));
    }

    /* ------------------------------------------------------------ fuzzy match */

    function isWordStart(text, i) {
        return i === 0 || /[\s_\-·›“”"'(\/.,:]/.test(text.charAt(i - 1)) ||
            (/[a-z]/.test(text.charAt(i - 1)) && /[A-Z]/.test(text.charAt(i)));
    }

    /*
     * Match one query word against text: a substring (best at a word start) or the letters
     * in order. Returns { score, ranges: [[from, to)...], strong } or null. Strong matches
     * start a word, are a run of 4+ letters, or are pieces that each start a word ("ztf" for
     * "Zoom to fit", "tempset" for "Template settings"); only those can run on Enter at once.
     * Letters scattered inside words ("undo" in "co-un-t-do-wn") need 6+ letters and are weak.
     */
    function matchWord(text, word) {
        if (!word) { return { score: 0, ranges: [], strong: true }; }
        var lower = text.toLowerCase();
        var at = -1;
        var best = -1;
        while ((at = lower.indexOf(word, at + 1)) >= 0) {
            if (isWordStart(text, at)) { best = at; break; }
            if (best < 0) { best = at; }
        }
        if (best >= 0 && (isWordStart(text, best) || word.length >= 3)) {
            var start = isWordStart(text, best);
            var score = (start ? 100 : 60) - Math.min(best, 40) * 0.5;
            if (best === 0 && word.length === lower.length) { score += 30; }
            return { score: score, ranges: [[best, best + word.length]], strong: start || word.length >= 4 };
        }
        /* Letters in order: reward word starts and runs, refuse loose scatters. */
        var pos = [];
        var from = 0;
        var points = 0;
        var pieces = true;     /* every letter starts a word or carries on the run before it */
        for (var i = 0; i < word.length; i++) {
            var ch = word.charAt(i);
            var found = -1;
            for (var j = from; j < lower.length; j++) {
                if (lower.charAt(j) !== ch) { continue; }
                if (isWordStart(text, j)) { found = j; break; }
                if (found < 0) { found = j; }
                if (pos.length && j === pos[pos.length - 1] + 1) { found = j; break; }
            }
            if (found < 0) { return null; }
            var run = pos.length && found === pos[pos.length - 1] + 1;
            if (!run && !isWordStart(text, found)) { pieces = false; }
            points += 1 + (run ? 3 : 0) + (isWordStart(text, found) ? 4 : 0) -
                (pos.length && !run ? Math.min(found - pos[pos.length - 1] - 1, 10) * 0.25 : 0);
            pos.push(found);
            from = found + 1;
        }
        if (!pieces && word.length < 6) { return null; }
        if (points < word.length * 2) { return null; }
        var ranges = [];
        pos.forEach(function (p) {
            var last = ranges[ranges.length - 1];
            if (last && last[1] === p) { last[1] = p + 1; } else { ranges.push([p, p + 1]); }
        });
        return { score: 10 + points * 2, ranges: ranges, strong: pieces && word.length >= 2 };
    }

    function textWords(text) { return String(text || "").toLowerCase().split(/[^a-z0-9&]+/).filter(Boolean); }

    /*
     * One query word against the item's own words (synonyms, type, group): a whole word counts
     * as much as a word start in the label, the start of a word a little less. "goals" also
     * finds "goal". Same idea as the Add panel's search (block_catalog.js), so both agree.
     */
    function keywordScore(list, word) {
        var best = 0;
        var singular = word.length > 3 && word.charAt(word.length - 1) === "s" ? word.slice(0, -1) : "";
        for (var i = 0; i < list.length; i++) {
            var w = list[i];
            if (w === word) { return 100; }
            if (singular && w === singular) { best = Math.max(best, 95); }
            else if (word.length >= 2 && w.indexOf(word) === 0) { best = Math.max(best, 70 + 10 * word.length / w.length); }
        }
        return best;
    }

    /* The small print (a description, where it lives): a whole word or a word start, never mid-word. */
    function detailScore(list, word) {
        if (word.length < 3) { return 0; }
        var best = 0;
        for (var i = 0; i < list.length; i++) {
            if (list[i] === word) { return 35; }
            if (list[i].indexOf(word) === 0) { best = 30; }
        }
        return best;
    }

    /*
     * Every word must match the label (highlighted), the item's own words (synonyms, type) or
     * its small print. { score, ranges, strong } or null; strong when every word matched for real
     * (see matchWord), so Enter never runs a row that only letter-matched.
     */
    function matchItem(item, query) {
        var q = String(query || "").toLowerCase().trim();
        var words = q.split(/\s+/).filter(Boolean);
        if (!words.length) { return { score: 0, ranges: [], strong: true }; }
        var label = item.label || "";
        var own = textWords(item.keywords);
        var small = textWords(item.detail);
        var total = 0;
        var ranges = [];
        var strong = true;
        for (var i = 0; i < words.length; i++) {
            var m = matchWord(label, words[i]);
            var k = keywordScore(own, words[i]);
            var d = detailScore(small, words[i]);
            var best = Math.max(m ? m.score : 0, k, d);
            if (!best) { return null; }
            if (m && m.strong) { ranges = ranges.concat(m.ranges); }
            if (!(m && m.strong) && !k && !d) { strong = false; }
            total += best;
        }
        /* A label that starts with what was typed wins over rows that only share a keyword, a
           recent use or a small boost ("rules" → "Rules: …", not "New rule…" with "rule" in its words). */
        if (label.toLowerCase().indexOf(q) === 0) { total += words.length > 1 ? 40 : 15; }
        return { score: total, ranges: mergeRanges(ranges), strong: strong };
    }

    function mergeRanges(ranges) {
        ranges = ranges.slice().sort(function (a, b) { return a[0] - b[0]; });
        var out = [];
        ranges.forEach(function (r) {
            var last = out[out.length - 1];
            if (last && r[0] <= last[1]) { last[1] = Math.max(last[1], r[1]); } else { out.push([r[0], r[1]]); }
        });
        return out;
    }

    /* The label as text nodes with <mark> around the matched letters (no innerHTML). */
    function highlighted(label, ranges) {
        var frag = document.createDocumentFragment();
        var at = 0;
        (ranges || []).forEach(function (r) {
            if (r[0] > at) { frag.appendChild(document.createTextNode(label.slice(at, r[0]))); }
            frag.appendChild(el("mark", "ss-pal__hl", label.slice(r[0], r[1])));
            at = r[1];
        });
        if (at < label.length) { frag.appendChild(document.createTextNode(label.slice(at))); }
        return frag;
    }

    /* ------------------------------------------------------------ helpers the items use */

    function clickButton(id) {
        var b = byId(id);
        if (b && !b.disabled) { b.click(); return true; }
        return false;
    }

    function buttonOff(id) {
        var b = byId(id);
        return !b || !!b.disabled;
    }

    /* The icon a toolbar button draws, for its row here ("" when it has none). */
    function buttonIcon(id) {
        var ic = $(".ss-ic", byId(id) || document.createElement("span"));
        return ic ? ic.outerHTML : "";
    }

    function reasonOf(id) {
        var b = byId(id);
        return b ? (b.getAttribute("data-ss-tip") || b.getAttribute("title") || b.getAttribute("aria-label") || "") : "";
    }

    /* Leaving Scenes asks about unsaved scene edits first; run `then` once Templates is showing. */
    function leaveScenesThen(then) {
        var S = shell();
        if (mode() !== "containers") { then(); return; }
        var done = false;
        function onMode(ev) {
            if (done || !ev || !ev.detail || ev.detail.mode !== "templates") { return; }
            finish();
            then();
        }
        function finish() {
            done = true;
            document.removeEventListener("spore-studio:mode", onMode);
        }
        document.addEventListener("spore-studio:mode", onMode);
        if (S && S.openPanel) { S.openPanel((S.activePanel && S.activePanel()) || "add"); }
        else { clickButton("ss-mode-templates"); }
        /* "Keep editing" on the scene's question: stop waiting once no dialog is left open. */
        (function waitForAnswer(tries) {
            setTimeout(function () {
                if (done) { return; }
                var U = ui();
                if (mode() === "containers" && !(U && U.modalOpen && U.modalOpen())) { finish(); return; }
                if (tries < 600) { waitForAnswer(tries + 1); } else { finish(); }
            }, 150);
        })(0);
    }

    /* After a mode switch the palette's opener is hidden: focus goes into the new mode instead
       (the template canvas when one is open, else the rail item for what is showing). */
    function focusModeLanding() {
        var S = shell();
        var target = null;
        if (mode() === "containers") {
            target = byId("ss-rail-scenes");
        } else if (model() && !homeVisible()) {
            focusCanvas();
            return;
        } else {
            target = $('.ss-rail__item[data-rail="' + ((S && S.activePanel && S.activePanel()) || "add") + '"]') || byId("ss-rail-add");
        }
        if (target) { try { target.focus({ preventScroll: true }); } catch (err) { target.focus(); } }
    }

    function hideHomeIfOpen() {
        var S = shell();
        if (homeVisible() && S.hideHome) {
            var H = window.SporeStudioHome;
            if (!H || !H.canClose || H.canClose()) { S.hideHome(); }
        }
    }

    /*
     * Before a command that acts on the canvas or the inspector: All templates and the
     * Template settings sheet both cover them, so close them first (you see what happened).
     */
    function hideOverlaysForCanvas() {
        hideHomeIfOpen();
        var S = shell();
        if (S && S.settingsOpen && S.settingsOpen() && S.closeSettings) { S.closeSettings(); }
    }

    /* Where a command sent you takes focus: the inspector tab it showed... */
    function focusActiveTab() {
        var tab = $("#ss-tabs-scroll .ss-tab.active");
        if (tab) { try { tab.focus({ preventScroll: true }); } catch (err) { tab.focus(); } }
    }

    /* ...or the panel it opened: its search box, else its list's current row, else its first
       control (never the Close button in its head). */
    function focusPanel(name) {
        var panel = $('.ss-shell-panel[data-panel="' + name + '"]');
        if (!panel) { return; }
        var usable = $$("input, select, textarea, button, a[href], [tabindex]", panel).filter(function (n) {
            return !n.disabled && n.getAttribute("tabindex") !== "-1" && !n.closest(".ss-shell-panel__head, [hidden]") &&
                (!n.getClientRects || n.getClientRects().length > 0);
        });
        var inBody = usable.filter(function (n) { return !!n.closest(".ss-shell-panel__body"); });
        var first = usable.filter(function (n) { return n.getAttribute("type") === "search"; })[0] ||
            inBody.filter(function (n) { return n.getAttribute("tabindex") === "0"; })[0] || inBody[0] || usable[0];
        if (first) { try { first.focus({ preventScroll: true }); } catch (err) { first.focus(); } }
    }

    function focusCanvas() {
        var E = editor();
        if (E && E.focusCanvas) { E.focusCanvas(); return; }
        var wrap = byId("ss-canvas-wrap");
        if (wrap) { try { wrap.focus({ preventScroll: true }); } catch (err) { wrap.focus(); } }
    }

    /* An id, or selectors tried in order ("a, b": the first that finds something visible). */
    function findField(spec) {
        if (!spec) { return null; }
        if (/^[\w-]+$/.test(spec)) { return byId(spec); }
        var parts = spec.split(/\s*,\s*/);
        for (var i = 0; i < parts.length; i++) {
            var hit = $$(parts[i]).filter(function (n) { return !n.disabled && !n.closest("[hidden]"); })[0];
            if (hit) { return hit; }
        }
        return null;
    }

    function openSettingsAt(section, fieldId) {
        var S = shell();
        if (!S || !S.openSettings) { return; }
        hideHomeIfOpen();
        S.openSettings(section);
        if (!fieldId) { return; }
        /* After the sheet puts focus on its nav item. */
        setTimeout(function () {
            var f = findField(fieldId);
            if (!f || !S.settingsOpen()) { return; }
            try { f.scrollIntoView({ block: "center" }); } catch (err) { /* old engines */ }
            try { f.focus({ preventScroll: true }); } catch (err2) { f.focus(); }
        }, 90);
    }

    /* An inspector section (details.ss-collapse) by its data-section: open it and bring it into view. */
    function openSectionFallback(name, tab) {
        var S = shell();
        if (S && S.showInspectorTab) { S.showInspectorTab(tab); }
        var hosts = [byId("ss-properties-host"), byId("ss-motion-host")];
        var summary = null;
        hosts.forEach(function (host) {
            if (summary || !host) { return; }
            summary = $$("summary.ss-collapse__summary", host).filter(function (s) {
                return (s.getAttribute("data-section") || "") === name;
            })[0] || null;
        });
        if (!summary) { return; }
        var details = summary.parentNode;
        if (details && !details.open) {
            details.open = true;
            try { details.dispatchEvent(new Event("toggle")); } catch (err) { /* old engines */ }
        }
        try { summary.scrollIntoView({ block: "start" }); } catch (err2) { /* old engines */ }
        try { summary.focus({ preventScroll: true }); } catch (err3) { summary.focus(); }
    }

    function openSection(name, tab) {
        var E = editor();
        hideOverlaysForCanvas();
        if (E && E.openPropertySection) {
            var ok;
            try { ok = E.openPropertySection(name); } catch (err) { ok = false; }
            if (ok !== false) { return; }
        }
        openSectionFallback(name, tab);
    }

    /* Block list: the Add panel's catalog when there is one, else the editor's palette groups. */
    function blockList() {
        var E = editor();
        var out = [];
        var seen = {};
        function push(type, label, group, desc, words) {
            if (!type || seen[type]) { return; }
            seen[type] = true;
            out.push({ type: type, label: label || type, group: group || "", desc: desc || "", words: words || "" });
        }
        var catalog = null;
        try { catalog = E && E.blockCatalog ? E.blockCatalog() : null; } catch (err) { catalog = null; }
        function labelOf(t) { return E && E.blockLabel ? E.blockLabel(t) : t; }
        function fromEntry(entry, group) {
            if (typeof entry === "string") { push(entry, labelOf(entry), group); return; }
            if (!entry || typeof entry !== "object") { return; }
            var syn = entry.synonyms || entry.keywords || entry.tags || "";
            push(entry.type || entry.id, entry.label || entry.name || entry.title || labelOf(entry.type || entry.id),
                entry.group || entry.category || entry.section || group,
                entry.description || entry.desc || entry.blurb || "", Array.isArray(syn) ? syn.join(" ") : String(syn));
        }
        if (Array.isArray(catalog) && catalog.length) {
            catalog.forEach(function (entry) {
                var members = entry && (entry.types || entry.blocks || entry.items);
                if (Array.isArray(members)) {
                    var g = entry.group || entry.title || entry.name || entry.label || "";
                    members.forEach(function (m) { fromEntry(m, g); });
                } else {
                    fromEntry(entry, "");
                }
            });
        }
        if (!out.length && E && E.paletteBlocks) {
            E.paletteBlocks().forEach(function (g) {
                g.types.forEach(function (t) { push(t, labelOf(t), g.group); });
            });
        }
        return out;
    }

    function addBlock(type) {
        var E = editor();
        if (!E) { return; }
        hideOverlaysForCanvas();
        if (E.addBlock) { E.addBlock(type); return; }
        if (E.addBlockAtCenter) { E.addBlockAtCenter(type); }
    }

    function elementName(e) {
        return String(e.name || e.label || e.id || e.type || "element");
    }

    /* A Template settings section's name as its nav shows it ("" when there is no such section). */
    function sheetLabel(section) {
        var nav = $('.ss-sheet__navitem[data-section="' + section + '"]');
        if (!nav) { return ""; }
        var labelNode = $(".ss-sheet__navlabel", nav);
        var count = $(".ss-sheet__count", nav);
        var text = labelNode ? labelNode.textContent : nav.textContent.replace(count ? count.textContent : "", "");
        return String(text || "").replace(/\s+/g, " ").trim();
    }

    /* ------------------------------------------------------------ the selected block */

    /* Layer menu entries worth a row here (Duplicate and Delete have their own), with more words. */
    var LAYER_WORDS = {
        "Bring forward": "layer order raise up above forward stack arrange z index",
        "Send backward": "layer order lower down below backward stack arrange z index",
        "Bring to front": "layer order top raise above front stack arrange z index",
        "Send to back": "layer order bottom lower behind back stack arrange z index",
        "Hide in editor": "hide hidden eye visibility invisible editor layer",
        "Show in editor": "show unhide eye visibility visible editor layer",
        "Lock": "lock locked freeze pin fix position layer",
        "Unlock": "unlock unlocked unfreeze layer",
        "Put in a container": "group wrap box container together combine frame",
        "Copy": "copy clipboard block other template",
        "Cut": "cut clipboard move block other template",
        "Copy style": "copy style look colors font format painter",
        "Paste style": "paste style look colors font format painter apply",
        "Scale…": "scale size bigger smaller grow shrink enlarge zoom resize percent",
        "Rename…": "rename name id call layer"
    };

    /* Stacking order, hide, lock and rename for the selected block: the layer menu's own entries. */
    function layerItems(sel, name, plain) {
        var E = editor();
        var list = [];
        try { list = E && E.elementMenuItems ? E.elementMenuItems(sel.id) || [] : []; } catch (err) { list = []; }
        var out = [];
        list.forEach(function (mi) {
            if (!mi || typeof mi !== "object" || !Object.prototype.hasOwnProperty.call(LAYER_WORDS, mi.label)) { return; }
            var label = String(mi.label).replace(/…$/, "");
            var rename = label === "Rename" || label === "Scale";   /* both open something that takes focus */
            out.push({
                id: "layer:" + label.toLowerCase().replace(/[^a-z]+/g, "-"), section: "actions",
                label: label + (plain ? ": " + name : " " + quote(name)), detail: "Layers", keywords: LAYER_WORDS[mi.label],
                icon: mi.icon || "layers", shortcut: mi.shortcut || "", danger: !!mi.danger,
                disabled: !!mi.disabled, reason: mi.title || "", boost: 3,
                run: function () {
                    hideOverlaysForCanvas();
                    mi.onSelect();
                    if (rename) { return; }
                    /* Layers keeps a focused row; otherwise the canvas, where the change shows. */
                    var a = document.activeElement;
                    if (!(a && a.closest && a.closest("#ss-outline-list"))) { focusCanvas(); }
                }
            });
        });
        return out;
    }

    /* A Design field's control: the field itself, never its "expose" box or help button. */
    function propControl(sectionKey, label) {
        var host = byId("ss-properties-host");
        var summary = host ? $$("summary.ss-collapse__summary", host).filter(function (s) {
            return (s.getAttribute("data-section") || "") === sectionKey;
        })[0] : null;
        var details = summary && summary.parentNode;
        if (!details) { return null; }
        var chip = $$(".ss-style-chip input", details).filter(function (i) { return i.getAttribute("aria-label") === label; })[0];
        if (chip) { return chip; }
        var prop = $$(".ss-form-prop", details).filter(function (p) {
            var t = $(".ss-form-prop__label", p);
            return t && t.textContent.trim() === label;
        })[0];
        if (!prop) { return null; }
        return $$("input, select, textarea, button, [tabindex]", prop).filter(function (c) {
            return !c.disabled && !c.closest(".ss-form-prop__label-row") && !c.closest(".ss-form-prop__expose") &&
                c.getAttribute("tabindex") !== "-1" && !(c.type === "hidden");
        })[0] || null;
    }

    /* Every field of the selected block's Design sections ("Color", "Font", "Bold"...), by name. */
    function fieldItems(name) {
        var host = byId("ss-properties-host");
        if (!host) { return []; }
        var out = [];
        var seen = {};
        $$("summary.ss-collapse__summary", host).forEach(function (summary) {
            var key = summary.getAttribute("data-section") || "";
            var titleNode = $(".ss-collapse__title", summary);
            var title = (titleNode ? titleNode.textContent : key).trim();
            var details = summary.parentNode;
            if (!key || !title || !details) { return; }
            var labels = $$(".ss-form-prop__label", details).map(function (t) { return t.textContent.trim(); })
                .concat($$(".ss-style-chip input", details).map(function (i) { return i.getAttribute("aria-label") || ""; }));
            labels.forEach(function (raw) {
                var text = String(raw || "").replace(/\s*\([^)]*\)\s*$/, "").replace(/\s+/g, " ").trim();
                if (text.length < 2 || seen[key + "|" + text]) { return; }
                seen[key + "|" + text] = true;
                var lower = text.toLowerCase();
                var words = [title, "design"];
                Object.keys(FIELD_WORDS).forEach(function (w) { if (lower.indexOf(w) >= 0) { words.push(FIELD_WORDS[w]); } });
                out.push({
                    id: "prop:" + key + ":" + text, section: "settings", label: text, detail: name + " › " + title,
                    keywords: words.join(" "), icon: "sliders", boost: 3,
                    run: function () {
                        openSection(key, "design");
                        var c = propControl(key, raw);
                        if (!c) { return; }
                        try { c.scrollIntoView({ block: "center" }); } catch (err) { /* old engines */ }
                        try { c.focus({ preventScroll: true }); } catch (err2) { c.focus(); }
                    }
                });
            });
        });
        return out;
    }

    /* ------------------------------------------------------------ the items */

    function templateItems() {
        var S = shell();
        var E = editor();
        var m = model();
        var legacy = !!(m && m.legacy);
        var items = [];
        function act(id, label, run, extra) {
            var item = { id: "action:" + id, section: "actions", label: label, run: run, icon: "zap" };
            for (var k in extra || {}) { item[k] = extra[k]; }
            items.push(item);
        }
        var previewOpen = (function () {
            var d = byId("ss-preview-dialog");
            return !!(d && !d.hasAttribute("hidden"));
        })();
        act("save", "Save", function () { clickButton("ss-btn-save"); },
            { icon: "check", shortcut: "Ctrl+S", keywords: "store write keep", disabled: !m || buttonOff("ss-btn-save"),
                reason: m ? "Nothing to save" : "Open a template first" });
        act("preview", previewOpen ? "Close the preview" : "Preview", function () { hideHomeIfOpen(); clickButton("ss-btn-preview"); },
            { icon: "play", keywords: "test live window try", disabled: !m, reason: "Open a template first" });
        // Behind All templates you wouldn't see what they change.
        var atHome = homeVisible();
        act("undo", "Undo", function () { clickButton("ss-btn-undo"); },
            { icon: "undo", shortcut: "Ctrl+Z", keywords: "back revert", disabled: atHome || buttonOff("ss-btn-undo"),
                reason: atHome ? "Go back to the editor first" : "Nothing to undo" });
        act("redo", "Redo", function () { clickButton("ss-btn-redo"); },
            { icon: "redo", shortcut: "Ctrl+Shift+Z", keywords: "again", disabled: atHome || buttonOff("ss-btn-redo"),
                reason: atHome ? "Go back to the editor first" : "Nothing to redo" });
        var outlines = byId("ss-zoom-bounds");
        var outlinesOn = !!(outlines && outlines.getAttribute("aria-pressed") === "true");
        act("outlines", outlinesOn ? "Hide outlines" : "Show outlines", function () { hideOverlaysForCanvas(); clickButton("ss-zoom-bounds"); },
            { icon: "frame", keywords: "toggle outlines bounds borders boxes edges", disabled: !m || !outlines });
        act("fit", "Zoom to fit", function () { hideOverlaysForCanvas(); clickButton("ss-zoom-fit"); },
            { icon: "fit_content", shortcut: "Shift+1", keywords: "zoom fit view whole canvas", disabled: !m || buttonOff("ss-zoom-fit") });
        act("zoom100", "Zoom to 100%", function () { hideOverlaysForCanvas(); clickButton("ss-zoom-value"); },
            { icon: "search", shortcut: "Ctrl+0", keywords: "actual size reset zoom", disabled: !m || buttonOff("ss-zoom-value") });
        if (E && E.canvasSnap) {
            var snapOn = !!E.canvasSnap();
            act("snap", snapOn ? "Turn snapping off" : "Turn snapping on", function () {
                hideOverlaysForCanvas();
                E.canvasSnap(!snapOn);
                focusCanvas();
            }, { iconHtml: buttonIcon("ss-zoom-snap"), icon: "frame", detail: "Canvas", keywords: "snap snapping guides align grid magnet smart edges centre center",
                disabled: !m, reason: "Open a template first" });
        }
        if (m && window.SporePhoneAreas && window.SporePhoneAreas.tall()) {
            var phoneOn = window.SporePhoneAreas.on();
            act("phone-areas", phoneOn ? "Hide phone areas" : "Show phone areas", function () {
                hideOverlaysForCanvas();
                window.SporePhoneAreas.set(!phoneOn);
                focusCanvas();
            }, { iconHtml: buttonIcon("ss-zoom-phone"), icon: "frame", detail: "Canvas", keywords: "vertical portrait safe area tiktok shorts reels phone cover shade" });
        }
        if (E && E.canvasHand) {
            var handOn = !!E.canvasHand();
            act("hand", handOn ? "Stop panning (Hand tool off)" : "Hand tool: drag to pan the canvas", function () {
                hideOverlaysForCanvas();
                E.canvasHand(!handOn);
                focusCanvas();
            }, { iconHtml: buttonIcon("ss-zoom-hand"), icon: "move", shortcut: "H", detail: "Canvas", keywords: "hand pan grab move scroll drag view canvas",
                disabled: !m, reason: "Open a template first" });
        }
        act("settings", "Template settings", function () { openSettingsAt("general"); },
            { icon: "gear", keywords: "options canvas size timing", disabled: !m, reason: "Open a template first" });
        act("scale", "Scale template", function () { hideOverlaysForCanvas(); if (E && E.openScaleDialog) { E.openScaleDialog(); } },
            { icon: "fit_content", keywords: "scale size bigger smaller grow shrink enlarge everything all blocks resize percent",
                disabled: !(m && !legacy && m.elements && m.elements.length && E && E.openScaleDialog),
                reason: legacy ? "Only Spore Studio templates can be scaled" : (m ? "Add a block first" : "Open a template first") });
        act("new", "New template", function () { clickButton("ss-btn-create"); },
            { icon: "plus", keywords: "create add make" });
        act("duplicate", "Duplicate template", function () { if (E && E.duplicateTemplate) { E.duplicateTemplate(); } },
            { icon: "copy", keywords: "copy clone", disabled: !(m && !legacy && E && E.duplicateTemplate),
                reason: legacy ? "Only Spore Studio templates can be copied here" : "Open a template first" });
        act("rename", "Rename template", function () { if (E && E.renameTemplate) { E.renameTemplate(m.template_name); } },
            { icon: "type", keywords: "name title call", disabled: !(m && !legacy && E && E.renameTemplate),
                reason: legacy ? "Rename a legacy template in Source Settings" : "Open a template first" });
        act("obs", "Add to OBS", function () { if (E && E.addToObs) { E.addToObs(); } },
            { icon: "scenes", keywords: "obs browser source stream scene live show", disabled: !(m && E && E.addToObs), reason: "Open a template first" });
        act("versions", "Earlier versions", function () { openSettingsAt("versions"); },
            { icon: "clock", keywords: "history restore go back old version backup undo save", disabled: !m, reason: "Open a template first" });
        act("home", homeVisible() ? "Back to the editor" : "All templates", function () {
            if (!S) { return; }
            if (homeVisible()) { hideHomeIfOpen(); } else { S.showHome(); }
        }, { icon: homeVisible() ? "chevron_left" : "grid", keywords: "home list browse open templates" });
        act("reload", "Reload from disk", function () { clickButton("ss-btn-reload"); },
            { icon: "refresh", keywords: "refresh restart" });
        act("tour", "Take the tour", function () { clickButton("ss-btn-tour"); },
            { icon: "compass", keywords: "walkthrough guide intro learn" });
        askAction(act);
        act("help", "Open help", function () { if (S && S.openHelp) { S.openHelp(); } },
            { icon: "question", shortcut: "F1", keywords: "docs manual how" });
        act("scenes", "Switch to Scenes", function () {
            hideHomeIfOpen();
            var rail = $('.ss-rail__item[data-rail="scenes"]');
            if (rail) { rail.click(); } else { clickButton("ss-mode-containers"); }
            if (mode() === "containers") { focusModeLanding(); }
        }, { icon: "scenes", keywords: "containers combine overlays mode" });
        [["add", "Show the Add panel", "plus", "blocks insert"], ["layers", "Show layers", "layers", "outline elements list order"],
            ["media", "Show media", "image", "assets files images sounds upload"]].forEach(function (p) {
            act("panel-" + p[0], p[1], function () { hideOverlaysForCanvas(); if (S && S.openPanel && S.openPanel(p[0])) { focusPanel(p[0]); } },
                { icon: p[2], keywords: "panel " + p[3], disabled: !m && p[0] !== "add" });
        });
        act("delete", "Delete template", function () { clickButton("ss-btn-delete"); },
            { icon: "trash", danger: true, keywords: "remove trash", disabled: buttonOff("ss-btn-delete"), reason: reasonOf("ss-btn-delete") });

        if (m && !legacy && E && E.selectAll) {
            act("select-all", "Select all blocks", function () { hideOverlaysForCanvas(); E.selectAll(); focusCanvas(); },
                { icon: "layers", shortcut: "Ctrl+A", keywords: "select everything all blocks elements multiple several",
                    disabled: atHome || !(m.elements && m.elements.length), reason: atHome ? "Go back to the editor first" : "Add a block first" });
        }

        if (m && !legacy && E && E.canPaste && E.canPaste()) {
            act("paste", "Paste blocks", function () { hideOverlaysForCanvas(); E.pasteBlocks(); focusCanvas(); },
                { icon: "plus", shortcut: "Ctrl+V", keywords: "paste clipboard insert copied block", disabled: atHome, reason: "Go back to the editor first" });
        }

        /* The selected element. */
        var sel = E && E.selectedElement ? E.selectedElement() : null;
        var several = E && E.selectedIds ? E.selectedIds().length : 0;
        if (sel && !legacy && E.align && E.canAlign()) {
            [["left", "left"], ["center", "center"], ["right", "right"], ["top", "top"], ["middle", "middle"], ["bottom", "bottom"]].forEach(function (a) {
                act("align-" + a[0], "Align " + a[1], function () { hideOverlaysForCanvas(); E.align(a[0]); focusCanvas(); },
                    { icon: "move", detail: several > 1 ? "The selected blocks with each other" : "Design › Position",
                        keywords: "align line up position edge " + a[0] + (a[0] === "middle" || a[0] === "center" ? " centre center" : ""), boost: 1 });
            });
            if (several > 2) {
                act("distribute-x", "Distribute sideways", function () { hideOverlaysForCanvas(); E.distribute("x"); focusCanvas(); },
                    { icon: "move", detail: "The selected blocks", keywords: "distribute space evenly horizontal gap", boost: 1 });
                act("distribute-y", "Distribute up and down", function () { hideOverlaysForCanvas(); E.distribute("y"); focusCanvas(); },
                    { icon: "move", detail: "The selected blocks", keywords: "distribute space evenly vertical gap", boost: 1 });
            }
        }
        if (several > 1) {
            act("sel-duplicate", "Duplicate " + several + " blocks", function () { hideOverlaysForCanvas(); E.duplicateSelected(); },
                { icon: "copy", shortcut: "Ctrl+D", keywords: "copy clone element", boost: 3 });
            act("sel-delete", "Delete " + several + " blocks", function () { hideOverlaysForCanvas(); E.deleteSelected(); },
                { icon: "trash", danger: true, shortcut: "Del", keywords: "remove element", boost: 3 });
            layerItems(sel, several + " blocks", true).forEach(function (it) { items.push(it); });
        } else if (sel) {
            var name = elementName(sel);
            /* About the selected block: these win ties with general actions ("hide", "delete"). */
            act("sel-animate", "Animate " + quote(name), function () { openSection("Animations", "motion"); if (S) { S.showInspectorTab("motion"); } },
                { icon: "sparkles", detail: "Motion tab", keywords: "animation entrance exit motion", boost: 3 });
            /* One way to the block's rules (it was also a "Rules" settings row that focused elsewhere). */
            act("sel-behavior", "Rules: make " + quote(name) + " react to events", function () {
                hideOverlaysForCanvas();
                if (E && E.openRules && E.openRules()) { return; }
                if (S && S.showInspectorTab("behavior")) { focusActiveTab(); }
            }, { icon: "zap", detail: name + " › Behavior", keywords: "rules behavior bindings when event trigger react live data feed data feeds recipes",
                disabled: legacy, reason: "A legacy template's rules are written in its own HTML file", boost: 3 });
            act("sel-new-rule", "New rule…", function () {
                hideOverlaysForCanvas();
                // The Behavior tab's + New rule takes focus first, so closing the rule window lands there.
                if (E.openRules) { E.openRules(); }
                else if (S && S.showInspectorTab) { S.showInspectorTab("behavior"); }
                if (E.newRule) { E.newRule(); }
            }, { icon: "plus", detail: name + " › Behavior", keywords: "add rule react when event trigger live data feed stream deck twitch",
                disabled: legacy || !E.newRule, reason: "Legacy templates can't take new rules", boost: 2 });
            act("sel-duplicate", "Duplicate " + quote(name), function () { hideOverlaysForCanvas(); if (E.duplicateSelected) { E.duplicateSelected(); } },
                { icon: "copy", shortcut: "Ctrl+D", keywords: "copy clone element", disabled: legacy, boost: 3 });
            act("sel-delete", "Delete " + quote(name), function () { hideOverlaysForCanvas(); if (E.deleteSelected) { E.deleteSelected(); } },
                { icon: "trash", danger: true, shortcut: "Del", keywords: "remove element", disabled: legacy, boost: 3 });
            layerItems(sel, name).forEach(function (it) { items.push(it); });
        } else if (m && !legacy) {
            /* Rules (and what was Live data) belong to a block: with none selected, say so and
               open Layers to pick one, instead of finding nothing. */
            var hasBlocks = !!(m.elements && m.elements.length);
            act("rules-pick", "Rules: pick a block first", function () {
                hideOverlaysForCanvas();
                if (hasBlocks && S && S.openPanel && S.openPanel("layers")) { focusPanel("layers"); }
                else if (S && S.openPanel && S.openPanel("add")) { focusPanel("add"); }
                if (E && E.notify) {
                    E.notify({ type: "info", title: "Pick a block for its rules", dedupe: "cmdk_rules_pick",
                        message: hasBlocks
                            ? "Rules belong to a block. Select one in Layers or on the canvas, then open its Behavior tab."
                            : "Rules belong to a block. Add one first, then open its Behavior tab." });
                }
            }, { icon: "zap", detail: hasBlocks ? "Select a block, then Behavior" : "Add a block, then Behavior",
                keywords: "rules new rule behavior react events when trigger live data feed data feeds recipes bindings stream deck twitch",
                boost: 1 });
        }

        /* Elements on the canvas. */
        var labelOf = function (t) { return E && E.blockLabel ? E.blockLabel(t) : t; };
        ((m && m.elements) || []).forEach(function (e) {
            if (!e || !e.id) { return; }
            var kind = labelOf(e.type);
            /* "Text · “Subs = …”", the layer group only when it says more than the type does. */
            var group = String(e.category || "").trim();
            var shows = e.props && typeof e.props.text === "string" ? e.props.text : "";
            /* Counters keep a format ("{value}/{max}"): show the numbers, as the canvas and home do. */
            var H = window.SporeStudioHome;
            if (shows && e.counter && H && H.shownText) { shows = H.shownText(shows, e.counter); }
            shows = shows.replace(/\s+/g, " ").trim();
            var detail = kind + (shows ? " · " + quote(shows.length > 28 ? shows.slice(0, 27) + "…" : shows) : "") +
                (group && group.toLowerCase() !== String(kind).toLowerCase() ? " · " + group : "") +
                (sel && sel.id === e.id ? " · selected" : "");
            items.push({
                id: "element:" + e.id, section: "elements", label: elementName(e), html: null,
                detail: detail,
                keywords: e.type.replace(/_/g, " ") + " " + group + " " + shows.slice(0, 80), iconHtml: typeIcon(e.type), rememberAs: null,
                run: function () { hideOverlaysForCanvas(); if (E && E.selectElement) { E.selectElement(e.id); } }
            });
        });

        /* Blocks to add. */
        blockList().forEach(function (b) {
            items.push({
                id: "block:" + b.type, section: "blocks", label: b.label, detail: b.desc || b.group,
                keywords: b.type.replace(/_/g, " ") + " " + b.group + " " + b.words, iconHtml: typeIcon(b.type),
                disabled: !m || legacy, reason: legacy ? "Legacy templates can't take new blocks" : "Open a template first",
                run: function () { addBlock(b.type); }
            });
        });

        /* Settings: the selected element's inspector sections, then Template settings. */
        if (sel) {
            var name2 = elementName(sel);
            [["ss-properties-host", "design", "Design"], ["ss-motion-host", "motion", "Motion"]].forEach(function (h) {
                var host = byId(h[0]);
                if (!host) { return; }
                $$("summary.ss-collapse__summary", host).forEach(function (s) {
                    var key = s.getAttribute("data-section") || "";
                    var titleNode = $(".ss-collapse__title", s);
                    var title = (titleNode ? titleNode.textContent : key).trim();
                    if (!key || !title) { return; }
                    items.push({
                        id: "section:" + key, section: "settings", label: title, detail: name2 + " › " + h[2],
                        keywords: h[2] + " section", icon: "sliders",
                        run: function () { openSection(key, h[1]); }
                    });
                });
            });
            /* Ready-made rules for the selected block, searchable by name and what they do. */
            (E && E.ruleRecipes ? E.ruleRecipes() : []).forEach(function (r) {
                items.push({ id: "recipe:" + r.id, section: "recipes", label: r.label, detail: (r.description || "Rule recipe") + " · " + name2,
                    keywords: "recipe rule preset quick start live data feed " + (r.description || ""), icon: r.icon || "sparkles",
                    rememberAs: null,
                    run: function () {
                        hideOverlaysForCanvas();
                        // + New rule takes focus first, so closing the rule window lands on the Behavior tab.
                        if (E.openRules) { E.openRules(); }
                        else if (S && S.showInspectorTab) { S.showInspectorTab("behavior"); }
                        if (E.startRuleRecipe) { E.startRuleRecipe(r.id); }
                    } });
            });
            fieldItems(name2).forEach(function (it) { items.push(it); });
        }
        $$(".ss-sheet__navitem[data-section]").forEach(function (nav) {
            var section = nav.getAttribute("data-section");
            var text = sheetLabel(section);
            if (!section || !text) { return; }
            items.push({ id: "sheet:" + section, section: "settings", label: text, detail: "Template settings",
                keywords: "template settings " + section, icon: "gear", disabled: !m, reason: "Open a template first",
                run: function () { openSettingsAt(section); } });
        });
        SHEET_FIELDS.forEach(function (f) {
            var where = sheetLabel(f[0]);
            if (!where) { return; }
            items.push({ id: "field:" + f[0] + ":" + f[1], section: "settings", label: f[1], detail: "Template settings › " + where,
                keywords: f[2], icon: "sliders", disabled: !m, reason: "Open a template first",
                run: function () { openSettingsAt(f[0], f[3]); } });
        });

        templatesItems(items);
        return items;
    }

    function templatesItems(items) {
        var E = editor();
        var current = model() ? model().template_name : "";
        var lists = E && E.templates ? E.templates() : { spore: [], legacy: [] };
        /* The scene library's word (Alert / Overlay, from SporeStudioShell.templateKind) once it is known. */
        var C = window.MycelianContainerEditor;
        function detailOf(name, legacy) {
            if (legacy) { return "Legacy template"; }
            var word = C && C.kindWord ? C.kindWord(name) : "";
            return word === "Alert" || word === "Overlay" ? word + " template" : "Spore template";
        }
        function push(name, legacy) {
            if (name === current && mode() === "templates") { return; }
            var detail = detailOf(name, legacy);
            items.push({
                id: "template:" + name, section: "templates", label: name,
                detail: detail, keywords: "open template switch " + detail.toLowerCase(),
                icon: legacy ? "code" : "file",
                run: function () {
                    leaveScenesThen(function () {
                        hideHomeIfOpen();
                        if (E && E.openTemplate) { E.openTemplate(name); }
                    });
                }
            });
        }
        (lists.spore || []).forEach(function (n) { push(n, false); });
        (lists.legacy || []).forEach(function (n) { push(n, true); });
    }

    function sceneItems() {
        var S = shell();
        var items = [];
        function act(id, label, run, extra) {
            var item = { id: "scene-action:" + id, section: "actions", label: label, run: run, icon: "zap" };
            for (var k in extra || {}) { item[k] = extra[k]; }
            items.push(item);
        }
        function viaButton(id, buttonId, label, iconName, extra) {
            var e = { icon: iconName, disabled: buttonOff(buttonId), reason: reasonOf(buttonId) };
            for (var k in extra || {}) { e[k] = extra[k]; }
            act(id, label, function () { clickButton(buttonId); }, e);
        }
        viaButton("save", "mc-btn-save", "Save scene", "check", { shortcut: "Ctrl+S", keywords: "store write keep", reason: "Open a scene first" });
        viaButton("preview", "mc-btn-preview", "Preview scene", "play", { keywords: "browser test live", reason: "Open a scene first" });
        var atHome = homeVisible();
        viaButton("undo", "mc-btn-undo", "Undo", "undo", { shortcut: "Ctrl+Z", disabled: atHome || buttonOff("mc-btn-undo"),
            reason: atHome ? "Go back to the editor first" : "Nothing to undo" });
        viaButton("redo", "mc-btn-redo", "Redo", "redo", { shortcut: "Ctrl+Shift+Z", disabled: atHome || buttonOff("mc-btn-redo"),
            reason: atHome ? "Go back to the editor first" : "Nothing to redo" });
        viaButton("new", "mc-btn-create", "New scene", "plus", { keywords: "create container add" });
        viaButton("duplicate", "mc-btn-duplicate", "Duplicate scene", "copy", { keywords: "copy clone container", reason: "Open a scene first" });
        viaButton("obs", "mc-btn-obs", "Add to OBS", "scenes", { keywords: "browser source stream address url", reason: "Open a scene first" });
        /* The bottom bar's pretend-size segment (its hidden list is only kept in step with it). */
        var simButtons = $$("#mc-simulate-seg [data-sim]");
        var simOff = !simButtons.length || simButtons.every(function (b) { return b.disabled; });
        var simLabelNode = byId("mc-simulate-label");
        var simLabel = String((simLabelNode && simLabelNode.textContent) || "Pretend content is").replace(/\s+/g, " ").trim();
        var simWhy = "Only for boxes set to “Fits its content” (pick it under Sizing)";
        act("simulate", simLabel + "…", function () {
            var on = $$("#mc-simulate-seg [data-sim]").filter(function (b) { return !b.disabled; });
            var target = on.filter(function (b) { return b.getAttribute("aria-checked") === "true"; })[0] || on[0];
            if (target) { try { target.focus(); } catch (err) { /* old engines */ } }
        }, { icon: "beaker", keywords: "simulate pretend placeholder content sizes test fits",
            disabled: simOff, reason: simWhy });
        simButtons.forEach(function (b) {
            var value = b.getAttribute("data-sim");
            if (b.getAttribute("aria-checked") === "true") { return; }
            var text = String(b.textContent || value).trim();
            act("simulate-" + value, simLabel + ": " + text, function () {
                var now = $('#mc-simulate-seg [data-sim="' + value + '"]');
                if (now && !now.disabled) { now.click(); try { now.focus(); } catch (err) { /* old engines */ } }
            }, { icon: "beaker", detail: "Pretend sizes", keywords: "simulate pretend content sizes " + value, disabled: simOff, reason: simWhy });
        });
        var ph = byId("mc-btn-placeholders");
        var phOn = !!(ph && (ph.classList.contains("is-on") || ph.getAttribute("aria-pressed") === "true"));
        viaButton("placeholders", "mc-btn-placeholders", phOn ? "Show live previews" : "Show template names instead of previews", "box",
            { keywords: "placeholders toggle names previews" });
        act("templates", "Switch to Templates", function () { leaveScenesThen(focusModeLanding); },
            { icon: "layers", keywords: "templates editor mode leave scenes" });
        viaButton("reload", "ss-btn-reload", "Reload from disk", "refresh", { keywords: "refresh restart" });
        act("tour", "Take the tour", function () { clickButton("ss-btn-tour"); }, { icon: "compass", keywords: "walkthrough guide intro" });
        askAction(act);
        act("help", "Open help", function () { if (S && S.openHelp) { S.openHelp(); } }, { icon: "question", shortcut: "F1", keywords: "docs manual" });
        viaButton("delete", "mc-btn-delete", "Delete scene", "trash", { danger: true, keywords: "remove container", reason: "Open a scene first" });

        sceneBoxItems(items);

        var sel = byId("mc-container-select");
        var current = sel ? sel.value : "";
        $$("option", sel || document.createElement("select")).forEach(function (opt) {
            if (!opt.value || opt.value === current) { return; }
            var text = String(opt.textContent || opt.value).trim();
            var m = /^(.*?)\s+(\/\S*)$/.exec(text);
            items.push({
                id: "scene:" + opt.value, section: "scenes", label: m ? m[1] : text, detail: m ? m[2] : "/" + opt.value,
                keywords: "open scene switch container", icon: "scenes",
                run: function () {
                    sel.value = opt.value;
                    sel.dispatchEvent(new Event("change", { bubbles: true }));
                }
            });
        });
        templatesItems(items);
        return items;
    }

    /* The boxes in the open scene (jump to one), its settings and the selected box's sections. */
    function sceneBoxItems(items) {
        var C = window.MycelianContainerEditor;
        if (!C || !C.boxes) { return; }
        var boxes = C.boxes();
        if (!boxes) { return; }    /* no scene open */
        var selected = null;
        boxes.forEach(function (b) {
            if (b.selected) { selected = b; }
            items.push({
                id: "box:" + b.id, section: "boxes", label: b.name, rememberAs: null,
                detail: (b.sizing ? b.sizing : "Box") + (b.selected ? " · selected" : ""),
                keywords: "box template " + (b.sizing || ""), icon: "box",
                run: function () { C.selectBox(b.id); }
            });
        });
        SCENE_SECTIONS.forEach(function (sec) {
            items.push({
                id: "scene-section:" + sec[0], section: "settings", label: sec[1], detail: "Scene settings",
                keywords: "scene settings " + sec[2], icon: "gear",
                run: function () { C.openSection(sec[0]); }
            });
        });
        SCENE_FIELDS.forEach(function (f) {
            var where = SCENE_SECTIONS.filter(function (sec) { return sec[0] === f[0]; })[0];
            items.push({
                id: "scene-field:" + f[0] + ":" + f[1], section: "settings", label: f[1],
                detail: "Scene settings › " + (where ? where[1] : f[0]), keywords: f[2], icon: "sliders",
                run: function () { C.openSection(f[0], f[3]); }
            });
        });
        if (!selected) { return; }
        $$("#mc-inspector-host details[data-mc-section]").forEach(function (d) {
            var key = d.getAttribute("data-mc-section");
            var titleNode = $(".ss-collapse__title", d);
            var title = titleNode ? titleNode.textContent.trim() : "";
            if (!key || !title) { return; }
            items.push({
                id: "box-section:" + key, section: "settings", label: title, detail: selected.name + " › Box settings",
                keywords: "box settings section", icon: "sliders",
                run: function () { C.openSection(key); }
            });
        });
    }

    function collect() {
        return mode() === "containers" ? sceneItems() : templateItems();
    }

    /* ------------------------------------------------------------ filtering */

    function askAction(act) {
        if (!window.SporeGuideRunner) { return; }
        act("ask", "How do I…?", function () { window.SporeGuideRunner.ask(); },
            { icon: "question", keywords: "guide walkthrough learn show me help build step tutorial" });
    }

    /*
     * Guides that answer what was typed ("how can i make a sub goal"). They are matched as a
     * question, not word by word. When nothing else matches either (alone), a question still
     * lists the closest ones.
     */
    function guideRows(q, alone) {
        var runner = window.SporeGuideRunner;
        if (!runner || !window.SporeGuides) { return []; }
        var found = window.SporeGuides.match(q);
        var asking = /^(how|why|what|where|can|help)\b|\?$/i.test(q);
        if (found.empty || !(found.sure || (asking && alone))) { return []; }
        return found.results.slice(0, 4).map(function (r, i) {
            return { ranges: [], strong: true, score: (asking ? 500 : 4) - i, item: { id: "guide:" + r.guide.id, section: "guides",
                label: r.guide.question, detail: found.sure ? r.guide.about : "Closest guide", icon: r.guide.icon, rememberAs: null,
                run: function () { runner.ask({ id: r.guide.id, answers: r.answers }); } } };
        });
    }

    /* Sections in order; with a query the sections with the best match come first. */
    function arrange(items, query) {
        var q = String(query || "").trim();
        var groups = {};
        var used = {};
        if (!q) {
            var recent = readRecent();
            var byKey = {};
            items.forEach(function (it) { byKey[it.id] = it; });
            groups.recent = [];
            recent.forEach(function (id) {
                var it = byKey[id];
                if (it && !it.disabled && !used[id]) { used[id] = true; groups.recent.push({ item: it, ranges: [] }); }
            });
            items.forEach(function (it) {
                if (used[it.id]) { return; }
                (groups[it.section] = groups[it.section] || []).push({ item: it, ranges: [] });
            });
            return SECTION_ORDER.filter(function (s) { return groups[s] && groups[s].length; })
                .map(function (s) { return { section: s, rows: groups[s] }; });
        }
        var recentIds = readRecent();
        var scored = [];
        items.forEach(function (it) {
            var m = matchItem(it, q);
            if (!m) { return; }
            var bonus = recentIds.indexOf(it.id) >= 0 ? 8 - recentIds.indexOf(it.id) : 0;
            scored.push({ item: it, ranges: m.ranges, strong: m.strong, score: m.score + bonus + (it.boost || 0) - (it.disabled ? 15 : 0) });
        });
        scored = scored.concat(guideRows(q, !scored.length));
        scored.forEach(function (row) { (groups[row.item.section] = groups[row.item.section] || []).push(row); });
        var out = [];
        Object.keys(groups).forEach(function (s) {
            var rows = groups[s].sort(function (a, b) { return b.score - a.score; }).slice(0, PER_SECTION);
            out.push({ section: s, rows: rows, best: rows[0].score });
        });
        out.sort(function (a, b) {
            if (Math.abs(b.best - a.best) > 0.01) { return b.best - a.best; }
            return SECTION_ORDER.indexOf(a.section) - SECTION_ORDER.indexOf(b.section);
        });
        return out;
    }

    /* ------------------------------------------------------------ the dialog */

    function build() {
        var overlay = el("div", "ss-create-overlay ss-pal-overlay");
        var box = el("div", "ss-pal");
        box.setAttribute("role", "dialog");
        box.setAttribute("aria-modal", "true");
        box.setAttribute("aria-label", "Search or jump to");
        var head = el("div", "ss-pal__head");
        var searchIcon = el("span", "ss-pal__searchicon");
        searchIcon.innerHTML = icon("search");
        head.appendChild(searchIcon);
        var input = el("input", "ss-pal__input");
        input.type = "text";
        input.id = "ss-pal-input";
        input.autocomplete = "off";
        input.spellcheck = false;
        input.placeholder = mode() === "containers" ? "Search scene actions, boxes, settings and templates…"
            : "Search actions, blocks, elements, settings and templates…";
        input.setAttribute("role", "combobox");
        input.setAttribute("aria-expanded", "true");
        input.setAttribute("aria-controls", "ss-pal-list");
        input.setAttribute("aria-autocomplete", "list");
        input.setAttribute("aria-label", "Search or jump to");
        head.appendChild(input);
        var esc = el("kbd", "ss-pal__esc", "Esc");
        esc.setAttribute("aria-hidden", "true");
        head.appendChild(esc);
        box.appendChild(head);
        var list = el("div", "ss-pal__list");
        list.id = "ss-pal-list";
        list.setAttribute("role", "listbox");
        list.setAttribute("aria-label", "Results");
        box.appendChild(list);
        var status = el("div", "ss-pal__status");
        status.setAttribute("role", "status");
        status.setAttribute("aria-live", "polite");
        box.appendChild(status);
        var foot = el("div", "ss-pal__foot");
        foot.innerHTML = '<span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>↵</kbd> run</span><span><kbd>Esc</kbd> close</span>';
        /* Why Enter did nothing (the row can't run now, or nothing matched closely enough). */
        var note = el("span", "ss-pal__note");
        note.id = "ss-pal-note";
        foot.appendChild(note);
        box.appendChild(foot);
        overlay.appendChild(box);
        return { overlay: overlay, box: box, input: input, list: list, status: status, note: note };
    }

    function render() {
        if (!pal) { return; }
        var groups = arrange(pal.items, pal.input.value);
        var list = pal.list;
        list.innerHTML = "";
        pal.rows = [];
        var seq = 0;
        groups.forEach(function (g) {
            var group = el("div", "ss-pal__group");
            group.setAttribute("role", "group");
            var title = el("div", "ss-pal__section", SECTION_TITLES[g.section] || g.section);
            title.id = "ss-pal-sec-" + g.section;
            title.setAttribute("role", "presentation");
            group.setAttribute("aria-labelledby", title.id);
            group.appendChild(title);
            g.rows.forEach(function (row) {
                var it = row.item;
                var opt = el("div", "ss-pal__item" + (it.danger ? " is-danger" : "") + (it.disabled ? " is-disabled" : ""));
                opt.id = "ss-pal-opt-" + (seq++);
                opt.setAttribute("role", "option");
                opt.setAttribute("aria-selected", "false");
                if (it.disabled) { opt.setAttribute("aria-disabled", "true"); }
                var ic = el("span", "ss-pal__icon");
                ic.innerHTML = it.iconHtml || icon(it.icon || "zap");
                opt.appendChild(ic);
                var text = el("span", "ss-pal__text");
                var label = el("span", "ss-pal__label");
                label.appendChild(highlighted(it.label, row.ranges));
                text.appendChild(label);
                var detailText = it.disabled && it.reason ? it.reason : it.detail;
                if (detailText) { text.appendChild(el("span", "ss-pal__detail", detailText)); }
                opt.appendChild(text);
                if (it.shortcut) { opt.appendChild(el("kbd", "ss-pal__kbd", keys(it.shortcut))); }
                opt.addEventListener("mousemove", function () {
                    var at = pal ? pal.rows.indexOf(opt) : -1;
                    if (at >= 0 && at !== pal.active && !it.disabled) { setActive(at, false); }
                });
                opt.addEventListener("mousedown", function (ev) { ev.preventDefault(); });   /* keep focus in the input */
                opt.addEventListener("click", function () {
                    var at = pal ? pal.rows.indexOf(opt) : -1;
                    if (at >= 0) { runAt(at); }
                });
                opt.__ssItem = it;
                opt.__ssStrong = row.strong !== false;
                group.appendChild(opt);
                pal.rows.push(opt);
            });
            list.appendChild(group);
        });
        if (!pal.rows.length) {
            var none = el("div", "ss-pal__empty");
            none.appendChild(el("b", "", "Nothing matches “" + pal.input.value.trim() + "”"));
            none.appendChild(el("span", "", "Try a shorter word, like “text”, “save” or “size”."));
            list.appendChild(none);
        }
        pal.status.textContent = pal.rows.length ? pal.rows.length + (pal.rows.length === 1 ? " result" : " results") : "No results";
        setNote("");
        /*
         * With a query the best row is the active one, even when it can't run now (Enter then
         * says why instead of running a worse match). A row that only letter-matched is never
         * picked for you: arrows pick it.
         */
        var first = firstEnabled(0, 1);
        if (pal.input.value.trim()) {
            first = pal.rows.length && pal.rows[0].__ssStrong ? 0 : -1;
            if (first < 0 && pal.rows.length) { setNote("No close match. Use ↓ to pick one."); }
        }
        setActive(first, true);
    }

    function setNote(text, warn) {
        if (!pal || !pal.note) { return; }
        pal.note.textContent = text || "";
        pal.note.classList.toggle("is-warn", !!warn);
    }

    function firstEnabled(from, dir) {
        if (!pal || !pal.rows.length) { return -1; }
        for (var i = 0; i < pal.rows.length; i++) {
            var at = from + i * dir;
            if (at < 0 || at >= pal.rows.length) { break; }
            if (!pal.rows[at].__ssItem.disabled) { return at; }
        }
        return -1;
    }

    function setActive(index, scroll) {
        if (!pal) { return; }
        pal.rows.forEach(function (r, i) {
            var on = i === index;
            r.classList.toggle("is-active", on);
            r.setAttribute("aria-selected", on ? "true" : "false");
        });
        pal.active = index;
        if (index >= 0 && pal.rows[index]) {
            pal.input.setAttribute("aria-activedescendant", pal.rows[index].id);
            if (scroll) {
                try { pal.rows[index].scrollIntoView({ block: "nearest" }); } catch (err) { /* old engines */ }
            }
        } else {
            pal.input.removeAttribute("aria-activedescendant");
        }
    }

    /* PageUp / PageDown: up to `steps` runnable rows on, stopping at the first or last one. */
    function moveBy(dir, steps) {
        if (!pal || !pal.rows.length) { return; }
        var at = pal.active;
        var target = -1;
        if (at < 0) { target = firstEnabled(dir > 0 ? 0 : pal.rows.length - 1, dir); steps -= 1; at = target; }
        for (var i = at + dir; steps > 0 && i >= 0 && i < pal.rows.length; i += dir) {
            if (!pal.rows[i].__ssItem.disabled) { target = i; steps -= 1; }
        }
        if (target >= 0) { setActive(target, true); }
    }

    function move(dir) {
        if (!pal || !pal.rows.length) { return; }
        var n = pal.rows.length;
        var at = pal.active;
        for (var i = 0; i < n; i++) {
            at = at < 0 ? (dir > 0 ? 0 : n - 1) : (at + dir + n) % n;
            if (!pal.rows[at].__ssItem.disabled) { setActive(at, true); return; }
        }
    }

    function runAt(index) {
        if (!pal || index < 0 || !pal.rows[index]) { return; }
        var it = pal.rows[index].__ssItem;
        if (it.disabled) {
            var why = it.reason || "Not available right now";
            setNote(it.label + ": " + why, true);
            pal.status.textContent = it.label + " isn't available. " + why;
            return;
        }
        remember(it.id);
        close();
        /* After the dialog let go of focus (it returns to where it was), so the action can move it. */
        setTimeout(function () {
            try { it.run(); } catch (err) { console.error("Command failed", it.id, err); }
        }, 0);
    }

    function onKey(ev) {
        if (!pal) { return; }
        var k = ev.key;
        if (k === "ArrowDown" || k === "ArrowUp") {
            ev.preventDefault();
            move(k === "ArrowDown" ? 1 : -1);
        } else if ((k === "Home" || k === "End") && (ev.ctrlKey || ev.metaKey || !pal.input.value)) {
            ev.preventDefault();
            setActive(k === "Home" ? firstEnabled(0, 1) : firstEnabled(pal.rows.length - 1, -1), true);
        } else if (k === "PageDown" || k === "PageUp") {
            ev.preventDefault();
            moveBy(k === "PageDown" ? 1 : -1, 6);
        } else if (k === "Enter") {
            ev.preventDefault();
            if (ev.isComposing) { return; }
            if (pal.active < 0 && pal.rows.length) { setNote("No close match. Use ↓ to pick one.", true); return; }
            runAt(pal.active);
        } else if (k === "Tab") {
            /* One field: Tab / Shift+Tab move through the results instead of leaving the dialog. */
            ev.preventDefault();
            move(ev.shiftKey ? -1 : 1);
        }
    }

    function open(opts) {
        opts = opts || {};
        if (pal) { pal.input.focus(); return; }
        var b = build();
        pal = b;
        pal.items = collect();
        pal.active = -1;
        document.body.appendChild(b.overlay);
        var U = ui();
        pal.release = U && U.wireModal ? U.wireModal(b.overlay, close) : null;
        b.input.addEventListener("input", render);
        b.input.addEventListener("keydown", onKey);
        if (opts.query) { b.input.value = opts.query; }
        render();
        try { b.input.focus(); } catch (err) { /* not attached */ }
        var cmdk = byId("ss-cmdk-open");
        if (cmdk) { cmdk.setAttribute("aria-expanded", "true"); }
    }

    function close() {
        if (!pal) { return; }
        var p = pal;
        pal = null;
        if (p.overlay.parentNode) { p.overlay.parentNode.removeChild(p.overlay); }
        var cmdk = byId("ss-cmdk-open");
        if (cmdk) { cmdk.setAttribute("aria-expanded", "false"); }
        if (p.release) { p.release(); }
    }

    function isOpen() { return !!pal; }

    /* ------------------------------------------------------------ the shortcut */

    function jsDialogOpen() {
        var api = window.SporeJsEditor;
        if (api && typeof api.isOpen === "function") { return !!api.isOpen(); }
        var d = byId("ss-js-dialog");
        return !!(d && !d.hidden);
    }

    /* A dialog other than Template settings (or the palette itself), the tour, or the big code editor. */
    function blocked() {
        var U = ui();
        if (document.body && document.body.classList.contains("ss-tour-running")) { return true; }
        if (jsDialogOpen()) { return true; }
        if (U && U.modalOpen && U.modalOpen()) {
            var S = shell();
            var onlySheet = S && S.settingsOpen && S.settingsOpen() && U.modalDepth && U.modalDepth() === 1 &&
                U.topModalOverlay && U.topModalOverlay() === byId("ss-settings");
            if (!onlySheet) { return true; }
        }
        return false;
    }

    /* Ctrl/⌘ + K by the letter, or by the key's place when the layout has no Latin letters. */
    function isPaletteKey(ev) {
        if (!(ev.metaKey || ev.ctrlKey) || ev.altKey || ev.shiftKey) { return false; }
        var key = String(ev.key || "");
        if (key.length === 1 && key.charCodeAt(0) < 128) { return key.toLowerCase() === "k"; }
        return ev.code === "KeyK";
    }

    function isSaveKey(ev) {
        if (!(ev.metaKey || ev.ctrlKey) || ev.altKey) { return false; }
        var key = String(ev.key || "");
        if (key.length === 1 && key.charCodeAt(0) < 128) { return key.toLowerCase() === "s"; }
        return ev.code === "KeyS";
    }

    function onGlobalKey(ev) {
        /*
         * Ctrl/⌘+S while the palette is open: close it and save, like over Template settings.
         * The template editor's own handler has already passed (a dialog was open), so save here;
         * the Scenes handler comes after this one and saves itself once the palette is gone.
         */
        if (pal && isSaveKey(ev)) {
            ev.preventDefault();
            close();
            if (mode() !== "containers") { clickButton("ss-btn-save"); }
            return;
        }
        if (!isPaletteKey(ev)) { return; }
        if (pal) {
            ev.preventDefault();
            ev.stopPropagation();
            close();
            return;
        }
        if (blocked()) { return; }
        ev.preventDefault();
        ev.stopPropagation();
        var S = shell();
        if (S && S.menuOpen && S.menuOpen()) { S.closeMenu(); }
        open({ source: "keyboard" });
    }

    function onAsk(ev) {
        if (pal) { pal.input.focus(); return; }
        if (blocked()) { return; }
        open({ source: ev && ev.detail && ev.detail.source });
    }

    function init() {
        window.addEventListener("keydown", onGlobalKey, true);
        document.addEventListener("spore-studio:cmdk", onAsk);
        var cmdk = byId("ss-cmdk-open");
        if (cmdk) {
            cmdk.setAttribute("aria-haspopup", "dialog");
            cmdk.setAttribute("aria-expanded", "false");
        }
    }

    window.SporeCommandPalette = {
        open: open,
        close: close,
        isOpen: isOpen,
        _internals: { matchWord: matchWord, matchItem: matchItem, arrange: arrange, collect: collect, readRecent: readRecent,
            remember: remember, isPaletteKey: isPaletteKey, blocked: blocked, blockList: blockList, mergeRanges: mergeRanges }
    };

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
