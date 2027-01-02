/*
 * "Your scenes" on the home screen ("All templates"): one card per scene with a small drawing of
 * its boxes; open, duplicate or delete it. studio_home.js puts the section on its page and passes
 * on the filter; container_editor.js (MycelianContainerEditor) does the work.
 */
(function () {
    "use strict";

    var state = { section: null, grid: null, list: [], query: "", sort: "name", failed: false, asked: 0 };

    function shell() { return window.SporeStudioShell; }
    function scenes() { return window.MycelianContainerEditor; }
    function icon(name) { return window.SporeUI ? window.SporeUI.icon(name) : ""; }
    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) { node.className = cls; }
        if (text != null) { node.textContent = text; }
        return node;
    }
    function button(cls, html, label) {
        var btn = el("button", cls);
        btn.type = "button";
        btn.innerHTML = html;
        if (label) { btn.setAttribute("aria-label", label); }
        return btn;
    }
    function inScenes() {
        var root = document.getElementById("ss-root");
        return !!(root && root.classList.contains("ss-root--containers"));
    }
    function isOpen(route) {
        var C = scenes();
        return !!(inScenes() && C && C.currentRoute && C.currentRoute() === route);
    }

    /* The scene and its boxes, back to front; SVG fits it into the card. Numbers only. */
    function drawing(scene) {
        var w = Number(scene.width) || 1920;
        var h = Number(scene.height) || 1080;
        var boxes = (scene.boxes || []).filter(function (box) { return box.visible; }).map(function (box) {
            return '<rect class="ss-hm-scene__box" x="' + Number(box.x) + '" y="' + Number(box.y) + '" width="' + Number(box.w) +
                '" height="' + Number(box.h) + '" rx="' + w / 120 + '"/>';
        }).join("");
        // The inner svg cuts off what is outside the scene.
        return '<svg class="ss-hm-scene__draw" viewBox="0 0 ' + w + " " + h + '" aria-hidden="true">' +
            '<svg width="' + w + '" height="' + h + '"><rect class="ss-hm-scene__page" width="' + w + '" height="' + h + '"/>' +
            boxes + "</svg></svg>";
    }

    function about(scene) {
        var n = scene.template_count || 0;
        return "Scene · " + scene.width + "×" + scene.height + " · " + n + (n === 1 ? " box" : " boxes");
    }

    function open(route) {
        var C = scenes();
        if (!C) { return; }
        if (isOpen(route)) { shell().hideHome(); return; }
        // Going into Scenes takes the home screen away by itself (studio_home.js).
        if (!inScenes()) { C.setMode("containers", route); return; }
        // It can be gone by now (deleted in another window): then the list says so.
        C.openScene(route).then(function (opened) { if (opened) { shell().hideHome(); } }, refresh);
    }

    function menu(anchor, scene) {
        var S = shell();
        if (!S || !S.menu) { return; }
        /* The press that started this click already closed the menu (shared menu's mousedown). */
        if (anchor.__ssMenuClosedAt && Date.now() - anchor.__ssMenuClosedAt < 400) { return; }
        S.menu(anchor, [
            { label: isOpen(scene.route) ? "Back to editing" : "Open", icon: "scenes", onSelect: function () { open(scene.route); } },
            { label: "Duplicate…", icon: "copy", onSelect: function () { scenes().duplicateScene(scene.route, scene.name); } },
            "-",
            { label: "Delete…", icon: "trash", danger: true, onSelect: function () { scenes().deleteScene(scene.route); } }
        ], { align: "end", label: "Actions for " + scene.name });
    }

    function card(scene) {
        var now = isOpen(scene.route);
        var node = el("div", "ss-hm-scene" + (now ? " is-current" : ""));
        node.setAttribute("role", "listitem");
        node.setAttribute("data-route", scene.route);
        var main = button("ss-hm-card__open", "");
        var thumb = el("span", "ss-hm-card__thumb");
        thumb.innerHTML = drawing(scene);
        main.appendChild(thumb);
        var meta = el("span", "ss-hm-card__meta");
        meta.appendChild(el("b", "ss-hm-card__name", scene.name));
        meta.appendChild(el("small", "ss-hm-card__sub", about(scene)));
        main.appendChild(meta);
        main.setAttribute("aria-label", "Open the scene " + scene.name + " (" + about(scene) + ")" +
            (now ? ", open now" : "") + (scene.enabled ? "" : ", off"));
        main.addEventListener("click", function () { open(scene.route); });
        node.appendChild(main);
        if (now || !scene.enabled) { node.appendChild(el("span", "ss-hm-card__badge" + (now ? "" : " is-off"), now ? "Open now" : "Off")); }
        var more = button("ss-hm-card__more", icon("dots"), "More actions for " + scene.name);
        more.setAttribute("aria-haspopup", "menu");
        more.setAttribute("aria-expanded", "false");
        more.setAttribute("data-ss-tip", "Open, duplicate or delete");
        more.addEventListener("click", function () { menu(more, scene); });
        node.appendChild(more);
        return node;
    }

    function matches(scene) {
        var hay = (scene.name + " " + scene.route + " scene " + (scene.templates || []).join(" ")).toLowerCase();
        return state.query.toLowerCase().split(/\s+/).filter(Boolean).every(function (word) { return hay.indexOf(word) >= 0; });
    }

    function paint() {
        if (!state.section) { return; }
        var shown = state.list.filter(matches).sort(function (a, b) {
            return (state.sort === "edited" ? (Number(b.edited) || 0) - (Number(a.edited) || 0) : 0) ||
                String(a.name).localeCompare(String(b.name), undefined, { sensitivity: "base", numeric: true });
        });
        state.section.hidden = !state.failed && !shown.length;
        state.section.querySelector(".ss-hm__count").textContent = String(state.list.length);
        /* A card that had the focus (its ⋯ menu, a deleted scene) hands it to the one in its place. */
        var active = document.activeElement;
        var nodes = Array.prototype.slice.call(state.grid.querySelectorAll(".ss-hm-card__open, .ss-hm-card__more"));
        var at = nodes.indexOf(active);
        state.grid.textContent = "";
        shown.forEach(function (scene) { state.grid.appendChild(card(scene)); });
        if (at >= 0) {
            nodes = state.grid.querySelectorAll(".ss-hm-card__open, .ss-hm-card__more");
            var next = nodes[Math.min(at, nodes.length - 1)] || document.querySelector(".ss-hm [data-hm='filter']");
            if (next) { next.focus(); }
        }
        var note = state.section.querySelector(".ss-hm__empty");
        note.hidden = !state.failed;
    }

    /* Read the list again; the cards on show stay until the answer is there. */
    function refresh() {
        var turn = ++state.asked;
        return fetch("/api/spore-studio/containers").then(function (r) {
            if (!r.ok) { throw new Error("HTTP " + r.status); }
            return r.json();
        }).then(function (data) {
            if (turn !== state.asked) { return; }
            state.failed = false;
            state.list = ((data && data.containers) || []).slice();
            paint();
        }).catch(function () {
            if (turn !== state.asked) { return; }
            state.failed = true;
            paint();
        });
    }

    /* The section for the home screen; ``onKey`` moves between cards with the arrow keys. */
    function section(onKey) {
        var sec = el("section", "ss-hm__section");
        sec.hidden = true;
        sec.setAttribute("aria-labelledby", "ss-hm-scenes-title");
        var bar = el("div", "ss-hm__bar");
        var title = el("h2", "ss-hm__h2");
        title.id = "ss-hm-scenes-title";
        title.appendChild(document.createTextNode("Your scenes "));
        title.appendChild(el("span", "ss-hm__count", "0"));
        bar.appendChild(title);
        bar.appendChild(el("span", "ss-hm__spacer"));
        var add = button("ss-btn ss-btn--sm", icon("plus") + "<span>New scene</span>");
        add.addEventListener("click", function () {
            var C = scenes();
            if (C) { C.setMode("containers").then(function () { shell().hideHome(); C.newScene(); }); }
        });
        bar.appendChild(add);
        sec.appendChild(bar);
        var grid = el("div", "ss-hm__grid");
        grid.setAttribute("role", "list");
        if (onKey) { grid.addEventListener("keydown", onKey); }
        sec.appendChild(grid);
        var note = el("div", "ss-hm__empty");
        note.hidden = true;
        note.appendChild(el("b", "", "Couldn't load your scenes"));
        var again = button("ss-btn ss-btn--ghost", "<span>Try again</span>");
        again.addEventListener("click", refresh);
        note.appendChild(again);
        sec.appendChild(note);
        state.section = sec;
        state.grid = grid;
        paint();
        return sec;
    }

    document.addEventListener("spore-studio:scenes-changed", function () {
        var S = shell();
        if (S && S.homeVisible && S.homeVisible()) { refresh(); }
    });

    window.SporeHomeScenes = {
        section: section,
        refresh: refresh,
        /* ``sort``: "name" or "edited". */
        filter: function (query, sort) { state.query = String(query || ""); state.sort = sort || state.sort; paint(); }
    };
})();
