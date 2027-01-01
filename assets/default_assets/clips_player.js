/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * The video player of the Clips window (modules/uiwindows/clips_ui.py). Python picks the clip and
 * calls load(); the player reports back with "clips" events on its host element:
 *   {do: "played" | "failed", id}, {do: "next" | "prev" | "ended"}, {do: "full", on}, {do: "state", ...}
 * A clip without a video link (src) plays in Twitch's own player, which has its own controls.
 */
(function (root) {
    if (!root || root.MycelianClips) { return; }

    var COUNTDOWN_S = 5, HIDE_MS = 2500, SAVE_MS = 400, SPEEDS = [0.5, 1, 1.25, 1.5, 2];
    var doc = root.document, players = {};

    function make(tag, cls, parent) {
        var el = doc.createElement(tag);
        if (cls) { el.className = cls; }
        if (parent) { parent.appendChild(el); }
        return el;
    }

    function clock(s) {
        s = Math.max(0, Math.floor(Number(s) || 0));
        return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
    }

    function clamp(n, lo, hi) { return Math.min(hi, Math.max(lo, n)); }

    function embedUrl(id) {
        var host = (root.location && root.location.hostname) || "localhost";
        return "https://clips.twitch.tv/embed?clip=" + encodeURIComponent(id) + "&parent=" + encodeURIComponent(host) +
            (host === "localhost" ? "" : "&parent=localhost") + "&autoplay=true&muted=false";
    }

    function Player(host, state) {
        var self = this;
        this.host = host;
        this.clip = null;
        this.full = false;
        this.repeat = false;
        this.cancelled = false;
        this.reported = false;
        this.state = { volume: 0.7, muted: false, speed: 1, autoplay: true };
        Object.assign(this.state, state || {});
        this.build();
        this.onKey = function (e) { self.key(e); };
        doc.addEventListener("keydown", this.onKey, true);
        this.apply();
    }

    Player.prototype.send = function (what, more) {
        this.host.dispatchEvent(new root.CustomEvent("clips", { detail: Object.assign({ do: what }, more || {}) }));
    };

    Player.prototype.button = function (name, icon, label, parent, run) {
        var b = make("button", "clp-pb clp-pb-" + name, parent), self = this;
        b.type = "button";
        make("span", "itg-icon", b).textContent = icon;
        this.label(b, label);
        b.addEventListener("click", function (e) {
            if (e.detail && b.blur) { b.blur(); }   /* after a mouse click Space should pause, not press this again */
            run.call(self);
        });
        this.ui[name] = b;
        return b;
    };

    Player.prototype.label = function (el, text) {
        el.setAttribute("aria-label", text);
        el.setAttribute("title", text);
    };

    Player.prototype.icon = function (name, icon, label) {
        this.ui[name].firstChild.textContent = icon;
        this.label(this.ui[name], label);
    };

    Player.prototype.range = function (cls, label, parent, run) {
        var r = make("input", cls, parent);
        r.type = "range";
        r.min = "0";
        r.max = "1000";
        r.value = "0";
        r.setAttribute("aria-label", label);
        r.addEventListener("input", function () { run(Number(r.value) / 1000); });
        return r;
    };

    Player.prototype.build = function () {
        var self = this, ui = this.ui = {}, v, top, bar, row;
        this.host.classList.add("clp-player");
        this.host.textContent = "";
        v = this.video = make("video", "clp-video", this.host);
        v.setAttribute("playsinline", "");
        v.preload = "auto";
        this.frameBox = make("div", "clp-frame", this.host);
        ui.big = make("button", "clp-bigplay", this.host);
        ui.big.type = "button";
        this.label(ui.big, "Play");
        make("span", "itg-icon", ui.big).textContent = "play_arrow";
        ui.big.addEventListener("click", function () { self.toggle(); });
        ui.wait = make("div", "clp-wait", this.host);
        make("span", "", ui.wait);

        top = make("div", "clp-ptop", this.host);
        ui.title = make("div", "clp-ptitle", top);
        ui.sub = make("div", "clp-psub", top);

        ui.card = make("div", "clp-nextcard", this.host);
        ui.cardPicture = make("img", "", ui.card);
        ui.cardPicture.alt = "";
        ui.cardPicture.referrerPolicy = "no-referrer";
        var text = make("div", "clp-nexttext", ui.card);
        ui.count = make("div", "clp-nextcount", text);
        ui.nextTitle = make("div", "clp-nexttitle", text);
        ui.cancel = make("button", "clp-nextcancel", text);
        ui.cancel.type = "button";
        ui.cancel.textContent = "Cancel";
        ui.cancel.addEventListener("click", function () { self.cancelled = true; self.tick(); });

        bar = make("div", "clp-controls", this.host);
        ui.seek = this.range("clp-seek", "Position", bar, function (x) {
            if (v.duration) { v.currentTime = x * v.duration; self.tick(); }
        });
        row = make("div", "clp-buttons", bar);
        this.button("prev", "skip_previous", "Previous clip (P)", row, function () { this.send("prev"); });
        this.button("play", "play_arrow", "Play (Space)", row, this.toggle);
        this.button("next", "skip_next", "Next clip (N)", row, function () { this.send("next"); });
        this.button("mute", "volume_up", "Mute (M)", row, this.mute);
        ui.volume = this.range("clp-volume", "Volume", row, function (x) { self.volume(x); });
        ui.time = make("span", "clp-time", row);
        make("span", "clp-space", row);
        ui.speed = make("button", "clp-speed", row);
        ui.speed.type = "button";
        ui.speed.addEventListener("click", function () { self.speed(); });
        this.button("repeat", "repeat", "Repeat this clip (R)", row, this.toggleRepeat);
        this.button("pip", "picture_in_picture_alt", "Small floating window", row, this.pip);
        this.button("full", "fullscreen", "Full screen (F)", row, function () { this.setFull(!this.full); });
        if (!doc.pictureInPictureEnabled || !v.requestPictureInPicture) { ui.pip.style.display = "none"; }

        ["timeupdate", "durationchange", "seeked"].forEach(function (n) { v.addEventListener(n, function () { self.tick(); }); });
        ["play", "pause"].forEach(function (n) { v.addEventListener(n, function () { self.paint(); self.wake(); }); });
        v.addEventListener("waiting", function () { self.busy(true); });
        v.addEventListener("canplay", function () { self.busy(false); });
        v.addEventListener("playing", function () { self.busy(false); self.played(); });
        v.addEventListener("click", function () { self.toggle(); });
        v.addEventListener("dblclick", function () { self.setFull(!self.full); });
        v.addEventListener("ended", function () { self.ended(); });
        v.addEventListener("error", function () {
            if (self.clip && self.clip.src) { self.busy(false); self.send("failed", { id: self.clip.id }); }
        });
        this.host.addEventListener("mousemove", function () { self.wake(); });
        this.host.addEventListener("focusin", function () { self.wake(); });
    };

    /* ----- clips ----- */

    Player.prototype.wait = function (clip) {
        /* Shown while Python asks Twitch for the video. */
        this.stop();
        this.clip = null;
        this.words(clip);
        this.video.poster = clip.poster || "";
        this.host.classList.remove("is-frame");
        this.busy(true);
        this.tick();
    };

    Player.prototype.load = function (clip) {
        var v = this.video, self = this;
        this.stop();
        this.clip = clip;
        this.cancelled = false;
        this.reported = false;
        this.words(clip);
        this.ui.prev.disabled = !clip.prev;
        this.ui.next.disabled = !clip.next;
        this.host.classList.toggle("is-frame", !clip.src);
        if (clip.src) {
            v.poster = clip.poster || "";
            v.src = clip.src;
            this.apply();
            this.start();
        } else {
            var f = make("iframe", "", this.frameBox);
            f.allow = "autoplay; fullscreen; picture-in-picture";
            f.allowFullscreen = true;
            f.title = clip.title || "Clip";
            f.addEventListener("load", function () { self.busy(false); self.played(); });
            f.src = embedUrl(clip.id);
        }
        this.tick();
        this.wake();
    };

    /* The queue changed while this clip plays. */
    Player.prototype.around = function (prev, next) {
        if (!this.clip) { return; }
        this.clip.prev = prev;
        this.clip.next = next;
        this.ui.prev.disabled = !prev;
        this.ui.next.disabled = !next;
        this.tick();
    };

    Player.prototype.words = function (clip) {
        this.ui.title.textContent = clip.title || "";
        this.ui.sub.textContent = clip.sub || "";
    };

    Player.prototype.start = function () {
        var self = this, clip = this.clip, p;
        this.busy(true);
        p = this.video.play();
        if (p && p.catch) {
            /* Not allowed to start by itself: the big play button stays. */
            p.catch(function () { if (self.clip === clip) { self.busy(false); self.paint(); } });
        }
    };

    Player.prototype.stop = function () {
        var v = this.video;
        this.clip = null;
        this.frameBox.textContent = "";
        if (v.getAttribute("src")) {
            v.pause();
            v.removeAttribute("src");
            v.load();
        }
        this.busy(false);
        this.paint();
    };

    Player.prototype.played = function () {
        if (this.reported || !this.clip) { return; }
        this.reported = true;
        this.send("played", { id: this.clip.id });
    };

    Player.prototype.ended = function () {
        if (this.goesOn()) { this.send("ended"); } else { this.paint(); }
    };

    Player.prototype.goesOn = function () {
        return !!(this.clip && this.clip.src && this.clip.next && this.state.autoplay && !this.repeat && !this.cancelled);
    };

    /* ----- controls ----- */

    Player.prototype.toggle = function () {
        if (!this.clip || !this.clip.src) { return; }
        if (this.video.paused) { this.start(); } else { this.video.pause(); }
    };

    Player.prototype.skip = function (s) {
        var v = this.video;
        if (v.duration) { v.currentTime = clamp(v.currentTime + s, 0, v.duration); this.tick(); }
    };

    Player.prototype.volume = function (x) {
        this.state.volume = Math.round(clamp(x, 0, 1) * 100) / 100;
        this.state.muted = this.state.volume === 0;
        this.changed();
    };

    Player.prototype.mute = function () {
        this.state.muted = !this.state.muted;
        if (!this.state.muted && !this.state.volume) { this.state.volume = 0.5; }
        this.changed();
    };

    Player.prototype.speed = function () {
        this.state.speed = SPEEDS[(SPEEDS.indexOf(this.state.speed) + 1) % SPEEDS.length];
        this.changed();
    };

    Player.prototype.toggleRepeat = function () {
        this.repeat = !this.repeat;
        this.apply();
        this.tick();
    };

    Player.prototype.autoplay = function (on) {
        this.state.autoplay = !!on;
        this.cancelled = false;
        this.tick();
    };

    Player.prototype.pip = function () {
        var p = doc.pictureInPictureElement ? doc.exitPictureInPicture() : this.video.requestPictureInPicture();
        if (p && p.catch) { p.catch(function () {}); }
    };

    Player.prototype.setFull = function (on) {
        if (this.full === !!on) { return; }
        this.full = !!on;
        this.host.classList.toggle("is-full", this.full);
        this.icon("full", this.full ? "fullscreen_exit" : "fullscreen", this.full ? "Leave full screen (F)" : "Full screen (F)");
        this.send("full", { on: this.full });
        this.wake();
    };

    Player.prototype.changed = function () {
        var self = this;
        this.apply();
        root.clearTimeout(this.saving);
        this.saving = root.setTimeout(function () {
            self.send("state", { volume: self.state.volume, muted: self.state.muted, speed: self.state.speed });
        }, SAVE_MS);
    };

    /* ----- drawing ----- */

    Player.prototype.apply = function () {
        var v = this.video, s = this.state, silent = s.muted || !s.volume, shown = silent ? 0 : s.volume;
        v.volume = s.volume;
        v.muted = s.muted;
        v.defaultPlaybackRate = s.speed;
        v.playbackRate = s.speed;
        v.loop = this.repeat;
        this.icon("mute", silent ? "volume_off" : s.volume < 0.5 ? "volume_down" : "volume_up", silent ? "Sound on (M)" : "Mute (M)");
        this.ui.volume.value = String(Math.round(shown * 1000));
        this.ui.volume.style.setProperty("--at", shown * 100 + "%");
        this.ui.volume.setAttribute("aria-valuetext", Math.round(shown * 100) + "%");
        this.ui.speed.textContent = s.speed + "x";
        this.label(this.ui.speed, "Speed: " + s.speed + "x");
        this.ui.repeat.classList.toggle("is-on", this.repeat);
        this.ui.repeat.setAttribute("aria-pressed", String(this.repeat));
    };

    Player.prototype.paint = function () {
        var paused = this.video.paused || !this.clip;
        this.icon("play", paused ? "play_arrow" : "pause", paused ? "Play (Space)" : "Pause (Space)");
        this.host.classList.toggle("is-paused", paused && !!this.clip && !!this.clip.src);
    };

    Player.prototype.tick = function () {
        var v = this.video, length = v.duration || (this.clip && this.clip.duration) || 0, at = this.clip ? v.currentTime || 0 : 0;
        var share = length ? clamp(at / length, 0, 1) : 0, left = length ? (length - at) / (this.state.speed || 1) : Infinity;
        this.ui.seek.value = String(Math.round(share * 1000));
        this.ui.seek.style.setProperty("--at", share * 100 + "%");
        this.ui.seek.setAttribute("aria-valuetext", clock(at) + " of " + clock(length));
        this.ui.time.textContent = clock(at) + " / " + clock(length);
        var show = !!v.duration && this.goesOn() && at > 0 && left <= COUNTDOWN_S;
        if (show) {
            var n = Math.max(1, Math.ceil(left));
            this.ui.count.textContent = "Next in " + n + (n === 1 ? " second" : " seconds");
            this.ui.nextTitle.textContent = this.clip.next.title;
            if (this.ui.cardPicture.getAttribute("src") !== this.clip.next.picture) {
                this.ui.cardPicture.setAttribute("src", this.clip.next.picture || "");
            }
        }
        this.host.classList.toggle("has-next", show);
    };

    Player.prototype.busy = function (on) { this.host.classList.toggle("is-busy", !!on); };

    /* Controls go away while the video plays and the mouse rests. */
    Player.prototype.wake = function () {
        var self = this;
        this.host.classList.remove("is-quiet");
        root.clearTimeout(this.sleeping);
        this.sleeping = root.setTimeout(function () {
            if (!self.video.paused) { self.host.classList.add("is-quiet"); }
        }, HIDE_MS);
    };

    /* ----- keyboard ----- */

    Player.prototype.key = function (e) {
        var t = e.target || {}, tag = String(t.tagName || "").toLowerCase(), ours = this.host.contains(t), key = e.key;
        if (!this.host.isConnected) { this.destroy(); return; }
        if (!this.full && (!this.host.offsetParent || !this.clip)) { return; }
        if (e.ctrlKey || e.metaKey || e.altKey) { return; }
        if (!ours && (t.isContentEditable || tag === "input" || tag === "textarea" || tag === "select")) { return; }
        if (!ours && doc.querySelector(".clp-menu")) { return; }
        if (key === "Escape") {
            if (!this.full) { return; }   /* the window closes itself */
            this.setFull(false);
        } else if (key === " " || key === "Enter") {
            if (key === "Enter" || tag === "button" || (!ours && t.getAttribute && t.getAttribute("role"))) { return; }
            this.toggle();
        } else if (key === "ArrowLeft" || key === "ArrowRight") {
            if (t === this.ui.volume) { return; }
            this.skip(key === "ArrowLeft" ? -5 : 5);
        } else if (key === "ArrowUp" || key === "ArrowDown") {
            if (!ours && !this.full && tag === "button") { return; }
            this.volume((this.state.muted ? 0 : this.state.volume) + (key === "ArrowUp" ? 0.05 : -0.05));
        } else {
            switch (String(key).toLowerCase()) {
                case "f": this.setFull(!this.full); break;
                case "m": this.mute(); break;
                case "r": this.toggleRepeat(); break;
                case "n": if (this.clip && this.clip.next) { this.send("next"); } break;
                case "p": if (this.clip && this.clip.prev) { this.send("prev"); } break;
                default: return;
            }
        }
        e.preventDefault();
        e.stopPropagation();
        this.wake();
    };

    Player.prototype.destroy = function () {
        doc.removeEventListener("keydown", this.onKey, true);
        root.clearTimeout(this.sleeping);
        if (doc.pictureInPictureElement === this.video && doc.exitPictureInPicture) {
            var p = doc.exitPictureInPicture();
            if (p && p.catch) { p.catch(function () {}); }
        }
        this.stop();
        Object.keys(players).forEach(function (id) { if (players[id] === this) { delete players[id]; } }, this);
    };

    root.MycelianClips = {
        mount: function (id, state) {
            var host = doc.getElementById(id);
            if (!host) { return false; }
            if (players[id]) { players[id].destroy(); }
            players[id] = new Player(host, state);
            return true;
        },
        /* One call to a player that may not be there any more. */
        call: function (id, method) {
            var p = players[id];
            if (p) { p[method].apply(p, Array.prototype.slice.call(arguments, 2)); }
        },
        players: players, clock: clock, embedUrl: embedUrl
    };
})(typeof window !== "undefined" ? window : this);
