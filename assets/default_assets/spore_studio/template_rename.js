// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
/*
 * Rename a template inside Spore Studio: the same rename as in Source Settings, so its media, scenes,
 * connectors, alerts and other templates follow, and unsaved changes in the editor come along.
 * Afterwards it offers to change the address in OBS.
 *
 *   SporeTemplateRename.open({ name, hasKeys, problem: function (name), renamed: function (from, to) })
 *                                            a promise: the new name, "" when nothing was renamed
 */
(function () {
    "use strict";

    var seq = 0;
    var busy = false;

    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) { node.className = cls; }
        if (text != null) { node.textContent = text; }
        return node;
    }

    function post(url, body) {
        return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
            .then(function (res) {
                return res.json().catch(function () { return {}; }).then(function (data) {
                    if (!res.ok) { throw Object.assign(new Error((data && data.error) || "HTTP " + res.status), { shown: res.status < 500 && data && data.error, details: data && data.details }); }
                    return data;
                });
            });
    }

    function notify(opts) { if (window.sporeNotify) { window.sporeNotify(opts); } }

    /* Why a name can't be used, "" when it can. The server has the last word. */
    function problem(name, opts) {
        name = name.trim();
        if (!name) { return "Enter the new name."; }
        if (name === opts.name) { return "This is its name now."; }
        return opts.problem ? opts.problem(name) : "";
    }

    /* OBS still opens the old address: change it there too, when the user wants that. */
    function followInObs(from, to) {
        function ask(apply) { return post("/api/spore-studio/obs-link", { op: "move", from: from, name: to, apply: apply }); }
        function byHand() {
            notify({
                type: "info",
                title: "The overlay's address is now /" + to,
                message: "If OBS shows it, open its browser source there and change the address to " +
                    location.origin + "/" + encodeURIComponent(to) + ".",
                dedupe: "template_obs_address"
            });
        }
        return ask(false).then(function (found) {
            if (!found.connected) { byHand(); return null; }
            var names = (found.sources || []).map(function (name) { return "“" + name + "”"; });
            if (!names.length) { return null; }
            return window.SporeUI.confirm({
                icon: "link",
                title: "Change the address in OBS too?",
                message: "In OBS, " + names.join(", ") + " still " + (names.length > 1 ? "open" : "opens") + " the old address /" + from +
                    ", which shows nothing now. Change it to /" + to + "?",
                ok: "Change it in OBS",
                cancel: "Not now"
            }).then(function (ok) {
                return ok ? ask(true).then(function () { notify({ type: "success", title: "OBS opens /" + to + " now" }); }) : null;
            });
        }).catch(byHand);
    }

    function open(opts) {
        var UI = window.SporeUI;
        if (busy || !UI || !opts || !opts.name) { return Promise.resolve(""); }
        busy = true;
        var old = opts.name;
        return new Promise(function (resolve) {
            var frame = UI.modalFrame({ icon: "type", title: "Rename “" + old + "”",
                sub: "Scenes, connectors, alerts and other templates that use it follow. Unsaved changes come along." });
            var id = "ss-rename-" + (seq += 1);
            var row = el("div", "ss-form-row");
            var label = el("label", "", "New name");
            label.setAttribute("for", id);
            var input = el("input");
            input.type = "text";
            input.id = id;
            input.value = old;
            input.maxLength = 80;
            input.spellcheck = false;
            input.setAttribute("autocomplete", "off");
            input.setAttribute("aria-describedby", id + "-why " + id + "-url");
            row.appendChild(label);
            row.appendChild(input);
            var why = el("p", "ss-field-error");
            why.id = id + "-why";
            why.setAttribute("role", "alert");
            var url = el("p", "ss-gen-help");
            url.id = id + "-url";
            url.appendChild(document.createTextNode("Overlay address: "));
            var code = el("code");
            url.appendChild(code);
            frame.body.appendChild(row);
            frame.body.appendChild(why);
            frame.body.appendChild(url);
            if (opts.hasKeys) {
                frame.body.appendChild(el("p", "ss-gen-help",
                    "Keys on your Stream Deck that control this template need to be set up again: they are stored under its old name."));
            }
            var cancel = el("button", "ss-btn", "Cancel");
            cancel.type = "button";
            var ok = el("button", "ss-btn ss-btn--primary", "Rename");
            ok.type = "button";
            frame.foot.appendChild(cancel);
            frame.foot.appendChild(ok);
            document.body.appendChild(frame.overlay);

            var typed = false;
            var working = false;
            function check() {
                var wrong = problem(input.value, opts);
                why.textContent = typed ? wrong : "";
                input.setAttribute("aria-invalid", typed && wrong ? "true" : "false");
                ok.disabled = !!wrong || working;
                code.textContent = location.origin + "/" + encodeURIComponent(input.value.trim() || old);
                return !wrong;
            }
            var release = UI.wireModal(frame.overlay, function () { if (!working) { done(""); } });
            function done(name) {
                busy = false;
                release();
                frame.overlay.remove();
                resolve(name);
            }
            function go() {
                typed = true;
                if (working || !check()) { input.focus(); return; }
                working = true;
                ok.disabled = true;
                ok.textContent = "Renaming…";
                post("/api/spore-studio/rename", { name: old, new_name: input.value.trim() }).then(function (data) {
                    done(data.name);
                    notify({ type: "success", title: "Renamed “" + old + "” to “" + data.name + "”" });
                    return Promise.resolve(opts.renamed ? opts.renamed(old, data.name) : null).then(function () { return followInObs(old, data.name); });
                }).catch(function (err) {
                    working = false;
                    if (!frame.overlay.isConnected) { console.error("After the rename", err); return; }
                    ok.textContent = "Rename";
                    check();
                    why.textContent = err && err.shown ? err.shown : "It couldn't be renamed. Make sure Mycelian is running, then try again.";
                    input.setAttribute("aria-invalid", "true");
                    input.focus();
                });
            }
            input.addEventListener("input", function () { typed = true; check(); });
            input.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); go(); } });
            cancel.addEventListener("click", function () { done(""); });
            ok.addEventListener("click", go);
            check();
            setTimeout(function () { input.focus(); input.select(); }, 45);
        });
    }

    window.SporeTemplateRename = { open: open, followInObs: followInObs };
})();
