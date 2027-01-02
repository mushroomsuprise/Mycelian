/*
 * The sound of a template inside a scene: everything it plays is turned down by its box's
 * volume, on top of the volume the template sets itself (fades included). A box that is muted
 * (or switched off by a connector) makes no sound at all.
 *
 * The overlay server puts this first in the page's <head>, with the box's volume in
 * window.__mycelianEmbedLevel (0 to 1). The scene page changes it later through
 * MycelianEmbedAudio.setLevel(). Covers audio and video elements, Web Audio, the browser's
 * voice, pages of Mycelian inside this page, and Twitch and YouTube players (those can only be
 * muted: another website's volume can't be changed from here).
 */
(function () {
    "use strict";

    function clampLevel(value) {
        var number = Number(value);
        return isFinite(number) ? Math.max(0, Math.min(1, number)) : 1;
    }

    function install(win, start) {
        if (!win || win.MycelianEmbedAudio) { return win && win.MycelianEmbedAudio; }
        var doc = win.document;
        var level = clampLevel(start);
        var inner = [];      /* the same script in same-origin pages inside this one */

        /* ---- audio and video elements: the page keeps reading and writing its own volume */
        var Media = win.HTMLMediaElement;
        var proto = Media && Media.prototype;
        var nativeVolume = proto && Object.getOwnPropertyDescriptor(proto, "volume");
        var nativeMuted = proto && Object.getOwnPropertyDescriptor(proto, "muted");
        var seen = [];       /* elements touched so far, for setLevel */
        var own = new WeakMap();

        function stateOf(el) {
            var state = own.get(el);
            if (!state) {
                state = { volume: nativeVolume.get.call(el), muted: nativeMuted.get.call(el), graph: false };
                own.set(el, state);
                seen.push(win.WeakRef ? new win.WeakRef(el) : { deref: function () { return el; } });
                if (seen.length > 200) { seen = seen.filter(function (ref) { return !!ref.deref(); }); }
            }
            return state;
        }

        function applyTo(el) {
            try {
                var state = stateOf(el);
                /* Played through Web Audio: the graph's own volume below already counts. */
                nativeVolume.set.call(el, state.graph ? state.volume : state.volume * level);
                nativeMuted.set.call(el, state.muted || level <= 0);
            } catch (err) { /* an element without sound */ }
        }

        if (nativeVolume && nativeVolume.set && nativeMuted && nativeMuted.set) {
            Object.defineProperty(proto, "volume", {
                configurable: true,
                enumerable: nativeVolume.enumerable,
                get: function () { return stateOf(this).volume; },
                set: function (value) {
                    var number = Number(value);
                    /* Out of range: the browser's own error. */
                    if (!(number >= 0 && number <= 1)) { nativeVolume.set.call(this, value); return; }
                    stateOf(this).volume = number;
                    applyTo(this);
                }
            });
            Object.defineProperty(proto, "muted", {
                configurable: true,
                enumerable: nativeMuted.enumerable,
                get: function () { return stateOf(this).muted; },
                set: function (value) {
                    stateOf(this).muted = !!value;
                    applyTo(this);
                }
            });
            var play = proto.play;
            proto.play = function () {
                applyTo(this);
                return play.apply(this, arguments);
            };
            var NativeAudio = win.Audio;
            if (NativeAudio) {
                /* new Audio(src) with autoplay never passes play() or the page. */
                win.Audio = function (src) {
                    var el = src === undefined ? new NativeAudio() : new NativeAudio(src);
                    applyTo(el);
                    return el;
                };
                win.Audio.prototype = NativeAudio.prototype;
            }
        }

        /* ---- Web Audio: one volume knob in front of each context's speakers */
        var Node_ = win.AudioNode && win.AudioNode.prototype;
        var knobs = new WeakMap();
        var allKnobs = [];

        function knobFor(speakers) {
            var context = speakers.context;
            var knob = knobs.get(context);
            if (!knob) {
                knob = context.createGain();
                knob.gain.value = level;
                knobs.set(context, knob);
                allKnobs.push(knob);
                connect.call(knob, speakers);
            }
            return knob;
        }

        function isSpeakers(target) {
            return !!(win.AudioDestinationNode && target instanceof win.AudioDestinationNode &&
                !(win.OfflineAudioContext && target.context instanceof win.OfflineAudioContext));
        }

        var connect = Node_ && Node_.connect;
        if (connect) {
            var disconnect = Node_.disconnect;
            Node_.connect = function (target) {
                if (!isSpeakers(target)) { return connect.apply(this, arguments); }
                var args = Array.prototype.slice.call(arguments);
                args[0] = knobFor(target);
                connect.apply(this, args);
                return target;
            };
            Node_.disconnect = function (target) {
                if (!isSpeakers(target)) { return disconnect.apply(this, arguments); }
                var args = Array.prototype.slice.call(arguments);
                args[0] = knobFor(target);
                return disconnect.apply(this, args);
            };
            [win.AudioContext, win.webkitAudioContext].forEach(function (Context) {
                var make = Context && Context.prototype.createMediaElementSource;
                if (!make || make.__mycelian) { return; }
                Context.prototype.createMediaElementSource = function (el) {
                    var node = make.apply(this, arguments);
                    stateOf(el).graph = true;
                    applyTo(el);
                    return node;
                };
                Context.prototype.createMediaElementSource.__mycelian = true;
            });
        }

        /* ---- the browser's voice */
        var Synth = win.SpeechSynthesis && win.SpeechSynthesis.prototype;
        if (Synth && Synth.speak) {
            var speak = Synth.speak;
            var cancel = Synth.cancel;
            var spoken = new WeakMap();
            var silent = [];
            /* Muted: some voices ignore volume 0, so it isn't spoken at all. The page still hears
               when it "starts" and "ends" after about the time it would take. */
            var pretend = function (line) {
                var entry = {};
                function tell(type) {
                    try { line.dispatchEvent(new win.Event(type)); } catch (err) { /* page is closing */ }
                }
                entry.timer = win.setTimeout(function () {
                    tell("start");
                    entry.timer = win.setTimeout(function () {
                        silent = silent.filter(function (item) { return item !== entry; });
                        tell("end");
                    }, Math.min(30000, 300 + String(line.text || "").length * 65));
                }, 0);
                silent.push(entry);
            };
            Synth.speak = function (line) {
                if (!line) { return speak.apply(this, arguments); }
                if (level <= 0) { pretend(line); return undefined; }
                var last = spoken.get(line);
                var page = last && Math.abs(last.sent - line.volume) < 0.0001 ? last.page : line.volume;
                line.volume = page * level;
                spoken.set(line, { page: page, sent: line.volume });
                return speak.call(this, line);
            };
            Synth.cancel = function () {
                silent.forEach(function (entry) { win.clearTimeout(entry.timer); });
                silent = [];
                return cancel.apply(this, arguments);
            };
        }

        /* ---- pages inside this page */
        function playerUrl(src) {
            var url;
            try { url = new win.URL(src, doc.baseURI); } catch (err) { return ""; }
            var host = url.hostname.toLowerCase();
            var key = "";
            if (/(^|\.)twitch\.tv$/.test(host)) { key = "muted"; }
            if (/(^|\.)youtube(-nocookie)?\.com$/.test(host)) { key = "mute"; }
            if (!key) { return ""; }
            var want = key === "mute" ? "1" : "true";
            if (url.searchParams.get(key) === want) { return ""; }
            url.searchParams.set(key, want);
            return url.href;
        }

        function applyToFrame(frame) {
            if (level <= 0) {
                var muted = playerUrl(frame.getAttribute("src") || "");
                if (muted) { frame.setAttribute("src", muted); }
            }
            if (!frame.__mycelianEmbedAudio) {
                frame.__mycelianEmbedAudio = true;
                frame.addEventListener("load", function () { adopt(frame); });
            }
            adopt(frame);
        }

        function adopt(frame) {
            try {
                var child = frame.contentWindow;
                if (!child || !child.document || child.MycelianEmbedAudio) { return; }
                inner.push(install(child, level));
            } catch (err) { /* another website */ }
        }

        function scan(root) {
            if (!root || root.nodeType !== 1 && root.nodeType !== 9) { return; }
            var tag = String(root.tagName || "").toUpperCase();
            if (tag === "AUDIO" || tag === "VIDEO") { applyTo(root); }
            if (tag === "IFRAME") { applyToFrame(root); }
            Array.prototype.forEach.call(root.querySelectorAll("audio, video"), applyTo);
            Array.prototype.forEach.call(root.querySelectorAll("iframe"), applyToFrame);
        }

        if (win.MutationObserver) {
            new win.MutationObserver(function (changes) {
                changes.forEach(function (change) {
                    if (change.type === "attributes") { scan(change.target); }
                    Array.prototype.forEach.call(change.addedNodes || [], scan);
                });
            }).observe(doc, { childList: true, subtree: true, attributes: true, attributeFilter: ["src"] });
        }
        scan(doc);

        win.MycelianEmbedAudio = {
            level: function () { return level; },
            /* A new box volume (0 to 1), from the scene page. */
            setLevel: function (value) {
                level = clampLevel(value);
                seen.forEach(function (ref) { var el = ref.deref(); if (el) { applyTo(el); } });
                allKnobs.forEach(function (knob) { try { knob.gain.value = level; } catch (err) { /* closed */ } });
                inner = inner.filter(function (child) {
                    try { child.setLevel(level); return true; } catch (err) { return false; }
                });
                scan(doc);
            }
        };
        return win.MycelianEmbedAudio;
    }

    install(window, window.__mycelianEmbedLevel);
})();
