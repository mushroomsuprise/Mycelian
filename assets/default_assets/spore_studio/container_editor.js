/*
 * Spore Studio container mode. Places existing templates on one route.
 * Layout math lives in container_layout.js.
 */
(function () {
    var Layout = window.MycelianContainerLayout;
    var Measure = window.MycelianContainerMeasure;
    var Tools = window.MycelianContainerTools;
    var UI = window.SporeUI;
    /* One colour per shared space, in the order the spaces first appear. */
    var SPACE_COLORS = ["#4fc3f7", "#ffb74d", "#ba68c8", "#81c784", "#f06292", "#ffd54f"];
    var SIMULATE_LABELS = { empty: "Empty", half: "Half full", full: "Full" };
    /* Same ranges the server accepts (modules/spore_studio/containers.py). */
    var LIMITS = {
        width: [50, 7680], height: [50, 4320],
        x: [-7680, 15360], y: [-4320, 8640], w: [1, 7680], h: [1, 4320], z: [0, 999]
    };
    var IS_MAC = /Mac|iPhone|iPad/.test((window.navigator && window.navigator.platform) || "");
    /* Inputs that have no text to undo, so Ctrl+Z there still undoes the container. */
    var NON_TEXT_INPUTS = ["checkbox", "radio", "range", "color", "file", "button", "submit", "reset", "image", "hidden"];
    var state = {
        mode: "templates",
        list: [],
        templates: { spore: [], legacy: [], builtin: [] },
        model: null,
        savedRoute: null,
        dirty: false,
        selectedId: null,
        history: [],
        future: [],
        placeholders: localStorage.getItem("mycelian-container-placeholders") === "1",
        used: {},
        origins: {},
        // Pretend sizes for "fits its content" boxes (editor only, never saved): id -> empty|half|full.
        simulate: {},
        explicit: Measure ? Measure.createExplicitSizes() : null,
        flagged: [],
        dragging: false,
        // The bar between two boxes that is being dragged ({space, index}): the boxes keep sharing.
        gapDragging: null,
        // The box Ctrl+C copied, as JSON (this editor only).
        copied: null,
        known: {},
        splitPadding: {},
        // Unit (px / pct) picked for a min or max that has no value yet: "slotId:min" -> unit.
        limitUnits: {},
        /* After a unit switch, what to give back when it is switched straight back (no rounding drift). */
        limitSwitched: {},
        // Canvas zoom: null fits the scene to the window; a number is a fixed zoom.
        zoom: null,
        // Template design sizes by name ({w, h}), filled in as they load (editor only).
        sizes: {},
        // Template alert systems by name ("queue" / "instant"), read with the sizes (editor only).
        alerts: {},
        // Inspector sections the user opened or closed (key -> true/false) while the editor is open.
        openSections: {}
    };
    /* Inspector sections that start open. */
    var SECTION_DEFAULTS = { content: true, sizing: true, general: true };
    var ZOOM_MIN = 0.1;
    var ZOOM_MAX = 4;
    /* Zoom steps for the − / + buttons and keys: the template canvas's steps (fit is a step too). */
    var ZOOM_STEPS = [0.1, 0.25, 0.33, 0.5, 0.67, 0.75, 1, 1.25, 1.5, 2, 3, 4];
    /* Below this many screen pixels above a box, its name tag goes inside the box instead. */
    var TAG_ROOM = 30;
    /* A box shorter (narrower) than this on screen drops its top/bottom (left/right) handles, like the template canvas. */
    var COMPACT_HANDLE_PX = 28;
    /* Thinner than this on screen (a line): the corners would sit on the side handles, so only the side handles stay. */
    var THIN_HANDLE_PX = 16;
    var KIND_LABELS = { spore: "Spore", legacy: "Legacy", builtin: "Built-in" };

    function $(id) { return document.getElementById(id); }

    /* The editor's own tooltip (native title pop-ups don't show reliably in the app). */
    function bindTip(el, text) {
        if (window.SporeStudioTips) {
            window.SporeStudioTips.bind(el, text);
        } else {
            el.title = text;
        }
    }

    /* Remove a node; if its tooltip is showing, hide it first (a removed node never gets mouseleave). */
    function removeWithTip(node) {
        var hovered = false;
        try { hovered = !!node.getAttribute("data-ss-tip") && node.matches(":hover"); } catch (err) { hovered = false; }
        if (hovered) { node.dispatchEvent(new MouseEvent("mouseleave")); }
        node.remove();
    }

    window.MycelianContainerEditor = {
        isDirty: function () { return !!state.dirty; },
        /* The template editor saved a template: its size here may be an older one. */
        templateSaved: function (model) { rememberTemplate(model); },
        /* A box is selected (Esc clears that before it closes anything else). */
        hasSelection: function () { return state.mode === "containers" && !!state.selectedId; },
        /* Throw away unsaved container edits (the tour asks first, then starts clean). */
        discard: function () { discardContainerEdits(); },
        /* For the ⌘K palette: the open scene's boxes (null without a scene), pick one, open a settings section. */
        boxes: paletteBoxes,
        selectBox: paletteSelectBox,
        openSection: paletteOpenSection,
        /* For All templates (studio_home_scenes.js): copy or delete any scene, open or not. */
        duplicateScene: function (route, name) { return duplicateContainer({ route: route, name: name }); },
        deleteScene: function (route) { return deleteContainer(route); },
        newScene: function () { createContainer(); },
        addToObs: function () { addSceneToObs(); },
        /* Switch modes ("templates" | "containers"), asking about unsaved scene edits first.
           Resolves true once switched and (for scenes) a scene is loaded, false when the user keeps
           editing the scene. ``route``: the scene to open. */
        setMode: function (mode, route) {
            if (route && mode === "containers" && state.mode !== mode) { state.wantRoute = String(route); }
            return setMode(mode);
        },
        /* The open scene's route ("" when none), e.g. for a reload that comes back to it. */
        currentRoute: function () { return state.model ? String(state.savedRoute || state.model.route || "") : ""; },
        /* For the guides (guide_engine.js): the scenes there are, open one, add a template's box, save. */
        routes: function () { return state.list.map(function (item) { return String(item.route); }); },
        openScene: function (route) {
            return (state.dirty ? confirmDiscardContainer() : Promise.resolve(true)).then(function (ok) {
                return ok ? loadContainer(route).then(function () { return true; }) : false;
            });
        },
        addTemplate: function (name) { return addTemplateBox(name); },
        save: function () { return saveCurrent(); },
        /* The library's kind word for a template (Alert / Overlay / Template / Legacy / Built-in), for ⌘K rows. */
        kindWord: function (name) { return kindWord(name); },
        /* "Discard unsaved scene changes?" (resolves true to discard), for Reload from disk. */
        confirmDiscard: function () { return confirmDiscardContainer(); }
    };

    /** In-page toast; only used if editor.js's notifier is missing. */
    function localToast(text, kind) {
        var el = $("ss-toast");
        if (!el) { return; }
        el.textContent = text;
        el.classList.remove("ss-toast--success", "ss-toast--error");
        if (kind === "success") { el.classList.add("ss-toast--success"); }
        if (kind === "error") { el.classList.add("ss-toast--error"); }
        el.classList.add("visible");
        clearTimeout(el._mcTimeout);
        el._mcTimeout = setTimeout(function () { el.classList.remove("visible"); }, kind === "error" ? 10000 : 3500);
    }

    /**
     * Same notifier as the template editor (editor.js): app pop-up and
     * notification centre in Mycelian, in-page toast in an external browser.
     * opts: { type, title, message, hint, details, dedupe }
     */
    function notify(opts) {
        if (typeof window.sporeNotify === "function") {
            window.sporeNotify(opts);
            return;
        }
        localToast([opts.title, opts.message, opts.hint].filter(function (s) { return !!s; }).join(" "), opts.type);
    }

    /** Error for a failed request: 4xx text is a plain message; 5xx text goes to details only. */
    function api(url, options) {
        return fetch(url, options).then(function (response) {
            return response.json().catch(function () { return {}; }).then(function (body) {
                if (!response.ok) {
                    var serverText = body && body.error ? String(body.error) : "";
                    var err = new Error(serverText || ("Request failed (" + response.status + ")"));
                    err.status = response.status;
                    err.changed = !!(body && body.changed);
                    err.userText = response.status < 500 ? serverText : "";
                    err.details = [url, "HTTP " + response.status, serverText].filter(function (s) { return !!s; }).join(" | ");
                    throw err;
                }
                return body;
            });
        });
    }

    function errorDetails(err) {
        if (err && err.details) { return err.details; }
        return err ? String(err.message || err) : "";
    }

    /** Plain reason for a failed request (server validation text, or a generic line). */
    function failReason(err, doing) {
        if (err && err.userText) { return err.userText; }
        if (err && err.status) { return "Something went wrong while " + doing + "."; }
        return "Spore Studio couldn't reach Mycelian.";
    }

    function failHint(err) {
        return err && err.status
            ? "Try again. If it keeps failing, click Reload editor."
            : "Make sure Mycelian is running, then try again.";
    }

    function needContainerNotice() {
        notify({
            type: "info",
            title: "Create a scene first",
            message: "Choose New scene in the ⋯ menu, then add templates to it."
        });
    }

    /* A new box is the template's own size when it is known (never bigger than the scene). */
    function newBoxSize(template) {
        var known = state.sizes[template];
        var width = state.model.width || 1920;
        var height = state.model.height || 1080;
        if (known && known.w > 0 && known.h > 0) {
            return { w: clamp(Math.round(known.w), 20, width), h: clamp(Math.round(known.h), 20, height) };
        }
        return { w: Math.max(80, snapValue(width / 2)), h: Math.max(80, snapValue(height / 3)) };
    }

    function newSlotId() {
        return "slot" + Math.random().toString(36).slice(2, 8);
    }

    /* A Z-order above every box there is. */
    function topOfStack() {
        var slots = state.model.slots || [];
        var top = slots.reduce(function (most, slot) { return Math.max(most, Number(slot.z) || 0); }, 0);
        if (top < LIMITS.z[1]) { return top + 1; }
        slots.slice().sort(function (a, b) {
            return (a.z - b.z) || (slots.indexOf(a) - slots.indexOf(b));
        }).forEach(function (slot, i) { slot.z = i + 1; });
        return slots.length + 1;
    }

    /* What a box is called: its own name, else its template. */
    function boxLabel(slot) {
        return slot.name || slot.template;
    }

    function blankSlot(template, x, y) {
        var size = newBoxSize(template);
        return {
            id: newSlotId(),
            name: "",
            template: template,
            x: Math.round(x),
            y: Math.round(y),
            w: size.w,
            h: size.h,
            z: topOfStack(),
            opacity: 100,
            visible: true,
            locked_position: false,
            pointer_events: true,
            padding: { t: 0, r: 0, b: 0, l: 0 },
            fit: "native",
            design_width: null,
            design_height: null,
            audio: { muted: false, volume: 100 },
            link: null
        };
    }

    function selectedSlot() {
        if (!state.model) { return null; }
        for (var i = 0; i < state.model.slots.length; i++) {
            if (state.model.slots[i].id === state.selectedId) {
                return state.model.slots[i];
            }
        }
        return null;
    }

    function updateDirty() {
        var el = $("mc-dirty");
        if (el) {
            el.textContent = state.dirty ? "Unsaved changes" : "";
            el.classList.toggle("is-saved", !state.dirty && !!state.model);
        }
        updateToolbar();
        if (unsavedWork) { if (state.dirty) { unsavedWork.changed(); } else { unsavedWork.clean(); } }
    }

    /* Keeps a copy of unsaved scene edits for after a crash (unsaved_work.js). */
    var unsavedWork = window.SporeUnsavedWork ? window.SporeUnsavedWork.track("scene", {
        name: openRouteNow,
        title: function () { return state.model ? state.model.name || "/" + openRouteNow() : ""; },
        model: function () { return state.model; },
        busy: function () { return state.dirty; },
        put: function (model) {
            commitInspectorField();
            endNudge();
            // Undo goes back to the scene as it was saved.
            pushHistory();
            state.model = model;
            state.selectedId = null;
            markDirty();
            renderAll();
            notify({ type: "success", title: "Your unsaved scene changes are back", message: "Click Save to keep them." });
        }
    }) : null;

    /* Returns true when it added an undo step (false: no scene, or the same as the last step). */
    function pushHistory() {
        endNudge();
        if (!state.model) { return false; }
        var snap = JSON.stringify(state.model);
        if (state.history.length && state.history[state.history.length - 1] === snap) {
            return false;
        }
        state.history.push(snap);
        if (state.history.length > 50) { state.history.shift(); }
        state.future = [];
        return true;
    }

    /*
     * Undo for an edit that may turn out to change nothing (a click with a pixel of jitter,
     * a drag back to where it started, a value typed back to what it was): ``change()``
     * before the first real change adds the undo step; ``end()`` takes that step back out
     * (and restores redo) when the scene ended up as it was, then works out "Unsaved".
     */
    function editStep() {
        var before = JSON.stringify(state.model);
        var future = state.future.slice();
        var pushed = false;
        return {
            change: function () {
                if (!pushed) { pushed = pushHistory(); }
            },
            end: function () {
                if (pushed && state.model && JSON.stringify(state.model) === before &&
                    state.history[state.history.length - 1] === before) {
                    state.history.pop();
                    state.future = future;
                }
                pushed = false;
                markDirty();
            }
        };
    }

    function markDirty() {
        state.dirty = !state.savedSnap || JSON.stringify(state.model) !== state.savedSnap;
        updateDirty();
    }

    function restore(snap) {
        state.model = JSON.parse(snap);
        if (state.selectedId && !selectedSlot()) { state.selectedId = null; }
        pruneSimulate();
        markDirty();
        renderAll();
    }

    /* Pretend sizes only apply to "Fits its content" boxes; drop the rest. */
    function pruneSimulate() {
        Object.keys(state.simulate).forEach(function (id) {
            var slot = slotById(id);
            if (!slot || !slot.link || slot.link.role !== "locked") { delete state.simulate[id]; }
        });
    }

    /* Toolbar buttons that need a container (and history for undo / redo). */
    function updateToolbar() {
        var has = !!state.model;
        var had = document.activeElement;
        [["mc-btn-duplicate", has], ["mc-btn-delete", has], ["mc-btn-save", has], ["mc-btn-preview", has], ["mc-btn-obs", has],
            ["mc-btn-undo", has && state.history.length > 0], ["mc-btn-redo", has && state.future.length > 0]
        ].forEach(function (item) {
            var button = $(item[0]);
            if (button) { button.disabled = !item[1]; }
        });
        // The last Undo (or Redo) turns its own button off: focus moves to the other one, or the canvas.
        var undoBtn = $("mc-btn-undo");
        var redoBtn = $("mc-btn-redo");
        if (had && (had === undoBtn || had === redoBtn) && had.disabled) {
            var other = had === undoBtn ? redoBtn : undoBtn;
            if (other && !other.disabled) {
                try { other.focus({ preventScroll: true }); } catch (err) { other.focus(); }
            } else {
                var canvas = $("mc-canvas");
                if (canvas) {
                    try { canvas.focus({ preventScroll: true }); } catch (err2) { canvas.focus(); }
                }
            }
        }
    }

    function undo() {
        endNudge();
        if (!state.model || !state.history.length) { return; }
        state.future.push(JSON.stringify(state.model));
        restore(state.history.pop());
    }

    function redo() {
        endNudge();
        if (!state.model || !state.future.length) { return; }
        state.history.push(JSON.stringify(state.model));
        restore(state.future.pop());
    }

    function snapValue(value) {
        var grid = state.model && state.model.snap ? state.model.snap : 0;
        if (!grid) { return Math.round(value); }
        return Math.round(value / grid) * grid;
    }

    function clamp(value, lo, hi) {
        return Math.max(lo, Math.min(hi, value));
    }

    /* A whole number inside the server's range for ``key`` (see LIMITS); ``fallback`` if not a number. */
    function limited(key, value, fallback) {
        var number = Number(value);
        if (value === null || value === "" || !isFinite(number)) { return fallback; }
        return clamp(Math.round(number), LIMITS[key][0], LIMITS[key][1]);
    }

    /* Keep a slot's drawn position and size inside what the server will save. */
    function clampSlot(slot) {
        ["x", "y", "w", "h"].forEach(function (key) {
            slot[key] = limited(key, slot[key], slot[key]);
        });
    }

    /* Top-left for a box of ``size`` so it stays inside ``total``, on the snap grid when there is one. */
    function placeInside(value, size, total) {
        var max = Math.max(0, total - size);
        var grid = state.model && state.model.snap ? state.model.snap : 0;
        var placed = snapValue(clamp(value, 0, max));
        if (placed > max) { placed = grid ? Math.floor(max / grid) * grid : max; }
        return Math.max(0, placed);
    }

    function slotById(id) {
        var slots = state.model ? state.model.slots : [];
        for (var i = 0; i < slots.length; i++) {
            if (slots[i].id === id) { return slots[i]; }
        }
        return null;
    }

    /* Measured sizes, with any "Simulate" pretend sizes on top. */
    function effectiveUsed() {
        var used = {};
        if (!state.placeholders) {
            Object.keys(state.used).forEach(function (id) { used[id] = state.used[id]; });
        }
        Object.keys(state.simulate).forEach(function (id) {
            var slot = slotById(id);
            if (!slot || !slot.link || slot.link.role !== "locked") { return; }
            var mode = state.simulate[id];
            if (mode === "empty") {
                used[id] = { empty: true };
            } else if (mode === "half") {
                used[id] = { w: Math.round(slot.w / 2), h: Math.round(slot.h / 2) };
            } else if (mode === "full") {
                used[id] = { w: slot.w, h: slot.h };
            }
        });
        return used;
    }

    function isSimulating() {
        return Object.keys(state.simulate).length > 0;
    }

    function layoutNow() {
        if (!state.model || !Layout) { return null; }
        if (state.dragging) {
            // While moving or resizing, every box shows exactly where it is drawn.
            var drawn = JSON.parse(JSON.stringify(state.model));
            drawn.slots.forEach(function (slot) { slot.link = null; });
            return Layout.solve(drawn, null);
        }
        return Layout.solve(state.model, effectiveUsed());
    }

    function canvasScale() {
        var canvas = $("mc-canvas");
        if (!canvas || !state.model) { return 1; }
        var rect = canvas.getBoundingClientRect();
        return rect.width / state.model.width || 1;
    }

    function canvasPoint(ev) {
        var canvas = $("mc-canvas");
        var rect = canvas.getBoundingClientRect();
        var scale = canvasScale();
        return {
            x: (ev.clientX - rect.left) / scale,
            y: (ev.clientY - rect.top) / scale
        };
    }

    /* Screen pixels the pointer must travel before a press becomes a move, resize or gap drag. */
    var DRAG_START_PX = 3;

    function pastDragStart(press, ev) {
        return Math.abs((ev.clientX || 0) - (press.x || 0)) >= DRAG_START_PX ||
            Math.abs((ev.clientY || 0) - (press.y || 0)) >= DRAG_START_PX;
    }

    /* Previews make no sound and change nothing outside their page: the scene may be live in OBS. */
    function embedSrc(slot) {
        return "/" + encodeURIComponent(slot.template) +
            "?mycelian_embed=1&mycelian_volume=0&mycelian_muted=1&mycelian_pretend=1";
    }

    /* Same measuring as the live container page (container_measure.js). */
    function measureFrame(iframe) {
        if (!Measure) { return null; }
        var id = iframe.getAttribute("data-slot");
        var reported = state.explicit ? state.explicit.get(id, iframe) : null;
        return reported || Measure.measure(iframe);
    }

    var measureTimer = null;
    function scheduleMeasure() {
        if (state.placeholders || state.dragging) { return; }
        // Throttle, not debounce: a template that animates every frame would otherwise
        // push the measurement back forever.
        if (measureTimer) { return; }
        measureTimer = setTimeout(function () {
            measureTimer = null;
            runMeasure();
        }, 150);
    }

    function runMeasure() {
        if (!state.model || state.placeholders || state.dragging || state.mode !== "containers") { return; }
        var next = {};
        var origins = {};
        var frames = document.querySelectorAll("#mc-canvas iframe[data-slot]");
        for (var i = 0; i < frames.length; i++) {
            var iframe = frames[i];
            var id = iframe.getAttribute("data-slot");
            var meta = null;
            for (var s = 0; s < state.model.slots.length; s++) {
                if (state.model.slots[s].id === id) { meta = state.model.slots[s]; }
            }
            if (!meta || !meta.link || meta.link.role !== "locked" || meta.fit === "scale") {
                continue;
            }
            var measured = measureFrame(iframe);
            if (!measured) { continue; }
            if (measured.empty) {
                next[id] = { empty: true };
                continue;
            }
            next[id] = { w: measured.w, h: measured.h };
            origins[id] = { x: measured.x, y: measured.y };
        }
        var same = JSON.stringify(next) === JSON.stringify(state.used) &&
            JSON.stringify(origins) === JSON.stringify(state.origins);
        state.used = next;
        state.origins = origins;
        if (!same) { renderCanvas(); }
    }

    /* The zoom that shows the whole scene in the window (never above 100%). */
    function fitScale() {
        var scroll = $("mc-canvas-scroll");
        if (!scroll || !state.model) { return 1; }
        return Math.min(
            Math.max(80, scroll.clientWidth - 32) / state.model.width,
            Math.max(80, scroll.clientHeight - 32) / state.model.height,
            1
        );
    }

    function currentZoom() {
        return state.zoom || fitScale();
    }

    function fitCanvas() {
        var scroll = $("mc-canvas-scroll");
        var canvas = $("mc-canvas");
        if (!scroll || !canvas || !state.model) { updateZoomBar(); return; }
        var scale = currentZoom();
        // A zoomed-in scene scrolls from its top-left corner instead of being cut off by centring.
        scroll.classList.toggle("mc-overflow-x", state.model.width * scale > scroll.clientWidth - 32);
        scroll.classList.toggle("mc-overflow-y", state.model.height * scale > scroll.clientHeight - 32);
        updateZoomBar();
        canvas.style.width = state.model.width + "px";
        canvas.style.height = state.model.height + "px";
        canvas.style.transform = "scale(" + scale + ")";
        // Indicator labels divide by this so they stay readable at any zoom.
        canvas.style.setProperty("--mc-zoom", String(scale));
        // The snap lines (canvas_tools.js) are drawn for the template canvas's zoom variable.
        canvas.style.setProperty("--ss-zoom", String(scale));
        canvas.style.marginRight = (state.model.width * (scale - 1)) + "px";
        canvas.style.marginBottom = (state.model.height * (scale - 1)) + "px";
        var grid = state.model.snap || 0;
        canvas.style.backgroundSize = grid ? (grid + "px " + grid + "px") : "0 0";
        var bg = state.model.background === "transparent" ? "transparent" : state.model.background;
        canvas.style.backgroundColor = bg;
    }

    /* Bottom bar zoom: the percentage, and buttons that can't go further are off. */
    function updateZoomBar() {
        var value = $("mc-zoom-value");
        var has = !!state.model;
        var scale = has ? currentZoom() : 1;
        if (value) { value.textContent = has ? Math.round(scale * 100) + "%" : "–"; }
        var out = $("mc-zoom-out");
        var into = $("mc-zoom-in");
        var fit = $("mc-zoom-fit");
        if (out) { out.disabled = !has || scale <= ZOOM_MIN + 0.001; }
        if (into) { into.disabled = !has || scale >= ZOOM_MAX - 0.001; }
        if (fit) {
            fit.disabled = !has;
            fit.setAttribute("aria-pressed", has && !state.zoom ? "true" : "false");
        }
    }

    /*
     * Zoom the scene canvas. ``next`` is a zoom (1 = 100%) or null to fit the window.
     * The scene point under (clientX, clientY) stays put (the middle of the view when
     * not given); ``anchor`` ({x, y}, scene pixels) pins a point picked earlier instead.
     * Returns the scene point it kept in place.
     */
    function setZoom(next, clientX, clientY, anchor) {
        if (!state.model) { return null; }
        var scroll = $("mc-canvas-scroll");
        var canvas = $("mc-canvas");
        var before = currentZoom();
        if (next != null) { next = clamp(next, ZOOM_MIN, ZOOM_MAX); }
        // Zooming to (about) the fit size means "fit": it then follows the window again.
        if (next != null && Math.abs(next - fitScale()) < 1e-4) { next = null; }
        var point = null;
        if (scroll && canvas) {
            if (clientX == null || clientY == null) {
                var view = scroll.getBoundingClientRect();
                clientX = view.left + scroll.clientWidth / 2;
                clientY = view.top + scroll.clientHeight / 2;
            }
            var was = canvas.getBoundingClientRect();
            point = anchor || { x: (clientX - was.left) / before, y: (clientY - was.top) / before };
        }
        state.zoom = next;
        // A full redraw: handles and name tags depend on the zoom too.
        renderCanvas();
        if (point) {
            var after = currentZoom();
            var now = canvas.getBoundingClientRect();
            scroll.scrollLeft = Math.max(0, scroll.scrollLeft + (now.left + point.x * after) - clientX);
            scroll.scrollTop = Math.max(0, scroll.scrollTop + (now.top + point.y * after) - clientY);
        }
        return point;
    }

    /* The next zoom step up (dir 1) or down (-1), like the template canvas; the fit zoom is a step too. */
    function stepZoom(dir) {
        if (!state.model) { return; }
        var z = currentZoom();
        var steps = ZOOM_STEPS.concat([fitScale()]).sort(function (a, b) { return a - b; });
        var next = z;
        var i;
        if (dir > 0) {
            for (i = 0; i < steps.length; i++) {
                if (steps[i] > z + 1e-3) { next = steps[i]; break; }
            }
        } else {
            for (i = steps.length - 1; i >= 0; i--) {
                if (steps[i] < z - 1e-3) { next = steps[i]; break; }
            }
        }
        setZoom(next);
    }

    /* Ctrl/⌘ + and - step the zoom, Ctrl/⌘ 0 is 100% (not while typing). */
    function zoomKey(ev, letter) {
        if (letter || !state.model || isTextField(ev.target)) { return false; }
        var key = String(ev.key || "");
        var code = String(ev.code || "");
        if (key === "=" || key === "+" || code === "Equal" || code === "NumpadAdd") { stepZoom(1); }
        else if (key === "-" || key === "_" || code === "Minus" || code === "NumpadSubtract") { stepZoom(-1); }
        else if (key === "0" || code === "Digit0" || code === "Numpad0") { setZoom(1); }
        else { return false; }
        ev.preventDefault();
        return true;
    }

    /* After the focused box or control was removed, the keyboard stays on the canvas. */
    function focusCanvasIfLost() {
        var active = document.activeElement;
        if (active && active !== document.body && active.isConnected !== false) { return; }
        var canvas = $("mc-canvas");
        if (canvas) {
            try { canvas.focus({ preventScroll: true }); } catch (err) { canvas.focus(); }
        }
    }

    /* Briefly outline the boxes a warning is about, and select the first one. */
    function flagSlots(ids) {
        state.flagged = ids.slice();
        if (ids.length) { state.selectedId = ids[0]; }
        renderAll();
        clearTimeout(state.flagTimer);
        state.flagTimer = setTimeout(function () {
            state.flagged = [];
            renderCanvas();
        }, 2500);
    }

    function renderWarnings(layout) {
        var host = $("mc-warnings");
        // The bar is above the canvas: coming or going during a drag would move the canvas under the pointer.
        if (!host || state.dragging || state.gapDragging) { return; }
        var items = (layout.warnings || []).map(function (item) {
            return { message: item.message, slots: item.slots || [] };
        });
        (state.model.slots || []).forEach(function (slot) {
            if (!state.known[slot.template]) {
                items.push({
                    message: "“" + slot.template + "” was not found. Its box will stay empty in OBS.",
                    slots: [slot.id]
                });
            }
            if (slot.visible && Tools.outside(slot, state.model)) {
                items.push({
                    message: "“" + boxLabel(slot) + "” is outside the scene, so nobody sees it.",
                    slots: [slot.id],
                    action: { label: "Bring it back", run: function () { bringBack(slot.id); } }
                });
            }
        });
        host.textContent = "";
        if (!items.length) {
            host.hidden = true;
            return;
        }
        host.hidden = false;
        host.setAttribute("role", "status");
        host.setAttribute("aria-label", items.length === 1 ? "1 problem in this scene" : items.length + " problems in this scene");
        items.forEach(function (item) {
            var row = document.createElement("div");
            row.className = "mc-warning";
            row.insertAdjacentHTML("beforeend", UI.icon("alert", "mc-warning__icon"));
            var text = document.createElement("span");
            text.className = "mc-warning__text";
            text.textContent = item.message;
            row.appendChild(text);
            if (item.slots.length) {
                var show = document.createElement("button");
                show.type = "button";
                show.className = "ss-btn ss-btn--ghost mc-warning__show";
                show.textContent = item.slots.length > 1 ? "Show boxes" : "Show box";
                show.addEventListener("click", function () { flagSlots(item.slots); });
                row.appendChild(show);
            }
            if (item.action) {
                var fix = document.createElement("button");
                fix.type = "button";
                fix.className = "ss-btn ss-btn--ghost mc-warning__show";
                fix.textContent = item.action.label;
                fix.addEventListener("click", item.action.run);
                row.appendChild(fix);
            }
            host.appendChild(row);
        });
    }

    /*
     * Redraw the canvas. Slot boxes and their iframes stay in the page and are only
     * restyled: an iframe that is taken out and put back loads its page again, which
     * restarted every template's sounds and animations on each drag step.
     */
    function renderCanvas() {
        var canvas = $("mc-canvas");
        updateToolbar();
        // Out of sight nothing may run: the templates in it would count down and play on.
        if (!canvas || state.mode !== "containers") { return; }
        if (!state.model) {
            // No container (the last one was deleted): nothing may stay drawn.
            emptyCanvas();
            canvas.style.width = "0px";
            canvas.style.height = "0px";
            canvas.style.margin = "0";
            canvas.style.transform = "";
            var warnings = $("mc-warnings");
            if (warnings) {
                warnings.textContent = "";
                warnings.hidden = true;
            }
            renderSimulateControls();
            updateZoomBar();
            return;
        }
        var layout = layoutNow();
        if (!layout) { return; }
        fitCanvas();
        renderWarnings(layout);
        var existing = {};
        var tagLayer = null;
        Array.prototype.slice.call(canvas.children).forEach(function (child) {
            if (child.classList.contains("mc-slot") && child.dataset.slot) {
                existing[child.dataset.slot] = child;
            } else if (child.classList.contains("mc-tags")) {
                tagLayer = child;
            } else {
                removeWithTip(child);
            }
        });
        if (!tagLayer) {
            // Name tags live in their own layer above every box, so a box drawn on top never
            // hides another box's name, and a box that closed up to 0px can still be picked.
            tagLayer = document.createElement("div");
            tagLayer.className = "mc-tags";
            canvas.appendChild(tagLayer);
        }
        var tags = {};
        Array.prototype.slice.call(tagLayer.children).forEach(function (tag) { tags[tag.getAttribute("data-slot")] = tag; });
        var live = {};
        layout.slots.forEach(function (slot, at) {
            live[slot.id] = true;
            var el = existing[slot.id];
            if (!el) {
                el = document.createElement("div");
                el.dataset.slot = slot.id;
                el.setAttribute("role", "button");
                el.tabIndex = 0;
                el.addEventListener("mousedown", onSlotMouseDown);
                el.addEventListener("keydown", onSlotKeyDown);
                el.addEventListener("mouseenter", function () { peekTag(el.dataset.slot, true); });
                el.addEventListener("mouseleave", function () { peekTag(el.dataset.slot, false); });
                el.addEventListener("focus", function () { peekTag(el.dataset.slot, true); });
                el.addEventListener("blur", function () { peekTag(el.dataset.slot, false); });
                // In the scene's own order, which decides between boxes with the same Z-order.
                var after = layout.slots.slice(at + 1).filter(function (later) { return !!existing[later.id]; })[0];
                canvas.insertBefore(el, after ? existing[after.id] : tagLayer);
            }
            var drawnSlot = slotById(slot.id);
            var label = drawnSlot ? boxLabel(drawnSlot) : slot.template;
            var collapsed = slot.w < 2 || slot.h < 2;
            // Small on screen: its middle must stay free of resize handles so it can be moved.
            var zoom = currentZoom();
            el.className = "mc-slot" + (slot.id === state.selectedId ? " is-selected" : "") +
                (state.known[slot.template] ? "" : " is-missing") +
                (collapsed ? " is-collapsed" : "") +
                (slot.h * zoom < COMPACT_HANDLE_PX ? " is-short" : "") +
                (slot.w * zoom < COMPACT_HANDLE_PX ? " is-narrow" : "") +
                (slot.h * zoom < THIN_HANDLE_PX ? " is-flat" : "") +
                (slot.w * zoom < THIN_HANDLE_PX ? " is-slim" : "");
            el.setAttribute("aria-label", label + " box");
            el.style.left = slot.x + "px";
            el.style.top = slot.y + "px";
            el.style.width = slot.w + "px";
            el.style.height = slot.h + "px";
            // A closed-up box is a few pixels of outline: above the other boxes so it can still be picked.
            el.style.zIndex = String(collapsed ? 1000 : (slot.z == null ? 1 : slot.z));
            el.style.opacity = String((slot.opacity == null ? 100 : slot.opacity) / 100);
            el.style.outline = slot.visible ? "" : "1px dashed var(--ss-text-muted)";
            Array.prototype.slice.call(el.querySelectorAll(".mc-handle")).forEach(function (h) { h.remove(); });

            var holder = el.querySelector(".mc-placeholder");
            var clip = el.querySelector(".mc-clip");
            if (state.placeholders || !slot.visible || !state.known[slot.template]) {
                if (clip) { dropFrames(clip); }
                if (state.placeholders || !slot.visible) {
                    if (!holder) {
                        holder = document.createElement("div");
                        holder.className = "mc-placeholder";
                        el.appendChild(holder);
                    }
                    holder.textContent = label;
                } else if (holder) {
                    holder.remove();
                }
            } else {
                if (holder) { holder.remove(); }
                if (!clip) {
                    clip = document.createElement("div");
                    clip.className = "mc-clip";
                    el.appendChild(clip);
                }
                clip.style.left = slot.content.x + "px";
                clip.style.top = slot.content.y + "px";
                clip.style.width = slot.content.w + "px";
                clip.style.height = slot.content.h + "px";
                var src = embedSrc(slot);
                var frame = clip.querySelector("iframe[data-slot]");
                if (!frame || frame.getAttribute("data-src") !== src) {
                    if (frame) { dropFrames(frame); }
                    frame = createSlotFrame(slot.id, src);
                    clip.appendChild(frame);
                }
                applyFrame(frame, slot);
            }
            var locked = !!(drawnSlot && drawnSlot.locked_position);
            el.classList.toggle("is-locked", locked);
            el.classList.toggle("is-flagged", state.flagged.indexOf(slot.id) !== -1);
            // A locked box gets no handles: resizing from the left or top would move it.
            if (slot.id === state.selectedId && !locked) {
                addHandles(el);
            }
            var tag = tags[slot.id];
            if (!tag) {
                tag = createTag(slot.id);
                tagLayer.appendChild(tag);
            }
            delete tags[slot.id];
            renderTag(tag, slot, drawnSlot, locked);
        });
        Object.keys(existing).forEach(function (id) {
            if (!live[id]) { dropFrames(existing[id]); }
        });
        Object.keys(tags).forEach(function (id) { removeWithTip(tags[id]); });
        addGutters(canvas, layout);
        addSpaceIndicators(canvas, layout);
        // After the space drawings: the tags make room for the shared-space labels.
        declutterTags(tagLayer);
        renderSimulateControls();
    }

    /* Take out a part of the canvas, and stop measuring the template pages in it. */
    function dropFrames(node) {
        var frames = node.tagName === "IFRAME" ? [node] : Array.prototype.slice.call(node.querySelectorAll("iframe"));
        frames.forEach(function (frame) {
            if (frame._mcWatch) { frame._mcWatch.stop(); }
            frame._mcWatch = null;
        });
        node.remove();
    }

    /* Nothing drawn and no template page left running (leaving Scenes, or no scene to show). */
    function emptyCanvas() {
        var canvas = $("mc-canvas");
        if (!canvas) { return; }
        Array.prototype.slice.call(canvas.children).forEach(dropFrames);
        state.used = {};
        state.origins = {};
    }

    /* A box's name tag: sizing icon, template name, then the sizing word (and any pretend size). */
    function createTag(id) {
        var tag = document.createElement("div");
        tag.className = "mc-slot__tag";
        tag.setAttribute("data-slot", id);
        tag.setAttribute("aria-hidden", "true");
        var role = document.createElement("span");
        role.className = "mc-slot__role";
        tag.appendChild(role);
        var label = document.createElement("span");
        label.className = "mc-slot__label";
        tag.appendChild(label);
        var badge = document.createElement("span");
        badge.className = "mc-badge";
        tag.appendChild(badge);
        // Pressing the tag is pressing its box (select, then drag to move).
        tag.addEventListener("mousedown", function (ev) {
            var el = slotElement(id);
            if (el) { pressSlot(ev, el); }
        });
        tag.addEventListener("mouseenter", function () { peekTag(id, true); });
        tag.addEventListener("mouseleave", function () { peekTag(id, false); });
        return tag;
    }

    function slotElement(id) {
        var canvas = $("mc-canvas");
        if (!canvas) { return null; }
        var found = null;
        Array.prototype.some.call(canvas.children, function (child) {
            if (child.classList.contains("mc-slot") && child.dataset.slot === id) { found = child; }
            return !!found;
        });
        return found;
    }

    function tagFor(id) {
        var canvas = $("mc-canvas");
        var layer = canvas ? canvas.querySelector(".mc-tags") : null;
        if (!layer) { return null; }
        var found = null;
        Array.prototype.some.call(layer.children, function (tag) {
            if (tag.getAttribute("data-slot") === id) { found = tag; }
            return !!found;
        });
        return found;
    }

    /* Hovering or focusing a box always shows its whole tag, even one tucked away to avoid others. */
    function peekTag(id, on) {
        var tag = tagFor(id);
        if (tag) { tag.classList.toggle("is-peek", !!on); }
    }

    function renderTag(tag, slot, model, locked) {
        var role = model ? roleOf(model) : "fixed";
        var known = !!state.known[slot.template];
        var scale = currentZoom();
        var selected = slot.id === state.selectedId;
        tag.className = "mc-slot__tag" + (selected ? " is-selected" : "") + (known ? "" : " is-missing") +
            // Too close to the top of the scene for a tag above the box: put it inside.
            (slot.y * scale < TAG_ROOM ? " is-inside" : "") + (tag.classList.contains("is-peek") ? " is-peek" : "");
        tag.style.left = slot.x + "px";
        tag.style.top = slot.y + "px";
        tag.style.setProperty("--mc-box-w", Math.max(0, slot.w) + "px");
        var iconName = { fixed: "pin", fit: "fit_content", fill: "fill_space" }[role];
        var roleIcon = tag.querySelector(".mc-slot__role");
        if (roleIcon.getAttribute("data-icon") !== iconName) {
            roleIcon.innerHTML = UI.icon(iconName);
            roleIcon.setAttribute("data-icon", iconName);
        }
        tag.querySelector(".mc-slot__label").textContent =
            (model ? boxLabel(model) : slot.template) + (known ? "" : " (missing)") + (locked ? " · locked" : "");
        // Pretend sizes only count for "Fits its content" boxes.
        var pretend = role === "fit" ? state.simulate[slot.id] : null;
        var badge = tag.querySelector(".mc-badge");
        badge.className = "mc-badge mc-badge--" + role + (pretend ? " is-simulated" : "") +
            (role === "fixed" ? " mc-sr" : "");
        var text = { fixed: "Fixed", fit: "Fits content", fill: "Fills leftover" }[role];
        if (pretend) { text += " · pretend " + SIMULATE_LABELS[pretend].toLowerCase(); }
        badge.textContent = text;
        var space = model && model.link ? spaceById(model.link.id) : null;
        if (space) { tag.style.setProperty("--mc-space-color", space.color); } else { tag.style.removeProperty("--mc-space-color"); }
        tag.classList.toggle("has-space", !!space);
    }

    /*
     * Tags of boxes that sit close together would run into each other or cover a neighbour.
     * Boxes that closed up (only their tag can pick them) keep their tag as it is; the selected
     * box's tag is never tucked, but steps aside (inside its box, lower down) from a closed-up
     * box's tag it would cover; then, front to back, a tag that hits a tag or shared-space label already
     * shown (or covers a box apart from its own) first moves inside its own box (a box
     * stacked right under another has no room above it), then drops its sizing word and
     * shortens, and if it still hits something it is tucked away until its box is hovered or
     * focused. A box that overlaps the tag's own box (say, a full-scene background) does not count.
     */
    function declutterTags(layer) {
        var tags = Array.prototype.slice.call(layer.children);
        tags.forEach(function (tag) { tag.classList.remove("is-compact", "is-tucked", "is-nudged", "is-stacked"); });
        if (state.dragging || !tags.length) { return; }
        var boxes = {};
        tags.forEach(function (tag) {
            var id = tag.getAttribute("data-slot");
            var el = slotElement(id);
            if (el) { boxes[id] = el.getBoundingClientRect(); }
        });
        function overlap(a, b) {
            return !!(a && b) && a.left < b.right - 1 && a.right > b.left + 1 && a.top < b.bottom - 1 && a.bottom > b.top + 1;
        }
        var order = tags.map(function (tag) {
            var id = tag.getAttribute("data-slot");
            var model = slotById(id);
            var el = slotElement(id);
            return {
                tag: tag, id: id, sel: tag.classList.contains("is-selected"), z: model ? model.z || 0 : 0,
                closed: !!(el && el.classList.contains("is-collapsed"))
            };
        }).sort(function (a, b) {
            if (a.closed !== b.closed) { return a.closed ? -1 : 1; }
            if (a.sel !== b.sel) { return a.sel ? -1 : 1; }
            return b.z - a.z;
        });
        var canvas = layer.parentNode;
        // Shared-space labels are drawn first; tags make room for them.
        var placed = Array.prototype.slice.call(canvas ? canvas.querySelectorAll(".mc-space__label") : [])
            .map(function (label) { return label.getBoundingClientRect(); })
            .filter(function (r) { return r && r.width > 0 && r.height > 0; });
        var closedTags = [];
        function hitsClosed(r) {
            return closedTags.some(function (p) { return overlap(r, p); });
        }
        function hits(r, id) {
            if (placed.some(function (p) { return overlap(r, p); })) { return true; }
            var own = boxes[id];
            return Object.keys(boxes).some(function (other) {
                return other !== id && overlap(r, boxes[other]) && !overlap(own, boxes[other]);
            });
        }
        // What a crowded tag tries, in order: inside its box, shorter, shorter and inside, then
        // one line further down inside its box (say, under the tag of a box that closed up on
        // top of it), full and then shorter.
        var tries = [["is-nudged"], ["is-compact"], ["is-compact", "is-nudged"],
            ["is-nudged", "is-stacked"], ["is-compact", "is-nudged", "is-stacked"]];
        order.forEach(function (item) {
            var tag = item.tag;
            var r = tag.getBoundingClientRect();
            if (!r || !(r.width > 0) || !(r.height > 0)) { return; }
            // The selected tag only makes way for a closed-up box's tag (it stays shown either way).
            var test = item.sel ? hitsClosed : hits;
            if (!item.closed && test(r, item.id)) {
                var own = boxes[item.id];
                var fits = tries.some(function (classes) {
                    tag.classList.remove("is-compact", "is-nudged", "is-stacked");
                    classes.forEach(function (c) {
                        // A tag already inside its box (top of the scene) can't move further in.
                        if (c !== "is-nudged" || !tag.classList.contains("is-inside")) { tag.classList.add(c); }
                    });
                    r = tag.getBoundingClientRect();
                    // Lower down it must still be on its own box.
                    if (classes.indexOf("is-stacked") !== -1 && !(own && r.bottom <= own.bottom - 2)) { return false; }
                    return !test(r, item.id);
                });
                if (!fits && item.sel) {
                    tag.classList.remove("is-compact", "is-nudged", "is-stacked");
                    r = tag.getBoundingClientRect();
                } else if (!fits) {
                    tag.classList.remove("is-nudged", "is-stacked");
                    tag.classList.add("is-compact", "is-tucked");
                    return;
                }
            }
            placed.push(r);
            if (item.closed) { closedTags.push(r); }
        });
    }

    function createSlotFrame(slotId, src) {
        var frame = document.createElement("iframe");
        frame.dataset.slot = slotId;
        frame.dataset.src = src;
        frame.src = src;
        frame.setAttribute("allow", "autoplay");
        // Tab moves between the boxes, not into the previews inside them.
        frame.tabIndex = -1;
        if (Measure) {
            frame._mcWatch = Measure.watch(frame, scheduleMeasure);
        }
        return frame;
    }

    function applyFrame(frame, slot) {
        var origin = (!state.simulate[slot.id] && state.origins[slot.id]) || { x: 0, y: 0 };
        frame.style.position = "absolute";
        frame.style.border = "0";
        if (slot.fit === "scale") {
            var scale = Math.min(
                slot.content.w / Math.max(1, slot.iframe.w),
                slot.content.h / Math.max(1, slot.iframe.h)
            );
            frame.style.width = slot.iframe.w + "px";
            frame.style.height = slot.iframe.h + "px";
            frame.style.transformOrigin = "top left";
            frame.style.transform = "scale(" + scale + ")";
            frame.style.left = ((slot.content.w - slot.iframe.w * scale) / 2) + "px";
            frame.style.top = ((slot.content.h - slot.iframe.h * scale) / 2) + "px";
            return;
        }
        frame.style.transform = "";
        frame.style.width = slot.iframe.w + "px";
        frame.style.height = slot.iframe.h + "px";
        if (slot.role === "locked") {
            // Only the linked axis is trimmed to the content; the other keeps its layout.
            frame.style.left = (slot.axis === "horizontal" ? -origin.x : 0) + "px";
            frame.style.top = (slot.axis === "vertical" ? -origin.y : 0) + "px";
        } else {
            frame.style.left = "0px";
            frame.style.top = "0px";
        }
    }

    /* Handles change the size a box is drawn at; while dragging, every box shows its drawn size. */
    function addHandles(el) {
        ["e", "s", "se", "w", "n", "ne", "sw", "nw"].forEach(function (dir) {
            var handle = document.createElement("div");
            handle.className = "mc-handle mc-handle--" + dir;
            handle.dataset.dir = dir;
            handle.addEventListener("mousedown", function (ev) {
                ev.stopPropagation();
                startResize(ev, dir);
            });
            el.appendChild(handle);
        });
    }

    function addGutters(canvas, layout) {
        var groups = {};
        layout.slots.forEach(function (slot) {
            if (!slot.link_id) { return; }
            if (!groups[slot.link_id]) { groups[slot.link_id] = []; }
            groups[slot.link_id].push(slot);
        });
        Object.keys(groups).forEach(function (id) {
            var members = groups[id];
            if (members.length < 2) { return; }
            var axis = members[0].axis;
            members.sort(function (a, b) {
                return axis === "vertical" ? a.y - b.y : a.x - b.x;
            });
            for (var i = 0; i < members.length - 1; i++) {
                var gutter = document.createElement("div");
                gutter.className = "mc-gutter " + (axis === "vertical" ? "mc-gutter--v" : "mc-gutter--h");
                if (axis === "vertical") {
                    var gap = Math.max(state.model.spacing, 8);
                    gutter.style.left = members[i].x + "px";
                    gutter.style.width = members[i].w + "px";
                    gutter.style.top = (members[i].y + members[i].h - (state.model.spacing ? 0 : 4)) + "px";
                    gutter.style.height = gap + "px";
                } else {
                    var gapH = Math.max(state.model.spacing, 8);
                    gutter.style.top = members[i].y + "px";
                    gutter.style.height = members[i].h + "px";
                    gutter.style.left = (members[i].x + members[i].w - (state.model.spacing ? 0 : 4)) + "px";
                    gutter.style.width = gapH + "px";
                }
                bindGutter(gutter, axis, id, i);
                var a = slotById(members[i].id);
                var b = slotById(members[i + 1].id);
                var roles = [members[i].role, members[i + 1].role];
                var giver = roles[0] === "locked" ? a : (roles[1] === "locked" ? b : null);
                var taker = giver === a ? b : a;
                // While dragging, the size on the bar says enough.
                if (!state.gapDragging) {
                    bindTip(gutter, (giver
                        ? "“" + boxLabel(taker) + "” gets the room “" + boxLabel(giver) + "” isn't using. "
                        : "These boxes share the leftover space. ") + "Drag to change the gap between them.");
                }
                canvas.appendChild(gutter);
            }
        });
    }

    function bindGutter(gutter, axis, spaceId, index) {
        gutter.addEventListener("mousedown", function (ev) {
            ev.stopPropagation();
            startGutter(ev, axis, { space: spaceId, index: index });
        });
        var dragged = state.gapDragging;
        if (dragged && dragged.space === spaceId && dragged.index === index) {
            gutter.classList.add("is-dragging");
            var size = document.createElement("span");
            size.className = "mc-gutter__size";
            size.textContent = (state.model.spacing || 0) + " px";
            gutter.appendChild(size);
        }
    }

    /* Enter (or Space) on a focused box selects it. */
    function onSlotKeyDown(ev) {
        if (ev.key !== "Enter" && ev.key !== " ") { return; }
        if (ev.target !== ev.currentTarget) { return; }
        ev.preventDefault();
        if (state.selectedId === ev.currentTarget.dataset.slot) { return; }
        state.selectedId = ev.currentTarget.dataset.slot;
        renderInspector();
        renderCanvas();
    }

    function onSlotMouseDown(ev) {
        pressSlot(ev, ev.currentTarget);
    }

    /* Press on a box (or its name tag): select it, then drag to move it. */
    function pressSlot(ev, el) {
        if (ev.button !== 0) { return; }
        var id = el.dataset.slot;
        // Focus the box (the drag below prevents the default focus). This also commits a
        // half-typed inspector field before the inspector is redrawn, and keeps arrow keys here.
        try { el.focus({ preventScroll: true }); } catch (err) { /* old webviews */ }
        state.selectedId = id;
        var slot = selectedSlot();
        if (!slot || slot.locked_position) {
            renderInspector();
            renderCanvas();
            if (slot) { warnLockedOnDrag(ev); }
            return;
        }
        ev.preventDefault();
        var start = canvasPoint(ev);
        var origin = { x: slot.x, y: slot.y };
        var step = editStep();
        var press = { x: ev.clientX, y: ev.clientY };
        var targets = snapTargets(slot);
        function move(e) {
            // A click with a little pointer jitter is still a click, not a move.
            if (!state.dragging && !pastDragStart(press, e)) { return; }
            state.dragging = true;
            var pt = canvasPoint(e);
            var to = snapMoved({ x: origin.x + pt.x - start.x, y: origin.y + pt.y - start.y, w: slot.w, h: slot.h }, targets, e.altKey);
            if (to.x !== slot.x || to.y !== slot.y) {
                step.change();
                slot.x = to.x;
                slot.y = to.y;
                clampSlot(slot);
                markDirty();
            }
            renderCanvas();
            drawGuides(to.guides);
        }
        function up() {
            state.dragging = false;
            document.removeEventListener("mousemove", move);
            document.removeEventListener("mouseup", up);
            step.end();
            renderAll();
            scheduleMeasure();
        }
        document.addEventListener("mousemove", move);
        document.addEventListener("mouseup", up);
    }

    /* Lines a dragged box can snap to: the scene's edges and middle, and the other boxes' (null: no helper). */
    function snapTargets(slot) {
        var C = window.SporeCanvasTools;
        if (!C || !C.snapTargets) { return null; }
        return C.snapTargets({ x: 0, y: 0, w: state.model.width, h: state.model.height, kind: "canvas" },
            state.model.slots.filter(function (other) { return other !== slot && other.visible; }));
    }

    function snapDistance() {
        return (window.SporeCanvasTools.SNAP_SCREEN_PX || 6) / canvasScale();
    }

    function hasLine(guides, axis) {
        return !!(guides && guides.lines.some(function (line) { return line.axis === axis; }));
    }

    /* Where a moved box ends up: on a nearby line, else on the grid; with Alt exactly under the pointer. */
    function snapMoved(box, targets, free) {
        if (free) { return { x: Math.round(box.x), y: Math.round(box.y), guides: null }; }
        var near = targets ? window.SporeCanvasTools.snapMove(box, targets, snapDistance()) : null;
        return {
            x: near && hasLine(near.guides, "x") ? near.x : snapValue(box.x),
            y: near && hasLine(near.guides, "y") ? near.y : snapValue(box.y),
            guides: near && near.guides
        };
    }

    /* After renderCanvas(), which clears them. */
    function drawGuides(guides) {
        if (guides && window.SporeCanvasTools) { window.SporeCanvasTools.renderGuides($("mc-canvas"), guides); }
    }

    /* Dragging a locked box does nothing; say why once the mouse actually moves. */
    function warnLockedOnDrag(ev) {
        var x0 = ev.clientX;
        var y0 = ev.clientY;
        function move(e) {
            if (Math.abs(e.clientX - x0) + Math.abs(e.clientY - y0) < 6) { return; }
            done();
            notify({
                type: "info",
                title: "This box's position is locked",
                message: "Untick “Lock position” in its settings to move or resize it.",
                dedupe: "container_locked_position"
            });
        }
        function done() {
            document.removeEventListener("mousemove", move);
            document.removeEventListener("mouseup", done);
        }
        document.addEventListener("mousemove", move);
        document.addEventListener("mouseup", done);
    }

    function startResize(ev, dir) {
        ev.preventDefault();
        var slot = selectedSlot();
        if (!slot || slot.locked_position) { return; }
        var start = canvasPoint(ev);
        var origin = { x: slot.x, y: slot.y, w: slot.w, h: slot.h };
        var step = editStep();
        var press = { x: ev.clientX, y: ev.clientY };
        // A corner only changes the height once the pointer has moved up or down (and the width
        // once it has moved sideways), and a box already under 20px isn't pushed up to 20px.
        var minW = Math.min(20, origin.w);
        var minH = Math.min(20, origin.h);
        var targets = snapTargets(slot);
        var sideways = false;
        var upDown = false;
        function move(e) {
            if (!state.dragging && !pastDragStart(press, e)) { return; }
            state.dragging = true;
            sideways = sideways || Math.abs((e.clientX || 0) - press.x) >= DRAG_START_PX;
            upDown = upDown || Math.abs((e.clientY || 0) - press.y) >= DRAG_START_PX;
            var pt = canvasPoint(e);
            var dx = pt.x - start.x;
            var dy = pt.y - start.y;
            var next = { x: slot.x, y: slot.y, w: slot.w, h: slot.h };
            // Alt: exactly under the pointer, without the grid and the other boxes' lines.
            var toGrid = e.altKey ? Math.round : snapValue;
            if (sideways && dir.indexOf("e") !== -1) { next.w = Math.max(minW, toGrid(origin.w + dx)); }
            if (upDown && dir.indexOf("s") !== -1) { next.h = Math.max(minH, toGrid(origin.h + dy)); }
            if (sideways && dir.indexOf("w") !== -1) {
                var width = Math.max(minW, toGrid(origin.w - dx));
                next.x = origin.x + (origin.w - width);
                next.w = width;
            }
            if (upDown && dir.indexOf("n") !== -1) {
                var height = Math.max(minH, toGrid(origin.h - dy));
                next.y = origin.y + (origin.h - height);
                next.h = height;
            }
            var guides = null;
            if (targets && !e.altKey) {
                var near = window.SporeCanvasTools.snapResize(origin, dir, sideways ? dx : 0, upDown ? dy : 0,
                    { min: { w: minW, h: minH } }, targets, snapDistance());
                guides = { lines: near.guides.lines.filter(function (line) { return line.axis === "x" ? sideways : upDown; }), labels: [] };
                if (hasLine(guides, "x")) { next.x = near.box.x; next.w = near.box.w; }
                if (hasLine(guides, "y")) { next.y = near.box.y; next.h = near.box.h; }
            }
            if (next.x !== slot.x || next.y !== slot.y || next.w !== slot.w || next.h !== slot.h) {
                step.change();
                ["x", "y", "w", "h"].forEach(function (key) { slot[key] = next[key]; });
                clampSlot(slot);
                markDirty();
            }
            renderCanvas();
            drawGuides(guides);
        }
        function up() {
            state.dragging = false;
            document.removeEventListener("mousemove", move);
            document.removeEventListener("mouseup", up);
            step.end();
            // Back from drawn sizes to the solved layout.
            renderAll();
            scheduleMeasure();
        }
        document.addEventListener("mousemove", move);
        document.addEventListener("mouseup", up);
    }

    function startGutter(ev, axis, bar) {
        ev.preventDefault();
        var start = canvasPoint(ev);
        var origin = state.model.spacing || 0;
        var step = editStep();
        var press = { x: ev.clientX, y: ev.clientY };
        function move(e) {
            if (!state.gapDragging && !pastDragStart(press, e)) { return; }
            state.gapDragging = bar;
            var pt = canvasPoint(e);
            var delta = axis === "vertical" ? pt.y - start.y : pt.x - start.x;
            var spacing = clamp(Math.round(origin + delta), 0, 200);
            if (spacing !== state.model.spacing) {
                step.change();
                state.model.spacing = spacing;
                markDirty();
            }
            renderCanvas();
        }
        function up() {
            state.gapDragging = null;
            document.removeEventListener("mousemove", move);
            document.removeEventListener("mouseup", up);
            step.end();
            renderAll();
        }
        document.addEventListener("mousemove", move);
        document.addEventListener("mouseup", up);
    }

    function callout(host, text) {
        var box = document.createElement("p");
        box.className = "ss-callout";
        box.textContent = text;
        host.appendChild(box);
    }

    function fieldRow(parent, labelText) {
        var row = document.createElement("div");
        row.className = "ss-form-row";
        var label = document.createElement("label");
        label.textContent = labelText;
        row.appendChild(label);
        parent.appendChild(row);
        return row;
    }

    /*
     * A collapsible inspector section, the same card as the template inspector's sections:
     * icon, title, a one-line summary while closed, and a chevron. ``key`` remembers it
     * open or closed while the editor stays open.
     */
    function inspectorSection(host, key, iconName, title, summaryText, build) {
        var details = document.createElement("details");
        details.className = "ss-collapse mc-section";
        details.setAttribute("data-mc-section", key);
        var open = state.openSections[key];
        if (open === undefined ? !!SECTION_DEFAULTS[key] : open) { details.setAttribute("open", ""); }
        var summary = document.createElement("summary");
        summary.className = "ss-collapse__summary";
        summary.setAttribute("data-section", title);
        summary.innerHTML = '<span class="ss-collapse__icon">' + UI.icon(iconName) + "</span>";
        var titleNode = document.createElement("span");
        titleNode.className = "ss-collapse__title";
        titleNode.textContent = title;
        summary.appendChild(titleNode);
        var sumNode = document.createElement("span");
        sumNode.className = "ss-collapse__sum";
        sumNode.textContent = summaryText || "";
        summary.appendChild(sumNode);
        summary.insertAdjacentHTML("beforeend", UI.icon("chevron", "ss-collapse__chev"));
        details.appendChild(summary);
        var body = document.createElement("div");
        body.className = "ss-collapse__body";
        build(body);
        details.appendChild(body);
        details.addEventListener("toggle", function () {
            state.openSections[key] = details.hasAttribute("open");
        });
        host.appendChild(details);
        return details;
    }

    /* Top of the inspector: what is selected (same look as the template inspector's element card). */
    function headerCard(host, iconName, name, pathParts, chipText) {
        var card = document.createElement("div");
        card.className = "ss-elhead mc-head";
        card.innerHTML = '<div class="ss-elhead__icon">' + UI.icon(iconName) + "</div>" +
            '<div class="ss-elhead__text"><div class="ss-elhead__id"></div><div class="ss-elhead__path"></div></div>';
        card.querySelector(".ss-elhead__id").textContent = name;
        var path = card.querySelector(".ss-elhead__path");
        pathParts.forEach(function (part) {
            // Plain strings have a .bold() method, so test for an object, not for .bold.
            if (part && typeof part === "object") {
                var b = document.createElement("b");
                b.textContent = part.bold;
                path.appendChild(b);
            } else {
                path.appendChild(document.createTextNode(part));
            }
        });
        if (chipText) {
            var chip = document.createElement("span");
            chip.className = "ss-chip";
            chip.textContent = chipText;
            card.appendChild(chip);
        }
        host.appendChild(card);
        return card;
    }

    /* Small "ADVANCED" divider between the everyday sections and the rest. */
    function moreDivider(host, text) {
        var line = document.createElement("div");
        line.className = "mc-more";
        line.textContent = text;
        host.appendChild(line);
    }

    /* Grey help line under a field. */
    function helpLine(host, text) {
        var help = document.createElement("p");
        help.className = "mc-help";
        help.textContent = text;
        host.appendChild(help);
        return help;
    }

    function plural(n, one, many) {
        return n + " " + (n === 1 ? one : many);
    }

    /* Which list a template came from: spore, legacy, builtin, or "" when it is missing. */
    function templateKind(name) {
        if (state.templates.spore.indexOf(name) !== -1) { return "spore"; }
        if (state.templates.builtin.indexOf(name) !== -1) { return "builtin"; }
        if (state.templates.legacy.indexOf(name) !== -1) { return "legacy"; }
        return "";
    }

    function sizeText(name) {
        var size = state.sizes[name];
        return size ? size.w + "×" + size.h : "";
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

    function sceneUrl() {
        return location.origin + "/" + (state.model ? state.model.route : "");
    }

    function addNumber(parent, label, value, onChange, extra) {
        var row = fieldRow(parent, label);
        var input = document.createElement("input");
        input.type = "number";
        input.value = value == null ? "" : value;
        if (extra) {
            Object.keys(extra).forEach(function (key) { input[key] = extra[key]; });
        }
        input.addEventListener("change", function () {
            var number = input.value === "" ? null : Number(input.value);
            var stored;
            commit(function () { stored = onChange(number); });
            // onChange returns the value it kept (clamped), so the field shows what is saved.
            if (stored !== undefined) { input.value = stored == null ? "" : String(stored); }
        });
        row.appendChild(input);
        return input;
    }

    /* ``uiOnly``: onChange changes only editor state; it commits itself if it changes the container. */
    function addCheck(parent, label, checked, onChange, uiOnly) {
        var row = document.createElement("label");
        row.className = "mc-check";
        var input = document.createElement("input");
        input.type = "checkbox";
        input.checked = !!checked;
        input.addEventListener("change", function () {
            if (uiOnly) {
                onChange(input.checked);
                return;
            }
            commit(function () { onChange(input.checked); });
        });
        row.appendChild(input);
        row.appendChild(document.createTextNode(label));
        parent.appendChild(row);
        return input;
    }

    /* Container backgrounds are opaque hex (the server rejects anything else). */
    function buildBackgroundSwatch() {
        var swatch = document.createElement("button");
        swatch.type = "button";
        swatch.className = "ss-color__swatch";
        swatch.title = "Pick the background color";
        swatch.setAttribute("aria-label", swatch.title);
        var checker = document.createElement("span");
        checker.className = "ss-color__checker";
        var fill = document.createElement("span");
        fill.className = "ss-color__fill";
        fill.style.background = state.model.background;
        swatch.appendChild(checker);
        swatch.appendChild(fill);
        swatch.addEventListener("click", function () {
            var P = window.MycelianColorPicker;
            if (!P) { return; }
            var start = state.model.background;
            function live(v) {
                state.model.background = v;
                fill.style.background = P.swatchBackground(v);
                renderCanvas();
            }
            P.open({
                anchor: swatch,
                value: start,
                allowAlpha: false,
                preferredFormat: "hex",
                title: "Scene background",
                onInput: live,
                onDone: function (v) {
                    live(start);
                    if (v && v !== start && /^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(v)) {
                        commit(function () { state.model.background = v; });
                        fill.style.background = v;
                    }
                },
                onCancel: function () { live(start); }
            });
        });
        return swatch;
    }

    /* One undo step for ``fn``'s edit; an edit that changes nothing leaves no step and no "Unsaved". */
    function commit(fn) {
        var step = editStep();
        step.change();
        fn();
        pruneSimulate();
        step.end();
        renderCanvas();
        refreshInspectorText();
        // Boxes added, removed or swapped to another template: the library's "In scene" chips follow.
        syncUsedChips();
    }

    var INSPECTOR_FOCUSABLE = "input, select, textarea, button, summary";

    /* What a control is called: its row's label, its check box text, or a button's own text. */
    function controlName(el) {
        var row = el.closest(".ss-form-row, .mc-check");
        if (row) {
            var label = row.classList.contains("mc-check") ? row : row.querySelector("label");
            return "row:" + (label ? label.textContent.trim() : "");
        }
        if (el.tagName === "SUMMARY") { return "summary"; }
        return "button:" + (el.getAttribute("data-value") || el.textContent.trim());
    }

    function controlIndex(el, scope) {
        var row = el.closest(".ss-form-row, .mc-check");
        return Array.prototype.indexOf.call((row || scope).querySelectorAll(INSPECTOR_FOCUSABLE), el);
    }

    /* The focused inspector control, remembered by section, name and place (not by node). */
    function inspectorFocusKey(host) {
        var el = document.activeElement;
        if (!el || el === document.body || !el.closest || !host.contains(el)) { return null; }
        var section = el.closest("[data-mc-section]");
        var name = controlName(el);
        return {
            section: section ? section.getAttribute("data-mc-section") : "",
            name: name,
            index: name.indexOf("row:") === 0 ? controlIndex(el, section || host) : -1,
            slot: state.selectedId
        };
    }

    /*
     * A redraw replaces every control, which would drop the focus to the page (and the next
     * arrow key would move the box). Put it back on the same control; if that is gone (the
     * box was removed), on its section's header or the canvas.
     */
    function restoreInspectorFocus(host, key) {
        if (!key) { return; }
        var active = document.activeElement;
        if (active && active !== document.body && active.isConnected !== false) { return; }
        var section = key.section ? host.querySelector('[data-mc-section="' + key.section + '"]') : null;
        var scope = section || host;
        var target = null;
        if (key.slot === state.selectedId) {
            Array.prototype.some.call(scope.querySelectorAll(INSPECTOR_FOCUSABLE), function (el) {
                if (el.disabled || controlName(el) !== key.name) { return false; }
                if (key.index >= 0 && controlIndex(el, scope) !== key.index) { return false; }
                target = el;
                return true;
            });
            if (!target && section) { target = section.querySelector("summary"); }
        }
        if (!target) { target = $("mc-canvas"); }
        if (target) {
            try { target.focus({ preventScroll: true }); } catch (err) { target.focus(); }
        }
    }

    /* Save what is being typed in the inspector (a field only writes on change). */
    function commitInspectorField() {
        var host = $("mc-inspector-host");
        var active = document.activeElement;
        if (host && active && host.contains(active) && isFormField(active) && active.blur) { active.blur(); }
    }

    function renderInspector() {
        var host = $("mc-inspector-host");
        if (!host) { return; }
        var focusKey = inspectorFocusKey(host);
        commitInspectorField();
        host.textContent = "";
        drawInspector(host);
        linkRowLabels(host);
        restoreInspectorFocus(host, focusKey);
    }

    /*
     * fieldRow() draws the label before its control exists: point each row's label at the
     * row's field (for/id), so screen readers name it and clicking the label focuses it.
     */
    var rowFieldSeq = 0;
    function linkRowLabels(host) {
        Array.prototype.forEach.call(host.querySelectorAll(".ss-form-row"), function (row) {
            var label = null;
            for (var c = row.firstElementChild; c; c = c.nextElementSibling) {
                if (c.tagName === "LABEL") { label = c; break; }
            }
            if (!label || label.htmlFor || !(label.textContent || "").trim()) { return; }
            var field = row.querySelector("input:not([type=hidden]), select, textarea");
            if (!field || field.getAttribute("aria-label") || field.getAttribute("aria-labelledby")) { return; }
            if (field.closest("label") && field.closest("label") !== label) { return; }
            if (!field.id) { rowFieldSeq += 1; field.id = "mc-row-field-" + rowFieldSeq; }
            label.htmlFor = field.id;
        });
    }

    function drawInspector(host) {
        if (!state.model) {
            var empty = document.createElement("div");
            empty.className = "ss-empty mc-empty";
            empty.textContent = "No scene yet. A scene puts several templates on one OBS browser source.";
            var make = document.createElement("button");
            make.type = "button";
            make.className = "ss-btn ss-btn--primary";
            make.innerHTML = UI.icon("plus") + "<span>New scene</span>";
            make.addEventListener("click", createContainer);
            empty.appendChild(document.createElement("br"));
            empty.appendChild(make);
            host.appendChild(empty);
            return;
        }
        var slot = selectedSlot();
        if (!slot) {
            renderContainerInspector(host);
        } else {
            renderSlotInspector(host, slot);
        }
        if (window.SporeStudioTips) { window.SporeStudioTips.upgrade(host); }
    }

    /* Container settings: every shared space, with rename / select / remove. */
    function renderSpacesList(host) {
        var list = spaces();
        if (!list.length) {
            callout(host, "Want boxes to make room for each other? Select a box (for example FF7) and pick " +
                "“Fits its content” under Sizing. The box next to it (for example chat) is set to " +
                "“Fills leftover space” so it shrinks when FF7 needs more room.");
            return;
        }
        list.forEach(function (space) {
            var card = document.createElement("div");
            card.className = "mc-space-card";
            card.style.setProperty("--mc-space-color", space.color);
            var head = document.createElement("div");
            head.className = "mc-space-card__head";
            var dot = document.createElement("span");
            dot.className = "mc-space-dot";
            dot.style.background = space.color;
            head.appendChild(dot);
            var name = document.createElement("input");
            name.type = "text";
            name.value = space.id;
            name.setAttribute("aria-label", "Shared space name");
            name.className = "mc-space-card__name";
            name.addEventListener("change", function () {
                var next = name.value.trim();
                if (!next || next.indexOf("/") !== -1 || next.length > 64 ||
                    (next !== space.id && linkIds().indexOf(next) !== -1)) {
                    name.value = space.id;
                    notify({ type: "warning", title: "Pick another name",
                        message: "Names must be unique, up to 64 characters, without “/”." });
                    return;
                }
                commit(function () {
                    space.members.forEach(function (slot) { slot.link.id = next; });
                });
                renderInspector();
            });
            head.appendChild(name);
            card.appendChild(head);
            var detail = document.createElement("div");
            detail.className = "mc-space-card__detail";
            detail.textContent = space.members.map(function (slot) {
                return boxLabel(slot) + " (" + (roleOf(slot) === "fit" ? "fits content" : "fills leftover") + ")";
            }).join(" → ") + " · " + directionText(space.axis);
            card.appendChild(detail);
            var actions = document.createElement("div");
            actions.className = "mc-inline";
            var select = document.createElement("button");
            select.type = "button";
            select.className = "ss-btn";
            select.textContent = "Show on canvas";
            select.addEventListener("click", function () {
                flagSlots(space.members.map(function (slot) { return slot.id; }));
            });
            actions.appendChild(select);
            var remove = document.createElement("button");
            remove.type = "button";
            remove.className = "ss-btn ss-btn--ghost";
            remove.textContent = "Stop sharing";
            remove.title = "Makes every box in this space Fixed again.";
            remove.addEventListener("click", function () {
                commit(function () {
                    space.members.forEach(function (slot) {
                        slot.link = null;
                        delete state.simulate[slot.id];
                    });
                });
                renderInspector();
            });
            actions.appendChild(remove);
            card.appendChild(actions);
            host.appendChild(card);
        });
    }

    /* Nothing selected: the scene's own settings. */
    function renderContainerInspector(host) {
        var boxes = state.model.slots.length;
        headerCard(host, "scenes", state.model.name || "Untitled scene",
            ["Scene · " + state.model.width + "×" + state.model.height + " · " + plural(boxes, "box", "boxes")],
            state.model.enabled ? "On" : "Off");
        var hint = document.createElement("p");
        hint.className = "mc-hint mc-inspector-hint";
        hint.textContent = boxes
            ? "Click a box on the canvas to edit it."
            : "Add templates from the panel on the left: click one, or drag it onto the scene.";
        host.appendChild(hint);

        inspectorSection(host, "general", "tag", "General", "/" + (state.model.route || ""), function (body) {
            var name = document.createElement("input");
            name.type = "text";
            name.value = state.model.name;
            name.addEventListener("change", function () {
                commit(function () { state.model.name = name.value.trim() || state.model.name; });
                name.value = state.model.name;
            });
            fieldRow(body, "Name").appendChild(name);

            var route = document.createElement("input");
            route.type = "text";
            route.value = state.model.route;
            route.spellcheck = false;
            route.addEventListener("change", function () {
                commit(function () { state.model.route = route.value.trim(); });
                route.value = state.model.route;
                urlText.textContent = sceneUrl();
            });
            fieldRow(body, "Web address").appendChild(route);

            var url = document.createElement("div");
            url.className = "mc-url";
            url.innerHTML = UI.icon("link");
            var urlText = document.createElement("span");
            urlText.className = "mc-url__text";
            urlText.textContent = sceneUrl();
            url.appendChild(urlText);
            var copy = document.createElement("button");
            copy.type = "button";
            copy.className = "ss-icon-btn mc-url__copy";
            copy.innerHTML = UI.icon("copy");
            copy.setAttribute("aria-label", "Copy the scene address");
            bindTip(copy, "Copy the address. Paste it into an OBS browser source.");
            copy.addEventListener("click", function () {
                var text = sceneUrl();
                copyText(text).then(function () {
                    notify({ type: "success", title: "Address copied", message: text, dedupe: "container_url_copy" });
                }, function () {
                    notify({ type: "warning", title: "Couldn't copy the address", message: "Select it and copy it by hand: " + text });
                });
            });
            url.appendChild(copy);
            body.appendChild(url);
            var toObs = document.createElement("button");
            toObs.type = "button";
            toObs.className = "ss-btn ss-btn--block mc-obs-add";
            toObs.innerHTML = UI.icon("plus") + "<span>Add to OBS</span>";
            bindTip(toObs, "Put this scene into one of your OBS scenes as a browser source.");
            toObs.addEventListener("click", addSceneToObs);
            body.appendChild(toObs);
            helpLine(body, "Or add this address as a browser source in OBS yourself. Save the scene first so OBS gets your changes.");

            addCheck(body, "Scene is on (its address works and it is listed on the About page)", state.model.enabled, function (checked) {
                state.model.enabled = checked;
            });
        });

        var sums = sceneSummaries();
        if (boxes) {
            inspectorSection(host, "boxes", "layers", "Boxes", sums.boxes, renderBoxList);
        }
        inspectorSection(host, "canvas", "frame", "Canvas", sums.canvas, function (body) {
            var preset = document.createElement("select");
            [
                ["Custom", 0, 0],
                ["1920 × 1080 (Full HD)", 1920, 1080],
                ["1280 × 720 (HD)", 1280, 720],
                ["1080 × 1920 (portrait)", 1080, 1920],
                ["720 × 1280 (portrait)", 720, 1280]
            ].forEach(function (item) {
                var opt = document.createElement("option");
                opt.value = item[1] + "x" + item[2];
                opt.textContent = item[0];
                if (item[1] === state.model.width && item[2] === state.model.height) {
                    opt.selected = true;
                }
                preset.appendChild(opt);
            });
            preset.addEventListener("change", function () {
                var parts = preset.value.split("x");
                var w = Number(parts[0]);
                var h = Number(parts[1]);
                if (!w || !h || (w === state.model.width && h === state.model.height)) { return; }
                pickResolution(w, h);
            });
            fieldRow(body, "Resolution").appendChild(preset);

            var dims = document.createElement("div");
            dims.className = "mc-inline";
            body.appendChild(dims);
            /* The preset follows typed sizes (updated in place so Tab keeps moving through the fields). */
            function syncPreset() {
                var key = state.model.width + "x" + state.model.height;
                var match = Array.prototype.some.call(preset.options, function (opt) { return opt.value === key; });
                preset.value = match ? key : "0x0";
            }
            addNumber(dims, "Width", state.model.width, function (value) {
                state.model.width = limited("width", value, state.model.width);
                syncPreset();
                return state.model.width;
            }, { min: LIMITS.width[0], max: LIMITS.width[1] });
            addNumber(dims, "Height", state.model.height, function (value) {
                state.model.height = limited("height", value, state.model.height);
                syncPreset();
                return state.model.height;
            }, { min: LIMITS.height[0], max: LIMITS.height[1] });

            var bg = document.createElement("select");
            ["transparent", "custom"].forEach(function (value) {
                var opt = document.createElement("option");
                opt.value = value;
                opt.textContent = value === "transparent" ? "Transparent (OBS shows what is behind)" : "Solid color";
                opt.selected = (state.model.background === "transparent") === (value === "transparent");
                bg.appendChild(opt);
            });
            bg.addEventListener("change", function () {
                commit(function () {
                    state.model.background = bg.value === "transparent" ? "transparent" : "#111111";
                });
                renderInspector();
            });
            fieldRow(body, "Background").appendChild(bg);
            if (state.model.background !== "transparent") {
                fieldRow(body, "Color").appendChild(buildBackgroundSwatch());
            }

            var snap = addNumber(body, "Snap grid (px)", state.model.snap, function (value) {
                state.model.snap = clamp(Math.round(value || 0), 0, 64);
                return state.model.snap;
            }, { min: 0, max: 64 });
            snap.parentNode.title = "Boxes you move or resize line up on a grid this many pixels apart. 0 turns snapping off.";
        });

        inspectorSection(host, "spaces", "fill_space", "Shared spaces", sums.spaces, function (body) {
                var spacingRow = fieldRow(body, "Gap between boxes in a shared space");
                spacingRow.classList.add("mc-gap-row");
                spacingRow.title = "Space left between boxes that share space. A box that has closed up takes no gap.";
                var spacing = document.createElement("input");
                spacing.type = "range";
                spacing.min = "0";
                spacing.max = "200";
                spacing.value = String(state.model.spacing || 0);
                spacing.setAttribute("aria-label", "Gap between boxes in a shared space");
                var spacingNum = document.createElement("input");
                spacingNum.type = "number";
                spacingNum.min = "0";
                spacingNum.max = "200";
                spacingNum.value = String(state.model.spacing || 0);
                spacingNum.setAttribute("aria-label", "Gap in pixels");
                function setSpacing(value) {
                    commit(function () { state.model.spacing = clamp(Math.round(Number(value) || 0), 0, 200); });
                    renderInspector();
                }
                // Dragging the slider previews the gap live; one undo step for the whole drag.
                var sliding = false;
                spacing.addEventListener("input", function () {
                    if (!sliding) {
                        pushHistory();
                        sliding = true;
                    }
                    state.model.spacing = clamp(Math.round(Number(spacing.value) || 0), 0, 200);
                    spacingNum.value = String(state.model.spacing);
                    markDirty();
                    renderCanvas();
                });
                spacing.addEventListener("change", function () {
                    if (!sliding) {
                        setSpacing(spacing.value);
                        return;
                    }
                    sliding = false;
                    state.model.spacing = clamp(Math.round(Number(spacing.value) || 0), 0, 200);
                    spacingNum.value = String(state.model.spacing);
                    markDirty();
                    renderCanvas();
                });
                spacingNum.addEventListener("change", function () { setSpacing(spacingNum.value); });
                var gapLine = document.createElement("div");
                gapLine.className = "mc-gap";
                gapLine.appendChild(spacing);
                gapLine.appendChild(spacingNum);
                spacingRow.appendChild(gapLine);
                renderSpacesList(body);
            });
    }

    /* Plain-language state of the scene's sections, shown on their closed headers. */
    function sceneSummaries() {
        var list = spaces();
        return {
            general: "/" + (state.model.route || ""),
            boxes: plural(state.model.slots.length, "box", "boxes"),
            canvas: state.model.width + "×" + state.model.height + " · " +
                (state.model.background === "transparent" ? "Transparent" : state.model.background),
            spaces: list.length ? plural(list.length, "space", "spaces") : "None"
        };
    }

    /*
     * After an edit: the header card and the closed-section summaries follow the model
     * without redrawing the inspector (a redraw would take the focus out of the field).
     */
    function refreshInspectorText() {
        var host = $("mc-inspector-host");
        if (!host || !state.model) { return; }
        var slot = selectedSlot();
        var sums = slot ? slotSummaries(slot) : sceneSummaries();
        Object.keys(sums).forEach(function (key) {
            var node = host.querySelector('[data-mc-section="' + key + '"] .ss-collapse__sum');
            if (node) { node.textContent = sums[key]; }
        });
        if (slot) {
            var boxName = host.querySelector(".mc-head .ss-elhead__id");
            if (boxName) { boxName.textContent = boxLabel(slot); }
            return;
        }
        var id = host.querySelector(".mc-head .ss-elhead__id");
        var path = host.querySelector(".mc-head .ss-elhead__path");
        var chip = host.querySelector(".mc-head .ss-chip");
        if (id) { id.textContent = state.model.name || "Untitled scene"; }
        if (path) {
            path.textContent = "Scene · " + state.model.width + "×" + state.model.height + " · " +
                plural(state.model.slots.length, "box", "boxes");
        }
        if (chip) { chip.textContent = state.model.enabled ? "On" : "Off"; }
    }

    /* Plain-language state of a box's sections, shown on their closed headers. */
    function slotSummaries(slot) {
        var role = roleOf(slot);
        var space = slot.link ? slot.link.id : "";
        return {
            content: (slot.visible ? "" : "Hidden · ") + (slot.opacity < 100 ? slot.opacity + "% · " : "") +
                (slot.fit === "scale" ? "Scaled" : "Native size"),
            sizing: role === "fixed"
                ? "Fixed · " + slot.w + "×" + slot.h
                : (role === "fit" ? "Fits content" : "Fills leftover") + " · " + space,
            position: slot.x + ", " + slot.y + (slot.locked_position ? " · locked" : ""),
            audio: slot.audio.muted || slot.audio.volume <= 0 ? "Muted" : "On · " + slot.audio.volume + "%",
            advanced: (slot.pointer_events ? "Clickable" : "Click-through") + " · padding " +
                (slot.padding.t === slot.padding.r && slot.padding.r === slot.padding.b && slot.padding.b === slot.padding.l
                    ? slot.padding.t : "mixed")
        };
    }

    /* True when the template editor can open this template (it is in its template list). */
    function editableTemplate(name) {
        var sel = document.getElementById("ss-template-select");
        if (!sel) { return false; }
        return Array.prototype.some.call(sel.options || [], function (opt) { return opt.value === name; });
    }

    /* Leave Scenes (asking first about unsaved changes) and open ``name`` in the template editor. */
    function editTemplate(name) {
        setMode("templates", function () {
            var sel = document.getElementById("ss-template-select");
            if (!sel || sel.value === name) { return; }
            sel.value = name;
            sel.dispatchEvent(new Event("change", { bubbles: true }));
        });
    }

    function renderSlotInspector(host, slot) {
        var kind = templateKind(slot.template);
        // The kind shows in the library; the header only flags a template that is gone.
        var card = headerCard(host, "file", boxLabel(slot),
            ["Box in ", { bold: state.model.name || "this scene" }],
            kind ? "" : "Missing");
        bindTip(card.querySelector(".ss-elhead__text"), kind
            ? (kindWord(slot.template) === "Template" ? "Template" : kindWord(slot.template) + " template") + " “" + slot.template + "” in the scene “" + (state.model.name || "") + "”"
            : "“" + slot.template + "” was not found. Pick another template under Content.");
        if (state.known[slot.template] && editableTemplate(slot.template)) {
            var edit = document.createElement("button");
            edit.type = "button";
            edit.className = "ss-btn ss-btn--sm mc-head__edit";
            edit.textContent = "Edit template";
            bindTip(edit, "Open “" + slot.template + "” in the template editor (leaves Scenes).");
            edit.addEventListener("click", function () { editTemplate(slot.template); });
            card.appendChild(edit);
        }
        var sums = slotSummaries(slot);

        inspectorSection(host, "content", "file", "Content", sums.content, function (body) {
            var picker = document.createElement("select");
            allTemplateNames().forEach(function (name) {
                var opt = document.createElement("option");
                opt.value = name;
                opt.textContent = name;
                opt.selected = name === slot.template;
                picker.appendChild(opt);
            });
            if (!state.known[slot.template]) {
                var missing = document.createElement("option");
                missing.value = slot.template;
                missing.textContent = slot.template + " (missing)";
                missing.selected = true;
                picker.appendChild(missing);
            }
            picker.addEventListener("change", function () {
                commit(function () { swapTemplate(slot, picker.value); });
                renderInspector();
            });
            var templateRow = fieldRow(body, "Template");
            templateRow.title = "The template this box shows. Pick another to swap it; the box keeps its place and size.";
            templateRow.appendChild(picker);

            var boxName = document.createElement("input");
            boxName.type = "text";
            boxName.maxLength = 60;
            boxName.value = slot.name || "";
            boxName.placeholder = slot.template;
            boxName.addEventListener("change", function () {
                commit(function () { slot.name = boxName.value.replace(/\s+/g, " ").trim(); });
                boxName.value = slot.name;
            });
            var nameRow = fieldRow(body, "Box name");
            nameRow.title = "Optional. Tells two boxes with the same template apart, here and in connectors.";
            nameRow.appendChild(boxName);

            addCheck(body, "Visible", slot.visible, function (checked) { slot.visible = checked; });
            addNumber(body, "Opacity %", slot.opacity, function (value) {
                slot.opacity = clamp(Math.round(value || 0), 0, 100);
                return slot.opacity;
            }, { min: 0, max: 100 });

            var fit = document.createElement("select");
            [["native", "Native (the template fills the box)"], ["scale", "Scale from design size"]].forEach(function (item) {
                var opt = document.createElement("option");
                opt.value = item[0];
                opt.textContent = item[1];
                opt.selected = slot.fit === item[0];
                fit.appendChild(opt);
            });
            fit.addEventListener("change", function () {
                commit(function () {
                    slot.fit = fit.value;
                    var size = state.sizes[slot.template];
                    if (slot.fit === "scale" && size && !slot.design_width && !slot.design_height) {
                        slot.design_width = size.w;
                        slot.design_height = size.h;
                    }
                });
                renderInspector();
            });
            var fitRow = fieldRow(body, "Fit");
            fitRow.title = "Native: the template lays itself out in the box. Scale: it is drawn at its design size and shrunk or grown to fit.";
            fitRow.appendChild(fit);
            if (slot.fit === "scale") {
                var design = document.createElement("div");
                design.className = "mc-inline";
                body.appendChild(design);
                addNumber(design, "Design width", slot.design_width || slot.w, function (value) {
                    slot.design_width = clamp(Math.round(value || slot.w), 1, LIMITS.w[1]);
                    return slot.design_width;
                }, { min: 1, max: 7680 });
                addNumber(design, "Design height", slot.design_height || slot.h, function (value) {
                    slot.design_height = clamp(Math.round(value || slot.h), 1, LIMITS.h[1]);
                    return slot.design_height;
                }, { min: 1, max: 4320 });
            }
        });

        inspectorSection(host, "sizing", "fill_space", "Sizing", sums.sizing, function (body) {
            renderSizingSection(body, slot);
        });

        inspectorSection(host, "position", "move", "Position", sums.position, function (body) {
            var rows = [
                [["X", "x", state.model.width], ["Y", "y", state.model.height]],
                [["W", "w", state.model.width], ["H", "h", state.model.height]]
            ];
            rows.forEach(function (pair) {
                var dims = document.createElement("div");
                dims.className = "mc-inline";
                body.appendChild(dims);
                pair.forEach(function (spec) {
                    var row = fieldRow(dims, spec[0]);
                    var input = document.createElement("input");
                    input.type = "number";
                    input.min = String(LIMITS[spec[1]][0]);
                    input.max = String(LIMITS[spec[1]][1]);
                    input.value = slot[spec[1]];
                    var pct = document.createElement("div");
                    pct.className = "mc-pct";
                    function showPct() {
                        pct.textContent = (Math.round(slot[spec[1]] / spec[2] * 1000) / 10) + "% of canvas";
                    }
                    input.addEventListener("change", function () {
                        commit(function () {
                            slot[spec[1]] = limited(spec[1], input.value, slot[spec[1]]);
                        });
                        // Updated in place (not redrawn) so Tab still moves to the next field.
                        input.value = String(slot[spec[1]]);
                        showPct();
                    });
                    showPct();
                    row.appendChild(input);
                    row.appendChild(pct);
                });
            });
            if (roleOf(slot) !== "fixed") {
                helpLine(body, "W and H are the size you drew. In a shared space the box can end up smaller while the scene runs.");
            }
            var place = document.createElement("div");
            place.className = "mc-inline mc-actions";
            body.appendChild(place);
            var fill = actionButton("Fill scene", function () {
                slot.x = 0;
                slot.y = 0;
                slot.w = state.model.width;
                slot.h = state.model.height;
            });
            bindTip(fill, "Makes the box as big as the scene, for example for a background.");
            place.appendChild(fill);
            var center = actionButton("Center", function () {
                var spot = Tools.centered(slot, state.model);
                slot.x = spot.x;
                slot.y = spot.y;
            });
            bindTip(center, "Moves the box to the middle of the scene.");
            place.appendChild(center);

            var z = addNumber(body, "Z-order", slot.z, function (value) {
                slot.z = limited("z", value, slot.z);
                return slot.z;
            }, { min: LIMITS.z[0], max: LIMITS.z[1] });
            z.parentNode.title = "Boxes with a higher number are drawn on top.";
            var layer = document.createElement("div");
            layer.className = "mc-inline mc-actions";
            body.appendChild(layer);
            layer.appendChild(actionButton("Bring forward", function () { moveInStack(slot, 1); }));
            layer.appendChild(actionButton("Send backward", function () { moveInStack(slot, -1); }));
            var lock = addCheck(body, "Lock position", slot.locked_position, function (checked) {
                slot.locked_position = checked;
            });
            lock.parentNode.title = "Stops the box being moved or resized on the canvas. X, Y, W and H can still be typed.";
        });

        inspectorSection(host, "audio", "volume", "Audio", sums.audio, function (body) {
            addCheck(body, "Mute audio", slot.audio.muted, function (checked) { slot.audio.muted = checked; });
            addNumber(body, "Volume", slot.audio.volume, function (value) {
                slot.audio.volume = clamp(Math.round(value || 0), 0, 100);
                return slot.audio.volume;
            }, { min: 0, max: 100 });
        });

        moreDivider(host, "Advanced");
        inspectorSection(host, "advanced", "sliders", "Clicks and padding", sums.advanced, function (body) {
            var through = addCheck(body, "Click-through", !slot.pointer_events, function (checked) { slot.pointer_events = !checked; });
            through.parentNode.title = "Mouse clicks pass through this box to what is under it (for example in an OBS interact window).";

            var uniform = slot.padding.t === slot.padding.r && slot.padding.r === slot.padding.b && slot.padding.b === slot.padding.l;
            // Unticking keeps the four boxes open even while the values still match.
            var splitPadding = !uniform || !!state.splitPadding[slot.id];
            addCheck(body, "Padding same on all sides", !splitPadding, function (checked) {
                if (checked) {
                    delete state.splitPadding[slot.id];
                    var p = slot.padding;
                    // Only a real change to the padding is an undo step and an unsaved change.
                    if (!(p.t === p.r && p.r === p.b && p.b === p.l)) {
                        commit(function () {
                            var n = slot.padding.t;
                            slot.padding = { t: n, r: n, b: n, l: n };
                        });
                    }
                } else {
                    state.splitPadding[slot.id] = true;
                }
                renderInspector();
            }, true);
            if (!splitPadding) {
                addNumber(body, "Padding", slot.padding.t, function (value) {
                    var n = clamp(Math.round(value || 0), 0, 400);
                    slot.padding = { t: n, r: n, b: n, l: n };
                    return n;
                }, { min: 0, max: 400 });
            } else {
                var pads = document.createElement("div");
                pads.className = "mc-inline mc-inline--4";
                body.appendChild(pads);
                [["Top", "t"], ["Right", "r"], ["Bottom", "b"], ["Left", "l"]].forEach(function (spec) {
                    addNumber(pads, spec[0], slot.padding[spec[1]], function (value) {
                        slot.padding[spec[1]] = clamp(Math.round(value || 0), 0, 400);
                        return slot.padding[spec[1]];
                    }, { min: 0, max: 400 });
                });
            }
            helpLine(body, "Padding is empty space inside the box, around the template.");
        });

        var copyBox = document.createElement("button");
        copyBox.type = "button";
        copyBox.className = "ss-btn ss-btn--block mc-duplicate";
        copyBox.innerHTML = UI.icon("copy") + "<span>Duplicate box</span>";
        bindTip(copyBox, "Makes a second box with the same settings. (" + UI.shortcut("Ctrl+D") + ")");
        copyBox.addEventListener("click", function () { duplicateBox(slot); });
        host.appendChild(copyBox);
        var remove = actionButton("Remove from scene", function () {
            state.model.slots = state.model.slots.filter(function (item) { return item.id !== slot.id; });
            state.selectedId = null;
            renderInspector();
        });
        remove.classList.add("ss-btn--danger", "ss-btn--block", "mc-remove");
        remove.insertAdjacentHTML("afterbegin", UI.icon("trash"));
        bindTip(remove, "Takes the box out of this scene. The template itself is not deleted. (Delete)");
        host.appendChild(remove);
    }

    /* ---------------------------------------------------------------- boxes */

    /* Another template in the box. "Scale from design size" follows the new one's size, unless the user typed a size. */
    function swapTemplate(slot, name) {
        var was = state.sizes[slot.template];
        var size = state.sizes[name];
        if (slot.fit === "scale" && size && was && slot.design_width === was.w && slot.design_height === was.h) {
            slot.design_width = size.w;
            slot.design_height = size.h;
        }
        slot.template = name;
    }

    function removeBox(slot) {
        commit(function () {
            state.model.slots = state.model.slots.filter(function (item) { return item.id !== slot.id; });
            if (state.selectedId === slot.id) { state.selectedId = null; }
        });
        renderInspector();
        focusCanvasIfLost();
    }

    /*
     * A new box with the settings of ``source`` (a box, maybe of another scene), a little to the
     * lower right and on top. It starts as Fixed size: in the same shared space it would take
     * room away from the box it was copied from.
     */
    function addCopy(source) {
        var copy = JSON.parse(JSON.stringify(source));
        var shift = Math.max(20, snapValue(20));
        copy.id = newSlotId();
        copy.link = null;
        copy.locked_position = false;
        copy.x += shift;
        copy.y += shift;
        var spot = Tools.inside(copy, state.model);
        copy.x = spot.x;
        copy.y = spot.y;
        commit(function () {
            copy.z = topOfStack();
            state.model.slots.push(copy);
            state.selectedId = copy.id;
        });
        renderInspector();
        var el = slotElement(copy.id);
        if (el) { try { el.focus({ preventScroll: true }); } catch (err) { /* old webviews */ } }
        return copy;
    }

    function duplicateBox(slot) {
        commitInspectorField();
        return addCopy(slotById(slot.id) || slot);
    }

    function copyBoxToClip(slot) {
        commitInspectorField();
        state.copied = JSON.stringify(slotById(slot.id) || slot);
    }

    function pasteBox() {
        if (!state.copied || !state.model) { return; }
        // The next paste goes a step further, not on top of this one.
        state.copied = JSON.stringify(addCopy(JSON.parse(state.copied)));
    }

    function bringBack(id) {
        var slot = slotById(id);
        if (!slot) { return; }
        commit(function () {
            var spot = Tools.inside(slot, state.model);
            slot.x = spot.x;
            slot.y = spot.y;
            state.selectedId = id;
        });
        renderInspector();
    }

    /* Right-click, the menu key or Shift+F10 on a box (or its name tag). */
    function openBoxMenu(ev, id) {
        var S = window.SporeStudioShell;
        var slot = slotById(id);
        if (!S || !S.menu || !slot || state.dragging || state.gapDragging) { return; }
        ev.preventDefault();
        ev.stopPropagation();
        if (state.selectedId !== id) {
            commitInspectorField();
            state.selectedId = id;
            renderInspector();
            renderCanvas();
        }
        var at = { x: ev.clientX, y: ev.clientY };
        if (!at.x && !at.y) {
            // Opened with the keyboard: on the box itself.
            var rect = (slotElement(id) || ev.currentTarget).getBoundingClientRect();
            at = { x: rect.left + Math.min(24, rect.width / 2), y: rect.top + Math.min(24, rect.height / 2) };
        }
        function change(fn) {
            return function () {
                commit(fn);
                renderInspector();
            };
        }
        S.menu(at, [
            { label: "Duplicate", icon: "copy", shortcut: "Ctrl+D", onSelect: function () { duplicateBox(slot); } },
            { label: "Copy", shortcut: "Ctrl+C", onSelect: function () { copyBoxToClip(slot); } },
            { label: "Paste", shortcut: "Ctrl+V", disabled: !state.copied, onSelect: pasteBox },
            "-",
            { label: "Bring forward", icon: "layer_up", onSelect: change(function () { moveInStack(slot, 1); }) },
            { label: "Send backward", icon: "layer_down", onSelect: change(function () { moveInStack(slot, -1); }) },
            "-",
            slot.locked_position
                ? { label: "Unlock position", icon: "unlock", onSelect: change(function () { slot.locked_position = false; }) }
                : { label: "Lock position", icon: "lock", onSelect: change(function () { slot.locked_position = true; }) },
            slot.visible
                ? { label: "Hide", icon: "eye_off", onSelect: change(function () { slot.visible = false; }) }
                : { label: "Show", icon: "eye", onSelect: change(function () { slot.visible = true; }) },
            "-",
            { label: "Remove from scene", icon: "trash", danger: true, shortcut: "Del", onSelect: function () { removeBox(slot); } }
        ], { label: "Box “" + boxLabel(slot) + "”" });
    }

    /* Right-click on the scene itself: only when there is something to paste. */
    function openCanvasMenu(ev) {
        var S = window.SporeStudioShell;
        if (!S || !S.menu || !state.model || !state.copied) { return; }
        ev.preventDefault();
        S.menu({ x: ev.clientX, y: ev.clientY }, [
            { label: "Paste", icon: "copy", shortcut: "Ctrl+V", onSelect: pasteBox }
        ], { label: "Scene" });
    }

    /* Of two boxes with the same number, the later one is in front. */
    function frontFirst() {
        var slots = state.model.slots;
        return slots.slice().sort(function (a, b) {
            return ((b.z || 0) - (a.z || 0)) || (slots.indexOf(b) - slots.indexOf(a));
        });
    }

    /* The scene's boxes, front first: pick, hide, lock or reorder one, also when it can't be clicked on the canvas. */
    function renderBoxList(host) {
        var list = document.createElement("ul");
        list.className = "mc-boxes";
        var order = frontFirst();
        function toggle(row, slot, on, icon, offIcon, text, fn) {
            var button = document.createElement("button");
            button.type = "button";
            button.className = "ss-icon-btn mc-boxes__btn" + (on ? " is-on" : "");
            button.innerHTML = UI.icon(on ? icon : offIcon);
            // The same after a click, so the keyboard stays on this button.
            button.setAttribute("data-value", icon + ":" + slot.id);
            button.setAttribute("aria-label", text + " " + boxLabel(slot));
            bindTip(button, text);
            button.addEventListener("click", function () {
                commit(fn);
                renderInspector();
            });
            row.appendChild(button);
            return button;
        }
        order.forEach(function (slot, at) {
            var row = document.createElement("li");
            row.className = "mc-boxes__row" + (slot.visible ? "" : " is-hidden");
            var pick = document.createElement("button");
            pick.type = "button";
            pick.className = "mc-boxes__pick";
            pick.setAttribute("data-value", "pick:" + slot.id);
            var name = document.createElement("span");
            name.className = "mc-boxes__name";
            name.textContent = boxLabel(slot);
            pick.appendChild(name);
            var meta = document.createElement("span");
            meta.className = "mc-boxes__meta";
            meta.textContent = (slot.name ? slot.template + " · " : "") + slot.w + "×" + slot.h +
                (slot.visible ? "" : " · hidden") + (Tools.outside(slot, state.model) ? " · outside the scene" : "");
            pick.appendChild(meta);
            pick.setAttribute("aria-label", "Select " + boxLabel(slot) + ", " + meta.textContent);
            pick.addEventListener("click", function () { paletteSelectBox(slot.id); });
            row.appendChild(pick);
            toggle(row, slot, slot.visible, "eye", "eye_off", slot.visible ? "Hide" : "Show", function () { slot.visible = !slot.visible; });
            toggle(row, slot, slot.locked_position, "lock", "unlock", slot.locked_position ? "Unlock position" : "Lock position",
                function () { slot.locked_position = !slot.locked_position; });
            toggle(row, slot, false, "layer_up", "layer_up", "Bring forward", function () { moveInStack(slot, 1); }).disabled = at === 0;
            toggle(row, slot, false, "layer_down", "layer_down", "Send backward", function () { moveInStack(slot, -1); })
                .disabled = at === order.length - 1;
            list.appendChild(row);
        });
        host.appendChild(list);
        helpLine(host, "The first box is in front. Right-click a box on the canvas for more.");
    }

    /* A resolution picked from the list. With boxes in the scene, ask whether they go along. */
    function pickResolution(width, height) {
        function apply(scale) {
            commit(function () {
                if (scale) {
                    Tools.resizeScene(state.model, width, height);
                    state.model.slots.forEach(clampSlot);
                } else {
                    state.model.width = width;
                    state.model.height = height;
                }
            });
            renderInspector();
        }
        if (!state.model.slots.length) { apply(false); return; }
        var scene = state.model;
        UI.confirm({
            icon: "frame",
            title: "Scale the boxes too?",
            message: "The scene goes from " + scene.width + "×" + scene.height + " to " + width + "×" + height +
                ". Scale its boxes along, or keep them at their place and size?",
            ok: "Scale the boxes",
            cancel: "Keep them as they are",
            dismiss: null
        }).then(function (answer) {
            if (state.model !== scene) { return; }
            // Closed without an answer: nothing changes, and the list shows the old resolution again.
            if (answer === null) { renderInspector(); } else { apply(answer); }
        });
    }

    /* ---------------------------------------------------------------- shared spaces */

    function roleOf(slot) {
        if (!slot.link) { return "fixed"; }
        return slot.link.role === "locked" ? "fit" : "fill";
    }

    /** Shared spaces in the order they first appear: {id, axis, color, members (in stack order)}. */
    function spaces() {
        var out = [];
        var byId = {};
        (state.model ? state.model.slots : []).forEach(function (slot) {
            if (!slot.link) { return; }
            var space = byId[slot.link.id];
            if (!space) {
                space = { id: slot.link.id, axis: slot.link.axis, members: [] };
                space.color = SPACE_COLORS[out.length % SPACE_COLORS.length];
                byId[slot.link.id] = space;
                out.push(space);
            }
            space.members.push(slot);
        });
        out.forEach(function (space) {
            space.members.sort(function (a, b) {
                return space.axis === "vertical" ? a.y - b.y : a.x - b.x;
            });
        });
        return out;
    }

    /* How long the shared space ``slot`` is in, along its direction (what "% of space" is a percentage of); 0 if unknown. */
    function spaceLength(slot) {
        var space = slot && slot.link ? spaceById(slot.link.id) : null;
        var extent = space && Layout && Layout.groupExtent ? Layout.groupExtent(space.members, space.axis) : null;
        return extent ? extent[1] : 0;
    }

    function spaceById(id) {
        var list = spaces();
        for (var i = 0; i < list.length; i++) {
            if (list[i].id === id) { return list[i]; }
        }
        return null;
    }

    function directionText(axis) {
        return axis === "horizontal" ? "left to right" : "top to bottom";
    }

    function limitText(px, pct) {
        if (pct) { return pct + "% of the space"; }
        return px + "px";
    }

    function namesOf(slots) {
        var names = slots.map(function (slot) { return "“" + boxLabel(slot) + "”"; });
        if (names.length <= 1) { return names.join(""); }
        return names.slice(0, -1).join(", ") + " and " + names[names.length - 1];
    }

    /** One plain sentence saying what will happen to this box. */
    function sizingSummary(slot) {
        var role = roleOf(slot);
        var name = "“" + boxLabel(slot) + "”";
        if (role === "fixed") {
            return name + " stays exactly where and how big you drew it.";
        }
        var space = spaceById(slot.link.id);
        var others = space ? space.members.filter(function (item) { return item !== slot; }) : [];
        var link = slot.link;
        var minText = (link.min_px || link.min_pct) ? limitText(link.min_px, link.min_pct) : "";
        var maxText = (link.max_px != null || link.max_pct != null)
            ? limitText(link.max_px != null ? link.max_px : 0, link.max_pct) : "";
        if (role === "fit") {
            var parts = [name + " grows and shrinks with what it is showing, up to the size you drew it" +
                (maxText ? " (and never past " + maxText + ")" : "") + "."];
            if (link.when_empty === "keep") {
                parts.push("When it shows nothing it keeps its drawn size.");
            } else {
                parts.push("When it shows nothing it closes" + (minText ? " down to " + minText : "") + ".");
            }
            var fillers = others.filter(function (item) { return roleOf(item) === "fill"; });
            if (fillers.length) {
                parts.push(namesOf(fillers) + (fillers.length > 1 ? " get" : " gets") + " the space it isn't using.");
            } else {
                parts.push("Add a “Fills leftover space” box to this shared space to use the room it frees up.");
            }
            return parts.join(" ");
        }
        if (!others.length) {
            return name + " is the only box in this shared space, so it keeps the size you drew. " +
                "Add a “Fits its content” box to the space to give it room to take.";
        }
        var fits = others.filter(function (item) { return roleOf(item) === "fit"; });
        var sentence = fits.length
            ? name + " takes the space " + namesOf(fits) + (fits.length > 1 ? " aren't" : " isn't") + " using"
            : name + " shares the space with " + namesOf(others);
        if (minText) { sentence += ", never smaller than " + minText; }
        if (maxText) { sentence += ", never bigger than " + maxText; }
        return sentence + ". When space is tight its picture is cropped (the template sees a smaller window and re-flows).";
    }

    function freshSpaceId() {
        var n = 1;
        var ids = linkIds();
        while (ids.indexOf("Space " + n) !== -1) { n += 1; }
        return "Space " + n;
    }

    /**
     * The box this one most likely stacks with: the nearest box above/below it in the
     * same column, or left/right of it in the same row. Boxes lying on each other (a
     * full-screen background) aren't next to each other, and don't stand in between either.
     */
    function stackNeighbour(slot) {
        var best = null;
        var slots = state.model.slots || [];
        // Boxes further apart than this are not "next to" each other.
        var maxGap = {
            vertical: Math.max(100, Math.round((state.model.height || 1080) / 4)),
            horizontal: Math.max(100, Math.round((state.model.width || 1920) / 4))
        };
        function overlap(a0, a1, b0, b1) { return Math.min(a1, b1) - Math.max(a0, b0); }
        /* True when another box sits in the gap between ``a`` and ``b`` (so they can't stack). */
        function blocked(a, b, axis) {
            var vertical = axis === "vertical";
            var c0 = Math.max(vertical ? a.x : a.y, vertical ? b.x : b.y);
            var c1 = Math.min(vertical ? a.x + a.w : a.y + a.h, vertical ? b.x + b.w : b.y + b.h);
            var first = (vertical ? a.y : a.x) <= (vertical ? b.y : b.x) ? a : b;
            var second = first === a ? b : a;
            var g0 = vertical ? first.y + first.h : first.x + first.w;
            var g1 = vertical ? second.y : second.x;
            if (g1 <= g0) { return false; }
            return slots.some(function (t) {
                if (t === a || t === b || Tools.onTopOfEachOther(t, a) || Tools.onTopOfEachOther(t, b)) { return false; }
                var along = vertical ? overlap(t.y, t.y + t.h, g0, g1) : overlap(t.x, t.x + t.w, g0, g1);
                var across = vertical ? overlap(t.x, t.x + t.w, c0, c1) : overlap(t.y, t.y + t.h, c0, c1);
                return along > 0 && across > 0;
            });
        }
        slots.forEach(function (other) {
            if (other === slot || Tools.onTopOfEachOther(other, slot)) { return; }
            var colOverlap = overlap(slot.x, slot.x + slot.w, other.x, other.x + other.w);
            var rowOverlap = overlap(slot.y, slot.y + slot.h, other.y, other.y + other.h);
            var candidates = [];
            // Only boxes that really line up: at least half of the narrower one overlaps.
            if (colOverlap > 0 && colOverlap >= Math.min(slot.w, other.w) / 2) {
                candidates.push({ axis: "vertical", gap: Math.max(other.y - (slot.y + slot.h), slot.y - (other.y + other.h), 0) });
            }
            if (rowOverlap > 0 && rowOverlap >= Math.min(slot.h, other.h) / 2) {
                candidates.push({ axis: "horizontal", gap: Math.max(other.x - (slot.x + slot.w), slot.x - (other.x + other.w), 0) });
            }
            candidates = candidates.filter(function (item) {
                if (other.link && other.link.axis !== item.axis) { return false; }
                return item.gap <= maxGap[item.axis] && !blocked(slot, other, item.axis);
            });
            candidates.forEach(function (item) {
                // Prefer a box already in a space, then the closest.
                var score = item.gap - (other.link ? 0.5 : 0);
                if (!best || score < best.score) {
                    best = { other: other, axis: other.link ? other.link.axis : item.axis, score: score };
                }
            });
        });
        return best;
    }

    function newLink(id, axis, role, from) {
        return {
            id: id,
            axis: axis,
            role: role,
            when_empty: from && from.when_empty ? from.when_empty : "collapse",
            min_px: from ? from.min_px || 0 : 0,
            min_pct: from ? from.min_pct || 0 : 0,
            max_px: from && from.max_px != null ? from.max_px : null,
            max_pct: from && from.max_pct != null ? from.max_pct : null
        };
    }

    /** Switch a box between Fixed / Fits its content / Fills leftover space. */
    function setRole(slot, role) {
        var note = "";
        commit(function () {
            if (role === "fixed") {
                slot.link = null;
                delete state.simulate[slot.id];
                return;
            }
            var linkRole = role === "fit" ? "locked" : "flexible";
            if (slot.link) {
                slot.link.role = linkRole;
                if (linkRole !== "locked") { delete state.simulate[slot.id]; }
                return;
            }
            var near = stackNeighbour(slot);
            if (near && near.other.link) {
                slot.link = newLink(near.other.link.id, near.other.link.axis, linkRole);
            } else if (near) {
                // Pair it with the box next to it: one fits its content, the other fills the rest.
                var id = freshSpaceId();
                slot.link = newLink(id, near.axis, linkRole);
                near.other.link = newLink(id, near.axis, linkRole === "locked" ? "flexible" : "locked");
                note = "“" + boxLabel(near.other) + "” joined this shared space as “" +
                    (linkRole === "locked" ? "Fills leftover space" : "Fits its content") + "”.";
            } else {
                slot.link = newLink(freshSpaceId(), "vertical", linkRole);
            }
        });
        state.sizingNote = note;
        renderInspector();
    }

    function segmented(options, current, onPick) {
        var wrap = document.createElement("div");
        wrap.className = "mc-seg";
        wrap.setAttribute("role", "radiogroup");
        options.forEach(function (opt) {
            var button = document.createElement("button");
            button.type = "button";
            button.className = "mc-seg__opt" + (opt.value === current ? " is-on" : "");
            button.setAttribute("role", "radio");
            button.setAttribute("aria-checked", opt.value === current ? "true" : "false");
            button.dataset.value = opt.value;
            if (opt.icon) { button.innerHTML = UI.icon(opt.icon); }
            var label = document.createElement("span");
            label.textContent = opt.label;
            button.appendChild(label);
            if (opt.tip) { button.title = opt.tip; }
            if (opt.disabled) {
                button.disabled = true;
                button.classList.add("is-disabled");
            }
            button.addEventListener("click", function () {
                if (!opt.disabled && opt.value !== current) { onPick(opt.value); }
            });
            wrap.appendChild(button);
        });
        return wrap;
    }

    /** Number + px/% toggle for a minimum or maximum. ``which`` is "min" or "max". */
    function limitField(host, slot, which, label, hint) {
        var link = slot.link;
        var pctKey = which + "_pct";
        var pxKey = which + "_px";
        var unitKey = slot.id + ":" + which;
        // With no limit set yet the model can't say px or %, so the unit picked last is kept
        // (editor only) until a number is typed; otherwise "% of space" snapped back to px.
        var hasValue = which === "min" ? !!(link.min_px || link.min_pct) : (link.max_px != null || link.max_pct != null);
        var usePct = hasValue
            ? (which === "min" ? !!link.min_pct : link.max_pct != null)
            : state.limitUnits[unitKey] === "pct";
        var row = fieldRow(host, label);
        row.classList.add("mc-limit");
        if (hint) { row.title = hint; }
        var input = document.createElement("input");
        input.type = "number";
        input.min = "0";
        input.max = usePct ? "100" : "7680";
        input.placeholder = which === "max" ? "none" : "0";
        var value = usePct ? link[pctKey] : link[pxKey];
        if (which === "min") {
            input.value = String(value || 0);
        } else {
            input.value = value == null ? "" : String(value);
        }
        var unit = document.createElement("select");
        unit.className = "mc-unit";
        unit.setAttribute("aria-label", label + ", unit");
        [["px", "px"], ["pct", "% of space"]].forEach(function (item) {
            var opt = document.createElement("option");
            opt.value = item[0];
            opt.textContent = item[1];
            opt.selected = (item[0] === "pct") === usePct;
            unit.appendChild(opt);
        });
        function apply(ev) {
            var raw = input.value === "" ? null : Math.round(Number(input.value) || 0);
            var pct = unit.value === "pct";
            var stored = usePct ? link[pctKey] : link[pxKey];
            if (ev && ev.target === unit && raw && raw === stored) {
                // Only the unit changed: keep the same limit, said the other way (120px of a
                // 400px space is 30%), instead of reading 120 as 120% and capping it at 100.
                var span = spaceLength(slot);
                if (!(span > 0)) {
                    unit.value = usePct ? "pct" : "px";
                    notify({
                        type: "warning", title: "Couldn't switch the unit",
                        message: "The shared space has no size yet, so " + raw + (usePct ? "%" : "px") +
                            " can't be turned into " + (pct ? "a percentage" : "pixels") + ". The limit stays as it was.",
                        hint: "Give the boxes in this shared space a size first, then switch the unit.",
                        dedupe: "container_limit_unit"
                    });
                    return;
                }
                var back = state.limitSwitched[unitKey];
                var was = raw;
                raw = back && back.unit === unit.value && back.from === raw && back.span === span
                    ? back.value
                    : (pct ? Math.round(raw * 100 / span) : Math.round(span * raw / 100));
                state.limitSwitched[unitKey] = { unit: usePct ? "pct" : "px", value: was, from: raw, span: span };
            }
            state.limitUnits[unitKey] = unit.value;
            commit(function () {
                if (which === "min") {
                    link.min_px = pct ? 0 : clamp(raw || 0, 0, 7680);
                    link.min_pct = pct ? clamp(raw || 0, 0, 100) : 0;
                } else {
                    link.max_px = pct || raw == null ? null : clamp(raw, 0, 7680);
                    link.max_pct = !pct || raw == null ? null : clamp(raw, 0, 100);
                }
            });
            renderInspector();
        }
        input.addEventListener("change", apply);
        unit.addEventListener("change", apply);
        row.appendChild(input);
        row.appendChild(unit);
        return row;
    }

    /*
     * Little drawings for the sizing cards (48×32): the box (accent outline) and what is in it.
     * fixed: the box keeps its size around small content; fit: the box hugs the content;
     * fill: a fitting box on top, the filling box takes the rest.
     */
    var SIZING_PICTURES = {
        fixed: '<rect class="mc-pic__box" x="6" y="4" width="36" height="24" rx="3"/>' +
            '<rect class="mc-pic__content" x="10" y="8" width="14" height="6" rx="1.5"/>' +
            '<path class="mc-pic__pin" d="M38 9v-3M36 9h4"/>',
        fit: '<rect class="mc-pic__ghost" x="6" y="4" width="36" height="24" rx="3"/>' +
            '<rect class="mc-pic__box" x="8" y="6" width="20" height="10" rx="2"/>' +
            '<rect class="mc-pic__content" x="10" y="8" width="16" height="6" rx="1.5"/>',
        fill: '<rect class="mc-pic__other" x="6" y="4" width="36" height="9" rx="2"/>' +
            '<rect class="mc-pic__box mc-pic__box--fill" x="6" y="15" width="36" height="13" rx="2"/>' +
            '<path class="mc-pic__arrow" d="M24 17.5v8M21.5 20l2.5-2.5 2.5 2.5M21.5 23l2.5 2.5 2.5-2.5"/>'
    };

    /*
     * Fixed size / Fits its content / Fills leftover space as three picture cards. They set the
     * same model values the old segmented control did: no link (fixed), link.role "locked"
     * (fit) or link.role "flexible" (fill), through setRole.
     */
    function sizingCards(slot) {
        var role = roleOf(slot);
        var scaled = slot.fit === "scale";
        var options = [
            { value: "fixed", label: "Fixed size", tip: "Stays exactly where and how big you drew it, whatever the template shows." },
            {
                value: "fit", label: "Fits its content",
                tip: scaled
                    ? "Not available while Fit is “Scale from design size”: a scaled template can't be measured."
                    : "Grows and shrinks with what the template is showing right now, up to the size you drew. Good for FF7, alerts or a goal bar.",
                disabled: scaled && role !== "fit"
            },
            { value: "fill", label: "Fills leftover space", tip: "Gets whatever room the “Fits its content” boxes don't use. Good for chat." }
        ];
        var wrap = document.createElement("div");
        wrap.className = "mc-size-cards";
        wrap.setAttribute("role", "radiogroup");
        wrap.setAttribute("aria-label", "Sizing");
        var buttons = [];
        options.forEach(function (opt) {
            var on = opt.value === role;
            var card = document.createElement("button");
            card.type = "button";
            card.className = "mc-size-card" + (on ? " is-on" : "");
            card.setAttribute("role", "radio");
            card.setAttribute("aria-checked", on ? "true" : "false");
            card.dataset.value = opt.value;
            // One tab stop for the group; arrow keys move between the cards.
            card.tabIndex = on ? 0 : -1;
            card.innerHTML = '<svg class="mc-pic" viewBox="0 0 48 32" aria-hidden="true">' + SIZING_PICTURES[opt.value] + "</svg>";
            var label = document.createElement("span");
            label.className = "mc-size-card__name";
            label.textContent = opt.label;
            card.appendChild(label);
            bindTip(card, opt.tip);
            if (opt.disabled) {
                card.disabled = true;
                card.classList.add("is-disabled");
            }
            card.addEventListener("click", function () {
                if (!opt.disabled && opt.value !== roleOf(slot)) { setRole(slot, opt.value); }
            });
            card.addEventListener("keydown", function (ev) {
                var step = ev.key === "ArrowRight" || ev.key === "ArrowDown" ? 1
                    : (ev.key === "ArrowLeft" || ev.key === "ArrowUp" ? -1 : 0);
                if (!step) { return; }
                ev.preventDefault();
                ev.stopPropagation();
                var enabled = buttons.filter(function (b) { return !b.disabled; });
                var next = enabled[(enabled.indexOf(card) + step + enabled.length) % enabled.length];
                if (next && next !== card) {
                    // Like any radio group, the arrow picks the next option.
                    var value = next.dataset.value;
                    setRole(slot, value);
                    var again = document.querySelector('#mc-inspector-host .mc-size-card[data-value="' + value + '"]');
                    if (again) { again.focus(); }
                }
            });
            buttons.push(card);
            wrap.appendChild(card);
        });
        if (!buttons.some(function (b) { return b.tabIndex === 0; })) { buttons[0].tabIndex = 0; }
        return wrap;
    }

    function renderSizingSection(host, slot) {
        var role = roleOf(slot);
        host.appendChild(sizingCards(slot));

        var summary = document.createElement("p");
        summary.className = "mc-summary";
        summary.textContent = sizingSummary(slot);
        host.appendChild(summary);
        if (state.sizingNote) {
            var note = document.createElement("p");
            note.className = "mc-summary mc-summary--note";
            note.textContent = state.sizingNote;
            host.appendChild(note);
            state.sizingNote = "";
        }
        if (role === "fixed") { return; }

        var current = spaceById(slot.link.id);
        var spaceRow = fieldRow(host, "Shares space with");
        spaceRow.classList.add("mc-space-row");
        var pick = document.createElement("select");
        pick.className = "mc-space-pick";
        spaces().forEach(function (space) {
            var opt = document.createElement("option");
            opt.value = space.id;
            var others = space.members.filter(function (item) { return item !== slot; })
                .map(boxLabel);
            opt.textContent = "● " + space.id + (others.length ? " – " + others.join(", ") : " (just this box)");
            opt.style.color = space.color;
            opt.selected = space.id === slot.link.id;
            pick.appendChild(opt);
        });
        var fresh = document.createElement("option");
        fresh.value = "__new__";
        fresh.textContent = "+ New shared space";
        pick.appendChild(fresh);
        pick.addEventListener("change", function () {
            commit(function () {
                if (pick.value === "__new__") {
                    slot.link.id = freshSpaceId();
                } else {
                    var target = spaceById(pick.value);
                    slot.link.id = pick.value;
                    if (target) { slot.link.axis = target.axis; }
                }
            });
            renderInspector();
        });
        spaceRow.appendChild(pick);
        if (current) {
            var swatch = document.createElement("span");
            swatch.className = "mc-space-dot";
            swatch.style.background = current.color;
            spaceRow.insertBefore(swatch, pick);
        }

        var dirRow = fieldRow(host, "Boxes stack");
        var dir = document.createElement("select");
        [["vertical", "Top to bottom"], ["horizontal", "Left to right"]].forEach(function (item) {
            var opt = document.createElement("option");
            opt.value = item[0];
            opt.textContent = item[1];
            opt.selected = slot.link.axis === item[0];
            dir.appendChild(opt);
        });
        dir.addEventListener("change", function () {
            commit(function () {
                var id = slot.link.id;
                state.model.slots.forEach(function (item) {
                    if (item.link && item.link.id === id) { item.link.axis = dir.value; }
                });
            });
            renderInspector();
        });
        dirRow.appendChild(dir);

        var limits = document.createElement("div");
        limits.className = "mc-limits";
        host.appendChild(limits);
        limitField(limits, slot, "min", "Never smaller than",
            "The smallest this box can get. % is a share of the whole shared space.");
        limitField(limits, slot, "max", "Never bigger than",
            role === "fit"
                ? "Optional. It never grows past the size you drew it anyway."
                : "Optional. Leave empty to let it take all the leftover space.");

        if (role === "fit") {
            var emptyRow = fieldRow(host, "When nothing shows");
            var whenEmpty = document.createElement("select");
            [["collapse", "Close up (down to its minimum)"], ["keep", "Keep its drawn size"]].forEach(function (item) {
                var opt = document.createElement("option");
                opt.value = item[0];
                opt.textContent = item[1];
                opt.selected = (slot.link.when_empty || "collapse") === item[0];
                whenEmpty.appendChild(opt);
            });
            whenEmpty.addEventListener("change", function () {
                commit(function () { slot.link.when_empty = whenEmpty.value; });
                renderInspector();
            });
            emptyRow.appendChild(whenEmpty);

            var simRow = fieldRow(host, "Pretend content is");
            simRow.title = "Pretend this template is showing nothing, some or all of its content to see how the other boxes react. Only in the editor; nothing is saved.";
            simRow.appendChild(segmented([
                { value: "live", label: "Live" },
                { value: "empty", label: "Empty" },
                { value: "half", label: "Half" },
                { value: "full", label: "Full" }
            ], state.simulate[slot.id] || "live", function (value) {
                setSimulate(slot.id, value);
            }));
        }

        if (current && current.members.length > 1) {
            var order = document.createElement("div");
            order.className = "mc-inline";
            host.appendChild(order);
            order.appendChild(actionButton("Move up in stack", function () { nudgeOrder(-1); }));
            order.appendChild(actionButton("Move down in stack", function () { nudgeOrder(1); }));
        }
    }

    /* ---------------------------------------------------------------- simulate */

    function setSimulate(id, mode) {
        if (!mode || mode === "live") {
            delete state.simulate[id];
        } else {
            state.simulate[id] = mode;
        }
        renderAll();
    }

    /** Toolbar: pretend every "fits its content" box is empty / full, or go back to live. */
    function setSimulateAll(mode) {
        state.simulate = {};
        if (mode && mode !== "live" && state.model) {
            state.model.slots.forEach(function (slot) {
                if (roleOf(slot) === "fit") { state.simulate[slot.id] = mode; }
            });
        }
        renderAll();
    }

    function clearSimulate() {
        state.simulate = {};
    }

    function renderSimulateControls() {
        var select = $("mc-simulate");
        var chip = $("mc-simulating");
        var fits = state.model ? state.model.slots.filter(function (slot) { return roleOf(slot) === "fit"; }) : [];
        if (select) {
            select.disabled = !fits.length;
            var modes = fits.map(function (slot) { return state.simulate[slot.id] || "live"; });
            var same = modes.length && modes.every(function (m) { return m === modes[0]; });
            select.value = !isSimulating() ? "live" : (same ? modes[0] : "mixed");
        }
        var seg = $("mc-simulate-seg");
        if (seg) {
            var current = select ? select.value : "live";
            seg.classList.toggle("is-disabled", !fits.length);
            seg.classList.toggle("is-mixed", current === "mixed");
            var options = seg.querySelectorAll("[data-sim]");
            Array.prototype.forEach.call(options, function (button) {
                var on = button.getAttribute("data-sim") === current;
                button.disabled = !fits.length;
                button.classList.toggle("is-on", on);
                button.setAttribute("aria-checked", on ? "true" : "false");
                // One tab stop for the group (the picked option, or the first when mixed).
                button.tabIndex = on ? 0 : -1;
            });
            if (options.length && current === "mixed") { options[0].tabIndex = 0; }
            var wrap = seg.closest ? seg.closest(".mc-simulate") : null;
            if (wrap) {
                var tip = !fits.length
                    ? "Only for boxes set to “Fits its content”. Select a box and pick it under Sizing to try this."
                    : (current === "mixed"
                        ? "Boxes are set to different pretend sizes (see the bar above the canvas). Pick one to set them all."
                        : "Pretend every “Fits its content” box is empty, half full or full to see how the other boxes react. Only in the editor; nothing is saved.");
                if (wrap.getAttribute("data-ss-tip") !== null) { wrap.setAttribute("data-ss-tip", tip); } else { bindTip(wrap, tip); }
            }
        }
        if (chip) {
            chip.hidden = !isSimulating();
            var label = chip.querySelector(".mc-simulating__text");
            if (label) {
                var names = Object.keys(state.simulate).map(function (id) {
                    var slot = slotById(id);
                    return slot ? boxLabel(slot) + ": " + SIMULATE_LABELS[state.simulate[id]] : "";
                }).filter(function (s) { return !!s; });
                label.textContent = "Previewing pretend sizes (" + names.join(", ") + ") – not saved";
            }
        }
    }

    /* ---------------------------------------------------------------- canvas indicators */

    function indicator(canvas, className, rect, text) {
        var el = document.createElement("div");
        el.className = className;
        el.style.left = rect.x + "px";
        el.style.top = rect.y + "px";
        el.style.width = Math.max(0, rect.w) + "px";
        el.style.height = Math.max(0, rect.h) + "px";
        if (text) { el.setAttribute("data-label", text); }
        canvas.appendChild(el);
        return el;
    }

    /**
     * Editor-only drawings: each shared space's area, a badge on every box, the drawn
     * size and minimum of boxes in a space, and arrows where boxes give and take space.
     */
    function addSpaceIndicators(canvas, layout) {
        if (state.dragging) { return; }
        var solved = {};
        layout.slots.forEach(function (slot) { solved[slot.id] = slot; });
        spaces().forEach(function (space) {
            var extent = Layout.groupExtent ? Layout.groupExtent(space.members, space.axis) : null;
            if (!extent) { return; }
            var crossStart = Infinity;
            var crossEnd = -Infinity;
            space.members.forEach(function (slot) {
                var a = space.axis === "vertical" ? slot.x : slot.y;
                var b = a + (space.axis === "vertical" ? slot.w : slot.h);
                crossStart = Math.min(crossStart, a);
                crossEnd = Math.max(crossEnd, b);
            });
            var area = space.axis === "vertical"
                ? { x: crossStart, y: extent[0], w: crossEnd - crossStart, h: extent[1] }
                : { x: extent[0], y: crossStart, w: extent[1], h: crossEnd - crossStart };
            var outline = indicator(canvas, "mc-space", area, space.id + " · " + directionText(space.axis));
            outline.style.setProperty("--mc-space-color", space.color);
            var spaceLabel = document.createElement("span");
            spaceLabel.className = "mc-space__label";
            spaceLabel.textContent = outline.getAttribute("data-label");
            outline.appendChild(spaceLabel);

            space.members.forEach(function (model, index) {
                var slot = solved[model.id];
                if (!slot) { return; }
                var vertical = space.axis === "vertical";
                var size = vertical ? slot.h : slot.w;
                var drawn = vertical ? model.h : model.w;
                var link = model.link;
                if (roleOf(model) === "fit" && size < drawn) {
                    // It grows into the boxes that give way: toward the end of the stack when a
                    // "fills leftover" box comes after it, toward the start when they all come before.
                    var fillsAfter = space.members.slice(index + 1).some(function (m) { return roleOf(m) === "fill"; });
                    var fillsBefore = space.members.slice(0, index).some(function (m) { return roleOf(m) === "fill"; });
                    var pos = vertical ? slot.y : slot.x;
                    var from = fillsBefore && !fillsAfter ? pos + size - drawn : pos;
                    from = clamp(from, extent[0], Math.max(extent[0], extent[0] + extent[1] - drawn));
                    var total = vertical ? state.model.height : state.model.width;
                    var a0 = clamp(from, 0, total);
                    var a1 = clamp(from + drawn, 0, total);
                    indicator(canvas, "mc-designated", {
                        x: vertical ? slot.x : a0,
                        y: vertical ? a0 : slot.y,
                        w: vertical ? slot.w : a1 - a0,
                        h: vertical ? a1 - a0 : slot.h
                    }, "can grow to " + drawn + "px (drawn size)");
                }
                if (roleOf(model) === "fill") {
                    var min = Math.max(link.min_px || 0, Math.round(extent[1] * (link.min_pct || 0) / 100));
                    if (min > 0 && min < size) {
                        indicator(canvas, "mc-min-line" + (vertical ? "" : " mc-min-line--h"), vertical
                            ? { x: slot.x, y: slot.y + min, w: slot.w, h: 0 }
                            : { x: slot.x + min, y: slot.y, w: 0, h: slot.h }, "min " + min + "px");
                    }
                    if (size < drawn) {
                        var crop = indicator(canvas, "mc-crop" + (vertical ? "" : " mc-crop--h"), vertical
                            ? { x: slot.x, y: slot.y + size - 6, w: slot.w, h: 6 }
                            : { x: slot.x + size - 6, y: slot.y, w: 6, h: slot.h }, "");
                        bindTip(crop, "Cropped: " + size + "px of the " + drawn + "px it was drawn at");
                    }
                }
                var next = space.members[index + 1];
                var nextSlot = next ? solved[next.id] : null;
                if (nextSlot) {
                    var giver = roleOf(model) === "fit" ? model : (roleOf(next) === "fit" ? next : null);
                    var taker = giver === model ? next : model;
                    var edge = vertical
                        ? { x: slot.x + slot.w / 2 - 11, y: (slot.y + slot.h + nextSlot.y) / 2 - 11, w: 22, h: 22 }
                        : { x: (slot.x + slot.w + nextSlot.x) / 2 - 11, y: slot.y + slot.h / 2 - 11, w: 22, h: 22 };
                    var arrow = indicator(canvas, "mc-flow" + (vertical ? "" : " mc-flow--h"), edge, "");
                    arrow.style.setProperty("--mc-space-color", space.color);
                    arrow.textContent = vertical ? "↕" : "↔";
                    // The marker lets clicks through to the gap bar under it; the bar carries the tip.
                    arrow.setAttribute("aria-label", giver
                        ? "“" + boxLabel(taker) + "” gets the room “" + boxLabel(giver) + "” isn't using."
                        : "These boxes share the leftover space.");
                }
            });
        });
    }

    /*
     * Put a box one place higher (dir 1) or lower (-1) in the stack: by Z-order, and boxes with
     * the same number in the order they are on the page. Numbers change only where the new order
     * needs it.
     */
    function moveInStack(slot, dir) {
        var slots = state.model.slots;
        function at(s) { return slots.indexOf(s); }
        function zOf(s) { return Number(s.z) || 0; }
        var order = slots.slice().sort(function (a, b) { return (zOf(a) - zOf(b)) || (at(a) - at(b)); });
        var from = order.indexOf(slot);
        if (from < 0 || !order[from + dir]) { return; }
        var numbers = order.map(zOf);
        order.splice(from + dir, 0, order.splice(from, 1)[0]);
        order.forEach(function (s, i) {
            var under = order[i - 1];
            s.z = under ? Math.max(numbers[i], under.z + (at(s) < at(under) ? 1 : 0)) : numbers[i];
        });
        if (order[order.length - 1].z > LIMITS.z[1]) { order.forEach(function (s, i) { s.z = i + 1; }); }
    }

    function actionButton(label, fn) {
        var button = document.createElement("button");
        button.type = "button";
        button.className = "ss-btn";
        button.textContent = label;
        button.addEventListener("click", function () {
            commit(fn);
            renderInspector();
        });
        return button;
    }

    function linkIds(axis) {
        var ids = [];
        (state.model.slots || []).forEach(function (slot) {
            if (!slot.link) { return; }
            if (axis && slot.link.axis !== axis) { return; }
            if (ids.indexOf(slot.link.id) === -1) { ids.push(slot.link.id); }
        });
        return ids;
    }

    function allTemplateNames() {
        return state.templates.spore.concat(state.templates.builtin, state.templates.legacy);
    }

    /*
     * Where a new w×h box goes: the first spot (top to bottom, left to right, on the grid)
     * that overlaps no other box; a short cascade from the top-left corner when the scene is full.
     */
    function freeSpot(w, h) {
        var width = state.model.width;
        var height = state.model.height;
        var grid = state.model.snap || 0;
        var step = grid ? grid * Math.max(1, Math.ceil(20 / grid)) : 20;
        var gap = step;
        var boxes = (state.model.slots || []).map(function (s) {
            return { x: s.x, y: s.y, w: Math.max(1, s.w), h: Math.max(1, s.h) };
        });
        function hit(x, y) {
            for (var i = 0; i < boxes.length; i++) {
                var b = boxes[i];
                if (x < b.x + b.w + gap && x + w + gap > b.x && y < b.y + b.h + gap && y + h + gap > b.y) { return b; }
            }
            return null;
        }
        for (var y = step; y + h <= height; y += step) {
            var x = step;
            while (x + w <= width) {
                var b = hit(x, y);
                if (!b) { return { x: x, y: y }; }
                // Skip past the box in the way, staying on the grid.
                x = Math.max(x + step, Math.ceil((b.x + b.w + gap) / step) * step);
            }
        }
        var n = boxes.length;
        return {
            x: placeInside(40 + n * 24, w, width),
            y: placeInside(40 + n * 24, h, height)
        };
    }

    /* Click (or Enter) on a library card: add the template as a new box in a free spot. */
    function addTemplateBox(name) {
        if (!state.model) {
            needContainerNotice();
            return null;
        }
        var slot = null;
        commit(function () {
            slot = blankSlot(name, 0, 0);
            var spot = freeSpot(slot.w, slot.h);
            slot.x = placeInside(spot.x, slot.w, state.model.width);
            slot.y = placeInside(spot.y, slot.h, state.model.height);
            state.model.slots.push(slot);
            state.selectedId = slot.id;
        });
        renderAll();
        // A floating library (narrow window) would cover the new box: get it out of the way.
        var root = $("ss-root");
        if (root && root.classList.contains("ss-root--narrow")) {
            var close = document.querySelector("#mc-library [data-panel-close]");
            if (close) { close.click(); }
        }
        return slot;
    }

    /* A small rectangle with the template's proportions, or an icon when the size isn't known. */
    function cardThumb(name) {
        var thumb = document.createElement("span");
        thumb.className = "mc-template__thumb";
        var size = state.sizes[name];
        if (size && size.w > 0 && size.h > 0) {
            var fit = Math.min(40 / size.w, 24 / size.h);
            var shape = document.createElement("span");
            shape.className = "mc-template__shape";
            shape.style.width = Math.max(4, Math.round(size.w * fit)) + "px";
            shape.style.height = Math.max(3, Math.round(size.h * fit)) + "px";
            thumb.appendChild(shape);
        } else {
            thumb.innerHTML = UI.icon(templateKind(name) === "builtin" ? "box" : "file");
        }
        return thumb;
    }

    /* The kind word the template editor uses (Alert / Overlay / Legacy, SporeStudioShell.templateKind); Built-in stays. */
    function kindWord(name) {
        var kind = templateKind(name);
        if (kind !== "spore") { return KIND_LABELS[kind] || ""; }
        var S = window.SporeStudioShell;
        return S && S.templateKind ? S.templateKind({ alert_system: state.alerts[name] || "" }) : KIND_LABELS.spore;
    }

    function cardMeta(name) {
        var size = sizeText(name);
        return kindWord(name) + (size ? " · " + size : "");
    }

    function cardLabel(name) {
        var word = kindWord(name);
        return "Add " + name + " to the scene (" + (word === "Template" ? "template" : word + " template") + ")";
    }

    /* A size arrived: update that card in place (redrawing the list could break a drag). */
    function updateCardSize(name) {
        var list = $("mc-template-list");
        if (!list) { return; }
        Array.prototype.forEach.call(list.querySelectorAll(".mc-template"), function (item) {
            if (item.getAttribute("data-name") !== name) { return; }
            var meta = item.querySelector(".mc-template__meta");
            if (meta) { meta.textContent = cardMeta(name); }
            item.setAttribute("aria-label", cardLabel(name));
            var old = item.querySelector(".mc-template__thumb");
            if (old) { item.replaceChild(cardThumb(name), old); }
        });
    }

    function renderPalette() {
        var list = $("mc-template-list");
        if (!list) { return; }
        var query = ($("mc-template-search").value || "").trim().toLowerCase();
        // Adding with Enter redraws the list; the focus stays on the same card.
        var active = document.activeElement;
        var focusName = active && active.classList && active.classList.contains("mc-template") && list.contains(active)
            ? active.getAttribute("data-name") : null;
        Array.prototype.slice.call(list.querySelectorAll(".mc-template")).forEach(removeWithTip);
        list.textContent = "";
        var used = {};
        (state.model ? state.model.slots : []).forEach(function (slot) { used[slot.template] = true; });
        var shown = 0;
        [
            ["Spore Studio", state.templates.spore, "spore"],
            ["Built-in", state.templates.builtin, "builtin"],
            ["Legacy templates", state.templates.legacy, "legacy"]
        ].forEach(function (group) {
            var names = group[1].filter(function (name) {
                return !query || name.toLowerCase().indexOf(query) !== -1 ||
                    KIND_LABELS[group[2]].toLowerCase().indexOf(query) !== -1 ||
                    kindWord(name).toLowerCase().indexOf(query) !== -1;
            });
            if (!names.length) { return; }
            shown += names.length;
            var block = document.createElement("div");
            block.className = "mc-group";
            var heading = document.createElement("h4");
            heading.textContent = group[0];
            var count = document.createElement("span");
            count.className = "mc-group__count";
            count.textContent = String(names.length);
            heading.appendChild(count);
            block.appendChild(heading);
            names.forEach(function (name) {
                var item = document.createElement("div");
                item.className = "mc-template";
                item.setAttribute("data-name", name);
                item.setAttribute("data-kind", group[2]);
                item.draggable = true;
                item.tabIndex = 0;
                item.setAttribute("role", "button");
                item.setAttribute("aria-label", cardLabel(name));
                bindTip(item, "Click to add it to the scene, or drag it to where you want it");
                item.appendChild(cardThumb(name));
                var text = document.createElement("span");
                text.className = "mc-template__text";
                var itemName = document.createElement("span");
                itemName.className = "mc-template__name";
                itemName.textContent = name;
                text.appendChild(itemName);
                var meta = document.createElement("span");
                meta.className = "mc-template__meta";
                meta.textContent = cardMeta(name);
                text.appendChild(meta);
                item.appendChild(text);
                if (used[name]) { item.appendChild(usedChip()); }
                item.insertAdjacentHTML("beforeend", UI.icon("plus", "mc-template__add"));
                item.addEventListener("dragstart", function (ev) {
                    ev.dataTransfer.setData("text/plain", name);
                    ev.dataTransfer.effectAllowed = "copy";
                });
                item.addEventListener("click", function () { addTemplateBox(name); });
                item.addEventListener("keydown", function (ev) {
                    if (ev.key !== "Enter" && ev.key !== " ") { return; }
                    if (ev.target !== item) { return; }
                    ev.preventDefault();
                    addTemplateBox(name);
                });
                block.appendChild(item);
            });
            list.appendChild(block);
        });
        if (!shown && query) {
            var none = document.createElement("p");
            none.className = "mc-hint mc-no-match";
            none.textContent = "No templates match “" + ($("mc-template-search").value || "").trim() + "”.";
            list.appendChild(none);
        }
        if (focusName !== null) {
            Array.prototype.some.call(list.querySelectorAll(".mc-template"), function (item) {
                if (item.getAttribute("data-name") !== focusName) { return false; }
                item.focus();
                return true;
            });
        }
    }

    function usedChip() {
        var chip = document.createElement("span");
        chip.className = "mc-template__used";
        chip.textContent = "In scene";
        return chip;
    }

    /* Library cards say "In scene" exactly for the templates the scene uses (updated in place). */
    function syncUsedChips() {
        var list = $("mc-template-list");
        if (!list) { return; }
        var used = {};
        (state.model ? state.model.slots : []).forEach(function (slot) { used[slot.template] = true; });
        Array.prototype.forEach.call(list.querySelectorAll(".mc-template"), function (item) {
            var chip = item.querySelector(".mc-template__used");
            var want = !!used[item.getAttribute("data-name")];
            if (want && !chip) {
                item.insertBefore(usedChip(), item.querySelector(".mc-template__add"));
            } else if (!want && chip) {
                chip.remove();
            }
        });
    }

    /*
     * Design sizes of the Spore templates (for the library cards and the size of a new box).
     * One request at a time, once per template while the editor is open.
     */
    var sizesLoading = false;
    /* Size and alert kind of a template as saved. */
    function rememberTemplate(model) {
        var name = model && model.template_name;
        if (!name) { return; }
        var d = model.design || {};
        if (d.width > 0 && d.height > 0) { state.sizes[name] = { w: Math.round(d.width), h: Math.round(d.height) }; }
        if (model.alert_system) { state.alerts[name] = String(model.alert_system); }
    }

    function loadTemplateSizes() {
        var E = window.SporeStudioEditor;
        var open = E && E.model ? E.model() : null;
        // A scene shows the saved template: unsaved changes don't count.
        if (open && !(E.dirty && E.dirty())) { rememberTemplate(open); }
        if (sizesLoading) { return; }
        var todo = allTemplateNames().filter(function (name) { return !(name in state.sizes); });
        if (!todo.length) { return; }
        sizesLoading = true;
        function next() {
            var name = todo.shift();
            if (name === undefined) {
                sizesLoading = false;
                return;
            }
            if (name in state.sizes) {
                next();
                return;
            }
            api("/api/spore-studio/model/" + encodeURIComponent(name)).then(function (model) {
                var d = (model && model.design) || {};
                var w = Math.round(Number(d.width));
                var h = Math.round(Number(d.height));
                state.sizes[name] = w > 0 && h > 0 ? { w: w, h: h } : null;
                if (model && model.alert_system) { state.alerts[name] = String(model.alert_system); }
                if (state.sizes[name] || state.alerts[name]) { updateCardSize(name); }
            }).catch(function () {
                // Unknown size: the card shows no size and a new box gets the default size.
                state.sizes[name] = null;
            }).then(next);
        }
        next();
    }

    function renderAll() {
        renderCanvas();
        renderInspector();
        renderPalette();
        var button = $("mc-btn-placeholders");
        if (button) {
            button.classList.toggle("is-on", state.placeholders);
            button.setAttribute("aria-pressed", state.placeholders ? "true" : "false");
        }
    }

    function fillSelect() {
        var sel = $("mc-container-select");
        var current = state.model ? state.model.route : "";
        sel.textContent = "";
        state.list.forEach(function (item) {
            var opt = document.createElement("option");
            opt.value = item.route;
            opt.textContent = item.name + "  /" + item.route;
            sel.appendChild(opt);
        });
        if (current && state.list.some(function (item) { return item.route === current; })) {
            sel.value = current;
        }
    }

    function refreshLists() {
        return Promise.all([
            api("/api/spore-studio/containers"),
            api("/api/spore-studio/container-templates")
        ]).then(function (results) {
            state.list = results[0].containers || [];
            state.templates = results[1] || { spore: [], legacy: [], builtin: [] };
            state.known = {};
            allTemplateNames().forEach(function (name) { state.known[name] = true; });
            fillSelect();
            renderPalette();
            loadTemplateSizes();
        });
    }

    /* Counts the scenes put on the canvas, so an answer about an earlier one isn't used for this one. */
    var sceneTurn = 0;
    var loadTurn = 0;

    function fetchScene(route) {
        return api("/api/spore-studio/containers/" + encodeURIComponent(route));
    }

    function loadContainer(route) {
        var turn = ++loadTurn;
        return fetchScene(route).then(function (model) {
            // Another scene was asked for meanwhile: that one counts.
            if (turn === loadTurn) { putScene(model); }
        });
    }

    function putScene(model) {
        sceneTurn += 1;
        state.model = model;
        state.savedRoute = model.route;
        state.selectedId = null;
        state.dirty = false;
        state.used = {};
        state.origins = {};
        clearSimulate();
        // Each scene opens fitted to the window.
        state.zoom = null;
        state.savedSnap = JSON.stringify(model);
        endNudge();
        state.history = [];
        state.future = [];
        updateDirty();
        fillSelect();
        renderAll();
        if (unsavedWork) { unsavedWork.offer(); }
    }

    /* No scene is open any more (it was deleted). */
    function dropScene() {
        sceneTurn += 1;
        loadTurn += 1;
        state.model = null;
        state.savedRoute = null;
        state.savedSnap = null;
        state.dirty = false;
        state.selectedId = null;
        state.history = [];
        state.future = [];
        clearSimulate();
        updateDirty();
    }

    function openFirstScene() {
        if (!state.model && state.list.length) { return loadContainer(state.list[0].route); }
        renderAll();
        return Promise.resolve();
    }

    /* Back in Scenes without unsaved changes: show the scene as it is now (another window, or a rename, changed it). */
    function refreshScene() {
        var turn = sceneTurn;
        return fetchScene(state.savedRoute).then(function (model) {
            if (turn !== sceneTurn || state.dirty || JSON.stringify(model) === state.savedSnap) { renderAll(); } else { putScene(model); }
        }, function (err) {
            if (err && err.status === 404 && turn === sceneTurn && !state.dirty) {
                dropScene();
                return openFirstScene();
            }
            renderAll();
        });
    }

    /* A template got another name (its scenes' files follow on the server): the open scene and its undo steps too. */
    function templateRenamed(from, to) {
        if (!from || !to || from === to) { return; }
        function follow(snap) {
            var model = JSON.parse(snap);
            var hit = false;
            model.slots.forEach(function (slot) { if (slot.template === from) { slot.template = to; hit = true; } });
            return hit ? JSON.stringify(model) : snap;
        }
        [state.sizes, state.alerts].forEach(function (known) {
            if (from in known) { known[to] = known[from]; delete known[from]; }
        });
        if (state.copied) { state.copied = JSON.stringify(Object.assign(JSON.parse(state.copied), JSON.parse(state.copied).template === from ? { template: to } : {})); }
        if (state.model) {
            state.model.slots.forEach(function (slot) { if (slot.template === from) { slot.template = to; } });
            if (state.savedSnap) { state.savedSnap = follow(state.savedSnap); }
            state.history = state.history.map(follow);
            state.future = state.future.map(follow);
            markDirty();
        }
        templatesChanged();
    }

    /* The list of templates changed: the library, and boxes whose template is gone. */
    function templatesChanged() {
        if (state.mode !== "containers") { return; }
        refreshLists().then(renderAll, function () { /* the next visit asks again */ });
    }

    /* A scene got a new web address: whoever follows it (guide_engine.js) has to know. */
    function tellRenamed(from, to) {
        if (!from || from === to) { return; }
        state.list.forEach(function (item) { if (item.route === from) { item.route = to; } });
        try { document.dispatchEvent(new CustomEvent("spore-studio:scene-renamed", { detail: { from: String(from), to: to } })); } catch (err) { /* no listener then */ }
    }

    /* One save at a time (a double click); changes made meanwhile are saved right after it. Resolves true when saved. */
    var saving = null;
    var saveAgain = false;
    function saveCurrent() {
        if (!state.model) { return Promise.resolve(false); }
        if (saving) {
            saveAgain = true;
            return saving;
        }
        saving = saveOnce(false).then(function (ok) {
            var again = ok && saveAgain && state.dirty;
            saving = null;
            saveAgain = false;
            return again ? saveCurrent() : ok;
        });
        return saving;
    }

    /* The scene's file isn't what this editor loaded. Resolves true once replaced. */
    function confirmReplace(err) {
        return UI.confirm({
            danger: true,
            icon: "alert",
            title: "Replace the newer version?",
            message: err.userText || String(err.message || ""),
            detail: "Saving now replaces that version with what you see in the editor.",
            ok: "Save anyway",
            cancel: "Keep editing"
        }).then(function (ok) { return ok ? saveOnce(true) : false; });
    }

    function saveOnce(force) {
        if (!state.model) { return Promise.resolve(false); }
        var turn = sceneTurn;
        var from = state.savedRoute;
        var route = state.model.route || from || "";
        var saved = false;
        var sent = JSON.stringify(state.model);
        return api("/api/spore-studio/containers/save", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                container: state.model,
                previous_route: from,
                // What this editor loaded: the server asks back when the file holds something else by now.
                base: state.savedSnap ? JSON.parse(state.savedSnap) : null,
                force: !!force,
                draft_owner: window.SporeUnsavedWork ? window.SporeUnsavedWork.owner : ""
            })
        }).then(function (body) {
            tellRenamed(from, String(body.container.route));
            saved = true;
            notify({ type: "success", title: "Saved scene “/" + body.container.route + "”" });
            if (from && from !== body.container.route) { followInObs(from, body.container.route); }
            // Another scene was opened meanwhile: only the list changes.
            if (turn !== sceneTurn) { return refreshLists(); }
            state.savedRoute = body.container.route;
            state.savedSnap = JSON.stringify(body.container);
            if (JSON.stringify(state.model) === sent) {
                state.model = body.container;
                // Pretend sizes are editor-only and never saved; saving keeps the preview as it was.
                pruneSimulate();
                // Undo and redo survive a save (as in the template editor); stepping back
                // past the save simply shows "Unsaved changes" again.
                markDirty();
            } else {
                // Edits made while saving stay in the editor, still marked unsaved.
                state.model.route = body.container.route;
                markDirty();
            }
            // The inspector held the old slot objects; redraw so later edits reach the model.
            renderAll();
            return refreshLists();
        }).then(function () { return true; }).catch(function (err) {
            if (saved) {
                notifyListFailed(err);
                return true;
            }
            if (err && err.changed) { return confirmReplace(err); }
            notify({
                type: "error",
                title: "Couldn't save scene “/" + route + "”",
                message: failReason(err, "saving") + " Your changes are still in the editor.",
                hint: err && err.userText ? "Fix the problem, then click Save again." : failHint(err),
                details: errorDetails(err)
            });
            return false;
        });
    }

    /* ---------------------------------------------------------------- OBS */

    function addSceneToObs() {
        if (!state.model || !window.SporeObsDialog) { return; }
        commitInspectorField();
        window.SporeObsDialog.open({
            title: state.model.name,
            name: function () { return state.savedRoute || state.model.route; },
            width: state.model.width,
            height: state.model.height,
            dirty: function () { return state.dirty; },
            save: saveCurrent
        });
    }

    /* The scene has a new address, but OBS still opens the old one: offer to change it there. */
    function followInObs(from, to) {
        var url = location.origin + "/" + to;
        function ask(apply) {
            return api("/api/spore-studio/obs-link", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ op: "move", from: from, name: to, apply: apply })
            });
        }
        function byHand() {
            notify({
                type: "info",
                title: "The scene's address is now /" + to,
                message: "If OBS shows this scene, open its browser source there and change the address to " + url + ".",
                dedupe: "container_obs_address"
            });
        }
        return ask(false).then(function (found) {
            if (!found.connected) { byHand(); return; }
            var names = (found.sources || []).map(function (name) { return "“" + name + "”"; });
            if (!names.length) { return; }
            return UI.confirm({
                icon: "link",
                title: "Change the address in OBS too?",
                message: "In OBS, " + names.join(", ") + " still " + (names.length > 1 ? "open" : "opens") + " the old address /" + from +
                    ", which shows nothing now. Change it to /" + to + "?",
                ok: "Change it in OBS",
                cancel: "Not now"
            }).then(function (ok) {
                if (!ok) { return; }
                return ask(true).then(function () {
                    notify({ type: "success", title: "OBS opens /" + to + " now" });
                });
            });
        }).catch(byHand);
    }

    function notifyListFailed(err) {
        notify({
            type: "error",
            title: "Couldn't load your scenes",
            message: failReason(err, "loading the scene list"),
            hint: failHint(err),
            details: errorDetails(err),
            dedupe: "containers_list"
        });
    }

    function openForm(title, fields, onOk, opts) {
        opts = opts || {};
        var frame = UI.modalFrame({ icon: opts.icon || "grid", title: title, sub: opts.sub || "" });
        var overlay = frame.overlay;
        var inputs = {};
        fields.forEach(function (spec) {
            var row = fieldRow(frame.body, spec.label);
            row.classList.add("ss-field");
            var input = document.createElement(spec.kind === "select" ? "select" : "input");
            if (spec.kind !== "select") {
                input.type = spec.kind || "text";
                input.value = spec.value || "";
            } else {
                spec.options.forEach(function (opt) {
                    var option = document.createElement("option");
                    option.value = opt.value;
                    option.textContent = opt.label;
                    if (opt.value === spec.value) { option.selected = true; }
                    input.appendChild(option);
                });
            }
            inputs[spec.id] = input;
            if (spec.onInput) { input.addEventListener("input", function () { spec.onInput(input, inputs); }); }
            row.appendChild(input);
            if (spec.help) {
                var help = document.createElement("div");
                help.className = "ss-help";
                help.textContent = spec.help;
                row.appendChild(help);
            }
        });
        // Problems with the form (taken route, bad name) show here, not as pop-ups.
        var formError = document.createElement("div");
        formError.className = "ss-form-error";
        formError.setAttribute("role", "alert");
        formError.hidden = true;
        frame.body.appendChild(formError);
        function setError(text) {
            formError.textContent = text || "";
            formError.hidden = !text;
        }
        var release;
        // Opened from the ⋯ menu, the menu item is gone by now: give the focus back to ⋯.
        var opener = document.activeElement;
        if (!opener || opener === document.body || opener.isConnected === false) { opener = $("ss-btn-more"); }
        function close() {
            if (release) { release(); }
            overlay.remove();
            var active = document.activeElement;
            if (opener && (!active || active === document.body || active.isConnected === false)) {
                try { opener.focus(); } catch (err) { /* nothing to focus */ }
            }
        }
        var cancel = document.createElement("button");
        cancel.className = "ss-btn";
        cancel.type = "button";
        cancel.textContent = "Cancel";
        cancel.addEventListener("click", close);
        var ok = document.createElement("button");
        ok.className = "ss-btn ss-btn--primary";
        ok.type = "button";
        ok.innerHTML = UI.icon(opts.okIcon || "plus") + "<span></span>";
        ok.lastChild.textContent = opts.ok || "Create";
        ok.addEventListener("click", function () {
            var values = {};
            Object.keys(inputs).forEach(function (key) { values[key] = inputs[key].value; });
            setError("");
            Promise.resolve(onOk(values, setError)).then(function (done) {
                if (done !== false) { close(); }
            });
        });
        frame.foot.appendChild(cancel);
        frame.foot.appendChild(ok);
        document.body.appendChild(overlay);
        release = UI.wireModal(overlay, close);
        Object.keys(inputs).forEach(function (key) {
            if (inputs[key].tagName === "INPUT") {
                inputs[key].addEventListener("keydown", function (ev) {
                    if (ev.key === "Enter") { ev.preventDefault(); ok.click(); }
                });
            }
        });
    }

    function suggestRoute(name) {
        var text = (name || "").trim().toLowerCase().replace(/\s+/g, "_").replace(/[^a-z0-9_-]/g, "").replace(/^[_-]+|[_-]+$/g, "");
        if (!text || text === "api" || text === "assets" || text === "static") { text = "scene"; }
        return text.slice(0, 48);
    }

    function createContainer() {
        if (state.dirty) {
            confirmDiscardContainer().then(function (ok) {
                if (!ok) { return; }
                discardContainerEdits();
                createContainer();
            });
            return;
        }
        openForm("New scene", [
            { id: "name", label: "Name", value: "" },
            { id: "route", label: "Web address", value: "",
              help: "The address OBS loads, like /stream_layout. It follows the name until you edit it." },
            {
                id: "preset",
                label: "Resolution",
                kind: "select",
                value: "1920x1080",
                options: [
                    { value: "1920x1080", label: "1920 × 1080" },
                    { value: "1280x720", label: "1280 × 720" },
                    { value: "1080x1920", label: "1080 × 1920" },
                    { value: "720x1280", label: "720 × 1280" }
                ]
            }
        ], function (values, setError) {
            var parts = (values.preset || "1920x1080").split("x");
            var created = false;
            return api("/api/spore-studio/containers/create", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    name: values.name,
                    route: values.route || suggestRoute(values.name),
                    width: Number(parts[0]),
                    height: Number(parts[1])
                })
            }).then(function (body) {
                created = true;
                notify({ type: "success", title: "Created scene “/" + body.container.route + "”" });
                return refreshLists().then(function () {
                    return loadContainer(body.container.route);
                });
            }).catch(function (err) {
                if (created) {
                    notifyListFailed(err);
                    return true;
                }
                return formFailure(err, setError, "Couldn't create the scene", "creating the scene");
            });
        }, { icon: "scenes", sub: "A scene puts several templates on one OBS browser source." });
        var nameInput = document.querySelector(".ss-create-overlay input");
        var routeInput = document.querySelectorAll(".ss-create-overlay input")[1];
        if (nameInput && routeInput) {
            nameInput.addEventListener("input", function () {
                if (!routeInput.dataset.touched) {
                    routeInput.value = suggestRoute(nameInput.value);
                }
            });
            routeInput.addEventListener("input", function () { routeInput.dataset.touched = "1"; });
        }
    }

    /**
     * A create/duplicate form request failed: validation text stays in the
     * form; anything else also gets a notification. Returns false (keep open).
     */
    function formFailure(err, setError, title, doing) {
        if (err && err.userText) {
            setError(err.userText);
            return false;
        }
        setError(title + ".");
        notify({
            type: "error",
            title: title,
            message: failReason(err, doing),
            hint: failHint(err),
            details: errorDetails(err)
        });
        return false;
    }

    function duplicateContainer(other) {
        // From All templates a scene is copied without opening it ({route, name}); the ⋯ menu copies the open one.
        var stay = !!(other && other.route);
        if (!stay && !state.model) { return; }
        var source = stay ? other : { route: state.savedRoute, name: state.model.name, address: state.model.route };
        if (state.dirty && source.route === state.savedRoute) {
            notify({
                type: "warning",
                title: "Save this scene first",
                message: "Duplicate copies the saved version, so your unsaved changes wouldn't be included.",
                hint: "Click Save, then Duplicate."
            });
            return;
        }
        openForm("Duplicate scene", [
            { id: "name", label: "Name", value: source.name + " copy" },
            { id: "route", label: "Web address", value: suggestRoute((source.address || source.route) + "_copy") }
        ], function (values, setError) {
            var copied = false;
            return api("/api/spore-studio/containers/duplicate", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    route: source.route,
                    name: values.name,
                    new_route: values.route || suggestRoute(values.name)
                })
            }).then(function (body) {
                copied = true;
                notify({ type: "success", title: "Duplicated as “/" + body.container.route + "”" });
                return refreshLists().then(function () {
                    if (stay) { scenesChanged(); } else { return loadContainer(body.container.route); }
                });
            }).catch(function (err) {
                if (copied) {
                    notifyListFailed(err);
                    return true;
                }
                return formFailure(err, setError, "Couldn't duplicate the scene", "duplicating the scene");
            });
        }, { icon: "layers", ok: "Duplicate", okIcon: "layers", sub: "Copies the saved version of this scene to a new web address." });
    }

    /* All templates lists the scenes too. */
    function scenesChanged() {
        try { document.dispatchEvent(new CustomEvent("spore-studio:scenes-changed")); } catch (err) { /* no listener then */ }
    }

    function openRouteNow() {
        return state.model ? String(state.savedRoute || state.model.route || "") : "";
    }

    /* ``route``: the scene to delete; the open one when left out. Resolves true when it is gone. */
    function deleteContainer(route) {
        route = typeof route === "string" ? route : openRouteNow();
        if (!route) { return Promise.resolve(false); }
        return UI.confirm({
            danger: true,
            title: "Delete scene /" + route + "?",
            message: "Its web address stops working in OBS. The templates inside it are not deleted. You can restore the scene from All templates for 30 days.",
            detail: window.SporeTemplateUses ? window.SporeTemplateUses.text("scene", { name: route }) : "",
            ok: "Delete scene"
        }).then(function (ok) {
            return ok ? deleteContainerNow(route) : false;
        });
    }

    function deleteContainerNow(route) {
        var deleted = false;
        return api("/api/spore-studio/containers/delete", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ route: route })
        }).then(function () {
            deleted = true;
            notify({ type: "success", title: "Deleted scene “/" + route + "”", message: "It's in the bin on All templates for 30 days." });
            if (window.SporeHomeBin) { window.SporeHomeBin.refresh(); }
            if (openRouteNow() === route) { dropScene(); }
            return refreshLists();
        }).then(function () {
            scenesChanged();
            return state.mode === "containers" ? openFirstScene() : null;
        }).then(function () { return true; }).catch(function (err) {
            if (deleted) {
                notifyListFailed(err);
                return true;
            }
            notify({
                type: "error",
                title: "Couldn't delete scene “/" + route + "”",
                message: failReason(err, "deleting the scene"),
                hint: failHint(err),
                details: errorDetails(err)
            });
            return false;
        });
    }

    function nudgeOrder(dir) {
        var slot = selectedSlot();
        if (!slot || !slot.link) { return; }
        var axis = slot.link.axis;
        var siblings = state.model.slots.filter(function (item) {
            return item.link && item.link.id === slot.link.id;
        }).sort(function (a, b) {
            var av = axis === "vertical" ? a.y : a.x;
            var bv = axis === "vertical" ? b.y : b.x;
            return av - bv;
        });
        var index = siblings.indexOf(slot);
        var other = siblings[index + dir];
        if (!other) { return; }
        // Re-pack the pair in swapped order: the later box starts where the earlier one did,
        // the earlier one follows after the same gap. Sizes may differ, so swapping the
        // positions alone could push a box off the canvas.
        var pos = axis === "vertical" ? "y" : "x";
        var size = axis === "vertical" ? "h" : "w";
        var total = axis === "vertical" ? state.model.height : state.model.width;
        var first = dir > 0 ? slot : other;
        var second = first === slot ? other : slot;
        var gap = Math.max(0, second[pos] - (first[pos] + first[size]));
        var start = first[pos];
        var end = Math.max(first[pos] + first[size], second[pos] + second[size]);
        second[pos] = start;
        first[pos] = start + second[size] + gap;
        // Overlapping boxes can end up longer than before; keep the pair on the canvas.
        var over = first[pos] + first[size] - Math.max(end, total);
        if (over > 0) {
            first[pos] -= over;
            second[pos] = Math.max(0, second[pos] - over);
        }
    }

    /* Go back to the saved copy, so discarded edits don't come back later. */
    function discardContainerEdits() {
        state.model = state.savedSnap ? JSON.parse(state.savedSnap) : null;
        clearSimulate();
        endNudge();
        state.history = [];
        state.future = [];
        if (state.selectedId && !selectedSlot()) { state.selectedId = null; }
        state.dirty = false;
        updateDirty();
        renderAll();
    }

    function discardMessage() {
        if (!state.model) { return "Your changes haven't been saved."; }
        var route = (state.model.route || "").trim();
        var name = (state.model.name || "").trim();
        var what = route ? "/" + route : (name ? "“" + name + "”" : "this scene");
        return "Your changes to " + what + " haven't been saved.";
    }

    function confirmDiscardContainer() {
        return UI.confirm({
            icon: "alert",
            danger: true,
            title: "Discard unsaved scene changes?",
            message: discardMessage(),
            ok: "Discard changes",
            cancel: "Keep editing"
        });
    }

    /* ``after`` runs once the mode has changed (not when the user keeps editing instead).
       Resolves true once the mode has changed, false when the user keeps editing. */
    function setMode(mode, after) {
        if (mode === state.mode) {
            if (after) { after(); }
            return Promise.resolve(true);
        }
        if (state.mode === "containers" && state.dirty && mode !== "containers") {
            return confirmDiscardContainer().then(function (ok) {
                if (!ok) { return false; }
                discardContainerEdits();
                return switched(applyMode(mode), after);
            });
        }
        return switched(applyMode(mode), after);
    }

    /* ``after`` right away; true once the lists and the scene are there. */
    function switched(loading, after) {
        if (after) { after(); }
        return Promise.resolve(loading).then(function () { return true; });
    }

    function applyMode(mode) {
        state.mode = mode;
        var root = $("ss-root");
        root.classList.toggle("ss-root--containers", mode === "containers");
        $("ss-mode-templates").classList.toggle("is-active", mode === "templates");
        $("ss-mode-containers").classList.toggle("is-active", mode === "containers");
        $("ss-mode-templates").setAttribute("aria-selected", mode === "templates" ? "true" : "false");
        $("ss-mode-containers").setAttribute("aria-selected", mode === "containers" ? "true" : "false");
        try { document.dispatchEvent(new CustomEvent("spore-studio:mode", { detail: { mode: mode } })); } catch (err) { /* no listener then */ }
        if (mode === "containers") {
            // The template Live preview (editor.js, outside #ss-root) doesn't belong here.
            document.dispatchEvent(new Event("spore-studio:close-preview"));
            return refreshLists().then(function () {
                // ?scene= (Reload from disk / Open editor in browser while in Scenes) asks for one scene.
                var want = state.wantRoute;
                state.wantRoute = "";
                if (want && (!state.model || state.savedRoute !== want) &&
                        state.list.some(function (item) { return item.route === want; })) {
                    return loadContainer(want);
                }
                if (state.model && state.savedRoute && !state.dirty) { return refreshScene(); }
                return openFirstScene();
            }).catch(notifyListFailed);
        }
        emptyCanvas();
    }

    function embeddedInApp() {
        try { return window.self !== window.top; } catch (err) { return true; }
    }

    /*
     * Open a draft preview. Inside the Mycelian window the editor is an iframe whose
     * window.open is ignored, so the server opens it in the default browser instead.
     */
    function openPreviewUrl(url) {
        var opened = null;
        if (!embeddedInApp()) {
            try { opened = window.open(url, "_blank"); } catch (err) { opened = null; }
        }
        if (opened) { return; }
        var token = String(url || "").split("/").pop();
        function fail() {
            notify({
                type: "error",
                title: "Couldn't open the preview",
                message: "Mycelian couldn't open your browser. Paste this address into any browser on this " +
                    "computer: " + location.origin + url
            });
        }
        api("/api/spore-studio/containers/preview/open", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ token: token })
        }).catch(fail);
    }

    /* A field where typing happens, so its own undo / Delete / arrow keys win. */
    function isTextField(el) {
        if (!el || !el.tagName) { return false; }
        if (el.isContentEditable || el.tagName === "TEXTAREA") { return true; }
        if (el.tagName !== "INPUT") { return false; }
        return NON_TEXT_INPUTS.indexOf(String(el.type || "text").toLowerCase()) === -1;
    }

    /* Any form control: keys like Delete, arrows and Escape belong to it. */
    function isFormField(el) {
        if (!el || !el.tagName) { return false; }
        return el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || !!el.isContentEditable;
    }

    /* The letter of a shortcut key: Caps Lock safe, and works on non-Latin layouts. */
    function shortcutLetter(ev) {
        var key = String(ev.key || "").toLowerCase();
        if (/^[a-z]$/.test(key)) { return key; }
        var code = String(ev.code || "");
        return /^Key[A-Z]$/.test(code) ? code.slice(3).toLowerCase() : "";
    }

    /* The editor's keys are off while a dialog or the tour is open. */
    function keysBlocked() {
        var S = window.SporeStudioShell;
        return (UI && UI.modalOpen && UI.modalOpen()) ||
            // All templates covers the scene: nothing may change behind it.
            !!(S && S.homeVisible && S.homeVisible()) ||
            !!(document.body && document.body.classList.contains("ss-tour-running")) ||
            !!document.querySelector(".ss-menu");
    }

    var nudgeTimer = null;
    /* The next arrow key press starts an undo step of its own. */
    function endNudge() {
        clearTimeout(nudgeTimer);
        nudgeTimer = null;
    }

    /*
     * Arrow keys move the selected box 1px; with Shift to the next grid line in that direction
     * (10px without a snap grid). One undo step per burst of presses.
     */
    function nudgeSelected(key, shiftKey) {
        var slot = selectedSlot();
        if (!slot || slot.locked_position) { return false; }
        var dx = key === "ArrowLeft" ? -1 : (key === "ArrowRight" ? 1 : 0);
        var dy = key === "ArrowUp" ? -1 : (key === "ArrowDown" ? 1 : 0);
        if (!dx && !dy) { return false; }
        var grid = state.model.snap || 0;
        function moved(value, dir) {
            if (!dir) { return value; }
            if (!shiftKey) { return value + dir; }
            if (!grid) { return value + dir * 10; }
            return dir > 0 ? (Math.floor(value / grid) + 1) * grid : (Math.ceil(value / grid) - 1) * grid;
        }
        if (!nudgeTimer) { pushHistory(); }
        clearTimeout(nudgeTimer);
        nudgeTimer = setTimeout(function () { nudgeTimer = null; }, 600);
        slot.x = moved(slot.x, dx);
        slot.y = moved(slot.y, dy);
        clampSlot(slot);
        markDirty();
        renderCanvas();
        renderInspector();
        return true;
    }

    function onKeyDown(ev) {
        if (state.mode !== "containers") { return; }
        var meta = ev.ctrlKey || ev.metaKey;
        var letter = meta ? shortcutLetter(ev) : "";
        if (meta && letter === "s") {
            // Never the browser's "Save page", even while a dialog is open.
            ev.preventDefault();
            if (keysBlocked()) { return; }
            // Let a half-typed field commit first, so the save includes it.
            var active = document.activeElement;
            if (isFormField(active) && typeof active.blur === "function") { active.blur(); }
            saveCurrent();
            return;
        }
        if (keysBlocked()) { return; }
        var target = ev.target;
        if (meta && (letter === "z" || letter === "y")) {
            // Text fields keep their own undo; toggles, sliders and lists have none.
            if (isTextField(target)) { return; }
            ev.preventDefault();
            if (letter === "z" && !ev.shiftKey) { undo(); } else { redo(); }
            return;
        }
        if (meta && !ev.altKey && zoomKey(ev, letter)) { return; }
        if (meta && !ev.altKey && !ev.shiftKey && boxKey(ev, letter)) { return; }
        if (meta || ev.altKey || isFormField(target)) { return; }
        // Library cards and the bottom bar have keys of their own (Enter adds, arrows pick a
        // pretend size): Delete or an arrow there never removes or moves the selected box.
        if (target && target.closest && target.closest("#mc-library, #mc-bottom-bar") && ev.key !== "Escape") { return; }
        if (ev.shiftKey && (ev.code === "Digit0" || ev.code === "Digit1") &&
            (!target || target === document.body || (target.closest && target.closest("#mc-canvas-scroll")))) {
            // Shift+0 is 100%, Shift+1 fits the scene (as on the template canvas).
            ev.preventDefault();
            setZoom(ev.code === "Digit0" ? 1 : null);
            return;
        }
        if (ev.key === "Delete" || ev.key === "Backspace") {
            var slot = selectedSlot();
            if (!slot) { return; }
            ev.preventDefault();
            removeBox(slot);
        } else if (ev.key && ev.key.indexOf("Arrow") === 0) {
            if (nudgeSelected(ev.key, ev.shiftKey)) { ev.preventDefault(); }
        } else if (ev.key === "Escape" && state.selectedId) {
            ev.preventDefault();
            state.selectedId = null;
            renderInspector();
            renderCanvas();
        }
    }

    /* Ctrl/⌘ + D duplicates the selected box, + C copies it, + V pastes it (also into another scene). */
    function boxKey(ev, letter) {
        if (isTextField(ev.target)) { return false; }
        var slot = selectedSlot();
        if (letter === "d") {
            // Never the browser's "Add bookmark".
            ev.preventDefault();
            if (slot) { duplicateBox(slot); }
            return true;
        }
        if (letter === "c" && slot) {
            // Text selected on the page is copied as usual.
            var text = window.getSelection ? String(window.getSelection()) : "";
            if (text) { return false; }
            ev.preventDefault();
            copyBoxToClip(slot);
            return true;
        }
        if (letter === "v" && state.copied && state.model) {
            ev.preventDefault();
            pasteBox();
            return true;
        }
        return false;
    }

    /* ---------------------------------------------------------------- ⌘K palette */

    /* The open scene's boxes, front first: {id, name, sizing, selected}; null without a scene. */
    function paletteBoxes() {
        if (state.mode !== "containers" || !state.model) { return null; }
        var words = { fixed: "Fixed size", fit: "Fits its content", fill: "Fills leftover space" };
        return frontFirst().map(function (slot) {
            return { id: slot.id, name: boxLabel(slot), sizing: words[roleOf(slot)] || "", selected: slot.id === state.selectedId };
        });
    }

    /* Select a box and put the keyboard on it (arrow keys then nudge it). */
    function paletteSelectBox(id) {
        if (!state.model || !state.model.slots.some(function (slot) { return slot.id === id; })) { return false; }
        state.selectedId = id;
        renderInspector();
        renderCanvas();
        var el = document.querySelector('#mc-canvas .mc-slot[data-slot="' + id + '"]');
        if (el) {
            try { el.scrollIntoView({ block: "nearest", inline: "nearest" }); } catch (err) { /* old webviews */ }
            try { el.focus({ preventScroll: true }); } catch (err2) { el.focus(); }
        }
        return true;
    }

    /*
     * Open an inspector section and bring it into view: a scene section (general, canvas, spaces)
     * shows the scene's settings first; a box section needs its box selected. ``field`` names a
     * row in it ("Background") to put the keyboard on; else the section's heading gets it.
     */
    function paletteOpenSection(key, field) {
        if (!state.model) { return false; }
        var sceneKeys = { general: true, boxes: true, canvas: true, spaces: true };
        if (sceneKeys[key] && state.selectedId) {
            state.selectedId = null;
            renderCanvas();
        }
        state.openSections[key] = true;
        renderInspector();
        var details = document.querySelector('#mc-inspector-host [data-mc-section="' + key + '"]');
        if (!details) { return false; }
        details.setAttribute("open", "");
        var target = details.querySelector("summary");
        if (field) {
            var rows = details.querySelectorAll(".ss-form-row, .mc-check");
            for (var i = 0; i < rows.length; i++) {
                var label = rows[i].classList.contains("mc-check") ? rows[i] : rows[i].querySelector("label");
                if (!label || label.textContent.trim().indexOf(field) !== 0) { continue; }
                var control = rows[i].querySelector("input, select, textarea, button");
                if (control) { target = control; }
                break;
            }
        }
        if (target) {
            try { target.scrollIntoView({ block: "center" }); } catch (err) { /* old webviews */ }
            try { target.focus({ preventScroll: true }); } catch (err2) { target.focus(); }
        }
        return true;
    }

    /* Toolbar tips name the keys the way this computer does (⌘ on a Mac). */
    function platformTips() {
        if (!IS_MAC) { return; }
        [["mc-btn-undo", "Undo (⌘Z)"], ["mc-btn-redo", "Redo (⇧⌘Z)"], ["mc-btn-save", "Save (⌘S)"]].forEach(function (item) {
            var el = $(item[0]);
            if (!el) { return; }
            if (el.hasAttribute("data-ss-tip")) {
                el.setAttribute("data-ss-tip", item[1]);
            } else {
                el.title = item[1];
            }
        });
    }

    /* ?scene=<route>: start in Scenes with that scene (a reload made in Scenes comes back there).
       Read once and taken out of the address, so a later reload in Templates stays there. */
    function openSceneFromUrl() {
        var wanted = "";
        try {
            var url = new URL(window.location.href);
            wanted = url.searchParams.get("scene") || "";
            if (wanted && window.history && window.history.replaceState) {
                url.searchParams.delete("scene");
                window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
            }
        } catch (err) { wanted = ""; }
        if (!wanted) { return; }
        state.wantRoute = wanted;
        // After the other Studio files have set up (they follow spore-studio:mode).
        setTimeout(function () { setMode("containers"); }, 0);
    }

    /*
     * Zoom and pan gestures, the same as the template canvas (editor.js setupCanvasZoom):
     * Ctrl/⌘ + wheel zooms at the pointer (a Chromium / WebView2 trackpad pinch arrives that
     * way; WebKit sends gesture events instead), and holding Space or the middle button while
     * dragging pans, as does a left drag that starts on empty canvas.
     */
    function setupZoomGestures(scroll) {
        var gestureZoom = 0;
        // While the pointer stays put, a run of wheel steps keeps the scene point it started on.
        var wheelAnchor = null;
        scroll.addEventListener("wheel", function (ev) {
            if (state.mode !== "containers" || !state.model || !(ev.ctrlKey || ev.metaKey)) { return; }
            ev.preventDefault();
            if (gestureZoom) { return; }
            var dy = Number(ev.deltaY) || 0;
            if (ev.deltaMode === 1) { dy *= 16; } else if (ev.deltaMode === 2) { dy *= 400; }
            dy = clamp(dy, -120, 120);
            var now = Date.now();
            var keep = wheelAnchor && now - wheelAnchor.t < 600 &&
                Math.abs(ev.clientX - wheelAnchor.x) < 3 && Math.abs(ev.clientY - wheelAnchor.y) < 3;
            var used = setZoom(currentZoom() * Math.exp(-dy * 0.002), ev.clientX, ev.clientY,
                keep ? wheelAnchor.pt : null);
            wheelAnchor = used ? { x: ev.clientX, y: ev.clientY, t: now, pt: used } : null;
        }, { passive: false });
        scroll.addEventListener("gesturestart", function (ev) {
            if (state.mode !== "containers" || !state.model) { return; }
            ev.preventDefault();
            gestureZoom = currentZoom();
        });
        scroll.addEventListener("gesturechange", function (ev) {
            if (!gestureZoom) { return; }
            ev.preventDefault();
            if (ev.scale) { setZoom(gestureZoom * ev.scale, ev.clientX, ev.clientY); }
        });
        scroll.addEventListener("gestureend", function (ev) {
            if (!gestureZoom) { return; }
            ev.preventDefault();
            gestureZoom = 0;
        });

        var over = false;
        var spaceHeld = false;
        var pan = null;
        scroll.addEventListener("mouseenter", function () { over = true; });
        scroll.addEventListener("mouseleave", function () { over = false; });
        function setSpace(on) {
            spaceHeld = on;
            scroll.classList.toggle("mc-pan-ready", on);
        }
        // Space on a button, field, library card or bottom-bar control belongs to it.
        function spaceIsTheControls(t) {
            if (!t || !t.closest || t === document.body) { return false; }
            if (isFormField(t) || t.closest("#mc-library, #mc-bottom-bar, #mc-inspector-host")) { return true; }
            if (t.closest("#mc-canvas-scroll")) { return false; }
            return t.tagName === "BUTTON" || t.tagName === "SUMMARY" || t.tagName === "A";
        }
        window.addEventListener("keydown", function (ev) {
            if (ev.code !== "Space" || !over || state.mode !== "containers" || keysBlocked()) { return; }
            if (!spaceHeld && spaceIsTheControls(ev.target)) { return; }
            ev.preventDefault();
            if (!spaceHeld) { setSpace(true); }
        }, true);
        window.addEventListener("keyup", function (ev) {
            if (ev.code === "Space" && spaceHeld) { setSpace(false); }
        }, true);
        window.addEventListener("blur", function () { if (spaceHeld) { setSpace(false); } });
        function onPanMove(ev) {
            if (!pan) { return; }
            if (pan.pending) {
                // A left press on empty canvas becomes a pan once it really moves.
                if (Math.abs(ev.clientX - pan.x) < 4 && Math.abs(ev.clientY - pan.y) < 4) { return; }
                pan.pending = false;
                scroll.classList.add("mc-panning");
            }
            scroll.scrollLeft = pan.left - (ev.clientX - pan.x);
            scroll.scrollTop = pan.top - (ev.clientY - pan.y);
        }
        function onPanUp() {
            pan = null;
            scroll.classList.remove("mc-panning");
            document.removeEventListener("mousemove", onPanMove, true);
            document.removeEventListener("mouseup", onPanUp, true);
        }
        function startPan(ev, pending) {
            pan = { x: ev.clientX, y: ev.clientY, left: scroll.scrollLeft, top: scroll.scrollTop, pending: pending };
            if (!pending) { scroll.classList.add("mc-panning"); }
            document.addEventListener("mousemove", onPanMove, true);
            document.addEventListener("mouseup", onPanUp, true);
        }
        function onScrollbar(ev) {
            if (ev.target !== scroll) { return false; }
            var r = scroll.getBoundingClientRect();
            return ev.clientX - r.left - (scroll.clientLeft || 0) >= scroll.clientWidth ||
                ev.clientY - r.top - (scroll.clientTop || 0) >= scroll.clientHeight;
        }
        // A press redraws the inspector before focus moves, and the Mac app's browser (WebKit)
        // drops a half-typed field that is taken away: save it first.
        scroll.addEventListener("mousedown", function (ev) {
            if (state.mode === "containers" && !onScrollbar(ev)) { commitInspectorField(); }
        }, true);
        // Capture phase: a pan that starts on a box doesn't select or move it.
        scroll.addEventListener("mousedown", function (ev) {
            if (state.mode !== "containers" || !(ev.button === 1 || (ev.button === 0 && spaceHeld))) { return; }
            ev.preventDefault();
            ev.stopPropagation();
            startPan(ev, false);
        }, true);
        // A left drag on empty canvas (or the grey around it) pans too; a plain click there
        // still clears the selection.
        scroll.addEventListener("mousedown", function (ev) {
            if (ev.button !== 0 || pan || state.mode !== "containers") { return; }
            if ((ev.target !== scroll && ev.target !== $("mc-canvas")) || onScrollbar(ev)) { return; }
            startPan(ev, true);
        });
        // No auto-scroll on a middle click (Windows, Linux).
        scroll.addEventListener("auxclick", function (ev) { if (ev.button === 1) { ev.preventDefault(); } });
    }

    function init() {
        if (!$("ss-mode-containers") || !Layout) { return; }
        platformTips();
        $("ss-mode-templates").addEventListener("click", function () { setMode("templates"); });
        $("ss-mode-containers").addEventListener("click", function () { setMode("containers"); });
        $("mc-btn-create").addEventListener("click", createContainer);
        $("mc-btn-duplicate").addEventListener("click", duplicateContainer);
        $("mc-btn-delete").addEventListener("click", deleteContainer);
        $("mc-btn-save").addEventListener("click", saveCurrent);
        if ($("mc-btn-obs")) { $("mc-btn-obs").addEventListener("click", addSceneToObs); }
        // From the overlay server, through editor.js's connection: a template was renamed or deleted.
        document.addEventListener("spore-studio:template-renamed", function (ev) {
            var names = ev.detail || {};
            templateRenamed(String(names["old"] || ""), String(names["new"] || ""));
        });
        document.addEventListener("spore-studio:template-deleted", templatesChanged);
        $("mc-btn-undo").addEventListener("click", undo);
        $("mc-btn-redo").addEventListener("click", redo);
        $("mc-btn-placeholders").addEventListener("click", function () {
            state.placeholders = !state.placeholders;
            // Through editor.js's prefs helper: the desktop window drops localStorage.
            (window.SporeUiPrefs || { set: function (k, v) { localStorage.setItem(k, v); } })
                .set("mycelian-container-placeholders", state.placeholders ? "1" : "0");
            renderAll();
        });
        if (window.SporeUiPrefs) {
            window.SporeUiPrefs.on("mycelian-container-placeholders", function (v) {
                state.placeholders = v === "1";
                renderAll();
            });
        }
        $("mc-btn-preview").addEventListener("click", function () {
            if (!state.model) { return; }
            // The preview is a draft page, so it works while the scene is off too.
            api("/api/spore-studio/containers/preview", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ container: state.model })
            }).then(function (body) {
                openPreviewUrl(body.url);
                var dirtyEl = $("mc-dirty");
                if (state.dirty && dirtyEl) {
                    // Inline note instead of a pop-up on every Preview click.
                    dirtyEl.textContent = "Unsaved changes (preview shows this draft)";
                }
            }).catch(function (err) {
                notify({
                    type: "error",
                    title: "Couldn't open the preview",
                    message: failReason(err, "preparing the preview"),
                    hint: failHint(err),
                    details: errorDetails(err)
                });
            });
        });
        $("mc-container-select").addEventListener("change", function (ev) {
            var select = ev.target;
            var route = select.value;
            if (state.dirty) {
                select.value = state.savedRoute || "";
                confirmDiscardContainer().then(function (ok) {
                    if (!ok) { return; }
                    select.value = route;
                    openRoute();
                });
                return;
            }
            openRoute();
            function openRoute() {
                loadContainer(route).catch(function (err) {
                    select.value = state.savedRoute || "";
                    notify({
                        type: "error",
                        title: "Couldn't open scene “/" + route + "”",
                        message: failReason(err, "opening the scene") +
                            " It may have been deleted, or its file may be damaged.",
                        hint: failHint(err),
                        details: errorDetails(err),
                        dedupe: "container_open:" + route
                    });
                });
            }
        });
        $("mc-template-search").addEventListener("input", renderPalette);
        var simulate = $("mc-simulate");
        if (simulate) {
            simulate.addEventListener("change", function () { setSimulateAll(simulate.value); });
        }
        // The bottom bar's Live / Empty / Half / Full buttons drive the (hidden) list above.
        Array.prototype.forEach.call(document.querySelectorAll("#mc-simulate-seg [data-sim]"), function (button) {
            button.addEventListener("click", function () {
                if (button.disabled || !simulate) { return; }
                simulate.value = button.getAttribute("data-sim");
                setSimulateAll(simulate.value);
            });
        });
        // Like any radio group: arrow keys pick the next option (and Tab leaves the group).
        var simSeg = $("mc-simulate-seg");
        if (simSeg) {
            simSeg.addEventListener("keydown", function (ev) {
                var step = ev.key === "ArrowRight" || ev.key === "ArrowDown" ? 1
                    : (ev.key === "ArrowLeft" || ev.key === "ArrowUp" ? -1 : 0);
                if (!step) { return; }
                var options = Array.prototype.filter.call(simSeg.querySelectorAll("[data-sim]"), function (b) { return !b.disabled; });
                var at = options.indexOf(ev.target);
                if (at < 0 || !options.length) { return; }
                ev.preventDefault();
                var next = options[(at + step + options.length) % options.length];
                next.click();
                next.focus();
            });
        }
        [["mc-zoom-out", function () { stepZoom(-1); }], ["mc-zoom-in", function () { stepZoom(1); }],
            ["mc-zoom-value", function () { setZoom(1); }],
            ["mc-zoom-fit", function () { setZoom(null); }]].forEach(function (item) {
            var button = $(item[0]);
            if (button) { button.addEventListener("click", item[1]); }
        });
        var backToLive = $("mc-btn-simulate-live");
        if (backToLive) {
            backToLive.addEventListener("click", function () { setSimulateAll("live"); });
        }
        // Templates may report their own content size (see container_measure.js).
        window.addEventListener("message", function (ev) {
            var data = ev.data || {};
            // Arrow keys the Mycelian window forwards when its tab strip kept the focus.
            if (data.source === "mycelian-host" && data.type === "spore-nudge") {
                if (state.mode === "containers" && !keysBlocked()) { nudgeSelected(data.key, !!data.shiftKey); }
                return;
            }
            if (!state.explicit) { return; }
            var frames = Array.prototype.slice.call(document.querySelectorAll("#mc-canvas iframe[data-slot]"));
            if (state.explicit.handle(ev, frames)) { scheduleMeasure(); }
        });
        var canvas = $("mc-canvas");
        canvas.addEventListener("dragover", function (ev) { ev.preventDefault(); });
        canvas.addEventListener("drop", function (ev) {
            ev.preventDefault();
            if (!state.model) {
                needContainerNotice();
                return;
            }
            var name = (ev.dataTransfer.getData("text/plain") || "").trim();
            // Only template names from the list; dropped text or links are ignored.
            if (!name || !state.known[name]) { return; }
            var pt = canvasPoint(ev);
            commit(function () {
                var slot = blankSlot(name, pt.x, pt.y);
                slot.x = placeInside(slot.x, slot.w, state.model.width);
                slot.y = placeInside(slot.y, slot.h, state.model.height);
                state.model.slots.push(slot);
                state.selectedId = slot.id;
            });
            renderInspector();
        });
        function deselect() {
            if (!state.selectedId) { return; }
            state.selectedId = null;
            renderAll();
        }
        canvas.addEventListener("mousedown", function (ev) {
            if (ev.target !== canvas) { return; }
            deselect();
        });
        canvas.addEventListener("contextmenu", function (ev) {
            var on = ev.target && ev.target.closest ? ev.target.closest(".mc-slot, .mc-slot__tag") : null;
            if (on) { openBoxMenu(ev, on.getAttribute("data-slot")); } else { openCanvasMenu(ev); }
        });
        // The grey area around the canvas deselects too.
        var around = $("mc-canvas-scroll");
        if (around) {
            around.addEventListener("mousedown", function (ev) {
                if (ev.target === around && ev.button === 0) { deselect(); }
            });
        }
        window.addEventListener("keydown", onKeyDown);
        window.addEventListener("resize", function () {
            if (state.mode === "containers") { fitCanvas(); }
        });
        var scroll = $("mc-canvas-scroll");
        if (scroll) { setupZoomGestures(scroll); }
        if (window.ResizeObserver && scroll) {
            new ResizeObserver(function () {
                if (state.mode === "containers") { fitCanvas(); }
            }).observe(scroll);
        }
        setInterval(scheduleMeasure, 500);
        openSceneFromUrl();
        if (state.placeholders) {
            var button = $("mc-btn-placeholders");
            if (button) {
                button.classList.add("is-on");
                button.setAttribute("aria-pressed", "true");
            }
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
