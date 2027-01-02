/*
 * Spore Studio floating selection toolbar: a small bar above the selected canvas block.
 *
 * Text-like blocks (their style fields include a font or a font size) get font, size, colour,
 * Bold / Italic and alignment; every block gets Animate (Motion tab), React to… (Behavior tab),
 * Duplicate and ⋯ (the element menu). Several selected blocks get Duplicate and ⋯, above all of
 * them. Edits go through window.SporeStudioEditor.setElementProp,
 * the inspector field's own path, so undo, "Unsaved changes" and the inspector stay in step.
 *
 * The bar sits above the block, or below it when there is no room at the top of the visible
 * canvas, and never covers it. It hides while a block is dragged or resized, while the canvas
 * pans, in Scenes, under dialogs and menus, and when the block is scrolled out of view.
 * Loaded after editor.js; window.SporeStudioFloatbar exposes refresh() / update() / visible().
 */
(function () {
    "use strict";

    var NARROW_PX = 1366;
    var GAP = 8;          /* between the block and the bar */
    var MARGIN = 6;       /* between the bar and the edge of the visible canvas */
    var IS_MAC = /Mac|iPhone|iPad/.test((window.navigator && navigator.platform) || "");
    var TEXT_KEYS = ["font_family", "font_size", "color", "font_weight", "font_style", "text_align"];
    var ALIGNS = [
        { value: "left", label: "Align left",
          svg: '<path d="M4 6h16M4 10h10M4 14h16M4 18h10"/>' },
        { value: "center", label: "Align center",
          svg: '<path d="M4 6h16M7 10h10M4 14h16M7 18h10"/>' },
        { value: "right", label: "Align right",
          svg: '<path d="M4 6h16M10 10h10M4 14h16M10 18h10"/>' }
    ];

    var bar = null;
    var built = null;        /* what the bar's contents were built for (see signature()) */
    var parts = {};          /* controls of the current build */
    var frame = 0;
    var press = null;        /* a primary press on a canvas block: {x, y, moved} */
    var ownMenu = null;      /* the ⋯ menu opened from this bar */
    var inspectorTimer = null;
    var observer = null;
    var state = { visible: false, reason: "", side: "" };

    function $(sel, root) { return (root || document).querySelector(sel); }
    function editor() { return window.SporeStudioEditor || null; }
    function shell() { return window.SporeStudioShell || null; }
    /* After jumping to an inspector tab, the keyboard lands on its first useful control. */
    function focusInPane(hostSel, targetSel) {
        var host = document.querySelector(hostSel);
        var target = host && host.querySelector(targetSel);
        if (target && target.focus) { target.focus(); }
    }
    function ui() { return window.SporeUI || null; }
    function icon(name) { var U = ui(); return U && U.icon ? U.icon(name) : ""; }
    function svgIcon(paths) {
        return '<span class="ss-ic" aria-hidden="true"><svg viewBox="0 0 24 24">' + paths + "</svg></span>";
    }
    function shortcut(text) {
        var U = ui();
        if (U && U.shortcut) { return U.shortcut(text); }
        if (!IS_MAC) { return text; }
        return text.replace(/Ctrl\+/g, "⌘");
    }

    /* label: the accessible name; text: the tooltip (defaults to the label). */
    function tip(node, label, text) {
        if (!node) { return; }
        node.setAttribute("aria-label", label);
        text = text || label;
        if (window.SporeStudioTips && window.SporeStudioTips.bind) {
            window.SporeStudioTips.bind(node, text);
        } else {
            node.title = text;
        }
    }

    function isNarrow() { return (window.innerWidth || 0) > 0 && window.innerWidth < NARROW_PX; }

    function inScenes() {
        var r = document.getElementById("ss-root");
        return !!(r && r.classList.contains("ss-root--containers"));
    }

    function selected() {
        var E = editor();
        if (!E || !E.model || !E.model()) { return null; }
        return E.selectedElement ? E.selectedElement() : null;
    }

    /* The ids of all selected blocks when there is more than one, else null. */
    function severalIds() {
        var E = editor();
        var ids = E && E.selectedIds ? E.selectedIds() : [];
        return ids.length > 1 ? ids : null;
    }

    function cssEscape(v) {
        if (window.CSS && typeof window.CSS.escape === "function") { return window.CSS.escape(String(v)); }
        return String(v).replace(/\\/g, "\\\\").replace(/"/g, "\\\"");
    }

    function nodeFor(el) {
        var stage = document.getElementById("ss-stage");
        if (!stage || !el) { return null; }
        return stage.querySelector('.ss-element[data-spore-id="' + cssEscape(el.id) + '"]');
    }

    /* The box on screen around the selected block, or around all of them. Null without one. */
    function selectionRect(el) {
        var several = severalIds();
        var rects = (several ? several.map(function (id) { return nodeFor({ id: id }); }) : [nodeFor(el)])
            .filter(Boolean).map(function (n) { return n.getBoundingClientRect(); });
        if (!rects.length) { return null; }
        if (rects.length === 1) { return rects[0]; }
        var left = Math.min.apply(null, rects.map(function (r) { return r.left; }));
        var top = Math.min.apply(null, rects.map(function (r) { return r.top; }));
        var right = Math.max.apply(null, rects.map(function (r) { return r.right; }));
        var bottom = Math.max.apply(null, rects.map(function (r) { return r.bottom; }));
        return { left: left, top: top, right: right, bottom: bottom, width: right - left, height: bottom - top };
    }

    /* ------------------------------------------------------------------ what the block offers */

    /* The text style fields this block's inspector shows, by key ({} when it isn't text-like). */
    function textFields(el) {
        var E = editor();
        if (!el || !E || !E.propSchema) { return {}; }
        var out = {};
        E.propSchema(el.type).forEach(function (entry) {
            if (!entry || TEXT_KEYS.indexOf(entry.key) < 0 || out[entry.key]) { return; }
            if (!E.propShown || E.propShown(el, entry)) { out[entry.key] = entry; }
        });
        // A colour alone (a divider, a shape) is not text.
        if (!out.font_family && !out.font_size) { return {}; }
        return out;
    }

    function isLegacy(el) {
        var E = editor();
        return !!(E && E.isLegacy && E.isLegacy()) || !!(E && E.isLegacyElement && E.isLegacyElement(el));
    }

    function hasElementMenu() {
        var E = editor();
        var S = shell();
        return !!(E && typeof E.elementMenuItems === "function" && S && S.menu);
    }

    /* Which controls the bar shows for this block. */
    function plan(el) {
        var legacy = isLegacy(el);
        if (severalIds()) { return { several: true, text: {}, textLike: false, animate: false, react: false, duplicate: true, more: true }; }
        var fields = legacy ? {} : textFields(el);
        return {
            text: fields,
            textLike: Object.keys(fields).length > 0,
            animate: !legacy,
            react: !legacy,
            duplicate: !legacy,
            more: !legacy || hasElementMenu()
        };
    }

    /* ------------------------------------------------------------------ visibility */

    function blockingLayerOpen() {
        var U = ui();
        var S = shell();
        if (U && U.modalOpen && U.modalOpen()) { return true; }
        if (window.SporeJsEditor && typeof window.SporeJsEditor.isOpen === "function" && window.SporeJsEditor.isOpen()) { return true; }
        if (S && S.settingsOpen && S.settingsOpen()) { return true; }
        if (S && S.homeVisible && S.homeVisible()) { return true; }
        var preview = document.getElementById("ss-preview-dialog");
        if (preview && !preview.hidden) { return true; }
        // A menu from somewhere else (a layer's or block's context menu); the bar's own ⋯ menu keeps it.
        if (S && S.menuOpen && S.menuOpen() && !(ownMenu && ownMenu.node && ownMenu.node.isConnected)) { return true; }
        return false;
    }

    function interacting() {
        if (window.SporeRotateTool && window.SporeRotateTool.turning()) { return true; }
        if (press && press.moved) { return true; }
        var wrap = document.getElementById("ss-canvas-wrap");
        if (wrap && (wrap.classList.contains("ss-canvas-wrap--panning") ||
                wrap.classList.contains("ss-canvas-wrap--resizing"))) { return true; }
        return !!document.querySelector("#ss-stage .ss-element--dragging, #ss-stage .ss-element--resizing, " +
            "#ss-stage.ss-stage--resizing, #ss-stage.ss-stage--dragging");
    }

    /* Why the bar is hidden right now, or "" when it shows. */
    function hiddenReason(el) {
        if (!el) { return "no-selection"; }
        if (inScenes()) { return "scenes"; }
        if (blockingLayerOpen()) { return "blocked"; }
        if (interacting()) { return "interacting"; }
        return "";
    }

    /* The part of the canvas panel you can see: inside the scroll area, above the zoom bar and
       right of a floating side panel. Viewport coordinates. */
    function visibleArea() {
        var wrap = document.getElementById("ss-canvas-wrap");
        if (!wrap) { return null; }
        var wr = wrap.getBoundingClientRect();
        var left = wr.left + (wrap.clientLeft || 0);
        var top = wr.top + (wrap.clientTop || 0);
        var area = {
            left: left,
            top: top,
            right: left + (wrap.clientWidth || wr.width),
            bottom: top + (wrap.clientHeight || wr.height)
        };
        var zoom = document.getElementById("ss-zoom-bar");
        if (zoom && !zoom.hidden) {
            var zr = zoom.getBoundingClientRect();
            if (zr.height > 0 && zr.top > area.top) { area.bottom = Math.min(area.bottom, zr.top); }
        }
        var root = document.getElementById("ss-root");
        var panel = document.getElementById("ss-panel-host");
        if (root && panel && root.classList.contains("ss-root--narrow") &&
                !root.classList.contains("ss-root--panel-collapsed")) {
            var pr = panel.getBoundingClientRect();
            if (pr.width > 0 && pr.right > area.left) { area.left = Math.max(area.left, pr.right); }
        }
        if (area.right - area.left <= 0 || area.bottom - area.top <= 0) { return null; }
        return area;
    }

    /* Where the bar goes for a block at rect `er` (viewport): above it, below it, or (no room
       either way) inside the top of the visible canvas; null when the block is out of view or
       the canvas is too short. barW / barH: the bar's size. */
    function placement(er, area, barW, barH) {
        if (!er || !area) { return null; }
        if (er.width <= 0 && er.height <= 0) { return null; }
        if (er.right < area.left || er.left > area.right || er.bottom < area.top || er.top > area.bottom) {
            return null;
        }
        var top = er.top - GAP - barH;
        var side = "above";
        if (top < area.top + MARGIN) {
            top = er.bottom + GAP;
            side = "below";
            if (top + barH > area.bottom - MARGIN) {
                // No room above or below (the block fills the view): pinned inside the top
                // edge of the visible canvas, over the block. Covering a little of it beats
                // losing the bar.
                top = area.top + MARGIN;
                side = "inside";
                if (top + barH > area.bottom - MARGIN) { return null; }
            }
        }
        var left = er.left + er.width / 2 - barW / 2;
        var maxLeft = area.right - MARGIN - barW;
        left = Math.max(area.left + MARGIN, Math.min(left, maxLeft));
        if (maxLeft < area.left + MARGIN) { left = area.left + MARGIN; }
        return { left: left, top: top, side: side };
    }

    /* ------------------------------------------------------------------ building */

    function ensureBar() {
        if (bar && bar.isConnected) { return bar; }
        var host = document.querySelector(".ss-panel-canvas");
        var wrap = document.getElementById("ss-canvas-wrap");
        if (!host || !wrap) { return null; }
        bar = document.createElement("div");
        bar.id = "ss-floatbar";
        bar.className = "ss-floatbar";
        bar.setAttribute("role", "toolbar");
        bar.setAttribute("aria-label", "Selected block");
        bar.hidden = true;
        // Right after the canvas: Tab from the canvas lands on the bar.
        if (wrap.nextSibling) { host.insertBefore(bar, wrap.nextSibling); } else { host.appendChild(bar); }
        bar.addEventListener("keydown", onBarKey);
        // A mouse click on a button leaves keyboard focus where it was (the canvas), so Space
        // still pans and the arrows, Delete and Ctrl/Cmd+D still act on the block. A field that
        // was being typed in gives the focus to the canvas: Ctrl/Cmd+Z there would only take
        // back the typing, not what the button did.
        bar.addEventListener("mousedown", function (ev) {
            var t = ev.target && ev.target.closest ? ev.target.closest("button") : null;
            if (ev.button === 0 && t && bar.contains(t)) {
                // What is being typed (here or in the inspector) is saved before the button acts.
                var E = editor();
                var typing = /^(INPUT|TEXTAREA)$/.test((document.activeElement || {}).tagName || "");
                if (E && E.commitField) { E.commitField(); }
                if (typing) { focusCanvas(); }
                ev.preventDefault();
            }
        });
        return bar;
    }

    function button(cls, html, label, tipText, onClick) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "ss-floatbar__btn" + (cls ? " " + cls : "");
        b.innerHTML = html;
        tip(b, label, tipText);
        if (onClick) { b.addEventListener("click", onClick); }
        return b;
    }

    function sep() {
        var s = document.createElement("span");
        s.className = "ss-floatbar__sep";
        s.setAttribute("aria-hidden", "true");
        return s;
    }

    function signature(el, p) {
        var E = editor();
        // Not the id: another block of the same kind (Duplicate's copy) keeps the controls and focus.
        return [p.several ? "several" : el.type, JSON.stringify(Object.keys(p.text)), p.animate, p.more, isNarrow(),
            E && E.fontList ? E.fontList().map(function (f) { return f.filename; }).join() : "", hasElementMenu()].join("|");
    }

    function setProp(key, value, id) {
        var el = selected();
        var E = editor();
        if ((!el && !id) || !E || !E.setElementProp) { return false; }
        return E.setElementProp(id || el.id, key, value);
    }

    function buildFont(entry, el) {
        var sel = document.createElement("select");
        sel.className = "ss-floatbar__font";
        var E = editor();
        var fonts = E && E.fontList ? E.fontList() : [];
        var current = String((el.props && el.props[entry.key]) || "");
        if (!current) {
            var blank = document.createElement("option");
            blank.value = "";
            blank.textContent = "Default font";
            sel.appendChild(blank);
        }
        var known = fonts.some(function (f) { return current === String(f.filename) || current === String(f.label); });
        if (fonts.length) { E.appendFontOptions(sel, fonts); }
        if (current && !known) {
            // A system font or a custom name stays listed as itself, like the inspector does.
            var cur = document.createElement("option");
            cur.value = current;
            cur.textContent = current.indexOf("/assets/") === 0 && E.fontDisplayName ? E.fontDisplayName(current) : current;
            sel.appendChild(cur);
        }
        sel.addEventListener("change", function () { setProp(entry.key, sel.value); });
        tip(sel, entry.label || "Font", (entry.label || "Font") + ". A custom font name can be typed in the Design tab.");
        return sel;
    }

    function syncFont(sel, el) {
        if (!sel || document.activeElement === sel) { return; }
        var v = String((el.props && el.props.font_family) || "");
        var E = editor();
        var fonts = E && E.fontList ? E.fontList() : [];
        for (var i = 0; i < fonts.length; i++) {
            if (v && v === String(fonts[i].label)) { v = String(fonts[i].filename); break; }
        }
        var has = false;
        for (var j = 0; j < sel.options.length; j++) { if (sel.options[j].value === v) { has = true; break; } }
        if (!has) { built = null; return; }   /* a value the list lacks: rebuild */
        if (sel.value !== v) { sel.value = v; }
    }

    function clampNumber(entry, raw) {
        if (raw === "" || raw == null) { return null; }
        var n = Number(raw);
        if (!isFinite(n)) { return null; }
        if (entry.min != null && n < entry.min) { n = entry.min; }
        if (entry.max != null && n > entry.max) { n = entry.max; }
        return n;
    }

    function buildSize(entry) {
        var input = document.createElement("input");
        input.type = "number";
        input.className = "ss-floatbar__size";
        input.min = entry.min != null ? entry.min : 1;
        if (entry.max != null) { input.max = entry.max; }
        // The box stays when another block is selected: a typed size belongs to the block it was typed for.
        var typedFor = null;
        input.addEventListener("input", function () {
            var el = selected();
            if (!typedFor && el) { typedFor = el.id; }
        });
        input.addEventListener("change", function () {
            var v = clampNumber(entry, input.value);
            var id = typedFor;
            typedFor = null;
            input.value = v == null ? "" : String(v);
            setProp(entry.key, v, id);
        });
        input.addEventListener("blur", function () { typedFor = null; });   /* typed back to what it was */
        tip(input, entry.label || "Size", "Text size in pixels");
        return input;
    }

    function buildColor(entry, el) {
        var E = editor();
        if (!E || !E.buildColorPicker) { return null; }
        var current = el.props ? el.props[entry.key] : "";
        var holder = document.createElement("span");
        holder.className = "ss-floatbar__color";
        var ctrl = E.buildColorPicker(current, function (v) {
            // buildColorPicker redraws the canvas and records history; only the value is set here.
            var cur = selected();
            if (!cur) { return; }
            holder.__value = v == null ? "" : String(v);
            E.setElementProp(cur.id, entry.key, v, true);
            refreshInspectorSoon();
        }, {
            noText: true,
            title: entry.label || "Text color",
            allowGradient: E.colorAllowsGradient ? E.colorAllowsGradient(el, entry.key, current) : false
        });
        holder.appendChild(ctrl);
        var swatch = ctrl.querySelector("button");
        if (swatch) { tip(swatch, entry.label || "Text color", (entry.label || "Text color") + ": click to pick a color"); }
        holder.__value = current == null ? "" : String(current);
        return holder;
    }

    function refreshInspectorSoon() {
        if (inspectorTimer) { return; }
        inspectorTimer = setTimeout(function () {
            inspectorTimer = null;
            var E = editor();
            if (E && E.refreshInspector) { E.refreshInspector(); }
        }, 120);
    }

    function isBold(weight) {
        if (weight == null || weight === "") { return false; }
        var w = String(weight).toLowerCase();
        if (w === "bold" || w === "bolder") { return true; }
        var n = parseInt(w, 10);
        return !isNaN(n) && n >= 600;
    }

    /* The alignment set on the block. None set: no button is pressed, matching the inspector's
       "(default)" (the block type decides how it lines up). */
    function currentAlign(el) {
        var v = el.props && el.props.text_align;
        return v ? String(v) : "";
    }

    function openMore(anchor) {
        var S = shell();
        var E = editor();
        var el = selected();
        if (!S || !S.menu || !el) { return; }
        if (anchor.__ssMenuClosedAt && Date.now() - anchor.__ssMenuClosedAt < 300) { return; }
        var items = null;
        if (E && typeof E.elementMenuItems === "function") {
            try { items = E.elementMenuItems(el.id); } catch (err) { items = null; }
        }
        if (!items || !items.length) {
            items = [
                { label: "Duplicate", icon: "copy", shortcut: "Ctrl+D", onSelect: function () { E.duplicateSelected(); } },
                "-",
                { label: "Delete", icon: "trash", shortcut: "Del", danger: true, onSelect: function () { E.deleteSelected(); } }
            ];
        }
        ownMenu = S.menu(anchor, items, { label: "Block actions", align: "end" });
    }

    function build(el, p) {
        var b = ensureBar();
        if (!b) { return; }
        b.innerHTML = "";
        b.setAttribute("aria-label", p.several ? "Selected blocks" : "Selected block");
        parts = {};
        var narrow = isNarrow();
        b.classList.toggle("ss-floatbar--compact", narrow);
        if (p.textLike) {
            var t = p.text;
            if (t.font_family) { parts.font = buildFont(t.font_family, el); b.appendChild(parts.font); }
            if (t.font_size) { parts.size = buildSize(t.font_size); b.appendChild(parts.size); }
            if (t.color) {
                parts.color = buildColor(t.color, el);
                parts.colorKey = t.color.key;
                if (parts.color) { b.appendChild(parts.color); }
            }
            if (t.font_weight || t.font_style || t.text_align) { b.appendChild(sep()); }
            if (t.font_weight) {
                parts.bold = button("ss-floatbar__btn--glyph", "<b>B</b>", "Bold", "Bold", function () {
                    var cur = selected();
                    if (cur) { setProp("font_weight", isBold(cur.props && cur.props.font_weight) ? "normal" : "bold"); }
                });
                b.appendChild(parts.bold);
            }
            if (t.font_style) {
                parts.italic = button("ss-floatbar__btn--glyph", '<i class="ss-serif">I</i>', "Italic", "Italic", function () {
                    var cur = selected();
                    if (cur) { setProp("font_style", (cur.props && cur.props.font_style) === "italic" ? "normal" : "italic"); }
                });
                b.appendChild(parts.italic);
            }
            if (t.text_align) {
                var offered = (t.text_align.options || []).map(function (o) {
                    return o && typeof o === "object" ? String(o.value) : String(o);
                });
                parts.align = [];
                ALIGNS.forEach(function (a) {
                    if (offered.length && offered.indexOf(a.value) < 0) { return; }
                    var ab = button("", svgIcon(a.svg), a.label, a.label, function () { setProp("text_align", a.value); });
                    ab.dataset.align = a.value;
                    parts.align.push(ab);
                    b.appendChild(ab);
                });
            }
            b.appendChild(sep());
        }
        if (p.animate) {
            parts.animate = button("ss-floatbar__btn--accent ss-floatbar__btn--labelled",
                icon("sparkles") + '<span class="ss-floatbar__label">Animate</span>', "Animate",
                "Animate: how it comes in and goes out (Motion tab)", function () {
                    var S = shell();
                    if (S && S.showInspectorTab) { S.showInspectorTab("motion"); }
                    focusInPane("#ss-motion-host", "select, input, button");
                });
            b.appendChild(parts.animate);
        }
        if (p.react) {
            parts.react = button("ss-floatbar__btn--accent ss-floatbar__btn--labelled",
                icon("zap") + '<span class="ss-floatbar__label">React to…</span>', "React to…",
                "React to…: what it does when something happens on stream (Behavior tab)", function () {
                    var S = shell();
                    if (S && S.showInspectorTab) { S.showInspectorTab("behavior"); }
                    // The first rule's Edit button, else + New rule.
                    focusInPane("#ss-bindings-host", ".ss-feed[data-feed-id] .ss-feed__head button[aria-label^='Edit'], " +
                        ".ss-rules__add .ss-btn--primary");
                });
            b.appendChild(parts.react);
        }
        if ((p.animate || p.react) && (p.duplicate || p.more)) { b.appendChild(sep()); }
        if (p.duplicate) {
            parts.duplicate = button("", icon("copy"), "Duplicate", "Duplicate (" + shortcut("Ctrl+D") + ")", function () {
                var E = editor();
                if (E && E.duplicateSelected) { E.duplicateSelected(); }
            });
            b.appendChild(parts.duplicate);
        }
        if (p.more) {
            parts.more = button("", icon("dots"), "More actions", "More actions", function () { openMore(parts.more); });
            parts.more.setAttribute("aria-haspopup", "menu");
            parts.more.setAttribute("aria-expanded", "false");
            b.appendChild(parts.more);
        }
        // Labels show only in wide windows; the tooltip and aria-label carry them otherwise.
        Array.prototype.forEach.call(b.querySelectorAll(".ss-floatbar__label"), function (l) { l.hidden = narrow; });
    }

    /* Bring the controls' values in line with the block (after undo, an inspector edit…). */
    function sync(el) {
        var props = el.props || {};
        if (parts.font) { syncFont(parts.font, el); }
        if (parts.size && document.activeElement !== parts.size) {
            var s = props.font_size == null ? "" : String(props.font_size);
            if (parts.size.value !== s) { parts.size.value = s; }
        }
        if (parts.color) {
            var c = props[parts.colorKey] == null ? "" : String(props[parts.colorKey]);
            // Rebuilt (not repainted) when the value moved elsewhere; never while its picker is open.
            if (parts.color.__value !== c && !document.querySelector(".mcp-pop")) { built = null; }
        }
        if (parts.bold) { parts.bold.setAttribute("aria-pressed", String(isBold(props.font_weight))); }
        if (parts.italic) { parts.italic.setAttribute("aria-pressed", String(props.font_style === "italic")); }
        if (parts.align) {
            var a = currentAlign(el);
            parts.align.forEach(function (ab) { ab.setAttribute("aria-pressed", String(ab.dataset.align === a)); });
        }
    }

    /* ------------------------------------------------------------------ update loop */

    /* The canvas size pill above the canvas hides while the bar sits on it, rather than
       peeking out from under it (it takes its room either way, so nothing moves). */
    function coverSizePill(at, barW, barH) {
        var pill = document.getElementById("ss-stage-dims");
        if (!pill) { return; }
        var covered = false;
        if (at) {
            var pr = pill.getBoundingClientRect();
            covered = pr.width > 0 && pr.height > 0 &&
                at.left < pr.right && at.left + barW > pr.left && at.top < pr.bottom && at.top + barH > pr.top;
        }
        pill.classList.toggle("ss-stage-dims--covered", covered);
    }

    function hide(reason) {
        coverSizePill(null);
        if (bar) {
            bar.hidden = true;
            bar.setAttribute("data-hidden-reason", reason || "");
        }
        state.visible = false;
        state.reason = reason || "";
    }

    function placeTurnHandle(el) {
        var R = window.SporeRotateTool;
        return R ? R.place(el, el ? visibleArea() : null) : null;
    }

    /* The block's box, made taller by the handle's, so the bar covers neither. */
    function withBox(a, b) {
        if (!b) { return a; }
        var top = Math.min(a.top, b.top), bottom = Math.max(a.bottom, b.bottom);
        return { left: a.left, right: a.right, width: a.width, top: top, bottom: bottom, height: bottom - top };
    }

    function update() {
        frame = 0;
        var el = selected();
        var reason = hiddenReason(el);
        // The round handle that turns the block shows and hides with the bar.
        var turnBox = placeTurnHandle(reason ? null : el);
        if (reason) {
            // Focus inside a bar that goes away returns to the canvas.
            if (bar && bar.contains(document.activeElement) && reason !== "blocked") { focusCanvas(); }
            hide(reason);
            return;
        }
        var around = selectionRect(el);
        if (!around) { hide("no-node"); return; }
        var p = plan(el);
        if (!p.textLike && !p.animate && !p.react && !p.duplicate && !p.more) { hide("nothing"); return; }
        var b = ensureBar();
        if (!b) { hide("no-host"); return; }
        var sig = signature(el, p);
        if (built !== sig) {
            var focusedPart = partWithFocus();
            build(el, p);
            built = sig;
            if (focusedPart) { refocus(focusedPart); }
        }
        sync(el);
        if (built !== sig) {   /* sync found a value the controls can't show */
            build(el, p);
            built = sig;
            sync(el);
        }
        var area = visibleArea();
        b.hidden = false;
        b.classList.add("ss-floatbar--measuring");
        var barW = b.offsetWidth;
        var barH = b.offsetHeight;
        var at = placement(withBox(around, turnBox), area, barW, barH);
        b.classList.remove("ss-floatbar--measuring");
        if (!at) { hide("off-screen"); return; }
        var host = b.offsetParent || b.parentNode;
        var hr = host && host.getBoundingClientRect ? host.getBoundingClientRect() : { left: 0, top: 0 };
        b.style.left = Math.round(at.left - hr.left) + "px";
        b.style.top = Math.round(at.top - hr.top) + "px";
        b.setAttribute("data-side", at.side);
        b.removeAttribute("data-hidden-reason");
        coverSizePill(at, barW, barH);
        state.visible = true;
        state.reason = "";
        state.side = at.side;
    }

    function schedule() {
        if (frame) { return; }
        var raf = window.requestAnimationFrame || function (fn) { return setTimeout(fn, 16); };
        frame = raf(update);
    }

    function focusCanvas() {
        var E = editor();
        if (E && E.focusCanvas) { E.focusCanvas(); return; }
        var stage = document.getElementById("ss-stage");
        if (stage) { try { stage.focus({ preventScroll: true }); } catch (err) { stage.focus(); } }
    }

    function focusables() {
        if (!bar) { return []; }
        return Array.prototype.filter.call(bar.querySelectorAll("button, select, input"), function (n) {
            return !n.disabled && !n.hidden;
        });
    }

    /* After a rebuild (Duplicate selects the copy) focus stays on the same kind of control. */
    function partWithFocus() {
        var a = document.activeElement;
        if (!bar || !a || !bar.contains(a)) { return null; }
        for (var k in parts) {
            var v = parts[k];
            if (v && v.nodeType === 1 && v.contains(a)) { return k; }
            if (Array.isArray(v)) {
                for (var i = 0; i < v.length; i++) { if (v[i].contains(a)) { return k + ":" + i; } }
            }
        }
        return "first";
    }

    function refocus(key) {
        var bits = key.split(":");
        var v = parts[bits[0]];
        var n = Array.isArray(v) ? v[parseInt(bits[1], 10)] : v;
        if (n && n.nodeType === 1 && !n.matches("button, select, input")) { n = n.querySelector("button, select, input"); }
        if (!n) { n = focusables()[0]; }
        if (n) { try { n.focus({ preventScroll: true }); } catch (err) { n.focus(); } }
    }

    function onBarKey(ev) {
        if (ev.key === "Escape") {
            // An open colour picker or menu takes Esc first (they listen on window).
            if (document.querySelector(".mcp-pop")) { return; }
            ev.preventDefault();
            ev.stopPropagation();
            focusCanvas();
            return;
        }
        // Left / Right move between the bar's buttons (not inside the size box or the font list).
        if ((ev.key === "ArrowLeft" || ev.key === "ArrowRight") && ev.target && ev.target.tagName === "BUTTON") {
            var list = focusables();
            var at = list.indexOf(ev.target);
            if (at < 0) { return; }
            var next = list[(at + (ev.key === "ArrowRight" ? 1 : -1) + list.length) % list.length];
            ev.preventDefault();
            try { next.focus({ preventScroll: true }); } catch (err) { next.focus(); }
        }
    }

    /* ------------------------------------------------------------------ wiring */

    function onDocDown(ev) {
        if (ev.button !== 0) { return; }
        var t = ev.target && ev.target.nodeType === 1 ? ev.target : null;
        if (t && t.closest && t.closest("#ss-stage .ss-element")) {
            press = { x: ev.clientX, y: ev.clientY, moved: false };
        }
        schedule();
    }

    function onDocMove(ev) {
        if (!press || press.moved) { return; }
        if (typeof ev.buttons === "number" && !(ev.buttons & 1)) { press = null; return; }
        if (Math.abs(ev.clientX - press.x) >= 4 || Math.abs(ev.clientY - press.y) >= 4) {
            press.moved = true;
            update();
        }
    }

    function onDocUp() {
        if (press) { press = null; }
        schedule();
    }

    function init() {
        if (!document.getElementById("ss-canvas-wrap")) { return; }
        ensureBar();
        var wrap = document.getElementById("ss-canvas-wrap");
        wrap.addEventListener("scroll", schedule, { passive: true });
        window.addEventListener("resize", schedule);
        document.addEventListener("mousedown", onDocDown, true);
        document.addEventListener("mousemove", onDocMove, true);
        document.addEventListener("mouseup", onDocUp, true);
        window.addEventListener("blur", onDocUp);
        // Menus, dialogs and the selection change on clicks and keys: look again after each.
        document.addEventListener("click", schedule, true);
        document.addEventListener("keyup", schedule, true);
        document.addEventListener("focusin", schedule, true);
        ["spore-studio:panel", "spore-studio:settings", "spore-studio:home", "spore-studio:mode"].forEach(function (name) {
            document.addEventListener(name, schedule);
        });
        if (typeof window.MutationObserver === "function") {
            // Renders, selection, drags, zoom and pan classes all show up under the canvas.
            observer = new window.MutationObserver(schedule);
            observer.observe(wrap, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style"] });
            var root = document.getElementById("ss-root");
            if (root) { observer.observe(root, { attributes: true, attributeFilter: ["class"] }); }
        }
        if (typeof window.ResizeObserver === "function") {
            var host = document.querySelector(".ss-panel-canvas");
            if (host) { new window.ResizeObserver(schedule).observe(host); }
        }
        schedule();
    }

    window.SporeStudioFloatbar = {
        refresh: schedule,
        update: update,
        visible: function () { return state.visible; },
        hiddenReason: function () { return state.reason; },
        side: function () { return state.side; },
        node: function () { return bar; },
        _placement: placement,
        _plan: plan
    };

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
