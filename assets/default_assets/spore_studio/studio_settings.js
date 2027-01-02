/*
 * Spore Studio — Template settings sheet: the General section and the Stream Deck data rows.
 *
 * General keeps the original fields (#ss-canvas-w/-h, #ss-duration-seconds, #ss-alert-system,
 * #ss-queued, #ss-template-title) and their editor.js handlers. This file adds the friendlier
 * controls on top and drives those fields:
 *   - size cards set the canvas through SporeStudioEditor.setCanvasSize (same clamp, one undo step);
 *   - the slider mirrors #ss-duration-seconds and commits through its change handler;
 *   - the "When an alert is already playing" cards set #ss-alert-system and fire its change.
 * editor.js calls SporeStudioSettings.refresh() whenever it redraws those fields.
 *
 * dataRows(opts) turns a Stream Deck action's "Default data (JSON)" textarea into field rows
 * (name, type, value) with an "Edit as JSON" switch. The saved format is the same JSON object.
 */
(function () {
    "use strict";

    var PRESETS = [
        { key: "alert", name: "Alert", w: 800, h: 200 },
        { key: "lower", name: "Lower third", w: 1280, h: 200 },
        { key: "widget", name: "Widget", w: 440, h: 620 },
        { key: "720p", name: "720p", w: 1280, h: 720 },
        { key: "1080p", name: "1080p", w: 1920, h: 1080 },
        { key: "vertical", name: "Vertical", w: 1080, h: 1920 }
    ];
    var SHAPE_BOX = { w: 54, h: 32 };
    var SLIDER_MIN_MAX = 30;

    function byId(id) { return document.getElementById(id); }
    function editor() { return window.SporeStudioEditor || null; }
    function model() { var E = editor(); return E && E.model ? E.model() : null; }
    function isLegacy() { var E = editor(); return !!(E && E.isLegacy && E.isLegacy()); }
    function fire(node, type) {
        var ev;
        try { ev = new Event(type, { bubbles: true }); } catch (err) {
            ev = document.createEvent("Event");
            ev.initEvent(type, true, true);
        }
        node.dispatchEvent(ev);
    }
    function el(tag, cls, text) {
        var n = document.createElement(tag);
        if (cls) { n.className = cls; }
        if (text != null) { n.textContent = text; }
        return n;
    }
    function round1(v) { return Math.round(v * 10) / 10; }
    /* Spore tooltip (native title popups are unreliable in the embedded editor). */
    function tip(node, text) {
        if (window.SporeStudioTips && window.SporeStudioTips.bind) { window.SporeStudioTips.bind(node, text); } else { node.title = text; }
    }

    /* ------------------------------------------------------------ radio groups */

    /* Arrow keys / Home / End move between the radios of a group and pick the one reached. */
    function wireRadioKeys(host, onPick) {
        host.addEventListener("keydown", function (ev) {
            var keys = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1, Home: "first", End: "last" };
            var step = keys[ev.key];
            if (!step) { return; }
            var radios = Array.prototype.filter.call(host.querySelectorAll("[role=radio]"), function (r) { return !r.disabled; });
            if (!radios.length) { return; }
            var i = radios.indexOf(document.activeElement);
            var next;
            if (step === "first") { next = radios[0]; }
            else if (step === "last") { next = radios[radios.length - 1]; }
            else { next = radios[(Math.max(i, 0) + step + radios.length) % radios.length]; }
            ev.preventDefault();
            next.focus();
            onPick(next, true);
        });
    }

    /* One radio in the tab order: the checked one, else the first. */
    function rovingTabs(host) {
        var radios = host.querySelectorAll("[role=radio]");
        var on = null;
        Array.prototype.forEach.call(radios, function (r) {
            if (r.getAttribute("aria-checked") === "true") { on = r; }
        });
        Array.prototype.forEach.call(radios, function (r, i) {
            r.tabIndex = (on ? r === on : i === 0) ? 0 : -1;
        });
    }

    /* ------------------------------------------------------------ canvas size cards */

    function shapeSize(w, h) {
        w = Number(w) || 1;
        h = Number(h) || 1;
        var k = Math.min(SHAPE_BOX.w / w, SHAPE_BOX.h / h);
        return { w: Math.max(6, Math.round(w * k)), h: Math.max(4, Math.round(h * k)) };
    }

    function buildPresets() {
        var host = byId("ss-gen-presets");
        if (!host || host.getAttribute("data-built")) { return; }
        host.setAttribute("data-built", "1");
        PRESETS.concat([{ key: "custom", name: "Custom" }]).forEach(function (p) {
            var b = el("button", "ss-gen-preset");
            b.type = "button";
            b.setAttribute("role", "radio");
            b.setAttribute("aria-checked", "false");
            b.setAttribute("data-preset", p.key);
            var frame = el("span", "ss-gen-preset__frame");
            frame.setAttribute("aria-hidden", "true");
            var shape = el("span", "ss-gen-preset__shape");
            frame.appendChild(shape);
            b.appendChild(frame);
            b.appendChild(el("b", "ss-gen-preset__name", p.name));
            var dims = el("small", "ss-gen-preset__dims", p.w ? p.w + "×" + p.h : "");
            b.appendChild(dims);
            if (p.w) {
                var sz = shapeSize(p.w, p.h);
                shape.style.width = sz.w + "px";
                shape.style.height = sz.h + "px";
            }
            b.addEventListener("click", function () { pickPreset(b); });
            host.appendChild(b);
        });
        wireRadioKeys(host, pickPreset);
    }

    function presetFor(key) {
        for (var i = 0; i < PRESETS.length; i++) { if (PRESETS[i].key === key) { return PRESETS[i]; } }
        return null;
    }

    function pickPreset(btn, byKey) {
        if (!btn || btn.disabled) { return; }
        var p = presetFor(btn.getAttribute("data-preset"));
        if (!p) {
            /* Custom is whatever W and H say: a click takes you there (arrow keys stay in the cards). */
            var w = byId("ss-canvas-w");
            if (w && !w.disabled && !byKey) {
                w.focus();
                if (w.select) { w.select(); }
            }
            return;
        }
        var E = editor();
        if (E && E.setCanvasSize) { E.setCanvasSize(p.w, p.h); }
        refresh();
    }

    function refreshPresets(m, legacy) {
        var host = byId("ss-gen-presets");
        if (!host) { return; }
        var w = m && m.design ? Number(m.design.width) : 0;
        var h = m && m.design ? Number(m.design.height) : 0;
        var match = "custom";
        PRESETS.forEach(function (p) { if (p.w === w && p.h === h) { match = p.key; } });
        Array.prototype.forEach.call(host.querySelectorAll(".ss-gen-preset"), function (b) {
            var key = b.getAttribute("data-preset");
            var on = !!m && key === match;
            b.setAttribute("aria-checked", on ? "true" : "false");
            b.classList.toggle("is-on", on);
            b.disabled = !m || legacy;
            if (key === "custom") {
                var dims = b.querySelector(".ss-gen-preset__dims");
                var shape = b.querySelector(".ss-gen-preset__shape");
                if (dims) { dims.textContent = !m || !w || !h ? "" : (match === "custom" ? w + "×" + h : "Any size"); }
                if (shape) {
                    var sz = shapeSize(w || 4, h || 3);
                    shape.style.width = sz.w + "px";
                    shape.style.height = sz.h + "px";
                }
                b.setAttribute("aria-label", "Custom" + (m && w && h ? ", " + w + " by " + h : "") +
                    (match === "custom" ? "" : ". Type a size in W and H"));
            } else {
                var p = presetFor(key);
                b.setAttribute("aria-label", p.name + ", " + p.w + " by " + p.h);
            }
        });
        rovingTabs(host);
        var wrap = byId("ss-canvas-match-root-wrap");
        if (wrap) {
            var E = editor();
            var roots = E && E.canvasRootCount ? E.canvasRootCount() : 0;
            /* Only worth showing once there is a container to match. */
            wrap.hidden = !m || legacy || roots < 1;
        }
    }

    /* ------------------------------------------------------------ duration slider */

    function sliderMax(value, min) {
        var top = Math.max(value || 0, min || 0);
        if (top <= SLIDER_MIN_MAX * 0.75) { return SLIDER_MIN_MAX; }
        return Math.min(600, Math.ceil((top * 1.5) / 30) * 30);
    }

    function paintSlider() {
        var slider = byId("ss-duration-slider");
        if (!slider) { return; }
        var max = parseFloat(slider.max) || SLIDER_MIN_MAX;
        var v = parseFloat(slider.value) || 0;
        var pct = Math.max(0, Math.min(100, (v / max) * 100));
        slider.style.setProperty("--ss-fill", pct.toFixed(2) + "%");
        var wrap = byId("ss-gen-slider");
        var mark = byId("ss-duration-mark");
        if (wrap && mark && !mark.hidden) {
            var frac = Math.max(0, Math.min(1, (parseFloat(mark.getAttribute("data-min")) || 0) / max));
            wrap.style.setProperty("--ss-min", frac.toFixed(4));
        }
    }

    function durationMin() {
        var E = editor();
        var info = E && E.durationInfo ? E.durationInfo() : null;
        return info && info.timed ? info.min : 0;
    }

    var sliderCommitting = false;

    function wireDuration() {
        var slider = byId("ss-duration-slider");
        var num = byId("ss-duration-seconds");
        if (!slider || !num || slider.getAttribute("data-wired")) { return; }
        slider.setAttribute("data-wired", "1");
        function fromSlider() {
            var v = parseFloat(slider.value);
            if (isNaN(v)) { return null; }
            var min = durationMin();
            /* Shorter than the minimum would be cut back to it anyway: stop at the marker. */
            v = Math.max(v, min, 0.1);
            v = round1(v);
            slider.value = String(v);
            num.value = String(v);
            paintSlider();
            return v;
        }
        slider.addEventListener("input", fromSlider);
        slider.addEventListener("change", function () {
            if (fromSlider() == null || num.disabled) { return; }
            /* The scale stays put while you drag to its end; typing a longer time grows it. */
            sliderCommitting = true;
            try { fire(num, "change"); } finally { sliderCommitting = false; }
        });
        num.addEventListener("input", function () {
            var v = parseFloat(num.value);
            if (isNaN(v)) { return; }
            slider.value = String(Math.min(parseFloat(slider.max) || SLIDER_MIN_MAX, Math.max(0, v)));
            paintSlider();
        });
    }

    function refreshDuration(m, legacy) {
        var slider = byId("ss-duration-slider");
        var num = byId("ss-duration-seconds");
        var mark = byId("ss-duration-mark");
        var use = byId("ss-gen-dur-use");
        if (!slider || !num) { return; }
        var E = editor();
        var info = m && !legacy && E && E.durationInfo ? E.durationInfo() : null;
        if (!info) {
            slider.disabled = true;
            slider.value = "0";
            if (mark) { mark.hidden = true; }
            if (use) { use.textContent = ""; }
            slider.removeAttribute("aria-valuetext");
            paintSlider();
            return;
        }
        var v = parseFloat(num.value);
        if (isNaN(v)) { v = info.min; }
        var keepMax = parseFloat(slider.max);
        slider.max = String(sliderCommitting && v <= keepMax && info.min <= keepMax ? keepMax : sliderMax(v, info.min));
        slider.value = String(v);
        slider.disabled = !!num.disabled;
        slider.setAttribute("aria-valuetext", round1(v) + " seconds");
        if (mark) {
            mark.hidden = !info.timed;
            mark.setAttribute("data-min", String(info.min));
        }
        if (use) {
            var instant = m.alert_system === "instant";
            use.textContent = !instant
                ? "Each alert gets this long before the next one starts, unless the alert brings its own length."
                : (m.queued
                    ? "Used for how long a matching channel point reward holds the alert queue."
                    : "“Play right away” doesn't wait, so this only matters for the channel point reward switch below.");
        }
        paintSlider();
    }

    /* ------------------------------------------------------------ alert system cards */

    function wireAlertCards() {
        var host = byId("ss-gen-alert-cards");
        if (!host || host.getAttribute("data-wired")) { return; }
        host.setAttribute("data-wired", "1");
        Array.prototype.forEach.call(host.querySelectorAll("[role=radio]"), function (card) {
            card.addEventListener("click", function () { pickAlert(card); });
        });
        wireRadioKeys(host, pickAlert);
    }

    function pickAlert(card) {
        var sel = byId("ss-alert-system");
        if (!card || card.disabled || !sel || sel.disabled) { return; }
        var v = card.getAttribute("data-value");
        if (sel.value !== v) {
            sel.value = v;
            fire(sel, "change");
        }
        refresh();
    }

    function refreshAlert(m, legacy) {
        var host = byId("ss-gen-alert-cards");
        var sel = byId("ss-alert-system");
        if (!host || !sel) { return; }
        var v = sel.value;
        Array.prototype.forEach.call(host.querySelectorAll("[role=radio]"), function (card) {
            var on = !!m && card.getAttribute("data-value") === v;
            card.setAttribute("aria-checked", on ? "true" : "false");
            card.classList.toggle("is-on", on);
            card.disabled = !m || !!sel.disabled;
        });
        rovingTabs(host);
        var note = byId("ss-queued-instant-note");
        var q = byId("ss-queued");
        if (note) { note.hidden = !(m && !legacy && q && q.checked && v === "instant"); }
    }

    /* ------------------------------------------------------------ name */

    /* The name once, and the real address it makes (the same one Share & export copies). */
    function refreshName(m) {
        var name = m ? String(m.template_name || "") : "";
        var input = byId("ss-gen-name");
        var url = byId("ss-gen-name-url");
        if (input) { input.value = name; }
        if (url) { url.textContent = name ? location.origin + "/" + encodeURIComponent(name) : "–"; }
    }

    /* ------------------------------------------------------------ refresh */

    function refresh() {
        buildPresets();
        wireDuration();
        wireAlertCards();
        var m = model();
        var legacy = !!m && isLegacy();
        refreshName(m);
        refreshPresets(m, legacy);
        refreshDuration(m, legacy);
        refreshAlert(m, legacy);
    }

    /* ------------------------------------------------------------ data rows (Stream Deck) */

    var TYPES = [
        { value: "text", label: "Text" },
        { value: "number", label: "Number" },
        { value: "bool", label: "True / false" }
    ];
    var JSON_TYPE = { value: "json", label: "JSON" };
    /* Rows or JSON, per action, for this editor session. */
    var jsonMode = {};

    function typeOf(v) {
        if (typeof v === "string") { return "text"; }
        if (typeof v === "number" && isFinite(v)) { return "number"; }
        if (typeof v === "boolean") { return "bool"; }
        return "json";
    }

    function convert(v, type) {
        var from = typeOf(v);
        if (type === from) { return v; }
        if (type === "text") {
            if (from === "json") { return v === undefined ? "" : JSON.stringify(v); }
            return String(v);
        }
        if (type === "number") {
            var n = typeof v === "boolean" ? (v ? 1 : 0) : Number(String(v).trim());
            return isFinite(n) && String(v).trim() !== "" ? n : 0;
        }
        if (type === "bool") {
            if (typeof v === "number") { return v !== 0; }
            return /^(true|yes|on|1)$/i.test(String(v).trim());
        }
        return v;
    }

    function plainObject(v) { return !!v && typeof v === "object" && !Array.isArray(v); }

    function copyObject(obj) {
        var out = {};
        Object.keys(obj || {}).forEach(function (k) { out[k] = obj[k]; });
        return out;
    }

    function renameKey(obj, from, to) {
        var out = {};
        Object.keys(obj).forEach(function (k) { out[k === from ? to : k] = obj[k]; });
        return out;
    }

    function freeKey(obj) {
        var n = 1;
        var k = "field";
        while (Object.prototype.hasOwnProperty.call(obj, k)) { n += 1; k = "field_" + n; }
        return k;
    }

    var dataRowsSeq = 0;

    /*
     * opts: key (remembers rows/JSON per action), jsonRow (the "Default data (JSON)" form row),
     * textarea, error (its inline error), get() -> current object, set(obj) commits; optional
     * title, tech (the saved name in small print) and emptyText (Source Controls' data uses them).
     */
    function dataRows(opts) {
        var jsonRow = opts.jsonRow;
        var ta = opts.textarea;
        var jsonErr = opts.error;
        if (!jsonRow || !ta || !jsonRow.parentNode) { return null; }
        dataRowsSeq += 1;
        var uid = "ss-kv-" + dataRowsSeq;
        var card = jsonRow.parentNode;
        var wrap = el("div", "ss-kv");
        var head = el("div", "ss-kv__head");
        var title = el("span", "ss-kv__title", opts.title || "Data sent with the key press");
        title.id = uid + "-title";
        /* The saved name in small print when the caller asks for it (Source Controls); a Stream
           Deck key's data keeps its technical name ("default_data") in a tooltip. */
        var tech = opts.tech ? el("code", "ss-kv__tech", opts.tech) : null;
        if (!tech) { title.title = "Saved as default_data"; }
        var mode = el("button", "ss-btn ss-btn--sm ss-btn--ghost ss-kv__mode", "Edit as JSON");
        mode.type = "button";
        mode.setAttribute("aria-pressed", "false");
        mode.setAttribute("aria-controls", uid + "-rows");
        head.appendChild(title);
        if (tech) { head.appendChild(tech); }
        head.appendChild(mode);
        wrap.appendChild(head);

        var rowsView = el("div", "ss-kv__view");
        rowsView.id = uid + "-rows";
        var cols = el("div", "ss-kv__cols");
        cols.setAttribute("aria-hidden", "true");
        cols.appendChild(el("span", "", "Field"));
        cols.appendChild(el("span", "", "Type"));
        cols.appendChild(el("span", "", "Value"));
        cols.appendChild(el("span", ""));
        var list = el("div", "ss-kv__rows");
        list.setAttribute("role", "group");
        list.setAttribute("aria-labelledby", title.id);
        var empty = el("p", "ss-kv__empty", opts.emptyText || "No fields yet. The key press sends no extra data.");
        var rowErr = el("div", "ss-field-error ss-kv__error");
        rowErr.setAttribute("role", "alert");
        rowErr.hidden = true;
        var add = el("button", "ss-btn ss-btn--sm ss-btn--dashed ss-kv__add");
        add.type = "button";
        add.innerHTML = (window.SporeUI && window.SporeUI.icon ? window.SporeUI.icon("plus") : "") + "<span>Add field</span>";
        rowsView.appendChild(cols);
        rowsView.appendChild(list);
        rowsView.appendChild(empty);
        rowsView.appendChild(rowErr);
        rowsView.appendChild(add);
        wrap.appendChild(rowsView);

        card.insertBefore(wrap, jsonRow);
        wrap.appendChild(jsonRow);
        if (jsonErr) { wrap.appendChild(jsonErr); }
        jsonRow.classList.add("ss-kv__json");

        function current() {
            var v = opts.get();
            return plainObject(v) ? v : {};
        }
        function showError(text) {
            rowErr.textContent = text || "";
            rowErr.hidden = !text;
        }

        /* redraw: rebuild the rows (add, remove, type change). Renames and values edit in place,
         * so a Tab out of a field keeps going to the next one. */
        function commit(obj, redraw) {
            showError("");
            opts.set(obj);
            if (redraw) { renderRows(); }
        }

        function labelRow(row, k, index) {
            row.querySelector("[data-part=key]").setAttribute("aria-label", "Field name " + (index + 1));
            row.querySelector("[data-part=type]").setAttribute("aria-label", "Type of " + k);
            row.querySelector("[data-part=value]").setAttribute("aria-label", "Value of " + k);
            row.querySelector("[data-part=remove]").setAttribute("aria-label", "Remove field " + k);
        }

        function valueControl(cur, v, type) {
            var c;
            if (type === "bool") {
                c = document.createElement("select");
                [["true", "True"], ["false", "False"]].forEach(function (o) {
                    var op = document.createElement("option");
                    op.value = o[0];
                    op.textContent = o[1];
                    c.appendChild(op);
                });
                c.value = v ? "true" : "false";
            } else {
                c = document.createElement("input");
                c.type = type === "number" ? "number" : "text";
                if (type === "number") { c.step = "any"; }
                c.value = type === "json" ? JSON.stringify(v === undefined ? null : v) : String(v);
                if (type === "json") { c.className = "ss-kv__json-value"; c.spellcheck = false; }
            }
            c.classList.add("ss-kv__value");
            c.setAttribute("data-part", "value");
            c.addEventListener("change", function () {
                var k = cur.k;
                var obj = copyObject(current());
                var next;
                if (type === "bool") { next = c.value === "true"; }
                else if (type === "number") {
                    next = Number(c.value);
                    if (c.value.trim() === "" || !isFinite(next)) {
                        showError("“" + k + "” needs a number. The last number is kept.");
                        c.value = String(obj[k]);
                        return;
                    }
                } else if (type === "json") {
                    try { next = JSON.parse(c.value); } catch (err) {
                        showError("“" + k + "” isn't valid JSON. The last value is kept.");
                        c.value = JSON.stringify(obj[k] === undefined ? null : obj[k]);
                        return;
                    }
                } else { next = c.value; }
                obj[k] = next;
                commit(obj, false);
            });
            return c;
        }

        function buildRow(k, v, index) {
            var cur = { k: k };
            var row = el("div", "ss-kv__row");
            row.setAttribute("data-index", String(index));
            var keyIn = document.createElement("input");
            keyIn.type = "text";
            keyIn.className = "ss-kv__key";
            keyIn.value = k;
            keyIn.spellcheck = false;
            keyIn.setAttribute("data-part", "key");
            keyIn.addEventListener("change", function () {
                var nk = keyIn.value.trim();
                var obj = current();
                if (nk === cur.k) { keyIn.value = cur.k; return; }
                if (!nk) {
                    keyIn.value = cur.k;
                    showError("A field needs a name. To drop it, use its remove button.");
                    return;
                }
                if (Object.prototype.hasOwnProperty.call(obj, nk)) {
                    keyIn.value = cur.k;
                    showError("There is already a field called “" + nk + "”.");
                    return;
                }
                var renamed = renameKey(obj, cur.k, nk);
                cur.k = nk;
                keyIn.value = nk;
                labelRow(row, nk, index);
                commit(renamed, false);
            });
            var type = typeOf(v);
            var typeSel = document.createElement("select");
            typeSel.className = "ss-kv__type";
            typeSel.setAttribute("data-part", "type");
            TYPES.concat(type === "json" ? [JSON_TYPE] : []).forEach(function (t) {
                var op = document.createElement("option");
                op.value = t.value;
                op.textContent = t.label;
                typeSel.appendChild(op);
            });
            typeSel.value = type;
            typeSel.addEventListener("change", function () {
                var obj = copyObject(current());
                obj[cur.k] = convert(obj[cur.k], typeSel.value);
                commit(obj, true);
            });
            var rm = el("button", "ss-icon-btn ss-kv__remove");
            rm.type = "button";
            rm.setAttribute("data-part", "remove");
            rm.innerHTML = window.SporeUI && window.SporeUI.icon ? window.SporeUI.icon("x") : "&times;";
            tip(rm, "Remove field");
            rm.addEventListener("click", function () {
                var obj = copyObject(current());
                delete obj[cur.k];
                commit(obj, true);
                /* Focus stays near: the row that moved up, else the one above, else Add field. */
                var rows = list.querySelectorAll(".ss-kv__row");
                var target = rows[Math.min(index, rows.length - 1)];
                var f = target ? target.querySelector("[data-part=remove]") : add;
                if (f) { f.focus(); }
            });
            row.appendChild(keyIn);
            row.appendChild(typeSel);
            row.appendChild(valueControl(cur, v, type));
            row.appendChild(rm);
            labelRow(row, k, index);
            return row;
        }

        function renderRows() {
            var active = document.activeElement;
            var focusIndex = -1;
            var focusPart = "";
            if (active && list.contains(active)) {
                var r = active.closest(".ss-kv__row");
                focusIndex = r ? parseInt(r.getAttribute("data-index"), 10) : -1;
                focusPart = active.getAttribute("data-part") || "";
            }
            list.innerHTML = "";
            var obj = current();
            var keys = Object.keys(obj);
            keys.forEach(function (k, i) { list.appendChild(buildRow(k, obj[k], i)); });
            empty.hidden = keys.length > 0;
            if (focusIndex >= 0) {
                var rows = list.querySelectorAll(".ss-kv__row");
                var row = rows[Math.min(focusIndex, rows.length - 1)];
                var f = row && row.querySelector("[data-part=" + (focusPart || "key") + "]");
                if (f) { f.focus(); }
            }
        }

        add.addEventListener("click", function () {
            var obj = copyObject(current());
            var k = freeKey(obj);
            obj[k] = "";
            commit(obj, true);
            var rows = list.querySelectorAll(".ss-kv__row");
            var keyIn = rows.length ? rows[rows.length - 1].querySelector("[data-part=key]") : null;
            if (keyIn) {
                keyIn.focus();
                if (keyIn.select) { keyIn.select(); }
            }
        });

        function setMode(json, focus) {
            jsonMode[opts.key] = !!json;
            mode.setAttribute("aria-pressed", json ? "true" : "false");
            mode.textContent = json ? "Edit as fields" : "Edit as JSON";
            mode.setAttribute("aria-controls", json ? (ta.id || "") : rowsView.id);
            rowsView.hidden = !!json;
            jsonRow.hidden = !json;
            if (jsonErr && !json) { jsonErr.hidden = true; }
            showError("");
            if (json) {
                ta.value = JSON.stringify(current(), null, 2);
                ta.removeAttribute("aria-invalid");
                if (jsonErr) { jsonErr.hidden = true; }
                if (focus) { ta.focus(); }
            } else {
                renderRows();
                if (focus) { mode.focus(); }
            }
        }

        mode.addEventListener("click", function () {
            var toJson = !jsonMode[opts.key];
            if (!toJson) {
                /* Leaving JSON: valid edits not yet applied are kept; invalid text is dropped. */
                var raw = ta.value.trim();
                var parsed;
                var ok = true;
                try { parsed = raw ? JSON.parse(raw) : {}; } catch (err) { ok = false; }
                if (ok && plainObject(parsed) && JSON.stringify(parsed) !== JSON.stringify(current())) {
                    opts.set(parsed);
                }
                ta.removeAttribute("aria-invalid");
            }
            setMode(toJson, true);
        });
        /* editor.js's blur handler saves valid JSON first; the rows follow it. */
        ta.addEventListener("blur", function () {
            if (ta.getAttribute("aria-invalid") !== "true") { renderRows(); }
        });
        ta.addEventListener("input", function () {
            var raw = ta.value.trim();
            try {
                var p = raw ? JSON.parse(raw) : {};
                if (plainObject(p) && jsonErr) {
                    jsonErr.hidden = true;
                    ta.removeAttribute("aria-invalid");
                }
            } catch (err) { /* reported on blur */ }
        });

        setMode(!!jsonMode[opts.key], false);
        return { node: wrap, refresh: renderRows, setMode: setMode };
    }

    window.SporeStudioSettings = {
        refresh: refresh,
        dataRows: dataRows,
        PRESETS: PRESETS,
        _typeOf: typeOf,
        _convert: convert,
        _sliderMax: sliderMax
    };

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", refresh);
    } else {
        refresh();
    }
})();
