/* Short spotlight tour for the Spore Studio editor. */
(function () {
    "use strict";

    var SEEN_KEY = "mycelian-spore-tour-seen";
    var PREFS_URL = "/api/spore-studio/ui-prefs";

    /* The desktop window does not keep localStorage across launches, so the
       "already offered" flag is also stored on the server. */
    function markSeen() {
        try { localStorage.setItem(SEEN_KEY, "1"); } catch (err) {}
        try {
            var body = {};
            body[SEEN_KEY] = true;
            fetch(PREFS_URL, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body)
            }).catch(function () {});
        } catch (err) {}
    }

    function checkSeen() {
        var local = "";
        try { local = localStorage.getItem(SEEN_KEY) || ""; } catch (err) {}
        if (local) { return Promise.resolve(true); }
        return fetch(PREFS_URL)
            .then(function (r) { return r.ok ? r.json() : {}; })
            .then(function (prefs) { return !!(prefs && prefs[SEEN_KEY]); })
            .catch(function () { return false; });
    }
    /* Shortcut hints name the keys the person actually has. */
    var IS_MAC = /Mac|iPhone|iPad/.test((window.navigator && navigator.platform) || "");
    var KEY_SAVE = IS_MAC ? "\u2318S" : "Ctrl+S";
    var KEY_SEARCH = IS_MAC ? "\u2318K" : "Ctrl+K";
    /* The block the inspector and the floating toolbar are about. */
    var SELECTED = "#ss-stage .ss-element.selected";
    /* The type of block the tour adds when the template is empty (taken out again at the end). */
    var SAMPLE_TYPE = "text";

    /*
     * Each step: mode (templates | containers); sels: what to ring (one spotlight around all of
     * them); also: a second, separate ring; fallback: what to ring when sels show nothing;
     * clip: keep the ring inside this box (the canvas scrolls under the panels); dock: where the
     * card goes (top-right corner) when the ring leaves no room beside it; panel: side
     * panel to open; inspector: inspector tab to show (with a selected block when select is
     * true); settings: Template settings section to open.
     */
    var STEPS = [
        {
            id: "welcome",
            mode: "templates",
            sels: ["#ss-rail"],
            title: "Welcome to Spore Studio",
            body: "Build overlays by putting blocks on a canvas. This rail opens your tools: Add, Layers, Media, Settings and Scenes. Help is at the bottom."
        },
        {
            id: "add",
            mode: "templates",
            panel: "add",
            sels: ["#ss-panel-add"],
            title: "Add blocks",
            body: "Click a block to drop it in the middle of the canvas, or drag it where you want it. Search finds blocks by what they do: \u201cgoal\u201d, \u201ctimer\u201d, \u201cvote\u201d."
        },
        {
            id: "canvas",
            mode: "templates",
            sels: ["#ss-stage"],
            clip: "#ss-canvas-wrap",
            fallback: ["#ss-canvas-wrap"],
            also: ["#ss-zoom-bar"],
            title: "Arrange on the canvas",
            body: "Drag a block to move it and pull its handles to resize it. Pink guides line things up (hold Alt to place freely). Zoom, Snap and the Hand tool are in the bar below.",
            /* Nothing open: no stage yet, so ring the area itself and say what will be there. */
            empty: {
                sels: ["#ss-canvas-wrap"],
                clip: null,
                fallback: null,
                body: "Your template's canvas shows here once one is open. Drag blocks to move them and pull their handles to resize. Zoom, Snap and the Hand tool are in the bar below."
            }
        },
        {
            id: "floatbar",
            mode: "templates",
            select: true,
            sels: ["#ss-floatbar", SELECTED],
            clip: "#ss-canvas-wrap",
            fallback: ["#ss-stage"],
            title: "Quick edits",
            body: "Select a block and this bar appears: font, size and color for text, plus Animate and React to\u2026, which jump straight to Motion and Behavior.",
            empty: {
                select: false,
                sels: ["#ss-canvas-wrap"],
                clip: null,
                fallback: null,
                body: "Once a template has blocks, clicking one shows a small bar above it: font, size and color for text, plus Animate and React to\u2026, which jump to Motion and Behavior."
            }
        },
        {
            id: "design",
            mode: "templates",
            select: true,
            inspector: "design",
            sels: [".ss-tabs-wrap", "#ss-pane-properties"],
            title: "Design",
            body: "How the selected block looks: Content, Style, Position and Visibility. Transformations, Outputs and other extras wait under Advanced.",
            empty: {
                select: false,
                body: "Once you select a block, this tab shows how it looks: Content, Style, Position and Visibility. Transformations, Outputs and other extras wait under Advanced."
            }
        },
        {
            id: "behavior",
            mode: "templates",
            select: true,
            inspector: "behavior",
            sels: [".ss-tabs-wrap", "#ss-pane-bindings"],
            title: "Behavior",
            body: "Make the block react to your stream with rules, like \u201cWhen someone follows \u2192 show it for 5 seconds\u201d. Each rule reads Source, Filter, Value, Action. Start from a recipe or click New rule.",
            empty: {
                select: false,
                body: "Once you select a block, this tab lists its rules: what it does when something happens on stream, like \u201cWhen someone follows \u2192 show it for 5 seconds\u201d, or when a value changes."
            }
        },
        {
            id: "motion",
            mode: "templates",
            select: true,
            inspector: "motion",
            sels: [".ss-tabs-wrap", "#ss-pane-motion"],
            title: "Motion",
            body: "Pick how the block comes in, what it does while it is on screen, and how it leaves.",
            empty: {
                select: false,
                body: "Once you select a block, this tab picks how it comes in, what it does while it is on screen, and how it leaves."
            }
        },
        {
            id: "layers",
            mode: "templates",
            panel: "layers",
            sels: ["#ss-panel-layers"],
            title: "Layers",
            body: "Every block in this template. Drag a row to change what sits in front, double-click to rename, and use the eye or the lock while you work. Right-click for more.",
            empty: {
                body: "Once a template is open, Layers lists every block in it. Drag a row to change what sits in front, double-click to rename, and use the eye or the lock while you work. Right-click for more."
            }
        },
        {
            id: "settings",
            mode: "templates",
            settings: "general",
            sels: ["#ss-settings .ss-sheet"],
            dock: "#ss-settings-main",
            title: "Template settings",
            body: "Settings in the rail opens this: canvas size, how long it stays on screen, and what happens when an alert is already playing. Stream Deck and custom code live here too.",
            /* Nothing open yet (first run): there is no sheet to show, so point at where it opens from. */
            empty: {
                settings: null,
                dock: null,
                sels: ["#ss-rail-settings"],
                also: ["#ss-btn-more"],
                body: "Once a template is open, Settings in the rail (or Template settings in the ⋯ menu) opens its settings: canvas size, how long it stays on screen, and what happens when an alert is already playing. Stream Deck and custom code live there too."
            }
        },
        {
            id: "save",
            mode: "templates",
            sels: ["#ss-dirty-indicator", "#ss-btn-preview", "#ss-btn-save"],
            title: "Preview and save",
            body: "Preview plays your template with test alerts and chat. Save (" + KEY_SAVE + ") keeps your work; \u201cSaved\u201d turns into \u201cUnsaved changes\u201d when you edit. Reload opens the saved version. The \u22ef menu has this tour."
        },
        {
            id: "search",
            mode: "templates",
            sels: ["#ss-cmdk-open"],
            also: ["#ss-rail-help"],
            title: "Search and help",
            body: "Press " + KEY_SEARCH + " to find any block, setting or action and jump straight to it. Stuck? Help at the bottom of the rail opens the guide."
        },
        {
            id: "scenes",
            mode: "containers",
            sels: ["#mc-library"],
            also: ["#mc-bottom-bar .mc-simulate"],
            title: "Scenes",
            body: "A scene puts several overlays on one browser source. Click a template here to add it, then place it. Live, Empty, Half and Full pretend the boxes fill up, so you see how the others make room."
        }
    ];

    var index = 0;
    var running = false;
    var start = null;
    var sample = null;
    var blocker = null;
    var spot = null;
    var rings = [];
    var card = null;
    var returnFocus = null;
    var watcher = null;
    var settleTimers = [];
    /* The home screen was showing when the Tour button was pressed (studio_home.js hides it first). */
    var homeAtClick = false;
    /* The step on screen, as forNow() shaped it. */
    var shownStep = null;

    function $(sel) { return document.querySelector(sel); }

    function currentMode() {
        var root = document.getElementById("ss-root");
        return root && root.classList.contains("ss-root--containers") ? "containers" : "templates";
    }

    function goMode(mode) {
        if (currentMode() === mode) { return; }
        var id = mode === "containers" ? "ss-mode-containers" : "ss-mode-templates";
        var btn = document.getElementById(id);
        if (btn) { btn.click(); }
    }

    function shell() { return window.SporeStudioShell || null; }
    function editor() { return window.SporeStudioEditor || null; }

    /* Below 1366px the side panel floats over the canvas, so steps that don't need it close it. */
    function narrow() {
        var root = document.getElementById("ss-root");
        return !!(root && root.classList.contains("ss-root--narrow"));
    }

    function panelCollapsed() {
        var root = document.getElementById("ss-root");
        return !!(root && root.classList.contains("ss-root--panel-collapsed"));
    }

    /* ------------------------------------------------------------ selection */

    function editorModel() {
        var E = editor();
        return E && E.model ? E.model() : null;
    }

    function selectedId() {
        var E = editor();
        var el = E && E.selectedElement ? E.selectedElement() : null;
        return el ? el.id : null;
    }

    function cssEscape(v) {
        if (window.CSS && typeof window.CSS.escape === "function") { return window.CSS.escape(String(v)); }
        return String(v).replace(/["\\]/g, "\\$&");
    }

    function stageNode(id) {
        return document.querySelector('#ss-stage .ss-element[data-spore-id="' + cssEscape(id) + '"]');
    }

    /* On screen inside the canvas (not scrolled away under a panel or the zoom bar). */
    function onCanvas(id) {
        var node = stageNode(id);
        var wrap = document.getElementById("ss-canvas-wrap");
        if (!node || !wrap) { return false; }
        var r = node.getBoundingClientRect();
        var w = wrap.getBoundingClientRect();
        return r.width >= 4 && r.height >= 4 &&
            r.left < w.right && r.right > w.left && r.top < w.bottom && r.bottom > w.top;
    }

    function textLike(E, el) {
        var schema = E.propSchema ? E.propSchema(el.type) : [];
        return schema.some(function (entry) { return entry && (entry.key === "font_family" || entry.key === "font_size"); });
    }

    /* The block to show off: one you can see, text first (the toolbar has the most to show), a
       plain block before a container. Locked and hidden-in-editor blocks are skipped. */
    function pickElement(E, m) {
        var best = null;
        var bestScore = -1;
        (m.elements || []).forEach(function (el) {
            if (!el || !el.id) { return; }
            if (E.isLocked && E.isLocked(el.id)) { return; }
            if (E.isEditorHidden && E.isEditorHidden(el.id)) { return; }
            var score = (onCanvas(el.id) ? 4 : 0) + (textLike(E, el) ? 2 : 0) + (el.type !== "container" ? 1 : 0);
            if (score > bestScore) { best = el.id; bestScore = score; }
        });
        return best;
    }

    /* The inspector and toolbar steps need a selected block: keep the person's own when it is on
       screen, else pick one, else (empty template) add a sample block for the length of the tour. */
    function ensureSelection() {
        var E = editor();
        var m = editorModel();
        if (!E || !m) { return; }
        var current = selectedId();
        if (current && onCanvas(current)) { return; }
        var pick = pickElement(E, m);
        if (pick) {
            if (pick !== current && E.selectElement) { E.selectElement(pick); }
            return;
        }
        if (current || sample || !E.tourSample) { return; }
        if (E.isLegacy && E.isLegacy()) { return; }
        sample = E.tourSample(SAMPLE_TYPE) || null;
    }

    /* Put the template back: the sample block out (with undo history and "Saved" as they were)
       and the selection the person had. */
    function restoreSelection() {
        var E = editor();
        if (sample) {
            try { sample.restore(); } catch (err) {}
            sample = null;
        }
        if (!E || !editorModel() || !start) { return; }
        var want = start.selected;
        if (selectedId() === want) { return; }
        if (want && E.selectElement && E.selectElement(want)) { return; }
        if (E.deselect) { E.deselect(); }
    }

    /* ------------------------------------------------------------ getting a step on screen */

    function restorePanel() {
        var api = shell();
        if (!api || !start) { return; }
        if (start.panel && api.openPanel) { api.openPanel(start.panel); }
        else if (api.collapsePanel) { api.collapsePanel(); }
    }

    /* Open whatever a step points at (panel, inspector tab, settings section) and close what it doesn't. */
    function prepareStep(step) {
        var api = shell();
        goMode(step.mode || "templates");
        if (!api) { return; }
        if (step.mode === "containers") {
            /* The scene library is the side panel: show it even when the panel was collapsed. */
            if (api.reveal) { api.reveal("#mc-library"); }
            return;
        }
        if (!step.settings && api.settingsOpen && api.settingsOpen()) { api.closeSettings(); }
        if (step.panel) {
            if (api.openPanel) { api.openPanel(step.panel); }
        } else if (narrow() && api.collapsePanel) {
            api.collapsePanel();
        }
        if (step.select) { ensureSelection(); }
        if (step.inspector && api.showInspectorTab) { api.showInspectorTab(step.inspector); }
        if (step.settings && api.openSettings) { api.openSettings(step.settings); }
    }

    /* ------------------------------------------------------------ measuring and placing */

    function visibleRect(el) {
        if (!el) { return null; }
        var r = el.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) { return null; }
        return r;
    }

    function unionRect(selectors) {
        var rect = null;
        (selectors || []).forEach(function (sel) {
            var r = visibleRect($(sel));
            if (!r) { return; }
            if (!rect) {
                rect = { top: r.top, left: r.left, right: r.right, bottom: r.bottom };
                return;
            }
            rect.top = Math.min(rect.top, r.top);
            rect.left = Math.min(rect.left, r.left);
            rect.right = Math.max(rect.right, r.right);
            rect.bottom = Math.max(rect.bottom, r.bottom);
        });
        return rect ? box(rect) : null;
    }

    function box(r) {
        return { top: r.top, left: r.left, right: r.right, bottom: r.bottom, width: r.right - r.left, height: r.bottom - r.top };
    }

    /* Keep a rectangle inside another (and inside the window); null when nothing is left. */
    function clipRect(rect, to) {
        if (!rect) { return null; }
        var lim = to || { left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight };
        var r = {
            left: Math.max(rect.left, lim.left, 0),
            top: Math.max(rect.top, lim.top, 0),
            right: Math.min(rect.right, lim.right, window.innerWidth),
            bottom: Math.min(rect.bottom, lim.bottom, window.innerHeight)
        };
        if (r.right - r.left < 2 || r.bottom - r.top < 2) { return null; }
        return box(r);
    }

    /* What a step rings right now: its targets, else its fallback; clipped to its box. */
    function stepRect(step) {
        var limit = step.clip ? visibleRect($(step.clip)) : null;
        var rect = clipRect(unionRect(step.sels || (step.sel ? [step.sel] : [])), limit);
        if (!rect && step.fallback) { rect = clipRect(unionRect(step.fallback), limit); }
        return rect;
    }

    /* Grow a ring around its target, but keep all of it on screen (a full-height panel's ring
       would otherwise lose its top and bottom edges). */
    function padded(rect, pad) {
        var edge = 2;
        return box({
            top: Math.max(rect.top - pad, edge),
            left: Math.max(rect.left - pad, edge),
            right: Math.min(rect.right + pad, window.innerWidth - edge),
            bottom: Math.min(rect.bottom + pad, window.innerHeight - edge)
        });
    }

    function ensureNodes() {
        if (blocker) { return; }
        blocker = document.createElement("div");
        blocker.className = "ss-tour-blocker";
        blocker.addEventListener("mousedown", function (ev) { ev.preventDefault(); ev.stopPropagation(); });
        blocker.addEventListener("click", function (ev) { ev.preventDefault(); ev.stopPropagation(); });
        spot = document.createElement("div");
        spot.className = "ss-tour-spot";
        card = document.createElement("div");
        card.className = "ss-tour-card";
        card.setAttribute("role", "dialog");
        card.setAttribute("aria-modal", "true");
        card.setAttribute("aria-label", "Spore Studio tour");
        card.tabIndex = -1;
        card.innerHTML =
            '<h2 data-tour="title"></h2>' +
            '<p data-tour="body"></p>' +
            '<div class="ss-tour-card__nav">' +
            '<span class="ss-tour-card__count" data-tour="count"></span>' +
            '<button type="button" class="ss-btn ss-btn--ghost" data-tour="back">Back</button>' +
            '<button type="button" class="ss-btn ss-btn--ghost" data-tour="skip">Skip</button>' +
            '<button type="button" class="ss-btn ss-btn--primary" data-tour="next">Next</button>' +
            "</div>";
        card.querySelector("[data-tour=back]").addEventListener("click", function () { move(-1); });
        /* Skip is an explicit "I don't need this": don't offer the tour again. */
        card.querySelector("[data-tour=skip]").addEventListener("click", function () { endTour(true); });
        card.querySelector("[data-tour=next]").addEventListener("click", function () { move(1); });
        document.body.appendChild(blocker);
        document.body.appendChild(spot);
        document.body.appendChild(card);
    }

    /* A second ring for a step's `also` target; it lifts the dimming over what it rings. */
    function ringNode(i) {
        if (!rings[i]) {
            var r = document.createElement("div");
            r.className = "ss-tour-ring";
            r.style.display = "none";
            document.body.appendChild(r);
            rings[i] = r;
        }
        return rings[i];
    }

    function hideRings() {
        rings.forEach(function (r) { r.style.display = "none"; });
    }

    function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

    function overlaps(a, b) {
        return a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
    }

    /* Pick a card position that does not overlap the highlighted rectangle (or the extra rings).
       dock: the box whose top-right corner takes the card when nothing beside the ring fits. */
    function placeCard(rect, avoid, dock) {
        var gap = 14;
        var margin = 8;
        var vw = window.innerWidth;
        var vh = window.innerHeight;
        var width = card.offsetWidth || 340;
        var height = card.offsetHeight || 160;
        var centerX = rect.left + rect.width / 2;
        var rightFirst = centerX < vw / 2;
        var cy = clamp(rect.top + rect.height / 2 - height / 2, margin, vh - height - margin);
        var cx = clamp(rect.left, margin, vw - width - margin);
        var options = {
            right: { left: rect.right + gap, top: cy, ok: rect.right + gap + width <= vw - margin },
            left: { left: rect.left - gap - width, top: cy, ok: rect.left - gap - width >= margin },
            below: { left: cx, top: rect.bottom + gap, ok: rect.bottom + gap + height <= vh - margin },
            above: { left: cx, top: rect.top - gap - height, ok: rect.top - gap - height >= margin }
        };
        var order = rightFirst ? ["right", "left", "below", "above"] : ["left", "right", "below", "above"];
        function clear(o) {
            var at = { left: o.left, top: o.top, right: o.left + width, bottom: o.top + height };
            return !(avoid || []).some(function (a) { return a && overlaps(at, a); });
        }
        var pick = null;
        for (var pass = 0; pass < 2 && !pick; pass += 1) {
            for (var i = 0; i < order.length; i += 1) {
                var o = options[order[i]];
                if (o.ok && (pass === 1 || clear(o))) { pick = o; break; }
            }
        }
        if (!pick && dock) {
            pick = {
                left: clamp(dock.right - width - gap, margin, vw - width - margin),
                top: clamp(dock.top + gap, margin, vh - height - margin)
            };
        }
        if (!pick) {
            /* Highlight is too large to sit beside: dock in its bottom-right corner, inside the frame. */
            pick = {
                left: clamp(rect.right - width - gap, margin, vw - width - margin),
                top: clamp(rect.bottom - height - gap, margin, vh - height - margin)
            };
        }
        card.style.transform = "none";
        card.style.left = pick.left + "px";
        card.style.top = pick.top + "px";
    }

    function setBox(node, r) {
        node.style.display = "block";
        node.style.top = r.top + "px";
        node.style.left = r.left + "px";
        node.style.width = r.width + "px";
        node.style.height = r.height + "px";
    }

    function place(step) {
        var pad = 6;
        var rect = stepRect(step);
        var extra = [];
        hideRings();
        if (!rect) {
            spot.style.display = "none";
            card.style.top = "80px";
            card.style.left = "50%";
            card.style.transform = "translateX(-50%)";
            return;
        }
        var main = padded(rect, pad);
        setBox(spot, main);
        (step.also || []).forEach(function (sel, i) {
            var r = clipRect(unionRect([sel]));
            if (!r) { return; }
            var ring = padded(r, 4);
            setBox(ringNode(i), ring);
            extra.push(ring);
        });
        placeCard(main, extra, step.dock ? visibleRect($(step.dock)) : null);
    }

    /* No template open: a step's `empty` fields replace its own (what it rings, what it says). */
    function forNow(step) {
        var E = editor();
        if (!step.empty || !(E && E.model && !E.model())) { return step; }
        var out = {};
        Object.keys(step).forEach(function (k) { if (k !== "empty") { out[k] = step[k]; } });
        Object.keys(step.empty).forEach(function (k) { out[k] = step.empty[k]; });
        return out;
    }

    function renderStep() {
        var step = shownStep = forNow(STEPS[index]);
        prepareStep(step);
        card.querySelector("[data-tour=title]").textContent = step.title;
        card.querySelector("[data-tour=body]").textContent = step.body;
        card.querySelector("[data-tour=count]").textContent = (index + 1) + " of " + STEPS.length;
        card.setAttribute("data-step", step.id);
        var next = card.querySelector("[data-tour=next]");
        next.textContent = index === STEPS.length - 1 ? "Done" : "Next";
        card.querySelector("[data-tour=back]").disabled = index === 0;
        requestAnimationFrame(function () {
            requestAnimationFrame(function () { place(step); watchStep(step); });
        });
        /* Some targets settle a moment later (the scene list loads after the mode switch, panels
           and the settings sheet slide in, the toolbar follows the selection); measure again, and
           take focus back from a sheet that grabbed it as it opened. */
        clearSettleTimers();
        var shown = index;
        [80, 350, 900].forEach(function (ms) {
            settleTimers.push(setTimeout(function () {
                if (!running || index !== shown) { return; }
                place(step);
                if (!card.contains(document.activeElement)) { focusCard(); }
            }, ms));
        });
        focusCard();
    }

    function clearSettleTimers() {
        settleTimers.forEach(function (t) { clearTimeout(t); });
        settleTimers = [];
    }

    /* Re-place the spotlight whenever a target of this step changes size. */
    function watchStep(step) {
        if (watcher) { watcher.disconnect(); watcher = null; }
        if (!running || typeof ResizeObserver === "undefined") { return; }
        watcher = new ResizeObserver(function () {
            if (running && shownStep === step) { place(step); }
        });
        (step.sels || []).concat(step.also || [], step.fallback || []).forEach(function (sel) {
            var el = $(sel);
            if (el) { watcher.observe(el); }
        });
    }

    /* Keyboard focus lives on the card while the tour runs (the blocker covers the rest). */
    function focusCard() {
        if (!card) { return; }
        var next = card.querySelector("[data-tour=next]");
        var target = next || card;
        if (target.focus) {
            try { target.focus({ preventScroll: true }); } catch (err) { target.focus(); }
        }
    }

    function cardButtons() {
        return Array.prototype.filter.call(card.querySelectorAll("button"), function (b) { return !b.disabled; });
    }

    function move(dir) {
        var next = index + dir;
        if (next < 0) { return; }
        if (next >= STEPS.length) { endTour(true); return; }
        index = next;
        renderStep();
    }

    function onKey(ev) {
        if (!running) { return; }
        if (ev.key === "Tab") {
            /* Keep Tab inside the card so it never reaches controls behind the blocker. */
            ev.preventDefault();
            var buttons = cardButtons();
            if (!buttons.length) { return; }
            var at = buttons.indexOf(document.activeElement);
            var to = at < 0 ? 0 : (at + (ev.shiftKey ? buttons.length - 1 : 1)) % buttons.length;
            buttons[to].focus();
            return;
        }
        if ((ev.key === "Enter" || ev.key === " ") && !(card && card.contains(document.activeElement))) {
            /* Focus wandered off the card: don't let Enter/Space press something behind it. */
            ev.preventDefault();
            focusCard();
            return;
        }
        if (ev.key === "Escape") { ev.preventDefault(); endTour(); }
        else if (ev.key === "ArrowRight") { ev.preventDefault(); move(1); }
        else if (ev.key === "ArrowLeft") { ev.preventDefault(); move(-1); }
    }

    function onReflow() {
        if (!running) { return; }
        place(shownStep || STEPS[index]);
    }

    /* The tour switches modes, and leaving Scenes with unsaved edits would ask
       "Discard?" underneath the tour layer. Ask once, up front, before it appears. */
    function startTour() {
        if (running) { return; }
        var containers = window.MycelianContainerEditor;
        var ui = window.SporeUI;
        if (containers && containers.isDirty && containers.isDirty() && ui && ui.confirm) {
            ui.confirm({
                icon: "alert",
                danger: true,
                title: "Discard scene changes and start the tour?",
                message: "The tour switches between Templates and Scenes, so your unsaved scene changes would be lost.",
                ok: "Discard and start tour",
                cancel: "Keep editing"
            }).then(function (ok) {
                if (!ok) { return; }
                if (containers.discard) { containers.discard(); }
                beginTour();
            });
            return;
        }
        beginTour();
    }

    function beginTour() {
        /* Started from the first-run prompt: focus comes back to where it was before the prompt. */
        var prompt = document.getElementById("ss-tour-prompt");
        var beforePrompt = prompt && prompt.contains(document.activeElement) ? promptReturn : null;
        dismissPrompt();
        if (running) { return; }
        returnFocus = beforePrompt || document.activeElement;
        ensureNodes();
        var api = shell();
        var active = document.querySelector("#ss-tabs-scroll .ss-tab.active");
        start = {
            mode: currentMode(),
            tab: (active && active.dataset.tab) || "properties",
            panel: api && api.activePanel ? api.activePanel() : null,
            collapsed: panelCollapsed(),
            home: homeAtClick || !!(api && api.homeVisible && api.homeVisible()),
            selected: selectedId()
        };
        if (api && api.closeMenu) { api.closeMenu(); }
        /* The tour points at the editor: the home screen steps aside and comes back after. */
        homeAtClick = false;
        if (start.home && api.hideHome && api.homeVisible()) { api.hideHome(); }
        sample = null;
        index = 0;
        running = true;
        document.body.classList.add("ss-tour-running");
        blocker.style.display = "block";
        card.style.display = "block";
        document.addEventListener("keydown", onKey, true);
        window.addEventListener("resize", onReflow);
        renderStep();
    }

    /* finished: the tour was completed or explicitly skipped, so it is not offered again.
       Closing it with Escape does not count (it may have been an accident). */
    function endTour(finished) {
        if (!running) { return; }
        running = false;
        if (finished === true) { markSeen(); }
        clearSettleTimers();
        if (watcher) { watcher.disconnect(); watcher = null; }
        document.body.classList.remove("ss-tour-running");
        document.removeEventListener("keydown", onKey, true);
        window.removeEventListener("resize", onReflow);
        /* Inline display must be cleared explicitly; the `hidden` attribute loses to it. */
        if (blocker) { blocker.style.display = "none"; }
        if (spot) { spot.style.display = "none"; }
        if (card) { card.style.display = "none"; }
        hideRings();
        var api = shell();
        if (api && api.settingsOpen && api.settingsOpen()) { api.closeSettings(); }
        goMode("templates");
        restoreSelection();
        var tab = document.querySelector('.ss-tab[data-tab="' + start.tab + '"]');
        if (tab && !tab.classList.contains("active")) { tab.click(); }
        /* Put the side panel back the way it was. */
        if (start.mode === "templates") { restorePanel(); }
        goMode(start.mode);
        if (start.mode === "containers" && api) {
            var collapsed = panelCollapsed();
            if (start.collapsed && !collapsed && api.collapsePanel) { api.collapsePanel(); }
            else if (!start.collapsed && collapsed && api.reveal) { api.reveal("#mc-library"); }
        }
        if (start.home && api && api.showHome && !api.homeVisible()) { api.showHome(); }
        else if (returnFocus && returnFocus.focus && document.contains(returnFocus)) {
            try { returnFocus.focus({ preventScroll: true }); } catch (err) { returnFocus.focus(); }
        }
        returnFocus = null;
    }

    /* Where focus was when the prompt appeared: it goes back there when the prompt closes. */
    var promptReturn = null;

    function usable(node) {
        return !!(node && node.focus && node !== document.body && document.contains(node) && !node.disabled &&
            !(node.closest && node.closest("[hidden]")) && (!node.getClientRects || node.getClientRects().length > 0));
    }

    /* restore: put focus back (Not now, Escape); starting the tour leaves it to the tour. */
    function dismissPrompt(restore) {
        var node = document.getElementById("ss-tour-prompt");
        var back = promptReturn;
        promptReturn = null;
        if (!node) { return; }
        var hadFocus = node.contains(document.activeElement);
        node.remove();
        if (!restore || !(hadFocus || !document.activeElement || document.activeElement === document.body)) { return; }
        /* Where you were; else the first starter on the home screen, the canvas, or the ⋯ menu. */
        var E = editor();
        var target = [back, $("#ss-home .ss-hm-preset"), $("#ss-home .ss-hm-card__open"),
            E && E.model && E.model() ? $("#ss-canvas-wrap") : null, $("#ss-btn-more")].filter(usable)[0];
        if (target) {
            try { target.focus({ preventScroll: true }); } catch (err) { target.focus(); }
        }
    }

    function offerFirstRun() {
        checkSeen().then(function (seen) {
            if (seen || document.getElementById("ss-tour-prompt")) { return; }
            showPrompt();
        });
    }

    function showPrompt() {
        var box = document.createElement("div");
        box.id = "ss-tour-prompt";
        box.className = "ss-tour-prompt";
        /* A small non-modal dialog: screen readers announce it by name and text when it takes focus. */
        box.setAttribute("role", "dialog");
        box.setAttribute("aria-modal", "false");
        box.setAttribute("aria-label", "Take the tour?");
        box.setAttribute("aria-describedby", "ss-tour-prompt-text");
        box.innerHTML =
            "<p id=\"ss-tour-prompt-text\">New here? A short tour points at the main parts of Spore Studio. You can open it later from the ⋯ menu (Take the tour).</p>" +
            '<div class="ss-tour-prompt__actions">' +
            '<button type="button" class="ss-btn ss-btn--ghost" data-act="later">Not now</button>' +
            (window.SporeGuideRunner ? '<button type="button" class="ss-btn" data-act="ask" title="Build an overlay step by step, with help">Help me build one</button>' : "") +
            '<button type="button" class="ss-btn ss-btn--primary" data-act="start">Start tour</button>' +
            "</div>";
        box.querySelector("[data-act=later]").addEventListener("click", function () {
            markSeen();
            dismissPrompt(true);
        });
        box.querySelector("[data-act=start]").addEventListener("click", startTour);
        var askBtn = box.querySelector("[data-act=ask]");
        if (askBtn) {
            askBtn.addEventListener("click", function () {
                markSeen();
                dismissPrompt(false);
                window.SporeGuideRunner.ask();
            });
        }
        /* Escape closes it for now (it is offered again next time, like an Escape out of the tour). */
        box.addEventListener("keydown", function (ev) {
            if (ev.key !== "Escape") { return; }
            ev.preventDefault();
            ev.stopPropagation();
            dismissPrompt(true);
        });
        document.body.appendChild(box);
        /* Take focus, politely: not from someone already typing in a field. */
        var active = document.activeElement;
        var typing = active && active !== document.body &&
            (/^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName || "") || active.isContentEditable);
        if (!typing) {
            promptReturn = active && active !== document.body ? active : null;
            var startBtn = box.querySelector("[data-act=start]");
            try { startBtn.focus({ preventScroll: true }); } catch (err) { startBtn.focus(); }
        }
        /* Not marked seen just for showing: only "Not now", finishing the tour or
           skipping it counts, so an accidental Escape still offers it next time. */
    }

    function init() {
        var btn = document.getElementById("ss-btn-tour");
        if (btn) { btn.addEventListener("click", startTour); }
        /* Before the button's own listeners run (studio_home.js hides the home screen in one). */
        document.addEventListener("click", function (ev) {
            if (!btn || ev.target !== btn || running) { return; }
            var api = shell();
            homeAtClick = !!(api && api.homeVisible && api.homeVisible());
        }, true);
        setTimeout(offerFirstRun, 700);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
