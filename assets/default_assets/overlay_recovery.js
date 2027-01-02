/**
 * Shared overlay reconnect sync for Mycelian browser sources.
 *
 * Each page says which HTML and settings revision it shows (overlay_hello). When it is
 * behind, Mycelian answers overlay_reload or template_config_updated, so nobody has to
 * refresh the source in OBS.
 * Loaded by legacy templates and Spore Studio boilerplates.
 */
(function (global) {
    'use strict';

    var DEFAULT_SOCKET_OPTS = {
        reconnection: true,
        reconnectionDelay: 1000,
        reconnectionDelayMax: 2000,
        timeout: 20000,
        transports: ['websocket', 'polling']
    };

    // Reload waits for a playing alert, but never longer than this.
    var RELOAD_BUSY_MAX_MS = 120000;
    var RECOVERY_REPEAT_MS = 5000;

    function pageRevision() {
        var rev = global.__MYCELIAN_REV__;
        return rev && typeof rev === 'object' ? rev : null;
    }

    function pageRoute() {
        try {
            var path = decodeURIComponent((global.location && global.location.pathname) || '');
            return path.replace(/^\/+|\/+$/g, '').replace(/\.html?$/i, '');
        } catch (e) {
            return '';
        }
    }

    function isEmbedded() {
        try {
            return !!global.top && global.top !== global;
        } catch (e) {
            return true;
        }
    }

    function helloPayload() {
        var payload = { path: (global.location && global.location.pathname) || '' };
        var rev = pageRevision();
        if (rev) {
            payload.html = rev.html || '';
            payload.config = rev.config || '';
        }
        if (isEmbedded()) {
            payload.embed = true;
        }
        return payload;
    }

    function sayHello(socket) {
        try {
            socket.emit('overlay_hello', helloPayload());
        } catch (e) {}
    }

    /* True once per revision, so a page that keeps looking old can't reload in a loop. */
    function claimReload(rev) {
        var key = 'mycelian-reload:' + ((global.location && global.location.pathname) || '');
        try {
            if (global.sessionStorage.getItem(key) === rev) {
                return false;
            }
            global.sessionStorage.setItem(key, rev);
        } catch (e) {}
        return true;
    }

    var reloadTimer = null;

    /* An alert is playing here, or in a template inside this page (a scene reloads all of them). */
    function pageBusy(win) {
        if (win.MycelianOverlay && win.MycelianOverlay.busy) {
            return true;
        }
        var frames = win.document && win.document.querySelectorAll ? win.document.querySelectorAll('iframe') : [];
        for (var i = 0; i < frames.length; i++) {
            try {
                if (frames[i].contentWindow && pageBusy(frames[i].contentWindow)) {
                    return true;
                }
            } catch (e) { /* another website */ }
        }
        return false;
    }

    function reloadWhenIdle(rev) {
        if (reloadTimer || previewTokenFromUrl()) {
            return;
        }
        var waited = 0;
        // Spread out, so a dozen sources don't all reload in the same frame.
        var delay = 100 + Math.floor(Math.random() * 700);
        function attempt() {
            if (pageBusy(global) && waited < RELOAD_BUSY_MAX_MS) {
                waited += 1000;
                reloadTimer = setTimeout(attempt, 1000);
                return;
            }
            reloadTimer = null;
            if (claimReload(rev)) {
                global.location.reload();
            }
        }
        reloadTimer = setTimeout(attempt, delay);
    }

    function matchesService(data, services) {
        if (!services || !services.length) {
            return true;
        }
        if (!data || !data.service) {
            return true;
        }
        if (data.service === 'internet' || data.service === 'web_engine') {
            return true;
        }
        return services.indexOf(data.service) !== -1;
    }

    function runSporeRecovery() {
        try {
            if (typeof global.sporeLoadStatsCache === 'function') {
                global.sporeLoadStatsCache();
            }
            if (typeof global.sporeRefreshAllDataDisplays === 'function') {
                global.sporeRefreshAllDataDisplays();
            }
        } catch (e) {
            try {
                console.warn('[overlay-recovery] spore refresh failed', e);
            } catch (e2) {}
        }
    }

    function runRecovery(data, options) {
        options = options || {};
        runSporeRecovery();
        if (typeof options.onRecovery === 'function') {
            options.onRecovery(data);
            return;
        }
        if (typeof global.onMycelianOverlayRecovery === 'function') {
            global.onMycelianOverlayRecovery(data);
        }
    }

    function previewTokenFromUrl() {
        try {
            var m = /(?:\?|&)__preview_token=([^&]+)/.exec((global.location && global.location.search) || '');
            return m ? decodeURIComponent(m[1]) : '';
        } catch (e) {
            return '';
        }
    }

    /* ?mycelian_pretend=1: the page only shows what the overlay looks like (the Scenes canvas). */
    function pretendFromUrl() {
        try {
            return /[?&]mycelian_pretend=1(&|$)/.test((global.location && global.location.search) || '');
        } catch (e) {
            return false;
        }
    }

    function mergeSocketOptions(options) {
        var ioOpts = {};
        var key;
        for (key in DEFAULT_SOCKET_OPTS) {
            if (Object.prototype.hasOwnProperty.call(DEFAULT_SOCKET_OPTS, key)) {
                ioOpts[key] = DEFAULT_SOCKET_OPTS[key];
            }
        }
        if (options && options.socketOptions) {
            for (key in options.socketOptions) {
                if (Object.prototype.hasOwnProperty.call(options.socketOptions, key)) {
                    ioOpts[key] = options.socketOptions[key];
                }
            }
        }
        // Preview iframes (Spore Studio, Custom Sources) pass their preview token in
        // the handshake so the server links this socket to it (mock test events).
        var tok = previewTokenFromUrl();
        if (tok && !ioOpts.query) {
            ioOpts.query = { __preview_token: tok };
        }
        if (pretendFromUrl()) {
            ioOpts.query = Object.assign({}, ioOpts.query, { mycelian_pretend: '1' });
        }
        return ioOpts;
    }

    function installHandlers(socket, options) {
        options = options || {};
        if (!socket || typeof socket.on !== 'function') {
            return socket;
        }

        var wasConnected = !!socket.connected;
        var recoveredAt = 0;

        socket.on('overlay-recovery', function (data) {
            if (!matchesService(data, options.services)) {
                return;
            }
            // Mycelian's own startup message, right after this page synced by itself.
            if (data && data.service === 'web_engine' && Date.now() - recoveredAt < RECOVERY_REPEAT_MS) {
                return;
            }
            recoveredAt = Date.now();
            try {
                console.log('[overlay-recovery] sync', data);
            } catch (e0) {}
            runRecovery(data, options);
        });

        socket.on('connect', function () {
            sayHello(socket);
            if (typeof options.onConnect === 'function') {
                options.onConnect();
            }
            // Back after a gap: whatever was sent meanwhile is lost, so ask again.
            if (wasConnected) {
                recoveredAt = Date.now();
                setTimeout(function () {
                    if (socket.connected !== false) {
                        runRecovery({ service: 'web_engine', reason: 'reconnect' }, options);
                    }
                }, 250);
            }
            wasConnected = true;
        });
        if (socket.connected) {
            sayHello(socket);
        }

        socket.on('overlay_reload', function (data) {
            var rev = data && data.rev ? String(data.rev) : '';
            var mine = pageRevision();
            if (rev && !(mine && mine.html === rev)) {
                reloadWhenIdle(rev);
            }
        });

        socket.on('template_config_updated', function (data) {
            var mine = pageRevision();
            if (mine && data && data.config_rev && String(data.template).toLowerCase() === pageRoute().toLowerCase()) {
                mine.config = String(data.config_rev);
            }
        });

        socket.on('disconnect', function (reason) {
            if (typeof options.onDisconnect === 'function') {
                options.onDisconnect(reason);
            }
            // Socket.IO never retries by itself when the server closed the connection.
            if (reason === 'io server disconnect' && typeof socket.connect === 'function') {
                setTimeout(function () { socket.connect(); }, 1000);
            }
        });

        return socket;
    }

    function connect(url, options) {
        options = options || {};
        if (typeof global.io !== 'function') {
            throw new Error('Socket.IO client (io) is not loaded');
        }
        var socket = global.io(url, mergeSocketOptions(options));
        socket = installHandlers(socket, options);
        if (global.MycelianLog && typeof global.MycelianLog.attachSocket === 'function') {
            global.MycelianLog.attachSocket(socket);
        }
        return socket;
    }

    function requestChatBanner(socket, payload) {
        if (!socket || typeof socket.emit !== 'function') {
            return;
        }
        socket.emit('chat_banner_request', payload || {});
    }

    global.MycelianOverlay = {
        connect: connect,
        installHandlers: installHandlers,
        runSporeRecovery: runSporeRecovery,
        // For pages with settings built into their HTML: reload once per key, after a playing alert.
        reloadWhenIdle: reloadWhenIdle,
        requestChatBanner: requestChatBanner
    };
})(typeof window !== 'undefined' ? window : this);
