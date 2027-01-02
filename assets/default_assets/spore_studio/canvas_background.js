// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
/*
 * What stands behind the canvas and Preview: the checkerboard, dark, light, a picture of your own or
 * what OBS shows now, to see if an overlay reads well on it. Only in this editor: nothing of it is in
 * the template (modules/spore_studio/canvas_background.py).
 *
 *   SporeCanvasBackground.init()            wires the two Background buttons and brings back the last choice
 *   SporeCanvasBackground.previewOpened()   a new picture of OBS when that is the background
 */
(function () {
    "use strict";

    var KEY = "mycelian-spore-backdrop";
    var PICTURE = "/api/spore-studio/backdrop/picture";
    var OBS = "/api/spore-studio/backdrop/obs";
    var PLACES = ["ss-stage", "ss-preview-viewport"];
    var BUTTONS = ["ss-zoom-background", "ss-preview-background"];
    var NAMES = { none: "Checkerboard", dark: "Dark", light: "Light", picture: "Your picture", obs: "Current OBS scene" };

    var shown = "none";
    var blob = "";        // address of the picture that shows
    var asked = 0;
    var input = null;

    function editor() { return window.SporeStudioEditor; }
    function kept() { var v = editor() && editor().pref ? editor().pref(KEY) : ""; return NAMES[v] ? v : "none"; }

    function paint(mode, address) {
        if (blob && blob !== address) { URL.revokeObjectURL(blob); }
        blob = address || "";
        shown = mode;
        PLACES.forEach(function (id) {
            var node = document.getElementById(id);
            if (!node) { return; }
            if (mode === "none") { node.removeAttribute("data-backdrop"); }
            else { node.setAttribute("data-backdrop", address ? "image" : mode); }
            if (address) { node.style.setProperty("--ss-backdrop", 'url("' + address + '")'); }
            else { node.style.removeProperty("--ss-backdrop"); }
        });
        BUTTONS.forEach(function (id) {
            var btn = document.getElementById(id);
            if (!btn) { return; }
            btn.classList.toggle("is-on", mode !== "none");
            btn.setAttribute("aria-label", "Background: " + NAMES[mode]);
        });
    }

    function read(address) {
        return fetch(address, { cache: "no-store" }).then(function (res) {
            if (res.ok) { return res.blob(); }
            return res.json().catch(function () { return {}; }).then(function (data) {
                throw Object.assign(new Error("HTTP " + res.status), { shown: data && data.error, status: res.status });
            });
        });
    }

    /* quiet: at start and when Preview opens, nobody asked for a message. Resolves to whether it shows. */
    function use(mode, quiet) {
        var mine = ++asked;
        if (mode !== "picture" && mode !== "obs") {
            paint(mode);
            if (!quiet) { editor().pref(KEY, mode); }
            return Promise.resolve(true);
        }
        return read(mode === "obs" ? OBS : PICTURE).then(function (picture) {
            if (mine !== asked) { return false; }
            paint(mode, URL.createObjectURL(picture));
            if (!quiet) { editor().pref(KEY, mode); }
            return true;
        }).catch(function (err) {
            if (quiet || mine !== asked) { return false; }
            if (mode === "picture" && err && err.status === 404) { choose(); return false; }
            editor().notify({
                type: "warning",
                title: mode === "obs" ? "Couldn't get a picture of your OBS scene" : "Couldn't load your picture",
                message: (err && err.shown) || "Spore Studio couldn't reach Mycelian."
            });
            return false;
        });
    }

    function choose() {
        if (!input) {
            input = document.createElement("input");
            input.type = "file";
            input.accept = ".png,.jpg,.jpeg,.webp,.gif,.bmp";
            input.hidden = true;
            input.addEventListener("change", function () {
                var file = input.files && input.files[0];
                if (file) { send(file); }
                input.value = "";
            });
            document.body.appendChild(input);
        }
        input.click();
    }

    function send(file) {
        var body = new FormData();
        body.append("file", file, file.name);
        return fetch(PICTURE, { method: "POST", body: body }).then(function (res) {
            return res.json().catch(function () { return {}; }).then(function (data) {
                if (!res.ok) { throw Object.assign(new Error("HTTP " + res.status), { shown: data && data.error }); }
                return use("picture");
            });
        }).catch(function (err) {
            editor().notify({
                type: "error", title: "Couldn't use “" + file.name + "” as the background",
                message: (err && err.shown) || "Spore Studio couldn't reach Mycelian."
            });
        });
    }

    function open(btn) {
        function item(mode, icon, description) {
            return { label: NAMES[mode], icon: icon, checked: shown === mode, description: description, onSelect: function () { use(mode); } };
        }
        window.SporeStudioShell.menu(btn, [
            { note: "Behind the canvas and Preview, only for you. It isn't saved in the overlay." },
            item("none", "frame"), item("dark", "moon"), item("light", "sun"),
            item("picture", "image", "Such as a screenshot of your game"),
            item("obs", "scenes", shown === "obs" ? "Click for a new picture" : "A picture of what OBS shows now"),
            "-",
            { label: "Choose a picture…", icon: "upload", onSelect: choose }
        ], { label: "Background" });
    }

    function init() {
        BUTTONS.forEach(function (id) {
            var btn = document.getElementById(id);
            if (!btn) { return; }
            btn.setAttribute("aria-haspopup", "menu");
            btn.addEventListener("click", function () {
                /* The press that closed the menu doesn't open it again. */
                if (Date.now() - (btn.__ssMenuClosedAt || 0) < 400) { return; }
                open(btn);
            });
        });
        paint("none");
        if (kept() !== "none") { use(kept(), true); }
    }

    function previewOpened() {
        if (shown === "obs" || (shown === "none" && kept() === "obs")) { use("obs", true); }
    }

    window.SporeCanvasBackground = { init: init, use: use, send: send, previewOpened: previewOpened, shown: function () { return shown; } };
})();
