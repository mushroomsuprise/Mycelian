// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
/*
 * Template settings → Earlier versions: the layouts that saves replaced, each with a small drawing,
 * when it was saved and what is different now. Restore puts one in the editor as unsaved work, so
 * nothing changes on stream until Save, and Undo goes back (modules/spore_studio/earlier_versions.py).
 *
 *   SporeEarlierVersions.render(host)   host: the section's list in editor.html
 */
(function () {
    "use strict";

    var turn = 0;

    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) { node.className = cls; }
        if (text != null) { node.textContent = text; }
        return node;
    }
    function editor() { return window.SporeStudioEditor; }
    function url(name, id) { return "/api/spore-studio/versions/" + encodeURIComponent(name) + (id ? "/" + encodeURIComponent(id) : ""); }

    function get(address) {
        return fetch(address).then(function (res) {
            if (!res.ok) { throw Object.assign(new Error("HTTP " + res.status), { status: res.status }); }
            return res.json();
        });
    }

    function count(n, one, many) { return n + " " + (n === 1 ? one : many); }

    /* "3 blocks changed, 1 added since then" */
    function difference(row) {
        var parts = [];
        if (row.changed.length) { parts.push(count(row.changed.length, "block", "blocks") + " changed"); }
        if (row.added.length) { parts.push(row.added.length + " added"); }
        if (row.removed.length) { parts.push(row.removed.length + " deleted"); }
        return parts.length ? "Since then: " + parts.join(", ") : "Same blocks as the saved template";
    }

    function drawing(model) {
        var H = window.SporeStudioHome;
        var d = model.design || {};
        try {
            return H && H._internals.buildMini({ w: Number(d.width) || 0, h: Number(d.height) || 0, elements: model.elements || [] });
        } catch (err) { return null; }
    }

    function fillThumb(thumb, model) {
        var mini = drawing(model);
        if (!mini) { return; }
        thumb.textContent = "";
        thumb.appendChild(mini);
        window.SporeStudioHome._internals.fitMini(thumb);
    }

    function restore(name, row) {
        var E = editor();
        return get(url(name, row.id)).then(function (found) {
            if (!E.model() || E.model().template_name !== name) { return; }
            E.putLayout(found.model);
            var missing = found.missing || [];
            E.notify({
                type: missing.length ? "warning" : "success",
                title: "The version from " + window.SporeUI.when(row.saved_at) + " is in the editor",
                message: "Click Save to keep it, or Undo to go back." +
                    (missing.length ? " It uses media that is gone: " + missing.join(", ") + "." : ""),
                hint: missing.length ? "Add those files again in Media, with the same names." : ""
            });
        }).catch(function (err) {
            E.notify({
                type: "error", title: "Couldn't restore that version",
                message: err && err.status === 404 ? "It isn't kept any more." : "Spore Studio couldn't reach Mycelian.",
                hint: "Close Template settings and open it again to see what there is."
            });
        });
    }

    function buildRow(name, row) {
        var UI = window.SporeUI;
        var when = UI.when(row.saved_at);
        var item = el("li", "ss-ver");
        item.setAttribute("data-version", row.id);
        var thumb = el("span", "ss-ver__thumb");
        thumb.setAttribute("aria-hidden", "true");
        item.appendChild(thumb);
        var text = el("div", "ss-ver__text");
        text.appendChild(el("b", "", when.charAt(0).toUpperCase() + when.slice(1)));
        text.appendChild(el("small", "", (row.kind === "unsaved" ? "Unsaved work that wasn't restored · " : "") +
            count(row.blocks, "block", "blocks") + (row.width ? " · " + row.width + "×" + row.height : "")));
        text.appendChild(el("small", "", difference(row)));
        item.appendChild(text);
        var btn = el("button", "ss-btn ss-btn--sm");
        btn.type = "button";
        btn.innerHTML = UI.icon("undo") + "<span>Restore</span>";
        btn.setAttribute("aria-label", "Restore the version from " + when);
        btn.title = "Put this version in the editor. Nothing is saved until you click Save.";
        btn.addEventListener("click", function () {
            btn.disabled = true;
            restore(name, row).then(function () { btn.disabled = false; btn.focus(); });
        });
        item.appendChild(btn);
        return item;
    }

    /* The drawings need each version's whole layout: read one after another, when the row is in view. */
    function drawLater(host, name, mine) {
        var rows = Array.prototype.slice.call(host.querySelectorAll(".ss-ver"));
        (function next() {
            var item = rows.shift();
            if (!item || mine !== turn) { return; }
            get(url(name, item.getAttribute("data-version"))).then(function (found) {
                if (mine === turn) { fillThumb(item.querySelector(".ss-ver__thumb"), found.model); }
            }).catch(function () { /* the row works without a drawing */ }).then(next);
        })();
    }

    function render(host) {
        var mine = ++turn;
        var E = editor();
        var model = E && E.model();
        if (!host || !model) { return Promise.resolve(); }
        var UI = window.SporeUI;
        var name = model.template_name;
        function say(icon, title, text) {
            host.textContent = "";
            host.appendChild(UI.emptyCard(icon, title, text));
        }
        if (model.legacy) {
            say("clock", "Not for legacy templates", "Earlier versions are kept for templates made in Spore Studio.");
            return Promise.resolve();
        }
        if (host.getAttribute("data-name") !== name) { host.textContent = ""; }
        host.setAttribute("data-name", name);
        host.setAttribute("aria-busy", "true");
        return get(url(name)).then(function (data) {
            if (mine !== turn) { return; }
            var rows = data.versions || [];
            if (!rows.length) {
                say("clock", "No earlier versions yet", "From the second save on, the version before each save is kept here.");
                return;
            }
            host.textContent = "";
            var list = el("ul", "ss-vers");
            rows.forEach(function (row) { list.appendChild(buildRow(name, row)); });
            host.appendChild(list);
            drawLater(host, name, mine);
        }).catch(function () {
            if (mine === turn) { say("alert", "Couldn't load the earlier versions", "Make sure Mycelian is running, then open this page again."); }
        }).then(function () { if (mine === turn) { host.removeAttribute("aria-busy"); } });
    }

    window.SporeEarlierVersions = { render: render, difference: difference };
})();
