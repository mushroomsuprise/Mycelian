/*
 * "Add to OBS": one small dialog that puts a saved page (a scene or a template) in an OBS scene,
 * or shows the address to paste when Mycelian isn't connected to OBS.
 *
 *   SporeObsDialog.open({

 *       title: "Main scene",        // the name the user knows it by
 *       name: "main",               // the page's address (route), or a function returning it
 *       width: 1920, height: 1080,  // the browser source's size (used until the server answers)
 *       dirty: function () {},      // optional: true while there are unsaved changes
 *       save: function () {}        // optional: saves; a promise of true when it worked
 *   })                              // a promise: true when the page is in OBS now
 *
 * Needs spore_ui.js. The server part is /api/spore-studio/obs-link (modules/spore_studio/obs_link.py).
 */
(function () {
    "use strict";

    var URL_ = "/api/spore-studio/obs-link";
    var isOpen = false;
    var seq = 0;

    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) { node.className = cls; }
        if (text != null) { node.textContent = text; }
        return node;
    }
    function value(v) { return typeof v === "function" ? v() : v; }

    function button(cls, label) {
        var btn = el("button", "ss-btn" + (cls ? " " + cls : ""), label);
        btn.type = "button";
        return btn;
    }

    function ask(method, body) {
        var url = URL_;
        var init = { method: method };
        if (method === "GET") {
            url += "?name=" + encodeURIComponent(body.name);
        } else {
            init.headers = { "Content-Type": "application/json" };
            init.body = JSON.stringify(body);
        }
        return fetch(url, init).then(function (r) {
            return r.json().catch(function () { return {}; }).then(function (data) {
                /* refused: this page can't be added as it is (the text says why), by hand neither. */
                return r.ok ? data : { refused: r.status === 400, error: data.error || "OBS didn't answer. Try again in a moment." };
            });
        }).catch(function () { return { error: "Mycelian didn't answer. Is it still running?" }; });
    }

    /* Copies, or at least leaves the address selected so Ctrl/Cmd+C does it. */
    function copyFrom(input, done) {
        function byHand() {
            input.focus();
            input.select();
            try { if (document.execCommand("copy")) { done(); } } catch (err) { /* selected, ready to copy */ }
        }
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(input.value).then(done, byHand);
        } else { byHand(); }
    }

    function open(opts) {
        var UI = window.SporeUI;
        if (isOpen || !UI || !UI.modalFrame) { return Promise.resolve(false); }
        isOpen = true;
        return new Promise(function (resolve) {

            var frame = UI.modalFrame({ icon: "scenes", title: "Add to OBS",
                sub: "Puts “" + (opts.title || value(opts.name)) + "” in an OBS scene as a browser source." });
            frame.card.classList.add("ss-obs");
            var body = frame.body;
            var close = button("", "Close");
            var add = button("ss-btn--primary", "Add to OBS");
            add.setAttribute("data-obs", "add");
            frame.foot.appendChild(close);
            frame.foot.appendChild(add);
            var added = false;
            var gone = false;
            var busy = false;
            var status = null;   // the server's answer
            var picked = "";
            var release;

            function finish() {
                if (gone) { return; }
                gone = true;
                isOpen = false;
                if (release) { release(); }
                frame.overlay.remove();
                resolve(added);
            }

            function unsaved() { return !!(opts.save && value(opts.dirty)); }

            function note(text, tone) {
                var box = el("div", "ss-callout ss-obs__note" + (tone === "warn" ? " ss-callout--warn" : ""));
                box.innerHTML = UI.icon(tone === "warn" ? "alert" : (tone === "ok" ? "check" : "info"));
                box.appendChild(el("span", "", text));
                return box;
            }
            /* What just happened, read out by screen readers. */
            var live = el("div", "ss-obs__result");
            live.setAttribute("role", "status");
            function result(text, tone) {
                live.textContent = "";
                if (text) { live.appendChild(note(text, tone)); }
            }

            function showsIt(scene) { return (status.in_scenes || []).indexOf(scene) >= 0; }

            function syncAdd() {
                var can = !!(status && status.connected && status.scenes.length);
                var there = can && showsIt(picked);
                add.hidden = !can;
                add.disabled = busy || there;
                add.textContent = busy ? "Adding…" : (there ? "Already there" : (unsaved() ? "Save and add" : "Add to OBS"));
                close.textContent = added ? "Done" : "Close";
            }

            function scenePicker() {
                seq += 1;
                var field = el("div", "ss-field");
                var label = el("label", "", "OBS scene");
                var sel = el("select");
                sel.id = label.htmlFor = "ss-obs-scene-" + seq;
                status.scenes.forEach(function (name) {
                    var op = el("option", "", name + (showsIt(name) ? " (already there)" : ""));
                    op.value = name;
                    sel.appendChild(op);
                });
                sel.value = picked;
                sel.addEventListener("change", function () { picked = sel.value; result(""); syncAdd(); });
                field.appendChild(label);
                field.appendChild(sel);
                return field;
            }

            function byHand(text) {
                var box = el("div", "ss-obs__hand");
                box.appendChild(el("p", "", text));
                var steps = el("ol");
                ["In OBS, press + under Sources and pick Browser.", "Paste this address into URL.",
                    "Set Width to " + (status.width || opts.width) + " and Height to " + (status.height || opts.height) + ", then press OK."
                ].forEach(function (t) { steps.appendChild(el("li", "", t)); });
                box.appendChild(steps);
                var row = el("div", "ss-obs__copy");
                var url = el("input");
                url.type = "text";
                url.readOnly = true;
                url.value = status.url || window.location.origin + "/" + encodeURIComponent(value(opts.name));
                url.setAttribute("aria-label", "Address for OBS");
                url.addEventListener("focus", function () { url.select(); });
                var copy = button("", "Copy");
                copy.addEventListener("click", function () { copyFrom(url, function () { copy.textContent = "Copied"; }); });
                row.appendChild(url);
                row.appendChild(copy);
                box.appendChild(row);
                return box;
            }

            function paint() {
                if (gone) { return; }
                body.textContent = "";
                var again = button("ss-btn--ghost ss-obs__again", "Try again");
                again.onclick = load;
                if (!status) {
                    body.appendChild(el("p", "ss-obs__wait", "Checking OBS…"));
                } else if (status.refused) {
                    body.appendChild(note(status.error, "warn"));
                    if (unsaved()) { again.textContent = "Save and try again"; again.onclick = saveThenLoad; }
                    body.appendChild(again);
                } else if (status.error) {
                    body.appendChild(note(status.error, "warn"));
                    body.appendChild(byHand("You can also add it by hand:"));
                    body.appendChild(again);
                } else if (status.connected && status.scenes.length) {
                    body.appendChild(scenePicker());
                    if (unsaved()) { body.appendChild(el("p", "ss-obs__hint", "Your changes are saved first, so OBS shows what you see here.")); }
                } else {
                    body.appendChild(byHand(status.connected ? "OBS has no scenes yet. Make one in OBS, or add it by hand:"
                        : "Mycelian isn't connected to OBS. Connect it under Settings → OBS, or add it by hand:"));
                    body.appendChild(again);
                }
                body.appendChild(live);
                syncAdd();
            }

            function load() {
                status = null;
                result("");
                paint();
                return ask("GET", { name: value(opts.name) }).then(function (answer) {
                    status = answer;
                    status.scenes = status.scenes || [];
                    /* The scene that is live now, unless it has the page already. */
                    if (status.scenes.indexOf(picked) < 0) {
                        picked = status.scenes.indexOf(status.current) >= 0 ? status.current : status.scenes[0] || "";
                    }
                    paint();
                    if (gone) { return; }
                    var first = body.querySelector("select, input");
                    if (first && !frame.card.contains(document.activeElement)) { first.focus(); }
                });
            }

            /* Like a scene that was off: it is on here, but not saved yet. */
            function saveThenLoad() {
                Promise.resolve(opts.save()).catch(function () { return false; }).then(function (ok) {
                    if (ok) { return load(); }
                    result("It wasn't saved. Save it, then try again.", "warn");
                });
            }

            function addIt() {
                if (busy || add.disabled) { return; }
                busy = true;
                result("");
                syncAdd();
                var saved = unsaved() ? Promise.resolve(opts.save()) : Promise.resolve(true);
                saved.then(function (ok) {
                    if (!ok) { return { error: "It wasn't saved, so it wasn't added. Save it, then try again." }; }
                    return ask("POST", { name: value(opts.name), scene: picked });
                }, function () { return { error: "It wasn't saved, so it wasn't added. Save it, then try again." }; }).then(function (res) {
                    busy = false;
                    if (res.ok) {
                        added = true;
                        status.in_scenes = (status.in_scenes || []).concat(picked);
                    }
                    paint();
                    if (gone) { return; }
                    if (!res.ok) { result(res.error || res.message || "OBS didn't add it. Try again in a moment.", "warn"); return; }
                    result(res.already ? "“" + picked + "” already shows it."
                        : "It's in “" + picked + "” now. In OBS you can move it and put it above or below your other sources.", "ok");
                    close.focus();
                });
            }

            close.addEventListener("click", finish);
            add.addEventListener("click", addIt);
            document.body.appendChild(frame.overlay);
            release = UI.wireModal(frame.overlay, function () { if (!busy) { finish(); } });
            load();
        });
    }

    window.SporeObsDialog = { open: open };
})();
