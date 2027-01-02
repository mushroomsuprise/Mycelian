/* Spore Studio shared data/counter/control runtime (injected into overlays). */
(function () {
    if (typeof window === 'undefined') { return; }
    if (window.__sporeDataRuntimeLoaded) { return; }
    window.__sporeDataRuntimeLoaded = true;

    /* Style settings shared with the editor: long texts, number formats, slides, rotation. */
    var SBS = window.SporeBlockStyle || null;

    window.__sporeCounters = window.__sporeCounters || {};
    window.__sporeCounterMeta = window.__sporeCounterMeta || {};
    window.__sporeDataDisplays = window.__sporeDataDisplays || [];
    window.__sporeCounterImages = window.__sporeCounterImages || [];
    window.__sporeCounterLastRendered = window.__sporeCounterLastRendered || {};
    window.__sporeCounterImageLastSrc = window.__sporeCounterImageLastSrc || {};
    window.__sporeDisplayLastRendered = window.__sporeDisplayLastRendered || {};
    window.__sporeTwitchCache = window.__sporeTwitchCache || {};
    window.__sporeConfigCache = window.__sporeConfigCache || {};
    window.__sporeLastPayload = window.__sporeLastPayload || {};

    /* Live values read from an alert come from the alert on screen, chat values from the last chat
       message and so on, so the last event of each kind is kept apart. __sporeLastPayload.event
       is whatever came last. */
    var SPORE_EVENT_FAMILY = {
        next_alert: 'alert', instant_alert: 'alert', instant_alert_replay: 'alert', 'new-message': 'chat',
        chat_add_message: 'connector', alerts_paused: 'pause', alerts_resumed: 'pause', pause_status_update: 'pause'
    };
    var sporeLastOf = {};        /* family -> payload */
    var sporeLastAlertOn = {};   /* alert event -> payload */
    var sporeFamilies = new WeakMap();

    function sporeMarkFamily(payload, family) {
        if (payload && typeof payload === 'object') { sporeFamilies.set(payload, family || 'other'); }
        return payload;
    }

    function sporeRemember(payload, eventName) {
        payload = (payload && typeof payload === 'object') ? payload : (payload == null ? {} : { value: payload });
        window.__sporeLastPayload.event = payload;
        var family = SPORE_EVENT_FAMILY[eventName];
        /* Another event that carries an alert (a template's own output) is read as one. */
        sporeMarkFamily(payload, family || (payload.alert_type ? 'alert' : ''));
        if (family === 'alert') {
            sporeLastAlertOn[eventName] = payload;
            /* Overlays hear an alert twice: when it arrives and when its turn comes. The one this
               overlay's alert system shows counts. */
            var sys = window.__sporeAlertSystem;
            var shown = sporeFeedHookedEvent() || (sys === 'queue' ? 'next_alert' : sys === 'instant' ? 'instant_alert' : '');
            if (shown && eventName !== shown) { return payload; }
        }
        if (family) { sporeLastOf[family] = payload; }
        return payload;
    }

    /* Which kind of event a live value is read from ('' = not from an event). */
    function sporeSourceFamily(sourceId) {
        var sid = String(sourceId || '');
        if (sid.indexOf('alert.') === 0 || sid.indexOf('sub.') === 0) { return 'alert'; }
        if (sid === 'chat.message_text') { return 'connector'; }
        if (sid.indexOf('chat.') === 0) { return 'chat'; }
        return sid === 'alerts.paused' ? 'pause' : '';
    }

    function sporeIsBlank(payload) { return !payload || typeof payload !== 'object' || !Object.keys(payload).length; }

    /* The event a live value reads while *payload* is being handled: that one when it is the right
       kind, else the last one of the right kind. */
    function sporePayloadFor(sourceId, payload) {
        var family = sporeSourceFamily(sourceId);
        if (!family) { return payload; }
        var has = payload && typeof payload === 'object' ? sporeFamilies.get(payload) : undefined;
        if (has === family || (!has && !sporeIsBlank(payload))) { return payload; }
        return sporeLastOf[family] || (has ? {} : payload);
    }

    /* The event a live value reads on its own (a timer, a data display). ``events``: what the
       rule is read again on; one that only listens to the other alert event reads that one. */
    function sporeAmbientPayload(sourceId, events) {
        var last = (window.__sporeLastPayload && window.__sporeLastPayload.event) || {};
        var family = sporeSourceFamily(sourceId);
        if (!family || (!sporeFamilies.has(last) && !sporeIsBlank(last))) { return last; }
        if (family === 'alert') {
            var on = sporeFeedEvents(events).filter(function (ev) { return SPORE_EVENT_FAMILY[ev] === 'alert'; });
            if (on.length === 1) { return sporeLastAlertOn[on[0]] || {}; }
        }
        return sporeLastOf[family] || {};
    }

    function sporeFormatDisplay(value, format) {
        var fmt = (format == null || format === '') ? '{value}' : String(format);
        var v = (value == null) ? '' : String(value);
        return fmt.split('{value}').join(v);
    }

    function sporeFormatBoundToken(bound) {
        if (bound == null || bound === '') { return ''; }
        return String(bound);
    }

    function sporeFormatCounterDisplay(value, format, minBound, maxBound) {
        var fmt = (format == null || format === '') ? '{value}' : String(format);
        var v = (value == null) ? '' : String(value);
        return fmt
            .split('{value}').join(v)
            .split('{min}').join(sporeFormatBoundToken(minBound))
            .split('{max}').join(sporeFormatBoundToken(maxBound));
    }

    /* A counter's text with its numbers the way its block shows them. */
    function sporeBlockNumbers(el, value, format, minBound, maxBound) {
        if (!SBS || !SBS.numberFormat(el)) { return sporeFormatCounterDisplay(value, format, minBound, maxBound); }
        function num(v) { return v == null || v === '' ? '' : SBS.numberText(el, v); }
        return sporeFormatCounterDisplay(num(value), format, num(minBound), num(maxBound));
    }

    function sporeCoerceNumber(v, fallback) {
        if (v == null || v === '') { return fallback == null ? 0 : fallback; }
        var n = Number(v);
        return (typeof n === 'number' && !isNaN(n)) ? n : (fallback == null ? 0 : fallback);
    }

    /* Publish a widget result (wheel_result, timer_finished, ...) for other templates.
     * window.__sporeOutputs (compiled per template) says which outputs are enabled. */
    function sporeEmitOutput(event, elementId, data) {
        var table = window.__sporeOutputs;
        if (Array.isArray(table)) {
            var enabled = false;
            for (var i = 0; i < table.length; i++) {
                if (table[i].event === event && table[i].element_id === elementId) {
                    enabled = !!table[i].enabled;
                    break;
                }
            }
            if (!enabled) { return; }
        }
        if (typeof socket === 'undefined' || !socket || !socket.emit) { return; }
        var payload = {};
        Object.keys(data || {}).forEach(function (k) { payload[k] = data[k]; });
        payload.template = window.__sporeTemplateName || '';
        payload.elementId = elementId;
        if (sporeOutputHops) {
            if (sporeOutputHops >= SPORE_MAX_HOPS) {
                if (!sporeLoopWarned[event + elementId]) {
                    sporeLoopWarned[event + elementId] = true;
                    console.warn('[spore-studio] Stopped: rules keep setting each other off (' + event + ' of ' + elementId + ')');
                }
                return;
            }
            payload.hops = sporeOutputHops;
        }
        sporeSendSoon(event, payload);
    }

    /* How many results led to the one being handled now: rules that answer each other's results
       (A changes B, B changes A) stop after SPORE_MAX_HOPS instead of running for ever. */
    var SPORE_MAX_HOPS = 10;
    var sporeOutputHops = 0;
    var sporeLoopWarned = {};
    function sporeWithHops(hops, fn) {
        var before = sporeOutputHops;
        sporeOutputHops = hops;
        try { fn(); } finally { sporeOutputHops = before; }
    }
    function sporeHopsAfter(data) {
        return data && typeof data === 'object' && data.elementId != null ? (Number(data.hops) || 0) + 1 : 0;
    }

    /* Sends something that only makes sense now. Socket.IO would keep it for hours while Mycelian
       is closed and then switch the OBS scene in the middle of something else. */
    var SPORE_SEND_WITHIN_MS = 10000;
    var sporeUnsent = null;
    function sporeSendSoon(event, payload) {
        if (socket.connected !== false) { socket.emit(event, payload); return; }
        if (!sporeUnsent) {
            sporeUnsent = [];
            if (socket.on) {
                socket.on('connect', function () {
                    var list = sporeUnsent;
                    sporeUnsent = [];
                    list.forEach(function (row) {
                        if (Date.now() - row.at <= SPORE_SEND_WITHIN_MS) { socket.emit(row.event, row.payload); }
                    });
                });
            }
        }
        sporeUnsent.push({ at: Date.now(), event: event, payload: payload });
        if (sporeUnsent.length > 200) { sporeUnsent.shift(); }
    }

    /* setTimeout for a step of a rule. It belongs to the alert whose rules run now, so a skip
       stops it and calls onSkip (sporeLater in the overlay's own script). */
    function sporeStepLater(fn, ms, onSkip) {
        var hops = ms < 500 ? sporeOutputHops : 0;
        var run = hops ? function () { sporeWithHops(hops, fn); } : fn;
        return typeof sporeLater === 'function' ? sporeLater(run, ms, onSkip) : setTimeout(run, ms);
    }

    /* Ask Mycelian for a block's current state (the answer paints it) now and after every
       reconnect: what happened while the connection was down, or before Mycelian restarted,
       never arrives by itself. Each request goes out once, however many blocks want it. */
    var _sporeStateAsked = {};
    function sporeAskState(request, payload) {
        if (_sporeStateAsked[request] || typeof socket === 'undefined' || !socket || !socket.emit) { return; }
        _sporeStateAsked[request] = true;
        var ask = function () { socket.emit(request, payload); };
        ask();
        if (socket.on) { socket.on('connect', ask); }
    }

    /* ``payload``: the event being handled, for a live value (else the last one). */
    function sporeRandomDelta(spec, payload) {
        spec = spec || {};
        var kind = spec.kind || spec.type || 'fixed';
        if (kind === 'fixed') {
            return sporeCoerceNumber(spec.value, 1);
        }
        if (kind === 'random_int') {
            var minI = Math.floor(sporeCoerceNumber(spec.min, 0));
            var maxI = Math.floor(sporeCoerceNumber(spec.max, minI));
            if (maxI < minI) { var t = minI; minI = maxI; maxI = t; }
            return minI + Math.floor(Math.random() * (maxI - minI + 1));
        }
        if (kind === 'random_float') {
            var minF = sporeCoerceNumber(spec.min, 0);
            var maxF = sporeCoerceNumber(spec.max, minF);
            if (maxF < minF) { var t2 = minF; minF = maxF; maxF = t2; }
            var raw = minF + Math.random() * (maxF - minF);
            var dec = parseInt(spec.decimals, 10);
            if (!isNaN(dec) && dec >= 0) {
                var p = Math.pow(10, dec);
                return Math.round(raw * p) / p;
            }
            return raw;
        }
        if (kind === 'data_source') {
            return sporeResolveSource(
                {
                    kind: 'data_source',
                    source: spec.source,
                    source_id: spec.source_id,
                    runtime_path: spec.runtime_path,
                    runtime_key: spec.runtime_key,
                    twitch_binding: spec.twitch_binding,
                    twitch_path: spec.twitch_path,
                    tier_filter: spec.tier_filter,
                    alert_type_filter: spec.alert_type_filter,
                    fallback: spec.fallback
                },
                payload || window.__sporeLastPayload.event || {},
                window.__sporeLastPayload.ctx || {}
            );
        }
        return sporeCoerceNumber(spec.value, 1);
    }

    function sporePayloadKeyForSource(sourceId) {
        if (!sourceId) { return ''; }
        var map = window.__sporeAlertPayloadKeys || {};
        if (map[sourceId]) { return map[sourceId]; }
        var cmap = window.__sporeChatPayloadKeys || {};
        if (cmap[sourceId]) { return cmap[sourceId]; }
        if (sourceId.indexOf('alert.') === 0) {
            return sourceId.slice(6);
        }
        if (sourceId.indexOf('chat.') === 0) {
            return sourceId.slice(5);
        }
        return '';
    }

    /* The editor's name for an alert's kind ("bit" for a Twitch "cheer"). */
    function sporeAlertType(payload) { return SFC.alertType(payload); }

    function sporeNormalizeSubTier(tier) {
        if (tier == null || tier === '') { return null; }
        var n = Number(tier);
        if (typeof n === 'number' && !isNaN(n)) {
            if (n >= 1000) { return Math.floor(n / 1000); }
            if (n >= 1 && n <= 3) { return n; }
        }
        var s = String(tier).toLowerCase();
        if (s === '1000' || s === 'prime') { return 1; }
        if (s === '2000') { return 2; }
        if (s === '3000') { return 3; }
        return (typeof n === 'number' && !isNaN(n)) ? n : null;
    }

    function sporeTierMatches(filterTier, payloadTier) {
        var f = filterTier == null || filterTier === '' ? 'any' : String(filterTier);
        if (f === 'any') { return true; }
        var want = sporeNormalizeSubTier(f);
        var got = sporeNormalizeSubTier(payloadTier);
        if (want == null) { return true; }
        if (got == null) { return false; }
        return want === got;
    }

    function sporeResolveSubDelta(sourceId, spec, payload) {
        var fb = spec && spec.fallback != null ? sporeCoerceNumber(spec.fallback, 0) : 0;
        if (!payload || typeof payload !== 'object') { return fb; }
        if (!sporeTierMatches(spec.tier_filter, payload.tier)) { return fb; }
        var at = sporeAlertType(payload);
        if (sourceId === 'sub.new_sub') {
            if (at === 'sub') { return 1; }
            return fb;
        }
        if (sourceId === 'sub.resub') {
            if (at === 'resub') { return 1; }
            return fb;
        }
        if (sourceId === 'sub.gift_sub') {
            if (at === 'giftsub' || at === 'gift_sub') {
                var qty = payload.gift_qty != null ? payload.gift_qty : payload.quantity;
                return sporeCoerceNumber(qty, fb);
            }
            return fb;
        }
        return fb;
    }

    function sporeEffectiveSourceId(spec) {
        spec = spec || {};
        var sourceId = spec.source || '';
        if (sourceId === 'counter' || sourceId === 'counter.{id}') {
            return spec.source_id ? ('counter.' + spec.source_id) : '';
        }
        if (sourceId === 'config' || sourceId === 'config.{id}') {
            return spec.source_id ? ('config.' + spec.source_id) : '';
        }
        if (sourceId === 'runtime' || sourceId === 'runtime.{path}.{key}') {
            if (spec.runtime_path && spec.runtime_key) {
                return 'runtime.' + spec.runtime_path + '.' + spec.runtime_key;
            }
            return '';
        }
        if (sourceId === 'twitch' || sourceId === 'twitch.{binding_id}.{path}') {
            if (spec.twitch_binding && spec.twitch_path) {
                return 'twitch.' + spec.twitch_binding + '.' + spec.twitch_path;
            }
            return '';
        }
        if (sourceId === 'stats') {
            return spec.source_id ? ('stats.' + spec.source_id) : '';
        }
        if (sourceId === 'variable') {
            return spec.source_id ? ('variable.' + spec.source_id) : '';
        }
        return sourceId;
    }

    /* ---- Live values that tell this page themselves when they change: the stream and OBS
       (stream_state), the channel's numbers (channel_numbers) and the user's variables. ---- */
    var sporeStream = null;     /* {live, platforms, started_at (this computer's clock, ms), obs} */
    var sporeChannel = null;    /* {platforms: {twitch: {followers, ...}}, chat_messages} */
    var sporeVariables = {};    /* name -> value, for the ones that were answered */
    var sporeStreamHeard = [];  /* called after each stream_state */

    function sporeIsSelfUpdating(sid) { return /^(channel|obs|variable)\./.test(sid); }

    /* undefined: not known (yet), so what is on screen stays. */
    function sporeSelfValue(sid, spec) {
        var which = String((spec && spec.source_id) || '').trim();
        if (sid.indexOf('variable.') === 0) { return sporeVariables[sid.slice(9)]; }
        if (sid.indexOf('obs.') === 0 || sid === 'channel.is_live' || sid === 'channel.uptime') {
            if (!sporeStream) { return undefined; }
            var obs = sporeStream.obs || {};
            switch (sid) {
                case 'channel.is_live': return which ? (sporeStream.platforms || []).indexOf(which) >= 0 : !!sporeStream.live;
                case 'channel.uptime': return sporeStream.live ? Math.max(0, Math.floor((Date.now() - sporeStream.started_ms) / 1000)) : 0;
                case 'obs.scene': return obs.scene || null;
                case 'obs.in_scene': return which ? obs.scene === which : undefined;
                case 'obs.recording': return !!obs.recording;
                case 'obs.muted': return (obs.muted || {})[which];
            }
            return undefined;
        }
        if (!sporeChannel) { return undefined; }
        var name = sid.slice(8);
        if (name === 'chat_messages') { return sporeOr(sporeChannel.chat_messages, undefined); }
        var all = sporeChannel.platforms || {}, found;
        (which ? [which] : ['twitch', 'youtube', 'kick']).forEach(function (platform) {
            var value = (all[platform] || {})[name];
            if (value == null) { return; }
            if (typeof value === 'number') { found = (found || 0) + value; } else { found = found || value; }
        });
        return found;
    }

    /* What this page wants to know, asked now, after a reconnect and every minute (the app only
       reads the channel's numbers while a page asks). */
    var sporeSelfWanted = { names: {}, vars: {}, inputs: {} };
    var sporeSelfListens = {};
    function sporeWantSelf(kind, key) {
        var had = kind === 'state' ? sporeSelfWanted.state : sporeSelfWanted[kind][key];
        if (had) { return; }
        if (kind === 'state') { sporeSelfWanted.state = true; } else { sporeSelfWanted[kind][key] = true; }
        if (kind === 'inputs') { sporeSelfWanted.state = true; }
        sporeSelfWanted.fresh = true;
    }
    function sporeAskSelf(again) {
        var want = sporeSelfWanted, names = Object.keys(want.names), vars = Object.keys(want.vars);
        if (want.state && !again) { socket.emit('stream_state_request', { inputs: Object.keys(want.inputs) }); }
        if (names.length) { socket.emit('channel_numbers_request', { names: names }); }
        if (vars.length && !again) { socket.emit('overlay_variables_request', { names: vars }); }
    }
    function sporeListenSelf(what, event, fn) {
        if (!what || sporeSelfListens[event]) { return; }
        sporeSelfListens[event] = true;
        socket.on(event, function (data) {
            fn(data && typeof data === 'object' ? data : {});
            sporeValuesChanged();
        });
    }
    function sporeStreamState(data) {
        var next = Object.assign({}, sporeStream || { live: false, platforms: [], started_ms: 0 }, data);
        next.obs = Object.assign({}, (sporeStream || {}).obs, data.obs);
        if (data.started_at) {
            /* In this computer's time: OBS can run on another one, whose clock differs. */
            next.started_ms = Date.now() - Math.max(0, (Number(data.now) || Date.now() / 1000) - data.started_at) * 1000;
        } else if (data.live && !(sporeStream && sporeStream.live)) { next.started_ms = Date.now(); }
        sporeStream = next;
        sporeStreamHeard.forEach(function (fn) { fn(); });
    }
    function sporeWatchSelf() {
        var want = sporeSelfWanted;
        if (!want.fresh) { return; }
        want.fresh = false;
        sporeListenSelf(want.state, 'stream_state', sporeStreamState);
        sporeListenSelf(Object.keys(want.names).length, 'channel_numbers', function (data) { sporeChannel = data; });
        sporeListenSelf(Object.keys(want.vars).length, 'overlay_variables', function (data) { Object.assign(sporeVariables, data.values); });
        sporeListenSelf(Object.keys(want.vars).length, 'overlay_variable', function (data) {
            if (want.vars[data.name]) { sporeVariables[data.name] = data.value; }
        });
        sporeAskSelf();
        if (sporeSelfListens.asks) { return; }
        sporeSelfListens.asks = true;
        socket.on('connect', function () { sporeAskSelf(); });
        setInterval(function () { sporeAskSelf(true); }, 60000);
    }

    /* "Every few minutes" (source.timer), on this page's own clock. While live it counts from
       the start of the stream, so a reload doesn't move it; otherwise from when the page opened. */
    function sporeFeedTimer(feed) {
        var t = (feed.source && feed.source.timer) || {};
        var every = Math.max(0.1, sporeCoerceNumber(t.minutes, 15)) * 60000;
        var spread = Math.min(every / 2, Math.max(0, sporeCoerceNumber(t.spread, 0) * 60000));
        var opened = Date.now(), from = null, turn = 0, next = 0, waiting = null;
        function plan(now) {
            turn = Math.max(turn, Math.floor((now - from) / every)) + 1;
            next = from + turn * every + (Math.random() * 2 - 1) * spread;
            if (next <= now) { next = now + 1000; }
        }
        function look() {
            clearTimeout(waiting);
            var now = Date.now();
            var start = !t.only_live ? opened : sporeStream && sporeStream.live ? sporeStream.started_ms : null;
            if (start == null) { from = null; return; }  /* stream_state looks again */
            if (from == null || Math.abs(start - from) > 60000 || next - now > every + 2 * spread) {
                from = start;
                turn = 0;
                plan(now);
            } else if (now >= next) {
                var data = { count: turn, live: !!(sporeStream && sporeStream.live) };
                plan(now);
                sporeRemember(data, 'timer_tick');
                sporeFeedFire(feed, data, false, false, 'timer_tick');
            }
            /* Short waits: after a sleep or a clock change it is right again within half a minute. */
            waiting = setTimeout(look, Math.min(30000, Math.max(50, next - Date.now())));
        }
        sporeStreamHeard.push(look);
        look();
    }

    function sporeSpecPassesAlertFilters(spec, payload) {
        spec = spec || {};
        var atf = spec.alert_type_filter;
        if (atf && String(atf).toLowerCase() !== 'any') {
            if (sporeAlertType(payload) !== sporeAlertType({ type: atf })) { return false; }
        }
        var tf = spec.tier_filter;
        if (tf && String(tf) !== 'any') {
            var tier = payload && payload.tier;
            if (!sporeTierMatches(tf, tier)) { return false; }
        }
        return true;
    }

    function sporeOr(value, fallback) { return value == null ? fallback : value; }

    /* "Latest follower", "Top cheerer" and so on: read from the statistics (spore_stats.py). */
    var SPORE_PERSON_SOURCE = /^(latest|top)\.([a-z_]+)\.(username|amount|currency)$/;

    /* Where a live value that is read from Mycelian is: its path (may hold dots) and key.
       `people`: the document is one person, with their name and amount. */
    function sporeRuntimePlace(spec) {
        var sid = String((spec && spec.source) || '');
        var who = SPORE_PERSON_SOURCE.exec(sid);
        if (who) {
            return { people: true, key: who[3], path: 'statistics/' + who[1] + '/' + who[2] +
                (who[1] === 'top' ? '/' + (/^(today|week|month|all)$/.test(spec.top_period) ? spec.top_period : 'session') : '') };
        }
        if (sid === 'runtime' || sid === 'runtime.{path}.{key}') {
            return spec.runtime_path && spec.runtime_key ? { path: String(spec.runtime_path), key: String(spec.runtime_key) } : null;
        }
        var rest = sid.indexOf('runtime.') === 0 ? sid.slice(8) : '';
        var dot = rest.indexOf('.');
        return dot > 0 ? { path: rest.slice(0, dot), key: rest.slice(dot + 1) } : null;
    }

    /* Documents that live values read from the Database, kept here between reads. */
    var sporeDocs = {};
    function sporeLoadDoc(path, cb) {
        var d = sporeDocs[path] || (sporeDocs[path] = { doc: null, text: '', at: 0, wait: [] });
        if (cb) { d.wait.push(cb); }
        if (d.busy) { return; }
        d.busy = true;
        d.at = Date.now();
        sporeDbGet(path, function (doc, failed) {
            d.busy = false;
            var text = d.text;
            var first = !failed && !d.read && path.indexOf('statistics/') === 0;
            if (!failed) {
                d.read = true;
                d.doc = doc;
                d.text = SFC.text(doc);
            }
            var wait = d.wait;
            d.wait = [];
            wait.forEach(function (fn) { fn(); });
            if (d.text !== text || first) { sporeValuesChanged(); }
        });
    }

    /* Something live values read has changed: everything that shows one reads it again. */
    function sporeValuesChanged() {
        sporeRefreshAllDataDisplays();
        sporeFeedRefreshAllValues('change');
        sporeApplyTransforms();
    }

    function sporeResolveSource(spec, payload, ctx) {
        spec = spec || {};
        var kind = spec.kind || 'data_source';
        if (kind === 'fixed') {
            return spec.value;
        }
        if (kind === 'random_int' || kind === 'random_float') {
            return sporeRandomDelta(spec);
        }
        var sourceId = sporeEffectiveSourceId(spec);
        if (!sourceId && kind === 'data_source') { return spec.fallback; }
        if (sporeIsSelfUpdating(sourceId)) { return sporeOr(sporeSelfValue(sourceId, spec), spec.fallback); }
        payload = sporePayloadFor(sourceId, payload);

        var alertish = sourceId.indexOf('alert.') === 0 || sourceId.indexOf('sub.') === 0;
        if (alertish && !sporeSpecPassesAlertFilters(spec, payload)) {
            return spec.fallback != null ? spec.fallback : 0;
        }

        if (sourceId === 'sub.new_sub' || sourceId === 'sub.resub' ||
            sourceId === 'sub.gift_sub') {
            return sporeResolveSubDelta(sourceId, spec, payload);
        }

        if (sourceId === 'alerts.paused') {
            return !!(payload && payload.paused);
        }

        if (sourceId === 'alert.alert_type' && sporeAlertType(payload)) { return sporeAlertType(payload); }

        var pk = sporePayloadKeyForSource(sourceId);
        if (pk && payload && Object.prototype.hasOwnProperty.call(payload, pk)) {
            var pv = payload[pk];
            if (sourceId === 'chat.message_length' && typeof pv === 'string') {
                return pv.length;
            }
            return pv;
        }

        if (sourceId.indexOf('stats.') === 0) {
            var stats = (ctx && ctx.stats) || window.__sporeStatsCache || {};
            return sporeOr(stats[sourceId.slice(6)], spec.fallback);
        }

        if (sourceId.indexOf('chatbot.') === 0) {
            var cb = (ctx && ctx.chatbot) || window.__sporeChatbotCache || {};
            return sporeOr(cb[sourceId.slice(8)], spec.fallback);
        }

        if (sourceId.indexOf('counter.') === 0) {
            return sporeOr(window.__sporeCounters[sourceId.slice(8)], spec.fallback);
        }

        if (sourceId.indexOf('config.') === 0) {
            return sporeOr(window.__sporeConfigCache[sourceId.slice(7)], spec.fallback);
        }

        if (sourceId.indexOf('runtime.') === 0 || SPORE_PERSON_SOURCE.test(sourceId)) {
            var place = sporeRuntimePlace(spec);
            if (place) {
                var doc = (ctx && ctx.runtime && ctx.runtime[place.path]) ||
                    (sporeDocs[place.path] && sporeDocs[place.path].doc);
                return sporeOr(SFC.get(doc, place.key), spec.fallback);
            }
        }

        if (sourceId.indexOf('twitch.') === 0) {
            var tw = sourceId.slice(7);
            var dot2 = tw.indexOf('.');
            if (dot2 > 0) {
                var bid = tw.slice(0, dot2);
                var path = tw.slice(dot2 + 1);
                var cached = window.__sporeTwitchCache[bid];
                if (!cached) { return spec.fallback; }
                /* "data.0.login" is Twitch's own answer; ours holds it in its data. */
                return sporeOr(sporeOr(SFC.get(cached, path), SFC.get(cached.data, path)), spec.fallback);
            }
        }

        if (spec.fallback !== undefined) { return spec.fallback; }
        return null;
    }

    /* cb(doc, failed): doc is null for an empty path and for a read that failed. */
    function sporeDbGet(path, cb) {
        if (typeof socket === 'undefined' || !socket || !socket.emit) {
            if (cb) { cb(null); }
            return;
        }
        var done = false;
        var requestId = 'spore_get_' + Date.now() + '_' + Math.random().toString(36).slice(2, 10);
        function finish(data, failed) {
            if (done) { return; }
            done = true;
            try { socket.off('get_data', onResp); } catch (e) {}
            if (cb) { cb(data, !!failed); }
        }
        function onResp(res) {
            if (!res) { return; }
            if (res.request_id !== requestId) { return; }
            if (res.error) { finish(null, true); return; }
            if (res.data != null) { finish(res.data); return; }
            /* The server sends a plain doc back with path/request_id added; drop those so
               callers that write the doc back (counter persist) don't store them. */
            var doc = null;
            for (var k in res) {
                if (!Object.prototype.hasOwnProperty.call(res, k)) { continue; }
                if (k === 'path' || k === 'request_id' || k === 'etag' || k === 'ok' || k === 'data') { continue; }
                doc = doc || {};
                doc[k] = res[k];
            }
            finish(doc);
        }
        socket.on('get_data', onResp);
        socket.emit('get_data', { path: path, request_id: requestId });
        setTimeout(function () { finish(null, true); }, 8000);
    }

    /* Reads a block's saved state. A failed read is tried again, for ever or `tries` times; until
       one works nothing is saved to that path, or the block's empty start would replace the state. */
    var sporeUnreadPaths = {};
    function sporeDbLoad(path, cb, tries) {
        sporeDbGet(path, function (doc, failed) {
            if (!failed) {
                delete sporeUnreadPaths[path];
                cb(doc);
                return;
            }
            sporeUnreadPaths[path] = true;
            if (tries === 1) { cb(null); return; }
            setTimeout(function () { sporeDbLoad(path, cb, tries ? tries - 1 : 0); }, 5000);
        });
    }

    function sporeDbSet(path, data, cb) {
        if (typeof socket === 'undefined' || !socket || !socket.emit || sporeUnreadPaths[path]) {
            if (cb) { cb(false); }
            return;
        }
        socket.emit('set_data', { path: path, data: data });
        if (cb) { cb(true); }
    }

    var SPORE_VALUE_ANIM_CLASSES = [
        'spore-value-fade-in', 'spore-value-fade-out', 'spore-value-slide-in',
        'spore-value-bounce', 'spore-value-pulse'
    ];

    function sporeClearValueAnimationClasses(el) {
        if (!el || !el.classList) { return; }
        SPORE_VALUE_ANIM_CLASSES.forEach(function (c) { el.classList.remove(c); });
    }

    function sporeEaseProgress(t, easingName) {
        if (easingName === 'linear') { return t; }
        if (easingName === 'ease-in') { return t * t * t; }
        if (easingName === 'ease-in-out') {
            return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
        }
        return 1 - Math.pow(1 - t, 3);
    }

    /* Ends a number that is still ticking up: the newest value wins. */
    function sporeStopTick(el) {
        if (!el) { return; }
        el._sporeTickRun = (el._sporeTickRun || 0) + 1;
        if (SBS) { SBS.releaseText(el); }
    }

    /* format: text with {value}, or a function that turns the number into the whole text. */
    function sporeAnimateValueTick(elementId, startVal, endVal, format, spec, done, bounds) {
        var el = document.getElementById(elementId);
        if (!el) { if (done) { done(); } return; }
        sporeStopTick(el);
        var tickRun = el._sporeTickRun;
        var durMs = Math.max(0, spec.duration_ms != null ? spec.duration_ms : 500);
        var easing = spec.easing || 'ease-out';
        var startN = sporeCoerceNumber(startVal, 0);
        var endN = sporeCoerceNumber(endVal, startN);
        var fmt = format || '{value}';
        var minB = bounds && bounds.min;
        var maxB = bounds && bounds.max;
        function fmtN(n) {
            return typeof fmt === 'function' ? fmt(n) : sporeBlockNumbers(el, n, fmt, minB, maxB);
        }
        if (durMs === 0 || startN === endN) {
            if (typeof sporeSetText === 'function') {
                sporeSetText(elementId, fmtN(endN));
            } else {
                sporeSetTextContent(el, fmtN(endN));
            }
            if (done) { done(); }
            return;
        }
        /* A long text gets its size once, for the longest number on the way. */
        if (SBS) {
            SBS.holdText(el, [fmtN(startN), fmtN(endN)], function (text) { sporeSetTextContent(el, text); });
            if (SBS.fitMode(el)) { sporeSetTextContent(el, fmtN(startN)); }
        }
        var t0 = null;
        function frame(ts) {
            if (el._sporeTickRun !== tickRun) { return; }
            if (t0 == null) { t0 = ts; }
            var progress = Math.min((ts - t0) / durMs, 1);
            var at = startN + (endN - startN) * sporeEaseProgress(progress, easing);
            var current = SBS ? SBS.tickStep(el, at) : Math.round(at);
            sporeSetTextContent(el, fmtN(current));
            if (progress < 1) {
                requestAnimationFrame(frame);
            } else {
                if (SBS) { SBS.releaseText(el); }
                sporeSetTextContent(el, fmtN(endN));
                if (done) { done(); }
            }
        }
        requestAnimationFrame(frame);
    }

    function sporePlayValueAnimation(elementId, spec) {
        if (!spec || !spec.enabled) { return; }
        var el = document.getElementById(elementId);
        if (!el) { return; }
        var type = spec.type || 'fade-in';
        if (type === 'tick_up') { return; }
        var durMs = spec.duration_ms != null ? spec.duration_ms : 500;
        var easing = spec.easing || 'ease-out';
        el.style.setProperty('--spore-va-dur', (durMs / 1000) + 's');
        el.style.setProperty('--spore-va-ease', easing);
        /* The end of an earlier value's animation must not cut this one short. */
        var run = el._sporeValueRun = (el._sporeValueRun || 0) + 1;
        sporeClearValueAnimationClasses(el);
        sporeStartValuePulse(elementId, spec);
        if (typeof sporeMarkOwnOpacity === 'function') { sporeMarkOwnOpacity(el); }
        void el.offsetWidth;
        if (type === 'fade-in') {
            el.classList.add('spore-value-fade-out');
            setTimeout(function () {
                if (el._sporeValueRun !== run) { return; }
                el.classList.remove('spore-value-fade-out');
                el.classList.add('spore-value-fade-in');
                setTimeout(function () {
                    if (el._sporeValueRun === run) { el.classList.remove('spore-value-fade-in'); }
                }, durMs);
            }, Math.round(durMs / 2));
            return;
        }
        if (SBS) { SBS.slide(el, 'in', type === 'slide-in' ? 'value' : '', spec.side, spec.distance); }
        var cls = type === 'slide-in' ? 'spore-value-slide-in' :
            (type === 'bounce' ? 'spore-value-bounce' : 'spore-value-fade-in');
        el.classList.add(cls);
        setTimeout(function () {
            if (el._sporeValueRun === run) { el.classList.remove(cls); }
        }, durMs);
    }

    /* "Continuous pulse" runs the whole time; the animation for a new value plays over it. */
    function sporeStartValuePulse(elementId, spec) {
        var el = document.getElementById(elementId);
        if (!el || !spec || !spec.enabled || !spec.pulse) { return; }
        el.style.setProperty('--spore-va-dur', ((spec.duration_ms != null ? spec.duration_ms : 500) / 1000) + 's');
        el.style.setProperty('--spore-va-ease', spec.easing || 'ease-out');
        el.classList.add('spore-value-pulse');
    }

    function sporeStartValuePulses() {
        var metas = window.__sporeCounterMeta || {};
        Object.keys(metas).forEach(function (id) { sporeStartValuePulse(metas[id].elementId, metas[id].value_animation); });
        (window.__sporeDataDisplays || []).forEach(function (spec) { sporeStartValuePulse(spec.elementId, spec.value_animation); });
    }

    function sporeResolveCounterImageSrc(value, spec) {
        spec = spec || {};
        var n = sporeCoerceNumber(value, 0);
        var ranges = spec.ranges || [];
        for (var ri = 0; ri < ranges.length; ri++) {
            var row = ranges[ri];
            if (!row) { continue; }
            var lo = sporeCoerceNumber(row.min, 0);
            var hi = sporeCoerceNumber(row.max, lo);
            if (n >= lo && n <= hi && row.src) {
                return String(row.src);
            }
        }
        return spec.default_src != null ? String(spec.default_src) : '';
    }

    function sporeCounterImageNode(spec) {
        if (!spec || !spec.elementId) { return null; }
        var node = document.getElementById(spec.elementId);
        if (!node) { return null; }
        if (node.tagName === 'IMG') { return node; }
        return node.querySelector('img');
    }

    function sporeCounterImageTransitionActive(tr) {
        return tr && tr.enabled && tr.type && tr.type !== 'none';
    }

    function sporeEnsureCounterImageHost(img) {
        if (!img || !img.parentNode) { return img; }
        var parent = img.parentNode;
        if (parent.classList && parent.classList.contains('spore-counter-image-host')) {
            return parent;
        }
        /* It fills its block the way it did, as with the other transitions. */
        var drawn = window.getComputedStyle(img);
        var fit = drawn.objectFit || 'fill', focus = drawn.objectPosition || '', round = drawn.borderRadius || '';
        var host = document.createElement('div');
        host.className = 'spore-counter-image-host spore-element';
        if (img.classList) {
            img.classList.forEach(function (c) {
                if (c && c !== 'spore-element') { host.classList.add(c); }
            });
            img.classList.remove('spore-element');
        }
        ['left', 'top', 'width', 'height', 'zIndex'].forEach(function (prop) {
            if (img.style[prop]) {
                host.style[prop] = img.style[prop];
                img.style[prop] = (prop === 'width' || prop === 'height') ? '100%' : '0';
            }
        });
        ['transform', 'transformOrigin', 'opacity', 'visibility', 'borderStyle', 'borderWidth', 'borderColor', 'boxSizing'].forEach(function (prop) {
            if (img.style[prop]) { host.style[prop] = img.style[prop]; img.style[prop] = ''; }
        });
        var turned = img.style.getPropertyValue ? img.style.getPropertyValue('--spore-tf') : '';
        if (turned) { host.style.setProperty('--spore-tf', turned); img.style.removeProperty('--spore-tf'); }
        /* The wrapper is the block from now on: rules, show / hide and animations find it by the
           id and read its settings. */
        Array.prototype.slice.call(img.attributes || []).forEach(function (attr) {
            if (attr.name.indexOf('data-') !== 0) { return; }
            host.setAttribute(attr.name, attr.value);
            img.removeAttribute(attr.name);
        });
        host.id = img.id;
        img.removeAttribute('id');
        img.parentNode.insertBefore(host, img);
        host.appendChild(img);
        img.style.position = 'absolute';
        img.style.objectFit = fit;
        if (focus) { img.style.objectPosition = focus; }
        if (round && parseFloat(round)) { host.style.borderRadius = round; img.style.borderRadius = 'inherit'; }
        return host;
    }

    function sporeCounterImageAltLayer(host, primary) {
        if (!host) { return null; }
        if (host.__sporeCiAlt && host.__sporeCiAlt.parentNode === host) {
            return host.__sporeCiAlt;
        }
        var alt = document.createElement('img');
        alt.className = 'spore-counter-image-alt';
        alt.alt = primary.getAttribute('alt') || '';
        alt.style.opacity = '0';
        alt.style.objectFit = primary.style.objectFit;
        alt.style.objectPosition = primary.style.objectPosition;
        alt.style.borderRadius = primary.style.borderRadius;
        host.appendChild(alt);
        host.__sporeCiAlt = alt;
        return alt;
    }

    function sporeCiSetTiming(el, halfMs, ease) {
        el.style.setProperty('--spore-ci-dur', (halfMs / 1000) + 's');
        el.style.setProperty('--spore-ci-ease', ease || 'ease-out');
    }

    function sporeCiClearTiming(el) {
        el.style.removeProperty('--spore-ci-dur');
        el.style.removeProperty('--spore-ci-ease');
    }

    function sporeCiWaitAnimation(el, ms, done) {
        var finished = false;
        function finish() {
            if (finished) { return; }
            finished = true;
            if (done) { done(); }
        }
        function onEnd(ev) {
            if (ev && ev.target !== el) { return; }
            el.removeEventListener('animationend', onEnd);
            finish();
        }
        el.addEventListener('animationend', onEnd);
        setTimeout(finish, Math.max(16, ms) + 40);
    }

    function sporeCiClassPair(type) {
        var t = (type || 'fade').toLowerCase();
        if (t === 'slide') {
            return { out: 'spore-ci-slide-out', inn: 'spore-ci-slide-in' };
        }
        if (t === 'bounce') {
            return { out: 'spore-ci-bounce-out', inn: 'spore-ci-bounce-in' };
        }
        if (t === 'roll') {
            return { out: 'spore-ci-roll-out', inn: 'spore-ci-roll-in' };
        }
        return { out: 'spore-ci-fade-out', inn: 'spore-ci-fade-in' };
    }

    function sporeApplyCounterImageSrc(img, url, spec) {
        var tr = spec.range_transition || spec.transition;
        var key = spec.elementId;
        if (!img) { return; }
        /* Before any rule holds on to the picture. */
        if (sporeCounterImageTransitionActive(tr) && tr.type === 'crossfade') { sporeEnsureCounterImageHost(img); }
        var last = window.__sporeCounterImageLastSrc[key];
        var running = img._sporeCiRun;
        if (running) {
            if (url && running.url === url) { return; } /* already on its way */
            last = running.stop(); /* the picture on the block right now */
        }
        if (!url) {
            img.src = '';
            window.__sporeCounterImageLastSrc[key] = '';
            return;
        }
        if (!sporeCounterImageTransitionActive(tr) || last === url) {
            img.src = url;
            window.__sporeCounterImageLastSrc[key] = url;
            return;
        }
        if (last == null || last === '') {
            img.src = url;
            window.__sporeCounterImageLastSrc[key] = url;
            return;
        }

        var dur = Math.max(0, tr.duration_ms || 400);
        var ease = tr.easing || 'ease-out';
        var half = Math.max(16, Math.round(dur / 2));
        var type = (tr.type || 'fade').toLowerCase();
        var run = { url: url, stopped: false, shown: last };
        var end = function () {
            run.stopped = true;
            img._sporeCiRun = null;
        };
        img._sporeCiRun = run;
        window.__sporeCounterImageLastSrc[key] = url;

        if (type === 'crossfade') {
            var host = sporeEnsureCounterImageHost(img);
            var alt = sporeCounterImageAltLayer(host, img);
            var settle = function () {
                img.style.opacity = '1';
                img.style.transition = '';
                alt.style.opacity = '0';
                alt.style.transition = '';
            };
            run.stop = function () {
                end();
                settle();
                return run.shown;
            };
            var preload = new Image();
            preload.onload = function () {
                if (run.stopped) { return; }
                alt.src = url;
                alt.style.transition = 'opacity ' + dur + 'ms ' + ease;
                img.style.transition = 'opacity ' + dur + 'ms ' + ease;
                void alt.offsetWidth;
                alt.style.opacity = '1';
                img.style.opacity = '0';
                setTimeout(function () {
                    if (run.stopped) { return; }
                    img.src = url;
                    settle();
                    end();
                }, dur);
            };
            preload.onerror = function () {
                if (run.stopped) { return; }
                img.src = url;
                end();
            };
            preload.src = url;
            return;
        }

        var classes = sporeCiClassPair(type);
        run.stop = function () {
            end();
            img.classList.remove(classes.out);
            img.classList.remove(classes.inn);
            sporeCiClearTiming(img);
            return run.shown;
        };
        sporeCiSetTiming(img, half, ease);
        img.classList.add(classes.out);
        sporeCiWaitAnimation(img, half, function () {
            if (run.stopped) { return; }
            img.classList.remove(classes.out);
            img.src = url;
            run.shown = url;
            img.classList.add(classes.inn);
            sporeCiWaitAnimation(img, half, function () {
                if (run.stopped) { return; }
                run.stop();
            });
        });
    }

    function sporeApplyCounterImages(counterId) {
        var val = window.__sporeCounters[counterId];
        if (val == null) {
            var meta0 = window.__sporeCounterMeta[counterId];
            val = meta0 ? (meta0.initial_value || 0) : 0;
        }
        (window.__sporeCounterImages || []).forEach(function (spec) {
            if (!spec || spec.counter_id !== counterId) { return; }
            var url = sporeResolveCounterImageSrc(val, spec);
            var img = sporeCounterImageNode(spec);
            if (!img) { return; }
            sporeApplyCounterImageSrc(img, url, spec);
        });
    }

    function sporeCounterRender(counterId, opts) {
        var meta = window.__sporeCounterMeta[counterId];
        if (!meta) { return; }
        var val = window.__sporeCounters[counterId];
        if (val == null) { val = meta.initial_value || 0; }
        var displayMax = meta.max;
        if (sporeCounterUsesProgressive(meta)) {
            if (meta.min != null && val < meta.min) { val = meta.min; }
            var shown = sporeProgressiveBounds(val, meta.goals, meta.min);
            if (shown && val > shown.ceiling) {
                val = shown.ceiling;
                shown = sporeProgressiveBounds(val, meta.goals, meta.min);
            }
            displayMax = shown ? shown.activeGoal : meta.max;
        } else {
            if (meta.min != null && val < meta.min) { val = meta.min; }
            if (meta.max != null && val > meta.max) { val = meta.max; }
        }
        window.__sporeCounters[counterId] = val;
        var fmt = meta.format || '{value}';
        var skipAnim = opts && opts.skipAnimation;
        var anim = meta.value_animation;
        var prev = window.__sporeCounterLastRendered[counterId];
        if (prev == null) { prev = meta.initial_value || 0; }
        var afterText = function () {
            if (typeof sporeApplyCounterImages === 'function') {
                sporeApplyCounterImages(counterId);
            }
            if (typeof sporeUpdateProgressBars === 'function') {
                sporeUpdateProgressBars(counterId);
            }
        };
        /* A value that stayed the same (the counter is at its limit) has nothing to animate. */
        if (val === prev) { skipAnim = true; }
        if (!skipAnim && anim && anim.enabled && anim.type === 'tick_up' && meta.elementId) {
            sporeAnimateValueTick(
                meta.elementId, prev, val, fmt, anim, afterText,
                { min: meta.min, max: displayMax }
            );
        } else {
            var text = sporeBlockNumbers(meta.elementId ? document.getElementById(meta.elementId) : null, val, fmt, meta.min, displayMax);
            if (meta.elementId) { sporeStopTick(document.getElementById(meta.elementId)); }
            if (meta.elementId && typeof sporeSetText === 'function') {
                sporeSetText(meta.elementId, text);
            }
            if (!skipAnim && anim && anim.enabled && meta.elementId) {
                sporePlayValueAnimation(meta.elementId, anim);
            }
            afterText();
        }
        window.__sporeCounterLastRendered[counterId] = val;
        if (typeof sporeApplyTransforms === 'function') { sporeApplyTransforms(); }
        if (typeof sporeFeedRefreshCounterValues === 'function') { sporeFeedRefreshCounterValues(counterId, opts && opts.loading ? 'load' : 'change'); }
    }

    function sporeCounterPersist(counterId) {
        var meta = window.__sporeCounterMeta[counterId];
        if (!meta || !meta.persist) { return; }
        var path = meta.database_path;
        var key = meta.database_key || counterId;
        if (!path || meta.unread) { return; }
        var save = sporeCounterSaves[path] || (sporeCounterSaves[path] = { values: {}, changed: false, busy: false });
        save.values[key] = window.__sporeCounters[counterId];
        save.changed = true;
        if (!save.busy) { sporeCounterSaveNext(path, save); }
    }

    /* The counters of a template share one document. Only their own keys are sent, one save at a
       time, so two counters that change together can't put each other's old value back. */
    var sporeCounterSaves = {};
    function sporeCounterSaveNext(path, save) {
        if (typeof socket === 'undefined' || !socket || !socket.emit) { return; }
        var values = save.values, answered = false;
        save.values = {};
        save.changed = false;
        save.busy = true;
        function next(ok) {
            if (answered) { return; }
            answered = true;
            save.busy = false;
            if (ok === false) {
                /* Not saved: goes along with the next change. */
                for (var k in values) {
                    if (!Object.prototype.hasOwnProperty.call(save.values, k)) { save.values[k] = values[k]; }
                }
            }
            if (save.changed) { sporeCounterSaveNext(path, save); }
        }
        socket.emit('update_data', { path: path, data: values }, next);
        setTimeout(function () { next(false); }, 8000);
    }

    /* Counters are read one after the other. All of them wait from the first read on: one that
       counts before its turn would save its start value over the saved number. */
    function sporeMarkCountersUnread() {
        var metas = window.__sporeCounterMeta;
        Object.keys(metas).forEach(function (id) {
            var meta = metas[id];
            if (!meta.persist || meta.unread || meta.was_read) { return; }
            meta.unread = { from: sporeCoerceNumber(window.__sporeCounters[id], meta.initial_value || 0), replaced: false };
        });
    }

    /* 0.1 + 0.2 is 0.3, not 0.30000000000000004. */
    function sporeRoundSum(n) {
        return Math.abs(n) < 1e9 ? Math.round(n * 1e6) / 1e6 : n;
    }

    function sporeCounterHydrate(counterId, cb) {
        var meta = window.__sporeCounterMeta[counterId];
        if (!meta) { if (cb) { cb(); } return; }
        if (!meta.persist) {
            window.__sporeCounters[counterId] = meta.initial_value || 0;
            sporeCounterRender(counterId, { skipAnimation: true, loading: true });
            if (cb) { cb(); }
            return;
        }
        var path = meta.database_path;
        var key = meta.database_key || counterId;
        /* Until the read works the counter counts on but saves nothing (a failed read looks like
           an empty document). What it counted meanwhile is added to the saved value. */
        sporeMarkCountersUnread();
        var from = sporeCoerceNumber(window.__sporeCounters[counterId], meta.initial_value || 0);
        if (!meta.unread) { meta.unread = { from: from, replaced: false }; }
        sporeDbGet(path, function (doc, failed) {
            var val = sporeCoerceNumber(window.__sporeCounters[counterId], from);
            var wait = meta.unread;
            if (failed) {
                setTimeout(function () { sporeCounterHydrate(counterId); }, 5000);
            } else {
                var saved = meta.initial_value || 0;
                if (doc && typeof doc === 'object' && doc[key] != null) {
                    saved = sporeCoerceNumber(doc[key], saved);
                }
                var counted = wait ? val - wait.from : 0;
                val = wait && wait.replaced ? val : saved + counted;
                val = sporeRoundSum(val);
                meta.unread = null;
                meta.was_read = true;
                if (counted || (wait && wait.replaced)) {
                    window.__sporeCounters[counterId] = val;
                    sporeCounterPersist(counterId);
                }
            }
            window.__sporeCounters[counterId] = val;
            sporeCounterRender(counterId, { skipAnimation: true, loading: true });
            if (cb) { cb(); }
        });
    }

    function sporeNormalizeGoals(goals) {
        var out = [];
        (goals || []).forEach(function (raw) {
            var n = Number(raw);
            if (typeof n !== 'number' || isNaN(n)) { return; }
            if (out.length && n < out[out.length - 1]) { n = out[out.length - 1]; }
            if (out.length && n === out[out.length - 1]) { return; }
            out.push(n);
        });
        return out;
    }

    function sporeCounterUsesProgressive(meta) {
        return !!(meta && meta.progressive && sporeNormalizeGoals(meta.goals).length);
    }

    /* Active goal is the first goal above value, or the last goal once that
     * value has been reached. Floor is the previous goal (or min before the
     * first). Ceiling is always the last goal. */
    function sporeProgressiveBounds(value, goals, minBound) {
        goals = sporeNormalizeGoals(goals);
        if (!goals.length) { return null; }
        var val = sporeCoerceNumber(value, 0);
        var activeIndex = goals.length - 1;
        var i;
        for (i = 0; i < goals.length; i++) {
            if (goals[i] > val) {
                activeIndex = i;
                break;
            }
        }
        var floor = (minBound != null && minBound !== '') ? sporeCoerceNumber(minBound, 0) : null;
        if (activeIndex > 0) { floor = goals[activeIndex - 1]; }
        return {
            goals: goals,
            floor: floor,
            ceiling: goals[goals.length - 1],
            activeGoal: goals[activeIndex],
            activeIndex: activeIndex
        };
    }

    function sporeEmitProgressiveGoals(meta, counterId, before, val) {
        if (!sporeCounterUsesProgressive(meta) || !(val > before)) { return; }
        var goals = sporeNormalizeGoals(meta.goals);
        goals.forEach(function (goal, index) {
            if (!(goal > before && goal <= val)) { return; }
            var next = index + 1 < goals.length ? goals[index + 1] : null;
            sporeEmitOutput('goal_reached', meta.elementId, {
                counterId: counterId,
                value: val,
                goal: goal,
                max: goal,
                nextGoal: next,
                index: index
            });
        });
    }

    /* Replayed alerts play again but never count (counters, goals, lists, feeds). */
    function sporeIsReplay(payload) {
        return !!(payload && typeof payload === 'object' && payload.is_replay);
    }

    function sporeCounterAdjust(counterId, operation, deltaSpec, payload) {
        var meta = window.__sporeCounterMeta[counterId];
        if (!meta) { return; }
        if (sporeIsReplay(payload)) { return; }
        window.__sporeLastPayload.event = payload || {};
        var val = sporeCoerceNumber(window.__sporeCounters[counterId], meta.initial_value || 0);
        var before = val;
        var op = operation || 'increment';
        if (op === 'reset') {
            val = meta.initial_value || 0;
        } else if (op === 'set') {
            val = sporeCoerceNumber(sporeRandomDelta(deltaSpec, payload), val);
        } else {
            /* Never store something that isn't a number: the saved count would be lost. */
            var delta = sporeCoerceNumber(sporeRandomDelta(deltaSpec, payload), sporeCoerceNumber(deltaSpec && deltaSpec.fallback, 0));
            if (op === 'decrement') { delta = -delta; }
            val = sporeRoundSum(val + delta);
        }
        if (op === 'reset') {
            if (meta.min != null) { val = Math.max(meta.min, val); }
            if (sporeCounterUsesProgressive(meta)) {
                var resetBounds = sporeProgressiveBounds(val, meta.goals, meta.min);
                if (resetBounds && val > resetBounds.ceiling) { val = resetBounds.ceiling; }
            } else if (meta.max != null) {
                val = Math.min(meta.max, val);
            }
        } else if (sporeCounterUsesProgressive(meta)) {
            var live = sporeProgressiveBounds(before, meta.goals, meta.min);
            if (meta.min != null) { val = Math.max(meta.min, val); }
            if (live) {
                if (live.floor != null) { val = Math.max(live.floor, val); }
                val = Math.min(live.ceiling, val);
            }
        } else {
            if (meta.min != null) { val = Math.max(meta.min, val); }
            if (meta.max != null) { val = Math.min(meta.max, val); }
        }
        window.__sporeCounters[counterId] = val;
        if (meta.unread && (op === 'reset' || op === 'set')) { meta.unread.replaced = true; }
        if (op !== 'reset') { sporeEmitProgressiveGoals(meta, counterId, before, val); }
        sporeCounterRender(counterId);
        sporeCounterPersist(counterId);
        if (val !== before) {
            sporeEmitOutput('counter_changed', meta.elementId, {
                counterId: counterId, value: val, delta: sporeRoundSum(val - before)
            });
        }
    }

    function sporeResolveProgressMax(spec) {
        if (!spec) { return 100; }
        if (String(spec.max_kind || '').toLowerCase() === 'counter' && spec.max_counter_id) {
            var mv = window.__sporeCounters[spec.max_counter_id];
            if (mv == null) {
                var mmeta = window.__sporeCounterMeta[spec.max_counter_id];
                mv = mmeta ? (mmeta.initial_value || 0) : 0;
            }
            return sporeCoerceNumber(mv, 0);
        }
        if (spec.follow_counter_goals) {
            var goalMeta = window.__sporeCounterMeta[spec.counter_id];
            if (sporeCounterUsesProgressive(goalMeta)) {
                var goalCurrent = window.__sporeCounters[spec.counter_id];
                if (goalCurrent == null) { goalCurrent = goalMeta.initial_value || 0; }
                var goalBounds = sporeProgressiveBounds(goalCurrent, goalMeta.goals, goalMeta.min);
                if (goalBounds) { return goalBounds.activeGoal; }
            }
        }
        return sporeCoerceNumber(spec.max, 100);
    }

    /* Percent at which the near-goal effect starts (0-100); 90 when unset or not a number. */
    function sporeNearGoalThreshold(spec) {
        var raw = spec ? spec.near_goal_threshold : null;
        if (raw == null || raw === '') { return 90; }
        var n = Number(raw);
        if (!isFinite(n)) { return 90; }
        return Math.max(0, Math.min(100, n));
    }

    function sporeResolveNearGoalEffect(spec) {
        if (!spec) { return 'none'; }
        var effect = spec.near_goal_effect;
        if (effect == null || effect === '') {
            effect = spec.near_goal_pulse ? 'pulse' : 'none';
        }
        effect = String(effect).toLowerCase();
        if (effect === 'pulse' || effect === 'shimmer' || effect === 'scroll') {
            return effect;
        }
        return 'none';
    }

    function sporeApplyNearGoalEffect(fill, effect) {
        if (!fill || !fill.classList) { return; }
        fill.classList.remove(
            'spore-progress-near-goal',
            'spore-progress-near-pulse',
            'spore-progress-near-shimmer',
            'spore-progress-near-scroll'
        );
        if (effect === 'pulse') {
            fill.classList.add('spore-progress-near-pulse');
        } else if (effect === 'shimmer') {
            fill.classList.add('spore-progress-near-shimmer');
        } else if (effect === 'scroll') {
            fill.classList.add('spore-progress-near-scroll');
        }
    }

    function sporeCounterUnread(counterId) {
        var meta = counterId ? window.__sporeCounterMeta[counterId] : null;
        return !!(meta && meta.persist && !meta.was_read);
    }

    function sporeUpdateProgressBars(counterId) {
        var bars = window.__sporeProgressBars || [];
        if (!bars.length) { return; }
        bars.forEach(function (spec) {
            if (counterId && spec.counter_id !== counterId &&
                spec.max_counter_id !== counterId) {
                return;
            }
            var root = document.getElementById(spec.elementId);
            if (!root) { return; }
            var current = window.__sporeCounters[spec.counter_id];
            if (current == null) {
                var cmeta = window.__sporeCounterMeta[spec.counter_id];
                current = cmeta ? (cmeta.initial_value || 0) : 0;
            }
            current = sporeCoerceNumber(current, 0);
            if (spec.override_value != null) { current = sporeCoerceNumber(spec.override_value, 0); }
            var max = spec.override_max != null
                ? sporeCoerceNumber(spec.override_max, 100)
                : sporeResolveProgressMax(spec);
            var reached = max > 0 && current >= max;
            if (!spec.counter_id && spec.override_value == null) {
                /* A bar filled by rules has no value yet: the first one is where it starts. */
            } else if (sporeCounterUnread(spec.counter_id) || sporeCounterUnread(spec.max_counter_id)) {
                /* Saved numbers still to come: what shows now says nothing about the goal. */
            } else if (spec._goalReached === undefined) {
                spec._goalReached = reached;
            } else if (reached && !spec._goalReached) {
                spec._goalReached = true;
                sporeEmitOutput('goal_reached', spec.elementId, {
                    counterId: spec.counter_id, value: current, max: max
                });
            } else if (!reached) {
                spec._goalReached = false;
            }
            if (SBS) { SBS.paintBarText(root, current, max); }
            var pct = max > 0 ? Math.min(100, (current / max) * 100) : 0;
            var fill = root.querySelector('.spore-progress-fill');
            if (fill) {
                fill.style.width = pct + '%';
                fill.style.setProperty('--spore-pct', String(pct)); /* bars that fill up or round */
                var effect = sporeResolveNearGoalEffect(spec);
                if (effect !== 'none' && pct >= sporeNearGoalThreshold(spec)) {
                    sporeApplyNearGoalEffect(fill, effect);
                } else {
                    sporeApplyNearGoalEffect(fill, 'none');
                }
            }
        });
    }

    function sporeUpdateAllProgressBars() {
        sporeUpdateProgressBars(null);
    }

    function sporeRefreshDataDisplay(idx) {
        var spec = window.__sporeDataDisplays[idx];
        if (!spec) { return; }
        if (spec.feed) { return; }  /* a Data feed drives this display instead */
        var source = spec.source || {};
        var ctx = window.__sporeLastPayload.ctx || {};
        var payload = sporeAmbientPayload(sporeEffectiveSourceId(source), spec.refresh_on);
        sporeApplyDataDisplay(idx, sporeResolveSource(source, payload, ctx));
    }

    /* An event a data display is read again on. The alert this overlay plays comes from
       sporeFeedAlert when it is shown, not when it joins the queue. */
    function sporeDataDisplayEvent(eventName, data) {
        if (eventName === sporeFeedHookedEvent()) { return; }
        sporeRemember(data, eventName);
        sporeRefreshAllDataDisplays();
    }

    /* Paint a data display from an already-resolved value (shared with Data feeds). */
    function sporeApplyDataDisplay(idx, raw, textOverride) {
        var spec = window.__sporeDataDisplays[idx];
        if (!spec) { return; }
        var text;
        var block = spec.elementId ? document.getElementById(spec.elementId) : null;
        if (textOverride != null && textOverride !== '') {
            text = SBS ? SBS.numberInText(block, String(textOverride), raw) : String(textOverride);
        } else if (raw == null || raw === '') {
            text = spec.default_text != null ? String(spec.default_text) : '';
        } else {
            text = sporeFormatDisplay(SBS ? SBS.numberText(block, raw) : raw, spec.format || '{value}');
        }
        var anim = spec.value_animation;
        var elId = spec.elementId;
        if (!elId) { return; }
        var skipTick = false;
        if (anim && anim.enabled && anim.type === 'tick_up') {
            var prevD = window.__sporeDisplayLastRendered[elId];
            var endN = sporeCoerceNumber(raw, NaN);
            /* A rule's own text ("Ann cheered 100"): the number in it ticks. Written another way
               ("1,000") or not in it at all, the text shows at once. */
            var shownN = SBS ? SBS.numberText(block, raw) : String(raw);
            var at = textOverride != null && textOverride !== '' ? text.lastIndexOf(shownN) : -1;
            var tickFormat = at < 0 ? (spec.format || '{value}') : function (n) {
                return n === endN ? text : text.slice(0, at) + (SBS ? SBS.numberText(block, n) : n) + text.slice(at + shownN.length);
            };
            if (!isNaN(endN) && prevD != null && !isNaN(sporeCoerceNumber(prevD, NaN)) &&
                    (at >= 0 || textOverride == null || textOverride === '')) {
                sporeAnimateValueTick(elId, prevD, endN, tickFormat, anim);
                window.__sporeDisplayLastRendered[elId] = endN;
                skipTick = true;
            } else if (!isNaN(endN)) {
                window.__sporeDisplayLastRendered[elId] = endN;
            }
        }
        if (!skipTick) {
            sporeStopTick(document.getElementById(elId));
            if (typeof sporeSetText === 'function') {
                sporeSetText(elId, text);
            }
            if (anim && anim.enabled) {
                sporePlayValueAnimation(elId, anim);
            }
            if (raw != null && raw !== '' && !isNaN(sporeCoerceNumber(raw, NaN))) {
                window.__sporeDisplayLastRendered[elId] = sporeCoerceNumber(raw, 0);
            }
        }
    }

    function sporeRefreshAllDataDisplays() {
        for (var i = 0; i < window.__sporeDataDisplays.length; i++) {
            sporeRefreshDataDisplay(i);
        }
    }

    function sporeLoadStatsCache() {
        sporeDbGet('statistics/session', function (doc) {
            if (doc && typeof doc === 'object') {
                window.__sporeStatsCache = doc;
                sporeRefreshAllDataDisplays();
                if (typeof sporeFeedRefreshAllValues === 'function') { sporeFeedRefreshAllValues(); }
                if (typeof sporeApplyTransforms === 'function') { sporeApplyTransforms(); }
            }
        });
    }

    function sporeDispatchControlAction(action, data, templateName) {
        data = sporeMarkFamily(data || {});
        var a = action || '';
        if (a === 'pause_alerts') {
            if (socket) { socket.emit('pause_alerts', {}); }
            return;
        }
        if (a === 'resume_alerts') {
            if (socket) { socket.emit('resume_alerts', {}); }
            return;
        }
        if (a === 'toggle_alerts') {
            if (socket) { socket.emit('toggle_alerts', {}); }
            return;
        }
        if (a === 'skip_alert') {
            if (socket) { socket.emit('skip_alert', {}); }
            return;
        }
        if (a === 'clear_alert_queue') {
            if (socket) { socket.emit('clear_alert_queue', {}); }
            return;
        }
        if (a.indexOf('minigame_') === 0) {
            if (socket) { socket.emit('minigame_control', { op: a.slice(9) }); }
            return;
        }
        if (a.indexOf('queue_') === 0) {
            if (socket) { socket.emit('viewer_queue_control', { op: a.slice(6) }); }
            return;
        }
        if (a === 'ad_snooze' || a.indexOf('ad_run_') === 0) {
            if (socket) {
                socket.emit('ad_manager_control', a === 'ad_snooze' ? { op: 'snooze' } : { op: 'run', length: Number(a.slice(7)) || 60 });
            }
            return;
        }
        if (a.indexOf('spotify_') === 0 || a === 'sr_skip' || a === 'sr_clear') {
            if (socket) { socket.emit('spotify_control', { op: a.indexOf('spotify_') === 0 ? a.slice(8) : a }); }
            return;
        }
        if (a === 'instant_replay' || a === 'instant_replay_last') {
            if (socket) { socket.emit('instant_replay_request', { mode: a === 'instant_replay_last' ? 'last' : 'save' }); }
            return;
        }
        if (a === 'qa_next' || a === 'qa_hide' || a === 'qa_approve_next') {
            if (socket) { socket.emit('qa_control', { op: a.slice(3) }); }
            return;
        }
        if (a === 'refresh_alerts') {
            if (socket) { socket.emit('refresh-alerts', {}); }
            return;
        }
        if (a === 'counter_adjust') {
            var cid = data.target_counter_id || data.counter_id;
            if (cid) {
                sporeCounterAdjust(
                    cid,
                    data.operation || 'increment',
                    data.delta || { kind: 'fixed', value: 1 },
                    data
                );
            }
            return;
        }
        if (a === 'timer_start' || a === 'timer_pause' || a === 'timer_reset') {
            var tid = data.element_id || data.target_timer_id;
            if (tid && a === 'timer_start' && typeof sporeTimerStart === 'function') {
                sporeTimerStart(tid);
            } else if (tid && a === 'timer_pause' && typeof sporeTimerPause === 'function') {
                sporeTimerPause(tid);
            } else if (tid && a === 'timer_reset' && typeof sporeTimerReset === 'function') {
                sporeTimerReset(tid);
            }
            return;
        }
        if (a === 'element_show' && data.element_id) {
            sporeFeedSetVisible(data.element_id, 'show');
            return;
        }
        if (a === 'element_hide' && data.element_id) {
            sporeFeedSetVisible(data.element_id, 'hide');
            return;
        }
        if (a === 'element_toggle' && data.element_id) {
            sporeFeedSetVisible(data.element_id, 'toggle');
            return;
        }
        if (a === 'twitch_api_request' && data.endpoint) {
            if (socket) {
                socket.emit('twitch-api-request', {
                    endpoint: data.endpoint,
                    method: data.method || 'GET',
                    requestId: data.requestId || ('spore_ctrl_' + Date.now())
                });
            }
            return;
        }
        if (a === 'websocket_emit' && data.event_name) {
            var pl = data.payload || data.data || {};
            if (socket) { socket.emit(data.event_name, pl); }
            return;
        }
        if (a === 'streamdeck_forward') {
            if (socket) {
                socket.emit('streamdeck_template_action', {
                    templateName: templateName,
                    actionName: data.action_name || data.actionName || '',
                    data: data.data || {}
                });
            }
            return;
        }
        // Anything else has nothing to run here. Re-emitting '<template>_<action>' would loop:
        // the server broadcasts that event straight back to this listener.
    }

    window.sporeFormatDisplay = sporeFormatDisplay;
    window.sporeFormatCounterDisplay = sporeFormatCounterDisplay;
    window.sporeResolveSource = sporeResolveSource;
    window.sporeRandomDelta = sporeRandomDelta;
    window.sporeCounterAdjust = sporeCounterAdjust;
    window.sporeCounterHydrate = sporeCounterHydrate;
    window.sporeCounterRender = sporeCounterRender;
    window.sporeUpdateProgressBars = sporeUpdateProgressBars;
    window.sporeUpdateAllProgressBars = sporeUpdateAllProgressBars;
    window.sporePlayValueAnimation = sporePlayValueAnimation;
    window.sporeApplyCounterImages = sporeApplyCounterImages;
    window.sporeResolveCounterImageSrc = sporeResolveCounterImageSrc;
    window.sporeRefreshDataDisplay = sporeRefreshDataDisplay;
    window.sporeRefreshAllDataDisplays = sporeRefreshAllDataDisplays;
    window.sporeDataDisplayEvent = sporeDataDisplayEvent;
    window.sporeRemember = sporeRemember;
    window.sporeLoadStatsCache = sporeLoadStatsCache;
    window.sporeDispatchControlAction = sporeDispatchControlAction;
    window.sporeDbGet = sporeDbGet;
    window.sporeDbSet = sporeDbSet;

    window.__sporeClocks = window.__sporeClocks || [];
    window.__sporeTimers = window.__sporeTimers || {};
    window.__sporeClockIntervals = window.__sporeClockIntervals || [];
    window.__sporeTimerIntervals = window.__sporeTimerIntervals || {};

    function sporePad2(n) {
        n = Math.floor(n);
        return (n < 10 ? '0' : '') + n;
    }

    /* [[word]] in text shows that part highlighted (the block's highlight colours). */
    function sporeAccentHtml(text) {
        var safe = String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
        /* One wrapper keeps the line together in centred (flex) text blocks. */
        return '<span class="spore-accent-line">' +
            safe.replace(/\[\[([\s\S]*?)\]\]/g, '<span class="spore-accent">$1</span>') + '</span>';
    }

    /* ``rich``: the same text as typed in a rule, whose formatting tags (<b>, <br>...) work; names and
       other values from the event are marked in it and stay plain text (SporeFeedCore.richHtml). */
    function sporeSetTextContent(el, value, rich) {
        if (!el) { return; }
        var t = (value == null ? '' : String(value));
        if (rich != null && SFC && SFC.richHtml) {
            var html = SFC.richHtml(rich);
            if (html.indexOf('[[') >= 0) {
                html = '<span class="spore-accent-line">' +
                    html.replace(/\[\[([\s\S]*?)\]\]/g, '<span class="spore-accent">$1</span>') + '</span>';
            }
            var copies = el.classList && el.classList.contains('spore-marquee') ? el.querySelectorAll('.spore-marquee-text') : [SBS ? SBS.textHost(el) : el];
            for (var c = 0; c < copies.length; c++) { copies[c].innerHTML = html; }
            if (SBS) { SBS.textChanged(el); }
            return;
        }
        var accent = t.indexOf('[[') >= 0 && t.indexOf(']]') > t.indexOf('[[');
        if (el.classList && el.classList.contains('spore-marquee')) {
            var nodes = el.querySelectorAll('.spore-marquee-text');
            for (var i = 0; i < nodes.length; i++) {
                if (accent) { nodes[i].innerHTML = sporeAccentHtml(t); } else { nodes[i].textContent = t; }
            }
            return;
        }
        var host = SBS ? SBS.textHost(el) : el;
        if (accent) { host.innerHTML = sporeAccentHtml(t); } else { host.textContent = t; }
        if (SBS) { SBS.textChanged(el); }
    }

    /* Static text is rendered by the server; turn its [[...]] into highlights once. */
    function sporeAccentStaticText() {
        var nodes = document.querySelectorAll('.spore-element[data-spore-type="text"], .spore-marquee-text');
        for (var i = 0; i < nodes.length; i++) {
            var html = nodes[i].innerHTML;
            if (html.indexOf('[[') < 0) { continue; }
            nodes[i].innerHTML = '<span class="spore-accent-line">' +
                html.replace(/\[\[([\s\S]*?)\]\]/g, '<span class="spore-accent">$1</span>') + '</span>';
        }
    }

    function sporePatchSetText() {
        window.sporeSetText = function (id, value) {
            var el = document.getElementById(id);
            sporeSetTextContent(el, value);
        };
    }

    /* The text of clocks, timers and countdowns (spore_time_core.js, shared with the editor). */
    var STC = window.SporeTimeCore;

    function sporeInitClocks() {
        if (window.__sporeClockIntervals && window.__sporeClockIntervals.length) {
            for (var ci = 0; ci < window.__sporeClockIntervals.length; ci++) {
                clearInterval(window.__sporeClockIntervals[ci]);
            }
        }
        window.__sporeClockIntervals = [];
        var list = window.__sporeClocks || [];
        for (var i = 0; i < list.length; i++) {
            (function (spec) {
                var tick = function () {
                    var el = document.getElementById(spec.elementId);
                    if (!el) { return; }
                    sporeSetTextContent(el, STC.clockText(spec, new Date()));
                };
                tick();
                window.__sporeClockIntervals.push(setInterval(tick, 1000));
            })(list[i]);
        }
    }

    function sporeTimerStartBound(spec) {
        if (spec && spec.start_seconds != null && spec.start_seconds !== '') {
            return sporeCoerceNumber(spec.start_seconds, 0);
        }
        return sporeCoerceNumber(spec && spec.duration_seconds, 0);
    }

    function sporeTimerShownSeconds(spec, elapsed) {
        var mode = (spec && spec.mode) || 'count_down';
        /* A countdown to a clock time or date: what was left when it was paused, or is left now. */
        if (STC.isTarget(mode)) {
            return spec.left != null ? spec.left : STC.secondsLeft(sporeTimerTarget(spec), Date.now());
        }
        var total = Math.floor(sporeCoerceNumber(elapsed, 0));
        if (mode === 'count_up') { return Math.max(0, total); }
        /* Below 0 when a rule set a countdown to more than its start time. */
        return Math.max(0, sporeTimerStartBound(spec) - total);
    }

    function sporeFormatTimerElapsed(spec, elapsed) {
        return STC.timerText(spec && spec.format, sporeTimerShownSeconds(spec, elapsed));
    }

    /* The moment a countdown to a clock time or date is counting to. It is kept until it passed
       (the end must be seen), then worked out again: the next day's time comes by itself. */
    function sporeTimerTarget(spec) {
        var now = Date.now();
        if (spec.target == null || now >= spec.target) { spec.target = STC.target(spec, now); }
        return spec.target;
    }

    function sporeTimerClearInterval(id) {
        if (window.__sporeTimerIntervals[id]) {
            clearInterval(window.__sporeTimerIntervals[id]);
            delete window.__sporeTimerIntervals[id];
        }
    }

    function sporeTimerStopAt(id, spec, elapsed) {
        spec.elapsed = elapsed;
        spec.elapsed_base = elapsed;
        spec.running = false;
        spec.started_at = null;
        sporeTimerClearInterval(id);
        sporeTimerFinish(id, spec, elapsed);
    }

    /* The timer is over: what it shows from now on, its output and its OBS scene. */
    function sporeTimerFinish(id, spec, elapsed) {
        sporeTimerSetOver(id, spec, true);
        sporeEmitOutput('timer_finished', spec.elementId || id, {
            mode: spec.mode, elapsed: elapsed
        });
        /* "Switch OBS scene at zero" (Starting soon / Be right back kits). */
        var endEl = document.getElementById(spec.elementId || id);
        var scene = endEl ? String(endEl.getAttribute('data-spore-timer-end-scene') || '').trim() : '';
        if (scene && spec.mode !== 'count_up' && typeof socket !== 'undefined' && socket && socket.emit) {
            sporeSendSoon('obs_switch_scene', { scene: scene });
        }
    }

    function sporeTimerRender(id) {
        var spec = window.__sporeTimers[id];
        if (!spec) { return; }
        var el = document.getElementById(spec.elementId || id);
        if (!el) { return; }
        var elapsed = spec.elapsed || 0;
        var words = spec.over && spec.at_zero === 'text' ? String(spec.zero_text == null ? '' : spec.zero_text) : null;
        sporeSetTextContent(el, words != null ? words : sporeFormatTimerElapsed(spec, elapsed));
    }

    /* "At zero": over shows the text or hides the block, going on brings the time back.
       `quiet`: the overlay loads with a timer that is over already, so nothing plays. */
    function sporeTimerSetOver(id, spec, over, quiet) {
        var el = document.getElementById(spec.elementId || id);
        var was = !!spec.over;
        spec.over = over;
        if (el && spec.at_zero === 'hide' && over !== was) {
            if (!over) {
                if (spec.hid && el.getAttribute('data-spore-hidden') === 'true') { sporeFeedShow(el); }
            } else if (quiet) {
                el.setAttribute('data-spore-hidden', 'true');
                el.style.display = 'none';
            } else { sporeFeedHide(el); }
            spec.hid = over;
        }
        sporeTimerRender(id);
    }

    /* One step of a countdown to a clock time or date. */
    function sporeTimerTargetTick(id, spec) {
        var now = Date.now();
        var at = spec.target;
        var next = sporeTimerTarget(spec);
        if (at != null && now >= at && !spec.over) { sporeTimerFinish(id, spec, 0); }
        if (spec.over && next != null && now < next) { sporeTimerSetOver(id, spec, false); }
        sporeTimerRender(id);
    }

    function sporeTimerTick(id) {
        var spec = window.__sporeTimers[id];
        if (!spec || !spec.running) { return; }
        if (STC.isTarget(spec.mode)) { sporeTimerTargetTick(id, spec); return; }
        var base = spec.started_at != null ? spec.started_at : Date.now();
        if (spec.started_at == null) { spec.started_at = base; }
        var elapsed = (Date.now() - base) / 1000 + (spec.elapsed_base || 0);
        spec.elapsed = elapsed;
        if (spec.mode === 'count_up') {
            var limit = sporeCoerceNumber(spec.limit_seconds, 0);
            if (limit > 0 && elapsed >= limit) {
                sporeTimerStopAt(id, spec, limit);
                return;
            }
        } else {
            var startBound = sporeTimerStartBound(spec);
            if (elapsed >= startBound) {
                sporeTimerStopAt(id, spec, startBound);
                return;
            }
        }
        sporeTimerRender(id);
    }

    /* Where the timer stops by itself: its start time, or a count-up's limit (0 = never). */
    function sporeTimerEnd(spec) {
        return spec.mode === 'count_up' ? sporeCoerceNumber(spec.limit_seconds, 0) : sporeTimerStartBound(spec);
    }

    function sporeTimerIsOver(spec) {
        var end = sporeTimerEnd(spec);
        return !spec.running && end > 0 && (spec.elapsed || 0) >= end;
    }

    function sporeTimerStart(id) {
        var spec = window.__sporeTimers[id];
        if (!spec) { return; }
        /* Nothing left to go on with: it starts from the top. */
        if (sporeTimerIsOver(spec)) { spec.elapsed = 0; }
        spec.left = null;
        if (!spec.running) {
            spec.running = true;
            spec.started_at = Date.now();
            spec.elapsed_base = spec.elapsed || 0;
            if (!STC.isTarget(spec.mode)) { sporeTimerSetOver(id, spec, false); }
            sporeTimerSave(id, spec);
        }
        if (!window.__sporeTimerIntervals[id]) {
            window.__sporeTimerIntervals[id] = setInterval(function () {
                sporeTimerTick(id);
            }, 250);
        }
        sporeTimerTick(id);
    }

    function sporeTimerPause(id) {
        var spec = window.__sporeTimers[id];
        if (!spec) { return; }
        if (spec.running && spec.started_at != null) {
            spec.elapsed = (Date.now() - spec.started_at) / 1000 + (spec.elapsed_base || 0);
            spec.elapsed_base = spec.elapsed;
            if (STC.isTarget(spec.mode)) { spec.left = sporeTimerShownSeconds(spec, 0); }
        }
        spec.running = false;
        spec.started_at = null;
        sporeTimerClearInterval(id);
        sporeTimerSave(id, spec);
    }

    function sporeTimerReset(id) {
        var spec = window.__sporeTimers[id];
        if (!spec) { return; }
        spec.elapsed = 0;
        spec.elapsed_base = 0;
        spec.started_at = null;
        sporeTimerClearInterval(id);
        if (STC.isTarget(spec.mode)) {
            /* Nothing to start from: it shows the right time again. */
            spec.running = false;
            sporeTimerStart(id);
            return;
        }
        spec.running = !!spec.auto_start;
        sporeTimerSetOver(id, spec, false);
        if (spec.running) { sporeTimerStart(id); }
        sporeTimerSave(id, spec);
    }

    /* "Remember the time": where a timer is, written when it starts, pauses or is set, never
       while it runs. What was saved says it all (it ended when its time is up), so two open
       copies of an overlay write the same thing and can't push each other back. */
    function sporeTimerPath(id) {
        return (window.__sporeTemplateName || 'template') + '/timers/' + sporeSlugId(id);
    }

    function sporeTimerRemembers(spec) {
        return !!spec && String(spec.remember) === 'true' && !STC.isTarget(spec.mode);
    }

    function sporeTimerSave(id, spec) {
        if (!sporeTimerRemembers(spec)) { return; }
        if (!spec.loaded) { spec.touched = !spec.waiting; return; }
        spec.saved_at = Date.now();
        sporeDbSet(sporeTimerPath(id), {
            running: !!spec.running,
            started_at: spec.running ? spec.started_at : 0,
            elapsed: (spec.running ? spec.elapsed_base : spec.elapsed) || 0,
            updated_at: spec.saved_at
        });
    }

    /* Goes on from what was saved. A timer that ended meanwhile is over, without its output or
       OBS scene: that happened then, not now. */
    function sporeTimerRestore(id, spec, doc) {
        var running = doc.running === true && Number(doc.started_at) > 0;
        var elapsed = Math.max(-8640000, Number(doc.elapsed) || 0);
        var end = sporeTimerEnd(spec);
        spec.saved_at = Number(doc.updated_at) || 0;
        spec.elapsed_base = elapsed;
        spec.elapsed = elapsed;
        if (running) {
            /* A clock that was set back since: it starts counting from now. */
            spec.started_at = Math.min(Date.now(), Number(doc.started_at));
            spec.elapsed = elapsed + (Date.now() - spec.started_at) / 1000;
        } else { spec.started_at = null; }
        sporeTimerClearInterval(id);
        if (end > 0 && spec.elapsed >= end) {
            spec.elapsed = spec.elapsed_base = end;
            spec.running = false;
            spec.started_at = null;
            sporeTimerSetOver(id, spec, true, true);
            return;
        }
        spec.running = running;
        sporeTimerSetOver(id, spec, false);
        if (running) { sporeTimerStart(id); }
    }

    function sporeTimerLoad(id, spec) {
        /* A saved time that can't be read yet doesn't hold up a timer that starts by itself. */
        var late = setTimeout(function () {
            if (spec.loaded || spec.touched || !spec.auto_start) { return; }
            spec.waiting = true;
            sporeTimerStart(id);
            spec.waiting = false;
        }, 3000);
        sporeDbLoad(sporeTimerPath(id), function (doc) {
            clearTimeout(late);
            spec.loaded = true;
            /* Started, paused or set while the saved time was being read: that counts. */
            if (!spec.touched && doc && typeof doc === 'object' && doc.updated_at) { sporeTimerRestore(id, spec, doc); return; }
            if (!spec.touched && !spec.running && spec.auto_start) { sporeTimerStart(id); return; }
            if (spec.touched || spec.running) { sporeTimerSave(id, spec); }
        });
        /* A start or pause this copy missed while it was offline. */
        if (typeof socket === 'undefined' || !socket || !socket.on) { return; }
        socket.on('connect', function () {
            if (!spec.loaded) { return; }
            sporeDbGet(sporeTimerPath(id), function (doc, failed) {
                if (!failed && doc && Number(doc.updated_at) > (spec.saved_at || 0)) { sporeTimerRestore(id, spec, doc); }
            });
        });
    }

    function sporeInitTimers() {
        var ids = Object.keys(window.__sporeTimers || {});
        for (var i = 0; i < ids.length; i++) {
            var id = ids[i];
            var spec = window.__sporeTimers[id];
            if (spec && STC.isTarget(spec.mode)) {
                var at = sporeTimerTarget(spec);
                if (at != null && Date.now() >= at) { sporeTimerSetOver(id, spec, true, true); }
                sporeTimerStart(id);
                continue;
            }
            sporeTimerRender(id);
            if (sporeTimerRemembers(spec)) { sporeTimerLoad(id, spec); continue; }
            if (spec && spec.auto_start) { sporeTimerStart(id); }
        }
    }

    function sporeAttr(el, name, fallback) {
        if (!el) { return fallback; }
        var v = el.getAttribute(name);
        return (v == null || v === '') ? fallback : v;
    }

    /* A text the user may clear: '' stays '' (the line is hidden); the fallback is for overlays
       saved before the setting existed. */
    function sporeTextAttr(el, name, fallback) {
        var v = el ? el.getAttribute(name) : null;
        return v == null ? fallback : v;
    }

    function sporeFormatTokens(template, item) {
        var out = String(template == null ? '' : template);
        var data = item || {};
        Object.keys(data).forEach(function (k) {
            var val = data[k] == null ? '' : String(data[k]);
            out = out.split('{' + k + '}').join(val);
        });
        return out;
    }

    /* A chat command for {command} in a hint, always with its "!". */
    function sporeCommand(name, usual) { return '!' + String(name || usual).replace(/^!/, ''); }

    function sporeListRows(el) {
        return el ? el.querySelector('.spore-list-rows') : null;
    }

    /* Set while rows come from stored alerts: {age: milliseconds since that alert}. */
    var sporeFilling = null;

    /* "Fill with the last N when the overlay loads" (0: not). */
    function sporeListFillCount(el) { return Math.min(200, parseInt(sporeAttr(el, 'data-spore-list-fill', '0'), 10) || 0); }

    function sporeListPath(el) {
        return (window.__sporeTemplateName || 'template') + '/lists/' + sporeSlugId(el.id);
    }

    function sporeListPush(el, text, quiet) {
        var rows = sporeListRows(el);
        if (!rows) { return; }
        var max = parseInt(sporeAttr(el, 'data-spore-list-max', '8'), 10) || 8;
        var newest = sporeAttr(el, 'data-spore-list-newest', 'top');
        var gap = parseInt(sporeAttr(el, 'data-spore-list-gap', '4'), 10) || 0;
        var old = sporeFilling;
        if (old && rows.children.length >= max) { return; }
        var addAnim = quiet || old ? 'none' : sporeAttr(el, 'data-spore-list-add', 'fade');
        var row = document.createElement('div');
        row.className = 'spore-list-row';
        if (addAnim === 'slide') { row.classList.add('spore-list-in-slide'); }
        else if (addAnim === 'slide side') { row.classList.add('spore-list-in-side'); }
        else if (addAnim === 'bounce') { row.classList.add('spore-list-in-bounce'); }
        else if (addAnim !== 'none') { row.classList.add('spore-list-in-fade'); }
        row.style.marginBottom = gap + 'px';
        var rowBg = sporeAttr(el, 'data-spore-list-row-bg', '');
        var rowPad = parseFloat(sporeAttr(el, 'data-spore-list-row-pad', '0')) || 0;
        var rowRadius = parseFloat(sporeAttr(el, 'data-spore-list-row-radius', '0')) || 0;
        if (rowBg) { row.style.background = rowBg; }
        if (rowPad > 0) { row.style.padding = rowPad + 'px'; }
        if (rowRadius > 0) { row.style.borderRadius = rowRadius + 'px'; }
        row.textContent = text;
        if (!old) { sporeEmitOutput('list_row_added', el.id, { text: String(text) }); }
        /* A row from before the overlay loaded goes behind the ones that are there. */
        if ((newest === 'bottom') !== !!old) { rows.appendChild(row); }
        else { rows.insertBefore(row, rows.firstChild); }
        var live = Array.prototype.filter.call(rows.children, function (r) {
            return !r.classList.contains('spore-list-leaving');
        });
        while (live.length > max) {
            var victim = newest === 'bottom' ? live.shift() : live.pop();
            if (victim) { sporeListDrop(el, victim); }
        }
        var lifetime = parseFloat(sporeAttr(el, 'data-spore-list-lifetime', '0')) || 0;
        if (lifetime > 0) {
            setTimeout(function () {
                if (row.parentNode) { sporeListDrop(el, row); }
            }, lifetime * 1000 - (old ? old.age : 0));
        }
    }

    /* Replace every row from a list (first entry = newest), without add animations. */
    function sporeListReplace(el, entries) {
        var rows = sporeListRows(el);
        if (!rows) { return; }
        rows.textContent = '';
        el._sporeFillOff = true;
        var max = parseInt(sporeAttr(el, 'data-spore-list-max', '8'), 10) || 8;
        var list = (entries || []).slice(0, max);
        if (sporeAttr(el, 'data-spore-list-newest', 'top') !== 'bottom') { list.reverse(); }
        list.forEach(function (entry) {
            var payload = (entry && typeof entry === 'object') ? entry : { username: entry };
            sporeListPush(el, sporeListItem(el, payload, ''), true);
        });
    }

    function sporeListDrop(el, row) {
        if (!row || !row.parentNode) { return; }
        var anim = sporeAttr(el, 'data-spore-list-remove', 'fade');
        if (anim === 'none') {
            row.parentNode.removeChild(row);
            return;
        }
        row.classList.add('spore-list-leaving', 'spore-list-out-fade');
        setTimeout(function () {
            if (row.parentNode) { row.parentNode.removeChild(row); }
        }, 320);
    }

    function sporeListItem(el, payload, literal) {
        payload = payload || {};
        var textKey = sporeAttr(el, 'data-spore-list-text', 'username');
        var valueKey = sporeAttr(el, 'data-spore-list-value', 'value');
        var item = {
            username: payload[textKey] != null ? payload[textKey] : (payload.username || payload.message || literal || ''),
            value: payload[valueKey] != null ? payload[valueKey] : (
                payload.amount != null ? payload.amount :
                (payload.amt_cheered != null ? payload.amt_cheered :
                (payload.gift_qty != null ? payload.gift_qty : ''))
            )
        };
        Object.keys(payload).forEach(function (k) {
            if (item[k] == null) { item[k] = payload[k]; }
        });
        if (literal && !item.username) { item.username = literal; }
        var tmpl = sporeAttr(el, 'data-spore-list-template', '{username}');
        return sporeFormatTokens(tmpl, item);
    }

    function sporeListAdd(id, payload, literal) {
        var el = document.getElementById(id);
        if (!el) { return; }
        sporeListPush(el, sporeListItem(el, payload, literal));
    }

    function sporeListClear(id) {
        var el = document.getElementById(id);
        var rows = sporeListRows(el);
        if (rows) { rows.innerHTML = ''; }
        /* Cleared rows don't come back when the overlay loads again. */
        if (sporeListFillCount(el)) {
            el._sporeFillOff = true;
            sporeDbSet(sporeListPath(el), { cleared_at: Date.now() });
        }
        sporeEmitOutput('list_cleared', id, {});
    }

    function sporeWheelSegments(el) {
        try {
            var parsed = JSON.parse(el.getAttribute('data-spore-wheel-segments') || '[]');
            if (Array.isArray(parsed) && parsed.length) { return parsed; }
        } catch (e) {}
        return [
            { label: 'One', color: '#a855f7' },
            { label: 'Two', color: '#22c55e' }
        ];
    }

    function sporeWheelTextColor(color) {
        var m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(String(color || '').trim());
        if (!m) { return '#ffffff'; }
        var h = m[1];
        if (h.length === 3) { h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2]; }
        var lum = (0.299 * parseInt(h.substr(0, 2), 16) + 0.587 * parseInt(h.substr(2, 2), 16) +
            0.114 * parseInt(h.substr(4, 2), 16)) / 255;
        return lum > 0.6 ? '#111111' : '#ffffff';
    }

    function sporeWheelSvg(segments) {
        var n = segments.length;
        var esc = function (v) {
            return String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/</g, '&lt;')
                .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        };
        var pt = function (deg, r) {
            var rad = deg * Math.PI / 180;
            return (r * Math.sin(rad)).toFixed(3) + ' ' + (-r * Math.cos(rad)).toFixed(3);
        };
        var edges = SFC.wheelEdges(segments);
        var out = '<svg viewBox="-100 -100 200 200" width="100%" height="100%" style="display:block">';
        for (var i = 0; i < n; i++) {
            var seg = segments[i] || {};
            var color = seg.color || '#a855f7';
            var a0 = edges[i];
            var a1 = edges[i + 1];
            var fontSize = Math.max(6, Math.min(16, (2 * Math.PI * 55 * (a1 - a0) / 360) * 0.5));
            if (n === 1) {
                out += '<circle r="100" fill="' + esc(color) + '"/>';
            } else {
                out += '<path d="M0 0 L' + pt(a0, 100) + ' A100 100 0 ' + ((a1 - a0) > 180 ? 1 : 0) +
                    ' 1 ' + pt(a1, 100) + ' Z" fill="' + esc(color) + '"/>';
            }
            var label = String(seg.label == null ? '' : seg.label);
            if (label.length > 16) { label = label.slice(0, 15) + '\u2026'; }
            if (label) {
                var mid = (a0 + a1) / 2;
                out += '<text transform="rotate(' + mid.toFixed(3) + ') translate(0,-88) rotate(-90)" ' +
                    'text-anchor="end" dominant-baseline="central" font-size="' + fontSize.toFixed(2) +
                    '" font-weight="600" fill="' + sporeWheelTextColor(color) + '">' + esc(label) + '</text>';
            }
        }
        return out + '</svg>';
    }

    var SPORE_CLICK_LOOKAHEAD_MS = 64;
    var SPORE_CLICK_LATENCY_SEC = 0.028;
    var SPORE_CLICK_LATENCY_MAX = 0.08;
    var SPORE_POINTER_SVG = '<svg viewBox="0 0 24 28" width="22" height="26" aria-hidden="true">' +
        '<path d="M12 26 L2 4 H22 Z" fill="#ffffff" stroke="#111111" stroke-width="2" ' +
        'stroke-linejoin="round"/></svg>';
    var sporeClickCtx = null;
    var sporeClickGain = null;
    var sporeClickBuffer = null;
    var sporeClickBufferUrl = '';
    var sporeClickBufferOffset = 0;
    var sporeClickAudio = null;
    var sporePendingClicks = [];
    var sporeWheelJobs = {};

    function sporeOn(el, attr, fallback) {
        var raw = String(sporeAttr(el, attr, fallback ? 'true' : 'false')).toLowerCase();
        return raw !== 'false' && raw !== '0' && raw !== 'no' && raw !== 'off';
    }

    function sporeMod(deg) {
        return ((deg % 360) + 360) % 360;
    }

    function sporeCubic(x1, y1, x2, y2, t) {
        function sample(u, a, b) {
            var c = 3 * a;
            var d = 3 * (b - a) - c;
            var e = 1 - c - d;
            return ((e * u + d) * u + c) * u;
        }
        function slope(u, a, b) {
            var c = 3 * a;
            var d = 3 * (b - a) - c;
            var e = 1 - c - d;
            return (3 * e * u + 2 * d) * u + c;
        }
        var u = t;
        var i;
        for (i = 0; i < 8; i++) {
            var x = sample(u, x1, x2) - t;
            var dx = slope(u, x1, x2);
            if (Math.abs(dx) < 1e-6) { break; }
            u -= x / dx;
        }
        if (u < 0) { u = 0; }
        if (u > 1) { u = 1; }
        return sample(u, y1, y2);
    }

    function sporeEaseUnit(name, t) {
        if (t <= 0) { return 0; }
        if (t >= 1) { return 1; }
        if (name === 'linear') { return t; }
        if (name === 'ease-in') { return sporeCubic(0.42, 0, 1, 1, t); }
        if (name === 'ease-in-out') { return sporeCubic(0.42, 0, 0.58, 1, t); }
        if (name === 'ease') { return sporeCubic(0.25, 0.1, 0.25, 1, t); }
        return sporeCubic(0, 0, 0.58, 1, t);
    }

    function sporePlacePointer(pointer, pos) {
        pointer.innerHTML = SPORE_POINTER_SVG;
        pointer.style.top = 'auto';
        pointer.style.bottom = 'auto';
        pointer.style.left = 'auto';
        pointer.style.right = 'auto';
        pointer.style.margin = '0';
        pointer.style.transform = '';
        if (pos === 'bottom') {
            pointer.style.left = '50%';
            pointer.style.bottom = '6px';
            pointer.style.transform = 'translateX(-50%) rotate(180deg)';
        } else if (pos === 'left') {
            pointer.style.top = '50%';
            pointer.style.left = '6px';
            pointer.style.transform = 'translateY(-50%) rotate(-90deg)';
        } else if (pos === 'right') {
            pointer.style.top = '50%';
            pointer.style.right = '6px';
            pointer.style.transform = 'translateY(-50%) rotate(90deg)';
        } else {
            pointer.style.left = '50%';
            pointer.style.top = '6px';
            pointer.style.transform = 'translateX(-50%)';
        }
    }

    function sporeStyleWheelLabel(el, text, visible) {
        var label = el.querySelector('.spore-wheel-label');
        if (!label) { return; }
        if (!sporeOn(el, 'data-spore-wheel-result', true)) {
            label.style.display = 'none';
            label.textContent = '';
            return;
        }
        var place = sporeAttr(el, 'data-spore-wheel-result-place', 'bottom');
        label.style.display = visible ? 'block' : 'none';
        if (text != null) { label.textContent = text; }
        label.style.top = 'auto';
        label.style.bottom = 'auto';
        label.style.left = '0';
        label.style.right = '0';
        label.style.margin = '0';
        label.style.transform = '';
        label.style.color = sporeAttr(el, 'data-spore-wheel-result-color', '#ffffff');
        label.style.fontSize = (parseFloat(sporeAttr(el, 'data-spore-wheel-result-size', '14')) || 14) + 'px';
        label.style.fontFamily = sporeAttr(el, 'data-spore-wheel-result-font', 'Arial');
        label.style.fontWeight = sporeOn(el, 'data-spore-wheel-result-bold', false) ? '700' : '400';
        if (place === 'center') {
            label.style.top = '50%';
            label.style.transform = 'translateY(-50%)';
        } else if (place === 'top') {
            label.style.top = '28%';
        } else if (place === 'above') {
            label.style.bottom = '100%';
            label.style.marginBottom = '6px';
        } else if (place === 'below') {
            label.style.top = '100%';
            label.style.marginTop = '6px';
        } else {
            label.style.bottom = '8px';
        }
    }

    function sporeClearResultTimer(el) {
        if (el && el._sporeResultTimer) {
            clearTimeout(el._sporeResultTimer);
            el._sporeResultTimer = null;
        }
    }

    function sporeClickUrl(el) {
        var file = String(sporeAttr(el, 'data-spore-wheel-click-file', 'click.mp3'));
        file = file.replace(/^.*[\\/]/, '') || 'click.mp3';
        return '/assets/roulette/' + encodeURIComponent(file);
    }

    function sporeClickLatencySec() {
        var ctx = sporeClickCtx;
        var latency = 0;
        if (!ctx) { return SPORE_CLICK_LATENCY_SEC; }
        if (typeof ctx.outputLatency === 'number' && ctx.outputLatency > 0) { latency += ctx.outputLatency; }
        if (typeof ctx.baseLatency === 'number' && ctx.baseLatency > 0) { latency += ctx.baseLatency; }
        if (latency <= 0 || latency > SPORE_CLICK_LATENCY_MAX) { return SPORE_CLICK_LATENCY_SEC; }
        return latency;
    }

    function sporeEnsureClickGraph(volume) {
        var Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) { return null; }
        try {
            if (!sporeClickCtx) {
                sporeClickCtx = new Ctx();
                sporeClickGain = sporeClickCtx.createGain();
                sporeClickGain.connect(sporeClickCtx.destination);
            }
            if (sporeClickGain) { sporeClickGain.gain.value = volume; }
            if (sporeClickCtx.state === 'suspended') {
                sporeClickCtx.resume();
            }
        } catch (e) {
            return null;
        }
        return sporeClickCtx;
    }

    function sporeDecodeClick(ctx, arrayBuffer) {
        try {
            var result = ctx.decodeAudioData(arrayBuffer);
            if (result && typeof result.then === 'function') { return result; }
        } catch (e) { /* older webkit is callback-only */ }
        return new Promise(function (resolve, reject) {
            ctx.decodeAudioData(arrayBuffer, resolve, reject);
        });
    }

    function sporeTrimClickOffset(buffer) {
        sporeClickBufferOffset = 0;
        if (!buffer || !buffer.length) { return; }
        try {
            var data = buffer.getChannelData(0);
            var i = 0;
            while (i < data.length && Math.abs(data[i]) < 0.02) { i++; }
            var offset = i / buffer.sampleRate;
            if (offset > 0 && offset < 0.03) { sporeClickBufferOffset = offset; }
        } catch (e) {
            sporeClickBufferOffset = 0;
        }
    }

    function sporeLoadClickBuffer(url) {
        var ctx = sporeClickCtx;
        if (!ctx) { return; }
        fetch(url).then(function (response) {
            if (!response.ok) { throw new Error('click sound fetch failed'); }
            return response.arrayBuffer();
        }).then(function (buf) {
            return sporeDecodeClick(ctx, buf);
        }).then(function (decoded) {
            if (decoded && sporeClickBufferUrl === url) {
                sporeClickBuffer = decoded;
                sporeTrimClickOffset(decoded);
            }
        }).catch(function () { /* fall back to HTML audio */ });
    }

    function sporePrepareClick(el, volume) {
        var url = sporeClickUrl(el);
        sporeEnsureClickGraph(volume);
        if (!sporeClickAudio || sporeClickBufferUrl !== url) {
            sporeClickAudio = new Audio(url);
        }
        sporeClickAudio.volume = volume;
        if (sporeClickBufferUrl !== url) {
            sporeClickBufferUrl = url;
            sporeClickBuffer = null;
            sporeLoadClickBuffer(url);
        }
    }

    function sporeCancelFutureClicks(ownerId) {
        var now = sporeClickCtx ? sporeClickCtx.currentTime : 0;
        sporePendingClicks = sporePendingClicks.filter(function (item) {
            if (ownerId && item.owner !== ownerId) { return true; }
            if (item.src && item.when > now + 0.001) {
                try { item.src.stop(); } catch (e) {}
                return false;
            }
            return true;
        });
    }

    function sporePlayClickFallback(volume) {
        if (!sporeClickAudio) { return; }
        try {
            var node = sporeClickAudio.cloneNode(true);
            node.volume = volume;
            node.play().catch(function () {});
        } catch (e) {}
    }

    function sporeScheduleClick(delayMs, volume, ownerId) {
        try {
            var ctx = sporeEnsureClickGraph(volume);
            if (ctx && sporeClickBuffer && sporeClickGain) {
                var src = ctx.createBufferSource();
                src.buffer = sporeClickBuffer;
                src.connect(sporeClickGain);
                var when = ctx.currentTime + (delayMs / 1000) - sporeClickLatencySec();
                if (when < ctx.currentTime) { when = ctx.currentTime; }
                src.start(when, sporeClickBufferOffset);
                var item = { src: src, when: when, owner: ownerId };
                sporePendingClicks.push(item);
                src.onended = function () {
                    sporePendingClicks = sporePendingClicks.filter(function (row) {
                        return row.src !== src;
                    });
                };
                return;
            }
        } catch (e) {}
        var fallbackDelay = Math.max(0, delayMs - SPORE_CLICK_LATENCY_SEC * 1000);
        if (fallbackDelay < 16) { sporePlayClickFallback(volume); }
        else { setTimeout(function () { sporePlayClickFallback(volume); }, fallbackDelay); }
    }

    function sporeBorderHits(r0, r1, n, edges) {
        var hits = [];
        if (!(n > 0) || !(r1 > r0)) { return hits; }
        var slice = 360 / n;
        var i;
        for (i = 0; i < n; i++) {
            var target = sporeMod(-(edges ? edges[i] : i * slice));
            var k0 = Math.floor((r0 - target) / 360) + 1;
            var k1 = Math.floor((r1 - target) / 360);
            var k;
            for (k = k0; k <= k1; k++) {
                var rCross = target + 360 * k;
                if (rCross <= r0 || rCross > r1) { continue; }
                hits.push({ r: rCross, key: k + ':' + i });
            }
        }
        hits.sort(function (a, b) { return a.r - b.r; });
        return hits;
    }

    function sporeRotAt(job, tMs) {
        var u = tMs <= 0 ? 0 : (tMs >= job.ms ? 1 : sporeEaseUnit(job.easing, tMs / job.ms));
        return job.from + (job.to - job.from) * u;
    }

    function sporeScheduleWheelClicks(job, elapsed, frameDt) {
        var armBy = sporeClickLatencySec() * 1000 + Math.max(frameDt, 16);
        var sim = elapsed;
        var prev = sporeRotAt(job, sim);
        var walked = 0;
        var step = Math.max(8, frameDt);
        while (walked < SPORE_CLICK_LOOKAHEAD_MS) {
            var nextT = Math.min(job.ms, sim + step);
            if (nextT <= sim) { break; }
            var next = sporeRotAt(job, nextT);
            var paintAt = nextT - elapsed;
            if (paintAt <= armBy) {
                var hits = sporeBorderHits(prev, next, job.n, job.edges);
                if (hits.length) {
                    var span = next - prev;
                    var fracs = [];
                    var i;
                    for (i = 0; i < hits.length; i++) {
                        var frac = span > 0 ? (hits[i].r - prev) / span : 0;
                        if (frac < 0) { frac = 0; }
                        if (frac > 1) { frac = 1; }
                        fracs.push(frac);
                    }
                    var lastFrac = fracs[fracs.length - 1];
                    var dur = nextT - sim;
                    for (i = 0; i < hits.length; i++) {
                        if (job.keys[hits[i].key]) { continue; }
                        var delay = paintAt - (lastFrac - fracs[i]) * dur;
                        if (delay < 0) { delay = 0; }
                        if (delay > armBy) { continue; }
                        job.keys[hits[i].key] = true;
                        sporeScheduleClick(delay, job.volume, job.id);
                    }
                }
            }
            if (nextT >= job.ms) { break; }
            prev = next;
            sim = nextT;
            walked += step;
        }
    }

    function sporeCancelWheel(id) {
        var job = sporeWheelJobs[id];
        if (job && job.raf) { cancelAnimationFrame(job.raf); }
        delete sporeWheelJobs[id];
        sporeCancelFutureClicks(id);
    }

    function sporeShowWheelResult(el, labelText, gen) {
        if (!sporeOn(el, 'data-spore-wheel-result', true)) {
            sporeStyleWheelLabel(el, '', false);
            return;
        }
        var fmt = sporeAttr(el, 'data-spore-wheel-result-format', '{label}');
        var text = String(fmt).split('{label}').join(labelText || '');
        sporeStyleWheelLabel(el, text, true);
        var hold = parseFloat(sporeAttr(el, 'data-spore-wheel-result-hold', '0')) || 0;
        if (hold > 0) {
            el._sporeResultTimer = setTimeout(function () {
                if (el._sporeSpinGen !== gen) { return; }
                sporeStyleWheelLabel(el, '', false);
            }, hold * 1000);
        }
    }

    function sporePaintWheel(el) {
        var rotor = el.querySelector('.spore-wheel-rotor');
        if (!rotor) { return; }
        var segments = sporeWheelSegments(el);
        rotor.style.background = 'none';
        rotor.style.transition = 'none';
        rotor.innerHTML = sporeWheelSvg(segments);
        var rot = parseFloat(el.getAttribute('data-spore-wheel-rot') || '0') || 0;
        rotor.style.transform = 'rotate(' + rot + 'deg)';
        var pointer = el.querySelector('.spore-wheel-pointer');
        if (pointer) {
            sporePlacePointer(pointer, sporeAttr(el, 'data-spore-wheel-pointer', 'top'));
        }
        if (sporeOn(el, 'data-spore-wheel-click', true)) {
            var volume = parseFloat(sporeAttr(el, 'data-spore-wheel-click-volume', '0.2'));
            if (isNaN(volume)) { volume = 0.2; }
            sporePrepareClick(el, Math.max(0, Math.min(1, volume)));
        }
    }

    /* Slices for a draw: everyone in the list plus winners it leaves out (a giveaway takes its
       winners out of the pool before it says who won), each at a random spot. */
    function sporeWheelFill(el, names, winners) {
        var colors = ['#a855f7', '#22c55e', '#f59e0b', '#38bdf8', '#f43f5e', '#eab308'];
        var labels = (Array.isArray(names) ? names : []).map(function (name) { return SFC ? SFC.text(name) : String(name); });
        (Array.isArray(winners) ? winners : [winners]).forEach(function (winner) {
            var label = winner == null ? '' : (SFC ? SFC.text(winner) : String(winner));
            if (label && labels.indexOf(label) < 0) { labels.splice(Math.floor(Math.random() * (labels.length + 1)), 0, label); }
        });
        if (!labels.length) { return; }
        el.setAttribute('data-spore-wheel-segments', JSON.stringify(labels.map(function (label, n) {
            return { label: label, color: colors[n % colors.length] };
        })));
        sporePaintWheel(el);
    }

    function sporeWheelSpin(id, payload) {
        var el = document.getElementById(id);
        if (!el) { return; }
        var segments = sporeWheelSegments(el);
        var n = segments.length || 1;
        sporeCancelWheel(id);
        sporeClearResultTimer(el);
        sporePaintWheel(el);
        sporeStyleWheelLabel(el, '', false);
        var gen = (el._sporeSpinGen || 0) + 1;
        el._sporeSpinGen = gen;

        var forcedIdx = -1;
        if (payload && payload.label != null && String(payload.label) !== '') {
            var i;
            for (i = 0; i < n; i++) {
                if (String(segments[i].label) === String(payload.label)) { forcedIdx = i; break; }
            }
        }
        var ask = {
            template: window.__sporeTemplateName || '', element_id: id, segments: n, index: forcedIdx,
            vary: sporeOn(el, 'data-spore-wheel-variance', true),
            last: parseInt(el.getAttribute('data-spore-wheel-last') || '-1', 10)
        };
        var chances = SFC.wheelChances(segments);
        if (chances) { ask.chances = chances; }
        sporeWheelPick(ask, function (pick) {
            if (el._sporeSpinGen === gen) { sporeWheelTurn(el, segments, pick, ask.vary, gen); }
        });
    }

    /* Mycelian draws the winner, so every open copy of the overlay (two scenes, two PCs) shows the
       same one. Without an answer the page draws for itself. */
    function sporeWheelPick(ask, done) {
        var timer = null, finished = false;
        function finish(pick) {
            if (finished) { return; }
            finished = true;
            clearTimeout(timer);
            if (!pick || !(pick.index >= 0 && pick.index < ask.segments)) { pick = sporeWheelOwnPick(ask); }
            done(pick);
        }
        if (typeof socket === 'undefined' || !socket || !socket.emit || !socket.connected) { finish(null); return; }
        timer = setTimeout(function () { finish(null); }, 400);
        socket.emit('wheel_pick', ask, finish);
    }

    function sporeWheelOwnPick(ask) {
        var n = ask.segments;
        var idx = ask.index >= 0 ? ask.index : Math.floor(Math.random() * n);
        if (ask.index < 0 && ask.chances) {
            // With chances of its own a slice may win twice in a row, or the odds would be wrong.
            var left = Math.random() * ask.chances.reduce(function (sum, c) { return sum + c; }, 0);
            for (idx = 0; idx < n - 1 && left >= ask.chances[idx]; idx++) { left -= ask.chances[idx]; }
        } else if (ask.index < 0 && ask.vary && n > 1 && idx === ask.last) {
            idx = (idx + 1 + Math.floor(Math.random() * (n - 1))) % n;
        }
        return { index: idx, offset: Math.random(), turns: Math.random() };
    }

    function sporeWheelTurn(el, segments, pick, variance, gen) {
        var id = el.id;
        var n = segments.length || 1;
        var idx = pick.index;
        var edges = SFC.wheelEdges(segments);
        var slice = edges[idx + 1] - edges[idx];
        var jitter = 0;
        if (variance && n > 1) {
            jitter = (pick.offset * 2 - 1) * slice * 0.35;
        }
        var landing = sporeMod(360 - (edges[idx] + slice / 2 + jitter));
        var current = parseFloat(el.getAttribute('data-spore-wheel-rot') || '0') || 0;
        var delta = sporeMod(landing - sporeMod(current));
        if (delta === 0) { delta = 360; }
        var turns = variance ? (4 + Math.floor(pick.turns * 4)) : 5;
        var target = current + turns * 360 + delta;
        var ms = parseInt(sporeAttr(el, 'data-spore-wheel-ms', '4000'), 10) || 4000;
        if (ms < 200) { ms = 200; }
        var easing = sporeAttr(el, 'data-spore-wheel-easing', 'ease-out');
        var sound = sporeOn(el, 'data-spore-wheel-click', true);
        var volume = parseFloat(sporeAttr(el, 'data-spore-wheel-click-volume', '0.2'));
        if (isNaN(volume)) { volume = 0.2; }
        volume = Math.max(0, Math.min(1, volume));
        if (sound) { sporePrepareClick(el, volume); }

        var rotor = el.querySelector('.spore-wheel-rotor');
        if (rotor) {
            rotor.style.transition = 'none';
            rotor.style.transform = 'rotate(' + current + 'deg)';
        }
        var job = {
            id: id,
            from: current,
            to: target,
            ms: ms,
            easing: easing,
            n: n,
            edges: edges,
            volume: volume,
            keys: {},
            start: 0,
            lastTs: 0,
            raf: 0
        };
        sporeWheelJobs[id] = job;

        function frame(ts) {
            if (el._sporeSpinGen !== gen) { return; }
            if (!job.start) { job.start = ts; }
            var elapsed = ts - job.start;
            var frameDt = job.lastTs ? (ts - job.lastTs) : 16.67;
            job.lastTs = ts;
            if (frameDt < 0) { frameDt = 0; }
            if (frameDt > 50) { frameDt = 50; }
            if (elapsed >= ms) {
                if (rotor) { rotor.style.transform = 'rotate(' + target + 'deg)'; }
                el.setAttribute('data-spore-wheel-rot', String(target));
                el.setAttribute('data-spore-wheel-last', String(idx));
                delete sporeWheelJobs[id];
                var winner = segments[idx] || {};
                window.__sporeLastPayload.wheel = {
                    elementId: id,
                    index: idx,
                    label: winner.label || ''
                };
                sporeShowWheelResult(el, winner.label || '', gen);
                var result = Object.assign({}, window.__sporeLastPayload.wheel);
                if (pick.spin) { result.spin = pick.spin; }
                sporeEmitOutput('wheel_result', id, result);
                return;
            }
            var rot = sporeRotAt(job, elapsed);
            if (rotor) { rotor.style.transform = 'rotate(' + rot + 'deg)'; }
            if (sound) { sporeScheduleWheelClicks(job, elapsed, frameDt); }
            job.raf = requestAnimationFrame(frame);
        }
        job.raf = requestAnimationFrame(frame);
    }

    function sporePaintNowPlaying(el, data) {
        data = data || {};
        var show = function (attr) {
            var v = String(sporeAttr(el, attr, 'true')).toLowerCase();
            return v !== 'false' && v !== '0' && v !== 'no';
        };
        var art = el.querySelector('.spore-np-art');
        var title = el.querySelector('.spore-np-title');
        var artist = el.querySelector('.spore-np-artist');
        var bar = el.querySelector('.spore-np-bar');
        var fill = el.querySelector('.spore-np-fill');
        /* Spotify and the computer's media player send "Nothing playing" as title and artist. */
        var idle = !data.track_name || data.track_name === 'Nothing playing';
        var cover = idle ? '' : String(data.album_image_url || '');
        if (art) {
            art.style.display = cover && show('data-spore-np-art') ? '' : 'none';
            if (!cover) { art.removeAttribute('src'); } else if (art.getAttribute('src') !== cover) { art.src = cover; }
        }
        if (title) {
            title.style.display = show('data-spore-np-title') ? '' : 'none';
            title.style.color = sporeAttr(el, 'data-spore-np-title-color', '#ffffff');
            title.textContent = data.track_name || 'Not playing';
        }
        if (artist) {
            artist.style.display = show('data-spore-np-artist') ? '' : 'none';
            artist.style.color = sporeAttr(el, 'data-spore-np-artist-color', '#94a3b8');
            artist.textContent = idle ? '' : (data.artist_name || '');
        }
        if (bar) { bar.style.display = show('data-spore-np-progress') ? '' : 'none'; }
        if (fill) {
            fill.style.width = (idle ? 0 : Number(data.progress_percentage) || 0) + '%';
            fill.style.background = sporeAttr(el, 'data-spore-np-bar', '#1db954');
        }
        if (sporeAttr(el, 'data-spore-np-layout', 'row') === 'stack') {
            el.style.flexDirection = 'column';
            el.style.alignItems = 'stretch';
        }
        sporeNowPlayingIdle(el, idle || data.is_playing === false);
    }

    /* "Hide when nothing plays": the block leaves when nothing played for 3 seconds (it stays
       between two songs) and comes back with the next song, with its own entrance and exit. Only
       what this hid comes back: a block that a rule or its Visibility keeps hidden stays hidden. */
    function sporeNowPlayingIdle(el, idle) {
        if (!sporeOn(el, 'data-spore-np-hide-idle', false)) { return; }
        var hidden = function () { return el.getAttribute('data-spore-hidden') === 'true'; };
        if (!idle) {
            clearTimeout(el._sporeNpWait);
            el._sporeNpWait = 0;
            if (el._sporeNpHid) { el._sporeNpHid = false; sporeFeedShow(el); }
            return;
        }
        if (el._sporeNpHid || el._sporeNpWait || hidden()) { return; }
        el._sporeNpWait = setTimeout(function () {
            el._sporeNpWait = 0;
            if (hidden()) { return; }
            el._sporeNpHid = true;
            sporeFeedHide(el);
        }, 3000);
    }

    /* The overlay loads: hidden until it is known that something plays. */
    function sporeNowPlayingStart(el) {
        if (sporeOn(el, 'data-spore-np-hide-idle', false) && el.getAttribute('data-spore-hidden') !== 'true') {
            el.setAttribute('data-spore-hidden', 'true');
            el._sporeNpHid = true;
        }
        sporePaintNowPlaying(el, {});
    }

    /* ----- Game panel (Games Tracker) -----
       Shows one game card at a time like the Games Tracker tab: cover, title, completion bar,
       trophies or achievements and the game's goals. With several games it rotates. It asks for
       its games on load (game_tracker_request_games) and updates in place from game_tracker_game.
       The card itself (styles, markup, auto size) comes from game_panel.js, which the editor's
       preview uses too; it is loaded here on first use. */

    var SPORE_GP_SCRIPT = '/assets/default_assets/spore_studio/game_panel.js';

    function sporeGamePanelLib(done) {
        if (window.SporeGamePanel) { done(window.SporeGamePanel); return; }
        var waiting = window.__sporeGamePanelWaiting = window.__sporeGamePanelWaiting || [];
        waiting.push(done);
        if (waiting.length > 1 || !document.createElement) { return; }
        var tag = document.createElement('script');
        tag.src = SPORE_GP_SCRIPT;
        tag.onload = function () {
            var list = (window.__sporeGamePanelWaiting || []).slice();
            window.__sporeGamePanelWaiting = [];
            list.forEach(function (fn) { if (window.SporeGamePanel) { fn(window.SporeGamePanel); } });
        };
        (document.head || document.body).appendChild(tag);
    }

    function sporeGamePanelConfig(el) {
        var attrs = {
            game_source: 'data-spore-game-source', game_keys: 'data-spore-game-keys',
            rotate_seconds: 'data-spore-game-rotate-seconds', rotate_animation: 'data-spore-game-rotate-anim',
            show_cover: 'data-spore-game-cover', show_trophies: 'data-spore-game-trophies', show_goals: 'data-spore-game-goals',
            show_last_played: 'data-spore-game-played', show_dots: 'data-spore-game-dots', auto_size: 'data-spore-game-auto',
            show_speedrun: 'data-spore-game-speedrun',
            max_goals: 'data-spore-game-max-goals', title_color: 'data-spore-game-title-color', muted_color: 'data-spore-game-muted',
            bar_color: 'data-spore-game-bar', goal_bar_color: 'data-spore-game-goal-bar', done_color: 'data-spore-game-done'
        };
        return window.SporeGamePanel.config(function (key) {
            return attrs[key] ? sporeAttr(el, attrs[key], undefined) : undefined;
        });
    }

    function sporePaintGamePanel(el, fromRotator) {
        var GP = window.SporeGamePanel;
        var host = el.querySelector('.spore-gp-host');
        if (!host || !GP) { return; }
        var cfg = sporeGamePanelConfig(el);
        GP.applyColors(el, cfg);
        var games = el._sporeGames || [];
        if (!games.length) {
            var empty = el._sporeGamesLoaded
                ? (cfg.source === 'backlog' ? 'No games with goals yet' : cfg.source === 'current' ? 'No recent game' : 'No game selected')
                : 'Loading games…';
            host.innerHTML = '<div class="spore-gp-empty">' + empty + '</div>';
            GP.fit(el, host, [], cfg);
            sporeArmGameRotator(el, 0, cfg);
            return;
        }
        var index = (el._sporeGameIndex || 0) % games.length;
        el._sporeGameIndex = index;
        /* Size by the fullest card so the text doesn't jump as the panel rotates. */
        var sizeKey = games.map(function (g) { return g.key + ':' + GP.weight(g, cfg); }).join('|') + '|' + el.clientWidth + 'x' + el.clientHeight;
        if (el._sporeGpSizeKey !== sizeKey) {
            el._sporeGpSizeKey = sizeKey;
            GP.fit(el, host, games, cfg);
        }
        var anim = fromRotator ? cfg.anim : 'none';
        var previous = host.querySelector('.spore-gp-page:not(.is-exiting)');
        host.querySelectorAll('.spore-gp-page.is-exiting').forEach(function (n) { n.remove(); });
        var page = document.createElement('div');
        page.className = 'spore-gp-page';
        page.setAttribute('data-game-key', games[index].key || '');
        page.innerHTML = GP.pageHtml(games[index], cfg, cfg.showDots ? { count: games.length, index: index } : null);
        Array.prototype.slice.call(host.childNodes).forEach(function (n) { if (n !== previous) { host.removeChild(n); } });
        if (previous && anim !== 'none') {
            previous.classList.add('is-exiting', 'is-exit-' + anim);
            previous.style.animationDuration = '0.4s';
            setTimeout(function () { if (previous.parentNode) { previous.parentNode.removeChild(previous); } }, 450);
            page.classList.add('is-' + anim);
            page.style.animationDuration = '0.4s';
        } else if (previous) {
            host.removeChild(previous);
        }
        host.appendChild(page);
        sporeArmGameRotator(el, games.length, cfg);
    }

    function sporeArmGameRotator(el, count, cfg) {
        var key = count > 1 ? (count + ':' + cfg.seconds) : '';
        if (el._sporeGameRotKey === key) { return; }
        if (el._sporeGameRotTimer) {
            clearInterval(el._sporeGameRotTimer);
            el._sporeGameRotTimer = null;
        }
        el._sporeGameRotKey = key;
        if (!key) { return; }
        el._sporeGameRotTimer = setInterval(function () {
            var games = el._sporeGames || [];
            if (games.length < 2) { return; }
            el._sporeGameIndex = ((el._sporeGameIndex || 0) + 1) % games.length;
            sporePaintGamePanel(el, true);
        }, cfg.seconds * 1000);
    }

    /* The panel's games, in its order: the chosen keys, every game with goals, or the last played. */
    function sporeGamePanelSet(el, games) {
        var cfg = sporeGamePanelConfig(el);
        games = (games || []).filter(function (g) { return g && g.key; });
        if (cfg.source === 'selected' && cfg.keys.length) {
            var byKey = {};
            games.forEach(function (g) { byKey[g.key] = g; });
            games = cfg.keys.map(function (k) { return byKey[k]; }).filter(Boolean);
        }
        var current = (el._sporeGames || [])[el._sporeGameIndex || 0];
        el._sporeGames = games;
        el._sporeGamesLoaded = true;
        var keep = current ? games.map(function (g) { return g.key; }).indexOf(current.key) : -1;
        el._sporeGameIndex = keep >= 0 ? keep : 0;
        sporePaintGamePanel(el, false);
    }

    /* One game changed. Repaint only when it is (or now belongs) on this panel. */
    function sporeGamePanelUpdate(el, game) {
        if (!game || !game.key) { return; }
        var cfg = sporeGamePanelConfig(el);
        var games = (el._sporeGames || []).slice();
        var at = games.map(function (g) { return g.key; }).indexOf(game.key);
        if (cfg.source === 'selected') {
            if (cfg.keys.indexOf(game.key) < 0) { return; }
            if (at < 0) { sporeGamePanelRequest(el); return; }
            games[at] = game;
        } else if (cfg.source === 'backlog') {
            var belongs = Number(game.goals_total) > 0 && !game.hidden;
            if (at >= 0 && belongs) { games[at] = game; }
            else if (at >= 0) { games.splice(at, 1); }
            else if (belongs) { games.push(game); }
            else { return; }
        } else {
            var shown = games[0];
            if (game.hidden) {  /* hidden from the tracker: never on stream */
                if (shown && shown.key === game.key) { sporeGamePanelRequest(el); }
                return;
            }
            if (shown && shown.key !== game.key && Number(game.last_played || 0) <= Number(shown.last_played || 0)) { return; }
            games = [game];
        }
        el._sporeGames = games;
        el._sporeGamesLoaded = true;
        if ((el._sporeGameIndex || 0) >= games.length) { el._sporeGameIndex = 0; }
        sporePaintGamePanel(el, false);
    }

    function sporeGamePanelRequest(el) {
        if (typeof socket === 'undefined' || !socket || !socket.emit) { return; }
        var cfg = sporeGamePanelConfig(el);
        socket.emit('game_tracker_request_games', { mode: cfg.source, keys: cfg.keys, element: el.id });
    }

    function sporeBindGamePanels(panels) {
        if (!panels.length) { return; }
        sporeGamePanelLib(function () { sporeBindGamePanelsNow(panels); });
    }

    function sporeBindGamePanelsNow(panels) {
        for (var i = 0; i < panels.length; i++) { sporePaintGamePanel(panels[i], false); }
        if (typeof socket === 'undefined' || !socket || !socket.on) { return; }
        var asking = function () { for (var j = 0; j < panels.length; j++) { sporeGamePanelRequest(panels[j]); } };
        socket.on('game_tracker_games', function (data) {
            data = data || {};
            for (var j = 0; j < panels.length; j++) {
                var cfg = sporeGamePanelConfig(panels[j]);
                /* Each panel asked with its own mode and keys; take the reply that matches them. */
                if (String(data.mode || 'selected') !== cfg.source) { continue; }
                if (cfg.source === 'selected' && (data.keys || []).join(',') !== cfg.keys.join(',')) { continue; }
                sporeGamePanelSet(panels[j], data.games || []);
            }
        });
        /* Panels with a rule that shows the game are updated by that rule only. */
        var builtin = panels.filter(function (el) { return !sporeFeedDrives(el.id, 'repaint'); });
        if (builtin.length) {
            socket.on('game_tracker_game', function (game) {
                builtin.forEach(function (el) { sporeGamePanelUpdate(el, game); });
            });
        }
        asking();
        socket.on('connect', asking);
        /* An OBS source resized after load: fit again. */
        if (window.addEventListener) {
            window.addEventListener('resize', function () {
                for (var k = 0; k < panels.length; k++) { sporePaintGamePanel(panels[k], false); }
            });
        }
    }

    /* A Data feed's repaint: a game_tracker_game payload (one game) or a game_tracker_games reply. */
    function sporeGamePanelRepaint(el, raw) {
        raw = raw || {};
        sporeGamePanelLib(function () {
            if (Array.isArray(raw.games)) { sporeGamePanelSet(el, raw.games); }
            else if (raw.key) { sporeGamePanelUpdate(el, raw); }
        });
    }

    /* ----- Archipelago feed -----
       The console of an Archipelago multiworld room (modules/archipelago_service.py): who found
       which item for whom, hints, goals. Rows, filters and styles come from archipelago_feed.js,
       which the editor's preview uses too; it is loaded here on first use. On load and after a
       reconnect the overlay asks for the recent lines (archipelago_request_backlog), so a refresh
       or scene switch isn't blank. */

    var SPORE_AP_SCRIPT = '/assets/default_assets/spore_studio/archipelago_feed.js';

    function sporeArchipelagoLib(done) {
        if (window.SporeArchipelagoFeed) { done(window.SporeArchipelagoFeed); return; }
        var waiting = window.__sporeApWaiting = window.__sporeApWaiting || [];
        waiting.push(done);
        if (waiting.length > 1 || !document.createElement) { return; }
        var tag = document.createElement('script');
        tag.src = SPORE_AP_SCRIPT;
        tag.onload = function () {
            var list = (window.__sporeApWaiting || []).slice();
            window.__sporeApWaiting = [];
            list.forEach(function (fn) { if (window.SporeArchipelagoFeed) { fn(window.SporeArchipelagoFeed); } });
        };
        (document.head || document.body).appendChild(tag);
    }

    function sporeArchipelagoConfig(el) {
        var AP = window.SporeArchipelagoFeed;
        if (!el._sporeApCfg) {
            el._sporeApCfg = AP.config(function (key) { return sporeAttr(el, AP.attrName(key), undefined); });
            AP.applyVars(el, el._sporeApCfg);
        }
        return el._sporeApCfg;
    }

    /* One live line. Lines the backlog already drew (same or lower id) are skipped. */
    function sporeArchipelagoAdd(el, msg) {
        if (!el || !msg || typeof msg !== 'object') { return; }
        sporeArchipelagoLib(function (AP) {
            var id = Number(msg.id) || 0;
            if (id && id <= (el._sporeApLastId || 0)) { return; }
            if (id) { el._sporeApLastId = id; }
            AP.push(el, msg, sporeArchipelagoConfig(el));
        });
    }

    function sporeArchipelagoFill(el, msgs) {
        sporeArchipelagoLib(function (AP) {
            msgs = Array.isArray(msgs) ? msgs : [];
            var last = 0;
            msgs.forEach(function (m) { last = Math.max(last, Number(m && m.id) || 0); });
            el._sporeApLastId = last;
            if (sporeFeedDrives(el.id, 'ap_add')) {  /* only lines its rules would have added */
                msgs = msgs.filter(function (m) { return sporeFeedWouldRun(el.id, 'ap_add', 'archipelago_message', m); });
            }
            AP.fill(el, msgs, sporeArchipelagoConfig(el));
        });
    }

    /* Rules can drive a feed (Add a line); without one the block listens on its own. */
    function sporeBindArchipelago(els) {
        if (!els.length) { return; }
        sporeArchipelagoLib(function () { els.forEach(sporeArchipelagoConfig); });
        if (typeof socket === 'undefined' || !socket || !socket.on) { return; }
        socket.on('archipelago_backlog', function (data) {
            var msgs = (data && data.messages) || [];
            els.forEach(function (el) { sporeArchipelagoFill(el, msgs); });
        });
        var builtin = els.filter(function (el) { return !sporeFeedDrives(el.id, 'ap_add'); });
        if (builtin.length) {
            socket.on('archipelago_message', function (msg) {
                builtin.forEach(function (el) { sporeArchipelagoAdd(el, msg); });
            });
        }
        var ask = function () { if (socket.emit) { socket.emit('archipelago_request_backlog', {}); } };
        ask();
        socket.on('connect', ask);
    }

    /* ----- Hype Cup -----
       Every follow, sub, cheer, tip and raid drops a marble into a cup; a big one breaks it. The
       rules, physics and drawing are in hype_cup.js (shared with the editor's preview), loaded
       here on first use. This part gives it alerts and a place to save. */

    var SPORE_HC_SCRIPTS = ['/assets/default_assets/spore_studio/hype_cup_mods.js', '/assets/default_assets/spore_studio/hype_cup.js'];

    /* Calls done(cup) once the block's cup exists (its script loads with the first cup). */
    function sporeHypeCup(el, done) {
        if (!el) { return; }
        if (el._sporeCup) { if (done) { done(el._sporeCup); } return; }
        function build() {
            if (!window.SporeHypeCup) { return; }
            if (!el._sporeCup) { el._sporeCup = sporeHypeCupBuild(el); }
            if (done) { done(el._sporeCup); }
        }
        if (window.SporeHypeCup) { build(); return; }
        var waiting = window.__sporeHcWaiting = window.__sporeHcWaiting || [];
        waiting.push(build);
        if (waiting.length > 1 || !document.createElement) { return; }
        /* The modifiers first (the cup works without them), then the cup itself. */
        function next(i) {
            if (i >= SPORE_HC_SCRIPTS.length) {
                var list = (window.__sporeHcWaiting || []).slice();
                window.__sporeHcWaiting = [];
                list.forEach(function (fn) { fn(); });
                return;
            }
            var tag = document.createElement('script');
            tag.src = SPORE_HC_SCRIPTS[i];
            tag.onload = function () { next(i + 1); };
            tag.onerror = function () { next(i + 1); };
            (document.head || document.body).appendChild(tag);
        }
        next(0);
    }

    function sporeHypeCupPreview() {
        return /[?&]__preview_token=/.test((window.location && window.location.search) || '');
    }

    function sporeHypeCupBuild(el) {
        var HC = window.SporeHypeCup;
        var cfg = HC.config(function (key) {
            var v = el.getAttribute(HC.attrName(key));
            return v == null ? undefined : v;
        });
        var preview = sporeHypeCupPreview();
        var path = 'spore_hype_cup/' + String(window.__sporeTemplateName || 'overlay').replace(/[^\w-]+/g, '_') + '__' + el.id;
        return new HC.Cup(el, cfg, {
            preview: preview,
            layout: function () {
                /* The block's place inside the template, which is also where marbles may fly. */
                var root = document.getElementById('sporeRoot') || el.parentNode || el, st = el.style || {};
                var w = el.offsetWidth || parseFloat(st.width) || 480, h = el.offsetHeight || parseFloat(st.height) || 600;
                var x = 0, y = 0, node = el;
                while (node && node !== root) { x += node.offsetLeft || 0; y += node.offsetTop || 0; node = node.offsetParent; }
                if (!el.offsetWidth) { x = parseFloat(st.left) || 0; y = parseFloat(st.top) || 0; }
                return { x: x, y: y, w: w, h: h, W: root.offsetWidth || x + w, H: root.offsetHeight || y + h };
            },
            emit: preview ? null : function (event, data) { sporeEmitOutput(event, el.id, data); },
            load: preview || !cfg.hc_keep ? null : function (cb) { sporeDbLoad(path, cb, 3); },
            save: preview ? null : function (doc) { sporeDbSet(path, doc); }
        });
    }

    function sporeBindHypeCups(els) {
        if (!els.length) { return; }
        var live = typeof socket !== 'undefined' && socket && socket.on;
        els.forEach(function (el) { sporeHypeCup(el); });
        if (!live) { return; }
        /* Without a rule that drops marbles the block listens on its own, whichever alert system the
           template uses (the event name stands apart: the exporter tells the system by the handler). */
        var alertEvent = 'instant_alert';
        var builtin = els.filter(function (el) { return !sporeFeedDrives(el.id, 'cup_drop'); });
        if (builtin.length) {
            socket.on(alertEvent, function (alert) {
                builtin.forEach(function (el) { sporeHypeCup(el, function (cup) { cup.drop(alert); }); });
            });
        }
        /* Pictures that had to be looked up arrive a moment after their alert. */
        socket.on('alert_images', function (data) {
            els.forEach(function (el) { sporeHypeCup(el, function (cup) { cup.setImages(data && data.alert_id, data && data.images); }); });
        });
        socket.on('giftsub_duration_update', function (data) {
            els.forEach(function (el) { sporeHypeCup(el, function (cup) { cup.setMonths(data && data.alert_id, data && data.duration_months); }); });
        });
        if (!sporeHypeCupPreview()) { return; }
        /* The preview's Fill, Empty, Shake and Break buttons. */
        socket.on('hype_cup_preview', function (data) {
            els.forEach(function (el) { sporeHypeCup(el, function (cup) { sporeHypeCupDo(cup, data || {}); }); });
        });
    }

    /* A preview button: fill, empty, shake, break, smash (with its style), or test a modifier. */
    function sporeHypeCupDo(cup, data) {
        var action = data.action;
        if (action === 'fill') { cup.fill(data.count); }
        if (action === 'empty') { cup.empty(); }
        if (action === 'shake') { cup.shake(); }
        if (action === 'break') { cup.breakNow(); }
        if (action === 'smash') { cup.act('smash', { style: data.style, user: data.username || 'TestViewer', reward: data.reward || '' }); }
        if (action === 'mod_test' && cup.testMod) { cup.testMod(data.index); }
        if (action === 'damage' || action === 'repair') { cup.act(action, { amount: data.percent, style: data.style || 'coin', user: data.username || 'TestViewer' }); }
    }

    /* ----- Blocks with a script of their own (kit/<type>.js) -----
       The page only holds an empty element with data-spore-kit and its settings. kit.js loads the
       block's script on first use and mounts it, so new blocks need nothing added here. */

    var SPORE_KIT_SCRIPT = '/assets/default_assets/spore_studio/kit/kit.js';

    function sporeKitLib(done) {
        if (window.SporeKit) { done(window.SporeKit); return; }
        var waiting = window.__sporeKitWaiting = window.__sporeKitWaiting || [];
        waiting.push(done);
        if (waiting.length > 1 || !document.createElement) { return; }
        var tag = document.createElement('script');
        tag.src = SPORE_KIT_SCRIPT;
        tag.onload = function () {
            var list = (window.__sporeKitWaiting || []).slice();
            window.__sporeKitWaiting = [];
            list.forEach(function (fn) { if (window.SporeKit) { fn(window.SporeKit); } });
        };
        (document.head || document.body).appendChild(tag);
    }

    /* Calls done(block) once the block is mounted. */
    function sporeKitBlock(el, done) {
        if (!el || !el.getAttribute || !el.getAttribute('data-spore-kit')) { return; }
        sporeKitLib(function (kit) {
            var preview = sporeHypeCupPreview();
            var path = 'spore_kit/' + String(window.__sporeTemplateName || 'overlay').replace(/[^\w-]+/g, '_') + '__' + el.id;
            kit.mount(el, {
                el: el,
                preview: preview,
                socket: typeof socket !== 'undefined' && socket && socket.on ? socket : null,
                helix: sporeHelix,
                drives: function (target) { return sporeFeedDrives(el.id, target); },
                emit: function (event, data) { if (!preview) { sporeEmitOutput(event, el.id, data); } },
                load: function (cb) { if (preview) { cb(null); } else { sporeDbLoad(path, cb, 3); } },
                save: function (doc) { if (!preview) { sporeDbSet(path, doc); } }
            }, done);
        });
    }

    /* A rule's action for one of these blocks. */
    function sporeKitAction(feed, el, item, raw, opt, action) {
        sporeKitBlock(el, function (block) { if (block.action) { block.action(action.target, item, raw, opt || {}); } });
    }

    function sporePaintQr(el) {
        var host = el.querySelector('.spore-qr-host');
        if (!host) { return; }
        var text = sporeAttr(el, 'data-spore-qr-text', '');
        if (typeof qrcode !== 'function') {
            host.textContent = text;
            return;
        }
        try {
            var qr = qrcode(0, 'M');
            qr.addData(text || ' ');
            qr.make();
            var svg = qr.createSvgTag({ cellSize: 4, margin: 0, scalable: true });
            var fg = sporeAttr(el, 'data-spore-qr-fg', '#000000');
            var bg = sporeAttr(el, 'data-spore-qr-bg', '#ffffff');
            host.innerHTML = svg;
            /* Set on the finished picture: a color never becomes part of the HTML. */
            Array.prototype.forEach.call(host.querySelectorAll('[fill="white"], [fill="black"]'), function (part) {
                part.setAttribute('fill', part.getAttribute('fill') === 'white' ? bg : fg);
            });
            var node = host.querySelector('svg');
            if (node) { node.style.width = '100%'; node.style.height = '100%'; }
        } catch (err) {
            host.textContent = text;
        }
    }

    /* Only pages: "data:" and "javascript:" addresses would run as part of this overlay. */
    function sporeEmbedUrl(el) {
        var url = sporeAttr(el, 'data-spore-embed-url', '').trim();
        if (!url) { return ''; }
        try {
            return /^https?:$/.test(new URL(url, window.location.href).protocol) ? url : '';
        } catch (err) {
            return '';
        }
    }

    function sporePaintEmbed(el) {
        var frame = el.querySelector('.spore-embed-frame');
        if (!frame) { return; }
        var url = sporeEmbedUrl(el);
        var scale = parseFloat(sporeAttr(el, 'data-spore-embed-scale', '1')) || 1;
        if (scale <= 0) { scale = 1; }
        frame.style.transformOrigin = 'top left';
        frame.style.transform = 'scale(' + scale + ')';
        frame.style.width = (100 / scale) + '%';
        frame.style.height = (100 / scale) + '%';
        if (url && frame.getAttribute('src') !== url) { frame.setAttribute('src', url); }
        var refresh = parseInt(sporeAttr(el, 'data-spore-embed-refresh', '0'), 10) || 0;
        if (refresh > 0 && !el.getAttribute('data-spore-embed-timer')) {
            el.setAttribute('data-spore-embed-timer', '1');
            setInterval(function () {
                var next = sporeEmbedUrl(el);
                if (!next) { return; }
                var bust = next + (next.indexOf('?') >= 0 ? '&' : '?') + '_spore=' + Date.now();
                frame.setAttribute('src', bust);
            }, refresh * 1000);
        }
    }

    /* Paint a stat card from a resolved value (shared with Data feeds). */
    function sporeApplyStatCard(el, value, textOverride) {
        var fmt = sporeAttr(el, 'data-spore-stat-format', '{value}');
        var label = sporeAttr(el, 'data-spore-stat-label', '');
        var icon = sporeAttr(el, 'data-spore-stat-icon', '');
        var labelEl = el.querySelector('.spore-stat-label');
        var valueEl = el.querySelector('.spore-stat-value');
        var iconEl = el.querySelector('.spore-stat-icon');
        if (labelEl) {
            labelEl.textContent = label;
            labelEl.style.color = sporeAttr(el, 'data-spore-stat-label-color', '#94a3b8');
        }
        if (valueEl) {
            if (textOverride != null && textOverride !== '') {
                valueEl.textContent = SBS ? SBS.numberInText(el, String(textOverride), value) : String(textOverride);
            } else {
                valueEl.textContent = (value == null || value === '')
                    ? '\u2014'
                    : sporeFormatDisplay(SBS ? SBS.numberText(el, value) : value, fmt);
            }
            valueEl.style.color = sporeAttr(el, 'data-spore-stat-value-color', '#ffffff');
        }
        if (iconEl) { iconEl.textContent = icon; }
    }

    function sporeBindList(el) {
        if (!el || el.getAttribute('data-spore-list-bound') === '1') { return; }
        el.setAttribute('data-spore-list-bound', '1');
        var source = sporeAttr(el, 'data-spore-list-source', 'alerts');
        var events = [];
        if (source === 'alerts') { events = ['instant_alert', 'next_alert']; }
        else if (source === 'giveaway') { events = ['giveaway_entry', 'giveaway_winner']; }
        else if (source === 'payload') {
            var named = sporeAttr(el, 'data-spore-list-event', '');
            if (named) { events = [named]; }
        }
        events.forEach(function (evName) {
            if (typeof socket === 'undefined' || !socket || !socket.on) { return; }
            socket.on(evName, function (data) {
                data = data || {};
                if (sporeIsReplay(data)) { return; }
                if (source === 'alerts') {
                    var want = String(sporeAttr(el, 'data-spore-list-alert-type', 'any')).toLowerCase();
                    if (want && want !== 'any' && sporeAlertType(data) !== sporeAlertType({ type: want })) { return; }
                }
                if (evName === 'giveaway_winner' && Array.isArray(data.winners)) {
                    /* One row per winner; the payload itself has no single username. */
                    data.winners.forEach(function (name) {
                        var row = Object.assign({}, data, { username: String(name) });
                        sporeListAdd(el.id, row, '');
                    });
                    return;
                }
                sporeListAdd(el.id, data, '');
            });
        });
    }

    function sporePollTemplateName() {
        if (window.__sporeTemplateName) { return String(window.__sporeTemplateName); }
        var root = document.getElementById('sporeRoot');
        return root ? String(root.getAttribute('data-mycelian-template') || '') : '';
    }

    function sporeNotePollClock(el, data) {
        if (!el || !data || !data.server_now) { return; }
        var stamp = Number(data.server_now);
        if (!stamp || el._sporePollServerNow === stamp) { return; }
        el._sporePollServerNow = stamp;
        el._sporePollSkew = stamp - (Date.now() / 1000);
    }

    function sporePollRemaining(el, data) {
        if (!data || data.status !== 'open' || data.permanent || !data.ends_at) { return null; }
        sporeNotePollClock(el, data);
        var skew = el._sporePollSkew || 0;
        return Math.max(0, Number(data.ends_at) - ((Date.now() / 1000) + skew));
    }

    function sporeFormatPollClock(seconds) {
        var total = Math.max(0, Math.ceil(seconds));
        var minutes = Math.floor(total / 60);
        var secs = total % 60;
        var hours = Math.floor(minutes / 60);
        minutes = minutes % 60;
        function pad(n) { return (n < 10 ? '0' : '') + n; }
        if (hours) { return hours + ':' + pad(minutes) + ':' + pad(secs); }
        return pad(minutes) + ':' + pad(secs);
    }

    function sporePollChild(el, cls) {
        return el.querySelector('.' + cls);
    }

    function sporeUpdatePollClock(el) {
        var data = el._sporePollLast || {};
        var timer = sporePollChild(el, 'spore-poll-timer');
        var chip = sporePollChild(el, 'spore-poll-chip');
        var showText = sporeOn(el, 'data-spore-poll-timer', true);
        var showBar = sporeOn(el, 'data-spore-poll-timer-bar', true);
        var remain = sporePollRemaining(el, data);
        var open = data.status === 'open';
        var timed = open && !data.permanent && remain != null;
        if (chip) {
            var chipText = '';
            chip.classList.remove('is-live');
            if (open && showText) {
                chipText = timed ? sporeFormatPollClock(remain) : 'Live';
                chip.classList.add('is-live');
            } else if (data.status === 'ended') {
                chipText = 'Poll closed';
            }
            chip.hidden = !chipText;
            if (chip.textContent !== chipText) { chip.textContent = chipText; }
        }
        sporePollSyncHead(el);
        if (!timer) { return; }
        if (!timed || !showBar) {
            timer.hidden = true;
            return;
        }
        timer.hidden = false;
        var fill = timer.querySelector('.spore-poll-timer-fill');
        if (fill) {
            var duration = Number(data.duration_seconds || 0);
            var pct = duration > 0 ? Math.max(0, Math.min(100, (remain / duration) * 100)) : 0;
            fill.style.width = pct + '%';
        }
    }

    function sporePollSyncHead(el) {
        var head = sporePollChild(el, 'spore-poll-head');
        if (!head) { return; }
        var title = sporePollChild(el, 'spore-poll-title');
        var chip = sporePollChild(el, 'spore-poll-chip');
        var hasTitle = !!(title && title.textContent);
        head.hidden = !hasTitle && !(chip && !chip.hidden);
    }

    function sporeArmPollClock(el, data) {
        var want = !!(data && data.status === 'open' && !data.permanent && data.ends_at &&
            (sporeOn(el, 'data-spore-poll-timer', true) || sporeOn(el, 'data-spore-poll-timer-bar', true)));
        if (!want) {
            if (el._sporePollClock) {
                clearInterval(el._sporePollClock);
                el._sporePollClock = null;
            }
            return;
        }
        if (el._sporePollClock) { return; }
        el._sporePollClock = setInterval(function () { sporeUpdatePollClock(el); }, 250);
    }

    function sporeArmPollRotator(el, pageCount, seconds, enabled) {
        var key = enabled ? (String(pageCount) + ':' + String(seconds)) : '';
        if (el._sporePollRotKey === key) { return; }
        if (el._sporePollRotTimer) {
            clearInterval(el._sporePollRotTimer);
            el._sporePollRotTimer = null;
        }
        el._sporePollRotKey = key;
        if (!enabled) {
            el._sporePollPage = 0;
            return;
        }
        el._sporePollRotTimer = setInterval(function () {
            el._sporePollPage = ((el._sporePollPage || 0) + 1) % pageCount;
            if (el._sporePollLast) { sporePaintPoll(el, el._sporePollLast, true); }
        }, seconds * 1000);
    }

    function sporePollAnimClass(raw) {
        var name = String(raw || 'slide_horizontal').toLowerCase().replace(/\s+/g, '_');
        if (name === 'slide_vertical' || name === 'vertical') { return 'slide_vertical'; }
        if (name === 'fade') { return 'fade'; }
        if (name === 'none') { return 'none'; }
        return 'slide_horizontal';
    }

    /* Read every look setting once per paint. Colours and sizes become CSS variables
       on the widget so the stylesheet (and smooth bar growth) does the rest. */
    function sporePollConfig(el) {
        var style = String(sporeAttr(el, 'data-spore-poll-style', 'bars')).toLowerCase();
        if (style !== 'inside' && style !== 'cards') { style = 'bars'; }
        var bar = sporeAttr(el, 'data-spore-poll-bar', '#a855f7');
        return {
            style: style,
            showBars: sporeAttr(el, 'data-spore-poll-display', 'bars') !== 'text' || style !== 'bars',
            showCounts: sporeOn(el, 'data-spore-poll-counts', true),
            showPercent: sporeOn(el, 'data-spore-poll-percent', true),
            showKeywords: sporeOn(el, 'data-spore-poll-keywords', true),
            showRank: sporeOn(el, 'data-spore-poll-rank', false),
            showTotal: sporeOn(el, 'data-spore-poll-total', true),
            footText: sporeAttr(el, 'data-spore-poll-foot-text', ''),
            title: sporeAttr(el, 'data-spore-poll-title', ''),
            bar: bar,
            bar2: sporeAttr(el, 'data-spore-poll-bar2', '') || bar,
            track: sporeAttr(el, 'data-spore-poll-track', 'rgba(255,255,255,0.15)'),
            winner: sporeAttr(el, 'data-spore-poll-winner', '#facc15'),
            barHeight: parseFloat(sporeAttr(el, 'data-spore-poll-bar-height', '12')),
            barRadius: parseFloat(sporeAttr(el, 'data-spore-poll-bar-radius', '12')),
            leader: sporeOn(el, 'data-spore-poll-leader', true),
            animate: sporeOn(el, 'data-spore-poll-animate', true),
            winnerFx: String(sporeAttr(el, 'data-spore-poll-winner-fx', 'glow')).toLowerCase(),
            dim: sporeOn(el, 'data-spore-poll-dim', true),
            shadow: sporeOn(el, 'data-spore-poll-shadow', true)
        };
    }

    function sporePollApplyLook(el, cfg, status) {
        var s = el.style;
        s.setProperty('--sp-bar', cfg.bar);
        s.setProperty('--sp-bar2', cfg.bar2);
        s.setProperty('--sp-track', cfg.track);
        s.setProperty('--sp-win', cfg.winner);
        s.setProperty('--sp-barh', (isFinite(cfg.barHeight) && cfg.barHeight >= 0 ? cfg.barHeight : 12) + 'px');
        s.setProperty('--sp-radius', (isFinite(cfg.barRadius) && cfg.barRadius >= 0 ? cfg.barRadius : 12) + 'px');
        var cls = el.classList;
        ['bars', 'inside', 'cards'].forEach(function (name) { cls.toggle('is-style-' + name, cfg.style === name); });
        cls.toggle('is-animated', cfg.animate);
        cls.toggle('is-leader-on', cfg.leader);
        cls.toggle('is-dim-losers', cfg.dim);
        cls.toggle('has-shadow', cfg.shadow);
        cls.toggle('fx-glow', cfg.winnerFx === 'glow');
        cls.toggle('fx-pulse', cfg.winnerFx === 'pulse');
        cls.toggle('is-ended', status === 'ended');
        var title = sporePollChild(el, 'spore-poll-title');
        if (title && title.textContent !== cfg.title) { title.textContent = cfg.title; }
    }

    function sporePollMeta(row, cfg) {
        var bits = [];
        /* Cards are narrow: the share alone reads best when both are on. */
        var counts = cfg.showCounts && !(cfg.style === 'cards' && cfg.showPercent);
        if (counts) { bits.push(String(Number(row && row.votes || 0))); }
        if (cfg.showPercent) { bits.push(String(row && row.percent != null ? row.percent : 0) + '%'); }
        return bits.join(' · ');
    }

    function sporePollMakeOption(row, cfg, rank) {
        var option = document.createElement('div');
        option.className = 'spore-poll-option';
        option.setAttribute('data-option-id', String(row && row.id != null ? row.id : (row && row.name) || ''));
        var line = document.createElement('div');
        line.className = 'spore-poll-row';
        if (cfg.showRank && cfg.style !== 'cards') {
            var badge = document.createElement('span');
            badge.className = 'spore-poll-rank';
            badge.textContent = String(rank);
            line.appendChild(badge);
        }
        var name = document.createElement('span');
        name.className = 'spore-poll-name';
        line.appendChild(name);
        if (cfg.showKeywords) {
            var kw = document.createElement('span');
            kw.className = 'spore-poll-kw';
            line.appendChild(kw);
        }
        var meta = document.createElement('span');
        meta.className = 'spore-poll-meta';
        line.appendChild(meta);
        option.appendChild(line);
        if (cfg.showBars) {
            var track = document.createElement('div');
            track.className = 'spore-poll-bar';
            var fill = document.createElement('div');
            fill.className = 'spore-poll-bar-fill';
            fill.style.setProperty('--sp-fill', '0%');
            track.appendChild(fill);
            option.appendChild(track);
        }
        return option;
    }

    function sporePollUpdateOption(option, row, cfg, leader, status) {
        var votes = Number(row && row.votes || 0);
        option.classList.toggle('is-winner', !!(row && row.winner));
        option.classList.toggle('is-leader', status === 'open' && leader > 0 && votes === leader);
        var name = option.querySelector('.spore-poll-name');
        var label = row && row.name ? String(row.name) : '';
        if (name && name.textContent !== label) { name.textContent = label; }
        var kw = option.querySelector('.spore-poll-kw');
        if (kw) {
            var word = row && row.keyword ? String(row.keyword) : '';
            kw.textContent = word;
            kw.hidden = !word;
        }
        var meta = option.querySelector('.spore-poll-meta');
        if (meta) {
            var text = sporePollMeta(row, cfg);
            if (meta.textContent !== text) { meta.textContent = text; }
            meta.hidden = !text;
        }
        var fill = option.querySelector('.spore-poll-bar-fill');
        if (fill) { fill.style.setProperty('--sp-fill', (leader > 0 ? (votes / leader) * 100 : 0) + '%'); }
    }

    function sporePollFitCount(el, host, probe, gap, horizontal, reserved) {
        probe.style.visibility = 'hidden';
        probe.style.flex = '0 0 auto';
        probe.style.width = horizontal ? 'auto' : '100%';
        host.appendChild(probe);
        var rowH = probe.offsetHeight || 1;
        var rowW = probe.offsetWidth || 1;
        host.removeChild(probe);
        var style = window.getComputedStyle(el);
        var padY = (parseFloat(style.paddingTop) || 0) + (parseFloat(style.paddingBottom) || 0);
        var padX = (parseFloat(style.paddingLeft) || 0) + (parseFloat(style.paddingRight) || 0);
        var availH = Math.max(0, el.clientHeight - padY - reserved);
        var availW = Math.max(0, el.clientWidth - padX);
        var fitH = Math.floor((availH + gap) / (rowH + gap));
        var fitW = Math.floor((availW + gap) / (rowW + gap));
        var fit = horizontal ? fitW : fitH;
        if (!isFinite(fit) || fit < 1) { fit = 1; }
        return fit;
    }

    /* Height used by the header, timer bar and footer, so the options get the rest. */
    function sporePollReserved(el) {
        var style = window.getComputedStyle(el);
        var outerGap = parseFloat(style.rowGap || style.gap) || 0;
        var total = 0;
        ['spore-poll-head', 'spore-poll-timer', 'spore-poll-foot'].forEach(function (cls) {
            var part = sporePollChild(el, cls);
            if (part && !part.hidden) { total += part.offsetHeight + outerGap; }
        });
        return total;
    }

    function sporePollPaintFoot(el, cfg, data) {
        var foot = sporePollChild(el, 'spore-poll-foot');
        if (!foot) { return; }
        var left = foot.querySelector('.spore-poll-foot-text');
        var right = foot.querySelector('.spore-poll-total');
        var note = data.status === 'open' ? cfg.footText : '';
        var total = Number(data.total_votes || 0);
        var totalText = cfg.showTotal ? (total + (total === 1 ? ' vote' : ' votes')) : '';
        if (left) { left.textContent = note; }
        if (right) { right.textContent = totalText; }
        foot.hidden = !note && !totalText;
    }

    /* Hide/show a poll. One that started hidden goes back to hidden (attribute + Out
       animation) so the next poll plays its In animation again. */
    function sporePollSetVisible(el, visible) {
        if (visible) {
            el.style.display = '';
            if (el.getAttribute('data-spore-hidden') === 'true') {
                el._sporePollStartHidden = true;
                sporeFeedShow(el);
            }
            return;
        }
        if (el._sporePollStartHidden) {
            if (el.getAttribute('data-spore-hidden') !== 'true') { sporeFeedHide(el); }
        } else {
            el.style.display = 'none';
        }
    }

    function sporePaintPoll(el, data, fromRotator) {
        if (!el) { return; }
        data = data || {};
        el._sporePollLast = data;
        var status = String(data.status || 'idle');
        if (status === 'open' && el._sporePollHide) {
            clearTimeout(el._sporePollHide);
            el._sporePollHide = null;
            el._sporePollHideEndsAt = null;
        }
        if (status === 'idle') {
            sporePollSetVisible(el, false);
            sporeArmPollRotator(el, 1, 5, false);
            sporeArmPollClock(el, data);
            return;
        }
        var autohide = parseFloat(sporeAttr(el, 'data-spore-poll-autohide', '0'));
        if (!isFinite(autohide) || autohide < 0) { autohide = 0; }
        if (status !== 'open' && autohide > 0) {
            var endedAt = Number(data.ended_at || 0);
            sporeNotePollClock(el, data);
            var skew = el._sporePollSkew || 0;
            var age = endedAt ? ((Date.now() / 1000) + skew) - endedAt : autohide;
            var stillShowingWinner = status === 'ended' && endedAt && age < autohide;
            if (!stillShowingWinner) {
                sporePollSetVisible(el, false);
                sporeArmPollRotator(el, 1, 5, false);
                sporeArmPollClock(el, data);
                return;
            }
            sporePollSetVisible(el, true);
            if (el._sporePollHideEndsAt !== endedAt) {
                if (el._sporePollHide) { clearTimeout(el._sporePollHide); }
                el._sporePollHideEndsAt = endedAt;
                el._sporePollHide = setTimeout(function () {
                    sporePollSetVisible(el, false);
                }, Math.max(0, (autohide - age) * 1000));
            }
        } else {
            /* "Start hidden" means hidden until a poll runs: this reveals it with its In animation. */
            sporePollSetVisible(el, true);
        }

        var size = sporeAttr(el, 'data-spore-poll-font-size', '');
        if (size) { el.style.fontSize = parseFloat(size) + 'px'; }
        var color = sporeAttr(el, 'data-spore-poll-color', el.hasAttribute('data-spore-poll-color') ? '#ffffff' : '');
        if (color) { el.style.color = color; }
        var weight = sporeAttr(el, 'data-spore-poll-weight', '');
        if (weight) { el.style.fontWeight = weight; }
        var bg = sporeAttr(el, 'data-spore-poll-bg', '');
        if (bg) { el.style.background = bg; }

        var cfg = sporePollConfig(el);
        if (data.twitch_poll) {
            /* Votes come from the Twitch poll, so chat keywords and "type a keyword" don't apply. */
            cfg.showKeywords = false;
            cfg.footText = '';
        }
        sporePollApplyLook(el, cfg, status);
        var options = Array.isArray(data.options) ? data.options.slice() : [];
        var winnerMode = sporeAttr(el, 'data-spore-poll-winner-mode', 'highlight');
        if (status === 'ended' && winnerMode === 'winner_only') {
            var won = options.filter(function (row) { return row && row.winner; });
            if (won.length) { options = won; }  /* nobody voted: show every option, not an empty card */
        }
        var host = sporePollChild(el, 'spore-poll-options');
        if (!host) { return; }
        sporeUpdatePollClock(el);
        sporeArmPollClock(el, data);
        sporePollPaintFoot(el, cfg, data);
        var horizontal = cfg.style === 'cards' || sporeAttr(el, 'data-spore-poll-layout', 'vertical') === 'horizontal';
        var gap = parseFloat(sporeAttr(el, 'data-spore-poll-gap', '8'));
        if (!isFinite(gap) || gap < 0) { gap = 0; }
        var leader = 0;
        options.forEach(function (row) {
            var count = Number(row && row.votes || 0);
            if (count > leader) { leader = count; }
        });
        var reserved = sporePollReserved(el);
        var style = window.getComputedStyle(el);
        var padY = (parseFloat(style.paddingTop) || 0) + (parseFloat(style.paddingBottom) || 0);
        var availH = Math.max(0, el.clientHeight - padY - reserved);
        host.style.height = availH + 'px';
        var probe = sporePollMakeOption(options[0] || { name: 'Option', votes: 0, percent: 0 }, cfg, 1);
        sporePollUpdateOption(probe, options[0] || { name: 'Option', votes: 0, percent: 0 }, cfg, leader, status);
        var fit = options.length ? sporePollFitCount(el, host, probe, gap, horizontal, reserved) : 1;
        if (horizontal && options.length) {
            /* Options share the width, so fit by a minimum width rather than the probe's (a row on
               its own is as wide as the block). */
            var tileW = (parseFloat(window.getComputedStyle(el).fontSize) || 22) * (cfg.style === 'cards' ? 4.5 : 6);
            var padX = (parseFloat(style.paddingLeft) || 0) + (parseFloat(style.paddingRight) || 0);
            fit = Math.max(1, Math.floor((Math.max(0, el.clientWidth - padX) + gap) / (tileW + gap)));
        }
        var maxItems = parseInt(sporeAttr(el, 'data-spore-poll-max', '6'), 10);
        if (!isFinite(maxItems) || maxItems < 0) { maxItems = 0; }
        var pageSize = maxItems > 0 ? Math.min(maxItems, fit) : fit;
        if (pageSize < 1) { pageSize = 1; }
        var pageCount = Math.max(1, Math.ceil((options.length || 1) / pageSize));
        if ((el._sporePollPage || 0) >= pageCount) { el._sporePollPage = 0; }
        var rotatorOn = sporeOn(el, 'data-spore-poll-rotator', false) && options.length > pageSize;
        var rotSeconds = parseFloat(sporeAttr(el, 'data-spore-poll-rotator-seconds', '5'));
        if (!isFinite(rotSeconds) || rotSeconds <= 0) { rotSeconds = 5; }
        sporeArmPollRotator(el, pageCount, rotSeconds, rotatorOn);
        var page = rotatorOn ? (el._sporePollPage || 0) : 0;
        var slice = options.slice(page * pageSize, (page * pageSize) + pageSize);
        var shape = [cfg.style, cfg.showBars, cfg.showKeywords, cfg.showRank, horizontal, page].join('|');

        /* Same options on the same page: update in place so bars grow smoothly. */
        var current = host.querySelector('.spore-poll-page:not(.is-exiting)');
        if (!fromRotator && current && current._sporeShape === shape) {
            var known = {};
            Array.prototype.forEach.call(current.children, function (node) {
                known[node.getAttribute('data-option-id')] = node;
            });
            var ids = slice.map(function (row) { return String(row && row.id != null ? row.id : (row && row.name) || ''); });
            var allKnown = ids.length === current.children.length && ids.every(function (id) { return !!known[id]; });
            if (allKnown) {
                slice.forEach(function (row, i) {
                    var node = known[ids[i]];
                    current.appendChild(node);
                    var badge = node.querySelector('.spore-poll-rank');
                    if (badge) { badge.textContent = String(page * pageSize + i + 1); }
                    sporePollUpdateOption(node, row, cfg, leader, status);
                });
                current.style.gap = gap + 'px';
                return;
            }
        }

        var previousWidths = {};
        if (current) {
            Array.prototype.forEach.call(current.children, function (node) {
                var fillOld = node.querySelector('.spore-poll-bar-fill');
                if (fillOld) { previousWidths[node.getAttribute('data-option-id')] = fillOld.style.getPropertyValue('--sp-fill'); }
            });
        }
        var heldPage = null;
        if (fromRotator) {
            heldPage = current;
            if (heldPage) { heldPage.remove(); }
        }
        host.textContent = '';
        host.style.position = 'relative';
        host.style.overflow = 'hidden';
        host.style.transform = 'translateZ(0)';
        var pageEl = document.createElement('div');
        pageEl.className = 'spore-poll-page' + (horizontal ? ' is-horizontal' : '');
        pageEl.style.gap = gap + 'px';
        pageEl._sporeShape = shape;
        var anim = 'none';
        var animMs = 400;
        if (fromRotator) {
            anim = sporePollAnimClass(sporeAttr(el, 'data-spore-poll-rotator-anim', 'slide_horizontal'));
            animMs = parseFloat(sporeAttr(el, 'data-spore-poll-rotator-anim-ms', '400'));
            if (!isFinite(animMs) || animMs < 0) { animMs = 400; }
        }
        var fresh = [];
        slice.forEach(function (row, i) {
            var node = sporePollMakeOption(row, cfg, page * pageSize + i + 1);
            var id = node.getAttribute('data-option-id');
            var fillNew = node.querySelector('.spore-poll-bar-fill');
            if (fillNew && previousWidths[id]) { fillNew.style.setProperty('--sp-fill', previousWidths[id]); }
            pageEl.appendChild(node);
            fresh.push([node, row]);
        });
        var previous = heldPage;
        if (previous && anim !== 'none') {
            previous.classList.add('is-exiting', 'is-exit-' + anim);
            previous.style.position = 'absolute';
            previous.style.left = '0';
            previous.style.right = '0';
            previous.style.top = '0';
            previous.style.width = '100%';
            previous.style.margin = '0';
            previous.style.animationDuration = (animMs / 1000) + 's';
            host.appendChild(previous);
            var removePrevious = function () {
                if (previous.parentNode === host) { host.removeChild(previous); }
            };
            previous.addEventListener('animationend', removePrevious);
            setTimeout(removePrevious, animMs + 50);
        }
        if (fromRotator && anim !== 'none') {
            pageEl.classList.add('is-' + anim);
            pageEl.style.animationDuration = (animMs / 1000) + 's';
        }
        host.appendChild(pageEl);
        /* Lay out the old widths first (forced reflow) so a reorder still animates to the
           new widths. No requestAnimationFrame: browsers pause it for hidden sources. */
        if (cfg.animate) { void pageEl.offsetWidth; }
        fresh.forEach(function (pair) { sporePollUpdateOption(pair[0], pair[1], cfg, leader, status); });
    }

    function sporePollIsMine(payload) {
        var mine = sporePollTemplateName();
        return !!(payload && payload.template && mine && String(payload.template) === mine);
    }

    /* feedDriven: a Data feed repaints the poll, so only replay state on load and
       announce the result here (the feed handles poll_state / poll_ended). */
    function sporeBindPoll(el, feedDriven) {
        if (!el || el.getAttribute('data-spore-poll-bound') === '1') { return; }
        el.setAttribute('data-spore-poll-bound', '1');
        function onPayload(payload) {
            payload = payload || {};
            if (!sporePollIsMine(payload)) { return; }
            sporePaintPoll(el, payload);
        }
        if (typeof socket !== 'undefined' && socket && socket.on) {
            if (!feedDriven) { socket.on('poll_state', onPayload); }
            socket.on('poll_ended', function (payload) {
                if (!feedDriven) { onPayload(payload); }
                payload = payload || {};
                var mine = sporePollTemplateName();
                if (payload.template && mine && String(payload.template) === mine) {
                    sporeEmitOutput('poll_result', el.id, {
                        winners: payload.winners || [],
                        total_votes: payload.total_votes || 0,
                        options: payload.options || []
                    });
                }
            });
            socket.on('poll_sync', onPayload);
            sporeAskState('poll_request_state', { template: sporePollTemplateName() });
        }
        sporePaintPoll(el, { status: 'idle', options: [] });
    }

    /* Prediction widget: a Twitch prediction card. One row per outcome with a bar sized by
       its share of the channel points, optional stats (points, predictors, share, payout
       ratio, top predictor), a Live/countdown chip until it locks, then the result. */
    var SPORE_PRED_PALETTE = ['#22c55e', '#f59e0b', '#06b6d4', '#a855f7', '#ef4444', '#84cc16', '#eab308', '#14b8a6'];

    function sporePredChild(el, cls) {
        return el.querySelector('.' + cls);
    }

    function sporePredCompact(n) {
        n = Number(n || 0);
        if (!isFinite(n)) { return '0'; }
        var abs = Math.abs(n);
        function trim(v) { return String(Math.round(v * 10) / 10).replace(/\.0$/, ''); }
        if (abs >= 1e9) { return trim(n / 1e9) + 'B'; }
        if (abs >= 1e6) { return trim(n / 1e6) + 'M'; }
        if (abs >= 1e4) { return trim(n / 1e3) + 'K'; }
        return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    }

    function sporePredConfig(el) {
        var extra = String(sporeAttr(el, 'data-spore-pred-extra-colors', '') || '')
            .split(',').map(function (c) { return c.trim(); }).filter(Boolean);
        return {
            title: sporeAttr(el, 'data-spore-pred-title', ''),
            showTimer: sporeOn(el, 'data-spore-pred-timer', true),
            showTimerBar: sporeOn(el, 'data-spore-pred-timer-bar', true),
            showPoints: sporeOn(el, 'data-spore-pred-points', true),
            showUsers: sporeOn(el, 'data-spore-pred-users', true),
            showPercent: sporeOn(el, 'data-spore-pred-percent', true),
            showRatio: sporeOn(el, 'data-spore-pred-ratio', true),
            showTop: sporeOn(el, 'data-spore-pred-top', false),
            showTotal: sporeOn(el, 'data-spore-pred-total', true),
            footText: sporeAttr(el, 'data-spore-pred-foot-text', ''),
            lockedText: sporeTextAttr(el, 'data-spore-pred-locked-text', 'Predictions locked'),
            wonText: sporeTextAttr(el, 'data-spore-pred-won-text', '{winner} won!'),
            refundText: sporeTextAttr(el, 'data-spore-pred-refund-text', 'Refunded'),
            colors: [sporeAttr(el, 'data-spore-pred-color-1', '#387aff'), sporeAttr(el, 'data-spore-pred-color-2', '#f5009b')]
                .concat(extra.length ? extra : SPORE_PRED_PALETTE),
            track: sporeAttr(el, 'data-spore-pred-track', 'rgba(255,255,255,0.15)'),
            winner: sporeAttr(el, 'data-spore-pred-winner', '#facc15'),
            barHeight: parseFloat(sporeAttr(el, 'data-spore-pred-bar-height', '12')),
            barRadius: parseFloat(sporeAttr(el, 'data-spore-pred-bar-radius', '12')),
            gap: parseFloat(sporeAttr(el, 'data-spore-pred-gap', '10')),
            winnerFx: String(sporeAttr(el, 'data-spore-pred-winner-fx', 'glow')).toLowerCase(),
            dim: sporeOn(el, 'data-spore-pred-dim', true),
            shadow: sporeOn(el, 'data-spore-pred-shadow', true),
            animate: sporeOn(el, 'data-spore-pred-animate', true)
        };
    }

    function sporePredColor(cfg, index, outcome) {
        var name = String(outcome && outcome.color || '').toLowerCase();
        if (index < 2 && (name === 'blue' || name === 'pink')) { return name === 'blue' ? cfg.colors[0] : cfg.colors[1]; }
        return cfg.colors[index % cfg.colors.length] || cfg.colors[0];
    }

    function sporePredRemaining(el, data) {
        if (!data || data.status !== 'active' || !data.locks_at) { return null; }
        sporeNotePollClock(el, data);
        var skew = el._sporePollSkew || 0;
        return Math.max(0, Number(data.locks_at) - ((Date.now() / 1000) + skew));
    }

    function sporePredWinnerName(data) {
        var outcomes = Array.isArray(data && data.outcomes) ? data.outcomes : [];
        for (var i = 0; i < outcomes.length; i++) {
            var o = outcomes[i] || {};
            if (o.winner || (data.winning_outcome_id && String(o.id) === String(data.winning_outcome_id))) {
                return String(o.name || '');
            }
        }
        return '';
    }

    function sporeUpdatePredClock(el) {
        var data = el._sporePredLast || {};
        var cfg = el._sporePredCfg || sporePredConfig(el);
        var chip = sporePredChild(el, 'spore-pred-chip');
        var timer = sporePredChild(el, 'spore-pred-timer');
        var remain = sporePredRemaining(el, data);
        var status = String(data.status || 'idle');
        if (chip) {
            var text = '';
            chip.classList.remove('is-live');
            if (status === 'active' && cfg.showTimer) {
                text = remain != null ? sporeFormatPollClock(remain) : 'Live';
                chip.classList.add('is-live');
            } else if (status === 'locked') {
                text = cfg.lockedText;
            } else if (status === 'resolved') {
                text = String(cfg.wonText || '').replace(/\{winner\}/g, sporePredWinnerName(data));
            } else if (status === 'canceled') {
                text = cfg.refundText;
            }
            chip.hidden = !text;
            if (chip.textContent !== text) { chip.textContent = text; }
        }
        var head = sporePredChild(el, 'spore-pred-head');
        var title = sporePredChild(el, 'spore-pred-title');
        if (head) { head.hidden = !(title && title.textContent) && !(chip && !chip.hidden); }
        if (!timer) { return; }
        var total = Number(el._sporePredWindow || 0);
        if (status !== 'active' || remain == null || !cfg.showTimerBar || total <= 0) {
            timer.hidden = true;
            return;
        }
        timer.hidden = false;
        var fill = timer.querySelector('.spore-pred-timer-fill');
        if (fill) { fill.style.width = Math.max(0, Math.min(100, (remain / total) * 100)) + '%'; }
    }

    function sporeArmPredClock(el, data) {
        var want = !!(data && data.status === 'active' && data.locks_at);
        if (!want) {
            if (el._sporePredClock) { clearInterval(el._sporePredClock); el._sporePredClock = null; }
            return;
        }
        if (el._sporePredClock) { return; }
        el._sporePredClock = setInterval(function () { sporeUpdatePredClock(el); }, 250);
    }

    function sporePredSetVisible(el, visible) {
        if (visible) {
            el.style.display = '';
            if (el.getAttribute('data-spore-hidden') === 'true') {
                el._sporePredStartHidden = true;
                sporeFeedShow(el);
            }
            return;
        }
        if (el._sporePredStartHidden) {
            if (el.getAttribute('data-spore-hidden') !== 'true') { sporeFeedHide(el); }
        } else {
            el.style.display = 'none';
        }
    }

    function sporePredStatsHtml(cfg, outcome) {
        var bits = [];
        if (cfg.showPoints) { bits.push('<span class="spore-pred-stat is-points">' + sporePredCompact(outcome.points) + '</span>'); }
        if (cfg.showUsers) { bits.push('<span class="spore-pred-stat is-users' + (Number(outcome.users) === 1 ? ' is-one' : '') + '">' + sporePredCompact(outcome.users) + '</span>'); }
        if (cfg.showRatio) {
            var ratio = Number(outcome.ratio);
            bits.push('<span class="spore-pred-stat is-ratio">1:' + (isFinite(ratio) && ratio > 0 ? (Math.round(ratio * 100) / 100) : '–') + '</span>');
        }
        return bits.join('');
    }

    function sporePredTopText(outcome) {
        var top = Array.isArray(outcome.top_predictors) ? outcome.top_predictors[0] : null;
        if (!top || !top.name) { return ''; }
        var won = top.points_won != null && Number(top.points_won) > 0;
        return 'Top: ' + String(top.name) + ' · ' + sporePredCompact(won ? top.points_won : top.points_used) + (won ? ' won' : '');
    }

    function sporePaintPrediction(el, data) {
        if (!el) { return; }
        data = data || {};
        var status = String(data.status || 'idle');
        var previous = el._sporePredLast || {};
        el._sporePredLast = data;
        if (status === 'active' && data.locks_at) {
            /* Window length for the timer bar: from the first active payload of this prediction. */
            if (Number(data.started_at) > 0 && Number(data.locks_at) > Number(data.started_at)) {
                el._sporePredWindow = Number(data.locks_at) - Number(data.started_at);
            } else if (previous.prediction_id !== data.prediction_id || !el._sporePredWindow) {
                sporeNotePollClock(el, data);
                var skewNow = (Date.now() / 1000) + (el._sporePollSkew || 0);
                el._sporePredWindow = Math.max(1, Number(data.locks_at) - skewNow);
            }
        }
        if (status === 'active' || status === 'locked') {
            if (el._sporePredHide) { clearTimeout(el._sporePredHide); el._sporePredHide = null; el._sporePredHideAt = null; }
        }
        if (status === 'idle' || !Array.isArray(data.outcomes) || !data.outcomes.length) {
            sporePredSetVisible(el, false);
            sporeArmPredClock(el, null);
            sporeArmPredPager(el, 1);
            return;
        }
        var ended = status === 'resolved' || status === 'canceled';
        var autohide = parseFloat(sporeAttr(el, 'data-spore-pred-autohide', '60'));
        if (!isFinite(autohide) || autohide < 0) { autohide = 0; }
        if (ended && autohide > 0) {
            var endedAt = Number(data.ended_at || 0);
            sporeNotePollClock(el, data);
            var age = endedAt ? ((Date.now() / 1000) + (el._sporePollSkew || 0)) - endedAt : autohide;
            if (age >= autohide) {
                sporePredSetVisible(el, false);
                sporeArmPredClock(el, null);
                sporeArmPredPager(el, 1);
                return;
            }
            sporePredSetVisible(el, true);
            if (el._sporePredHideAt !== endedAt) {
                if (el._sporePredHide) { clearTimeout(el._sporePredHide); }
                el._sporePredHideAt = endedAt;
                el._sporePredHide = setTimeout(function () { sporePredSetVisible(el, false); }, Math.max(0, (autohide - age) * 1000));
            }
        } else {
            sporePredSetVisible(el, true);
        }

        var size = sporeAttr(el, 'data-spore-pred-font-size', '');
        if (size) { el.style.fontSize = parseFloat(size) + 'px'; }
        var color = sporeAttr(el, 'data-spore-pred-color', el.hasAttribute('data-spore-pred-color') ? '#ffffff' : '');
        if (color) { el.style.color = color; }
        var weight = sporeAttr(el, 'data-spore-pred-weight', '');
        if (weight) { el.style.fontWeight = weight; }
        var bg = sporeAttr(el, 'data-spore-pred-bg', '');
        if (bg) { el.style.background = bg; }

        var cfg = sporePredConfig(el);
        el._sporePredCfg = cfg;
        var s = el.style;
        s.setProperty('--sp-track', cfg.track);
        s.setProperty('--sp-win', cfg.winner);
        s.setProperty('--sp-barh', (isFinite(cfg.barHeight) && cfg.barHeight >= 0 ? cfg.barHeight : 12) + 'px');
        s.setProperty('--sp-radius', (isFinite(cfg.barRadius) && cfg.barRadius >= 0 ? cfg.barRadius : 12) + 'px');
        var cls = el.classList;
        cls.toggle('is-animated', cfg.animate);
        cls.toggle('is-dim-losers', cfg.dim);
        cls.toggle('has-shadow', cfg.shadow);
        cls.toggle('fx-glow', cfg.winnerFx === 'glow');
        cls.toggle('fx-pulse', cfg.winnerFx === 'pulse');
        ['active', 'locked', 'resolved', 'canceled'].forEach(function (name) { cls.toggle('is-' + name, status === name); });

        var title = sporePredChild(el, 'spore-pred-title');
        var titleText = cfg.title || String(data.title || '');
        if (title && title.textContent !== titleText) { title.textContent = titleText; }

        var host = sporePredChild(el, 'spore-pred-outcomes');
        if (host) {
            host.style.gap = (isFinite(cfg.gap) && cfg.gap >= 0 ? cfg.gap : 10) + 'px';
            var outcomes = data.outcomes;
            var key = outcomes.map(function (o) { return String(o && o.id); }).join('|');
            if (host._sporePredKey !== key) {
                host._sporePredKey = key;
                host.innerHTML = outcomes.map(function () {
                    return '<div class="spore-pred-outcome"><div class="spore-pred-row"><span class="spore-pred-name"></span>' +
                        '<span class="spore-pred-pct"></span></div><div class="spore-pred-bar"><div class="spore-pred-bar-fill"></div></div>' +
                        '<div class="spore-pred-stats"></div><div class="spore-pred-top"></div></div>';
                }).join('');
                if (cfg.animate) { void host.offsetWidth; }
            }
            var rows = host.querySelectorAll('.spore-pred-outcome');
            outcomes.forEach(function (outcome, i) {
                outcome = outcome || {};
                var row = rows[i];
                if (!row) { return; }
                var winner = !!(outcome.winner || (data.winning_outcome_id && String(outcome.id) === String(data.winning_outcome_id)));
                row.classList.toggle('is-winner', status === 'resolved' && winner);
                row.style.setProperty('--sp-pc', sporePredColor(cfg, i, outcome));
                var name = row.querySelector('.spore-pred-name');
                if (name && name.textContent !== String(outcome.name || '')) { name.textContent = String(outcome.name || ''); }
                var pct = row.querySelector('.spore-pred-pct');
                var percent = Math.max(0, Math.min(100, Number(outcome.percent || 0)));
                if (pct) {
                    pct.hidden = !cfg.showPercent;
                    pct.textContent = Math.round(percent) + '%';
                }
                var fill = row.querySelector('.spore-pred-bar-fill');
                if (fill) { fill.style.width = percent + '%'; }
                var stats = row.querySelector('.spore-pred-stats');
                if (stats) {
                    var html = sporePredStatsHtml(cfg, outcome);
                    stats.hidden = !html;
                    if (stats._sporeHtml !== html) { stats._sporeHtml = html; stats.innerHTML = html; }
                }
                var top = row.querySelector('.spore-pred-top');
                if (top) {
                    var topText = cfg.showTop ? sporePredTopText(outcome) : '';
                    top.hidden = !topText;
                    top.textContent = topText;
                }
            });
        }

        var foot = sporePredChild(el, 'spore-pred-foot');
        if (foot) {
            var note = sporePredChild(el, 'spore-pred-foot-text');
            var right = sporePredChild(el, 'spore-pred-total');
            var totalText = cfg.showTotal
                ? sporePredCompact(data.total_points) + ' points · ' + sporePredCompact(data.total_users) +
                  (Number(data.total_users) === 1 ? ' predictor' : ' predictors')
                : '';
            if (note) { note.textContent = cfg.footText; }
            if (right) { right.textContent = totalText; }
            foot.hidden = !cfg.footText && !totalText;
        }
        sporeUpdatePredClock(el);
        sporeArmPredClock(el, data);
        sporePredFit(el, false);
    }

    /* Twitch allows ten outcomes. When they don't all fit, the block shows as many as do and turns
       the page every few seconds; the result starts with the winner and stays there. */
    var SPORE_PRED_PAGE_MS = 6000;

    function sporePredFit(el, turned) {
        var host = sporePredChild(el, 'spore-pred-outcomes');
        if (!host) { return; }
        var rows = Array.prototype.slice.call(host.querySelectorAll('.spore-pred-outcome'));
        rows.forEach(function (row) { row.hidden = false; row.style.order = ''; row.classList.remove('is-turned'); });
        el.classList.remove('is-paged');
        var style = window.getComputedStyle(el);
        var outerGap = parseFloat(style.rowGap || style.gap) || 0;
        var room = (Number(el.clientHeight) || 0) - (parseFloat(style.paddingTop) || 0) - (parseFloat(style.paddingBottom) || 0);
        if (!(room > 0)) { return; }  /* not laid out (hidden source) */
        ['spore-pred-head', 'spore-pred-timer', 'spore-pred-foot'].forEach(function (cls) {
            var part = sporePredChild(el, cls);
            if (part && !part.hidden) { room -= part.offsetHeight + outerGap; }
        });
        var gap = parseFloat(host.style.gap) || 0;
        var tallest = rows.reduce(function (h, row) { return Math.max(h, row.offsetHeight || 0); }, 1);
        var used = rows.reduce(function (h, row) { return h + (row.offsetHeight || 0) + gap; }, -gap);
        if (used <= room + 1) { sporeArmPredPager(el, 1); return; }
        var size = Math.max(1, Math.floor((room + gap) / (tallest + gap)));
        var status = String((el._sporePredLast || {}).status || '');
        var turning = status === 'active' || status === 'locked';
        var pages = turning ? Math.ceil(rows.length / size) : 1;
        var page = turning ? (el._sporePredPage || 0) % pages : 0;
        if (!turning) {
            rows.sort(function (a, b) { return (b.classList.contains('is-winner') ? 1 : 0) - (a.classList.contains('is-winner') ? 1 : 0); });
        }
        rows.forEach(function (row, i) {
            row.hidden = i < page * size || i >= (page + 1) * size;
            row.style.order = String(i);
            if (turned && !row.hidden) { row.classList.add('is-turned'); }
        });
        el.classList.add('is-paged');
        sporeArmPredPager(el, pages);
    }

    function sporeArmPredPager(el, pages) {
        if (pages < 2) {
            if (el._sporePredPager) { clearInterval(el._sporePredPager); el._sporePredPager = null; }
            el._sporePredPage = 0;
            return;
        }
        if (el._sporePredPager) { return; }
        el._sporePredPager = setInterval(function () {
            el._sporePredPage = (el._sporePredPage || 0) + 1;
            sporePredFit(el, true);
        }, SPORE_PRED_PAGE_MS);
    }

    /* feedDriven: a Data feed repaints the widget, so only replay state on load and
       announce the result here (the feed handles prediction_state / prediction_ended). */
    function sporeBindPrediction(el, feedDriven) {
        if (!el || el.getAttribute('data-spore-pred-bound') === '1') { return; }
        el.setAttribute('data-spore-pred-bound', '1');
        function onPayload(payload) {
            payload = payload || {};
            if (!sporePollIsMine(payload)) { return; }
            sporePaintPrediction(el, payload);
        }
        if (typeof socket !== 'undefined' && socket && socket.on) {
            if (!feedDriven) { socket.on('prediction_state', onPayload); }
            socket.on('prediction_ended', function (payload) {
                if (!feedDriven) { onPayload(payload); }
                payload = payload || {};
                if (!sporePollIsMine(payload)) { return; }
                sporeEmitOutput('prediction_result', el.id, {
                    winner: sporePredWinnerName(payload) || null,
                    status: payload.status || '',
                    total_points: payload.total_points || 0,
                    outcomes: payload.outcomes || []
                });
            });
            socket.on('prediction_sync', onPayload);
            sporeAskState('prediction_request_state', { template: sporePollTemplateName() });
        }
        sporePaintPrediction(el, { status: 'idle', outcomes: [] });
    }

    /* Confetti block: a canvas the size of the block. Each burst adds pieces over the
       block's duration; several bursts can overlap. Draws with requestAnimationFrame when
       the browser runs it, otherwise with a timer. */
    function sporeConfettiConfig(el) {
        function num(attr, fallback, min, max) {
            var v = parseFloat(sporeAttr(el, attr, String(fallback)));
            if (!isFinite(v)) { v = fallback; }
            return Math.max(min, Math.min(max, v));
        }
        var colors = String(sporeAttr(el, 'data-spore-confetti-colors', '')).split(/[\n,]+/).map(function (c) {
            return c.trim();
        }).filter(Boolean);
        return {
            count: num('data-spore-confetti-count', 150, 1, 2000),
            duration: num('data-spore-confetti-duration', 5, 0.2, 60),
            spread: num('data-spore-confetti-spread', 70, 5, 360),
            size: num('data-spore-confetti-size', 10, 2, 60),
            gravity: num('data-spore-confetti-gravity', 1, 0, 5),
            origin: String(sporeAttr(el, 'data-spore-confetti-origin', 'sides')).toLowerCase(),
            colors: colors.length ? colors : ['#7c3aed', '#2563eb', '#e11d48', '#16a34a', '#d97706', '#facc15']
        };
    }

    function sporeConfettiPiece(cfg, w, h, side) {
        var rad = Math.PI / 180;
        var angle;
        var x;
        var y;
        var speed = (0.55 + Math.random() * 0.6) * Math.max(w, h) * 0.022;
        if (cfg.origin === 'top') {
            x = Math.random() * w;
            y = -cfg.size;
            angle = 90 + (Math.random() - 0.5) * Math.min(cfg.spread, 90);
            speed *= 0.35;
        } else if (cfg.origin === 'center') {
            x = w / 2;
            y = h / 2;
            angle = 270 + (Math.random() - 0.5) * cfg.spread;
        } else {
            x = side ? w : 0;
            y = h * 0.85;
            angle = (side ? 240 : 300) + (Math.random() - 0.5) * cfg.spread;
        }
        return {
            x: x, y: y,
            vx: Math.cos(angle * rad) * speed,
            vy: Math.sin(angle * rad) * speed,
            rot: Math.random() * 360, vr: (Math.random() - 0.5) * 18,
            tilt: Math.random() * Math.PI, vt: 0.05 + Math.random() * 0.1,
            w: cfg.size * (0.6 + Math.random() * 0.6), h: cfg.size * (0.35 + Math.random() * 0.4),
            color: cfg.colors[Math.floor(Math.random() * cfg.colors.length)],
            round: Math.random() < 0.25,
            g: cfg.gravity,
            age: 0, life: 2.6 + Math.random() * 1.8
        };
    }

    function sporeConfettiBurst(el) {
        var canvas = el && el.querySelector('.spore-confetti-canvas');
        if (!canvas || !canvas.getContext) { return; }
        var cfg = sporeConfettiConfig(el);
        var state = el._sporeConfetti || (el._sporeConfetti = { pieces: [], spawns: [], running: false });
        var started = Date.now();
        state.spawns.push({ cfg: cfg, started: started, made: 0 });
        if (state.running) { return; }
        state.running = true;
        var ctx = canvas.getContext('2d');
        var last = Date.now();
        var raf = window.requestAnimationFrame;
        function schedule() {
            if (raf && !document.hidden) { raf(step); } else { setTimeout(step, 16); }
        }
        function step() {
            var now = Date.now();
            var dt = Math.min(0.05, (now - last) / 1000);
            last = now;
            var dpr = window.devicePixelRatio || 1;
            var w = el.clientWidth || 1;
            var h = el.clientHeight || 1;
            if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
                canvas.width = Math.round(w * dpr);
                canvas.height = Math.round(h * dpr);
            }
            state.spawns = state.spawns.filter(function (spawn) {
                var t = (now - spawn.started) / 1000;
                var emitFor = spawn.cfg.duration * 0.6;
                var due = Math.min(spawn.cfg.count, Math.ceil(spawn.cfg.count * Math.min(1, t / emitFor)));
                while (spawn.made < due) {
                    state.pieces.push(sporeConfettiPiece(spawn.cfg, w, h, spawn.made % 2 === 1));
                    spawn.made++;
                }
                return spawn.made < spawn.cfg.count;
            });
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            ctx.clearRect(0, 0, w, h);
            var frame = dt * 60;
            state.pieces = state.pieces.filter(function (p) {
                p.age += dt;
                p.vy += 0.32 * p.g * frame;
                p.vx *= Math.pow(0.985, frame);
                p.vy *= Math.pow(0.985, frame);
                p.x += p.vx * frame;
                p.y += p.vy * frame;
                p.rot += p.vr * frame;
                p.tilt += p.vt * frame;
                var fade = Math.max(0, Math.min(1, (p.life - p.age) / 0.6));
                if (fade <= 0 || p.y > h + 40) { return false; }
                ctx.save();
                ctx.globalAlpha = fade;
                ctx.translate(p.x, p.y);
                ctx.rotate(p.rot * Math.PI / 180);
                ctx.scale(1, Math.abs(Math.cos(p.tilt)) * 0.8 + 0.2);
                ctx.fillStyle = p.color;
                if (p.round) {
                    ctx.beginPath();
                    ctx.arc(0, 0, p.h * 0.6, 0, Math.PI * 2);
                    ctx.fill();
                } else {
                    ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
                }
                ctx.restore();
                return true;
            });
            if (state.pieces.length || state.spawns.length) {
                schedule();
            } else {
                state.running = false;
                ctx.clearRect(0, 0, w, h);
            }
        }
        schedule();
    }

    window.sporeConfetti = function (id) {
        var el = document.getElementById(id);
        if (el) { sporeConfettiBurst(el); }
    };

    /* Emote rain block: chat emotes (or a chosen set) fall, bounce or float up as
       images inside the block. One animation loop per block; at most `max` on screen. */
    var SPORE_EMOTE_CDN = 'https://static-cdn.jtvnw.net/emoticons/v2/';

    function sporeEmoteUrl(id) {
        var text = String(id == null ? '' : id).trim();
        if (!text) { return ''; }
        if (/^(https?:|data:|\/|assets\/)/i.test(text)) { return text; }
        return SPORE_EMOTE_CDN + encodeURIComponent(text) + '/default/dark/3.0';
    }

    function sporeEmoteRainConfig(el) {
        function num(name, fallback, min, max) {
            var v = Number(sporeAttr(el, name, fallback));
            if (!isFinite(v)) { v = fallback; }
            return Math.max(min, Math.min(max, v));
        }
        return {
            size: num('data-spore-emote-size', 56, 8, 400),
            perMessage: num('data-spore-emote-per-message', 8, 1, 100),
            burst: num('data-spore-emote-burst', 30, 1, 300),
            duration: num('data-spore-emote-duration', 5, 0.5, 60),
            max: num('data-spore-emote-max', 120, 1, 600),
            motion: String(sporeAttr(el, 'data-spore-emote-motion', 'fall')).toLowerCase(),
            from: { kick: sporeOn(el, 'data-spore-emote-kick', false), '7tv': sporeOn(el, 'data-spore-emote-7tv', false),
                bttv: sporeOn(el, 'data-spore-emote-bttv', false), ffz: sporeOn(el, 'data-spore-emote-ffz', false) },
            burstEmotes: String(sporeAttr(el, 'data-spore-emote-list', '25')).split(/[\n,]+/)
                .map(function (x) { return x.trim(); }).filter(Boolean)
        };
    }

    var SPORE_EMOTE_HOSTS = /^https:\/\/(files\.kick\.com|cdn\.7tv\.app|cdn\.betterttv\.net|cdn\.frankerfacez\.com)\//;

    /* Emote images in a chat payload: Twitch emote fragments, then GIFs; else the IRC string.
       from: {kick, '7tv', bttv, ffz}, the other services whose emotes count too (emote_parts). */
    function sporeChatEmoteUrls(raw, from) {
        var urls = [];
        if (from && raw && Array.isArray(raw.emote_parts) && (from.kick || from['7tv'] || from.bttv || from.ffz)) {
            raw.emote_parts.forEach(function (p) {
                if (!p || !p.url) { return; }
                if (p.service === 'twitch' || p.service === 'gif') { urls.push(String(p.url).replace(/\/2\.0$/, '/3.0')); }
                else if (from[p.service] === true && SPORE_EMOTE_HOSTS.test(String(p.url))) { urls.push(String(p.url)); }
            });
            return urls;
        }
        var frags = raw && raw.fragments;
        if (Array.isArray(frags)) {
            frags.forEach(function (f) {
                if (!f) { return; }
                if (f.type === 'emote' && f.emote_id) { urls.push(sporeEmoteUrl(f.emote_id)); }
                else if (f.type === 'gif' && f.url) { urls.push(String(f.url)); }
            });
        }
        if (!urls.length && raw && typeof raw.emotes === 'string' && raw.emotes) {
            /* "id:0-4,6-10/id2:12-16": one image per occurrence. */
            raw.emotes.split('/').forEach(function (part) {
                var bits = part.split(':');
                if (bits.length < 2) { return; }
                var count = bits[1].split(',').length;
                for (var n = 0; n < count; n++) { urls.push(sporeEmoteUrl(bits[0])); }
            });
        }
        return urls;
    }

    function sporeEmoteRainDrop(el, urls) {
        if (!el || !urls || !urls.length) { return; }
        var cfg = sporeEmoteRainConfig(el);
        var state = el._sporeEmotes || (el._sporeEmotes = { items: [], running: false });
        var w = el.clientWidth || 640;
        var h = el.clientHeight || 360;
        urls.forEach(function (url, n) {
            if (state.items.length >= cfg.max) {
                var old = state.items.shift();
                if (old && old.img.parentNode) { old.img.parentNode.removeChild(old.img); }
            }
            var img = document.createElement('img');
            img.className = 'spore-emote';
            img.alt = '';
            img.src = url;
            img.style.width = cfg.size + 'px';
            img.style.height = cfg.size + 'px';
            el.appendChild(img);
            var up = cfg.motion === 'float';
            state.items.push({
                img: img,
                x: Math.random() * Math.max(1, w - cfg.size),
                y: up ? h + Math.random() * 40 : -cfg.size - Math.random() * 60 - n * 6,
                vx: (Math.random() - 0.5) * (cfg.motion === 'bounce' ? 220 : 60),
                vy: up ? -(60 + Math.random() * 80) : 40 + Math.random() * 120,
                spin: (Math.random() - 0.5) * 240,
                angle: Math.random() * 40 - 20,
                born: (typeof performance !== 'undefined' ? performance.now() : Date.now()),
                life: cfg.duration * 1000 * (0.8 + Math.random() * 0.4)
            });
        });
        if (state.running) { return; }
        state.running = true;
        var last = null;
        function frame(ts) {
            var now = ts || Date.now();
            var dt = last == null ? 0.016 : Math.min(0.05, (now - last) / 1000);
            last = now;
            var c = sporeEmoteRainConfig(el);
            var width = el.clientWidth || w;
            var height = el.clientHeight || h;
            state.items = state.items.filter(function (it) {
                var age = now - it.born;
                if (age > it.life) {
                    if (it.img.parentNode) { it.img.parentNode.removeChild(it.img); }
                    return false;
                }
                if (c.motion !== 'float') { it.vy += 520 * dt; }
                it.x += it.vx * dt;
                it.y += it.vy * dt;
                it.angle += it.spin * dt;
                if (c.motion === 'bounce') {
                    if (it.y > height - c.size) { it.y = height - c.size; it.vy = -Math.abs(it.vy) * 0.62; it.vx *= 0.9; }
                    if (it.x < 0) { it.x = 0; it.vx = Math.abs(it.vx); }
                    if (it.x > width - c.size) { it.x = width - c.size; it.vx = -Math.abs(it.vx); }
                }
                var fade = Math.max(0, Math.min(1, (it.life - age) / 600));
                it.img.style.opacity = String(fade);
                it.img.style.transform = 'translate(' + it.x.toFixed(1) + 'px,' + it.y.toFixed(1) + 'px) rotate(' +
                    it.angle.toFixed(1) + 'deg)';
                return true;
            });
            if (state.items.length) {
                (window.requestAnimationFrame || function (f) { return setTimeout(function () { f(Date.now()); }, 16); })(frame);
            } else {
                state.running = false;
                last = null;
            }
        }
        (window.requestAnimationFrame || function (f) { return setTimeout(function () { f(Date.now()); }, 16); })(frame);
    }

    function sporeEmoteRainChat(el, raw) {
        var cfg = sporeEmoteRainConfig(el);
        sporeEmoteRainDrop(el, sporeChatEmoteUrls(raw, cfg.from).slice(0, cfg.perMessage));
    }

    function sporeEmoteRainBurst(el) {
        var cfg = sporeEmoteRainConfig(el);
        var pool = cfg.burstEmotes.length ? cfg.burstEmotes : ['25'];
        var urls = [];
        for (var n = 0; n < cfg.burst; n++) { urls.push(sporeEmoteUrl(pool[n % pool.length])); }
        sporeEmoteRainDrop(el, urls);
    }

    window.sporeEmoteRain = function (id) {
        var el = document.getElementById(id);
        if (el) { sporeEmoteRainBurst(el); }
    };

    /* Train meter block: a Twitch hype train (from hype_train_active) or a combo train
       that any event can feed (each one adds to the count and restarts the countdown). */
    function sporeTrainConfig(el) {
        function num(name, fallback, min, max) {
            var v = Number(sporeAttr(el, name, fallback));
            if (!isFinite(v)) { v = fallback; }
            return Math.max(min, Math.min(max, v));
        }
        return {
            windowS: num('data-spore-train-window', 60, 3, 3600),
            perLevel: num('data-spore-train-per-level', 5, 1, 10000),
            hideIdle: sporeOn(el, 'data-spore-train-hide-idle', true),
            levelFormat: sporeAttr(el, 'data-spore-train-level-format', 'Level {level}'),
            countFormat: sporeAttr(el, 'data-spore-train-count-format', '{progress} / {goal}'),
            doneFormat: sporeAttr(el, 'data-spore-train-done-format', 'Level {level} reached!')
        };
    }

    function sporeTrainState(el) {
        return el._sporeTrain || (el._sporeTrain = {
            active: false, level: 1, progress: 0, goal: 1, count: 0, expiresAt: 0, timer: null, doneUntil: 0
        });
    }

    function sporeTrainPaint(el) {
        var cfg = sporeTrainConfig(el);
        var st = sporeTrainState(el);
        var now = Date.now();
        var showing = st.active || st.doneUntil > now;
        el.classList.toggle('is-idle', cfg.hideIdle && !showing);
        el.classList.toggle('is-done', !st.active && st.doneUntil > now);
        var tokens = { level: st.level, progress: Math.floor(st.progress), goal: Math.floor(st.goal), count: st.count };
        var level = el.querySelector('.spore-train-level');
        if (level) {
            level.textContent = sporeFormatTokens(!st.active && st.doneUntil > now ? cfg.doneFormat : cfg.levelFormat, tokens);
        }
        var count = el.querySelector('.spore-train-count');
        if (count) { count.textContent = st.active ? sporeFormatTokens(cfg.countFormat, tokens) : ''; }
        var fill = el.querySelector('.spore-train-fill');
        if (fill) {
            var pct = st.goal > 0 ? Math.max(0, Math.min(100, (st.progress / st.goal) * 100)) : 0;
            fill.style.width = (st.active ? pct : st.doneUntil > now ? 100 : 0) + '%';
        }
        var left = Math.max(0, (st.expiresAt - now) / 1000);
        var time = el.querySelector('.spore-train-time');
        if (time) {
            var m = Math.floor(left / 60);
            var sec = Math.floor(left % 60);
            time.textContent = st.active && st.expiresAt ? m + ':' + (sec < 10 ? '0' : '') + sec : '';
        }
        var tfill = el.querySelector('.spore-train-timer-fill');
        if (tfill) {
            var total = Math.max(1, st.windowMs || cfg.windowS * 1000);
            tfill.style.width = (st.active && st.expiresAt ? Math.max(0, Math.min(100, (left * 1000 / total) * 100)) : 0) + '%';
        }
    }

    function sporeTrainTick(el) {
        var st = sporeTrainState(el);
        if (st.timer) { return; }
        st.timer = setInterval(function () {
            var now = Date.now();
            if (st.active && st.expiresAt && now >= st.expiresAt) { sporeTrainEnd(el); }
            sporeTrainPaint(el);
            if (!st.active && st.doneUntil <= now) {
                clearInterval(st.timer);
                st.timer = null;
                sporeTrainPaint(el);
            }
        }, 250);
    }

    function sporeTrainEnd(el) {
        var st = sporeTrainState(el);
        if (!st.active) { return; }
        st.active = false;
        st.doneUntil = Date.now() + 6000;
        st.count = 0;
        sporeTrainPaint(el);
        sporeTrainTick(el);
        if (typeof sporeEmitOutput === 'function') {
            sporeEmitOutput('train_ended', el.id, { level: st.level });
        }
    }

    /* Twitch hype train payload: start / progress / end. ``restored``: the train was already
       running when this overlay (re)loaded, so it didn't start now. */
    function sporeTrainHype(el, raw, restored) {
        var data = raw || {};
        var st = sporeTrainState(el);
        if (data.event_type === 'end' || data.active === false) {
            if (data.level != null) { st.level = Number(data.level) || st.level; }
            sporeTrainEnd(el);
            return;
        }
        var wasActive = st.active;
        st.active = true;
        st.doneUntil = 0;
        if (data.level != null) { st.level = Number(data.level) || 1; }
        if (data.progress != null) { st.progress = Number(data.progress) || 0; }
        if (data.goal != null) { st.goal = Number(data.goal) || 1; }
        var expires = Number(data.seconds_left) > 0 ? Date.now() + data.seconds_left * 1000
            : data.expires_at ? Date.parse(data.expires_at) : NaN;
        if (!isFinite(expires)) { expires = Date.now() + 5 * 60 * 1000; }
        /* Every contribution repeats the end time; the bar starts over only when it moves. */
        if (Number(data.window_seconds) > 0) { st.windowMs = data.window_seconds * 1000; }
        else if (!wasActive || !st.hype || Math.abs(expires - st.expiresAt) > 1000) { st.windowMs = Math.max(1000, expires - Date.now()); }
        st.hype = true;
        st.expiresAt = expires;
        sporeTrainPaint(el);
        sporeTrainTick(el);
        if (!wasActive && !restored && typeof sporeEmitOutput === 'function') {
            sporeEmitOutput('train_started', el.id, { level: st.level });
        }
    }

    /* After a reload or a lost connection: the train that runs now, through the same rule checks. */
    function sporeBindTrains(trains) {
        var followers = trains.filter(function (el) { return sporeFeedDrives(el.id, 'train_hype'); });
        if (!followers.length || typeof socket === 'undefined' || !socket || !socket.on) { return; }
        socket.on('hype_train_sync', function (data) {
            data = data || {};
            followers.forEach(function (el) {
                var st = sporeTrainState(el);
                if (data.active) {
                    if (sporeFeedWouldRun(el.id, 'train_hype', 'hype_train_active', data)) { sporeTrainHype(el, data, true); }
                } else if (data.ended && st.active && st.hype) {
                    sporeTrainEnd(el);
                }
            });
        });
        sporeAskState('hype_train_request_state', {});
    }

    /* Combo train: each event adds `amount` (1 by default) and restarts the countdown. */
    function sporeTrainAdd(el, amount) {
        var cfg = sporeTrainConfig(el);
        var st = sporeTrainState(el);
        var add = Number(amount);
        if (!isFinite(add) || add <= 0) { add = 1; }
        var before = st.active ? st.level : 1;
        if (!st.active) { st.count = 0; }
        st.active = true;
        st.doneUntil = 0;
        st.hype = false;
        st.count += add;
        st.level = Math.floor(st.count / cfg.perLevel) + 1;
        st.progress = st.count % cfg.perLevel;
        st.goal = cfg.perLevel;
        st.windowMs = cfg.windowS * 1000;
        st.expiresAt = Date.now() + st.windowMs;
        sporeTrainPaint(el);
        sporeTrainTick(el);
        if (st.level > before && typeof sporeEmitOutput === 'function') {
            sporeEmitOutput('train_level_up', el.id, { level: st.level, count: st.count });
        }
    }

    window.sporeTrainAdd = function (id, amount) {
        var el = document.getElementById(id);
        if (el) { sporeTrainAdd(el, amount); }
    };

    /* Leaderboard block: top viewers from Mycelian's statistics, refreshed on a timer
       and whenever its feed fires (an alert by default). */
    function sporeLbText(node, text) { if (node) { node.textContent = text == null ? '' : String(text); } }

    function sporeLeaderboardPaint(el, rows) {
        var list = el.querySelector('.spore-lb-rows');
        if (!list) { return; }
        var max = Math.max(1, Number(sporeAttr(el, 'data-spore-lb-rows', 5)) || 5);
        var rowFmt = sporeAttr(el, 'data-spore-lb-row-format', '{rank}. {username}');
        var valFmt = sporeAttr(el, 'data-spore-lb-value-format', '{value}');
        var empty = sporeAttr(el, 'data-spore-lb-empty', 'No one yet');
        while (list.firstChild) { list.removeChild(list.firstChild); }
        var shown = (Array.isArray(rows) ? rows : []).slice(0, max);
        if (!shown.length) {
            var none = document.createElement('div');
            none.className = 'spore-lb-empty';
            sporeLbText(none, empty);
            list.appendChild(none);
            return;
        }
        shown.forEach(function (row) {
            var line = document.createElement('div');
            line.className = 'spore-lb-row' + (row.rank === 1 ? ' is-first' : '');
            var name = document.createElement('span');
            name.className = 'spore-lb-name';
            sporeLbText(name, sporeFormatTokens(rowFmt, row));
            var val = document.createElement('span');
            val.className = 'spore-lb-value';
            sporeLbText(val, sporeFormatTokens(valFmt, row));
            line.appendChild(name);
            line.appendChild(val);
            list.appendChild(line);
        });
    }

    /* "Leave out names" and "Leave out hidden viewers" of a Leaderboard or Credits, for the path. */
    function sporeLeftOut(el) {
        var names = String(sporeAttr(el, 'data-spore-skip-names', '')).trim();
        var out = [];
        if (names) { out.push('without=' + encodeURIComponent(names.slice(0, 2000))); }
        if (sporeOn(el, 'data-spore-skip-hidden', false)) { out.push('hidden=1'); }
        return out.length ? '?' + out.join('&') : '';
    }

    function sporeLeaderboardRefresh(el) {
        if (!el) { return; }
        var path = 'statistics/leaderboard/' + sporeAttr(el, 'data-spore-lb-metric', 'bits') + '/' +
            sporeAttr(el, 'data-spore-lb-period', 'session') + '/' + Math.max(1, Number(sporeAttr(el, 'data-spore-lb-rows', 5)) || 5) + sporeLeftOut(el);
        sporeDbGet(path, function (rows, failed) {
            /* Can't be read right now: the list on screen stays. */
            if (failed && el._sporeLbPainted) { return; }
            if (!failed) { el._sporeLbPainted = true; }
            sporeLeaderboardPaint(el, rows);
        });
    }

    function sporeLeaderboardInit(el) {
        if (el.style && el.style.setProperty) {
            el.style.setProperty('--spore-lb-first', sporeAttr(el, 'data-spore-lb-first', '#facc15'));
        }
        sporeLeaderboardRefresh(el);
        var every = Number(sporeAttr(el, 'data-spore-lb-refresh', 30));
        if (isFinite(every) && every > 0 && !el._sporeLbTimer) {  /* 0 = never; five seconds is the fastest */
            el._sporeLbTimer = setInterval(function () { sporeLeaderboardRefresh(el); }, Math.max(5, every) * 1000);
        }
    }

    window.sporeLeaderboardRefresh = function (id) { sporeLeaderboardRefresh(document.getElementById(id)); };

    /* Credits block: end-of-stream credits from the session's statistics, scrolling up. */
    function sporeCreditsBuild(el, data) {
        var reel = el.querySelector('.spore-credits-reel');
        if (!reel) { return null; }
        if (el.style && el.style.setProperty) {
            el.style.setProperty('--spore-credits-heading', sporeAttr(el, 'data-spore-credits-heading-color', '#c4b5fd'));
            el.style.setProperty('--spore-credits-heading-size', (Number(sporeAttr(el, 'data-spore-credits-heading-size', 30)) || 30) + 'px');
        }
        while (reel.firstChild) { reel.removeChild(reel.firstChild); }
        var showAmounts = sporeOn(el, 'data-spore-credits-amounts', true);
        function add(cls, text) {
            var node = document.createElement('div');
            node.className = cls;
            sporeLbText(node, text);
            reel.appendChild(node);
            return node;
        }
        var title = sporeAttr(el, 'data-spore-credits-title', '');
        if (title) { add('spore-credits-title', title); }
        var sections = (data && Array.isArray(data.sections)) ? data.sections : [];
        var nobody = sections.length ? '' : sporeTextAttr(el, 'data-spore-credits-empty', 'Thanks to everyone who watched!');
        if (nobody) { add('spore-credits-name', nobody); }
        sections.forEach(function (sec) {
            add('spore-credits-heading', sec.heading);
            (sec.names || []).forEach(function (name, i) {
                var amount = showAmounts && sec.amounts && sec.amounts.length ? sec.amounts[i] : null;
                add('spore-credits-name', amount != null && amount !== '' ? name + ' · ' + amount : name);
            });
        });
        var end = sporeAttr(el, 'data-spore-credits-end', '');
        if (end) { add('spore-credits-end', end); }
        return reel;
    }

    function sporeCreditsRoll(el) {
        if (!el) { return; }
        var period = sporeAttr(el, 'data-spore-credits-period', 'session');
        var roll = el._sporeCreditsRoll = (el._sporeCreditsRoll || 0) + 1;
        sporeDbGet('statistics/credits/' + period + sporeLeftOut(el), function (data, failed) {
            if (el._sporeCreditsRoll !== roll) { return; } /* rolled again meanwhile */
            if (failed) {
                setTimeout(function () { if (el._sporeCreditsRoll === roll) { sporeCreditsRoll(el); } }, 5000);
                return;
            }
            var reel = sporeCreditsBuild(el, data);
            if (!reel) { return; }
            if (el._sporeCreditsJob) { clearInterval(el._sporeCreditsJob); }
            var speed = Math.max(5, Number(sporeAttr(el, 'data-spore-credits-speed', 60)) || 60);
            var loop = sporeOn(el, 'data-spore-credits-loop', false);
            var y = el.clientHeight || 400;
            var last = Date.now();
            reel.style.transform = 'translateY(' + y + 'px)';
            el._sporeCreditsJob = setInterval(function () {
                var now = Date.now();
                y -= speed * Math.min(0.2, (now - last) / 1000);
                last = now;
                var height = reel.scrollHeight || reel.offsetHeight || 0;
                if (y < -height) {
                    if (loop) {
                        y = el.clientHeight || 400;
                    } else {
                        clearInterval(el._sporeCreditsJob);
                        el._sporeCreditsJob = null;
                        if (typeof sporeEmitOutput === 'function') { sporeEmitOutput('credits_finished', el.id, {}); }
                        return;
                    }
                }
                reel.style.transform = 'translateY(' + y.toFixed(1) + 'px)';
            }, 33);
        });
    }

    window.sporeCreditsRoll = function (id) { sporeCreditsRoll(document.getElementById(id)); };

    /* Subathon timer: time left that events add to. Saved in Mycelian's database so it
       survives OBS reloads; Start / Stop / Reset come from Source Controls or Stream Deck
       (the same {template}_{id}_{start|pause|reset} events as the Timer block). */
    function sporeSlugId(value) {
        var v = String(value == null ? '' : value).replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '');
        return v || 'el';
    }

    function sporeSubathonPath(el) {
        return (window.__sporeTemplateName || 'template') + '/subathon/' + sporeSlugId(el.id);
    }

    function sporeSubathonState(el) {
        return el._sporeSub || (el._sporeSub = { running: false, remainingMs: 0, endsAt: 0, ended: false, ready: false });
    }

    function sporeSubathonLeftMs(st) {
        return st.running ? Math.max(0, st.endsAt - Date.now()) : Math.max(0, st.remainingMs);
    }

    function sporeSubathonFormat(fmt, ms) {
        var total = Math.ceil(ms / 1000);
        var d = Math.floor(total / 86400);
        var h = Math.floor(total / 3600);
        var m = Math.floor((total % 3600) / 60);
        var sec = total % 60;
        function two(n) { return (n < 10 ? '0' : '') + n; }
        /* Without hours in the format they count as minutes, without minutes as seconds. */
        if (!/\{(hh?|d|hours_in_day)\}/.test(fmt)) {
            m = Math.floor(total / 60);
            if (!/\{(mm?|total_minutes)\}/.test(fmt)) { sec = total; }
        }
        return sporeFormatTokens(fmt, {
            d: d, h: h, hh: two(h), m: m, mm: two(m), s: sec, ss: two(sec),
            hours_in_day: two(h % 24), total_minutes: Math.floor(total / 60)
        });
    }

    function sporeSubathonPaint(el) {
        var st = sporeSubathonState(el);
        var node = el.querySelector('.spore-subathon-time');
        if (!node) { return; }
        var text = st.ended ? sporeAttr(el, 'data-spore-subathon-ended', 'Subathon over!')
            : sporeSubathonFormat(sporeAttr(el, 'data-spore-subathon-format', '{h}:{mm}:{ss}'), sporeSubathonLeftMs(st));
        /* Four times a second: a paused clock must not look like something that changes. */
        if (node.textContent !== text) { node.textContent = text; }
        el.classList.toggle('is-running', st.running);
        el.classList.toggle('is-ended', st.ended);
    }

    function sporeSubathonSave(el) {
        var st = sporeSubathonState(el);
        if (!st.ready) { return; }
        sporeDbSet(sporeSubathonPath(el), {
            remaining_s: Math.round(sporeSubathonLeftMs(st) / 1000),
            running: st.running,
            ends_at: st.running ? st.endsAt : 0,
            ended: st.ended,
            updated_at: Date.now()
        });
    }

    function sporeSubathonCapMs(el) {
        var cap = Number(sporeAttr(el, 'data-spore-subathon-cap', 0));
        return isFinite(cap) && cap > 0 ? cap * 1000 : Infinity;
    }

    function sporeSubathonTick(el) {
        var st = sporeSubathonState(el);
        if (el._sporeSubTimer) { return; }
        var lastSave = Date.now();
        el._sporeSubTimer = setInterval(function () {
            if (st.running && Date.now() >= st.endsAt) {
                st.running = false;
                st.remainingMs = 0;
                st.ended = true;
                sporeSubathonSave(el);
                if (typeof sporeEmitOutput === 'function') { sporeEmitOutput('subathon_ended', el.id, {}); }
            }
            if (st.running && Date.now() - lastSave > 15000) {
                lastSave = Date.now();
                sporeSubathonSave(el);
            }
            sporeSubathonPaint(el);
        }, 250);
    }

    function sporeSubathonStart(el) {
        var st = sporeSubathonState(el);
        if (st.running || st.ended) { return; }
        st.running = true;
        st.endsAt = Date.now() + st.remainingMs;
        sporeSubathonPaint(el);
        sporeSubathonSave(el);
    }

    function sporeSubathonPause(el) {
        var st = sporeSubathonState(el);
        if (!st.running) { return; }
        st.remainingMs = sporeSubathonLeftMs(st);
        st.running = false;
        sporeSubathonPaint(el);
        sporeSubathonSave(el);
    }

    function sporeSubathonReset(el) {
        var st = sporeSubathonState(el);
        st.running = false;
        st.ended = false;
        st.remainingMs = Math.max(0, Number(sporeAttr(el, 'data-spore-subathon-initial', 3600)) || 0) * 1000;
        sporeSubathonPaint(el);
        sporeSubathonSave(el);
    }

    function sporeSubathonAdd(el, seconds) {
        var st = sporeSubathonState(el);
        var add = Number(seconds);
        if (!isFinite(add) || add === 0 || st.ended) { return; }
        if (!st.ready) { st.early = (st.early || 0) + add; return; } /* added once the saved time is read */
        var before = sporeSubathonLeftMs(st);
        var left = Math.max(0, before + add * 1000);
        if (add > 0) { left = Math.max(before, Math.min(sporeSubathonCapMs(el), left)); }  /* the limit never takes time away */
        if (left === before) { return; }
        if (left !== before + add * 1000) { add = Math.round((left - before) / 1000); }  /* what was really added */
        if (st.running) { st.endsAt = Date.now() + left; } else { st.remainingMs = left; }
        sporeSubathonPaint(el);
        sporeSubathonSave(el);
        var flash = el.querySelector('.spore-subathon-added');
        if (flash && sporeOn(el, 'data-spore-subathon-flash', true) && add > 0) {
            flash.textContent = '+' + sporeSubathonFormat(add >= 3600 ? '{h}:{mm}:{ss}' : '{m}:{ss}', add * 1000);
            flash.classList.remove('is-on');
            void flash.offsetWidth;
            flash.classList.add('is-on');
        }
        if (typeof sporeEmitOutput === 'function') {
            sporeEmitOutput('subathon_time_added', el.id, { seconds: add, remaining_s: Math.round(left / 1000) });
        }
    }

    function sporeSubathonInit(el) {
        if (el._sporeSubInit) { return; }
        el._sporeSubInit = true;
        var st = sporeSubathonState(el);
        var initialMs = Math.max(0, Number(sporeAttr(el, 'data-spore-subathon-initial', 3600)) || 0) * 1000;
        st.remainingMs = initialMs;
        sporeSubathonPaint(el);
        sporeDbLoad(sporeSubathonPath(el), function (doc) {
            if (doc && typeof doc === 'object' && doc.updated_at) {
                st.ended = !!doc.ended;
                if (doc.running && doc.ends_at) {
                    st.running = true;
                    st.endsAt = Number(doc.ends_at) || Date.now();
                } else {
                    st.running = false;
                    st.remainingMs = Math.max(0, Number(doc.remaining_s) || 0) * 1000;
                }
            } else if (sporeOn(el, 'data-spore-subathon-autostart', false)) {
                st.running = true;
                st.endsAt = Date.now() + initialMs;
            }
            st.ready = true;
            sporeSubathonPaint(el);
            sporeSubathonTick(el);
            if (st.early) { sporeSubathonAdd(el, st.early); st.early = 0; }
        });
        if (typeof socket !== 'undefined' && socket && socket.on) {
            var prefix = (window.__sporeTemplateName || '') + '_' + sporeSlugId(el.id) + '_';
            socket.on(prefix + 'start', function () { sporeSubathonStart(el); });
            socket.on(prefix + 'pause', function () { sporeSubathonPause(el); });
            socket.on(prefix + 'reset', function () { sporeSubathonReset(el); });
        }
    }

    /* Shoutout card: a raider's (or any user's) avatar, last game and a random clip,
       looked up through Mycelian's Twitch connection (twitch-api-request). */
    function sporeHelix(endpoint, params, cb) {
        if (typeof socket === 'undefined' || !socket || !socket.emit) { cb(null); return; }
        var requestId = 'spore_so_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
        var done = false;
        function finish(res) {
            if (done) { return; }
            done = true;
            try { socket.off('twitch-api-response', onResp); } catch (e) {}
            cb(res);
        }
        function onResp(res) {
            if (!res || res.requestId !== requestId) { return; }
            finish(res.success && res.data ? res.data : null);
        }
        socket.on('twitch-api-response', onResp);
        socket.emit('twitch-api-request', { endpoint: endpoint, method: 'GET', params: params, requestId: requestId });
        setTimeout(function () { finish(null); }, 15000);
    }

    function sporeHelixFirst(res) {
        return res && Array.isArray(res.data) && res.data.length ? res.data[0] : null;
    }

    function sporeShoutoutHide(el) {
        if (el._sporeSoTimer) { clearTimeout(el._sporeSoTimer); el._sporeSoTimer = null; }
        el.classList.add('is-hidden');
        var frame = el.querySelector('.spore-so-clip iframe');
        if (frame) { frame.parentNode.removeChild(frame); }
    }

    function sporeShoutoutShow(el, raw, opt) {
        var data = raw || {};
        if ((!opt || opt.show_for !== 'any') && data.alert_type && data.alert_type !== 'raid') { return; }
        var name = String(data.username || data.user_name || data.display_name || data.raider || '').trim();
        if (!name) { return; }
        var login = String(data.user_login || data.login || name).toLowerCase().replace(/[^a-z0-9_]/g, '');
        var tokens = { username: name, login: login, viewers: data.raider_count || data.viewers || '', game: data.game_name || '' };
        function set(sel, text) { var n = el.querySelector(sel); if (n) { n.textContent = text; } }
        function paintText() {
            set('.spore-so-title', sporeFormatTokens(sporeAttr(el, 'data-spore-so-title', '{username} is here!'), tokens));
            set('.spore-so-sub', tokens.game ? sporeFormatTokens(sporeTextAttr(el, 'data-spore-so-sub', 'Last seen playing {game}'), tokens) : '');
        }
        var avatar = el.querySelector('.spore-so-avatar');
        if (avatar) { avatar.removeAttribute('src'); avatar.style.visibility = 'hidden'; }
        var clipBox = el.querySelector('.spore-so-clip');
        if (clipBox) { while (clipBox.firstChild) { clipBox.removeChild(clipBox.firstChild); } }
        paintText();
        el.classList.remove('is-hidden');
        var showS = Math.max(3, Number(sporeAttr(el, 'data-spore-so-seconds', 20)) || 20);
        if (el._sporeSoTimer) { clearTimeout(el._sporeSoTimer); }
        el._sporeSoTimer = setTimeout(function () { sporeShoutoutHide(el); }, showS * 1000);
        if (typeof sporeEmitOutput === 'function') { sporeEmitOutput('shoutout_shown', el.id, { username: name }); }

        var base = 'https://api.twitch.tv/helix/';
        sporeHelix(base + 'users', { login: login }, function (res) {
            var user = sporeHelixFirst(res);
            if (!user) { return; }
            tokens.username = user.display_name || name;
            paintText();
            if (avatar && user.profile_image_url) {
                avatar.src = user.profile_image_url;
                avatar.style.visibility = 'visible';
            }
            if (!tokens.game) {
                sporeHelix(base + 'channels', { broadcaster_id: user.id }, function (ch) {
                    var info = sporeHelixFirst(ch);
                    if (info && info.game_name) { tokens.game = info.game_name; paintText(); }
                });
            }
            if (!clipBox || !sporeOn(el, 'data-spore-so-clip', true)) { return; }
            sporeHelix(base + 'clips', { broadcaster_id: user.id, first: 20 }, function (clips) {
                var maxS = Math.max(5, Number(sporeAttr(el, 'data-spore-so-clip-max', 60)) || 60);
                var list = (clips && Array.isArray(clips.data) ? clips.data : []).filter(function (c) {
                    return c && c.embed_url && (!c.duration || c.duration <= maxS);
                });
                if (!list.length) { return; }
                var clip = list[Math.floor(Math.random() * list.length)];
                var host = (typeof location !== 'undefined' && location.hostname) ? location.hostname : 'localhost';
                var frame = document.createElement('iframe');
                frame.setAttribute('allow', 'autoplay');
                frame.setAttribute('frameborder', '0');
                frame.setAttribute('scrolling', 'no');
                frame.src = clip.embed_url + '&parent=' + encodeURIComponent(host) + '&parent=localhost&autoplay=true&muted=' +
                    (sporeOn(el, 'data-spore-so-muted', false) ? 'true' : 'false');
                clipBox.appendChild(frame);
                var clipMs = (Number(clip.duration) || 0) * 1000;
                if (clipMs) {
                    clearTimeout(el._sporeSoTimer);
                    el._sporeSoTimer = setTimeout(function () { sporeShoutoutHide(el); }, Math.max(showS * 1000, clipMs + 2500));
                }
            });
        });
    }

    /* Instant replay: plays the replay buffer file Mycelian serves (instant_replay), then hides. */
    function sporeReplayStop(el, finished) {
        if (el._sporeReplayTimer) { clearTimeout(el._sporeReplayTimer); el._sporeReplayTimer = null; }
        var v = el.querySelector('.spore-replay-video');
        var name = el._sporeReplayName || '';
        var was = !!el._sporeReplayName;
        el._sporeReplayName = '';
        if (v) {
            v.onended = null;
            v.onerror = null;
            try { v.pause(); } catch (e) { /* ignore */ }
            v.removeAttribute('src');
            try { v.load(); } catch (e2) { /* ignore */ }
        }
        var sample = el.querySelector('.spore-replay-sample');
        if (sample) { sample.parentNode.removeChild(sample); }
        el.classList.add('is-hidden');
        if (finished && was && typeof sporeEmitOutput === 'function') {
            sporeEmitOutput('replay_finished', el.id, { file_name: name });
        }
    }

    function sporeReplayPlay(el, raw) {
        var d = raw || {};
        var v = el.querySelector('.spore-replay-video');
        var label = el.querySelector('.spore-replay-label');
        if (!v || (!d.url && !d.preview)) { return; }
        sporeReplayStop(el, false);
        var name = String(d.file_name || 'replay');
        el._sporeReplayName = name;
        if (label) { label.textContent = sporeTextAttr(el, 'data-spore-replay-label', 'Instant replay'); }
        var max = Number(sporeAttr(el, 'data-spore-replay-max', '0'));
        if (!isFinite(max) || max < 0) { max = 0; }
        if (!d.url) {  /* a test without a video: show the frame, its label and its place */
            var sample = document.createElement('div');
            sample.className = 'spore-replay-sample';
            sample.textContent = 'Your replay plays here';
            el.insertBefore(sample, label);
            el.classList.remove('is-hidden');
            el._sporeReplayTimer = setTimeout(function () { sporeReplayStop(el, true); }, Math.min(5, max || 5) * 1000);
            if (typeof sporeEmitOutput === 'function') { sporeEmitOutput('replay_started', el.id, { file_name: name }); }
            return;
        }
        var vol = Number(sporeAttr(el, 'data-spore-replay-volume', '100'));
        v.volume = isFinite(vol) ? Math.max(0, Math.min(1, vol / 100)) : 1;
        v.muted = sporeOn(el, 'data-spore-replay-muted', false);
        var rate = Number(sporeAttr(el, 'data-spore-replay-rate', '1'));
        rate = isFinite(rate) && rate > 0 ? Math.max(0.25, Math.min(2, rate)) : 1;
        var done = function () { sporeReplayStop(el, true); };
        v.onended = done;
        v.onerror = done;
        v.src = String(d.url);
        v.defaultPlaybackRate = rate;
        v.playbackRate = rate;
        el.classList.remove('is-hidden');
        var p = v.play();
        if (p && typeof p.catch === 'function') {
            p.catch(function () {
                v.muted = true;  /* autoplay with sound refused: play muted rather than not at all */
                var again = v.play();
                if (again && typeof again.catch === 'function') { again.catch(done); }
            });
        }
        if (max > 0) { el._sporeReplayTimer = setTimeout(done, max * 1000); }
        if (typeof sporeEmitOutput === 'function') { sporeEmitOutput('replay_started', el.id, { file_name: name }); }
    }

    /* Song requests: the requested song playing and the next requests (song_requests_update). */
    function sporeSongQueuePaint(el, raw) {
        var d = raw || {};
        function set(sel, text) { var n = el.querySelector(sel); if (n) { n.textContent = text; } }
        var upcoming = Array.isArray(d.upcoming) ? d.upcoming : [];
        var playing = !!(d.playing && d.title);
        var tokens = { title: d.title || '', artist: d.artist || '', username: d.username || '' };
        set('.spore-sq-title', sporeTextAttr(el, 'data-spore-sq-title', 'Song requests'));
        if (playing) {
            set('.spore-sq-now', sporeFormatTokens(sporeAttr(el, 'data-spore-sq-now-format', '{title} · {artist}'), tokens));
            set('.spore-sq-by', tokens.username ? sporeFormatTokens(sporeTextAttr(el, 'data-spore-sq-by-format', 'requested by {username}'), tokens) : '');
        } else {
            set('.spore-sq-now', upcoming.length ? '' : sporeFormatTokens(sporeAttr(el, 'data-spore-sq-empty', ''), { command: sporeCommand(d.command, 'sr') }));
            set('.spore-sq-by', '');
        }
        var list = el.querySelector('.spore-sq-list');
        if (list) {
            while (list.firstChild) { list.removeChild(list.firstChild); }
            var rows = Math.max(0, Math.min(5, Number(sporeAttr(el, 'data-spore-sq-rows', '3')) || 0));
            for (var i = 0; i < Math.min(rows, upcoming.length); i++) {
                var u = upcoming[i] || {};
                var row = document.createElement('div');
                row.className = 'spore-sq-row';
                row.textContent = (i + 1) + '. ' + (u.title || '') + (u.artist ? ' · ' + u.artist : '');
                if (u.username) {
                    var by = document.createElement('span');
                    by.className = 'spore-sq-row-by';
                    by.textContent = '  (' + u.username + ')';
                    row.appendChild(by);
                }
                list.appendChild(row);
            }
        }
        el.classList.toggle('is-empty', !playing && !upcoming.length);
    }

    /* Viewer queue: who is waiting and who is playing (viewer_queue_update). */
    function sporeViewerQueuePaint(el, raw) {
        var d = raw || {};
        function set(sel, text) { var n = el.querySelector(sel); if (n) { n.textContent = text; } }
        var entries = Array.isArray(d.entries) ? d.entries : [];
        var playing = Array.isArray(d.playing) ? d.playing : [];
        var notes = sporeOn(el, 'data-spore-vq-notes', true);
        var label = function (p) { return (p.name || '') + (notes && p.note ? ' (' + p.note + ')' : ''); };
        set('.spore-vq-title', sporeTextAttr(el, 'data-spore-vq-title', 'Queue'));
        set('.spore-vq-count', d.open ? String(entries.length) + (d.max ? ' / ' + d.max : '') : '');
        set('.spore-vq-playing', playing.length ? playing.map(label).join(', ') : '');
        var list = el.querySelector('.spore-vq-list');
        if (list) {
            while (list.firstChild) { list.removeChild(list.firstChild); }
            var rows = Math.max(0, Math.min(30, Number(sporeAttr(el, 'data-spore-vq-rows', '8')) || 0));
            entries.slice(0, rows).forEach(function (p, i) {
                var row = document.createElement('div');
                row.className = 'spore-vq-row';
                var b = document.createElement('b');
                b.textContent = (p.position || i + 1) + '.';
                row.appendChild(b);
                row.appendChild(document.createTextNode(' ' + (p.name || '')));
                if (notes && p.note) {
                    var note = document.createElement('span');
                    note.className = 'spore-vq-note';
                    note.textContent = '  ' + p.note;
                    row.appendChild(note);
                }
                list.appendChild(row);
            });
            if (entries.length > rows && rows > 0) {
                var more = document.createElement('div');
                more.className = 'spore-vq-row spore-vq-note';
                more.textContent = '+' + (entries.length - rows) + ' more';
                list.appendChild(more);
            }
        }
        var foot = '';
        if (!d.open) { foot = sporeTextAttr(el, 'data-spore-vq-closed', 'The queue is closed'); }
        else if (!entries.length) { foot = sporeFormatTokens(sporeTextAttr(el, 'data-spore-vq-empty', 'Type {command} to get in line'), { command: d.command || '!join' }); }
        set('.spore-vq-foot', foot);
        el.classList.toggle('is-closed', !d.open);
    }

    function sporeViewerQueueInit(el) {
        sporeViewerQueuePaint(el, {});
        sporeAskState('viewer_queue_request_state', {});
    }

    /* Ad countdown: counts down to the next Twitch ad, then through the break (ad_schedule_update). */
    function sporeAdClock(s) {
        s = Math.max(0, Math.ceil(s));
        var m = Math.floor(s / 60), sec = s % 60;
        return m + ':' + (sec < 10 ? '0' : '') + sec;
    }

    function sporeAdTick(el) {
        var d = el._sporeAd || {};
        var now = (Date.now() + (el._sporeAdOffset || 0)) / 1000;
        var state = d.state || 'idle';
        var left = 0, total = 1;
        if (state === 'warning' && d.next_ad_at) {
            left = d.next_ad_at - now;
            total = Number(d.warn_seconds) || 60;
            if (left <= 0) { state = 'idle'; }
        } else if (state === 'break' && d.break_ends_at) {
            left = d.break_ends_at - now;
            total = Math.max(1, Number(d.break_seconds) || Number(d.ad_seconds) || left);
            if (left <= 0) { state = 'idle'; }
        } else {
            state = 'idle';
        }
        el.setAttribute('data-state', state);
        el.classList.toggle('is-idle', state === 'idle');
        if (state === 'idle') { return; }
        var fmt = sporeAttr(el, state === 'break' ? 'data-spore-ad-break' : 'data-spore-ad-warn',
            state === 'break' ? 'Ads playing · back in {time}' : 'Ad break in {time}');
        var t = el.querySelector('.spore-ad-text');
        if (t) { t.textContent = sporeFormatTokens(fmt, { time: sporeAdClock(left), seconds: Math.max(0, Math.ceil(left)) }); }
        var bar = el.querySelector('.spore-ad-bar i');
        if (bar) { bar.style.width = Math.max(0, Math.min(100, left / total * 100)) + '%'; }
    }

    function sporeAdPaint(el, raw) {
        var d = raw || {};
        el._sporeAd = d;
        el._sporeAdOffset = d.server_now ? d.server_now * 1000 - Date.now() : 0;
        if (!el._sporeAdTimer) { el._sporeAdTimer = setInterval(function () { sporeAdTick(el); }, 250); }
        sporeAdTick(el);
    }

    function sporeAdInit(el) {
        el.classList.add('is-idle');
        sporeAskState('ad_manager_request', {});
    }

    function sporeSongQueueInit(el) {
        sporeSongQueuePaint(el, {});
        sporeAskState('song_requests_request_state', {});
    }

    /* Q&A card: the question on screen from Mycelian's Q&A queue (qa_update). */
    function sporeQaPaint(el, raw) {
        var d = raw || {};
        var showing = !!(d.showing && d.question);
        function set(sel, text) { var n = el.querySelector(sel); if (n) { n.textContent = text; } }
        var tokens = { username: d.username || '', queued: d.queued || 0, pending: d.pending || 0, question: d.question || '' };
        if (showing) {
            set('.spore-qa-name', sporeFormatTokens(sporeTextAttr(el, 'data-spore-qa-name-format', '{username} asks'), tokens));
            set('.spore-qa-text', String(d.question));
            el.classList.remove('is-empty');
        } else {
            set('.spore-qa-name', '');
            set('.spore-qa-text', sporeFormatTokens(sporeAttr(el, 'data-spore-qa-empty', ''), { command: sporeCommand(d.command, 'ask') }));
            el.classList.add('is-empty');
        }
        set('.spore-qa-count', sporeOn(el, 'data-spore-qa-show-count', true) && tokens.queued
            ? sporeFormatTokens(sporeAttr(el, 'data-spore-qa-count-format', '{queued} more waiting'), tokens) : '');
        var id = showing ? String(d.id || d.question) : '';
        if (id && id !== el._sporeQaId) {
            el.classList.remove('is-new');
            void el.offsetWidth;
            el.classList.add('is-new');
            if (typeof sporeEmitOutput === 'function') {
                sporeEmitOutput('qa_question_shown', el.id, { username: tokens.username, question: tokens.question });
            }
        }
        el._sporeQaId = id;
    }

    function sporeQaInit(el) {
        sporeQaPaint(el, { showing: false });
        sporeAskState('qa_request_state', {});
    }

    /* Mini-games (Trivia, Marble race, Bits race): blocks follow Mycelian's game state
       (minigame_update) and show only while their game runs. */
    function sporeMgInit(el) {
        el.classList.add('is-hidden');
        sporeAskState('minigame_request_state', {});
    }

    function sporeMgSet(el, sel, text) { var n = el.querySelector(sel); if (n) { n.textContent = text == null ? '' : String(text); } }

    function sporeMgRemaining(el) {
        var d = el._sporeMg || {};
        return Math.max(0, (Number(d.ends_at) || 0) * 1000 - (Date.now() + (el._sporeMgOffset || 0)));
    }

    function sporeMgTimer(el) {
        var bar = el.querySelector('.spore-mg-timer i');
        var d = el._sporeMg || {};
        if (bar) {
            var total = Math.max(1, (Number(d.ends_at) - Number(d._phase_started || d.server_now || 0)) * 1000);
            bar.style.width = Math.max(0, Math.min(100, sporeMgRemaining(el) / total * 100)) + '%';
        }
        sporeMgSet(el, '.spore-mg-left', d.phase && d.phase !== 'results' ? Math.ceil(sporeMgRemaining(el) / 1000) + 's' : '');
    }

    function sporeMgCommon(el, d, kind) {
        d = d || {};
        var mine = d.kind === kind && d.phase && d.phase !== 'idle';
        if (!mine) {
            el.classList.add('is-hidden');
            el._sporeMg = null;
            if (el._sporeMgTick) { clearInterval(el._sporeMgTick); el._sporeMgTick = null; }
            return false;
        }
        var prev = el._sporeMg || {};
        d._phase_started = Number(d.phase_started_at) || ((prev.phase === d.phase && prev.ends_at === d.ends_at && prev._phase_started) ? prev._phase_started : d.server_now);
        el._sporeMg = d;
        el._sporeMgOffset = d.server_now ? d.server_now * 1000 - Date.now() : 0;
        el.classList.remove('is-hidden');
        el.setAttribute('data-phase', d.phase);
        sporeMgSet(el, '.spore-mg-title', sporeAttr(el, 'data-spore-mg-title', '') || d.title || '');
        if (!el._sporeMgTick) { el._sporeMgTick = setInterval(function () { sporeMgTimer(el); }, 250); }
        sporeMgTimer(el);
        if (d.phase === 'results' && el._sporeMgDone !== d.ends_at) {
            el._sporeMgDone = d.ends_at;
            if (typeof sporeEmitOutput === 'function') {
                sporeEmitOutput('minigame_finished', el.id, { game: kind, winners: (d.winners || []).join(', '), message: d.message || '' });
            }
        }
        return true;
    }

    /* Long questions and many teams get smaller text instead of running out of the card. */
    function sporeMgFit(el) {
        var foot = el.querySelector('.spore-mg-foot');
        if (!foot || !el.style || !el.style.setProperty) { return; }
        var size = 1;
        el.style.setProperty('--spore-mg-fit', '1');
        var bottom = (Number(el.clientHeight) || 0) - (parseFloat(window.getComputedStyle(el).paddingBottom) || 0);
        if (!(bottom > 0)) { return; }
        while (size > 0.4 && foot.offsetTop + foot.offsetHeight > bottom + 1) {
            size = Math.round((size - 0.05) * 100) / 100;
            el.style.setProperty('--spore-mg-fit', String(size));
        }
    }

    function sporeTriviaPaint(el, d) {
        if (!sporeMgCommon(el, d, 'trivia')) { return; }
        var t = d.trivia || {};
        var results = d.phase === 'results';
        sporeMgSet(el, '.spore-mg-sub', results ? 'Final scores' : 'Question ' + (t.index || 1) + ' of ' + (t.total || 1));
        sporeMgSet(el, '.spore-trivia-q', results ? (d.message || '') : (t.question || ''));
        var box = el.querySelector('.spore-trivia-choices');
        if (box) {
            while (box.firstChild) { box.removeChild(box.firstChild); }
            if (!results) {
                (t.choices || []).forEach(function (c, i) {
                    var row = document.createElement('div');
                    row.className = 'spore-trivia-choice' + (t.answer >= 0 ? (i === t.answer ? ' is-right' : ' is-wrong') : '');
                    var b = document.createElement('b');
                    b.textContent = 'ABCD'.charAt(i);
                    var span = document.createElement('span');
                    span.textContent = String(c);
                    row.appendChild(b);
                    row.appendChild(span);
                    box.appendChild(row);
                });
            } else if (sporeOn(el, 'data-spore-mg-board', true)) {
                (t.leaderboard || []).forEach(function (p, i) {
                    var row = document.createElement('div');
                    row.className = 'spore-trivia-choice' + (i === 0 ? ' is-right' : '');
                    var b = document.createElement('b');
                    b.textContent = String(i + 1);
                    var span = document.createElement('span');
                    span.textContent = p.name + ' · ' + p.score;
                    row.appendChild(b);
                    row.appendChild(span);
                    box.appendChild(row);
                });
            }
        }
        var foot = '';
        if (d.phase === 'question') { foot = (t.answered || 0) + ' answered'; }
        else if (d.phase === 'reveal') { foot = (t.correct && t.correct.length) ? 'First right: ' + t.correct.join(', ') : 'Nobody got it!'; }
        sporeMgSet(el, '.spore-mg-foot', foot);
        sporeMgFit(el);
    }

    function sporeMulberry(seed) {
        var a = (Number(seed) || 1) >>> 0;
        return function () {
            a = (a + 0x6D2B79F5) >>> 0;
            var t = a;
            t = Math.imul(t ^ (t >>> 15), t | 1);
            t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
            return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
        };
    }

    /* A winding track across the block, the same for every overlay showing this race. */
    function sporeMarbleTrack(seed, w, h) {
        var rnd = sporeMulberry(seed);
        var ctrl = [];
        var n = 7;
        for (var i = 0; i < n; i++) {
            ctrl.push({ x: w * (0.06 + 0.88 * i / (n - 1)), y: h * (0.22 + 0.56 * rnd()) });
        }
        var pts = [];
        for (var s = 0; s < n - 1; s++) {
            var p0 = ctrl[Math.max(0, s - 1)], p1 = ctrl[s], p2 = ctrl[s + 1], p3 = ctrl[Math.min(n - 1, s + 2)];
            for (var k = 0; k < 24; k++) {
                var u = k / 24, u2 = u * u, u3 = u2 * u;
                pts.push({
                    x: 0.5 * ((2 * p1.x) + (-p0.x + p2.x) * u + (2 * p0.x - 5 * p1.x + 4 * p2.x - p3.x) * u2 + (-p0.x + 3 * p1.x - 3 * p2.x + p3.x) * u3),
                    y: 0.5 * ((2 * p1.y) + (-p0.y + p2.y) * u + (2 * p0.y - 5 * p1.y + 4 * p2.y - p3.y) * u2 + (-p0.y + 3 * p1.y - 3 * p2.y + p3.y) * u3)
                });
            }
        }
        pts.push(ctrl[n - 1]);
        var len = [0];
        for (var j = 1; j < pts.length; j++) {
            len.push(len[j - 1] + Math.sqrt(Math.pow(pts[j].x - pts[j - 1].x, 2) + Math.pow(pts[j].y - pts[j - 1].y, 2)));
        }
        return { pts: pts, len: len, total: len[len.length - 1] || 1 };
    }

    function sporeMarbleAt(track, p) {
        var target = Math.max(0, Math.min(1, p)) * track.total;
        var i = 1;
        while (i < track.len.length - 1 && track.len[i] < target) { i++; }
        var a = track.pts[i - 1], b = track.pts[i];
        var seg = (track.len[i] - track.len[i - 1]) || 1;
        var f = (target - track.len[i - 1]) / seg;
        return { x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f, dx: (b.x - a.x) / seg, dy: (b.y - a.y) / seg };
    }

    /* How far along (0-1) a marble is t seconds into the race, from its checkpoint times. */
    function sporeMarbleProgress(times, t) {
        var k = times.length;
        if (!k) { return 0; }
        if (t >= times[k - 1]) { return 1; }
        for (var i = 0; i < k; i++) {
            if (t < times[i]) {
                var prev = i ? times[i - 1] : 0;
                return (i + (t - prev) / Math.max(0.001, times[i] - prev)) / k;
            }
        }
        return 1;
    }

    function sporeMarbleDraw(el) {
        var d = el._sporeMg;
        var canvas = el.querySelector('canvas.spore-marble-canvas');
        if (!d || !canvas || !canvas.getContext) { return; }
        var ctx = canvas.getContext('2d');
        if (!ctx) { return; }
        var w = canvas.clientWidth || canvas.offsetWidth || 600, h = canvas.clientHeight || canvas.offsetHeight || 300;
        var dpr = window.devicePixelRatio || 1;
        if (canvas.width !== Math.round(w * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, w, h);
        var m = d.marble || {};
        if (!el._sporeTrack || el._sporeTrackKey !== m.track_seed + ':' + w + 'x' + h) {
            el._sporeTrack = sporeMarbleTrack(m.track_seed, w, h);
            el._sporeTrackKey = m.track_seed + ':' + w + 'x' + h;
        }
        var track = el._sporeTrack;
        var lane = Math.max(14, h * 0.16);
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';
        ctx.strokeStyle = sporeAttr(el, 'data-spore-marble-track', 'rgba(255,255,255,0.14)');
        ctx.lineWidth = lane;
        ctx.beginPath();
        track.pts.forEach(function (p, i) { if (i) { ctx.lineTo(p.x, p.y); } else { ctx.moveTo(p.x, p.y); } });
        ctx.stroke();
        var end = track.pts[track.pts.length - 1];
        ctx.fillStyle = 'rgba(255,255,255,0.85)';
        ctx.fillRect(end.x - 2, end.y - lane / 2, 4, lane);
        var racers = (m.race && m.race.length) ? m.race : (m.players || []).map(function (p) { return { name: p.name, color: p.color, times: [] }; });
        var t = m.race_started_at ? (Date.now() + (el._sporeMgOffset || 0)) / 1000 - m.race_started_at : 0;
        var r = Math.max(5, Math.min(lane * 0.32, 14));
        var showNames = sporeOn(el, 'data-spore-marble-names', true);
        ctx.font = '600 ' + Math.max(10, Math.round(r * 1.1)) + 'px sans-serif';
        racers.forEach(function (racer, i) {
            var p = racer.times && racer.times.length ? sporeMarbleProgress(racer.times, t) : 0;
            var at = sporeMarbleAt(track, p * 0.995);
            var off = ((i % 5) - 2) * (lane * 0.18);
            var x = at.x - at.dy * off, y = at.y + at.dx * off;
            ctx.beginPath();
            ctx.fillStyle = racer.color || '#fff';
            ctx.arc(x, y, r, 0, Math.PI * 2);
            ctx.fill();
            ctx.lineWidth = 2;
            ctx.strokeStyle = 'rgba(0,0,0,0.45)';
            ctx.stroke();
            if (showNames && (racers.length <= 12 || (racer.place && racer.place <= 3))) {
                ctx.fillStyle = '#fff';
                ctx.fillText(racer.name, x + r + 3, y - r);
            }
        });
    }

    function sporeMarbleLoop(el) {
        if (el._sporeMarbleLoop) { return; }
        el._sporeMarbleLoop = true;
        var raf = window.requestAnimationFrame || function (fn) { return setTimeout(fn, 33); };
        (function frame() {
            var d = el._sporeMg;
            if (!d || d.kind !== 'marble_race' || d.phase !== 'racing') {
                el._sporeMarbleLoop = false;
                sporeMarbleDraw(el);
                return;
            }
            sporeMarbleDraw(el);
            raf(frame);
        })();
    }

    function sporeMarblePaint(el, d) {
        if (!sporeMgCommon(el, d, 'marble_race')) { return; }
        var m = d.marble || {};
        var count = (m.players || []).length;
        if (d.phase === 'joining') {
            sporeMgSet(el, '.spore-mg-sub', count + (count === 1 ? ' marble' : ' marbles'));
            sporeMgSet(el, '.spore-mg-foot', sporeFormatTokens(sporeAttr(el, 'data-spore-marble-join', 'Type !join to enter'), { command: sporeCommand(m.command, 'join') }));
        } else if (d.phase === 'racing') {
            sporeMgSet(el, '.spore-mg-sub', 'Racing!');
            sporeMgSet(el, '.spore-mg-foot', '');
        } else if (d.phase === 'results') {
            sporeMgSet(el, '.spore-mg-sub', 'Finished');
            sporeMgSet(el, '.spore-mg-foot', (m.race || []).slice(0, 3).map(function (r) { return r.place + '. ' + r.name; }).join('   '));
        }
        if (d.phase === 'racing') { sporeMarbleLoop(el); } else { sporeMarbleDraw(el); }
    }

    /* Where the knot sits, from -1 (first team wins) to 1 (second team wins). The square root makes small
       leads visible: a big lead to win at would hardly move it otherwise. */
    function sporeTugShift(a, b, lead) {
        var gap = (Number(b) || 0) - (Number(a) || 0);
        var span = Number(lead) > 0 ? Number(lead) : Math.max(1, (Number(a) || 0) + (Number(b) || 0));
        return (gap < 0 ? -1 : 1) * Math.sqrt(Math.min(1, Math.abs(gap) / span));
    }

    /* Tug of war keeps its elements between updates, so the rope slides instead of jumping. */
    function sporeTugPaint(el, d, b, bars) {
        var over = d.phase === 'results';
        sporeMgSet(el, '.spore-mg-sub', over ? 'Finished' : 'Type ' + (b.command || '!pull') + ' to pull');
        var box = el.querySelector('.spore-bars');
        if (!box) { return; }
        var tug = box.querySelector('.spore-tug');
        if (!tug) {
            while (box.firstChild) { box.removeChild(box.firstChild); }
            tug = document.createElement('div');
            tug.className = 'spore-tug';
            tug.innerHTML = '<div class="spore-tug-side"><b></b><span></span></div><div class="spore-tug-side"><b></b><span></span></div>' +
                '<div class="spore-tug-rope"><i class="spore-tug-half"></i><i class="spore-tug-half"></i><u></u><em></em></div>';
            box.appendChild(tug);
        }
        var sides = tug.querySelectorAll('.spore-tug-side');
        var halves = tug.querySelectorAll('.spore-tug-half');
        var fmt = sporeAttr(el, 'data-spore-bar-format', '{value}');
        var at = 50 + sporeTugShift(bars[0].value, bars[1].value, b.win_lead) * 44;
        bars.forEach(function (bar, i) {
            sides[i].className = 'spore-tug-side' + (over && (d.winners || []).indexOf(bar.name) >= 0 ? ' is-winner' : '');
            sides[i].children[0].textContent = bar.name;
            sides[i].children[1].textContent = sporeFormatTokens(fmt, { value: Math.round(Number(bar.value) || 0), members: bar.members || 0 });
            halves[i].style.background = bar.color || '';
        });
        halves[0].style.width = at + '%';
        halves[1].style.width = (100 - at) + '%';
        tug.querySelector('em').style.left = at + '%';
        tug.classList.toggle('is-over', over);
        sporeMgSet(el, '.spore-mg-foot', over ? (d.message || '') : '');
    }

    function sporeBarRacePaint(el, d) {
        if (!sporeMgCommon(el, d, 'bar_race')) { return; }
        var b = d.bar || {};
        var bars = (b.bars || []).slice();
        if (b.mode === 'tug' && bars.length === 2) { sporeTugPaint(el, d, b, bars); return; }
        if (b.mode === 'viewers') { bars.sort(function (x, y) { return y.value - x.value; }); }
        sporeMgSet(el, '.spore-mg-sub', d.phase === 'results' ? 'Finished' : (b.mode === 'teams' ? 'Pick a team with ' + (b.command || '!team') : 'Cheer to climb'));
        var box = el.querySelector('.spore-bars');
        if (box) {
            while (box.firstChild) { box.removeChild(box.firstChild); }
            var max = Math.max(1, Number(b.max) || 0);
            var fmt = sporeAttr(el, 'data-spore-bar-format', '{value}');
            bars.forEach(function (bar) {
                var row = document.createElement('div');
                row.className = 'spore-bar-row' + (d.phase === 'results' && (d.winners || []).indexOf(bar.name) >= 0 ? ' is-winner' : '');
                var name = document.createElement('span');
                name.className = 'spore-bar-name';
                name.textContent = bar.name;
                var track = document.createElement('span');
                track.className = 'spore-bar-track';
                var fill = document.createElement('i');
                fill.style.width = Math.max(0, Math.min(100, (Number(bar.value) || 0) / max * 100)) + '%';
                fill.style.background = bar.color || '';
                track.appendChild(fill);
                var val = document.createElement('span');
                val.className = 'spore-bar-value';
                val.textContent = sporeFormatTokens(fmt, { value: Math.round(Number(bar.value) || 0), members: bar.members || 0 });
                row.appendChild(name);
                row.appendChild(track);
                row.appendChild(val);
                box.appendChild(row);
            });
        }
        sporeMgSet(el, '.spore-mg-foot', d.phase === 'results' ? (d.message || '') : '');
        sporeMgFit(el);
    }

    /* Plinko: Mycelian decides each ball's left/right bounces (drop.path), so every overlay shows
       the same fall. Geometry: row k has k + 1 pegs; after the last row the ball sits in slot
       sum(path) of rows + 1 slots. */
    function sporePlinkoGeom(rows, w, h) {
        var slotH = Math.max(22, h * 0.12);
        var top = Math.max(18, h * 0.08);
        var rowH = (h - top - slotH - 8) / (rows + 0.5);
        var sp = Math.min(w * 0.94 / (rows + 1), rowH * 1.25);
        return { rows: rows, w: w, h: h, cx: w / 2, top: top, rowH: rowH, sp: sp, slotH: slotH, slotY: h - slotH - 2 };
    }

    function sporePlinkoPeg(g, k, idx) {
        return { x: g.cx + (idx - k / 2) * g.sp, y: g.top + (k + 0.5) * g.rowH };
    }

    function sporePlinkoSlotX(g, slot) { return g.cx + (slot - g.rows / 2) * g.sp; }

    /* Where a ball is, elapsed seconds into a fall that takes total seconds (null once landed). */
    function sporePlinkoBall(g, path, elapsed, total) {
        var segs = g.rows + 1;
        var f = Math.max(0, elapsed) / Math.max(0.1, total) * segs;
        if (f >= segs) { return null; }
        var k = Math.floor(f), u = f - k;
        var idx = 0;
        for (var i = 0; i < k - 1 && i < path.length; i++) { idx += path[i] ? 1 : 0; }
        var a = k === 0 ? { x: g.cx, y: g.top - g.rowH * 0.6 } : sporePlinkoPeg(g, k - 1, idx);
        var nextIdx = k === 0 ? 0 : idx + (path[k - 1] ? 1 : 0);
        var b = k < g.rows ? sporePlinkoPeg(g, k, nextIdx) : { x: sporePlinkoSlotX(g, nextIdx), y: g.slotY + g.slotH * 0.45 };
        var hop = k === 0 ? 0 : g.sp * 0.32 * Math.sin(Math.PI * u);
        return { x: a.x + (b.x - a.x) * u, y: a.y + (b.y - a.y) * u * u - hop };
    }

    function sporePlinkoDraw(el) {
        var d = el._sporeMg;
        var canvas = el.querySelector('canvas.spore-plinko-canvas');
        if (!d || !canvas || !canvas.getContext) { return false; }
        var ctx = canvas.getContext('2d');
        if (!ctx) { return false; }
        var w = canvas.clientWidth || canvas.offsetWidth || 500, h = canvas.clientHeight || canvas.offsetHeight || 500;
        var dpr = window.devicePixelRatio || 1;
        if (canvas.width !== Math.round(w * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, w, h);
        var p = d.plinko || {};
        var rows = Math.max(1, Number(p.rows) || 10);
        var slots = p.slots || [];
        var g = sporePlinkoGeom(rows, w, h);
        var nowS = (Date.now() + (el._sporeMgOffset || 0)) / 1000;
        var total = Math.max(0.5, Number(p.ball_seconds) || 3.5);
        var pegR = Math.max(2, Math.min(6, g.sp * 0.09));
        ctx.fillStyle = sporeAttr(el, 'data-spore-plinko-pegs', 'rgba(255,255,255,0.55)');
        for (var k = 0; k < rows; k++) {
            for (var j = 0; j <= k; j++) {
                var peg = sporePlinkoPeg(g, k, j);
                ctx.beginPath();
                ctx.arc(peg.x, peg.y, pegR, 0, Math.PI * 2);
                ctx.fill();
            }
        }
        var accent = getComputedStyle(el).getPropertyValue('--spore-accent') || '#a855f7';
        var hits = {};
        var active = false;
        var balls = [];
        (p.drops || []).forEach(function (drop) {
            var elapsed = nowS - Number(drop.at || 0);
            var pos = sporePlinkoBall(g, drop.path || [], elapsed, total);
            if (pos) {
                active = true;
                balls.push({ drop: drop, pos: pos });
            } else if (elapsed - total < 1.5) {
                active = true;
                hits[drop.slot] = drop;
            }
        });
        var top = Math.max.apply(null, slots.concat([0]));
        var slotW = g.sp * 0.92;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.font = '700 ' + Math.max(9, Math.min(18, Math.round(slotW * 0.32))) + 'px sans-serif';
        slots.forEach(function (value, i) {
            var x = sporePlinkoSlotX(g, i) - slotW / 2;
            var hit = hits[i];
            ctx.globalAlpha = hit ? 1 : (top && value >= top ? 0.95 : 0.7);
            ctx.fillStyle = hit ? (hit.color || accent) : (top && value >= top ? accent : 'rgba(255,255,255,0.14)');
            ctx.fillRect(x, g.slotY, slotW, g.slotH);
            ctx.globalAlpha = 1;
            ctx.fillStyle = '#fff';
            ctx.fillText(String(value), x + slotW / 2, g.slotY + g.slotH / 2);
        });
        var r = Math.max(4, Math.min(11, g.sp * 0.2));
        var names = sporeOn(el, 'data-spore-plinko-names', true) && balls.length <= 8;
        ctx.textAlign = 'left';
        ctx.font = '600 ' + Math.max(10, Math.round(r * 1.2)) + 'px sans-serif';
        balls.forEach(function (b) {
            ctx.beginPath();
            ctx.fillStyle = b.drop.color || '#fff';
            ctx.arc(b.pos.x, b.pos.y, r, 0, Math.PI * 2);
            ctx.fill();
            ctx.lineWidth = 2;
            ctx.strokeStyle = 'rgba(0,0,0,0.45)';
            ctx.stroke();
            if (names) {
                ctx.fillStyle = '#fff';
                ctx.fillText(String(b.drop.name || ''), b.pos.x + r + 3, b.pos.y);
            }
        });
        return active;
    }

    function sporePlinkoLoop(el) {
        if (el._sporePlinkoLoop) { return; }
        el._sporePlinkoLoop = true;
        var raf = window.requestAnimationFrame || function (fn) { return setTimeout(fn, 33); };
        (function frame() {
            var d = el._sporeMg;
            var busy = d && d.kind === 'plinko' && sporePlinkoDraw(el);
            if (!busy) {
                el._sporePlinkoLoop = false;
                return;
            }
            raf(frame);
        })();
    }

    function sporePlinkoPaint(el, d) {
        if (!sporeMgCommon(el, d, 'plinko')) { return; }
        var p = d.plinko || {};
        var n = Number(p.drops_total) || 0;
        var board = (sporeOn(el, 'data-spore-mg-board', true) ? (p.leaderboard || []) : []).slice(0, 3)
            .map(function (row, i) { return (i + 1) + '. ' + row.name + ' ' + row.score; }).join('   ');
        if (d.phase === 'results') {
            sporeMgSet(el, '.spore-mg-sub', 'Finished');
            sporeMgSet(el, '.spore-mg-foot', d.message || board);
        } else if (d.phase === 'landing') {
            sporeMgSet(el, '.spore-mg-sub', 'Last balls landing');
            sporeMgSet(el, '.spore-mg-foot', board);
        } else {
            sporeMgSet(el, '.spore-mg-sub', n + (n === 1 ? ' ball' : ' balls'));
            sporeMgSet(el, '.spore-mg-foot', board || ('Type ' + (p.command || '!drop') + ' to play'));
        }
        sporePlinkoDraw(el);
        sporePlinkoLoop(el);
    }

    /* Live chart: numbers from the block's feeds plotted over a rolling time window. */
    function sporeChartNum(el, attr) {
        var raw = el.getAttribute(attr);
        if (raw == null || String(raw).trim() === '') { return null; }
        var n = Number(raw);
        return isFinite(n) ? n : null;
    }

    function sporeChartRound(v) { return Math.abs(v - Math.round(v)) < 1e-9 ? Math.round(v) : Math.round(v * 10) / 10; }

    function sporeChartTrim(el, now) {
        var pts = el._sporeChart || [];
        var win = Math.max(5, Number(el.getAttribute('data-spore-chart-window')) || 300) * 1000;
        while (pts.length > 1 && pts[1].t < now - win) { pts.shift(); }
        if (pts.length > 1000) { pts.splice(0, pts.length - 1000); }
        return win;
    }

    function sporeChartPaths(el, now) {
        var pts = el._sporeChart || [];
        var win = sporeChartTrim(el, now);
        if (!pts.length) { return { line: '', area: '' }; }
        var vals = pts.map(function (p) { return p.v; });
        var lo = sporeChartNum(el, 'data-spore-chart-ymin'), hi = sporeChartNum(el, 'data-spore-chart-ymax');
        var mn = Math.min.apply(null, vals), mx = Math.max.apply(null, vals);
        if (lo == null) { lo = mn - (mx - mn) * 0.1; }
        if (hi == null) { hi = mx + (mx - mn) * 0.1; }
        if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
        var y = function (v) { return 40 - Math.max(0, Math.min(1, (v - lo) / (hi - lo))) * 38 - 1; };
        var r2 = function (n) { return Math.round(n * 100) / 100; };
        if (el.getAttribute('data-spore-chart-style') === 'bars') {
            var last = pts.slice(-40), bw = 100 / Math.max(10, last.length);
            var bars = last.map(function (p, i) {
                var x0 = r2(i * bw + bw * 0.12), x1 = r2((i + 1) * bw - bw * 0.12);
                return 'M' + x0 + ' 40V' + r2(y(p.v)) + 'H' + x1 + 'V40Z';
            }).join('');
            return { line: '', area: bars };
        }
        var x = function (t) { return Math.max(0, Math.min(100, (t - (now - win)) / win * 100)); };
        var segs = pts.map(function (p) { return r2(x(p.t)) + ' ' + r2(y(p.v)); });
        segs.push('100 ' + r2(y(pts[pts.length - 1].v)));  // hold the latest value up to now
        var line = 'M' + segs.join('L');
        return { line: line, area: line + 'L100 40L' + r2(x(pts[0].t)) + ' 40Z' };
    }

    function sporeChartDraw(el) {
        var now = Date.now();
        var paths = sporeChartPaths(el, now);
        var line = el.querySelector('.spore-chart-line'), area = el.querySelector('.spore-chart-area');
        if (line) { line.setAttribute('d', paths.line); }
        if (area) { area.setAttribute('d', paths.area); }
        var pts = el._sporeChart || [];
        if (!pts.length) { return; }
        var vals = pts.map(function (p) { return p.v; });
        var sum = vals.reduce(function (a, b) { return a + b; }, 0);
        var tok = {
            value: sporeChartRound(vals[vals.length - 1]), min: sporeChartRound(Math.min.apply(null, vals)),
            max: sporeChartRound(Math.max.apply(null, vals)), avg: sporeChartRound(sum / vals.length)
        };
        var setText = function (sel, text) { var n = el.querySelector(sel); if (n) { n.textContent = text; } };
        setText('.spore-chart-value', sporeFormatTokens(sporeTextAttr(el, 'data-spore-chart-format', '{value}'), tok));
        setText('.spore-chart-min', 'min ' + tok.min);
        setText('.spore-chart-max', 'max ' + tok.max);
    }

    function sporeChartAdd(el, value) {
        var v = Number(value);
        if (value === '' || value == null || !isFinite(v)) { return; }
        (el._sporeChart || (el._sporeChart = [])).push({ t: Date.now(), v: v });
        sporeChartDraw(el);
        if (!el._sporeChartTick) { el._sporeChartTick = setInterval(function () { sporeChartDraw(el); }, 1000); }
    }

    function sporeChartClear(el) {
        el._sporeChart = [];
        sporeChartDraw(el);
        ['.spore-chart-value', '.spore-chart-min', '.spore-chart-max'].forEach(function (sel) {
            var n = el.querySelector(sel);
            if (n) { n.textContent = ''; }
        });
    }

    /* Reactive cam frame: pulses, glows and heartbeats driven by the block's feeds. */
    function sporeFrameRing(el) { return el.querySelector('.spore-frame-ring') || el; }

    function sporeFramePulse(el, color, ms) {
        var ring = sporeFrameRing(el);
        var dur = Number(ms) > 0 ? Number(ms) : (parseFloat(ring.style.getPropertyValue('--frame-pulse-ms')) || 1200);
        ring.style.setProperty('--frame-flash', color || ring.style.getPropertyValue('--frame-react') || '#facc15');
        ring.style.setProperty('--frame-pulse-ms', dur + 'ms');
        el.classList.remove('is-pulse');
        void el.offsetWidth;
        el.classList.add('is-pulse');
        if (el._sporeFramePulse) { clearTimeout(el._sporeFramePulse); }
        el._sporeFramePulse = setTimeout(function () { el.classList.remove('is-pulse'); el._sporeFramePulse = null; }, dur);
    }

    function sporeFrameHeartbeat(el, bpm) {
        var n = Number(bpm);
        if (!isFinite(n) || n < 20) { el.classList.remove('is-beat'); return; }
        sporeFrameRing(el).style.setProperty('--frame-beat-ms', Math.round(60000 / Math.min(n, 240)) + 'ms');
        el.classList.add('is-beat');
    }

    function sporeFrameColor(el, color) {
        var c = String(color == null ? '' : color).trim();
        if (!c) { return; }
        sporeFrameRing(el).style.setProperty('--frame-color', c);
        var label = el.querySelector('.spore-frame-label');
        if (label) { label.style.setProperty('--frame-color', c); }
    }

    window.sporeChartAdd = function (id, value) { var el = document.getElementById(id); if (el) { sporeChartAdd(el, value); } };
    window.sporeFramePulse = function (id, color, ms) { var el = document.getElementById(id); if (el) { sporeFramePulse(el, color, ms); } };

    window.sporePlinkoBall = sporePlinkoBall;
    window.sporePlinkoGeom = sporePlinkoGeom;

    window.sporeMarbleProgress = sporeMarbleProgress;
    window.sporeMarbleTrack = sporeMarbleTrack;

    window.sporeShoutout = function (id, username) {
        var el = document.getElementById(id);
        if (el) { sporeShoutoutShow(el, { username: username }, { show_for: 'any' }); }
    };

    window.sporeSubathonAdd = function (id, seconds) {
        var el = document.getElementById(id);
        if (el) { sporeSubathonAdd(el, seconds); }
    };
    window.sporeSubathon = function (id, op) {
        var el = document.getElementById(id);
        if (!el) { return; }
        if (op === 'start') { sporeSubathonStart(el); }
        else if (op === 'pause') { sporeSubathonPause(el); }
        else if (op === 'reset') { sporeSubathonReset(el); }
    };

    function sporeFeedDrives(elementId, targetId) {
        return (window.__sporeFeeds || []).some(function (feed) {
            return feed && feed.enabled && feed.elementId === elementId &&
                (SFC.upgradeFeed(feed).actions || []).some(function (a) { return a && a.target === targetId; });
        });
    }

    /* Would one of this block's rules for ``eventName`` run ``target`` on this payload? For state that
       is drawn again after a reload without running the rules (sounds and counters stay out of it). */
    function sporeFeedWouldRun(elementId, target, eventName, payload) {
        return (window.__sporeFeeds || []).some(function (feed) {
            if (!feed || !feed.enabled || feed.elementId !== elementId) { return false; }
            var src = feed.source || {};
            if ((src.kind || 'event') !== 'event' || (src.events || []).indexOf(eventName) < 0) { return false; }
            if (!sporeFeedFilterPasses(feed.filters || {}, payload, null, eventName)) { return false; }
            return (SFC.upgradeFeed(feed).actions || []).some(function (action) {
                if (!action || action.target !== target) { return false; }
                if (!action.when) { return true; }
                var item = sporeFeedItem(feed, payload);
                return SFC.runBool(action.when, Object.assign({}, payload, {
                    alert_type: item.alert_type, tier: item.tier, value: item.value, text: item.text, username: item.username
                }));
            });
        });
    }

    /* More entrance/exit animations and "Then play" emphasis chains. Templates keep their own copy
       of the show/hide runtime (SPORE_ANIM_CLASS_MAP, sporeAnimateIn/Out), so this file, which is
       refreshed on every save, adds the new types to it. */
    var SPORE_MORE_ANIMS = {
        bounce: { in: 'spore-anim-bounce-in', out: 'spore-anim-bounce-out' },
        typewriter: { in: 'spore-anim-type-in', out: 'spore-anim-type-out' },
        flip: { in: 'spore-anim-flip-in', out: 'spore-anim-flip-out' },
        zoom: { in: 'spore-anim-zoom-in', out: 'spore-anim-zoom-out' },
        spring: { in: 'spore-anim-spring-in', out: 'spore-anim-spring-out' },
        blur: { in: 'spore-anim-blur-in', out: 'spore-anim-blur-out' }
    };
    var SPORE_EMPHASIS = ['bounce', 'pulse', 'shake', 'wobble', 'tada', 'flip', 'spring', 'glow'];

    function sporeAnimChainSteps(el) {
        var raw = String((el && el.getAttribute('data-spore-anim-chain')) || '');
        var out = [];
        raw.split(',').forEach(function (part) {
            var bits = part.split(':');
            var name = String(bits[0] || '').trim();
            if (SPORE_EMPHASIS.indexOf(name) < 0) { return; }
            var ms = parseInt(bits[1], 10);
            out.push({ cls: 'spore-emph-' + name, name: name, ms: Math.max(50, isNaN(ms) ? 600 : ms), side: bits[2] || '', distance: bits[3] || '' });
        });
        return out;
    }

    function sporeStopAnimChain(el) {
        if (!el) { return; }
        if (el._sporeChainTimer) { clearTimeout(el._sporeChainTimer); el._sporeChainTimer = null; }
        el._sporeChainRun = (el._sporeChainRun || 0) + 1;
        SPORE_EMPHASIS.forEach(function (name) { el.classList.remove('spore-emph-' + name); });
        if (el._sporeChainStyled) { el.style.animationDuration = ''; el._sporeChainStyled = false; }
    }

    function sporeRunAnimChain(el) {
        var steps = sporeAnimChainSteps(el);
        if (!steps.length) { return; }
        sporeStopAnimChain(el);
        var run = el._sporeChainRun;
        var loop = sporeOn(el, 'data-spore-anim-chain-loop', false);
        var gap = Math.max(0, parseInt(sporeAttr(el, 'data-spore-anim-chain-gap-ms', 2000), 10) || 0);
        var i = 0;
        function alive() { return el._sporeChainRun === run && el.getAttribute('data-spore-hidden') !== 'true'; }
        function next() {
            if (!alive()) { return; }
            if (i >= steps.length) {
                if (!loop) { return; }
                i = 0;
                el._sporeChainTimer = setTimeout(next, gap);
                return;
            }
            var step = steps[i++];
            el.classList.remove(step.cls);
            if (SBS) { SBS.slide(el, 'effect', step.name, step.side, step.distance); }
            void el.offsetWidth;
            el.style.animationDuration = (step.ms / 1000) + 's';
            el._sporeChainStyled = true;
            el.classList.add(step.cls);
            el._sporeChainTimer = setTimeout(function () {
                el.classList.remove(step.cls);
                el.style.animationDuration = '';
                el._sporeChainStyled = false;
                next();
            }, step.ms);
        }
        next();
    }

    function sporeTypewriterTiming(el, override, dir) {
        var type = (override && override[dir === 'in' ? 'animIn' : 'animOut']) ||
            sporeAttr(el, dir === 'in' ? 'data-spore-anim-in' : 'data-spore-anim-out', 'none');
        if (type !== 'typewriter') { return; }
        var chars = String(el.textContent || '').replace(/\s+/g, ' ').trim().length;
        el.style.animationTimingFunction = 'steps(' + Math.max(4, Math.min(80, chars || 24)) + ', end)';
    }

    /* Where this entrance or exit comes from or goes to: a rule's own slide says so itself, any
       other one follows the block's Motion tab. */
    function sporeSlideTiming(el, override, dir) {
        if (!el || !SBS) { return; }
        var own = override && override[dir === 'in' ? 'animIn' : 'animOut'];
        var spec = own ? (override[dir === 'in' ? 'slideIn' : 'slideOut'] || {}) : SBS.slideSpec(el.getAttribute('data-spore-slide-' + dir));
        SBS.slide(el, dir, own || sporeAttr(el, 'data-spore-anim-' + dir, 'none'), spec.side, spec.distance);
    }

    (function sporeExtendShowHide() {
        if (typeof SPORE_ANIM_CLASS_MAP !== 'undefined' && SPORE_ANIM_CLASS_MAP) {
            Object.keys(SPORE_MORE_ANIMS).forEach(function (k) {
                if (!Object.prototype.hasOwnProperty.call(SPORE_ANIM_CLASS_MAP, k)) { SPORE_ANIM_CLASS_MAP[k] = SPORE_MORE_ANIMS[k]; }
            });
        }
        if (typeof sporeAnimateIn === 'function' && !sporeAnimateIn._sporeChained) {
            var baseIn = sporeAnimateIn;
            sporeAnimateIn = function (el, override, done) {
                sporeStopAnimChain(el);
                sporeSlideTiming(el, override, 'in');
                baseIn(el, override, function () {
                    if (done) { done(); }
                    sporeRunAnimChain(el);
                });
                if (el) { sporeTypewriterTiming(el, override, 'in'); }
            };
            sporeAnimateIn._sporeChained = true;
        }
        if (typeof sporeAnimateOut === 'function' && !sporeAnimateOut._sporeChained) {
            var baseOut = sporeAnimateOut;
            sporeAnimateOut = function (el, override, done) {
                sporeStopAnimChain(el);
                sporeSlideTiming(el, override, 'out');
                baseOut(el, override, done);
                if (el) { sporeTypewriterTiming(el, override, 'out'); }
            };
            sporeAnimateOut._sporeChained = true;
        }
    })();

    function sporeInitAnimChains() {
        var els = document.querySelectorAll('[data-spore-anim-chain]');
        for (var i = 0; i < els.length; i++) {
            if (els[i].getAttribute('data-spore-hidden') !== 'true') { sporeRunAnimChain(els[i]); }
        }
    }

    window.sporeRunAnimChain = function (id) { sporeRunAnimChain(document.getElementById(id)); };
    window.sporeStopAnimChain = function (id) { sporeStopAnimChain(document.getElementById(id)); };

    function sporeInitWidgets() {
        sporeAccentStaticText();
        if (SBS) { SBS.fitAll(document); SBS.watchFonts(); }
        sporeHoldHiddenVideos(document);
        sporeInitSounds();
        sporeStartValuePulses();
        sporeInitAnimChains();
        var lists = document.querySelectorAll('[data-spore-type="list"]');
        /* Generated templates drive lists through Data feeds; the legacy binder is for old HTML. */
        for (var i = 0; i < lists.length; i++) {
            if (!window.__sporeFeedsCompiled) { sporeBindList(lists[i]); }
        }
        var subathons = document.querySelectorAll('[data-spore-type="subathon_timer"]');
        for (var sb = 0; sb < subathons.length; sb++) { sporeSubathonInit(subathons[sb]); }
        var games = document.querySelectorAll('[data-spore-type="trivia"],[data-spore-type="marble_race"],[data-spore-type="bar_race"],[data-spore-type="plinko"]');
        for (var mgi = 0; mgi < games.length; mgi++) { sporeMgInit(games[mgi]); }
        var viewerQueues = document.querySelectorAll('[data-spore-type="viewer_queue"]');
        for (var vqi = 0; vqi < viewerQueues.length; vqi++) { sporeViewerQueueInit(viewerQueues[vqi]); }
        var adCountdowns = document.querySelectorAll('[data-spore-type="ad_countdown"]');
        for (var adi = 0; adi < adCountdowns.length; adi++) { sporeAdInit(adCountdowns[adi]); }
        var songQueues = document.querySelectorAll('[data-spore-type="song_queue"]');
        for (var sqn = 0; sqn < songQueues.length; sqn++) { sporeSongQueueInit(songQueues[sqn]); }
        var qaCards = document.querySelectorAll('[data-spore-type="qa_card"]');
        for (var qa = 0; qa < qaCards.length; qa++) { sporeQaInit(qaCards[qa]); }
        var boards = document.querySelectorAll('[data-spore-type="leaderboard"]');
        for (var lb = 0; lb < boards.length; lb++) { sporeLeaderboardInit(boards[lb]); }
        var rolls = document.querySelectorAll('[data-spore-type="credits"]');
        for (var cr = 0; cr < rolls.length; cr++) {
            if (sporeOn(rolls[cr], 'data-spore-credits-autostart', true)) { sporeCreditsRoll(rolls[cr]); }
        }
        var trains = document.querySelectorAll('[data-spore-type="train_meter"]');
        for (var tr = 0; tr < trains.length; tr++) { sporeTrainPaint(trains[tr]); }
        sporeBindTrains(Array.prototype.slice.call(trains));
        var wheels = document.querySelectorAll('[data-spore-type="wheel"]');
        for (var w = 0; w < wheels.length; w++) {
            sporePaintWheel(wheels[w]);
            if (!window.__sporeFeedsCompiled &&
                    sporeAttr(wheels[w], 'data-spore-wheel-source', 'static') === 'giveaway' &&
                    typeof socket !== 'undefined' && socket && socket.on) {
                (function (wheel) {
                    socket.on('giveaway_winner', function (data) {
                        sporeWheelFill(wheel, data && data.pool_entries, (data && data.winners) || []);
                        var winner = data && data.winners && data.winners[0];
                        sporeWheelSpin(wheel.id, winner ? { label: winner } : data);
                    });
                })(wheels[w]);
            }
        }
        var playing = document.querySelectorAll('[data-spore-type="now_playing"]');
        var playingNeedsBuiltin = false;
        for (var n = 0; n < playing.length; n++) {
            if (!sporeFeedDrives(playing[n].id, 'repaint')) { playingNeedsBuiltin = true; }
        }
        if (playingNeedsBuiltin && playing.length && typeof socket !== 'undefined' && socket && socket.on) {
            socket.on('spotify_data_update', function (data) {
                for (var p = 0; p < playing.length; p++) {
                    if (!sporeFeedDrives(playing[p].id, 'repaint')) {
                        sporePaintNowPlaying(playing[p], data);
                    }
                }
            });
        }
        for (var p2 = 0; p2 < playing.length; p2++) { sporeNowPlayingStart(playing[p2]); }
        var gamePanels = document.querySelectorAll('[data-spore-type="game_panel"]');
        sporeBindGamePanels(Array.prototype.slice.call(gamePanels));
        sporeBindArchipelago(Array.prototype.slice.call(document.querySelectorAll('[data-spore-type="archipelago_feed"]')));
        sporeBindHypeCups(Array.prototype.slice.call(document.querySelectorAll('[data-spore-type="hype_cup"]')));
        Array.prototype.slice.call(document.querySelectorAll('[data-spore-kit]')).forEach(function (el) { sporeKitBlock(el); });
        var qrs = document.querySelectorAll('[data-spore-type="qr"]');
        for (var q = 0; q < qrs.length; q++) { sporePaintQr(qrs[q]); }
        var polls = document.querySelectorAll('[data-spore-type="poll"]');
        for (var pollIndex = 0; pollIndex < polls.length; pollIndex++) {
            sporeBindPoll(polls[pollIndex], sporeFeedDrives(polls[pollIndex].id, 'repaint'));
        }
        var predictions = document.querySelectorAll('[data-spore-type="prediction"]');
        for (var predIndex = 0; predIndex < predictions.length; predIndex++) {
            sporeBindPrediction(predictions[predIndex], sporeFeedDrives(predictions[predIndex].id, 'repaint'));
        }
        var embeds = document.querySelectorAll('[data-spore-type="embed"]');
        for (var e = 0; e < embeds.length; e++) { sporePaintEmbed(embeds[e]); }
        /* Label, icon and colours show at once; the value waits for a Data feed. */
        var statCards = document.querySelectorAll('[data-spore-type="stat_card"]');
        for (var scn = 0; scn < statCards.length; scn++) { sporeApplyStatCard(statCards[scn], null); }
        sporeInitFeeds();
    }

    /* ====================================================================
     * Unified data feeds
     *
     * Every block can carry data_feed rows. Each one is:
     *   source -> filters -> value (formula + text) -> timing -> actions
     * compiled into window.__sporeFeeds by Spore Studio. The engine below is
     * the single implementation for all blocks; only the targets differ.
     * ==================================================================== */

    window.__sporeFeeds = window.__sporeFeeds || [];
    var sporeFeedStates = {};
    var sporeFeedLastValue = {};

    /* The pure feed helpers live in spore_feed_core.js (window.SporeFeedCore), which the
       editor also loads, so its test panel computes exactly what overlays do. */
    var SFC = window.SporeFeedCore || null;

    function sporeFeedGet(obj, path) { return SFC.get(obj, path); }
    function sporeFeedText(raw) { return SFC.text(raw); }
    function sporeFeedList(text) { return SFC.list(text); }
    function sporeFeedRule(rule, payload) { return SFC.rule(rule, payload); }
    /* Shared filter check. ``state`` carries rate-limit memory for one feed or rule;
       ``eventName`` limits the alert kind / tier checks to alerts. */
    function sporeFeedFilterPasses(filters, payload, state, eventName) {
        return SFC.filterPasses(filters, payload, state, eventName);
    }
    function sporeFeedMod(value, mod) { return SFC.mod(value, mod); }
    function sporeFeedRender(template, data) { return SFC.render(template, data); }

    /* Turn one payload into the item every action receives (value = formula result). */
    function sporeFeedItem(feed, payload, valueKind) { return SFC.buildItem(SFC.upgradeFeed(feed), payload, valueKind); }

    function sporeFeedElement(feed) {
        return document.getElementById(feed.elementId);
    }

    function sporeFeedSetMedia(el, url) {
        if (!el || !url) { return; }
        var s = String(url);
        var tag = el.tagName;
        if (tag === 'IMG') { el.setAttribute('src', s); return; }
        if (tag === 'VIDEO' || tag === 'AUDIO') {
            var own = el.querySelector('source');
            if (own) { own.setAttribute('src', s); } else { el.setAttribute('src', s); }
            /* Music that plays by itself goes on with the new file. */
            var goesOn = tag === 'AUDIO' && el._sporeAuto && !el.paused;
            try { el.load(); } catch (e) {}
            if (goesOn) { sporeStartAudio(el); }
            return;
        }
        var img = el.querySelector('img');
        if (img) { img.setAttribute('src', s); }
        var media = el.querySelector('video, audio');
        if (media) {
            var srcNode = media.querySelector('source');
            if (srcNode) { srcNode.setAttribute('src', s); } else { media.setAttribute('src', s); }
            try { media.load(); } catch (e2) {}
            sporeHoldHiddenVideos(el);
        }
    }

    /* ---- Pictures an alert brings: "{images.avatar}", the cheermote, the badge. ---- */
    function sporeFeedPictureText(feed, action) {
        var own = action && action.text;
        var text = own != null && own !== '' ? own : (feed.value && feed.value.text) || '';
        return /\{\s*images\./.test(String(text));
    }

    /* Without a picture the rule's "If it comes out empty" shows, else the block's own picture:
       never the one of the viewer before. */
    function sporeFeedSetPicture(feed, el, item, payload, action) {
        var img = el.tagName === 'IMG' ? el : el.querySelector('img');
        if (!img) { sporeFeedSetMedia(el, item.text); return; }
        var now = img.getAttribute('src') || '';
        if (img._sporeOwnSrc == null || now !== img._sporeRuleSrc) { img._sporeOwnSrc = now; }
        var instead = function (but) {
            var other = String((feed.value && feed.value.fallback) || '');
            return other && other !== but ? other : img._sporeOwnSrc;
        };
        img._sporeInstead = instead;
        if (!img._sporeWatchesErrors) {
            img._sporeWatchesErrors = true;
            img.addEventListener('error', function () {
                var src = img.getAttribute('src') || '';
                if (!img._sporePicture || !src || src !== img._sporeRuleSrc || src === img._sporeOwnSrc) { return; }
                img._sporeRuleSrc = img._sporeInstead(src);
                img.setAttribute('src', img._sporeRuleSrc);
            });
        }
        img._sporeRuleSrc = item.text || instead('');
        img.setAttribute('src', img._sporeRuleSrc);
        /* A picture that had to be looked up comes a moment later, for this alert only. */
        var id = String((payload && payload.alert_id) || '');
        img._sporePicture = {
            id: id,
            late: function (images) {
                var next = sporeMarkFamily(Object.assign({}, payload, { images: Object.assign({}, payload.images, images) }), 'alert');
                var made = sporeFeedItem(feed, next, false);
                var own = SFC.actionText ? SFC.actionText(action, made, next) : null;
                var url = own != null ? own : made.text;
                if (!url || url === img._sporeRuleSrc) { return; }
                img._sporeRuleSrc = url;
                img.setAttribute('src', url);
            }
        };
        if (id && sporeLatePictures[id]) { img._sporePicture.late(sporeLatePictures[id]); }
    }

    /* Pictures whose alert isn't on screen yet: they can overtake it. */
    var sporeLatePictures = {};
    function sporeListenLatePictures(feeds) {
        if (typeof socket === 'undefined' || !socket || !socket.on) { return; }
        var ids = {};
        feeds.forEach(function (feed) {
            if (!feed || !feed.enabled) { return; }
            (SFC.upgradeFeed(feed).actions || []).forEach(function (action) {
                if (action && action.target === 'set_src' && sporeFeedPictureText(feed, action)) { ids[feed.elementId] = true; }
            });
        });
        if (!Object.keys(ids).length) { return; }
        socket.on('alert_images', function (data) {
            var id = String((data && data.alert_id) || '');
            if (!id || !data.images) { return; }
            var kept = Object.keys(sporeLatePictures);
            if (kept.length > 50) { delete sporeLatePictures[kept[0]]; }
            sporeLatePictures[id] = data.images;
            Object.keys(ids).forEach(function (elId) {
                var el = document.getElementById(elId);
                var img = el && (el.tagName === 'IMG' ? el : el.querySelector('img'));
                if (img && img._sporePicture && img._sporePicture.id === id) { img._sporePicture.late(data.images); }
            });
        });
    }

    /* Show, hide or toggle from a control: {action: 'show' | 'hide' | 'toggle'}. */
    function sporeFeedSetVisible(id, action) {
        var el = document.getElementById(id);
        if (el) { sporeFeedTargets[action](null, el); }
    }

    /* The end of an earlier "Show for" doesn't count any more: the newest action decides. */
    function sporeFeedCancelShowFor(el) {
        if (el._sporeFeedHideTimer) { clearTimeout(el._sporeFeedHideTimer); }
        el._sporeFeedHideTimer = null;
    }

    /* "Play" on a Video block: from the start, also when it plays already. */
    function sporePlayVideo(el, loud) {
        var video = el.querySelector('video.spore-video-visual');
        if (!video || typeof video.play !== 'function') { return; }
        video._sporeLoud = loud || null;
        video._sporeAuto = false; /* a rule's now, so part of its alert */
        try {
            video.currentTime = 0;
            if (!video.paused) { sporeVideoSound(video); }
            var p = video.play();
            if (p && typeof p.catch === 'function') { p.catch(function () {}); }
        } catch (err) {}
    }

    /* ---- Sound: audio that plays by itself (data-spore-audio-auto), and the volume and fades of a
       video's own sound (data-spore-audio-* on the video). ---- */
    function sporeSoundNumber(media, key, def) {
        var n = parseFloat(media.getAttribute('data-spore-audio-' + key));
        return isFinite(n) && n >= 0 ? n : def;
    }

    /* Brings the volume from one level to another. ``rest``: where it stays when something stops
       this (sporeStopFade in the page's script). */
    function sporeRampSound(media, from, to, ms, rest, done) {
        var steps = Math.max(8, Math.floor(ms / 40)), n = 0;
        try { media.volume = from; } catch (err) {}
        var timer = setInterval(function () {
            n += 1;
            try { media.volume = Math.max(0, Math.min(1, from + (to - from) * n / steps)); } catch (err2) {}
            if (n < steps) { return; }
            clearInterval(timer);
            media._sporeFade = null;
            if (done) { done(); }
        }, ms / steps);
        media._sporeFade = { timer: timer, volume: rest, done: done || null };
    }

    /* A hide that waited for the end of a fade still happens (unless the block was shown again). */
    function sporeEndFade(media) {
        var fade = typeof sporeStopFade === 'function' ? sporeStopFade(media) : null;
        if (fade && fade.done) { fade.done(); }
    }

    /* The video starts: from its own volume, or the one of the rule that plays it. */
    function sporeVideoSound(video) {
        if (!video.hasAttribute('data-spore-audio-volume')) { return; }
        var loud = video._sporeLoud || {};
        var volume = sporeSoundNumber(video, 'volume', 1), fade = sporeSoundNumber(video, 'fade-in', 0);
        if (loud.volume != null && isFinite(Number(loud.volume))) { volume = Number(loud.volume); }
        if (loud.fade_in_ms != null && isFinite(Number(loud.fade_in_ms))) { fade = Number(loud.fade_in_ms); }
        volume = Math.max(0, Math.min(1, volume));
        video._sporeLoud = null;
        sporeEndFade(video);
        if (fade > 0 && !video.muted) { sporeRampSound(video, 0, volume, fade, volume, null); return; }
        try { video.volume = volume; } catch (err) {}
    }

    /* A browser that isn't OBS can refuse sound until someone clicks: then it starts with the first
       click or key. */
    var sporeSoundsWaiting = [];
    function sporeWaitForClick(media, err) {
        if (!err || err.name !== 'NotAllowedError') { return; }
        if (sporeSoundsWaiting.indexOf(media) < 0) { sporeSoundsWaiting.push(media); }
        if (sporeSoundsWaiting.length > 1) { return; }
        var go = function () {
            document.removeEventListener('pointerdown', go, true);
            document.removeEventListener('keydown', go, true);
            var list = sporeSoundsWaiting;
            sporeSoundsWaiting = [];
            list.forEach(function (m) {
                if (!m.isConnected || !m.paused || m.closest('[data-spore-hidden="true"]')) { return; }
                if (m.tagName === 'AUDIO') { sporeStartAudio(m); } else { sporeStartVideo(m); }
            });
        };
        document.addEventListener('pointerdown', go, true);
        document.addEventListener('keydown', go, true);
    }

    function sporeStartAudio(audio) {
        if (typeof sporePlayMediaAudio === 'function') { sporePlayMediaAudio(audio.id, { auto: true }); }
    }

    function sporeStartVideo(video) {
        video._sporeStarted = Date.now();
        try {
            var p = video.play();
            if (p && typeof p.catch === 'function') { p.catch(function (err) { sporeWaitForClick(video, err); }); }
        } catch (err) {}
    }

    function sporeSoundsIn(el, selector) {
        var found = Array.prototype.slice.call(el.querySelectorAll(selector));
        if (el.matches && el.matches(selector)) { found.push(el); }
        return found;
    }

    /* A block appears (sporeShow). ``appears``: it was hidden, or on its way out. */
    function sporeSoundShown(el, appears) {
        sporeSoundsIn(el, 'audio[data-spore-audio-auto]').forEach(function (audio) {
            if (audio.closest('[data-spore-hidden="true"]')) { return; }
            var leaving = audio._sporeFade && audio._sporeFade.done;
            if (leaving || (audio.paused && (appears || !audio.ended))) { sporeStartAudio(audio); }
        });
        sporeSoundsIn(el, 'video[data-spore-audio-volume]').forEach(function (video) {
            if (video._sporeFade && video._sporeFade.done) { sporeVideoSound(video); }
        });
    }

    /* A block is hidden now: what plays by itself in it stops too. */
    function sporeSoundHidden(el) {
        sporeSoundsIn(el, 'audio[data-spore-audio-auto]').forEach(function (audio) {
            if (!(audio._sporeFade && audio._sporeFade.done)) { try { audio.pause(); } catch (err) {} }
        });
        sporeSoundsIn(el, 'video[data-spore-audio-volume]').forEach(function (video) {
            sporeEndFade(video);
            try { video.volume = Math.min(1, sporeSoundNumber(video, 'volume', 1)); } catch (err2) {}
        });
        /* What shows it again, mostly an alert, owns it from then on. */
        sporeSoundsIn(el, 'video.spore-video-visual').forEach(function (video) { video._sporeAuto = false; });
    }

    /* Fades out the videos in a block that is about to hide. Calls ``done`` once for each; returns how many. */
    function sporeFadeVideosOut(el, done) {
        var videos = sporeSoundsIn(el, 'video[data-spore-audio-volume]').filter(function (video) {
            return !video.paused && !video.muted && video.volume > 0 && sporeSoundNumber(video, 'fade-out', 0) > 0;
        });
        videos.forEach(function (video) {
            sporeEndFade(video);
            sporeRampSound(video, video.volume, 0, sporeSoundNumber(video, 'fade-out', 0),
                Math.min(1, sporeSoundNumber(video, 'volume', 1)), done);
        });
        return videos.length;
    }

    /* "Stop the sound": with the block's fade-out. The block itself stays as it is. */
    function sporeStopSounds(el) {
        sporeSoundsIn(el, 'audio, video.spore-video-visual').forEach(function (media) {
            if (media.paused || (media._sporeFade && media._sporeFade.done)) { return; }
            var fade = media.muted ? 0 : sporeSoundNumber(media, 'fade-out', 0);
            var rest = Math.min(1, sporeSoundNumber(media, 'volume', 1));
            var stop = function () {
                try {
                    media.pause();
                    if (media.hasAttribute('data-spore-audio-volume')) { media.volume = rest; }
                } catch (err) {}
            };
            sporeEndFade(media);
            if (fade > 0) { sporeRampSound(media, media.volume, 0, fade, rest, stop); } else { stop(); }
        });
    }

    function sporeInitSounds() {
        document.addEventListener('play', function (ev) {
            if (ev.target && ev.target.tagName === 'VIDEO') { sporeVideoSound(ev.target); ev.target._sporeStarted = Date.now(); }
        }, true);
        /* A browser can also start a video and pause it again a moment later, once it finds the sound. */
        document.addEventListener('pause', function (ev) {
            var video = ev.target, clicked = navigator.userActivation && navigator.userActivation.hasBeenActive;
            if (!video || video.tagName !== 'VIDEO' || clicked || video.muted || video.ended) { return; }
            if (Date.now() - (video._sporeStarted || 0) < 1000) { sporeWaitForClick(video, { name: 'NotAllowedError' }); }
        }, true);
        sporeSoundsIn(document, 'video.spore-video-visual').forEach(function (video) {
            sporeVideoSound(video);
            if (!video.autoplay || video.closest('[data-spore-hidden="true"]')) { return; }
            video._sporeAuto = true; /* not part of an alert: connecting or a skip doesn't stop it */
            /* The browser starts it; asking too is the only way to hear that it may not. */
            if (!video.muted) { sporeStartVideo(video); }
        });
        sporeSoundShown(document, true);
    }

    /* A video that plays automatically waits until its block is shown. */
    function sporeHoldHiddenVideos(root) {
        if (typeof sporePlayShownVideos !== 'function') { return; } /* nothing would start it */
        var nodes = root.querySelectorAll('video.spore-video-visual');
        for (var i = 0; i < nodes.length; i++) {
            if (nodes[i].autoplay && nodes[i].closest('[data-spore-hidden="true"]')) {
                try { nodes[i].pause(); } catch (err) {}
            }
        }
    }

    function sporeFeedShow(el, override) {
        if (typeof sporeShow === 'function') { sporeShow(el.id, override || null); return; }
        el.removeAttribute('data-spore-hidden');
        el.style.display = '';
    }

    function sporeFeedHide(el, override) {
        if (typeof sporeHide === 'function') { sporeHide(el.id, override || null); return; }
        el.setAttribute('data-spore-hidden', 'true');
        el.style.display = 'none';
    }

    /* A show_for entrance/exit of its own; "motion" (or blank) follows the Motion tab, and
       "none" really plays none. */
    function sporeFeedAnimOverride(opt) {
        var ov = null;
        ['anim_in', 'anim_out'].forEach(function (key) {
            var v = String((opt && opt[key]) == null ? '' : opt[key]).trim();
            if (!v || v === 'motion') { return; }
            ov = ov || {};
            ov[key === 'anim_in' ? 'animIn' : 'animOut'] = v;
            if (opt[key + '_side'] || opt[key + '_distance']) {
                ov[key === 'anim_in' ? 'slideIn' : 'slideOut'] = { side: opt[key + '_side'], distance: opt[key + '_distance'] };
            }
        });
        return ov;
    }

    function sporeFeedNum(v, fallback) {
        if (v === '' || v == null) { return fallback; }
        var n = Number(v);
        return isFinite(n) ? n : fallback;
    }

    /* Turns or moves a block. The animations' keyframes put --spore-tf after their own movement,
       so a turned block stays turned while it slides in or pulses. */
    function sporeSetOwnTransform(el, css, origin) {
        /* The block's Rotation setting stays on under whatever a rule does. */
        if (SBS) { css = SBS.withRotation(el, css, origin || el.style.transformOrigin); }
        el.style.transform = css;
        if (css) { el.style.setProperty('--spore-tf', css); } else { el.style.removeProperty('--spore-tf'); }
    }

    /*
     * "Wiggle at random": a few random poses, turning back and forth and shrinking to rest, over
     * ms, then the block is back on its own transform. With the Web Animations API (OBS and
     * browsers) the poses sit on top of the block's computed transform and nothing is left
     * behind; without it, inline poses on a timer and the inline transform put back at the end.
     * A wiggle that starts while one plays replaces it.
     */
    function sporeFeedWiggle(el, rr, tr, slo, shi, ms) {
        if (el._sporeWiggle) { el._sporeWiggle(); }
        var steps = Math.max(2, Math.min(8, Math.round(ms / 110)));
        var pose = function (i) {
            var f = 1 - i / (steps + 1);
            var sign = i % 2 ? -1 : 1;
            var tf = [];
            if (tr > 0) {
                tf.push('translate(' + ((Math.random() * 2 - 1) * tr * f).toFixed(2) + 'px, ' +
                    ((Math.random() * 2 - 1) * tr * f).toFixed(2) + 'px)');
            }
            if (rr > 0) { tf.push('rotate(' + (sign * (0.4 + 0.6 * Math.random()) * rr * f).toFixed(2) + 'deg)'); }
            if (slo != null) { tf.push('scale(' + (1 + (slo + Math.random() * (shi - slo) - 1) * f).toFixed(4) + ')'); }
            return tf.join(' ');
        };
        var i;
        if (typeof el.animate === 'function') {
            var base = '';
            try { base = window.getComputedStyle(el).transform || ''; } catch (err) { base = ''; }
            if (base === 'none') { base = ''; }
            var frames = [{ transform: base || 'none' }];
            for (i = 0; i < steps; i++) { frames.push({ transform: (base ? base + ' ' : '') + pose(i) }); }
            frames.push({ transform: base || 'none' });
            var anim = el.animate(frames, { duration: ms, easing: 'ease-in-out' });
            var stopAnim = function () {
                if (el._sporeWiggle === stopAnim) { el._sporeWiggle = null; }
                try { anim.cancel(); } catch (err) {}
            };
            el._sporeWiggle = stopAnim;
            anim.onfinish = function () { if (el._sporeWiggle === stopAnim) { el._sporeWiggle = null; } };
            return;
        }
        var own = el.style.transform || '';
        var n = 0;
        var timer = null;
        var stop = function () {
            clearInterval(timer);
            if (el._sporeWiggle === stop) { el._sporeWiggle = null; }
            el.style.transform = own;
        };
        el._sporeWiggle = stop;
        el.style.transform = (own ? own + ' ' : '') + pose(0);
        timer = setInterval(function () {
            n += 1;
            if (n >= steps) { stop(); return; }
            el.style.transform = (own ? own + ' ' : '') + pose(n);
        }, ms / steps);
    }

    /* What a "Change a counter" action changes it by (sporeCounterAdjust's delta spec). */
    function sporeFeedDeltaSpec(action, item) {
        var kind = action.amount;
        if (kind === 'fixed') { return { kind: 'fixed', value: sporeFeedNum(action.fixed, 1) }; }
        if (kind === 'random_int' || kind === 'random_float') {
            var spec = { kind: kind, min: sporeFeedNum(action.min, 1), max: sporeFeedNum(action.max, 5) };
            if (kind === 'random_float') { spec.decimals = parseInt(action.decimals, 10) || 0; }
            return spec;
        }
        if (kind === 'source') { return sporeFeedLiveSpec(action); }
        var v = item && item.value !== '' && item.value != null ? sporeCoerceNumber(item.value, 1) : 1;
        return { kind: 'fixed', value: v };
    }

    /* An action's "A live value" amount as a data-source spec, with the details that say which
       value (counter, setting, Database path and key, Twitch API rule and path, alert type, tier). */
    var SPORE_FEED_LIVE_KEYS = ['source_id', 'runtime_path', 'runtime_key', 'twitch_binding', 'twitch_path',
        'alert_type_filter', 'tier_filter'];
    function sporeFeedLiveSpec(action) {
        var spec = { kind: 'data_source', source: String(action.source || ''), fallback: sporeFeedNum(action.fallback, 1) };
        SPORE_FEED_LIVE_KEYS.forEach(function (k) {
            if (action[k] != null && action[k] !== '') { spec[k] = String(action[k]); }
        });
        return spec;
    }

    /* A live value an action's amount reads ("A live value"). */
    function sporeFeedSourceAmount(action, payload) {
        return sporeRandomDelta(sporeFeedLiveSpec(action), payload);
    }

    function sporeFeedProgressOverride(feed, key, value) {
        var bars = window.__sporeProgressBars || [];
        for (var i = 0; i < bars.length; i++) {
            if (bars[i].elementId === feed.elementId) {
                bars[i][key] = value;
                if (typeof sporeUpdateProgressBars === 'function') { sporeUpdateProgressBars(null); }
                return;
            }
        }
        /* A bar with no counter binding: register one so the override has somewhere to live. */
        var spec = { elementId: feed.elementId, counter_id: '', max_kind: 'fixed', max: 100,
            near_goal_threshold: 90, near_goal_effect: 'none' };
        spec[key] = value;
        window.__sporeProgressBars = bars.concat([spec]);
        if (typeof sporeUpdateProgressBars === 'function') { sporeUpdateProgressBars(null); }
    }

    function sporeFeedCounterId(el) {
        var metas = window.__sporeCounterMeta || {};
        var keys = Object.keys(metas);
        for (var i = 0; i < keys.length; i++) {
            if (metas[keys[i]] && metas[keys[i]].elementId === el.id) { return keys[i]; }
        }
        return el.id;
    }

    function sporeFeedCounterOp(el, op, item, raw, opt) {
        if (typeof sporeCounterAdjust !== 'function' || !el) { return; }
        /* An action keeps an old "delta" only when it couldn't become a formula. */
        var delta = opt && opt.delta && typeof opt.delta === 'object' ? opt.delta : null;
        if (!delta) {
            var amount = item && item.value !== '' && item.value != null
                ? sporeCoerceNumber(item.value, 1) : 1;
            delta = { kind: 'fixed', value: amount };
        }
        window.__sporeLastPayload.event = raw || window.__sporeLastPayload.event || {};
        sporeCounterAdjust(sporeFeedCounterId(el), op, delta, raw || {});
    }

    var sporeFeedTargets = {
        list_add: function (feed, el, item, raw, opt) {
            /* An alert that waited in the queue while the overlay loaded is in the list already. */
            if (!sporeFilling && el._sporeFilled && sporeAlertIds(raw).some(function (id) { return el._sporeFilled.indexOf(id) >= 0; })) { return; }
            if (opt && opt.row_from === 'list') {
                /* The list's own row template, filled from the event (old "Add a row" rules). */
                window.__sporeLastPayload.event = raw || {};
                sporeListAdd(el.id, raw || {}, String(opt.fallback == null ? '' : opt.fallback));
                return;
            }
            if (String(item.text).trim() !== '') { sporeListPush(el, item.text); }
        },
        list_clear: function (feed, el) { sporeListClear(el.id); },
        confetti_burst: function (feed, el) { sporeConfettiBurst(el); },
        emote_rain_chat: function (feed, el, item, raw) { sporeEmoteRainChat(el, raw); },
        emote_rain_burst: function (feed, el) { sporeEmoteRainBurst(el); },
        train_hype: function (feed, el, item, raw) { sporeTrainHype(el, raw); },
        train_add: function (feed, el, item) {
            sporeTrainAdd(el, item.value === '' || item.value == null ? 1 : sporeCoerceNumber(item.value, 1));
        },
        train_end: function (feed, el) { sporeTrainEnd(el); },
        leaderboard_refresh: function (feed, el) { sporeLeaderboardRefresh(el); },
        credits_roll: function (feed, el) { sporeCreditsRoll(el); },
        subathon_add: function (feed, el, item) {
            sporeSubathonAdd(el, sporeCoerceNumber(item.value, 0));
        },
        subathon_start: function (feed, el) { sporeSubathonStart(el); },
        qa_show: function (feed, el, item, raw) { sporeQaPaint(el, raw); },
        song_queue_show: function (feed, el, item, raw) { sporeSongQueuePaint(el, raw); },
        viewer_queue_show: function (feed, el, item, raw) { sporeViewerQueuePaint(el, raw); },
        ad_countdown_show: function (feed, el, item, raw) { sporeAdPaint(el, raw); },
        replay_play: function (feed, el, item, raw) { sporeReplayPlay(el, raw); },
        replay_stop: function (feed, el) { sporeReplayStop(el, true); },
        trivia_show: function (feed, el, item, raw) { sporeTriviaPaint(el, raw); },
        marble_show: function (feed, el, item, raw) { sporeMarblePaint(el, raw); },
        bar_race_show: function (feed, el, item, raw) { sporeBarRacePaint(el, raw); },
        plinko_show: function (feed, el, item, raw) { sporePlinkoPaint(el, raw); },
        chart_add: function (feed, el, item) { sporeChartAdd(el, item.value); },
        chart_clear: function (feed, el) { sporeChartClear(el); },
        ap_add: function (feed, el, item, raw) { sporeArchipelagoAdd(el, raw); },
        ap_clear: function (feed, el) {
            var rows = el.querySelector('.spore-ap-rows');
            if (rows) { rows.textContent = ''; }
        },
        cup_drop: function (feed, el, item, raw) { sporeHypeCup(el, function (cup) { cup.drop(raw); }); },
        cup_empty: function (feed, el) { sporeHypeCup(el, function (cup) { cup.empty(); }); },
        cup_shake: function (feed, el) { sporeHypeCup(el, function (cup) { cup.shake(); }); },
        cup_fill: function (feed, el, item, raw, opt) { sporeHypeCup(el, function (cup) { cup.fill(opt && opt.count); }); },
        cup_break: function (feed, el, item, raw, opt) {
            var style = (opt && opt.style) || 'coin';
            sporeHypeCup(el, function (cup) { if (style === 'coin') { cup.breakNow(); } else { cup.act('smash', { style: style }); } });
        },
        cup_quake: function (feed, el, item, raw, opt) { sporeHypeCup(el, function (cup) { cup.act('quake', { amount: opt && opt.seconds }); }); },
        cup_launch: function (feed, el, item, raw, opt) { sporeHypeCup(el, function (cup) { cup.act('launch', { amount: opt && opt.power }); }); },
        cup_float: function (feed, el, item, raw, opt) { sporeHypeCup(el, function (cup) { cup.act('float', { amount: opt && opt.seconds }); }); },
        cup_slowmo: function (feed, el, item, raw, opt) { sporeHypeCup(el, function (cup) { cup.act('slowmo', { amount: opt && opt.seconds }); }); },
        cup_damage: function (feed, el, item, raw, opt) {
            sporeHypeCup(el, function (cup) { cup.act('damage', { amount: opt && opt.percent, style: (opt && opt.style) || 'random' }); });
        },
        cup_repair: function (feed, el, item, raw, opt) { sporeHypeCup(el, function (cup) { cup.act('repair', { amount: opt && opt.percent }); }); },
        frame_pulse: function (feed, el, item, raw, opt) { opt = opt || {}; sporeFramePulse(el, opt.color, opt.duration_ms); },
        frame_glow_on: function (feed, el) { el.classList.add('is-glow'); },
        frame_glow_off: function (feed, el) { el.classList.remove('is-glow'); },
        frame_heartbeat: function (feed, el, item) { sporeFrameHeartbeat(el, item.value); },
        frame_color: function (feed, el, item) { sporeFrameColor(el, item.text); },
        shoutout_show: function (feed, el, item, raw, opt) { sporeShoutoutShow(el, raw, opt || {}); },
        shoutout_hide: function (feed, el) { sporeShoutoutHide(el); },
        subathon_pause: function (feed, el) { sporeSubathonPause(el); },
        list_replace: function (feed, el, item, raw, opt) {
            var entries = sporeFeedGet(raw, (opt && opt.items_field) || 'pool_entries');
            sporeListReplace(el, Array.isArray(entries) ? entries : []);
        },
        wheel_spin: function (feed, el, item, raw, opt) {
            var land = opt.land_field ? sporeFeedGet(raw, opt.land_field) : undefined;
            if (opt.segments_field) {
                var names = sporeFeedGet(raw, opt.segments_field);
                if (Array.isArray(names)) { sporeWheelFill(el, names, land); }
            }
            if (Array.isArray(land)) { land = land[0]; }
            sporeWheelSpin(el.id, land != null && land !== '' ? { label: sporeFeedText(land) } : {});
        },
        wheel_add_segment: function (feed, el, item, raw, opt) {
            if (item.text === '') { return; }
            var segs = sporeWheelSegments(el);
            var fallback = ['#a855f7', '#22c55e', '#f59e0b', '#38bdf8', '#f43f5e', '#eab308'];
            segs.push({
                label: item.text,
                color: opt.color || fallback[segs.length % fallback.length]
            });
            el.setAttribute('data-spore-wheel-segments', JSON.stringify(segs));
            sporePaintWheel(el);
        },
        set_value: function (feed, el, item, raw) {
            var type = el.getAttribute('data-spore-type');
            if (type === 'stat_card') {
                sporeApplyStatCard(el, item.value, item.custom_text ? item.text : '');
            } else {
                sporeFeedProgressOverride(feed, 'override_value', sporeCoerceNumber(item.value, 0));
            }
        },
        set_max: function (feed, el, item) {
            sporeFeedProgressOverride(feed, 'override_max', sporeCoerceNumber(item.value, 100));
        },
        counter_increment: function (feed, el, item, raw, opt) { sporeFeedCounterOp(el, 'increment', item, raw, opt); },
        counter_decrement: function (feed, el, item, raw, opt) { sporeFeedCounterOp(el, 'decrement', item, raw, opt); },
        counter_set: function (feed, el, item, raw, opt) { sporeFeedCounterOp(el, 'set', item, raw, opt); },
        counter_reset: function (feed, el, item, raw, opt) { sporeFeedCounterOp(el, 'reset', item, raw, opt); },
        set_text: function (feed, el, item, raw) {
            /* Writing text into a block that holds other blocks would wipe them. */
            if (feed.elementType === 'container' || el.getAttribute('data-spore-type') === 'container') { return; }
            var displays = item.action_text ? [] : (window.__sporeDataDisplays || []);
            for (var i = 0; i < displays.length; i++) {
                if (displays[i].elementId === el.id && displays[i].feed) {
                    sporeApplyDataDisplay(i, item.value === '' ? null : item.value,
                        item.custom_text ? item.text : '');
                    return;
                }
            }
            var kind = el.getAttribute('data-spore-type');
            if (item.rich != null && (kind === 'text' || kind === 'marquee')) { sporeSetTextContent(el, item.text, item.rich); }
            else if (typeof sporeSetText === 'function') { sporeSetText(el.id, item.text); }
            else { el.textContent = item.text; }
        },
        timer_start: function (feed, el) {
            var spec = window.__sporeTimers && window.__sporeTimers[el.id];
            /* A live value is read again every second: it keeps a timer going, but one that is
               over stays over. */
            if (spec && feed.source && feed.source.kind === 'value' && sporeTimerIsOver(spec)) { return; }
            sporeTimerStart(el.id);
        },
        timer_pause: function (feed, el) { if (typeof sporeTimerPause === 'function') { sporeTimerPause(el.id); } },
        timer_reset: function (feed, el) { if (typeof sporeTimerReset === 'function') { sporeTimerReset(el.id); } },
        timer_set: function (feed, el, item) {
            var spec = window.__sporeTimers && window.__sporeTimers[el.id];
            if (!spec || STC.isTarget(spec.mode)) { return; }
            /* The number is the time to show: a countdown has that long left. */
            var seconds = Math.max(0, sporeCoerceNumber(item.value, 0));
            spec.elapsed = spec.mode === 'count_up' ? seconds : sporeTimerStartBound(spec) - seconds;
            spec.elapsed_base = spec.elapsed;
            spec.started_at = spec.running ? Date.now() : null;
            sporeTimerSetOver(el.id, spec, false);
            sporeTimerSave(el.id, spec);
        },
        set_src: function (feed, el, item, payload, opt, action) {
            if (sporeFeedPictureText(feed, action)) { sporeFeedSetPicture(feed, el, item, payload, action); return; }
            var img = el.tagName === 'IMG' ? el : null;
            if (img) { img._sporePicture = null; }
            sporeFeedSetMedia(el, item.text);
        },
        play_media: function (feed, el, item, raw, opt) {
            var over = {};
            if (opt.volume !== '' && opt.volume != null) { over.volume = opt.volume; }
            if (opt.fade_in_ms !== '' && opt.fade_in_ms != null) { over.fade_in_ms = opt.fade_in_ms; }
            sporePlayVideo(el, over);
            if (typeof sporePlayMediaAudio !== 'function') { return; }
            sporePlayMediaAudio(el.id, over);
        },
        stop_media: function (feed, el) { sporeStopSounds(el); },
        set_qr_text: function (feed, el, item) {
            el.setAttribute('data-spore-qr-text', item.text);
            sporePaintQr(el);
        },
        set_embed_url: function (feed, el, item) {
            if (item.text === '') { return; }
            el.setAttribute('data-spore-embed-url', item.text);
            var frame = el.querySelector('.spore-embed-frame');
            if (frame) { frame.removeAttribute('src'); }
            sporePaintEmbed(el);
        },
        repaint: function (feed, el, item, raw) {
            var type = el.getAttribute('data-spore-type');
            if (type === 'poll') {
                /* Every overlay hears every poll; only paint this template's. */
                if (raw && raw.template && sporePollTemplateName() && !sporePollIsMine(raw)) { return; }
                sporePaintPoll(el, raw || {});
            }
            else if (type === 'prediction') {
                if (raw && raw.template && sporePollTemplateName() && !sporePollIsMine(raw)) { return; }
                sporePaintPrediction(el, raw || {});
            }
            else if (type === 'now_playing') { sporePaintNowPlaying(el, raw || {}); }
            else if (type === 'game_panel') { sporeGamePanelRepaint(el, raw); }
        },
        show: function (feed, el) { sporeFeedCancelShowFor(el); sporeFeedShow(el); },
        hide: function (feed, el) { sporeFeedCancelShowFor(el); sporeFeedHide(el); },
        toggle: function (feed, el) {
            sporeFeedCancelShowFor(el);
            if (el.hasAttribute('data-spore-hidden')) { sporeFeedShow(el); } else { sporeFeedHide(el); }
        },
        show_for: function (feed, el, item, raw, opt) {
            var ov = sporeFeedAnimOverride(opt);
            var visible = el.getAttribute('data-spore-hidden') !== 'true';
            sporeFeedCancelShowFor(el);
            sporeFeedShow(el, ov);
            /* Already on screen: its video starts again for this one. */
            if (visible && typeof sporePlayShownVideos === 'function') { sporePlayShownVideos(el, true); }
            /* A skip hides it, whether or not this alert was the first to show it. */
            if (typeof sporeRunning !== 'undefined' && sporeRunning) { sporeShownIds[el.id] = true; }
            var secs = sporeCoerceNumber(opt.seconds, 5);
            if (!(secs >= 0) || !isFinite(secs)) { secs = 5; }
            el._sporeFeedHideTimer = sporeStepLater(function () {
                el._sporeFeedHideTimer = null;
                sporeFeedHide(el, ov);
            }, Math.max(0, secs) * 1000);
        },
        flash_class: function (feed, el, item, raw, opt) {
            /* No key: the default Pop. A blank name (Other, nothing typed): play nothing. */
            var cls = String(opt.class_name == null ? 'sporePop' : opt.class_name).replace(/[^A-Za-z0-9_-]/g, '');
            if (!cls) { return; }
            el.classList.remove(cls);
            if (typeof sporeMarkOwnOpacity === 'function') { sporeMarkOwnOpacity(el); }
            void el.offsetWidth;
            el.classList.add(cls);
            var hold = sporeCoerceNumber(opt.duration_ms, 420);
            setTimeout(function () { el.classList.remove(cls); }, Math.max(0, Math.min(60000, hold)));
        },
        randomize_position: function (feed, el, item, raw, opt) {
            var root = document.getElementById('sporeRoot');
            var own = el.style || {};
            /* A box that grows from its middle or right side is held there: let go, it goes where it is put. */
            if (own.right || own.bottom) { own.right = own.bottom = 'auto'; own.margin = '0'; }
            var px = function (v) { var n = parseFloat(v); return isNaN(n) ? 0 : n; };
            /* A hidden block has no size or place of its own yet: read what it was given. */
            var ew = el.offsetWidth || px(own.width) || 1;
            var eh = el.offsetHeight || px(own.height) || 1;
            /* Where the block's left / top count from: the canvas, or the container around it. */
            var box = el.parentElement ? el.parentElement.closest('.spore-element') : null;
            var clips = false;
            try { clips = !!box && window.getComputedStyle(box).overflow !== 'visible'; } catch (err) {}
            var bounds = clips ? box : root;
            var rw = bounds ? bounds.offsetWidth : 1920;
            var rh = bounds ? bounds.offsetHeight : 1080;
            var bx = 0, by = 0, node = clips ? null : box;
            while (node && node !== root) {
                bx += (node.offsetLeft || 0) + (node.clientLeft || 0);
                by += (node.offsetTop || 0) + (node.clientTop || 0);
                node = node.offsetParent;
            }
            /* In a container that lines its blocks up, left / top move a block from its own spot. */
            var fx = el.offsetWidth ? el.offsetLeft - px(own.left) : 0;
            var fy = el.offsetWidth ? el.offsetTop - px(own.top) : 0;
            var xMn = sporeFeedNum(opt.x_min, 0);
            var yMn = sporeFeedNum(opt.y_min, 0);
            var xMxCfg = sporeFeedNum(opt.x_max, -1);
            var yMxCfg = sporeFeedNum(opt.y_max, -1);
            var xCap = Math.max(0, rw - ew);
            var yCap = Math.max(0, rh - eh);
            var xMx = xMxCfg < 0 ? xCap : Math.min(xMxCfg, xCap);
            var yMx = yMxCfg < 0 ? yCap : Math.min(yMxCfg, yCap);
            if (xMx < xMn) { xMx = xMn; }
            if (yMx < yMn) { yMx = yMn; }
            var nx = xMn + Math.random() * ((xMx - xMn) || 1);
            var ny = yMn + Math.random() * ((yMx - yMn) || 1);
            el.style.left = Math.round(nx - bx - fx) + 'px';
            el.style.top = Math.round(ny - by - fy) + 'px';
        },
        set_transform: function (feed, el, item, raw, opt) {
            var parts = [];
            var r = sporeFeedNum(opt.rotate_deg, null);
            var sc = sporeFeedNum(opt.scale, null);
            var tx = sporeFeedNum(opt.translate_x, null);
            var ty = sporeFeedNum(opt.translate_y, null);
            if (tx != null && ty != null) { parts.push('translate(' + tx + 'px, ' + ty + 'px)'); }
            else if (tx != null) { parts.push('translateX(' + tx + 'px)'); }
            else if (ty != null) { parts.push('translateY(' + ty + 'px)'); }
            if (r != null) { parts.push('rotate(' + r + 'deg)'); }
            if (sc != null) { parts.push('scale(' + sc + ')'); }
            if (parts.length) { sporeSetOwnTransform(el, parts.join(' ')); }
        },
        transform_jitter: function (feed, el, item, raw, opt) {
            /* Unset turn / move use the catalog defaults (8 degrees, 10 px). It wiggles for
               duration_ms (0.6 s when unset) and settles back to the block's own transform;
               0 (migrated old rules) moves it once and leaves it there, as old rules did. */
            var rr = Math.abs(sporeFeedNum(opt.rotate_range, 8));
            var tr = Math.abs(sporeFeedNum(opt.translate_range, 10));
            var smin = sporeFeedNum(opt.scale_min, null);
            var smax = sporeFeedNum(opt.scale_max, null);
            var hasScale = smin != null && smax != null;
            if (rr <= 0 && tr <= 0 && !hasScale) { return; }
            var ms = Math.min(10000, sporeFeedNum(opt.duration_ms, 600));
            if (ms > 0) {
                sporeFeedWiggle(el, rr, tr, hasScale ? Math.min(smin, smax) : null, hasScale ? Math.max(smin, smax) : null, ms);
                return;
            }
            var r1 = function (mx) { return mx > 0 ? (Math.random() * 2 - 1) * mx : 0; };
            var tf = [];
            if (tr > 0) { tf.push('translate(' + r1(tr).toFixed(2) + 'px, ' + r1(tr).toFixed(2) + 'px)'); }
            if (rr > 0) { tf.push('rotate(' + r1(rr).toFixed(2) + 'deg)'); }
            if (hasScale) {
                var lo = Math.min(smin, smax);
                var hi = Math.max(smin, smax);
                tf.push('scale(' + (lo + Math.random() * (hi - lo)).toFixed(4) + ')');
            }
            if (tf.length) { sporeSetOwnTransform(el, tf.join(' ')); }
        },
        counter_adjust: function (feed, el, item, raw, opt, action) {
            if (typeof sporeCounterAdjust !== 'function') { return; }
            var cid = String((opt && opt.counter_id) || '').trim();
            var op = String((opt && opt.operation) || 'increment');
            var spec = sporeFeedDeltaSpec(action || {}, item);
            var payload = raw || {};
            window.__sporeLastPayload.event = payload;
            var go = function () { sporeCounterAdjust(cid, op, spec, payload); };
            var src = String(spec.source || '');
            if (spec.kind === 'data_source' && (src === 'stats' || src.indexOf('stats.') === 0) &&
                    typeof sporeDbGet === 'function') {
                /* Session statistics are only loaded when the overlay connects: read them again
                   so the rule uses today's numbers, then change the counter. */
                sporeDbGet('statistics/session', function (stats) {
                    if (stats && typeof stats === 'object') { window.__sporeStatsCache = stats; }
                    go();
                });
            } else if (spec.kind === 'data_source' && sporeRuntimePlace(spec)) {
                sporeLoadDoc(sporeRuntimePlace(spec).path, go);
            } else {
                go();
            }
        },
        set_style: function (feed, el, item, raw, opt) {
            var v = (opt.fixed !== '' && opt.fixed != null) ? String(opt.fixed) : item.text;
            if (v === '') { return; }
            var prop = opt.property || 'background_color';
            if (prop === 'background_color') { el.style.background = v; }
            else if (prop === 'color') { el.style.color = v; }
            else if (prop === 'border_color') { el.style.borderColor = v; }
            else if (prop === 'opacity') { el.style.opacity = v; }
            else if (prop === 'font_size') { el.style.fontSize = (isNaN(Number(v)) ? v : v + 'px'); }
        }
    };

    function sporeFeedStateFor(feed) {
        var key = feed.elementId + '::' + feed.id;
        if (!sporeFeedStates[key]) { sporeFeedStates[key] = {}; }
        return sporeFeedStates[key];
    }

    /* Actions that count something. An Activity Feed replay plays a rule's visuals again but
       never counts twice (counters already ignored replays). */
    var SPORE_FEED_COUNTING = {
        counter_increment: 1, counter_decrement: 1, counter_set: 1, counter_reset: 1, counter_adjust: 1,
        subathon_add: 1, train_add: 1, chart_add: 1, cup_drop: 1, list_add: 1, list_replace: 1, wheel_add_segment: 1
    };

    /* Of those, the ones that add to what is there. A live value rule runs them once per alert or
       message (or when the value changed), never because the overlay loaded. */
    var SPORE_FEED_ADDING = {
        counter_increment: 1, counter_decrement: 1, subathon_add: 1, train_add: 1, cup_drop: 1, list_add: 1, wheel_add_segment: 1
    };
    function sporeFeedAdds(action) {
        var id = action && action.target;
        if (id === 'counter_adjust') { return ['set', 'reset'].indexOf(String((action.options || {}).operation || '')) < 0; }
        return !!SPORE_FEED_ADDING[id];
    }
    function sporeFeedSets(action) {
        var id = action && action.target;
        return id === 'counter_set' || (id === 'counter_adjust' && String((action.options || {}).operation || '') === 'set');
    }

    /* Other actions whose result stays after the alert (a text put back, a block hidden again). */
    var SPORE_FEED_LASTING = {
        hide: 1, set_text: 1, set_src: 1, set_style: 1, set_transform: 1, set_value: 1, set_max: 1,
        set_qr_text: 1, stop_media: 1, frame_glow_off: 1, frame_color: 1, list_clear: 1, chart_clear: 1
    };

    /* Run every action of the feed, in order, with its own amount, text and optional "only if".
       An action with ``delay_ms`` starts that long after the previous one started (a rule's
       "then after"); actions without it run at once. ``only(action)``: which actions may run.
       ``skipped``: the alert was skipped before the rule's own delay was over. */
    function sporeFeedApply(feed, payload, valueKind, replay, only, skipped) {
        var el = sporeFeedElement(feed);
        if (!el) { return; }
        feed = SFC.upgradeFeed(feed);
        var item = sporeFeedItem(feed, payload, valueKind);
        var ctx = Object.assign({}, payload || {}, { alert_type: item.alert_type, tier: item.tier, value: item.value, text: item.text, username: item.username });
        var actions = feed.actions || [];
        var amountOpts = { source: function (action) { return sporeFeedSourceAmount(action, payload); } };
        /* The alert was skipped: what still had to come and lasts longer than the alert happens
           now (counting, putting a text back), the rest of it never. */
        function settle(from, run) {
            for (var j = from; j < actions.length; j++) {
                var action = actions[j] || {};
                if (action.target === 'show' && run && run.hid[el.id]) { run.back.push(el.id); continue; }
                if (action.target === 'set_src' && el.tagName !== 'IMG') { continue; }
                if (SPORE_FEED_COUNTING[action.target] || SPORE_FEED_LASTING[action.target]) { runOne(action); }
            }
        }
        function runOne(action) {
            if (only && !only(action)) { return; }
            var handler = sporeFeedTargets[action && action.target];
            if (!handler && action && action.target && el.getAttribute && el.getAttribute('data-spore-kit')) { handler = sporeKitAction; }
            if (!handler) { return; }
            if (replay && SPORE_FEED_COUNTING[action.target]) { return; }
            if (action.when && !SFC.runBool(action.when, ctx)) { return; }
            var amount = action.target === 'counter_adjust' ? item.value : SFC.actionAmount(action, item, amountOpts);
            var actItem = Object.assign({}, item, { value: amount });
            var own = SFC.actionText ? SFC.actionText(action, item, payload) : null;
            if (own != null) {
                actItem.text = own;
                actItem.custom_text = true;
                actItem.action_text = true;
            }
            if (action.target === 'set_text' && SFC.actionRich) { actItem.rich = own != null ? SFC.actionRich(action, item, payload) : item.rich; }
            try {
                handler(feed, el, actItem, payload, action.options || {}, action);
            } catch (err) {
                if (typeof console !== 'undefined') { console.error('[spore-studio] feed target error', err); }
            }
        }
        function step(k, waited) {
            if (k >= actions.length) { return; }
            var action = actions[k] || {};
            if (!waited && action.delay_ms != null && action.delay_ms !== '') {
                var wait = Math.max(0, Math.min(600000, sporeCoerceNumber(action.delay_ms, 0)));
                sporeStepLater(function () {
                    step(k, true);
                    if (typeof sporeApplyTransforms === 'function') { sporeApplyTransforms(); }
                }, wait, function (run) { settle(k, run); });
                return;
            }
            runOne(action);
            step(k + 1, false);
        }
        if (skipped) { settle(0, skipped); } else { step(0, false); }
    }

    /* Run one incoming payload through filters, fan-out, timing, and the target.
       ``eventName``: the event it came on (alert kind / tier checks only apply to alerts). */
    function sporeFeedFire(feed, payload, valueKind, replay, eventName, only) {
        if (!feed.enabled) { return; }
        var filters = feed.filters || {};
        var passes;
        if (valueKind) {
            passes = sporeFeedFilterPasses({ rules: filters.rules, match: filters.match },
                (payload && typeof payload === 'object') ? payload : { value: payload }, null);
        } else {
            passes = sporeFeedFilterPasses(filters, payload, sporeFeedStateFor(feed), eventName);
        }
        if (!passes) { return; }
        if (!valueKind && !replay) { sporeFillHeard(feed, payload); }

        var rows = SFC.splitRows(SFC.upgradeFeed(feed), payload, valueKind);
        var delay = sporeCoerceNumber(feed.timing && feed.timing.delay_ms, 0);
        rows.forEach(function (row) {
            if (row !== payload && sporeFamilies.has(payload)) { sporeMarkFamily(row, sporeFamilies.get(payload)); }
            var run = function () {
                sporeFeedApply(feed, row, valueKind, replay, only);
                if (typeof sporeApplyTransforms === 'function') { sporeApplyTransforms(); }
            };
            if (delay > 0) {
                sporeStepLater(run, delay, function (alertRun) { sporeFeedApply(feed, row, valueKind, replay, only, alertRun); });
            } else {
                run();
            }
        });
    }

    /* Read a live value rule's value and run its actions when there is something new.
       ``how``: 'load' (the overlay starts), 'event' (one of its events came), 'change' (what it
       reads changed), else a timed re-read. Showing skips an equal value. Adding runs once per
       alert or message, per event for other values, and not for no value or at the start. */
    var sporeFeedCounted = {};
    function sporeFeedRefreshValue(feed, how, replay) {
        var src = feed.source || {};
        var spec = src.value || {};
        var last = window.__sporeLastPayload || {};
        var sid = sporeEffectiveSourceId(spec);
        var from = sporeAmbientPayload(sid, src.refresh_on);
        /* A live value read from one kind of alert ("Alert type: Follow") keeps what it shows
           when another kind of alert arrives, and shows the block's own text until the first
           one: the rule doesn't run, instead of showing a fallback 0. */
        if ((sid.indexOf('alert.') === 0 || sid.indexOf('sub.') === 0) &&
                !sporeSpecPassesAlertFilters(spec, from)) { return; }
        /* Not known (yet), and nothing to show instead: what is on screen stays. */
        if (sporeIsSelfUpdating(sid) && sporeSelfValue(sid, spec) === undefined && (spec.fallback == null || spec.fallback === '')) { return; }
        /* The counter's saved number isn't read yet; the rule runs when it is. */
        if (sid.indexOf('counter.') === 0 && sporeCounterUnread(sid.slice(8))) { return; }
        var place = sporeRuntimePlace(spec);
        var person = place && place.people ? sporeDocs[place.path] : null;
        /* Nobody is known yet: the block keeps its own text. */
        if (place && place.people && !(person && person.read)) { return; }
        var value = sporeResolveSource(spec, from, last.ctx || {});
        var key = feed.elementId + '::' + feed.id;
        var enc = sporeFeedText(value);
        /* The same person again with another amount is news too. */
        if (person && person.doc && enc !== '') { enc = person.text; }
        var before = sporeFeedLastValue[key];
        if (person && !person.doc && before === undefined) { return; }
        var family = sporeSourceFamily(sid);
        var adds = false;
        if (enc !== '' && !replay && how !== 'load') {
            if (family && family !== 'pause') { adds = !sporeIsBlank(from) && sporeFeedCounted[key] !== from; }
            else { adds = how === 'event' || (before != null && before !== '' && before !== enc); }
        }
        if (!sporeIsBlank(from)) { sporeFeedCounted[key] = from; }
        sporeFeedLastValue[key] = enc;
        var actions = SFC.upgradeFeed(feed).actions || [];
        var shows = before !== enc || actions.some(function (a) { return a && a.target === 'timer_start'; });
        if (!shows && !(adds && actions.some(sporeFeedAdds))) { return; }
        var payload = sporeMarkFamily(Object.assign({}, person ? person.doc : from, { value: value }), sporeFamilies.get(from));
        sporeFeedFire(feed, payload, true, replay, '', function (action) {
            if (sporeFeedAdds(action)) { return adds; }
            return shows && !(enc === '' && sporeFeedSets(action));
        });
    }

    /* One of a live value rule's events came. */
    function sporeFeedValueEvent(feed, replay) {
        var place = sporeRuntimePlace((feed.source && feed.source.value) || {});
        if (place) { sporeLoadDoc(place.path, function () { sporeFeedRefreshValue(feed, 'event', replay); }); return; }
        sporeFeedRefreshValue(feed, 'event', replay);
    }

    function sporeFeedRefreshAllValues(how) {
        (window.__sporeFeeds || []).forEach(function (feed) {
            if (feed.source && feed.source.kind === 'value' && feed.enabled) {
                sporeFeedRefreshValue(feed, how);
            }
        });
    }

    /* Rules whose live value is this counter ("Another counter in this template") read it
       again whenever it changes. A rule that changes the counter it reads doesn't loop. */
    var sporeFeedCounterBusy = {};
    function sporeFeedRefreshCounterValues(counterId, how) {
        /* Before the rules are bound, each value rule reads its value when it binds. */
        if (!window.__sporeFeedsBound) { return; }
        var want = 'counter.' + counterId;
        (window.__sporeFeeds || []).forEach(function (feed) {
            if (!feed || !feed.enabled || !feed.source || feed.source.kind !== 'value') { return; }
            if (sporeEffectiveSourceId(feed.source.value || {}) !== want) { return; }
            var key = feed.elementId + '::' + feed.id;
            if (sporeFeedCounterBusy[key]) { return; }
            sporeFeedCounterBusy[key] = true;
            try {
                sporeFeedRefreshValue(feed, how);
            } finally {
                sporeFeedCounterBusy[key] = false;
            }
        });
    }

    /* A feed on both alert events ("automatic") listens to the one this overlay's alert
       system gets, so each alert runs it once: queued overlays play next_alert, instant
       overlays get instant_alert. */
    function sporeFeedEvents(events) {
        var list = (events || []).slice();
        var sys = window.__sporeAlertSystem;
        if ((sys === 'queue' || sys === 'instant') &&
                list.indexOf('instant_alert') >= 0 && list.indexOf('next_alert') >= 0) {
            var drop = sys === 'queue' ? 'instant_alert' : 'next_alert';
            list = list.filter(function (e) { return e !== drop; });
        }
        return list;
    }

    /* The alert event this overlay's boilerplate hands to its rules (sporeApplyBindings):
       queued overlays at the queue's dequeue, instant overlays on arrival and replays. */
    function sporeFeedHookedEvent() {
        if (!window.__sporeFeedAlertHook) { return ''; }
        return window.__sporeAlertSystem === 'instant' ? 'instant_alert' : 'next_alert';
    }

    /* Called by the generated sporeApplyBindings: run the rules on this alert. */
    function sporeFeedAlert(eventName, payload) {
        var hooked = sporeFeedHookedEvent();
        if (!hooked || eventName !== hooked) { return; }
        var data = sporeRemember(payload, hooked);
        var replay = sporeIsReplay(data);
        (window.__sporeFeeds || []).forEach(function (feed) {
            var src = (feed && feed.source) || {};
            var kind = src.kind || 'event';
            if (!feed || !feed.enabled || (kind !== 'event' && kind !== 'value')) { return; }
            if (sporeFeedEvents(kind === 'value' ? src.refresh_on : src.events).indexOf(hooked) < 0) { return; }
            try {
                if (kind === 'value') { sporeFeedValueEvent(feed, replay); return; }
                sporeFeedFire(feed, data, false, replay, hooked);
            } catch (err) {
                if (typeof console !== 'undefined') { console.error('[spore-studio] rule error', err); }
            }
        });
        sporeRefreshAllDataDisplays();
        if (!replay) {
            sporeTransformRules().forEach(function (rule) {
                var src = (rule && rule.source) || {};
                if (src.kind === 'event' && sporeFeedEvents(src.events).indexOf(hooked) >= 0) { sporeTransformNote(rule, data); }
            });
        }
        sporeApplyTransforms();
    }
    window.sporeFeedAlert = sporeFeedAlert;

    function sporeFeedOn(evName, feed) {
        socket.on(evName, function (data) {
            data = (data && typeof data === 'object') ? data : { value: data };
            if (sporeIsReplay(data)) { return; }
            sporeRemember(data, evName);
            sporeWithHops(sporeHopsAfter(data), function () { sporeFeedFire(feed, data, false, false, evName); });
        });
    }

    function sporeFeedBind(feed) {
        var src = feed.source || {};
        var hasSocket = typeof socket !== 'undefined' && socket && socket.on;
        var hooked = sporeFeedHookedEvent();
        if (src.kind === 'event' || src.kind === 'streamdeck') {
            if (!hasSocket) { return; }
            /* A Stream Deck key's rule listens to the event that key sends (compiled into
               source.events). */
            sporeFeedEvents(src.events).forEach(function (evName) {
                if (src.kind === 'event' && evName === hooked) { return; }
                sporeFeedOn(evName, feed);
            });
            if (src.kind === 'event' && (src.events || []).indexOf('timer_tick') >= 0) { sporeFeedTimer(feed); }
        } else if (src.kind === 'twitch_api') {
            if (!hasSocket || !src.requestId) { return; }
            socket.on('twitch-api-response', function (data) {
                if (!data || typeof data !== 'object' || data.requestId !== src.requestId) { return; }
                if (sporeTwitchNotReady(data)) { return; }
                sporeRemember(data, 'twitch-api-response');
                sporeFeedFire(feed, data, false, false, 'twitch-api-response');
            });
        } else if (src.kind === 'template_output') {
            if (!hasSocket) { return; }
            var want = src.template_output || {};
            socket.on('template_output', function (env) {
                env = env || {};
                if (want.event && env.event !== want.event) { return; }
                if (want.template && env.template && env.template !== want.template) { return; }
                var data = (env.data && typeof env.data === 'object') ? env.data : {};
                var match = want.match || {};
                var keys = Object.keys(match);
                for (var i = 0; i < keys.length; i++) {
                    if (String(sporeFeedGet(data, keys[i])) !== String(match[keys[i]])) { return; }
                }
                sporeRemember(data, 'template_output');
                sporeWithHops(sporeHopsAfter(data), function () { sporeFeedFire(feed, data, false, false, 'template_output'); });
            });
        } else if (src.kind === 'value') {
            if (hasSocket) {
                sporeFeedEvents(src.refresh_on).forEach(function (evName) {
                    if (evName === hooked) { return; }
                    socket.on(evName, function (data) {
                        sporeRemember(data, evName);
                        sporeFeedValueEvent(feed, sporeIsReplay(data));
                    });
                });
            }
            var ms = sporeCoerceNumber(src.refresh_ms, 0);
            if (ms > 0) {
                var place = sporeRuntimePlace(src.value || {});
                setInterval(function () {
                    /* The Database is read at most once a second; a new value refreshes the rule. */
                    if (place && Date.now() - ((sporeDocs[place.path] || {}).at || 0) >= 1000) { sporeLoadDoc(place.path); }
                    sporeFeedRefreshValue(feed, 'timer');
                }, Math.max(100, ms));
            }
            sporeFeedRefreshValue(feed, 'load');
        }
    }

    /* Twitch isn't signed in yet, so this is no answer: the request is sent again. */
    function sporeTwitchNotReady(data) {
        return !!data && data.success === false && /not initialized|authentication required/i.test(String(data.error || ''));
    }
    window.sporeTwitchNotReady = sporeTwitchNotReady;

    /* Every live value this overlay reads: of rules, their actions, data displays and transforms. */
    function sporeLiveSpecs() {
        var out = [];
        (window.__sporeFeeds || []).forEach(function (feed) {
            if (!feed || !feed.enabled) { return; }
            if (feed.source && feed.source.kind === 'value') { out.push(feed.source.value || {}); }
            (SFC.upgradeFeed(feed).actions || []).forEach(function (action) {
                if (action && action.amount === 'source') { out.push(sporeFeedLiveSpec(action)); }
            });
        });
        (window.__sporeDataDisplays || []).forEach(function (spec) { if (spec && !spec.feed) { out.push(spec.source || {}); } });
        sporeTransformRules().forEach(function (rule) {
            if (rule && rule.source && rule.source.kind === 'value') { out.push(rule.source.value || {}); }
        });
        return out;
    }

    /* Hear what those values are read from, also when no rule listens to it itself. */
    var sporeWatching = {};
    function sporeWatchLiveValues() {
        if (typeof socket === 'undefined' || !socket || !socket.on) { return; }
        function first(what) {
            if (sporeWatching[what]) { return false; }
            sporeWatching[what] = true;
            return true;
        }
        var families = {}, paths = {}, twitch = false;
        (window.__sporeFeeds || []).forEach(function (feed) {
            var src = (feed && feed.enabled && feed.source) || {};
            if (src.kind === 'event' && (src.events || []).indexOf('timer_tick') >= 0) { sporeWantSelf('state'); }
        });
        var uptime = false;
        sporeLiveSpecs().forEach(function (spec) {
            var sid = sporeEffectiveSourceId(spec);
            var place = sporeRuntimePlace(spec);
            if (sporeIsSelfUpdating(sid)) {
                if (sid.indexOf('variable.') === 0) { sporeWantSelf('vars', sid.slice(9)); }
                else if (sid === 'obs.muted') { if (spec.source_id) { sporeWantSelf('inputs', String(spec.source_id).trim()); } }
                else if (sid.indexOf('obs.') === 0 || sid === 'channel.is_live' || sid === 'channel.uptime') { sporeWantSelf('state'); }
                else { sporeWantSelf('names', sid.slice(8)); }
                uptime = uptime || sid === 'channel.uptime';
                return;
            }
            families[sporeSourceFamily(sid)] = true;
            if (place) { paths[place.path] = true; }
            if (sid.indexOf('twitch.') === 0) { twitch = true; }
        });
        sporeWatchSelf();
        if (uptime && first('uptime')) {
            setInterval(function () { if (sporeStream && sporeStream.live) { sporeValuesChanged(); } }, 1000);
        }
        var hooked = sporeFeedHookedEvent();
        Object.keys(SPORE_EVENT_FAMILY).forEach(function (ev) {
            if (!families[SPORE_EVENT_FAMILY[ev]] || ev === hooked || ev === 'instant_alert_replay' || !first(ev)) { return; }
            socket.on(ev, function (data) { if (!sporeIsReplay(data)) { sporeRemember(data, ev); } });
        });
        var docs = Object.keys(paths).filter(function (path) { return first('doc ' + path); });
        if (docs.length) {
            var load = function () { docs.forEach(function (path) { sporeLoadDoc(path); }); };
            load();
            socket.on('connect', load);
            setInterval(load, 15000);
            /* A new alert is in the statistics a second later. */
            var people = docs.filter(function (path) { return path.indexOf('statistics/') === 0; });
            if (people.length) {
                ['instant_alert', 'next_alert'].forEach(function (ev) {
                    socket.on(ev, function (data) {
                        if (!sporeIsReplay(data)) { setTimeout(function () { people.forEach(function (path) { sporeLoadDoc(path); }); }, 1500); }
                    });
                });
            }
        }
        if (twitch && first('twitch')) {
            socket.on('twitch-api-response', function (data) {
                if (!data || !data.requestId || sporeTwitchNotReady(data)) { return; }
                window.__sporeTwitchCache[data.requestId] = data;
                sporeValuesChanged();
            });
        }
    }

    /* ------------------------------------------------------------ what was there before
       An overlay that loads hears only new alerts. Lists with "Fill with the last ... when the
       overlay loads", and rules with "Use the last one when the overlay loads", run for the last
       stored alerts they fit: silently, without animation, and nothing that counts runs. */

    var sporeFillRan = {}, sporeFillIds = {}, sporeFillJobs = [];

    /* What a rule may do for an alert from before: show its text, picture or colors. */
    var SPORE_FILL_ACTIONS = { set_text: 1, set_src: 1, set_style: 1, set_qr_text: 1 };

    function sporeAlertIds(payload) {
        var p = payload && typeof payload === 'object' ? payload : {};
        return [p.alert_id, p.event_id].filter(Boolean).map(String);
    }

    function sporeFillHeard(feed, payload) {
        if (!sporeFillJobs.length) { return; }
        sporeFillRan[feed.elementId + '::' + feed.id] = true;
        sporeAlertIds(payload).forEach(function (id) { sporeFillIds[id] = true; });
    }

    /* The stored alerts a rule would have run on, newest first, at most `count`. */
    function sporeFillMatches(feed, alerts, count) {
        var out = [];
        for (var i = 0; i < alerts.length && out.length < count; i++) {
            if (sporeFeedFilterPasses(feed.filters || {}, alerts[i], null, 'instant_alert')) { out.push(alerts[i]); }
        }
        return out;
    }

    function sporeFillRun(feed, payload, only) {
        SFC.splitRows(SFC.upgradeFeed(feed), payload, false).forEach(function (row) {
            sporeFeedApply(feed, row, false, false, only, { hid: {}, back: [] });
        });
    }

    function sporeFillList(el, feeds, answers, clearedAt) {
        if (el._sporeFillOff) { return; }
        var found = [], count = sporeListFillCount(el);
        var life = (parseFloat(sporeAttr(el, 'data-spore-list-lifetime', '0')) || 0) * 1000;
        feeds.forEach(function (feed, n) {
            sporeFillMatches(feed, answers[n] || [], count).forEach(function (alert) { found.push({ feed: feed, alert: alert, at: Number(alert.timestamp) * 1000 || 0 }); });
        });
        found.sort(function (a, b) { return b.at - a.at; });
        found.slice(0, count).forEach(function (hit) {
            var age = Math.max(0, Date.now() - hit.at);
            if (hit.at <= clearedAt || (life > 0 && age >= life)) { return; }
            if (sporeAlertIds(hit.alert).some(function (id) { return sporeFillIds[id]; })) { return; }
            sporeFilling = { age: age };
            el._sporeFilled = (el._sporeFilled || []).concat(sporeAlertIds(hit.alert));
            try { sporeFillRun(hit.feed, hit.alert, function (action) { return action.target === 'list_add'; }); }
            finally { sporeFilling = null; }
        });
    }

    function sporeFillAsk(job) {
        if (job.done || job.busy) { return; }
        job.busy = true;
        var left = job.feeds.length + (job.list ? 1 : 0), failed = false, answers = [], clearedAt = 0;
        function got(bad) {
            failed = failed || bad;
            left -= 1;
            if (left) { return; }
            job.busy = false;
            if (failed) { return; }  /* asked again when the connection is back */
            job.done = true;
            if (job.list) { sporeFillList(job.el, job.feeds, answers, clearedAt); return; }
            var hit = sporeFillMatches(job.feeds[0], answers[0], 1)[0];
            if (hit && !sporeFillRan[job.feeds[0].elementId + '::' + job.feeds[0].id]) {
                sporeFillRun(job.feeds[0], hit, function (action) { return !!SPORE_FILL_ACTIONS[action.target]; });
                sporeApplyTransforms();
            }
        }
        job.feeds.forEach(function (feed, n) {
            var kinds = SFC.alertKinds(feed.filters || {});
            sporeDbGet('statistics/recent/' + (kinds.map(SFC.alertKind).join(',') || 'any') + '/200', function (rows, bad) {
                answers[n] = Array.isArray(rows) ? rows : [];
                got(bad);
            });
        });
        if (job.list) {
            sporeDbGet(sporeListPath(job.el), function (doc, bad) {
                clearedAt = (doc && Number(doc.cleared_at)) || 0;
                got(bad);
            });
        }
    }

    function sporeFillFromStored(feeds) {
        var lists = {};
        feeds.forEach(function (feed) {
            var src = (feed && feed.source) || {};
            if (!feed || !feed.enabled || (src.kind || 'event') !== 'event') { return; }
            if (!(src.events || []).some(function (ev) { return ev === 'instant_alert' || ev === 'next_alert'; })) { return; }
            var el = sporeFeedElement(feed);
            var does = function (ids) {
                return (SFC.upgradeFeed(feed).actions || []).some(function (action) { return action && ids[action.target]; });
            };
            if (el && el.getAttribute('data-spore-type') === 'list' && sporeListFillCount(el) && does({ list_add: 1 })) {
                (lists[el.id] = lists[el.id] || { el: el, list: true, feeds: [] }).feeds.push(feed);
            }
            if (el && src.fill_last && does(SPORE_FILL_ACTIONS)) { sporeFillJobs.push({ el: el, feeds: [feed] }); }
        });
        sporeFillJobs = sporeFillJobs.concat(Object.keys(lists).map(function (id) { return lists[id]; }));
        if (!sporeFillJobs.length || typeof socket === 'undefined' || !socket || !socket.on) { return; }
        sporeFillJobs.forEach(sporeFillAsk);
        socket.on('connect', function () { sporeFillJobs.forEach(sporeFillAsk); });
    }

    function sporeInitFeeds() {
        if (window.__sporeFeedsBound) { return; }
        window.__sporeFeedsBound = true;
        var feeds = window.__sporeFeeds || [];
        sporeWatchLiveValues();
        var usesStats = feeds.some(function (f) {
            var s = String((f.source && f.source.value && f.source.value.source) || '');
            return f.source && f.source.kind === 'value' && (s === 'stats' || s.indexOf('stats.') === 0);
        });
        if (usesStats && typeof sporeLoadStatsCache === 'function') {
            sporeLoadStatsCache();
            setInterval(sporeLoadStatsCache, 15000);
        }
        sporeListenLatePictures(feeds);
        feeds.forEach(sporeFeedBind);
        sporeFillFromStored(feeds);
        sporeRequestFeedState(feeds);
    }

    /* Feeds only hear events as they happen. For sources that can replay their current
       state, ask once on load (and after a reconnect) so a refreshed overlay is not blank. */
    var SPORE_STATE_REQUESTS = {
        giveaway_: 'giveaway_request_state',
        steam_: 'get_steam_data',
        twitch_goal_: 'twitch_goal_request_state'
    };

    function sporeRequestFeedState(feeds) {
        if (typeof socket === 'undefined' || !socket || !socket.emit) { return; }
        var wanted = {};
        feeds.forEach(function (feed) {
            if (!feed || !feed.enabled || !feed.source || feed.source.kind !== 'event') { return; }
            (feed.source.events || []).forEach(function (ev) {
                Object.keys(SPORE_STATE_REQUESTS).forEach(function (prefix) {
                    if (String(ev).indexOf(prefix) === 0) { wanted[SPORE_STATE_REQUESTS[prefix]] = true; }
                });
            });
        });
        Object.keys(wanted).forEach(function (request) {
            var ask = function () { socket.emit(request, {}); };
            ask();
            if (socket.on) { socket.on('connect', ask); }
        });
    }

    function sporeTransformOriginCss(origin) {
        var map = {
            center: 'center center',
            'top left': 'left top',
            'top center': 'center top',
            'top right': 'right top',
            'center left': 'left center',
            'center right': 'right center',
            'bottom left': 'left bottom',
            'bottom center': 'center bottom',
            'bottom right': 'right bottom'
        };
        return map[origin] || 'center center';
    }

    function sporeMapTransform(value, rule) {
        var n = sporeCoerceNumber(value, rule.in_min);
        var inMin = sporeCoerceNumber(rule.in_min, 0);
        var inMax = sporeCoerceNumber(rule.in_max, 100);
        var outMin = sporeCoerceNumber(rule.out_min, 0);
        var outMax = sporeCoerceNumber(rule.out_max, 1);
        var t = (inMax === inMin) ? 0 : (n - inMin) / (inMax - inMin);
        if (t < 0) { t = 0; }
        if (t > 1) { t = 1; }
        return outMin + t * (outMax - outMin);
    }

    function sporeFirstNumber(data, preferredKey) {
        if (typeof data === 'number' && !isNaN(data)) { return data; }
        if (data == null || typeof data !== 'object') {
            var direct = Number(data);
            return isNaN(direct) ? null : direct;
        }
        var keys = [];
        if (preferredKey) { keys.push(preferredKey); }
        ['value', 'amount', 'count', 'delta', 'goal', 'max'].forEach(function (key) {
            if (keys.indexOf(key) < 0) { keys.push(key); }
        });
        var i;
        for (i = 0; i < keys.length; i++) {
            if (data[keys[i]] == null || data[keys[i]] === '') { continue; }
            var num = Number(data[keys[i]]);
            if (!isNaN(num)) { return num; }
        }
        return null;
    }

    /* The number a transform rule takes from an event. */
    function sporeTransformNote(rule, data) {
        var num = (!rule.value_field && data && data.alert_type) ? Number(SFC.ownNumber(data) || NaN) : sporeFirstNumber(data, rule.value_field);
        if (num != null && !isNaN(num)) { rule._lastNumber = num; }
    }

    function sporeTransformRules() {
        var table = window.__sporeTransforms || {};
        var rules = (table.canvas || []).slice();
        Object.keys(table.elements || {}).forEach(function (id) { rules = rules.concat(table.elements[id] || []); });
        return rules;
    }

    function sporeResolveTransformInput(rule) {
        var src = rule.source || {};
        if (src.kind === 'event' || src.kind === 'template_output') {
            if (rule._lastNumber == null) {
                var remembered = src.value && src.value.fallback;
                return remembered != null && remembered !== '' ? remembered : rule.in_min;
            }
            return rule._lastNumber;
        }
        var spec = src.value || {};
        var last = window.__sporeLastPayload || {};
        var resolved = sporeResolveSource(spec, sporeAmbientPayload(sporeEffectiveSourceId(spec), src.refresh_on), last.ctx || {});
        if (resolved == null || resolved === '') {
            if (spec.fallback != null && spec.fallback !== '') { return spec.fallback; }
            return rule.in_min;
        }
        return resolved;
    }

    function sporeComposeTransform(rules) {
        var acc = {
            translate_x: 0,
            translate_y: 0,
            rotate: 0,
            skew_x: 0,
            skew_y: 0,
            scale: 1,
            origin: 'center'
        };
        var any = false;
        (rules || []).forEach(function (rule) {
            if (!rule || rule.enabled === false) { return; }
            var prop = rule.property || 'scale';
            if (!Object.prototype.hasOwnProperty.call(acc, prop)) { return; }
            acc[prop] = sporeMapTransform(sporeResolveTransformInput(rule), rule);
            if (rule.origin) { acc.origin = rule.origin; }
            any = true;
        });
        if (!any) { return null; }
        var parts = [];
        if (acc.translate_x || acc.translate_y) {
            parts.push('translate(' + acc.translate_x + 'px, ' + acc.translate_y + 'px)');
        }
        if (acc.rotate) { parts.push('rotate(' + acc.rotate + 'deg)'); }
        if (acc.skew_x || acc.skew_y) {
            parts.push('skew(' + acc.skew_x + 'deg, ' + acc.skew_y + 'deg)');
        }
        if (acc.scale !== 1) { parts.push('scale(' + acc.scale + ')'); }
        return {
            transform: parts.join(' '),
            origin: sporeTransformOriginCss(acc.origin)
        };
    }

    function sporeWriteTransform(el, composed) {
        if (!el) { return; }
        if (!composed) {
            if (el.getAttribute('data-spore-transform-owned') === '1') {
                el.style.transformOrigin = '';
                sporeSetOwnTransform(el, '');
                el.removeAttribute('data-spore-transform-owned');
            }
            return;
        }
        el.setAttribute('data-spore-transform-owned', '1');
        sporeSetOwnTransform(el, composed.transform, composed.origin);
        el.style.transformOrigin = composed.origin;
    }

    function sporeApplyTransforms() {
        var table = window.__sporeTransforms;
        if (!table) { return; }
        sporeWriteTransform(
            document.getElementById('sporeRoot'),
            sporeComposeTransform(table.canvas || [])
        );
        var elements = table.elements || {};
        Object.keys(elements).forEach(function (id) {
            sporeWriteTransform(document.getElementById(id), sporeComposeTransform(elements[id]));
        });
    }

    function sporeTransformUsesStats(rule) {
        var src = (rule && rule.source) || {};
        var spec = src.value || {};
        var sid = String(spec.source || '');
        return src.kind === 'value' && (sid === 'stats' || sid.indexOf('stats.') === 0);
    }

    function sporeBindTransformRule(rule) {
        var src = rule.source || {};
        var hasSocket = typeof socket !== 'undefined' && socket && socket.on;
        if (!hasSocket) { return; }
        var hooked = sporeFeedHookedEvent();
        if (src.kind === 'event') {
            sporeFeedEvents(src.events).forEach(function (evName) {
                if (evName === hooked) { return; }
                socket.on(evName, function (data) {
                    data = (data && typeof data === 'object') ? data : { value: data };
                    if (sporeIsReplay(data)) { return; }
                    sporeTransformNote(rule, data);
                    sporeRemember(data, evName);
                    sporeApplyTransforms();
                });
            });
            return;
        }
        if (src.kind === 'template_output') {
            var want = src.template_output || {};
            socket.on('template_output', function (env) {
                env = env || {};
                if (want.event && env.event !== want.event) { return; }
                if (want.template && env.template && env.template !== want.template) { return; }
                var data = (env.data && typeof env.data === 'object') ? env.data : {};
                var match = want.match || {};
                var keys = Object.keys(match);
                var i;
                for (i = 0; i < keys.length; i++) {
                    if (String(data[keys[i]]) !== String(match[keys[i]])) { return; }
                }
                sporeTransformNote(rule, data);
                sporeRemember(data, 'template_output');
                sporeApplyTransforms();
            });
            return;
        }
        sporeFeedEvents(src.refresh_on).forEach(function (evName) {
            if (evName === hooked) { return; }
            socket.on(evName, function (data) {
                sporeRemember(data, evName);
                sporeApplyTransforms();
            });
        });
        var ms = sporeCoerceNumber(src.refresh_ms, 0);
        if (ms > 0) {
            setInterval(function () { sporeApplyTransforms(); }, Math.max(100, ms));
        }
    }

    function sporeInitTransforms() {
        if (window.__sporeTransformsBound) { return; }
        window.__sporeTransformsBound = true;
        var rules = sporeTransformRules();
        var usesStats = rules.some(sporeTransformUsesStats);
        if (usesStats && typeof sporeLoadStatsCache === 'function') {
            sporeLoadStatsCache();
            if (!window.__sporeStatsPoll) {
                window.__sporeStatsPoll = setInterval(sporeLoadStatsCache, 15000);
            }
        }
        sporeWatchLiveValues();
        rules.forEach(sporeBindTransformRule);
        sporeApplyTransforms();
    }

    window.sporeListAdd = sporeListAdd;
    window.sporeListClear = sporeListClear;
    window.sporeWheelSpin = sporeWheelSpin;
    window.sporeInitWidgets = sporeInitWidgets;
    window.sporeSoundShown = sporeSoundShown;
    window.sporeSoundHidden = sporeSoundHidden;
    window.sporeFadeVideosOut = sporeFadeVideosOut;
    window.sporeWaitForClick = sporeWaitForClick;
    window.sporeInitFeeds = sporeInitFeeds;
    window.sporeApplyTransforms = sporeApplyTransforms;
    window.sporeInitTransforms = sporeInitTransforms;
    window.sporeFeedFilterPasses = sporeFeedFilterPasses;
    window.sporeFeedRender = sporeFeedRender;
    window.sporeFeedItem = sporeFeedItem;
    window.sporeFeedFire = sporeFeedFire;
    window.sporeEmitOutput = sporeEmitOutput;
    window.sporePaintQr = sporePaintQr;
    window.sporePaintGamePanel = sporePaintGamePanel;
    window.sporeGamePanelSet = sporeGamePanelSet;
    window.sporeGamePanelUpdate = sporeGamePanelUpdate;

    window.sporePatchSetText = sporePatchSetText;
    window.sporeInitClocks = sporeInitClocks;
    window.sporeInitTimers = sporeInitTimers;
    window.sporeTimerStart = sporeTimerStart;
    window.sporeTimerPause = sporeTimerPause;
    window.sporeTimerReset = sporeTimerReset;
})();
