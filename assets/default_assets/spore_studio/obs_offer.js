// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
/*
 * After the first save of a new template: a small bar that offers "Add to OBS" (obs_dialog.js). It
 * doesn't take focus or cover the canvas, comes once per template and not when OBS shows it already.
 *
 *   SporeObsOffer.created(name)                 a template was made here
 *   SporeObsOffer.wait()                        the next save is the app's own (a starter's blocks)
 *   SporeObsOffer.saved(name, open)             it was saved by the user; open() opens the dialog
 *   SporeObsOffer.renamed(from, to) / hide()
 */
(function () {
    "use strict";

    var fresh = {};
    var waiting = false;
    var bar = null;

    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) { node.className = cls; }
        if (text != null) { node.textContent = text; }
        return node;
    }

    function hide() {
        if (!bar) { return; }
        var had = bar.contains(document.activeElement);
        bar.remove();
        bar = null;
        var E = window.SporeStudioEditor;
        if (had && E && E.focusCanvas) { E.focusCanvas(); }
    }

    function show(name, open) {
        hide();
        var host = document.getElementById("ss-root") || document.body;
        bar = el("div", "ss-offer");
        bar.setAttribute("role", "region");
        bar.setAttribute("aria-label", "Add to OBS");
        var text = el("span", "ss-offer__text", "“" + name + "” is saved. Show it on stream?");
        text.setAttribute("role", "status");
        bar.appendChild(text);
        var add = el("button", "ss-btn ss-btn--sm ss-btn--primary", "Add to OBS");
        add.type = "button";
        add.addEventListener("click", function () { hide(); open(); });
        bar.appendChild(add);
        var close = el("button", "ss-btn ss-btn--sm ss-btn--ghost", "Not now");
        close.type = "button";
        close.addEventListener("click", hide);
        bar.appendChild(close);
        bar.addEventListener("keydown", function (ev) { if (ev.key === "Escape") { ev.stopPropagation(); hide(); } });
        host.appendChild(bar);
    }

    function saved(name, open) {
        if (waiting || !fresh[name]) { waiting = false; return Promise.resolve(false); }
        delete fresh[name];
        /* A guide ends with its own OBS step. */
        var G = window.SporeGuideRunner;
        if (G && G.running && G.running()) { return Promise.resolve(false); }
        return fetch("/api/spore-studio/obs-link?name=" + encodeURIComponent(name)).then(function (res) {
            return res.ok ? res.json() : null;      // refused on another computer: there is nothing to offer there
        }).then(function (status) {
            var E = window.SporeStudioEditor;
            var model = E && E.model && E.model();
            if (!status || status.open || (status.in_scenes || []).length || !model || model.template_name !== name) { return false; }
            show(name, open);
            return true;
        }).catch(function () { return false; });
    }

    window.SporeObsOffer = {
        created: function (name) { fresh[name] = true; },
        wait: function () { waiting = true; },
        renamed: function (from, to) { if (fresh[from]) { delete fresh[from]; fresh[to] = true; } },
        saved: saved,
        hide: hide
    };
})();
