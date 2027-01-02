/*
 * Spore Studio — template export, shared by every place that offers it (Template
 * settings → Share & export, the command palette, ...).
 *
 *   window.SporeTemplateExport.check(model)        -> { ok, reason }
 *   window.SporeTemplateExport.canChooseFolder()   -> true inside the Mycelian window
 *   window.SporeTemplateExport.toDownloads(name)   -> Promise<{ ok, file, folder } | null>
 *   window.SporeTemplateExport.toFolder(name)      -> Promise<boolean>  (the app asks for the folder)
 *
 * The file is the same .mycelian bundle Source Settings shares (modules/template_exporter.py):
 * the template, its settings and its media. It is built from the saved template, so the
 * open one is saved first when it has unsaved edits.
 *
 * Inside the app, Mycelian itself reports the result (with "Show in folder"); in a browser
 * tab the editor's own notice does.
 */
(function () {
    "use strict";

    var EXPORT_URL = "/api/spore-studio/export";

    function editor() { return window.SporeStudioEditor || null; }

    function embeddedInApp() {
        try {
            if (/[?&]external=1(?:&|$)/.test(window.location.search)) { return false; }
            return window.self !== window.top;
        } catch (err) {
            return true;
        }
    }

    function say(opts) {
        var E = editor();
        if (E && E.notify) { E.notify(opts); }
        else if (typeof window.sporeNotify === "function") { window.sporeNotify(opts); }
    }

    /* Only Spore Studio templates have the model a bundle is built from. */
    function check(m) {
        if (!m || !m.template_name) { return { ok: false, reason: "Open a template first" }; }
        if (m.legacy) { return { ok: false, reason: "Only Spore Studio templates can be exported here. Share legacy templates from Source Settings." }; }
        return { ok: true, reason: "" };
    }

    function isOpen(name) {
        var E = editor();
        var m = E && E.model ? E.model() : null;
        return !!(m && m.template_name === name);
    }

    /* Resolves true once the open template has nothing unsaved (other templates are always saved). */
    function ensureSaved(name) {
        var E = editor();
        if (!isOpen(name) || !E || !E.dirty || !E.dirty()) { return Promise.resolve(true); }
        var run = E.saveNow ? E.saveNow() : null;
        return Promise.resolve(run).then(function () { return !E.dirty(); }, function () { return false; });
    }

    function notSaved(name) {
        say({
            type: "warning",
            title: "Didn't export “" + name + "”",
            message: "The template has changes that aren't saved yet, and the file is made from the saved template.",
            hint: "Save the template, then export again.",
            template: name
        });
    }

    function toDownloads(name) {
        name = String(name || "");
        if (!name) { return Promise.resolve(null); }
        return ensureSaved(name).then(function (saved) {
            if (!saved) { notSaved(name); return null; }
            return fetch(EXPORT_URL, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ name: name })
            }).then(function (res) {
                return res.json().catch(function () { return {}; }).then(function (data) {
                    if (!res.ok || !data || !data.ok) {
                        var err = new Error((data && data.error) || ("HTTP " + res.status));
                        err.handled = res.status === 400;   /* Mycelian already said why */
                        throw err;
                    }
                    if (!embeddedInApp()) {
                        say({ type: "success", title: "Template exported", message: "Saved " + data.file + " in " + data.folder + "." + (data.note ? " " + data.note : "") });
                    }
                    return { ok: true, file: data.file, folder: data.folder };
                });
            }).catch(function (err) {
                var handled = !!(err && err.handled);
                if (handled && embeddedInApp()) { return null; }
                say({
                    type: handled ? "warning" : "error",
                    title: "Couldn't export “" + name + "”",
                    message: handled ? err.message : "Spore Studio couldn't reach Mycelian.",
                    hint: handled ? "" : "Make sure Mycelian is running on this computer, then try again.",
                    details: "POST " + EXPORT_URL + " | " + String((err && err.message) || err)
                });
                return null;
            });
        });
    }

    function canChooseFolder() {
        return embeddedInApp() && !!window.parent && window.parent !== window;
    }

    /* The Mycelian window shows its folder picker and writes the file there. */
    function toFolder(name) {
        name = String(name || "");
        if (!name || !canChooseFolder()) { return Promise.resolve(false); }
        return ensureSaved(name).then(function (saved) {
            if (!saved) { notSaved(name); return false; }
            try {
                window.parent.postMessage({ type: "mycelian-spore-host", action: "export-to", template: name }, "*");
                return true;
            } catch (err) {
                return false;
            }
        });
    }

    window.SporeTemplateExport = {
        check: check,
        canChooseFolder: canChooseFolder,
        toDownloads: toDownloads,
        toFolder: toFolder
    };
})();
