/* Shared Spore Studio runtime: copy into queue_alert.html and instant_alert.html */
        var SPORE_ANIM_CLASS_MAP = {
            fade: { in: 'spore-anim-fade-in', out: 'spore-anim-fade-out' },
            slideIn: { in: 'spore-anim-slidein', out: 'spore-anim-slideout' },
            slideOut: { in: 'spore-anim-slidein', out: 'spore-anim-slideout' },
            scaleIn: { in: 'spore-anim-scalein', out: 'spore-anim-scaleout' },
            scaleOut: { in: 'spore-anim-scalein', out: 'spore-anim-scaleout' },
            none: { in: '', out: '' }
        };
        /* Takes every entrance and exit class off a block and ends one that is still running. */
        function sporeClearAnimClasses(el) {
            el._sporeAnimRun = (el._sporeAnimRun || 0) + 1;
            var k;
            for (k in SPORE_ANIM_CLASS_MAP) {
                if (!Object.prototype.hasOwnProperty.call(SPORE_ANIM_CLASS_MAP, k)) { continue; }
                if (SPORE_ANIM_CLASS_MAP[k].in) { el.classList.remove(SPORE_ANIM_CLASS_MAP[k].in); }
                if (SPORE_ANIM_CLASS_MAP[k].out) { el.classList.remove(SPORE_ANIM_CLASS_MAP[k].out); }
            }
            el.style.animationDuration = '';
            el.style.animationTimingFunction = '';
        }
        /* A see-through block animates up to its own opacity, not to solid (--spore-op in the keyframes). */
        function sporeMarkOwnOpacity(el) {
            /* In the middle of an entrance or exit, which marked it, it is not the block's own. */
            if (/\bspore-anim-/.test(el.className || '')) { return; }
            var own = NaN;
            try { own = parseFloat(window.getComputedStyle(el).opacity); } catch (eOp) {}
            el.style.setProperty('--spore-op', isNaN(own) ? '1' : String(own));
        }
        /* Videos that play automatically start when their block appears, and every video stops
           when its block is hidden. A loop that is already running goes on. */
        function sporePlayShownVideos(el, restart) {
            if (typeof sporeSoundShown === 'function') { sporeSoundShown(el, restart); }
            var nodes = el.querySelectorAll('video.spore-video-visual');
            for (var i = 0; i < nodes.length; i++) {
                var v = nodes[i];
                if (!v.autoplay || v.closest('[data-spore-hidden="true"]')) { continue; }
                if (!v.paused && !v.ended && (v.loop || !restart)) { continue; }
                try {
                    v.currentTime = 0;
                    var p = v.play();
                    if (p && typeof p.catch === 'function') { p.catch(function () {}); }
                } catch (eVid) {}
            }
        }
        function sporePauseVideos(el) {
            var nodes = el.querySelectorAll('video.spore-video-visual');
            for (var i = 0; i < nodes.length; i++) {
                try { nodes[i].pause(); } catch (ePause) {}
            }
            if (typeof sporeSoundHidden === 'function') { sporeSoundHidden(el); }
        }
        /* Ends a volume fade that is still running. Returns it, or null: volume (where the fade
           leaves the sound) and done (what had to happen after a fade-out). */
        function sporeStopFade(au) {
            var fade = au._sporeFade;
            if (!fade) { return null; }
            clearInterval(fade.timer);
            au._sporeFade = null;
            return fade;
        }
        function sporeAnimClassFor(type, dir) {
            var m = SPORE_ANIM_CLASS_MAP[type] || SPORE_ANIM_CLASS_MAP.none;
            return dir === 'in' ? (m.in || '') : (m.out || '');
        }
        function sporeReadAnimConfig(el, override) {
            override = override || {};
            var g = function (key, attr, def) {
                if (override[key] !== undefined && override[key] !== null && override[key] !== '') {
                    return String(override[key]);
                }
                var v = el.getAttribute(attr);
                return v != null && v !== '' ? v : def;
            };
            var gi = function (key, attr, def) {
                if (override[key] !== undefined && override[key] !== null && override[key] !== '') {
                    var o = parseInt(String(override[key]), 10);
                    return isNaN(o) ? def : o;
                }
                var v = el.getAttribute(attr);
                var n = v != null && v !== '' ? parseInt(v, 10) : def;
                return isNaN(n) ? def : n;
            };
            return {
                animIn: g('animIn', 'data-spore-anim-in', 'none'),
                animOut: g('animOut', 'data-spore-anim-out', 'none'),
                animInMs: gi('animInMs', 'data-spore-anim-in-ms', 300),
                animOutMs: gi('animOutMs', 'data-spore-anim-out-ms', 300),
                delayMs: gi('delayMs', 'data-spore-anim-delay-ms', 0),
                easing: g('easing', 'data-spore-anim-easing', 'ease-out')
            };
        }
        function sporeAnimateIn(el, override, done) {
            if (!el) { if (done) { done(); } return; }
            var cfg = sporeReadAnimConfig(el, override);
            var cls = sporeAnimClassFor(cfg.animIn, 'in');
            sporeClearAnimClasses(el);
            if (!cls || cfg.animIn === 'none') { if (done) { done(); } return; }
            var ms = cfg.animInMs == null ? 300 : Math.max(0, cfg.animInMs);
            var animRun = el._sporeAnimRun;
            sporeMarkOwnOpacity(el);
            void el.offsetWidth;
            el.style.animationDuration = (ms / 1000) + 's';
            el.style.animationTimingFunction = cfg.easing || 'ease-out';
            el.classList.add(cls);
            setTimeout(function () {
                if (el._sporeAnimRun !== animRun) { return; } /* a newer animation took over */
                try { el.classList.remove(cls); } catch (e0) {}
                el.style.animationDuration = '';
                el.style.animationTimingFunction = '';
                if (done) { done(); }
            }, ms);
        }
        function sporeAnimateOut(el, override, done) {
            if (!el) { if (done) { done(); } return; }
            var cfg = sporeReadAnimConfig(el, override);
            var cls = sporeAnimClassFor(cfg.animOut, 'out');
            sporeClearAnimClasses(el);
            if (!cls || cfg.animOut === 'none') { if (done) { done(); } return; }
            var ms = cfg.animOutMs == null ? 300 : Math.max(0, cfg.animOutMs);
            var animRun = el._sporeAnimRun;
            sporeMarkOwnOpacity(el);
            void el.offsetWidth;
            el.style.animationDuration = (ms / 1000) + 's';
            el.style.animationTimingFunction = cfg.easing || 'ease-in';
            el.classList.add(cls);
            setTimeout(function () {
                if (el._sporeAnimRun !== animRun) { return; } /* a newer animation took over */
                try { el.classList.remove(cls); } catch (e1) {}
                el.style.animationDuration = '';
                el.style.animationTimingFunction = '';
                if (done) { done(); }
            }, ms);
        }
        function sporeShow(id, override) {
            var el = document.getElementById(id);
            if (!el) { return; }
            /* A show cancels a hide whose fade-out is still running. */
            el._sporeVisToken = (el._sporeVisToken || 0) + 1;
            var cfg = sporeReadAnimConfig(el, override);
            var showToken = el._sporeVisToken;
            var appears = el.getAttribute('data-spore-hidden') === 'true' || !!el._sporeLeaving;
            el._sporeLeaving = false;
            /* Laid out at once but invisible until the entrance delay ends. */
            el.style.visibility = cfg.delayMs > 0 ? 'hidden' : '';
            el.removeAttribute('data-spore-hidden');
            var run = function () {
                if (el._sporeVisToken !== showToken) {
                    /* A hide or a newer show took over. */
                    if (el.getAttribute('data-spore-hidden') === 'true') { el.style.visibility = ''; }
                    return;
                }
                el.style.visibility = '';
                sporeAnimateIn(el, override, null);
                sporePlayShownVideos(el, appears);
            };
            if (cfg.delayMs > 0) {
                setTimeout(run, cfg.delayMs);
            } else {
                run();
            }
        }
        function sporeHide(id, override) {
            var el = document.getElementById(id);
            if (!el) { return; }
            var au = null;
            if (el.tagName === 'AUDIO') {
                au = el;
            } else {
                au = el.querySelector('audio');
            }
            /* Already hidden: nothing to fade (audio still gets paused below). */
            if (!au && el.getAttribute('data-spore-hidden') === 'true') { return; }
            var token = el._sporeVisToken = (el._sporeVisToken || 0) + 1;
            el._sporeLeaving = true;
            function hideNow() {
                el._sporeLeaving = false;
                el.setAttribute('data-spore-hidden', 'true');
                el.style.visibility = '';
                sporePauseVideos(el);
            }
            function applyHidden() {
                /* A show since this hide (e.g. during an audio fade) cancels it. */
                if (el._sporeVisToken !== token) { return; }
                var cfg = sporeReadAnimConfig(el, override);
                var cls = sporeAnimClassFor(cfg.animOut, 'out');
                if (!cls || cfg.animOut === 'none') {
                    hideNow();
                    return;
                }
                sporeAnimateOut(el, override, function () {
                    if (el._sporeVisToken === token) { hideNow(); }
                });
            }
            /* Hidden when every sound in it has faded out. */
            var waits = 1;
            function quiet() {
                waits -= 1;
                if (waits === 0) { applyHidden(); }
            }
            if (typeof sporeFadeVideosOut === 'function') { waits += sporeFadeVideosOut(el, quiet); }
            if (!au) {
                quiet();
                return;
            }
            var oldFade = sporeStopFade(au);
            var fadeRaw = au.getAttribute('data-spore-audio-fade-out');
            var fadeMs = fadeRaw ? parseInt(fadeRaw, 10) : 0;
            if (!fadeMs || fadeMs <= 0 || isNaN(fadeMs)) {
                try { au.pause(); } catch (e1) {}
                quiet();
                return;
            }
            var steps = Math.max(8, Math.floor(fadeMs / 40));
            var iv = fadeMs / steps;
            var startVol = (typeof au.volume === 'number' && !isNaN(au.volume)) ? au.volume : 1;
            var step = startVol / steps;
            var fullVol = oldFade ? oldFade.volume : startVol;
            var n = 0;
            var t = setInterval(function () {
                n += 1;
                try {
                    au.volume = Math.max(0, startVol - step * n);
                } catch (e2) {}
                if (n >= steps) {
                    clearInterval(t);
                    au._sporeFade = null;
                    try { au.pause(); } catch (e4) {}
                    try {
                        au.volume = fullVol;
                    } catch (e3) {}
                    quiet();
                }
            }, iv);
            au._sporeFade = { timer: t, volume: fullVol, done: quiet };
        }
