// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
/*
 * "Bin" at the bottom of the home screen ("All templates"): deleted templates and scenes with Restore
 * and Delete for good (modules/spore_studio/template_bin.py). Hidden while it is empty.
 *
 *   SporeHomeBin.section()   the section for studio_home.js
 *   SporeHomeBin.refresh()   read it again
 */
(function () {
    "use strict";

    var state = { section: null, list: null, asked: 0, busy: false };

    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) { node.className = cls; }
        if (text != null) { node.textContent = text; }
        return node;
    }
    function button(cls, iconName, label) {
        var btn = el("button", cls);
        btn.type = "button";
        btn.innerHTML = window.SporeUI.icon(iconName);
        btn.appendChild(el("span", "", label));
        return btn;
    }
    function notify(opts) { if (window.sporeNotify) { window.sporeNotify(opts); } }

    function size(bytes) {
        bytes = Number(bytes) || 0;
        if (bytes < 1024 * 1024) { return Math.max(1, Math.round(bytes / 1024)) + " KB"; }
        return (bytes / 1024 / 1024).toFixed(bytes < 10 * 1024 * 1024 ? 1 : 0) + " MB";
    }

    function about(item) {
        return [item.kind === "scene" ? "Scene" : (item.legacy ? "Legacy" : "Template"),
            "deleted " + window.SporeUI.when(item.deleted_at), size(item.size),
            item.days_left === 1 ? "gone for good tomorrow" : "gone for good in " + item.days_left + " days"].join(" · ");
    }

    function post(what, body) {
        return fetch("/api/spore-studio/bin/" + what, {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
        }).then(function (res) {
            return res.json().catch(function () { return {}; }).then(function (data) {
                if (!res.ok) { throw new Error(data.error || "Something went wrong."); }
                return data;
            });
        });
    }

    function listsChanged(item) {
        if (item.kind === "scene") { document.dispatchEvent(new CustomEvent("spore-studio:scenes-changed")); return null; }
        var E = window.SporeStudioEditor;
        return E && E.refreshTemplates ? E.refreshTemplates() : null;
    }

    /* One thing at a time; ``after`` runs when it worked. */
    function act(what, body, title, after) {
        if (state.busy) { return Promise.resolve(); }
        state.busy = true;
        return post(what, body).then(after, function (err) {
            notify({ type: "error", title: title, message: err && err.message && err.message !== "Failed to fetch"
                ? err.message : "Spore Studio couldn't reach Mycelian.", hint: "Try again in a moment." });
        }).then(function () { state.busy = false; return refresh(); });
    }

    function restore(item) {
        return act("restore", { id: item.id }, "Couldn't restore “" + item.name + "”", function (done) {
            var other = item.kind === "scene" ? done.route !== done.was : done.name !== done.was;
            notify({
                type: done.counters ? "success" : "warning",
                title: "Restored “" + item.name + "”",
                message: (other ? "That name is taken now, so it came back as “" + (item.kind === "scene" ? "/" + done.route : done.name) + "”." : "") +
                    (done.counters ? "" : " Its saved counters couldn't be put back.")
            });
            return listsChanged(item);
        });
    }

    function forGood(item) {
        return window.SporeUI.confirm({
            danger: true,
            title: "Delete “" + item.name + "” for good?",
            message: item.kind === "scene" ? "This can't be undone." : "Its media and earlier versions go too. This can't be undone.",
            ok: "Delete for good"
        }).then(function (ok) { return ok ? act("delete", { id: item.id }, "Couldn't delete “" + item.name + "”", function () {}) : null; });
    }

    function empty() {
        return window.SporeUI.confirm({
            danger: true,
            title: "Empty the bin?",
            message: "Everything in it is deleted for good, with its media. This can't be undone.",
            ok: "Empty the bin"
        }).then(function (ok) { return ok ? act("delete", { all: true }, "Couldn't empty the bin", function () {}) : null; });
    }

    function row(item) {
        var node = el("li", "ss-bin__row");
        var mark = el("span", "ss-bin__icon");
        mark.innerHTML = window.SporeUI.icon(item.kind === "scene" ? "scenes" : "file");
        node.appendChild(mark);
        var text = el("div", "ss-bin__text");
        text.appendChild(el("b", "", item.name));
        text.appendChild(el("small", "", about(item)));
        node.appendChild(text);
        var back = button("ss-btn ss-btn--sm", "undo", "Restore");
        back.setAttribute("aria-label", "Restore " + item.name);
        back.addEventListener("click", function () { restore(item); });
        node.appendChild(back);
        var gone = button("ss-btn ss-btn--sm ss-btn--ghost", "trash", "Delete for good");
        gone.setAttribute("aria-label", "Delete " + item.name + " for good");
        gone.addEventListener("click", function () { forGood(item); });
        node.appendChild(gone);
        return node;
    }

    function paint(items) {
        var list = state.list;
        if (!list) { return; }
        /* The button that was used goes with its row: focus moves to the one in its place. */
        var buttons = Array.prototype.slice.call(list.querySelectorAll("button"));
        var at = buttons.indexOf(document.activeElement);
        list.textContent = "";
        items.forEach(function (item) { list.appendChild(row(item)); });
        state.section.hidden = !items.length;
        state.section.querySelector(".ss-hm__count").textContent = String(items.length);
        if (at >= 0) {
            buttons = list.querySelectorAll("button");
            var next = buttons[Math.min(at, buttons.length - 1)] || document.querySelector(".ss-hm [data-hm='filter']");
            if (next) { next.focus(); }
        }
    }

    function refresh() {
        if (!state.section) { return Promise.resolve(); }
        var turn = ++state.asked;
        return fetch("/api/spore-studio/bin").then(function (res) { return res.ok ? res.json() : null; }).then(function (data) {
            if (turn === state.asked && data) { paint(data.items || []); }
        }).catch(function () { /* the rest of the page says when Mycelian is away */ });
    }

    function section() {
        var sec = el("section", "ss-hm__section ss-bin");
        sec.hidden = true;
        sec.setAttribute("aria-labelledby", "ss-hm-bin-title");
        var bar = el("div", "ss-hm__bar");
        var title = el("h2", "ss-hm__h2");
        title.id = "ss-hm-bin-title";
        title.appendChild(document.createTextNode("Bin "));
        title.appendChild(el("span", "ss-hm__count", "0"));
        bar.appendChild(title);
        bar.appendChild(el("span", "ss-hm__sort", "Deleted templates and scenes stay here for 30 days"));
        bar.appendChild(el("span", "ss-hm__spacer"));
        var all = button("ss-btn ss-btn--sm", "trash", "Empty the bin");
        all.addEventListener("click", empty);
        bar.appendChild(all);
        sec.appendChild(bar);
        state.list = el("ul", "ss-bin__list");
        sec.appendChild(state.list);
        state.section = sec;
        return sec;
    }

    window.SporeHomeBin = { section: section, refresh: refresh };
})();
