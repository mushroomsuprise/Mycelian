// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
/*
 * Spore Studio keeps unsaved work: a few seconds after the last change the open template (or scene)
 * is sent to the server (modules/spore_studio/unsaved_work.py). After a crash or a power cut, opening
 * it again asks whether to put that work back. A save, or discarding the changes, drops it.
 *
 *   var work = SporeUnsavedWork.track("template", { name, model, revision, put, busy });
 *   work.changed()          there are unsaved changes
 *   work.clean()            saved, undone or discarded; resolves when the copy is gone
 *   work.offer()            something was opened: ask when there is unsaved work for it
 *   work.renamed(from, to)  the open one has another name
 *
 * name(), model() and revision() say what is open; put(model) puts unsaved work in the editor as an
 * edit Undo takes back; busy() is true while the open one has changes of its own.
 */
(function () {
    "use strict";

    var API = "/api/spore-studio/draft/";
    var QUIET_MS = 3000;        // after the last change
    var LONGEST_MS = 20000;     // while changes keep coming

    /* This window, so another one that saves doesn't drop what is unsaved here. */
    var OWNER = "w" + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);

    function post(url, body) {
        return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    }

    var trackers = [];

    function track(kind, page) {
        var timer = null;
        var firstAt = 0;
        var written = "";       // the name this window's unsaved work is kept under
        var declined = {};      // {name: time of the work the user didn't want now}
        var told = false;
        // One request at a time and in order: dropping it after a save is always the last word.
        var line = Promise.resolve();

        function url(name) { return API + kind + "/" + encodeURIComponent(name); }

        function queue(job) {
            line = line.then(job).catch(function (err) { console.warn("Unsaved work wasn't kept", err); });
            return line;
        }

        function send() {
            clearTimeout(timer);
            timer = null;
            firstAt = 0;
            queue(function () {
                // Read when it is sent, not when it was asked for.
                var name = page.name();
                var model = page.model();
                if (!name || !model || !page.busy()) { return null; }
                written = name;
                return post(url(name), {
                    model: model, owner: OWNER, loaded_revision: page.revision ? page.revision() : "", keep_other: name in declined
                }).then(function (res) {
                    if (res.ok) { delete declined[name]; return; }
                    if (res.status === 413 && !told && window.sporeNotify) {
                        told = true;
                        window.sporeNotify({
                            type: "warning", title: "Unsaved changes to “" + name + "” aren't kept",
                            message: "This one is too large to keep a copy of while you work.", hint: "Save now and then.",
                            dedupe: "unsaved_too_large"
                        });
                    }
                });
            });
        }

        function changed() {
            var now = Date.now();
            if (!firstAt) { firstAt = now; }
            clearTimeout(timer);
            timer = setTimeout(send, Math.max(0, Math.min(QUIET_MS, firstAt + LONGEST_MS - now)));
        }

        function clean() {
            clearTimeout(timer);
            timer = null;
            firstAt = 0;
            return queue(function () {
                var name = written;
                written = "";
                return name ? post(url(name) + "/drop", { owner: OWNER }) : null;
            });
        }

        function ask(name, draft, now) {
            var UI = window.SporeUI;
            var fresh = draft.owner !== OWNER && now - draft.saved_at < 60;
            return UI.confirm({
                icon: "undo",
                title: "Restore unsaved changes?",
                message: "“" + (page.title ? page.title() : name) + "” has changes that were never saved, from " + UI.when(draft.saved_at) + "." +
                    (fresh ? " If it is open in another window too, choose Not now." : ""),
                detail: draft.older
                    ? "It was saved again after these changes were started" + (draft.file_saved_at ? ", " + UI.when(draft.file_saved_at) : "") +
                        ". Restoring shows the older work without what that save changed. Nothing is saved until you click Save, and Undo goes back."
                    : "",
                cancel: "Not now",
                alt: "Discard them",
                ok: "Restore"
            });
        }

        /* Resolves true when unsaved work was put back. */
        function offer() {
            var name = page.name();
            if (!name) { return Promise.resolve(false); }
            var found = null;
            return queue(function () {
                if (page.name() !== name) { return null; }
                return fetch(url(name) + "?revision=" + encodeURIComponent(page.revision ? page.revision() : ""))
                    .then(function (res) { return res.ok ? res.json() : null; })
                    .then(function (data) { found = data && data.draft && data.draft.model ? data : null; });
            }).then(function () {
                if (!found || page.name() !== name) { return false; }
                var draft = found.draft;
                if (draft.owner === OWNER && page.busy()) { return false; }
                if (page.busy() || declined[name] === draft.saved_at) {
                    declined[name] = draft.saved_at;    // kept as an earlier version once there is newer work
                    return false;
                }
                return ask(name, draft, found.now || Date.now() / 1000).then(function (answer) {
                    if (page.name() !== name) { return false; }
                    if (answer === true) {
                        delete declined[name];
                        page.put(draft.model);
                        send();     // it is this window's work now
                        return true;
                    }
                    if (answer === "alt") {
                        delete declined[name];
                        queue(function () { return post(url(name) + "/drop", {}); });
                        return false;
                    }
                    declined[name] = draft.saved_at;
                    return false;
                });
            });
        }

        function renamed(from, to) {
            queue(function () {
                if (written === from) { written = to; }
                if (from in declined) { declined[to] = declined[from]; delete declined[from]; }
            });
        }

        trackers.push(clean);
        return { changed: changed, clean: clean, offer: offer, renamed: renamed };
    }

    /* The user discards everything and the page goes away. Resolves when it is dropped, at the latest after a second. */
    function dropAll() {
        return Promise.race([
            Promise.all(trackers.map(function (clean) { return clean(); })),
            new Promise(function (resolve) { setTimeout(resolve, 1000); })
        ]);
    }

    window.SporeUnsavedWork = { owner: OWNER, track: track, dropAll: dropAll, QUIET_MS: QUIET_MS, LONGEST_MS: LONGEST_MS };
})();
