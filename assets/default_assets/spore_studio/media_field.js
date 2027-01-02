// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
/*
 * Choosing a picture, sound or video: the template's files, another file or link, Upload, and a
 * button to hear or see it. Used by block fields and by rule actions (editor.js).
 *
 *   SporeMediaField.build({ kinds, value, onChange, files, same, upload, accept, volume, ownInput })
 *       kinds      "image", "audio", "video": what the field takes
 *       onChange   (value, file): file is the template's file, null for a link
 *       files      (kind): the template's files of that kind
 *       upload     (FileList): a promise of { uploaded: [{ entry }] }
 *       volume     (): how loud Play is, 0 to 1
 *       ownInput   true: the caller has a text box of its own for a link (it calls field.show(value))
 *   SporeMediaField.playButton(urlOf, { kind, volume, screen })    a Play / Stop button
 *   SporeMediaField.refresh()      the template's files changed: fill the lists again
 */
(function () {
    "use strict";

    var LINK = "__custom__";
    var WORDS = { image: "picture", audio: "sound", video: "video" };
    var ABOVE = { image: "Pictures", audio: "Sounds", video: "Videos" };
    var open = [];        // fields on the page, for refresh()
    var playing = null;   // { media, stop }: one at a time

    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) { node.className = cls; }
        if (text != null) { node.textContent = text; }
        return node;
    }

    function stopPlaying() { if (playing) { playing.stop(); } }

    function playButton(urlOf, opts) {
        var video = opts.kind === "video";
        var btn = el("button", "ss-btn ss-btn--sm ss-media-play");
        btn.type = "button";
        function paint(on, problem) {
            btn.innerHTML = window.SporeUI.icon(on ? "stop" : "play");
            if (!opts.small) { btn.appendChild(el("span", "", on ? "Stop" : "Play")); }
            btn.setAttribute("aria-label", (on ? "Stop " : "Play ") + (opts.name || (video ? "this video" : "this sound")));
            btn.title = problem || (on ? "Stop" : video ? "Play this video here" : "Hear this sound at its volume");
            btn.classList.toggle("is-failed", !!problem);
            if (opts.say) { opts.say(problem || ""); }
        }
        paint(false);
        btn.addEventListener("click", function (ev) {
            ev.stopPropagation();
            ev.preventDefault();
            var mine = playing && playing.button === btn;
            stopPlaying();
            var url = urlOf();
            if (mine || !url) { return; }
            var media = document.createElement(video ? "video" : "audio");
            var run = { media: media, button: btn, stop: function () {
                if (playing === run) { playing = null; }
                try { media.pause(); } catch (err) {}
                media.removeAttribute("src");
                if (media.parentNode) { media.parentNode.removeChild(media); }
                if (video && opts.screen) { opts.screen.hidden = true; }
                paint(false);
            } };
            function failed() {
                if (playing !== run) { return; }
                run.stop();
                paint(false, "This file can't be played. Check the file or the link.");
            }
            media.addEventListener("ended", run.stop);
            media.addEventListener("error", failed);
            /* The field it belongs to is gone (another block was selected). */
            media.addEventListener("timeupdate", function () { if (!btn.isConnected) { run.stop(); } });
            var loud = opts.volume ? Number(opts.volume()) : 1;
            try { media.volume = isFinite(loud) ? Math.max(0, Math.min(1, loud)) : 1; } catch (err) {}
            if (video && opts.screen) {
                media.playsInline = true;
                opts.screen.textContent = "";
                opts.screen.appendChild(media);
                opts.screen.hidden = false;
            }
            media.src = url;
            playing = run;
            paint(true);
            if (loud === 0 && opts.say) { opts.say("The volume is 0."); }
            var p = media.play();
            if (p && p.catch) { p.catch(function (err) { if (!err || err.name !== "AbortError") { failed(); } }); }
        });
        return btn;
    }

    function build(opts) {
        var kinds = opts.kinds;
        var word = WORDS[kinds[0]];
        var wrap = el("div", "ss-media-field");
        var line = el("div", "ss-media-field__line");
        var select = el("select");
        var link = null;
        var note = el("p", "ss-media-field__note");
        note.setAttribute("role", "status");
        note.hidden = true;
        var screen = el("div", "ss-media-field__screen");
        screen.hidden = true;
        var now = opts.value == null ? "" : String(opts.value);

        function say(text) { note.textContent = text; note.hidden = !text; }
        function fileFor(value) {
            var found = null;
            kinds.forEach(function (kind) {
                opts.files(kind).forEach(function (f) { if (!found && value && opts.same(f.url, value)) { found = f; } });
            });
            return found;
        }

        function fill() {
            var any = kinds.some(function (kind) { return opts.files(kind).length; });
            select.textContent = "";
            var blank = el("option", "", any ? "Choose a " + word : "No " + ABOVE[kinds[0]].toLowerCase() + " yet");
            blank.value = "";
            select.appendChild(blank);
            kinds.forEach(function (kind) {
                var host = select;
                var files = opts.files(kind);
                if (kinds.length > 1 && files.length) {
                    host = el("optgroup");
                    host.label = ABOVE[kind];
                    select.appendChild(host);
                }
                files.forEach(function (f) {
                    var option = el("option", "", f.rel_path || f.name);
                    option.value = f.url;
                    host.appendChild(option);
                });
            });
            var other = el("option", "", opts.ownInput ? "What is typed below" : "Another file or link…");
            other.value = LINK;
            select.appendChild(other);
            var file = fileFor(now);
            select.value = file ? file.url : (now ? LINK : "");
            if (link) { link.hidden = select.value !== LINK; if (document.activeElement !== link) { link.value = now; } }
            if (play) { play.disabled = !address() || kindNow() === "image"; }
        }

        /* A rule's text can hold {fields}: there is nothing to play yet. */
        function address() { return /\{[^}]*\}/.test(now) ? "" : now.trim(); }
        function kindNow() {
            var file = fileFor(now);
            if (file) { return file.kind; }
            return /\.(mp4|webm|mov|m4v)([?#]|$)/i.test(now) ? "video" : kinds[0];
        }

        function choose(value, file) {
            stopPlaying();
            say("");
            now = value;
            fill();
            opts.onChange(value, file || null);
        }

        select.addEventListener("change", function () {
            if (select.value !== LINK) { choose(select.value, fileFor(select.value)); return; }
            if (link) { link.hidden = false; link.focus(); }
        });
        if (!opts.ownInput) {
            link = el("input");
            link.type = "text";
            link.placeholder = "/assets/… or https://…";
            link.setAttribute("aria-label", "File or link");
            link.hidden = true;
            /* One undo step for the whole address, and no request for each half-typed one. */
            link.addEventListener("change", function () { choose(link.value.trim(), null); });
        }

        var pick = el("input");
        pick.type = "file";
        pick.hidden = true;
        pick.tabIndex = -1;
        if (opts.accept) { pick.setAttribute("accept", opts.accept(kinds)); }
        var up = el("button", "ss-btn ss-btn--sm");
        up.type = "button";
        up.innerHTML = window.SporeUI.icon("upload");
        up.appendChild(el("span", "", "Upload"));
        up.title = "Add a " + word + " from your computer to this template and use it here";
        up.setAttribute("aria-label", "Upload a " + word);
        up.addEventListener("click", function () { pick.click(); });
        pick.addEventListener("change", function () {
            var files = Array.prototype.slice.call(pick.files || []);
            pick.value = "";
            if (!files.length) { return; }
            up.disabled = true;
            say("Uploading “" + files[0].name + "”…");
            Promise.resolve(opts.upload(files.slice(0, 1))).then(function (done) {
                var entry = done && done.uploaded && done.uploaded[0] && done.uploaded[0].entry;
                up.disabled = false;
                say("");
                /* Another block was opened meanwhile: the file is in Media. */
                if (!entry || !wrap.isConnected) { return; }
                if (kinds.indexOf(entry.kind) < 0) { say("“" + entry.name + "” isn't a " + word + ". It is in Media."); return; }
                choose(entry.url, entry);
                if (up.isConnected) { up.focus(); }
            }, function () { up.disabled = false; say(""); });
        });

        line.appendChild(select);
        line.appendChild(up);
        var play = null;
        if (kinds.indexOf("audio") >= 0 || kinds.indexOf("video") >= 0) {
            play = playButton(address,
                { kind: kinds.indexOf("video") >= 0 ? "video" : "audio", volume: opts.volume, screen: screen, say: say });
            line.appendChild(play);
        }
        wrap.appendChild(line);
        if (link) { wrap.appendChild(link); }
        wrap.appendChild(pick);
        wrap.appendChild(screen);
        wrap.appendChild(note);
        fill();
        wrap.show = function (value) { now = value == null ? "" : String(value); fill(); };
        if (open.length > 60) { open = open.filter(function (f) { return f.wrap.isConnected; }); }
        open.push({ wrap: wrap, select: select, fill: fill });
        return wrap;
    }

    function refresh() {
        open = open.filter(function (f) { return f.wrap.isConnected; });
        /* Not under the fingers of someone who is choosing. */
        open.forEach(function (f) { if (document.activeElement !== f.select) { f.fill(); } });
    }

    window.SporeMediaField = { build: build, playButton: playButton, refresh: refresh, stop: stopPlaying };
})();
