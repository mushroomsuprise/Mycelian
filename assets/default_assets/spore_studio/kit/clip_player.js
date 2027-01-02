/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Clip player block: plays a channel's Twitch clips one after another, for example on a break
 * scene. Mycelian finds the clips and, for the streamer's own channel, a video link for each
 * (modules/twitch_overlay_data.py). Clips without a video link play in Twitch's own small player.
 */
(function (root) {
    var K = root && root.SporeKit;
    if (!K || K.get("clip_player")) { return; }

    var RETRY_MS = 60000, ANSWER_MS = 30000;

    var FIELDS = [
        { key: "cpl_channel", label: "Channel", type: "text", default: "",
          tooltip: "Whose clips to play: a Twitch name. Empty is your own channel. Other channels' clips play in Twitch's player." },
        { key: "cpl_title", label: "Title line", type: "text", default: "{title}", tooltip: "{title}, {creator}, {category} and {views}. Empty hides it." },
        { key: "cpl_sub", label: "Second line", type: "text", default: "Clipped by {creator}", tooltip: "{title}, {creator}, {category} and {views}. Empty hides it." },
        { key: "cpl_order", label: "Play", type: "select", default: "top",
          options: [{ value: "top", label: "Most viewed first" }, { value: "new", label: "Newest first" }, { value: "random", label: "In random order" }],
          tooltip: "The order the clips play in" },
        { key: "cpl_period", label: "Clips from", type: "select", default: "30",
          options: [{ value: "7", label: "The last 7 days" }, { value: "30", label: "The last 30 days" }, { value: "90", label: "The last 3 months" },
              { value: "365", label: "The last year" }, { value: "all", label: "Any time" }],
          tooltip: "Only clips made in this time" },
        { key: "cpl_count", label: "Number of clips", type: "number", default: 10, min: 1, max: 50, tooltip: "How many clips to pick from that time" },
        { key: "cpl_max_s", label: "Stop a clip after (seconds)", type: "number", default: 0, min: 0, max: 60, tooltip: "0 plays every clip to its end" },
        { key: "cpl_autoplay", label: "Start by itself", type: "checkbox", default: true,
          tooltip: "On: clips play as soon as the overlay loads. Off: a rule starts them (Play the clips)." },
        { key: "cpl_loop", label: "Start over after the last clip", type: "checkbox", default: true, tooltip: "Off: the block hides after the last clip" },
        { key: "cpl_pause_hidden", label: "Stop while the scene is off screen", type: "checkbox", default: true,
          tooltip: "In OBS, clips stop when no visible scene shows this overlay, so you never hear them from another scene" },
        { key: "cpl_volume", label: "Volume (%)", type: "number", default: 50, min: 0, max: 100, tooltip: "Clips in Twitch's own player always use its volume" },
        { key: "cpl_muted", label: "Muted", type: "checkbox", default: false, tooltip: "Play without sound" },
        { key: "cpl_fit", label: "Fit", type: "select", default: "contain",
          options: [{ value: "contain", label: "Show the whole picture" }, { value: "cover", label: "Fill the block" }],
          tooltip: "What happens when the block isn't as wide as the clip" },
        { key: "cpl_text_bg", label: "Text background", type: "color", default: "rgba(0,0,0,0.6)", tooltip: "Fill behind the title. Empty for none." },
        { key: "cpl_radius", label: "Corners (px)", type: "number", default: 14, min: 0, max: 400, tooltip: "Rounds the block's corners" }
    ];

    var CSS = ".spore-kit-clip_player { overflow: hidden; background: #000; transition: opacity .35s ease; }\n" +
        ".spore-kit-clip_player.is-idle { opacity: 0; }\n" +
        ".spore-cpl-video, .spore-cpl-frame { position: absolute; inset: 0; width: 100%; height: 100%; border: 0; }\n" +
        ".spore-cpl-text { position: absolute; left: 0; bottom: 0; max-width: 85%; padding: .5em .8em; box-sizing: border-box; border-top-right-radius: .5em; }\n" +
        ".spore-cpl-text div { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 700; }\n" +
        ".spore-cpl-text div + div { font-size: .75em; font-weight: 500; opacity: .85; }";

    function captions(box, cfg, clip) {
        K.clear(box);
        var tokens = { title: clip.title, creator: clip.creator, category: clip.category, views: Number(clip.views || 0).toLocaleString() };
        [cfg.cpl_title, cfg.cpl_sub].forEach(function (line) {
            var text = K.format(line, tokens).trim();
            if (text) { box.appendChild(K.make("div", "", text)); }
        });
        box.style.background = cfg.cpl_text_bg;
        box.style.display = box.children.length ? "" : "none";
    }

    function Player(host, cfg, ctx) {
        this.host = host;
        this.cfg = cfg;
        this.ctx = ctx;
        this.clips = [];
        this.at = -1;
        this.playing = false;
        /* false while OBS shows no scene with this overlay, also when OBS opens on another scene */
        this.shown = !(cfg.cpl_pause_hidden && root.obsstudio && root.document && root.document.hidden);
        this.turn = 0;          // each new clip; late answers and timers of older ones do nothing
        this.failed = 0;
        this.played = false;    // something has played since the overlay loaded
        this.usual = false;     // the usual clips were started and not stopped: a single clip goes back to them
        this.kept = null;       // where the usual clips were when a single clip took over: {clips, at}
        this.asked = {};
        this.box = K.make("div", "spore-cpl-text");
        this.video = K.make("video", "spore-cpl-video");
        this.video.setAttribute("playsinline", "");
        this.video.style.objectFit = cfg.cpl_fit;
        this.video.volume = cfg.cpl_volume / 100;
        host.appendChild(this.video);
        host.appendChild(this.box);
        host.style.borderRadius = cfg.cpl_radius + "px";
        host.classList.add("is-idle");
    }

    /* One question to Mycelian; done(answer or null). */
    Player.prototype.ask = function (event, data, done) {
        var id = event + "_" + Date.now() + "_" + Math.random().toString(36).slice(2, 8), asked = this.asked;
        if (!this.ctx.socket) { done(null); return; }
        asked[id] = done;
        setTimeout(function () { if (asked[id]) { delete asked[id]; done(null); } }, ANSWER_MS);
        this.ctx.socket.emit(event, Object.assign({ request_id: id }, data));
    };

    Player.prototype.answer = function (data) {
        var done = data && this.asked[data.request_id];
        if (done) { delete this.asked[data.request_id]; done(data); }
    };

    /* Start from the first clip (or play one clip: link is its address). */
    Player.prototype.start = function (link) {
        var self = this, cfg = this.cfg, turn = ++this.turn;
        if (!link) {
            this.usual = true;
            this.kept = null;
        } else if (!this.single && (this.playing || this.paused) && this.clips.length) {
            this.kept = { clips: this.clips, at: this.at };
        }
        this.clear();
        this.playing = true;
        this.single = !!link;
        this.clips = [];   /* hidden and shown again before the answer: ask again, don't go on with the old list */
        this.ask("clip_list_request", link ? { clip: link }
            : { channel: cfg.cpl_channel, order: cfg.cpl_order, period: cfg.cpl_period, count: cfg.cpl_count }, function (res) {
            if (turn !== self.turn) { return; }
            var clips = (res && res.clips) || [];
            if (clips.length) {
                self.clips = clips;
                self.at = -1;
                self.failed = 0;
                self.next();
                return;
            }
            /* No clips, or Twitch isn't connected yet: look again in a while. */
            self.stop();
            if (link) { self.back(); return; }   /* a wrong link: go on with the usual clips */
            if (cfg.cpl_autoplay && (cfg.cpl_loop || !self.played)) { self.retry = setTimeout(function () { self.start(); }, RETRY_MS); }
        });
    };

    /* After a single clip: the usual clips go on with the one that was cut off. */
    Player.prototype.back = function () {
        var kept = this.kept;
        this.kept = null;
        this.single = false;
        if (kept) {
            this.clips = kept.clips;
            this.at = Math.max(-1, kept.at - 1);
            this.failed = 0;
            this.next();
        } else if (this.usual || this.cfg.cpl_autoplay) { this.start(); }
    };

    /* Stopped by a rule: nothing to go back to. */
    Player.prototype.end = function () {
        this.usual = false;
        this.kept = null;
        this.stop();
    };

    Player.prototype.next = function () {
        var self = this, turn = ++this.turn;
        this.clear();
        this.at++;
        if (this.at >= this.clips.length || this.failed >= this.clips.length) {
            var broken = this.failed >= this.clips.length;
            var again = !this.single && (this.cfg.cpl_loop || (broken && this.cfg.cpl_autoplay && !this.played));
            this.stop();
            if (!broken) { this.ctx.emit("clips_finished", { count: this.clips.length }); }
            if (this.single) { this.back(); return; }
            this.usual = again;
            /* A new list each round, so new clips join in and random stays random. */
            if (again) { this.retry = setTimeout(function () { self.start(); }, broken ? RETRY_MS : 500); }
            return;
        }
        if (!this.shown) { this.paused = true; return; }
        this.playing = true;
        var clip = this.clips[this.at];
        if (!clip.own) { this.embed(clip, turn); return; }
        this.ask("clip_video_request", { clip_id: clip.id }, function (res) {
            if (turn !== self.turn) { return; }
            if (res && res.url) { self.play(clip, res.url, turn); } else { self.embed(clip, turn); }
        });
    };

    Player.prototype.began = function (clip) {
        this.played = true;
        captions(this.box, this.cfg, clip);
        this.host.classList.remove("is-idle");
        this.ctx.emit("clip_started", { title: clip.title, creator: clip.creator, url: clip.url });
    };

    Player.prototype.play = function (clip, url, turn) {
        var self = this, v = this.video, cfg = this.cfg, begun = false;
        var over = function () { if (turn === self.turn) { self.next(); } };
        v.style.display = "";
        v.muted = cfg.cpl_muted;
        v.onplaying = function () {
            if (begun || turn !== self.turn) { return; }
            begun = true;
            self.failed = 0;
            self.began(clip);
            if (cfg.cpl_max_s) { self.timer = setTimeout(over, cfg.cpl_max_s * 1000); }
        };
        v.onended = over;
        /* A video that won't load still has Twitch's player to fall back on. */
        v.onerror = function () { if (turn === self.turn) { v.onerror = null; if (begun) { over(); } else { self.embed(clip, turn); } } };
        v.src = url;
        var p = v.play();
        if (p && p.catch) {
            p.catch(function () {
                if (turn !== self.turn || v.muted) { return; }
                v.muted = true;   /* a browser that refuses sound without a click plays it muted */
                var again = v.play();
                if (again && again.catch) { again.catch(function () {}); }
            });
        }
    };

    Player.prototype.embed = function (clip, turn) {
        var self = this, cfg = this.cfg;
        this.video.style.display = "none";
        if (!clip.embed_url) { this.failed++; this.next(); return; }
        var here = (root.location && root.location.hostname) || "localhost";
        var frame = K.make("iframe", "spore-cpl-frame");
        frame.setAttribute("allow", "autoplay");
        frame.setAttribute("scrolling", "no");
        frame.src = clip.embed_url + "&parent=" + encodeURIComponent(here) + (here === "localhost" ? "" : "&parent=localhost") +
            "&autoplay=true&muted=" + (cfg.cpl_muted ? "true" : "false");
        this.host.insertBefore(frame, this.box);
        this.frame = frame;
        this.began(clip);
        /* Twitch's player doesn't say when a clip ends: go by its length, plus time to load. */
        var seconds = (Number(clip.duration) || 30) + 2.5;
        this.timer = setTimeout(function () { if (turn === self.turn) { self.next(); } },
            (cfg.cpl_max_s ? Math.min(cfg.cpl_max_s + 2.5, seconds) : seconds) * 1000);
    };

    Player.prototype.clear = function () {
        clearTimeout(this.timer);
        clearTimeout(this.retry);
        var v = this.video;
        v.onended = v.onerror = v.onplaying = null;
        try { v.pause(); } catch (e) { /* nothing loaded */ }
        v.removeAttribute("src");
        if (v.load) { v.load(); }
        if (this.frame && this.frame.parentNode) { this.frame.parentNode.removeChild(this.frame); }
        this.frame = null;
    };

    Player.prototype.stop = function () {
        this.turn++;
        this.clear();
        this.playing = false;
        this.paused = false;
        this.host.classList.add("is-idle");
    };

    Player.prototype.show = function (on) {
        if (!this.cfg.cpl_pause_hidden || on === this.shown) { return; }
        this.shown = on;
        if (!on && this.playing) {
            this.turn++;
            this.clear();
            this.paused = true;
            this.host.classList.add("is-idle");
        } else if (on && this.paused) {
            /* Back on screen: the clip that was cut off starts again. */
            this.paused = false;
            if (this.clips.length) { this.at = Math.max(-1, this.at - 1); this.next(); } else { this.start(); }
        }
    };

    K.define("clip_player", {
        fields: FIELDS,
        css: CSS,
        editor: {
            size: { w: 960, h: 540 },
            style: { font_size: 28, color: "#ffffff", font_family: "Arial" },
            content: ["cpl_channel", "cpl_title", "cpl_sub"],
            settings: [["Which clips", ["cpl_order", "cpl_period", "cpl_count"]],
                ["Playback", ["cpl_autoplay", "cpl_loop", "cpl_pause_hidden", "cpl_max_s", "cpl_volume", "cpl_muted"]]],
            design: [["Look", ["cpl_fit", "cpl_radius", "cpl_text_bg"]]],
            note: "The overlay plays your Twitch clips here."
        },
        mount: function (host, cfg, ctx) {
            var player = new Player(host, cfg, ctx);
            if (ctx.socket) {
                ctx.socket.on("clip_list", function (d) { player.answer(d); });
                ctx.socket.on("clip_video", function (d) { player.answer(d); });
            }
            if (root.addEventListener) {
                var told = false;
                root.addEventListener("obsSourceActiveChanged", function (ev) { told = true; player.show(!!(ev && ev.detail && ev.detail.active)); });
                if (root.document && root.document.addEventListener) {
                    root.document.addEventListener("visibilitychange", function () { if (!told && !root.document.hidden) { player.show(true); } });
                }
            }
            if (cfg.cpl_autoplay) { player.start(); }
            return {
                player: player,
                action: function (target, item) {
                    if (target === "clips_play") { player.start(); }
                    if (target === "clips_next" && player.clips.length) { player.next(); }
                    if (target === "clips_stop") { player.end(); }
                    if (target === "clips_play_one" && item && String(item.text || "").trim()) { player.start(String(item.text).trim()); }
                }
            };
        },
        sample: function (host, cfg) {
            host.style.borderRadius = cfg.cpl_radius + "px";
            host.style.background = "linear-gradient(135deg, #312e81, #0f172a 60%, #581c87)";
            var play = K.make("div", "", "\u25B6");
            play.style.cssText = "position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:72px;opacity:.55";
            host.appendChild(play);
            var box = K.make("div", "spore-cpl-text");
            captions(box, cfg, { title: "The jump nobody expected", creator: "MossyMika", category: "Just Chatting", views: 1234 });
            host.appendChild(box);
        }
    });
})(typeof window !== "undefined" ? window : null);
