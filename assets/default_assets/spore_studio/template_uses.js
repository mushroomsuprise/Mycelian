// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
/*
 * "What uses this?" for the questions before deleting a template, a scene or a media file
 * (modules/spore_studio/template_users.py).
 *
 *   SporeTemplateUses.text("template", { name: "goals" })   a promise of lines for UI.confirm's detail:
 *                                                           "" when nothing uses it
 */
(function () {
    "use strict";

    var SHOWN = 6;

    function line(use) {
        var names = (use.names || []).map(String);
        var more = names.length - SHOWN;
        return use.what + ": " + names.slice(0, SHOWN).join(", ") + (more > 0 ? " and " + more + " more" : "") + "." +
            (use.note ? " " + use.note : "");
    }

    function text(kind, what) {
        var late;
        var asked = fetch("/api/spore-studio/uses", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(Object.assign({ kind: kind }, what))
        }).then(function (res) {
            if (!res.ok) { throw new Error("HTTP " + res.status); }
            return res.json();
        });
        /* The question doesn't wait for ever. */
        var limit = new Promise(function (resolve, reject) { late = setTimeout(function () { reject(new Error("no answer")); }, 8000); });
        return Promise.race([asked, limit]).then(function (data) {
            clearTimeout(late);
            var uses = (data && data.uses) || [];
            return uses.length ? ["It is used here:"].concat(uses.map(line)).join("\n") : "";
        }).catch(function (err) {
            clearTimeout(late);
            console.warn("Couldn't find what uses it", err);
            return "Mycelian couldn't check what uses it.";
        });
    }

    window.SporeTemplateUses = { text: text };
})();
