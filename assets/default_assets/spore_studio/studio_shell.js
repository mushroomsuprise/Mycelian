/*
 * Spore Studio shell: the icon rail and its side panel (Add, Layers, Media), the
 * Template settings sheet, the inspector's nothing-selected summary, the topbar's
 * template switcher and "⋯" menu, the All templates host and the shared popup menu.
 *
 * Loaded after spore_ui.js and before editor.js. editor.js reports changes through
 * SporeStudioShell._editorChanged() and exposes what the shell needs on
 * window.SporeStudioEditor; container_editor.js fires "spore-studio:mode".
 *
 * Public API (window.SporeStudioShell): openPanel / collapsePanel / activePanel,
 * openSettings / closeSettings / settingsOpen, showInspectorTab, showHome / hideHome /
 * homeVisible, menu, plus showTab (old tab names) and reveal (open whatever shows a node).
 * Events on document: spore-studio:panel, spore-studio:settings, spore-studio:home.
 */
(function () {
    "use strict";

    var PANELS = ["add", "layers", "media"];
    var SECTIONS = ["general", "streamdeck", "sourcecontrols", "code", "versions", "share"];
    /* Inspector tab name -> the data-tab of its .ss-tab (ids stay as they were). */
    var INSPECTOR_TABS = { design: "properties", behavior: "bindings", motion: "motion" };
    /* Tab names used before the redesign (and by other files) -> where they live now. */
    var TAB_COMPAT = {
        properties: { inspector: "design" },
        design: { inspector: "design" },
        bindings: { inspector: "behavior" },
        behavior: { inspector: "behavior" },
        motion: { inspector: "motion" },
        animations: { inspector: "motion" },
        canvas: { settings: "general" },
        general: { settings: "general" },
        streamdeck: { settings: "streamdeck" },
        sourcecontrols: { settings: "sourcecontrols" },
        advanced: { settings: "code" },
        code: { settings: "code" },
        share: { settings: "share" }
    };
    var PANEL_KEY = "mycelian-spore-shell-panel";
    var COLLAPSED_KEY = "mycelian-spore-shell-collapsed";
    var NARROW_PX = 1366;
    var HELP_TOPIC = "spore_studio_overview";
    var SCENES_HELP_TOPIC = "spore_studio_containers";
    var IS_MAC = /Mac|iPhone|iPad/.test((window.navigator && navigator.platform) || "");

    var state = {
        panel: "add",
        collapsed: false,
        narrow: false,
        settingsOpen: false,
        section: "general",
        release: null,
        home: false,
        pendingPanel: null,
        pendingSettings: null,
        summaryBuilt: false
    };
    var openMenu = null;

    function $(sel, root) { return (root || document).querySelector(sel); }
    function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
    function root() { return document.getElementById("ss-root"); }
    function ui() { return window.SporeUI || null; }
    function editor() { return window.SporeStudioEditor || null; }
    function model() { var e = editor(); return e && e.model ? e.model() : null; }
    /* The editor is there and has no template open (first run, after a delete). */
    function nothingOpen() { var e = editor(); return !!(e && e.model && !e.model()); }

    function emit(name, detail) {
        try {
            document.dispatchEvent(new CustomEvent(name, { detail: detail }));
        } catch (err) {
            /* Old engines: no CustomEvent constructor. */
            try {
                var ev = document.createEvent("CustomEvent");
                ev.initCustomEvent(name, false, false, detail);
                document.dispatchEvent(ev);
            } catch (err2) { /* nothing listens then */ }
        }
    }

    /* editor.js's prefs helper also stores on the server (the desktop window drops localStorage). */
    function prefs() {
        if (window.SporeUiPrefs) { return window.SporeUiPrefs; }
        return {
            get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
            set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) { /* session only */ } },
            on: function () {}
        };
    }

    function mode() {
        var r = root();
        return r && r.classList.contains("ss-root--containers") ? "containers" : "templates";
    }

    function isNarrow() { return (window.innerWidth || 0) > 0 && window.innerWidth < NARROW_PX; }

    function tip(node, text) {
        if (!node) { return; }
        if (window.SporeStudioTips && window.SporeStudioTips.bind) {
            window.SporeStudioTips.bind(node, text);
        } else {
            node.title = text;
        }
    }

    function shortcut(text) {
        var U = ui();
        if (U && U.shortcut) { return U.shortcut(text); }
        if (!IS_MAC) { return text; }
        return text.replace(/Ctrl\+Shift\+/g, "⇧⌘").replace(/Ctrl\+/g, "⌘");
    }

    /* ------------------------------------------------------------ rail and panel */

    function applyPanel() {
        var r = root();
        if (!r) { return; }
        var inScenes = mode() === "containers";
        r.classList.toggle("ss-root--panel-collapsed", !!state.collapsed);
        r.classList.toggle("ss-root--narrow", !!state.narrow);
        $$(".ss-shell-panel[data-panel]").forEach(function (p) {
            var name = p.getAttribute("data-panel");
            p.classList.toggle("is-active", inScenes ? name === "scenes" : name === state.panel);
        });
        $$(".ss-rail__item[data-rail]").forEach(function (item) {
            var name = item.getAttribute("data-rail");
            if (!item.hasAttribute("aria-pressed")) { return; }
            var on;
            if (name === "scenes") { on = inScenes; }
            else { on = !inScenes && !state.collapsed && name === state.panel; }
            item.setAttribute("aria-pressed", on ? "true" : "false");
            item.classList.toggle("is-active", on);
        });
        var host = document.getElementById("ss-panel-host");
        if (host) { host.setAttribute("aria-hidden", state.collapsed ? "true" : "false"); }
    }

    function savePanelPrefs() {
        var p = prefs();
        p.set(PANEL_KEY, state.panel);
        /* A narrow window starts collapsed on its own; only wide-window choices are remembered. */
        if (!state.narrow) { p.set(COLLAPSED_KEY, state.collapsed ? "1" : "0"); }
    }

    function openPanel(name) {
        if (PANELS.indexOf(name) < 0) { return false; }
        if (mode() === "containers") {
            /* Leaving Scenes goes through its own unsaved-changes check first. */
            state.pendingPanel = name;
            state.pendingSettings = null;
            leaveScenes();
            return false;
        }
        var changed = state.panel !== name || state.collapsed;
        state.panel = name;
        state.collapsed = false;
        applyPanel();
        savePanelPrefs();
        if (changed) { emit("spore-studio:panel", { name: name }); }
        return true;
    }

    function collapsePanel() {
        if (state.collapsed) { return; }
        state.collapsed = true;
        applyPanel();
        savePanelPrefs();
        emit("spore-studio:panel", { name: null });
    }

    function activePanel() {
        if (mode() === "containers" || state.collapsed) { return null; }
        return state.panel;
    }

    function clickModeButton(which) {
        var btn = document.getElementById(which === "containers" ? "ss-mode-containers" : "ss-mode-templates");
        if (btn) { btn.click(); }
    }

    /* Leave Scenes for the panel or settings asked for (onModeChanged opens it). "Keep editing"
       in the unsaved-changes question forgets the request. */
    function leaveScenes() {
        var C = window.MycelianContainerEditor;
        if (!C || !C.setMode) { clickModeButton("templates"); return; }
        function forget() { state.pendingPanel = null; state.pendingSettings = null; }
        C.setMode("templates").then(function (ok) { if (!ok) { forget(); } }, forget);
    }

    function onRailClick(name) {
        if (name === "help") { openHelp(); return; }
        if (name === "settings") { openSettings("general"); return; }
        if (name === "scenes") {
            if (mode() === "containers") {
                if (state.collapsed) { state.collapsed = false; applyPanel(); savePanelPrefs(); }
                else { collapsePanel(); }
                return;
            }
            state.pendingPanel = null;
            state.pendingSettings = null;
            clickModeButton("containers");
            return;
        }
        if (mode() !== "containers" && !state.collapsed && state.panel === name) {
            collapsePanel();
            return;
        }
        openPanel(name);
    }

    /* After a mode switch (container_editor.js applyMode). */
    function onModeChanged() {
        var m = mode();
        if (m === "containers" && state.settingsOpen) { closeSettings(); }
        /* Narrow windows: Scenes opens with its library showing (that is how templates are added);
           back in templates the panel floats closed again. */
        if (state.narrow) { state.collapsed = m !== "containers"; }
        if (m === "templates") {
            var pending = state.pendingPanel;
            var pendingSettings = state.pendingSettings;
            state.pendingPanel = null;
            state.pendingSettings = null;
            if (pending) { openPanel(pending); }
            if (pendingSettings) { openSettings(pendingSettings); }
        } else {
            state.pendingPanel = null;
            state.pendingSettings = null;
        }
        applyPanel();
        renderSummary();
        updateSwitchers();
        syncRailSettings();
    }

    function onResize() {
        var narrow = isNarrow();
        if (narrow === state.narrow) { return; }
        state.narrow = narrow;
        if (narrow) {
            state.collapsed = true;
        } else {
            state.collapsed = prefs().get(COLLAPSED_KEY) === "1";
        }
        applyPanel();
    }

    /* Narrow windows: the panel floats over the canvas, so a click elsewhere or Esc closes it. */
    function panelFloating() { return state.narrow && !state.collapsed; }

    function inOverlayLayer(t) {
        return !!(t && t.closest && t.closest(".ss-menu, .ss-create-overlay, .ss-sheet-overlay, .ss-js-dialog, " +
            ".mcp-pop, .ss-guide, .ss-tour-card, .ss-tour-blocker, .ss-preview-dialog, .ss-tip-bubble"));
    }

    function onDocMouseDown(ev) {
        if (!panelFloating()) { return; }
        var t = ev.target && ev.target.nodeType === 1 ? ev.target : null;
        if (!t || !t.closest) { return; }
        if (t.closest("#ss-panel-host, #ss-rail") || inOverlayLayer(t)) { return; }
        collapsePanel();
    }

    function blockingLayerOpen() {
        var U = ui();
        return !!((U && U.modalOpen && U.modalOpen()) || openMenu ||
            (document.body && document.body.classList.contains("ss-tour-running")) ||
            document.querySelector(".mcp-pop"));
    }

    function onDocKeyDown(ev) {
        /* F1 opens help (as the rail's Help button does), from anywhere but the tour. */
        if (ev.key === "F1" && !ev.defaultPrevented && !ev.altKey && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey) {
            ev.preventDefault();
            if (!(document.body && document.body.classList.contains("ss-tour-running"))) { openHelp(); }
            return;
        }
        if (ev.key !== "Escape" || ev.defaultPrevented) { return; }
        if (state.home && !blockingLayerOpen()) { if (homeCanClose()) { hideHome(); homeLeftFocus(); } return; }
        if (!panelFloating() || blockingLayerOpen()) { return; }
        /* In Scenes, Esc first clears the scene editor's selection; with nothing selected it closes the library. */
        var scenes = window.MycelianContainerEditor;
        if (mode() !== "templates" && scenes && scenes.hasSelection && scenes.hasSelection()) { return; }
        var host = document.getElementById("ss-panel-host");
        var hadFocus = !!(host && host.contains(document.activeElement));
        collapsePanel();
        if (hadFocus) {
            var opener = document.getElementById(mode() === "containers" ? "ss-rail-scenes" : "ss-rail-" + state.panel);
            if (opener) { try { opener.focus(); } catch (err) {} }
        }
    }

    /* ------------------------------------------------------------ help */

    function embedded() {
        try { return window.self !== window.top; } catch (err) { return true; }
    }

    /* Inside the Mycelian window the app opens its help window (ui_shortcuts.py listens).
       No topic: the page you're on (Scenes has its own). */
    function openHelp(topic) {
        topic = topic || (mode() === "containers" ? SCENES_HELP_TOPIC : HELP_TOPIC);
        if (embedded() && window.parent && window.parent.postMessage) {
            try {
                window.parent.postMessage({ type: "mycelian-open-help", source: "mycelian-spore-editor", topic: topic }, "*");
                return true;
            } catch (err) { /* fall through */ }
        }
        var notify = window.sporeNotify;
        var msg = {
            type: "info",
            title: "Help is in the Mycelian app",
            message: "Open Mycelian and press the Help button (or F1) to read " +
                (topic === SCENES_HELP_TOPIC ? "about Scenes." : "“Spore Studio overview”."),
            dedupe: "spore_help_external"
        };
        if (typeof notify === "function") { notify(msg); }
        else if (editor() && editor().notify) { editor().notify(msg); }
        return false;
    }

    /* ------------------------------------------------------------ inspector */

    function showInspectorTab(name) {
        var dataTab = INSPECTOR_TABS[name] || (TAB_COMPAT[name] && INSPECTOR_TABS[TAB_COMPAT[name].inspector]);
        if (!dataTab) { return false; }
        var tab = $('.ss-tab[data-tab="' + dataTab + '"]');
        if (!tab) { return false; }
        if (state.settingsOpen) { closeSettings(); }
        if (!tab.classList.contains("active")) { tab.click(); }
        return true;
    }

    /* Old tab names (walkthrough, notices, other files): inspector tab or a sheet section. */
    function showTab(name) {
        var where = TAB_COMPAT[String(name || "").toLowerCase()];
        if (!where) { return false; }
        if (where.inspector) { return showInspectorTab(where.inspector); }
        openSettings(where.settings);
        return true;
    }

    function activeInspectorTab() {
        var t = $("#ss-tabs-scroll .ss-tab.active");
        var dataTab = t ? t.getAttribute("data-tab") : "properties";
        for (var k in INSPECTOR_TABS) {
            if (INSPECTOR_TABS[k] === dataTab) { return k; }
        }
        return "design";
    }

    /* ------------------------------------------------------------ settings sheet */

    function sheet() { return document.getElementById("ss-settings"); }

    function openSettings(section) {
        if (SECTIONS.indexOf(section) < 0) { section = state.section || "general"; }
        if (mode() === "containers") {
            state.pendingSettings = section;
            state.pendingPanel = null;
            leaveScenes();
            return false;
        }
        var node = sheet();
        if (!node) { return false; }
        /* Nothing open (first run, after a delete): there are no settings to show. */
        if (nothingOpen()) { return false; }
        if (state.home) { hideHome(); }
        closeMenu();
        if (!state.settingsOpen) {
            state.settingsOpen = true;
            node.hidden = false;
            var U = ui();
            state.release = U && U.wireModal ? U.wireModal(node, closeSettings) : null;
            updateCounts();
            selectSection(section, true);
            /* wireModal focuses the first field; the section's nav item is a calmer start. */
            setTimeout(function () {
                if (!state.settingsOpen) { return; }
                var item = $('.ss-sheet__navitem[data-section="' + state.section + '"]', node);
                if (item) { try { item.focus(); } catch (err) {} }
            }, 45);
            emit("spore-studio:settings", { open: true, section: state.section });
        } else {
            selectSection(section, false);
            /* Focus follows when it sat on another nav item (a stale ring would mark the wrong one). */
            var focused = document.activeElement;
            if (focused && focused.classList && focused.classList.contains("ss-sheet__navitem") &&
                focused.getAttribute("data-section") !== state.section) {
                var item = $('.ss-sheet__navitem[data-section="' + state.section + '"]', node);
                if (item) { try { item.focus(); } catch (err) {} }
            }
        }
        return true;
    }

    function closeSettings() {
        if (!state.settingsOpen) { return; }
        state.settingsOpen = false;
        var node = sheet();
        if (node) { node.hidden = true; }
        var release = state.release;
        state.release = null;
        if (release) { release(); }
        emit("spore-studio:settings", { open: false, section: state.section });
    }

    function settingsOpen() { return !!state.settingsOpen; }

    function focusQuietly(node) {
        if (!node || !node.focus) { return; }
        try { node.focus({ preventScroll: true }); } catch (err) { node.focus(); }
    }

    function selectSection(section, quiet) {
        var node = sheet();
        if (!node) { return; }
        var changed = state.section !== section;
        state.section = section;
        $$(".ss-sheet__navitem", node).forEach(function (item) {
            var on = item.getAttribute("data-section") === section;
            item.setAttribute("aria-selected", on ? "true" : "false");
            item.tabIndex = on ? 0 : -1;
            item.classList.toggle("is-active", on);
        });
        $$(".ss-sheet__section", node).forEach(function (sec) {
            sec.hidden = sec.getAttribute("data-section") !== section;
        });
        var main = document.getElementById("ss-settings-main");
        if (main) { main.scrollTop = 0; }
        /* Panels built from the whole model are redrawn when shown, so they never show stale names. */
        var E = editor();
        if (E) {
            if (section === "streamdeck" && E.renderStreamdeckPanel) { E.renderStreamdeckPanel(); }
            if (section === "sourcecontrols" && E.renderSourceControlsPanel) { E.renderSourceControlsPanel(); }
        }
        if (section === "share") { renderShare(); }
        if (section === "versions" && window.SporeEarlierVersions) { window.SporeEarlierVersions.render(document.getElementById("ss-versions-list")); }
        if (!quiet && changed && state.settingsOpen) {
            emit("spore-studio:settings", { open: true, section: section });
        }
    }

    function counts(m) {
        m = m || {};
        var sd = m.streamdeck_options && m.streamdeck_options.actions;
        var sdCount = sd && typeof sd === "object" ? Object.keys(sd).length : 0;
        var dc = m.dynamic_controls && m.dynamic_controls.elements;
        var scCount = Array.isArray(dc) ? dc.length : 0;
        return { streamdeck: sdCount, sourcecontrols: scCount, code: codeLines(m.advanced_js) };
    }

    /* Lines of real code: the starter comment ("// Place advanced custom JavaScript below…")
       and blank lines don't count, so a template with only that says "Empty". */
    function codeLines(text) {
        var code = String(text || "").replace(/\/\*[\s\S]*?(\*\/|$)/g, "");
        return code.split(/\r\n|\r|\n/).filter(function (line) {
            var t = line.trim();
            return t && t.indexOf("//") !== 0;
        }).length;
    }

    function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

    function updateCounts() {
        var node = sheet();
        if (!node) { return; }
        var m = model();
        var c = counts(m);
        var texts = {
            general: "",
            /* Same words as the nothing-selected summary: a number, else "None" / "Empty". */
            streamdeck: m ? (c.streamdeck ? String(c.streamdeck) : "None") : "",
            sourcecontrols: m ? (c.sourcecontrols ? String(c.sourcecontrols) : "None") : "",
            code: m ? (c.code ? plural(c.code, "line", "lines") : "Empty") : "",
            share: ""
        };
        $$(".ss-sheet__count", node).forEach(function (span) {
            var t = texts[span.getAttribute("data-count")] || "";
            if (span.textContent !== t) { span.textContent = t; }
        });
        nameSheetNav(node, m ? c : null);
        var tname = document.getElementById("ss-settings-tname");
        if (tname) { tname.textContent = m ? m.template_name || "" : ""; }
        var del = document.getElementById("ss-settings-delete");
        var realDel = document.getElementById("ss-btn-delete");
        if (del && realDel) {
            del.disabled = !!realDel.disabled;
            del.title = realDel.disabled ? reasonOf(realDel) : "Delete this template";
        }
        var rename = document.getElementById("ss-gen-rename");
        if (rename) { rename.hidden = !canRename(m); }
        var save = document.getElementById("ss-settings-save");
        /* Not off while a save runs (focus would drop out of the sheet): a second save queues. */
        if (save) { save.disabled = !m; }
        if (state.settingsOpen && state.section === "share") { renderShare(); }
    }

    /* Older, handwritten overlays are renamed in Source Settings. */
    function canRename(m) { var E = editor(); return !!(m && !m.legacy && E && E.renameTemplate); }

    /* Screen readers hear "Stream Deck, 2 keys", not the badge glued on ("Stream Deck2"). */
    function nameSheetNav(node, c) {
        var spoken = c ? {
            streamdeck: plural(c.streamdeck, "key", "keys"),
            sourcecontrols: plural(c.sourcecontrols, "control", "controls"),
            code: c.code ? plural(c.code, "line", "lines") : "empty"
        } : {};
        $$(".ss-sheet__navitem", node).forEach(function (item) {
            var label = item.querySelector(".ss-sheet__navlabel");
            var count = item.querySelector(".ss-sheet__count");
            if (!label) { return; }
            if (count) { count.setAttribute("aria-hidden", "true"); }
            var more = spoken[item.getAttribute("data-section")];
            var name = (label.textContent || "").trim() + (more ? ", " + more : "");
            if (item.getAttribute("aria-label") !== name) { item.setAttribute("aria-label", name); }
        });
    }

    /* Why a button is off: editor.js keeps that in its tooltip (data-ss-tip) or aria-label. */
    function reasonOf(btn) {
        return btn.getAttribute("data-ss-tip") || btn.getAttribute("title") || "";
    }

    function overlayUrl(m) {
        if (!m || !m.template_name) { return ""; }
        return location.origin + "/" + encodeURIComponent(m.template_name);
    }

    function renderShare() {
        var m = model();
        var url = overlayUrl(m);
        var urlNode = document.getElementById("ss-share-url");
        if (urlNode) { urlNode.textContent = url || "Open a template first"; }
        var size = document.getElementById("ss-share-size");
        if (size) { size.textContent = m ? sizeText(m) : "–"; }
        var copy = document.getElementById("ss-share-copy");
        if (copy) { copy.disabled = !url; }
        var open = document.getElementById("ss-share-open");
        /* No window.open inside the app's frame; the address can be copied instead. */
        if (open) { open.hidden = embedded(); open.disabled = !url; }
        var obs = document.getElementById("ss-share-obs");
        if (obs) { obs.disabled = !url; }
        var unsaved = document.getElementById("ss-share-unsaved");
        var E = editor();
        if (unsaved) { unsaved.hidden = !(E && E.dirty && E.dirty()); }
        var dup = document.getElementById("ss-share-duplicate");
        if (dup) {
            var canDup = !!(m && !m.legacy);
            dup.disabled = !canDup;
            dup.title = canDup ? "Make a new template that starts as a copy of this one"
                : (m ? "Only Spore Studio templates can be copied here" : "Open a template first");
        }
        renderExport(m, !!(E && E.dirty && E.dirty()));
    }

    function exporter() { return window.SporeTemplateExport || null; }

    function busy(btn) { return btn.getAttribute("aria-busy") === "true"; }

    function renderExport(m, dirty) {
        var X = exporter();
        var verdict = X ? X.check(m) : { ok: false, reason: "Export isn't available" };
        var toDownloads = document.getElementById("ss-share-export");
        if (toDownloads) {
            toDownloads.disabled = !verdict.ok || busy(toDownloads);
            toDownloads.title = verdict.ok ? "Save a .mycelian file of this template in your Downloads folder" : verdict.reason;
        }
        var toFolder = document.getElementById("ss-share-export-to");
        if (toFolder) {
            /* The folder picker is the Mycelian window's; a browser tab has Downloads only. */
            toFolder.hidden = !(X && X.canChooseFolder());
            toFolder.disabled = !verdict.ok || busy(toFolder);
            toFolder.title = verdict.ok ? "Choose the folder to save the .mycelian file in" : verdict.reason;
        }
        var note = document.getElementById("ss-share-export-unsaved");
        if (note) { note.hidden = !(verdict.ok && dirty); }
    }

    /* One export at a time from the sheet; the buttons stay off until it finishes. */
    function runExport(how, btn) {
        var X = exporter();
        var m = model();
        if (!X || !X.check(m).ok || (btn && busy(btn))) { return; }
        if (btn) { btn.setAttribute("aria-busy", "true"); btn.disabled = true; }
        var job = how === "folder" ? X.toFolder(m.template_name) : X.toDownloads(m.template_name);
        Promise.resolve(job).then(done, done);
        function done() {
            if (btn) { btn.removeAttribute("aria-busy"); }
            renderShare();
        }
    }

    function copyText(text) {
        function fallback() {
            var ta = document.createElement("textarea");
            ta.value = text;
            ta.setAttribute("readonly", "");
            ta.style.position = "fixed";
            ta.style.opacity = "0";
            document.body.appendChild(ta);
            ta.select();
            var ok = false;
            try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
            ta.remove();
            return ok ? Promise.resolve() : Promise.reject(new Error("copy failed"));
        }
        try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                return navigator.clipboard.writeText(text).catch(fallback);
            }
        } catch (err) { /* fall back */ }
        return fallback();
    }

    function say(msg) {
        var E = editor();
        if (E && E.notify) { E.notify(msg); }
        else if (typeof window.sporeNotify === "function") { window.sporeNotify(msg); }
    }

    function wireSheet() {
        var node = sheet();
        if (!node) { return; }
        $$(".ss-sheet__navitem", node).forEach(function (item) {
            item.addEventListener("click", function () { selectSection(item.getAttribute("data-section")); });
        });
        var nav = $(".ss-sheet__nav", node);
        if (nav) {
            nav.addEventListener("keydown", function (ev) {
                var items = $$(".ss-sheet__navitem", node);
                var at = items.indexOf(ev.target);
                if (at < 0) { return; }
                var to = null;
                if (ev.key === "ArrowDown" || ev.key === "ArrowRight") { to = (at + 1) % items.length; }
                else if (ev.key === "ArrowUp" || ev.key === "ArrowLeft") { to = (at - 1 + items.length) % items.length; }
                else if (ev.key === "Home") { to = 0; }
                else if (ev.key === "End") { to = items.length - 1; }
                if (to === null) { return; }
                ev.preventDefault();
                ev.stopPropagation();
                items[to].click();
                try { items[to].focus(); } catch (err) {}
            });
        }
        var done = document.getElementById("ss-settings-done");
        if (done) { done.addEventListener("click", closeSettings); }
        /* The topbar's Save sits under the sheet's backdrop: the same save, without closing. */
        var save = document.getElementById("ss-settings-save");
        if (save) {
            save.addEventListener("click", function () {
                var E = editor();
                if (E && E.save) { E.save(); return; }
                var real = document.getElementById("ss-btn-save");
                if (real && !real.disabled) { real.click(); }
            });
        }
        var del = document.getElementById("ss-settings-delete");
        if (del) {
            del.addEventListener("click", function () {
                var real = document.getElementById("ss-btn-delete");
                if (real && !real.disabled) { real.click(); }
            });
        }
        var copy = document.getElementById("ss-share-copy");
        if (copy) {
            copy.addEventListener("click", function () {
                var url = overlayUrl(model());
                if (!url) { return; }
                copyText(url).then(function () {
                    say({ type: "success", title: "Address copied", message: url, dedupe: "spore_share_copy" });
                }, function () {
                    say({ type: "warning", title: "Couldn't copy the address", message: "Select it and copy it by hand: " + url });
                });
            });
        }
        var rename = document.getElementById("ss-gen-rename");
        if (rename) {
            rename.addEventListener("click", function () {
                if (canRename(model())) { editor().renameTemplate(model().template_name).then(updateCounts); }
            });
        }
        var obs = document.getElementById("ss-share-obs");
        if (obs) { obs.addEventListener("click", function () { if (editor() && editor().addToObs) { editor().addToObs(); } }); }
        var open = document.getElementById("ss-share-open");
        if (open) {
            open.addEventListener("click", function () {
                var url = overlayUrl(model());
                if (url) { window.open(url, "_blank"); }
            });
        }
        var dup = document.getElementById("ss-share-duplicate");
        if (dup) {
            dup.addEventListener("click", function () {
                var E = editor();
                if (E && E.duplicateTemplate) { closeSettings(); E.duplicateTemplate(); }
            });
        }
        var exp = document.getElementById("ss-share-export");
        if (exp) { exp.addEventListener("click", function () { runExport("downloads", exp); }); }
        var expTo = document.getElementById("ss-share-export-to");
        if (expTo) { expTo.addEventListener("click", function () { runExport("folder", expTo); }); }
    }

    /* ------------------------------------------------------------ nothing-selected summary */

    function sizeText(m) {
        var d = (m && m.design) || {};
        return (d.width || 0) + " × " + (d.height || 0);
    }

    /* What kind of template it is, in one word: Legacy, Alert (waits its turn) or Overlay (plays right away). */
    function templateKind(m) {
        if (!m) { return ""; }
        if (m.legacy) { return "Legacy"; }
        if (m.alert_system === "instant") { return "Overlay"; }
        if (m.alert_system === "queue") { return "Alert"; }
        return "Template";
    }

    function whenItPlays(m) {
        if (!m) { return ""; }
        /* Legacy templates keep this in their own settings; the sheet's cards are locked for them. */
        if (m.legacy) { return "Set in the template's own settings"; }
        var how = m.alert_system === "instant" ? "Plays right away" : "Waits its turn";
        var secs = Number(m.duration_seconds);
        if (!isFinite(secs) || secs <= 0) { return how; }
        /* The length the overlay really uses: never under the minimum its timeline needs. */
        var E = editor();
        var info = E && E.durationInfo ? E.durationInfo() : null;
        if (info && info.timed && isFinite(info.min)) { secs = Math.max(secs, info.min); }
        return how + " · " + secs.toFixed(1) + " s";
    }

    var SUMMARY_ROWS = [
        { key: "canvas", section: "general", icon: "frame", label: "Canvas size" },
        { key: "plays", section: "general", icon: "queue", label: "When it plays", anchor: "#ss-duration-seconds" },
        { key: "streamdeck", section: "streamdeck", icon: "keypad", label: "Stream Deck" },
        { key: "sourcecontrols", section: "sourcecontrols", icon: "toggle", label: "Source Controls" },
        { key: "code", section: "code", icon: "code", label: "Custom code" }
    ];

    function icon(name) { var U = ui(); return U && U.icon ? U.icon(name) : ""; }

    function buildSummary(host) {
        host.innerHTML =
            '<div class="ss-tsum__card">' +
            '<div class="ss-tsum__icon">' + icon("file") + "</div>" +
            '<div class="ss-tsum__text"><div class="ss-tsum__name" data-tsum="name"></div>' +
            '<div class="ss-tsum__sub" data-tsum="sub"></div></div></div>' +
            '<p class="ss-tsum__hint">Nothing selected. Click something on the canvas to edit it, or change the template here.</p>' +
            '<div class="ss-tsum__rows"></div>';
        var rows = host.querySelector(".ss-tsum__rows");
        SUMMARY_ROWS.forEach(function (row) {
            var b = document.createElement("button");
            b.type = "button";
            b.className = "ss-tsum__row";
            b.setAttribute("data-tsum-row", row.key);
            b.innerHTML = '<span class="ss-tsum__ricon">' + icon(row.icon) + "</span>" +
                '<span class="ss-tsum__rlabel"></span><span class="ss-tsum__rvalue"></span>' +
                '<span class="ss-tsum__chev">' + icon("chevron") + "</span>";
            b.querySelector(".ss-tsum__rlabel").textContent = row.label;
            b.addEventListener("click", function () {
                if (openSettings(row.section) && row.anchor) {
                    scrollSheetTo(row.anchor);
                    /* Again once the sheet has put focus in it (focusing scrolls to the top). */
                    setTimeout(function () { if (state.settingsOpen) { scrollSheetTo(row.anchor); } }, 80);
                }
            });
            rows.appendChild(b);
        });
        var all = document.createElement("button");
        all.type = "button";
        all.className = "ss-btn ss-btn--block ss-tsum__all";
        all.innerHTML = icon("gear") + "<span>Open all template settings</span>";
        all.addEventListener("click", function () { openSettings("general"); });
        host.appendChild(all);
        state.summaryBuilt = true;
    }

    function setText(node, text) { if (node && node.textContent !== text) { node.textContent = text; } }

    /* Bring a part of the open sheet section into view (its card, from the top of the sheet). */
    function scrollSheetTo(selector) {
        var main = document.getElementById("ss-settings-main");
        var target = $(selector, sheet() || document);
        if (!main || !target) { return; }
        var card = target.closest(".ss-gen-block, .ss-form-row, .ss-field") || target;
        var top = card.getBoundingClientRect().top - main.getBoundingClientRect().top + main.scrollTop - 12;
        main.scrollTop = Math.max(0, top);
    }

    function renderSummary() {
        var host = document.getElementById("ss-template-summary");
        var r = root();
        if (!host || !r) { return; }
        var E = editor();
        var m = model();
        var sel = E && E.selectedElement ? E.selectedElement() : null;
        var show = !!m && !sel && mode() === "templates";
        r.classList.toggle("ss-root--nothing-selected", show);
        host.hidden = !show;
        if (!show) { return; }
        if (!state.summaryBuilt) { buildSummary(host); }
        var c = counts(m);
        var els = Array.isArray(m.elements) ? m.elements.length : 0;
        setText(host.querySelector('[data-tsum="name"]'), m.template_name || "");
        setText(host.querySelector('[data-tsum="sub"]'), templateKind(m) + " · " +
            plural(els, m.legacy ? "setting" : "element", m.legacy ? "settings" : "elements"));
        var values = {
            canvas: sizeText(m),
            plays: whenItPlays(m),
            streamdeck: c.streamdeck ? plural(c.streamdeck, "key", "keys") : "None",
            sourcecontrols: c.sourcecontrols ? plural(c.sourcecontrols, "control", "controls") : "None",
            code: c.code ? plural(c.code, "line", "lines") : "Empty"
        };
        SUMMARY_ROWS.forEach(function (row) {
            var b = host.querySelector('[data-tsum-row="' + row.key + '"]');
            if (!b) { return; }
            setText(b.querySelector(".ss-tsum__rvalue"), values[row.key]);
            b.setAttribute("aria-label", row.label + ": " + values[row.key] + ". Opens Template settings.");
        });
    }

    /* ------------------------------------------------------------ topbar */

    function updateSwitchers() {
        var m = model();
        var name = document.getElementById("ss-switcher-name");
        var meta = document.getElementById("ss-switcher-meta");
        if (name) { setText(name, m ? m.template_name || "" : "No template"); }
        if (meta) {
            var parts = [];
            if (m) {
                parts.push(templateKind(m));
                parts.push(sizeText(m).replace(/ × /, "×"));
            }
            setText(meta, parts.length ? "· " + parts.join(" · ") : "");
        }
        var sel = document.getElementById("mc-container-select");
        var mcName = document.getElementById("mc-switcher-name");
        var mcMeta = document.getElementById("mc-switcher-meta");
        if (sel && mcName) {
            var opt = sel.options && sel.selectedIndex >= 0 ? sel.options[sel.selectedIndex] : null;
            var text = opt ? String(opt.textContent || "") : "";
            var m2 = /^(.*?)\s+(\/\S*)$/.exec(text);
            setText(mcName, m2 ? m2[1] : (text || "No scene"));
            if (mcMeta) { setText(mcMeta, m2 ? "· " + m2[2] : ""); }
        }
    }

    function moreItems() {
        function park(id) { return document.getElementById(id); }
        function viaButton(id, label, iconName, extra) {
            var btn = park(id);
            var item = { label: label, icon: iconName, disabled: !btn || !!btn.disabled,
                onSelect: function () { if (btn && !btn.disabled) { btn.click(); } } };
            if (btn && btn.disabled) { item.title = reasonOf(btn); }
            for (var k in extra || {}) { item[k] = extra[k]; }
            return item;
        }
        var guides = window.SporeGuideRunner;
        var howTo = guides ? { label: "How do I…?", icon: "question", title: "Build an overlay step by step, with help",
            onSelect: function () { focusQuietly(park("ss-btn-more")); guides.ask(); } } : null;
        if (mode() === "containers") {
            return [
                viaButton("mc-btn-create", "New scene", "plus"),
                viaButton("mc-btn-duplicate", "Duplicate scene", "copy"),
                viaButton("mc-btn-obs", "Add to OBS", "scenes"),
                "-",
                howTo,
                viaButton("ss-btn-tour", "Take the tour", "compass"),
                "-",
                viaButton("mc-btn-delete", "Delete scene", "trash", { danger: true })
            ].filter(Boolean);
        }
        var m = model();
        var E = editor();
        return [
            viaButton("ss-btn-create", "New template", "plus"),
            {
                label: "Duplicate template", icon: "copy",
                disabled: !(m && !m.legacy && E && E.duplicateTemplate),
                title: m && m.legacy ? "Only Spore Studio templates can be copied here" : "",
                onSelect: function () { E.duplicateTemplate(); }
            },
            { label: "Rename template…", icon: "type", disabled: !canRename(m),
                title: m && m.legacy ? "Rename a legacy template in Source Settings" : "",
                onSelect: function () { E.renameTemplate(m.template_name); } },
            { label: "Add to OBS", icon: "scenes", disabled: !(m && E && E.addToObs), onSelect: function () { E.addToObs(); } },
            /* The picked item is gone with the menu: the sheet gives focus back to ⋯ when it closes. */
            { label: "Template settings", icon: "gear", disabled: nothingOpen(), title: nothingOpen() ? "Open a template first" : "",
                onSelect: function () { focusQuietly(park("ss-btn-more")); openSettings("general"); } },
            "-",
            howTo,
            viaButton("ss-btn-tour", "Take the tour", "compass"),
            "-",
            viaButton("ss-btn-delete", "Delete template", "trash", { danger: true })
        ].filter(Boolean);
    }

    function wireTopbar() {
        var more = document.getElementById("ss-btn-more");
        if (more) {
            more.addEventListener("click", function () {
                /* The press that started this click already closed the menu (menu()'s mousedown). */
                if (more.__ssMenuClosedAt && Date.now() - more.__ssMenuClosedAt < 400) { return; }
                if (openMenu && openMenu.anchor === more) { closeMenu(); return; }
                menu(more, moreItems(), { align: "end" });
            });
        }
        var home = document.getElementById("ss-btn-home");
        if (home) {
            home.addEventListener("click", function () {
                if (!state.home) { showHome(); } else if (homeCanClose()) { hideHome(); }
            });
        }
        var cmdk = document.getElementById("ss-cmdk-open");
        if (cmdk) {
            cmdk.addEventListener("click", function () { emit("spore-studio:cmdk", { source: "topbar" }); });
        }
        var kbd = document.getElementById("ss-cmdk-kbd");
        if (kbd) { kbd.textContent = IS_MAC ? "⌘K" : "Ctrl K"; }
        var mcSel = document.getElementById("mc-container-select");
        if (mcSel) {
            mcSel.addEventListener("change", function () { setTimeout(updateSwitchers, 0); });
            /* container_editor.js fills the list without a change event; follow it. */
            if (window.MutationObserver) {
                new MutationObserver(updateSwitchers).observe(mcSel, { childList: true, subtree: true, characterData: true });
            }
        }
    }

    /* ------------------------------------------------------------ home (placeholder) */

    function homeNode() { return document.getElementById("ss-home"); }

    /* studio_home.js builds the real home screen; this simple list is the fallback. */
    function homeModule() { return window.SporeStudioHome || null; }

    /* Nothing open (first run, after a delete): the home screen stays until something opens. */
    function homeCanClose() {
        var H = homeModule();
        return !(H && H.canClose) || !!H.canClose();
    }

    function renderHome() {
        var node = homeNode();
        if (!node) { return; }
        var H = homeModule();
        if (H && H.render) { H.render(node); return; }
        node.innerHTML = "";
        var wrap = document.createElement("div");
        wrap.className = "ss-home__inner";
        var head = document.createElement("div");
        head.className = "ss-home__head";
        var h = document.createElement("h2");
        h.className = "ss-home__title";
        h.textContent = "All templates";
        head.appendChild(h);
        var spacer = document.createElement("span");
        spacer.className = "ss-spacer";
        head.appendChild(spacer);
        var create = document.createElement("button");
        create.type = "button";
        create.className = "ss-btn ss-btn--primary";
        create.innerHTML = icon("plus") + "<span>New template</span>";
        create.addEventListener("click", function () {
            hideHome();
            var real = document.getElementById("ss-btn-create");
            if (real) { real.click(); }
        });
        head.appendChild(create);
        var back = document.createElement("button");
        back.type = "button";
        back.className = "ss-btn";
        back.innerHTML = icon("x") + "<span>Back to the editor</span>";
        back.addEventListener("click", hideHome);
        head.appendChild(back);
        wrap.appendChild(head);
        var grid = document.createElement("div");
        grid.className = "ss-home__grid";
        var sel = document.getElementById("ss-template-select");
        var current = model() ? model().template_name : "";
        var options = sel ? Array.prototype.slice.call(sel.options || []) : [];
        options.forEach(function (opt) {
            var b = document.createElement("button");
            b.type = "button";
            b.className = "ss-home__card" + (opt.value === current ? " is-current" : "");
            var group = opt.parentNode && opt.parentNode.tagName === "OPTGROUP" ? opt.parentNode.getAttribute("label") : "";
            b.innerHTML = '<span class="ss-home__cardicon">' + icon("file") + '</span><span class="ss-home__cardtext">' +
                '<b></b><small></small></span>';
            b.querySelector("b").textContent = opt.value;
            b.querySelector("small").textContent = opt.value === current ? "Open now" : (group || "Template");
            b.addEventListener("click", function () {
                hideHome();
                if (!sel || opt.value === current) { return; }
                sel.value = opt.value;
                sel.dispatchEvent(new Event("change", { bubbles: true }));
            });
            grid.appendChild(b);
        });
        if (!options.length) {
            var empty = document.createElement("p");
            empty.className = "ss-home__empty";
            empty.textContent = "No templates yet. Click New template to make your first one.";
            grid.appendChild(empty);
        }
        wrap.appendChild(grid);
        node.appendChild(wrap);
    }

    function showHome() {
        var node = homeNode();
        if (!node) { return; }
        if (state.settingsOpen) { closeSettings(); }
        closeMenu();
        /* The template's Live preview window (editor.js) would float over the home screen. */
        emit("spore-studio:close-preview", {});
        renderHome();
        node.hidden = false;
        state.home = true;
        var r = root();
        if (r) { r.classList.add("ss-root--home"); }
        var first = node.querySelector("[data-home-focus]") || node.querySelector(".ss-home__card.is-current, .ss-home__card, .ss-btn");
        if (first) { try { first.focus(); } catch (err) {} }
        emit("spore-studio:home", { visible: true });
    }

    function hideHome() {
        if (!state.home) { return; }
        var node = homeNode();
        if (node) { node.hidden = true; }
        state.home = false;
        var r = root();
        if (r) { r.classList.remove("ss-root--home"); }
        emit("spore-studio:home", { visible: false });
    }

    function homeVisible() { return !!state.home; }

    /* Focus left on the hidden home screen (or nowhere) goes to "All templates", which opened it. */
    function homeLeftFocus() {
        var a = document.activeElement;
        var node = homeNode();
        if (a && a !== document.body && !(node && node.contains(a))) { return; }
        var btn = document.getElementById("ss-btn-home");
        if (btn) { try { btn.focus({ preventScroll: true }); } catch (err) { btn.focus(); } }
    }

    /* ------------------------------------------------------------ shared popup menu */

    /*
     * menu(anchor | {x, y}, items, opts): items are {label, icon, shortcut, danger, disabled,
     * checked, title, onSelect}, "-" for a separator or {note} for a line of explanation. Arrow keys /
     * Home / End move, Enter or Space picks, Esc / Tab / a click outside / scrolling closes.
     * The anchor gets aria-expanded. Returns { close, node }.
     */
    var menuNoteSeq = 0;
    function menu(anchor, items, opts) {
        opts = opts || {};
        closeMenu();
        var pop = document.createElement("div");
        pop.className = "ss-menu";
        pop.setAttribute("role", "menu");
        if (opts.label) { pop.setAttribute("aria-label", opts.label); }
        var buttons = [];
        (items || []).forEach(function (item) {
            if (item === "-" || (item && item.separator)) {
                var sep = document.createElement("div");
                sep.className = "ss-menu__sep";
                sep.setAttribute("role", "separator");
                pop.appendChild(sep);
                return;
            }
            if (!item) { return; }
            if (item.note) {
                // A line of explanation, not an action: read out as the menu's description.
                var note = document.createElement("div");
                note.className = "ss-menu__note";
                note.id = "ss-menu-note-" + (++menuNoteSeq);
                note.textContent = item.note;
                pop.appendChild(note);
                pop.setAttribute("aria-describedby", note.id);
                return;
            }
            var b = document.createElement("button");
            b.type = "button";
            b.className = "ss-menu__item" + (item.danger ? " is-danger" : "");
            /* checked: one of a few choices, marked as the one in use. */
            b.setAttribute("role", item.checked === undefined ? "menuitem" : "menuitemradio");
            if (item.checked !== undefined) {
                b.setAttribute("aria-checked", item.checked ? "true" : "false");
                b.classList.toggle("is-checked", !!item.checked);
            }
            b.tabIndex = -1;
            b.innerHTML = '<span class="ss-menu__icon">' + (item.icon ? icon(item.icon) : "") + "</span>" +
                '<span class="ss-menu__label"></span>' +
                (item.shortcut ? '<kbd class="ss-menu__kbd"></kbd>' : "");
            b.querySelector(".ss-menu__label").textContent = item.label || "";
            /* A one-line description under the name, shown in the menu (touch and keyboard never
               see a hover tooltip). */
            if (item.description) {
                var desc = document.createElement("span");
                desc.className = "ss-menu__desc";
                desc.textContent = item.description;
                b.querySelector(".ss-menu__label").insertAdjacentElement("afterend", desc);
                b.classList.add("has-desc");
            }
            if (item.shortcut) { b.querySelector(".ss-menu__kbd").textContent = shortcut(item.shortcut); }
            if (item.title && !item.disabled) { b.title = item.title; }
            if (item.disabled) {
                b.disabled = true;
                b.setAttribute("aria-disabled", "true");
            }
            b.addEventListener("click", function (ev) {
                ev.preventDefault();
                if (item.disabled) { return; }
                /* Focus goes back to what opened the menu first, so a dialog the action opens
                   returns there when it closes (and nothing is left focusing a removed item). */
                closeMenu();
                if (typeof item.onSelect === "function") {
                    try { item.onSelect(); } catch (err) { console.error("Menu action failed", err); }
                }
            });
            b.addEventListener("mousemove", function () {
                if (!b.disabled && document.activeElement !== b) { try { b.focus({ preventScroll: true }); } catch (err) { b.focus(); } }
            });
            buttons.push(b);
            pop.appendChild(b);
            if (item.disabled && item.title) {
                var why = document.createElement("div");
                why.className = "ss-menu__why";
                why.id = "ss-menu-why-" + buttons.length;
                why.setAttribute("role", "none");
                why.textContent = item.title;
                b.setAttribute("aria-describedby", why.id);
                pop.appendChild(why);
            }
        });
        document.body.appendChild(pop);

        var anchorEl = anchor && anchor.nodeType === 1 ? anchor : null;
        /* A menu opened at a point (right-click, Shift+F10) hands focus back to what had it. */
        var before = document.activeElement;
        var returnTo = anchorEl || (before && before !== document.body && !pop.contains(before) ? before : null);
        positionMenu(pop, anchorEl, anchor, opts);
        if (anchorEl) { anchorEl.setAttribute("aria-expanded", "true"); }

        function enabled() { return buttons.filter(function (b) { return !b.disabled; }); }
        function focusAt(i) {
            var list = enabled();
            if (!list.length) { return; }
            var b = list[(i + list.length) % list.length];
            try { b.focus({ preventScroll: true }); } catch (err) { b.focus(); }
            // A long menu in a low window scrolls.
            if (b.scrollIntoView && pop.scrollHeight > pop.clientHeight) { try { b.scrollIntoView({ block: "nearest" }); } catch (err2) {} }
        }
        function onKey(ev) {
            var list = enabled();
            var at = list.indexOf(document.activeElement);
            if (ev.key === "ArrowDown") { focusAt(at + 1); }
            else if (ev.key === "ArrowUp") { focusAt(at < 0 ? -1 : at - 1); }
            else if (ev.key === "Home") { focusAt(0); }
            else if (ev.key === "End") { focusAt(-1); }
            else if (ev.key === "Enter" || ev.key === " ") {
                if (at >= 0) { list[at].click(); } else { focusAt(0); }
            }
            else if (ev.key === "Escape") { closeMenu(); }
            /* Tab moves on from the menu's opener (not from the top of the page). */
            else if (ev.key === "Tab") { closeMenu(); return; }
            else { return; }
            ev.preventDefault();
            ev.stopPropagation();
            if (ev.stopImmediatePropagation) { ev.stopImmediatePropagation(); }
        }
        function onDown(ev) {
            var t = ev.target;
            if (t && pop.contains(t)) { return; }
            /* A press on the anchor closes here; its click must not open the menu again. */
            if (anchorEl && t && anchorEl.contains(t)) { anchorEl.__ssMenuClosedAt = Date.now(); }
            closeMenu(true);
        }
        function onScroll(ev) {
            if (ev && ev.target && ev.target.nodeType === 1 && pop.contains(ev.target)) { return; }
            closeMenu(true);
        }
        function onResize() { closeMenu(true); }
        window.addEventListener("keydown", onKey, true);
        document.addEventListener("mousedown", onDown, true);
        window.addEventListener("scroll", onScroll, true);
        window.addEventListener("resize", onResize);
        var handle = {
            node: pop,
            anchor: anchorEl,
            returnTo: returnTo,
            close: function () { if (openMenu === handle) { closeMenu(); } },
            _teardown: function () {
                window.removeEventListener("keydown", onKey, true);
                document.removeEventListener("mousedown", onDown, true);
                window.removeEventListener("scroll", onScroll, true);
                window.removeEventListener("resize", onResize);
            }
        };
        openMenu = handle;
        if (!opts.noFocus) { focusAt(0); }
        return handle;
    }

    /* keepFocus: focus already moved on (a click elsewhere); otherwise it returns to the anchor
       (or what had it before a point menu). Focus inside the menu is never dropped with it. */
    function closeMenu(keepFocus) {
        var m = openMenu;
        if (!m) { return; }
        openMenu = null;
        m._teardown();
        var a = document.activeElement;
        var inMenu = !!(m.node && a && m.node.contains(a));
        if (m.node && m.node.parentNode) { m.node.parentNode.removeChild(m.node); }
        if (m.anchor) { m.anchor.setAttribute("aria-expanded", "false"); }
        var back = m.returnTo;
        if ((!keepFocus || inMenu) && back && back.isConnected !== false) {
            try { back.focus({ preventScroll: true }); } catch (err) { try { back.focus(); } catch (err2) {} }
        }
    }

    function positionMenu(pop, anchorEl, point, opts) {
        var vw = window.innerWidth || 1280;
        var vh = window.innerHeight || 800;
        var w = pop.offsetWidth || 220;
        var h = pop.offsetHeight || 200;
        var left;
        var top;
        if (anchorEl) {
            var r = anchorEl.getBoundingClientRect();
            left = opts.align === "end" ? r.right - w : r.left;
            top = r.bottom + 4;
            if (top + h > vh - 8 && r.top - 4 - h >= 8) { top = r.top - 4 - h; }
        } else {
            left = (point && point.x) || 0;
            top = (point && point.y) || 0;
            if (top + h > vh - 8) { top = Math.max(8, top - h); }
        }
        left = Math.max(8, Math.min(left, vw - w - 8));
        top = Math.max(8, Math.min(top, vh - h - 8));
        pop.style.left = left + "px";
        pop.style.top = top + "px";
    }

    function menuOpen() { return !!openMenu; }

    /* ------------------------------------------------------------ reveal (tour, palette) */

    /* Open whatever shows `target` (a node or selector): its panel, sheet section or inspector tab. */
    function reveal(target) {
        var node = typeof target === "string" ? $(target) : target;
        if (!node || !node.closest) { return false; }
        var panel = node.closest(".ss-shell-panel[data-panel]");
        if (panel) {
            var name = panel.getAttribute("data-panel");
            if (PANELS.indexOf(name) >= 0) { if (state.settingsOpen) { closeSettings(); } return openPanel(name) || activePanel() === name; }
            if (name === "scenes" && mode() === "containers" && state.collapsed) {
                state.collapsed = false;
                applyPanel();
                return true;
            }
            return name === "scenes" && mode() === "containers";
        }
        var sec = node.closest(".ss-sheet__section[data-section]");
        if (sec) { return openSettings(sec.getAttribute("data-section")); }
        var pane = node.closest(".ss-tab-pane");
        if (pane && pane.id) {
            var dataTab = pane.id.replace(/^ss-pane-/, "");
            for (var k in INSPECTOR_TABS) {
                if (INSPECTOR_TABS[k] === dataTab) { return showInspectorTab(k); }
            }
        }
        if (state.settingsOpen && !node.closest("#ss-settings")) { closeSettings(); }
        return false;
    }

    /* ------------------------------------------------------------ editor hook */

    /* editor.js calls this after renders, selection changes and model edits. */
    function editorChanged() {
        renderSummary();
        updateSwitchers();
        syncRailSettings();
        if (state.settingsOpen) { updateCounts(); }
        else {
            var del = document.getElementById("ss-settings-delete");
            var realDel = document.getElementById("ss-btn-delete");
            if (del && realDel) { del.disabled = !!realDel.disabled; }
        }
        if (state.home) { renderHome(); }
    }

    /* Template settings need a template: the rail item says so while nothing is open. */
    function syncRailSettings() {
        var item = document.getElementById("ss-rail-settings");
        if (!item) { return; }
        var off = nothingOpen() && mode() === "templates";
        if (item.getAttribute("aria-disabled") === (off ? "true" : null)) { return; }
        if (off) { item.setAttribute("aria-disabled", "true"); } else { item.removeAttribute("aria-disabled"); }
        var text = off ? "Template settings: open a template first"
            : "Template settings: size, timing, Stream Deck, Source Controls and custom code";
        /* Already bound: the tooltip reads the attribute when it shows. */
        if (item.getAttribute("data-ss-tip")) { item.setAttribute("data-ss-tip", text); } else { tip(item, text); }
    }

    /* ------------------------------------------------------------ init */

    function restorePrefs() {
        var p = prefs();
        var panel = p.get(PANEL_KEY);
        if (PANELS.indexOf(panel) >= 0) { state.panel = panel; }
        state.narrow = isNarrow();
        state.collapsed = state.narrow ? true : p.get(COLLAPSED_KEY) === "1";
        /* The server's copy (desktop app) arrives a moment later. */
        if (p.on) {
            p.on(PANEL_KEY, function (v) {
                if (PANELS.indexOf(v) >= 0 && v !== state.panel) { state.panel = v; applyPanel(); }
            });
            p.on(COLLAPSED_KEY, function (v) {
                if (state.narrow) { return; }
                state.collapsed = v === "1";
                applyPanel();
            });
        }
    }

    function init() {
        if (!root()) { return; }
        restorePrefs();
        $$(".ss-rail__item[data-rail]").forEach(function (item) {
            item.addEventListener("click", function () { onRailClick(item.getAttribute("data-rail")); });
            var label = item.textContent.replace(/\s+/g, " ").trim();
            if (label && !item.getAttribute("aria-label")) { item.setAttribute("aria-label", label); }
        });
        $$("[data-panel-close]").forEach(function (btn) {
            btn.addEventListener("click", function () {
                var rail = document.getElementById(mode() === "containers" ? "ss-rail-scenes" : "ss-rail-" + state.panel);
                if (mode() === "containers") {
                    state.collapsed = true;
                    applyPanel();
                    savePanelPrefs();
                } else {
                    collapsePanel();
                }
                /* The button just went away with its panel: the rail item that opens it again. */
                if (rail) { try { rail.focus({ preventScroll: true }); } catch (err) { rail.focus(); } }
            });
        });
        var host = document.getElementById("ss-panel-host");
        if (host) {
            /* A block dragged from the floating panel onto the canvas: get the panel out of the way. */
            host.addEventListener("dragend", function () { if (panelFloating()) { collapsePanel(); } });
        }
        wireTopbar();
        wireSheet();
        document.addEventListener("spore-studio:mode", onModeChanged);
        document.addEventListener("mousedown", onDocMouseDown, true);
        document.addEventListener("keydown", onDocKeyDown);
        window.addEventListener("resize", onResize);
        applyPanel();
        updateSwitchers();
        renderSummary();
        syncRailSettings();
    }

    window.SporeStudioShell = {
        openPanel: openPanel,
        collapsePanel: collapsePanel,
        activePanel: activePanel,
        openSettings: openSettings,
        closeSettings: closeSettings,
        settingsOpen: settingsOpen,
        settingsSection: function () { return state.section; },
        showInspectorTab: showInspectorTab,
        activeInspectorTab: activeInspectorTab,
        showHome: showHome,
        hideHome: hideHome,
        homeVisible: homeVisible,
        menu: menu,
        closeMenu: function () { closeMenu(); },
        menuOpen: menuOpen,
        showTab: showTab,
        reveal: reveal,
        openHelp: openHelp,
        templateKind: templateKind,
        TAB_COMPAT: TAB_COMPAT,
        _editorChanged: editorChanged
    };

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
