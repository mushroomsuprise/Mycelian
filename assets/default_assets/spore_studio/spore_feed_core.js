/* Spore Studio data feed core: the formula language and the pure feed helpers.
 *
 * Shared by the Spore Studio editor (loaded with a <script> tag) and every overlay
 * (spore_data_codegen.load_data_runtime_js puts it in front of the data runtime), so the
 * editor's test panel and the live overlay compute exactly the same thing.
 * No DOM, no eval / Function: formulas are parsed into a small tree and walked.
 *
 * Formula language (see help: Spore Studio > Data feeds):
 *   {gift_qty} * 60 * pick({tier}, 1:1, 2:2, 3:5)
 *   numbers, "text", {field} or {nested.field}, + - * / % ( ), x × ÷,
 *   = == != <> > >= < <=, and / or / not, true / false,
 *   round(x[,d]) floor ceil abs min max clamp(x,lo,hi) random(a,b) randomf(a,b)
 *   pick(x, key:value, ..., else:value) if(cond, a, b) number(x[,default]) len(x)
 * A missing field is 0 in math and "" in text. Dividing by zero gives 0.
 */
(function (root) {
    'use strict';

    /* ------------------------------------------------------------ payload helpers */

    function get(obj, path) {
        if (obj == null || path == null || path === '') { return undefined; }
        if (typeof obj === 'object' && Object.prototype.hasOwnProperty.call(obj, path)) {
            return obj[path];
        }
        var parts = String(path).split('.');
        var cur = obj;
        for (var i = 0; i < parts.length; i++) {
            if (cur == null) { return undefined; }
            cur = cur[parts[i]];
        }
        return cur;
    }

    /* What one entry of a list is called: a waiting viewer, a poll option or a song is an
       object, and a text shows its name. '' for an entry without one. */
    var NAME_KEYS = ['name', 'username', 'title', 'label', 'question', 'text'];
    function entryName(entry) {
        if (entry == null) { return ''; }
        if (typeof entry !== 'object') { return String(entry); }
        for (var i = 0; i < NAME_KEYS.length; i++) {
            var v = entry[NAME_KEYS[i]];
            if (v != null && v !== '' && typeof v !== 'object') { return String(v); }
        }
        return '';
    }

    function entryText(entry) { return entryName(entry) || text(entry); }

    function text(raw) {
        if (raw == null) { return ''; }
        if (Array.isArray(raw) && raw.every(function (v) { return v == null || typeof v !== 'object' || entryName(v) !== ''; })) {
            return raw.map(entryName).join(', ');
        }
        if (typeof raw === 'object') {
            try { return JSON.stringify(raw); } catch (e) { return String(raw); }
        }
        return String(raw);
    }

    function list(value) {
        return String(value == null ? '' : value).split(/[\n,]+/).map(function (s) {
            return s.trim().toLowerCase();
        }).filter(function (s) { return s !== ''; });
    }

    /* Live alerts name some kinds differently from the editor's alert kinds
       (Twitch cheers arrive as "cheer", Kick Kicks as "bits", redeems as "points"). */
    var ALERT_ALIASES = {
        cheer: 'bit', bits: 'bit', bits_use: 'bit', points: 'point', channel_points: 'point',
        hype_train_start: 'hype_train', hype_train_progress: 'hype_train', hype_train_end: 'hype_train',
        hype_train_level: 'hype_train',
        tip: 'donation', subscription: 'sub', gift_sub: 'giftsub', giftsubs: 'giftsub', follower: 'follow'
    };

    function alertKind(name) {
        var raw = String(name == null ? '' : name).trim().toLowerCase();
        return ALERT_ALIASES[raw] || raw;
    }

    function alertType(payload) {
        if (!payload || typeof payload !== 'object') { return ''; }
        return alertKind(payload.alert_type || payload.alerttype || payload.type || '');
    }

    /* The alert kinds a filter accepts ([] = any): alert_types, else the single alert_type. */
    function alertKinds(filters) {
        var out = [];
        (Array.isArray(filters.alert_types) ? filters.alert_types : []).forEach(function (t) {
            var k = String(t == null ? '' : t).trim().toLowerCase();
            if (k && k !== 'any' && out.indexOf(k) < 0) { out.push(k); }
        });
        var at = String(filters.alert_type == null ? '' : filters.alert_type).trim().toLowerCase();
        if (at && at !== 'any' && out.indexOf(at) < 0) { out.push(at); }
        return out;
    }

    function normalizeSubTier(tier) {
        if (tier == null || tier === '') { return null; }
        var n = Number(tier);
        if (!isNaN(n)) {
            if (n >= 1000) { return Math.floor(n / 1000); }
            if (n >= 1 && n <= 3) { return n; }
        }
        var s = String(tier).toLowerCase();
        if (s === '1000' || s === 'prime') { return 1; }
        if (s === '2000') { return 2; }
        if (s === '3000') { return 3; }
        return isNaN(n) ? null : n;
    }

    /* The alert events. A rule's alert kind and tier checks only apply to these. */
    var ALERT_EVENTS = { next_alert: 1, instant_alert: 1 };

    /* Is this an alert? With the event's name, only next_alert / instant_alert are; without
       it (the editor's test panel), a payload that names an alert kind or a sub tier is. A rule
       on both an alert and, say, Giveaway winner checks "Alert type: Raid" on the alerts only. */
    function isAlertPayload(payload, eventName) {
        if (eventName) { return !!ALERT_EVENTS[eventName]; }
        if (!payload || typeof payload !== 'object') { return false; }
        return !!(payload.alert_type || payload.alerttype || payload.type) ||
            (payload.tier != null && payload.tier !== '');
    }

    function tierMatches(filterTier, payloadTier) {
        var f = filterTier == null || filterTier === '' ? 'any' : String(filterTier);
        if (f === 'any') { return true; }
        var want = normalizeSubTier(f);
        var got = normalizeSubTier(payloadTier);
        if (want == null) { return true; }
        if (got == null) { return false; }
        return want === got;
    }

    /* ------------------------------------------------------------ filters */

    /* A check on the alert kind or the sub tier compares what they mean: a Twitch cheer is
       "bit", and tier "1000" is 1. */
    function sameWords(r, value) {
        if (r.field === 'alert_type') { return alertKind(value); }
        var tier = normalizeSubTier(value);
        return tier == null ? value : tier;
    }

    function rule(r, payload) {
        var raw = get(payload, r.field);
        var op = r.op || 'eq';
        var want = r.value == null ? '' : String(r.value);
        if ((r.field === 'alert_type' || r.field === 'tier') && raw != null && raw !== '' && typeof raw !== 'object') {
            raw = sameWords(r, raw);
            want = op === 'regex' ? want : want.split(/([\n,]+)/).map(function (part, i) {
                return i % 2 || part.trim() === '' ? part : String(sameWords(r, part));
            }).join('');
        }
        var got = text(raw);
        var gl = got.toLowerCase();
        var wl = want.toLowerCase();
        var gn = Number(raw);
        var wn = Number(want);
        var numeric = got !== '' && want !== '' && !isNaN(gn) && !isNaN(wn);
        var isEmpty = raw == null || got === '' || (Array.isArray(raw) && raw.length === 0);
        var parts;
        switch (op) {
            case 'eq': return numeric ? gn === wn : gl === wl;
            case 'ne': return numeric ? gn !== wn : gl !== wl;
            case 'contains':
                if (Array.isArray(raw)) {
                    return raw.some(function (x) { return entryText(x).toLowerCase() === wl; });
                }
                return gl.indexOf(wl) >= 0;
            case 'not_contains':
                if (Array.isArray(raw)) {
                    return !raw.some(function (x) { return entryText(x).toLowerCase() === wl; });
                }
                return gl.indexOf(wl) < 0;
            case 'starts_with': return gl.indexOf(wl) === 0;
            case 'ends_with': return wl === '' || gl.slice(-wl.length) === wl;
            case 'regex':
                try { return new RegExp(want, 'i').test(got); } catch (e) { return false; }
            case 'gt': return !isNaN(gn) && !isNaN(wn) && got !== '' && gn > wn;
            case 'gte': return !isNaN(gn) && !isNaN(wn) && got !== '' && gn >= wn;
            case 'lt': return !isNaN(gn) && !isNaN(wn) && got !== '' && gn < wn;
            case 'lte': return !isNaN(gn) && !isNaN(wn) && got !== '' && gn <= wn;
            case 'between':
                parts = want.split(',');
                if (parts.length < 2 || got === '' || isNaN(gn)) { return false; }
                return gn >= Math.min(Number(parts[0]), Number(parts[1])) && gn <= Math.max(Number(parts[0]), Number(parts[1]));
            case 'in_list': return list(want).indexOf(gl) >= 0;
            case 'not_in_list': return list(want).indexOf(gl) < 0;
            case 'empty': return isEmpty;
            case 'not_empty': return !isEmpty;
        }
        return true;
    }

    /* How a check's operator reads: data_feed_registry.FILTER_OPERATORS labels, the words the
       rule window's check dropdown and summaries use ("Worked is yes"). */
    var OP_LABELS = {
        eq: 'is', ne: 'is not', contains: 'contains', not_contains: 'does not contain',
        starts_with: 'starts with', ends_with: 'ends with', regex: 'matches the pattern',
        gt: 'is greater than', gte: 'is at least', lt: 'is less than', lte: 'is at most',
        between: 'is between', in_list: 'is one of', not_in_list: 'is not one of',
        empty: 'is empty', not_empty: 'is not empty'
    };
    var OP_NO_VALUE = { empty: 1, not_empty: 1 };

    /* Why a payload passes or not, one line per check (for the editor's test panel).
       ``eventName`` (optional): the event it came on; see isAlertPayload. */
    function filterReport(filters, payload, eventName) {
        filters = filters || {};
        payload = payload || {};
        var out = [];
        var alert = isAlertPayload(payload, eventName);
        var kinds = alert ? alertKinds(filters) : [];
        if (kinds.length) {
            out.push({ ok: kinds.indexOf(alertType(payload)) >= 0, check: 'alert type is ' + kinds.join(' or '),
                       got: alertType(payload) });
        }
        var tier = alert ? filters.tier : '';
        if (tier && String(tier) !== 'any') {
            out.push({ ok: tierMatches(tier, payload.tier), check: 'tier is ' + tier });
        }
        (filters.rules || []).forEach(function (r) {
            var op = r.op || 'eq';
            var words = OP_LABELS[op] || op;
            var check = r.field + ' ' + words + (OP_NO_VALUE[op] ? '' : ' ' + (r.value == null ? '' : r.value));
            out.push({ ok: rule(r, payload), check: check, got: text(get(payload, r.field)), rule: true });
        });
        var who = String(payload.username != null ? payload.username : '').toLowerCase();
        var allow = list(filters.users_allow);
        if (allow.length) { out.push({ ok: allow.indexOf(who) >= 0, check: 'user is allowed' }); }
        var block = list(filters.users_block);
        if (block.length) { out.push({ ok: block.indexOf(who) < 0, check: 'user is not blocked' }); }
        return out;
    }

    /* What "Ignore repeats" compares: the event without what is new every time it is sent (its
       ids, its time, its place in the alert queue and the picture picked for it). */
    var REPEAT_IGNORES = {
        event_id: 1, timestamp: 1, alert_id: 1, queue_seq: 1, queue_holders: 1, redemption_id: 1,
        message_id: 1, twmsgid: 1, images: 1, alert_media: 1, gif_dir: 1, gif_name: 1
    };
    function repeatKey(payload) {
        var out = {};
        Object.keys(payload).forEach(function (k) {
            if (REPEAT_IGNORES[k] || (k === 'id' && payload.type === 'chat')) { return; }
            out[k] = payload[k];
        });
        return text(out);
    }

    /* Shared filter check. ``state`` carries rate-limit memory for one feed. ``eventName``
       (optional): the event the payload came on. Alert kind and tier checks only apply to
       alerts (isAlertPayload); other events of the same rule pass them. */
    function filterPasses(filters, payload, state, eventName) {
        filters = filters || {};
        payload = payload || {};
        if (isAlertPayload(payload, eventName)) {
            var kinds = alertKinds(filters);
            if (kinds.length && kinds.indexOf(alertType(payload)) < 0) { return false; }
            var tier = filters.tier;
            if (tier && String(tier) !== 'any' && !tierMatches(tier, payload.tier)) { return false; }
        }

        var rules = filters.rules || [];
        if (rules.length) {
            var anyMode = filters.match === 'any';
            var ok = !anyMode;
            for (var i = 0; i < rules.length; i++) {
                var hit = rule(rules[i], payload);
                if (anyMode && hit) { ok = true; break; }
                if (!anyMode && !hit) { ok = false; break; }
            }
            if (!ok) { return false; }
        }

        var who = String(payload.username != null ? payload.username : '').toLowerCase();
        var allow = list(filters.users_allow);
        if (allow.length && allow.indexOf(who) < 0) { return false; }
        var block = list(filters.users_block);
        if (block.length && block.indexOf(who) >= 0) { return false; }

        if (!state) { return true; }
        var now = Date.now();
        if (filters.skip_first > 0 && (state.seen || 0) < filters.skip_first) {
            state.seen = (state.seen || 0) + 1;
            return false;
        }
        if (filters.cooldown_ms > 0 && state.last && now - state.last < filters.cooldown_ms) { return false; }
        if (filters.max_per_minute > 0) {
            state.stamps = (state.stamps || []).filter(function (t) { return now - t < 60000; });
            if (state.stamps.length >= filters.max_per_minute) { return false; }
        }
        if (filters.dedupe_ms > 0) {
            var key = repeatKey(payload);
            state.recent = state.recent || {};
            Object.keys(state.recent).forEach(function (k) {
                if (now - state.recent[k] >= filters.dedupe_ms) { delete state.recent[k]; }
            });
            if (state.recent[key] && now - state.recent[key] < filters.dedupe_ms) { return false; }
            state.recent[key] = now;
        }
        state.last = now;
        if (filters.max_per_minute > 0) { state.stamps.push(now); }
        return true;
    }

    /* ------------------------------------------------------------ text templates */

    function mod(value, m) {
        var cut = m.indexOf(':');
        var name = (cut >= 0 ? m.slice(0, cut) : m).trim().toLowerCase();
        var arg = cut >= 0 ? m.slice(cut + 1) : '';
        if (Array.isArray(value)) {
            if (name === 'join') { return value.map(entryText).join(arg === '' ? ', ' : arg); }
            if (name === 'count') { return String(value.length); }
            value = text(value);
        }
        var n = Number(value);
        var isNum = value !== '' && value != null && !isNaN(n);
        var s = value == null ? '' : String(value);
        switch (name) {
            case 'number': return isNum ? n.toLocaleString('en-US') : s;
            case 'int': return isNum ? String(Math.round(n)) : s;
            case 'decimals': return isNum ? n.toFixed(Math.max(0, parseInt(arg, 10) || 0)) : s;
            case 'percent': return isNum ? (Math.round(n * 1000) / 10) + '%' : s;
            case 'compact':
                if (!isNum) { return s; }
                var abs = Math.abs(n);
                if (abs >= 1e9) { return (n / 1e9).toFixed(1).replace(/\.0$/, '') + 'B'; }
                if (abs >= 1e6) { return (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M'; }
                if (abs >= 1e3) { return (n / 1e3).toFixed(1).replace(/\.0$/, '') + 'K'; }
                return String(n);
            case 'duration':
                /* Seconds as m:ss, or h:mm:ss from an hour up (10800 -> 3:00:00). */
                if (!isNum) { return s; }
                var total = Math.max(0, Math.floor(n));
                var hrs = Math.floor(total / 3600);
                var m = Math.floor((total % 3600) / 60);
                var sec = total % 60;
                var mm = hrs > 0 ? (m < 10 ? '0' : '') + m : String(m);
                return (hrs > 0 ? hrs + ':' : '') + mm + ':' + (sec < 10 ? '0' : '') + sec;
            case 'ordinal':
                if (!isNum) { return s; }
                var k = Math.abs(Math.round(n)) % 100;
                var d = k % 10;
                var suf = (k >= 11 && k <= 13) ? 'th' : (d === 1 ? 'st' : d === 2 ? 'nd' : d === 3 ? 'rd' : 'th');
                return Math.round(n) + suf;
            case 'upper': return s.toUpperCase();
            case 'lower': return s.toLowerCase();
            case 'title':
                return s.toLowerCase().replace(/(^|\s)(\S)/g, function (all, a, b) { return a + b.toUpperCase(); });
            case 'trim': return s.trim();
            case 'truncate':
                var len = parseInt(arg, 10);
                return (len > 0 && s.length > len) ? s.slice(0, Math.max(0, len - 1)) + '…' : s;
            case 'default': return s === '' ? arg : s;
            case 'join': return s;
            case 'count': return s === '' ? '0' : String(s.split(',').length);
            case 'plural':
                var forms = arg.split(',');
                var one = (forms[0] || '').trim();
                var many = (forms.length > 1 ? forms[1] : one + 's').trim();
                return isNum ? (n.toLocaleString('en-US') + ' ' + (Math.abs(n) === 1 ? one : many)) : s;
        }
        return s;
    }

    /* ``marked``: event values come out with their < and & marked, so richHtml() can tell them from
       the tags the user typed. */
    function render(template, data, marked) {
        return String(template == null ? '' : template).replace(
            /\{([^{}|]+)((?:\|[^{}|]*)*)\}/g,
            function (all, field, mods) {
                var raw = get(data, field.trim());
                var value = raw == null ? '' : (typeof raw === 'object' && !Array.isArray(raw) ? text(raw) : raw);
                if (marked) { value = Array.isArray(value) ? value.map(markValue) : typeof value === 'string' ? markValue(value) : value; }
                if (mods) {
                    mods.split('|').slice(1).forEach(function (m) {
                        if (m !== '') { value = mod(value, m); }
                    });
                }
                if (Array.isArray(value)) { value = text(value); }
                return value == null ? '' : String(value);
            }
        );
    }

    /* ------------------------------------------------------------ text with formatting */

    /* Typed text may hold a few formatting tags; everything else in it shows as typed. The server
       does the same when the page loads (Python: modules/spore_studio/text_format.py): keep the two
       alike. */
    var TEXT_TAGS = { b: 1, i: 1, u: 1, s: 1, strong: 1, em: 1, small: 1, big: 1, sub: 1, sup: 1, span: 1 };
    var TEXT_STYLES = {
        color: 1, 'background-color': 1, background: 1, opacity: 1, 'font-size': 1, 'font-weight': 1, 'font-style': 1,
        'font-family': 1, 'font-variant': 1, 'letter-spacing': 1, 'word-spacing': 1, 'line-height': 1, 'text-decoration': 1,
        'text-transform': 1, 'text-shadow': 1, 'vertical-align': 1, 'white-space': 1, padding: 1, 'border-radius': 1
    };
    var TEXT_TAG_RE = /<(\/?)([a-z]+)((?:\s+style\s*=\s*(?:"[^"<>]*"|'[^'<>]*'))?)\s*(\/?)>/gi;
    var MARK_LT = '\uE000';
    var MARK_AMP = '\uE001';

    function markValue(value) {
        return text(value).replace(/</g, MARK_LT).replace(/&/g, MARK_AMP);
    }

    function escapeHtml(value) {
        return String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    /* A span's style when it only sets how text looks, '' when there is none, null when it may not be used. */
    function textStyle(attribute) {
        if (!attribute) { return ''; }
        var css = attribute.replace(/^\s+style\s*=\s*/i, '').slice(1, -1);
        var out = [];
        var parts = css.split(';');
        for (var i = 0; i < parts.length; i++) {
            if (!parts[i].trim()) { continue; }
            var cut = parts[i].indexOf(':');
            var name = parts[i].slice(0, Math.max(0, cut)).trim().toLowerCase();
            var value = parts[i].slice(cut + 1).trim();
            if (TEXT_STYLES[name] !== 1 || !/^[\w\s#%.,()+\-'"!]+$/.test(value)) { return null; }
            if (/(?:url|image|image-set|expression|element|attr)\s*\(/i.test(value)) { return null; }
            out.push(name + ': ' + value);
        }
        return out.join('; ');
    }

    function formatText(value) {
        var src = String(value == null ? '' : value);
        var out = [];     /* pieces of HTML */
        var open = [];    /* {tag, at, typed}: tags waiting for their end */
        var last = 0;
        src.replace(TEXT_TAG_RE, function (typed, slash, name, attribute, self, at) {
            var tag = name.toLowerCase();
            out.push(escapeHtml(src.slice(last, at)));
            last = at + typed.length;
            if (tag === 'br' && !slash && !attribute) { out.push('<br>'); return typed; }
            if (TEXT_TAGS[tag] !== 1 || self || (attribute && (slash || tag !== 'span'))) { out.push(escapeHtml(typed)); return typed; }
            if (!slash) {
                var style = textStyle(attribute);
                if (style === null) { out.push(escapeHtml(typed)); return typed; }
                open.push(tag);
                out.push('<' + tag + (style ? ' style="' + escapeHtml(style) + '"' : '') + '>');
                return typed;
            }
            if (open.lastIndexOf(tag) < 0) { out.push(escapeHtml(typed)); return typed; }
            for (;;) {  /* tags opened inside this one end with it */
                var inner = open.pop();
                out.push('</' + inner + '>');
                if (inner === tag) { break; }
            }
            return typed;
        });
        out.push(escapeHtml(src.slice(last)));
        while (open.length) { out.push('</' + open.pop() + '>'); }
        return out.join('');
    }

    /* HTML for a text whose event values were marked (item.rich, actionRich). */
    function richHtml(rich) {
        return formatText(rich).split(MARK_LT).join('&lt;').split(MARK_AMP).join('&amp;');
    }

    /* ------------------------------------------------------------ formula language */

    var FUNCTIONS = {
        round: [1, 2], floor: [1, 1], ceil: [1, 1], abs: [1, 1], min: [1, 99], max: [1, 99],
        clamp: [3, 3], random: [2, 2], randomf: [2, 2], pick: [1, 99], 'if': [3, 3],
        number: [1, 2], len: [1, 1]
    };
    var WORDS = { and: 1, or: 1, not: 1, 'true': 1, 'false': 1, 'else': 1 };

    function FormulaError(message, pos) {
        this.message = message;
        this.pos = pos;
    }

    function tokenize(src) {
        var s = String(src == null ? '' : src);
        var toks = [];
        var i = 0;
        while (i < s.length) {
            var c = s.charAt(i);
            if (/\s/.test(c)) { i++; continue; }
            var start = i;
            if (/[0-9.]/.test(c)) {
                var m = /^(\d+\.?\d*|\.\d+)/.exec(s.slice(i));
                if (!m) { throw new FormulaError('This number isn\'t valid.', i); }
                toks.push({ t: 'num', v: Number(m[1]), p: start, e: i + m[1].length });
                i += m[1].length;
                continue;
            }
            if (c === '{') {
                var close = s.indexOf('}', i);
                if (close < 0) { throw new FormulaError('A field is missing its closing }.', i); }
                var name = s.slice(i + 1, close).trim();
                if (!/^[A-Za-z0-9_][A-Za-z0-9_.\-]*$/.test(name)) {
                    throw new FormulaError('Field names use letters, numbers, _ and dots, like {gift_qty}.', i);
                }
                toks.push({ t: 'field', v: name, p: start, e: close + 1 });
                i = close + 1;
                continue;
            }
            if (c === '"' || c === '\'') {
                var end = s.indexOf(c, i + 1);
                if (end < 0) { throw new FormulaError('Text is missing its closing quote.', i); }
                toks.push({ t: 'str', v: s.slice(i + 1, end), p: start, e: end + 1 });
                i = end + 1;
                continue;
            }
            if (/[A-Za-z_]/.test(c)) {
                var w = /^[A-Za-z_][A-Za-z0-9_]*/.exec(s.slice(i))[0];
                var low = w.toLowerCase();
                toks.push({ t: WORDS[low] ? low : 'name', v: low, p: start, e: i + w.length });
                i += w.length;
                continue;
            }
            var two = s.slice(i, i + 2);
            if (two === '==' || two === '!=' || two === '<>' || two === '>=' || two === '<=') {
                toks.push({ t: 'op', v: two === '==' ? '=' : (two === '<>' ? '!=' : two), p: start, e: i + 2 });
                i += 2;
                continue;
            }
            if ('+-*/%()<>=,:'.indexOf(c) >= 0 || c === '×' || c === '÷') {
                var v = c === '×' ? '*' : (c === '÷' ? '/' : c);
                toks.push({ t: '(),:'.indexOf(v) >= 0 ? v : 'op', v: v, p: start, e: i + 1 });
                i += 1;
                continue;
            }
            throw new FormulaError('"' + c + '" can\'t be used in a formula.', i);
        }
        toks.push({ t: 'end', v: '', p: s.length, e: s.length });
        return toks;
    }

    function parse(src) {
        var toks = tokenize(src);
        var k = 0;
        function peek() { return toks[k]; }
        function next() { return toks[k++]; }
        function expect(t, msg) {
            var tok = next();
            if (tok.t !== t) { throw new FormulaError(msg, tok.p); }
            return tok;
        }
        function isOp(v) { var tok = peek(); return tok.t === 'op' && tok.v === v; }

        function orExpr() {
            var left = andExpr();
            while (peek().t === 'or') { next(); left = { k: 'or', a: left, b: andExpr() }; }
            return left;
        }
        function andExpr() {
            var left = notExpr();
            while (peek().t === 'and') { next(); left = { k: 'and', a: left, b: notExpr() }; }
            return left;
        }
        function notExpr() {
            if (peek().t === 'not') { next(); return { k: 'not', a: notExpr() }; }
            return cmpExpr();
        }
        function cmpExpr() {
            var left = addExpr();
            var tok = peek();
            if (tok.t === 'op' && ['=', '!=', '>', '>=', '<', '<='].indexOf(tok.v) >= 0) {
                next();
                left = { k: 'cmp', op: tok.v, a: left, b: addExpr() };
            }
            return left;
        }
        function addExpr() {
            var left = mulExpr();
            while (isOp('+') || isOp('-')) { var op = next().v; left = { k: 'bin', op: op, a: left, b: mulExpr() }; }
            return left;
        }
        function mulExpr() {
            var left = unary();
            while (isOp('*') || isOp('/') || isOp('%')) {
                var op = next().v;
                left = { k: 'bin', op: op, a: left, b: unary() };
            }
            return left;
        }
        function unary() {
            if (isOp('-')) { next(); return { k: 'neg', a: unary() }; }
            if (isOp('+')) { next(); return unary(); }
            return primary();
        }
        function primary() {
            var tok = next();
            if (tok.t === 'num') { return { k: 'num', v: tok.v }; }
            if (tok.t === 'str') { return { k: 'str', v: tok.v }; }
            if (tok.t === 'field') { return { k: 'field', v: tok.v }; }
            if (tok.t === 'true' || tok.t === 'false') { return { k: 'bool', v: tok.t === 'true' }; }
            if (tok.t === '(') {
                var inner = orExpr();
                expect(')', 'A ( is missing its closing ).');
                return inner;
            }
            if (tok.t === 'name') {
                if (!FUNCTIONS[tok.v]) {
                    throw new FormulaError('"' + tok.v + '" isn\'t a function. Put field names in { }, like {' + tok.v + '}.', tok.p);
                }
                expect('(', tok.v + ' needs ( after it.');
                var args = [];
                var pairs = [];
                var orElse = null;
                if (peek().t !== ')') {
                    for (;;) {
                        if (tok.v === 'pick' && args.length >= 1) {
                            if (peek().t === 'else') {
                                next();
                                expect(':', 'Write else:value in pick.');
                                orElse = orExpr();
                            } else {
                                var key = orExpr();
                                expect(':', 'pick needs key:value pairs, like 1:60.');
                                pairs.push([key, orExpr()]);
                            }
                        } else {
                            args.push(orExpr());
                        }
                        if (peek().t === ',') { next(); continue; }
                        break;
                    }
                }
                expect(')', tok.v + '( is missing its closing ).');
                var lim = FUNCTIONS[tok.v];
                if (args.length < lim[0] || args.length > lim[1]) {
                    throw new FormulaError(tok.v + ' takes ' + (lim[0] === lim[1] ? lim[0] : lim[0] + ' to ' + lim[1]) +
                        ' value' + (lim[1] === 1 ? '' : 's') + '.', tok.p);
                }
                return { k: 'call', f: tok.v, args: args, pairs: pairs, orElse: orElse };
            }
            if (tok.t === 'end') { throw new FormulaError('The formula ends too early.', tok.p); }
            throw new FormulaError('Unexpected "' + (tok.v || tok.t) + '".', tok.p);
        }

        if (peek().t === 'end') { return null; }
        var tree = orExpr();
        if (peek().t !== 'end') { throw new FormulaError('Unexpected "' + (peek().v || peek().t) + '".', peek().p); }
        return tree;
    }

    function num(v) {
        if (typeof v === 'number') { return isFinite(v) ? v : 0; }
        if (typeof v === 'boolean') { return v ? 1 : 0; }
        if (v == null || v === '') { return 0; }
        var n = Number(v);
        return isNaN(n) ? 0 : n;
    }

    function isNumeric(v) {
        if (typeof v === 'number') { return true; }
        if (typeof v === 'boolean' || v == null || v === '' || typeof v === 'object') { return false; }
        return !isNaN(Number(v));
    }

    function truthy(v) {
        if (typeof v === 'boolean') { return v; }
        if (typeof v === 'number') { return v !== 0; }
        if (v == null) { return false; }
        var s = String(v).trim().toLowerCase();
        return !(s === '' || s === '0' || s === 'false' || s === 'no');
    }

    function same(a, b) {
        if (isNumeric(a) && isNumeric(b)) { return num(a) === num(b); }
        if (typeof a === 'boolean' || typeof b === 'boolean') { return truthy(a) === truthy(b); }
        return String(a == null ? '' : a).toLowerCase() === String(b == null ? '' : b).toLowerCase();
    }

    function fmt(v) {
        if (typeof v === 'number') { return String(Math.round(v * 1e6) / 1e6); }
        if (typeof v === 'boolean') { return v ? 'yes' : 'no'; }
        return '"' + String(v == null ? '' : v) + '"';
    }

    var OP_SHOW = { '*': '×', '/': '÷', '+': '+', '-': '−', '%': '%' };

    function evaluate(tree, ctx, opts) {
        opts = opts || {};
        var steps = opts.steps;
        var rand = opts.random || Math.random;
        function step(line) { if (steps) { steps.push(line); } }
        function ev(n) {
            switch (n.k) {
                case 'num': return n.v;
                case 'str': return n.v;
                case 'bool': return n.v;
                case 'field':
                    var raw = get(ctx, n.v);
                    var val = raw == null ? '' : raw;
                    if (Array.isArray(val)) { val = val.length; }
                    step(n.v + ' = ' + fmt(val));
                    return val;
                case 'neg': return -num(ev(n.a));
                case 'not': return !truthy(ev(n.a));
                case 'and': return truthy(ev(n.a)) && truthy(ev(n.b));
                case 'or': return truthy(ev(n.a)) || truthy(ev(n.b));
                case 'cmp':
                    var ca = ev(n.a);
                    var cb = ev(n.b);
                    var r;
                    if (n.op === '=') { r = same(ca, cb); }
                    else if (n.op === '!=') { r = !same(ca, cb); }
                    else {
                        var na = num(ca), nb = num(cb);
                        r = n.op === '>' ? na > nb : n.op === '>=' ? na >= nb : n.op === '<' ? na < nb : na <= nb;
                    }
                    step(fmt(ca) + ' ' + n.op + ' ' + fmt(cb) + ' → ' + (r ? 'yes' : 'no'));
                    return r;
                case 'bin':
                    var a = ev(n.a);
                    var b = ev(n.b);
                    var out;
                    if (n.op === '+' && !(isNumeric(a) && isNumeric(b)) && (typeof a === 'string' || typeof b === 'string') &&
                        (a !== '' || b !== '')) {
                        out = String(a) + String(b);
                    } else {
                        var x = num(a), y = num(b);
                        if (n.op === '+') { out = x + y; }
                        else if (n.op === '-') { out = x - y; }
                        else if (n.op === '*') { out = x * y; }
                        else if (n.op === '/') { out = y === 0 ? 0 : x / y; }
                        else { out = y === 0 ? 0 : x % y; }
                        out = Math.round(out * 1e9) / 1e9;
                    }
                    step(fmt(isNumeric(a) ? num(a) : a) + ' ' + OP_SHOW[n.op] + ' ' + fmt(isNumeric(b) ? num(b) : b) + ' = ' + fmt(out));
                    return out;
                case 'call': return call(n);
            }
            return '';
        }
        function call(n) {
            var f = n.f;
            var res;
            if (f === 'if') {
                res = truthy(ev(n.args[0])) ? ev(n.args[1]) : ev(n.args[2]);
                step('if → ' + fmt(res));
                return res;
            }
            if (f === 'pick') {
                var key = ev(n.args[0]);
                for (var i = 0; i < n.pairs.length; i++) {
                    if (same(key, ev(n.pairs[i][0]))) {
                        res = ev(n.pairs[i][1]);
                        step('pick ' + fmt(key) + ' → ' + fmt(res));
                        return res;
                    }
                }
                res = n.orElse ? ev(n.orElse) : 0;
                step('pick ' + fmt(key) + ' → ' + fmt(res) + ' (no match)');
                return res;
            }
            var vals = n.args.map(ev);
            if (f === 'number') {
                res = isNumeric(vals[0]) ? num(vals[0]) : (vals.length > 1 ? num(vals[1]) : 0);
            } else if (f === 'len') {
                var raw0 = n.args[0].k === 'field' ? get(ctx, n.args[0].v) : vals[0];
                res = Array.isArray(raw0) ? raw0.length : String(raw0 == null ? '' : raw0).length;
            } else {
                var ns = vals.map(num);
                if (f === 'round') {
                    var d = ns.length > 1 ? Math.max(0, Math.min(6, Math.round(ns[1]))) : 0;
                    var p = Math.pow(10, d);
                    res = Math.round(ns[0] * p) / p;
                } else if (f === 'floor') { res = Math.floor(ns[0]); }
                else if (f === 'ceil') { res = Math.ceil(ns[0]); }
                else if (f === 'abs') { res = Math.abs(ns[0]); }
                else if (f === 'min') { res = Math.min.apply(null, ns); }
                else if (f === 'max') { res = Math.max.apply(null, ns); }
                else if (f === 'clamp') { res = Math.min(Math.max(ns[0], Math.min(ns[1], ns[2])), Math.max(ns[1], ns[2])); }
                else if (f === 'random') {
                    var lo = Math.ceil(Math.min(ns[0], ns[1])), hi = Math.floor(Math.max(ns[0], ns[1]));
                    res = hi < lo ? lo : lo + Math.floor(rand() * (hi - lo + 1));
                } else if (f === 'randomf') {
                    var a2 = Math.min(ns[0], ns[1]), b2 = Math.max(ns[0], ns[1]);
                    res = Math.round((a2 + rand() * (b2 - a2)) * 100) / 100;
                }
            }
            step(f + '(' + vals.map(fmt).join(', ') + ') = ' + fmt(res));
            return res;
        }
        return tree ? ev(tree) : '';
    }

    var cache = {};

    /* {ok, tree, error, pos}; parsed trees are cached by source text. */
    function compile(src) {
        var key = String(src == null ? '' : src);
        if (Object.prototype.hasOwnProperty.call(cache, key)) { return cache[key]; }
        var out;
        try {
            out = { ok: true, tree: parse(key), error: '', pos: -1 };
        } catch (err) {
            if (!(err instanceof FormulaError)) { throw err; }
            out = { ok: false, tree: null, error: err.message, pos: err.pos };
        }
        cache[key] = out;
        return out;
    }

    function fields(src) {
        var c = compile(src);
        var found = [];
        function walk(n) {
            if (!n) { return; }
            if (n.k === 'field' && found.indexOf(n.v) < 0) { found.push(n.v); }
            ['a', 'b', 'orElse'].forEach(function (key) { if (n[key]) { walk(n[key]); } });
            (n.args || []).forEach(walk);
            (n.pairs || []).forEach(function (pair) { walk(pair[0]); walk(pair[1]); });
        }
        walk(c.tree);
        return found;
    }

    /* Evaluate; returns {ok, value, error, steps}. An empty formula gives value "". */
    function run(src, ctx, opts) {
        var c = compile(src);
        if (!c.ok) { return { ok: false, value: '', error: c.error, pos: c.pos, steps: [] }; }
        var steps = [];
        var value = evaluate(c.tree, ctx || {}, { steps: steps, random: opts && opts.random });
        return { ok: true, value: value, error: '', pos: -1, steps: steps };
    }

    function runNumber(src, ctx, opts) {
        var r = run(src, ctx, opts);
        return r.ok ? num(r.value) : 0;
    }

    function runBool(src, ctx, opts) {
        if (src == null || String(src).trim() === '') { return true; }
        var r = run(src, ctx, opts);
        return r.ok ? truthy(r.value) : false;
    }

    /* ------------------------------------------------------------ feed items (v2) */

    var TEXT_KEYS = ['username', 'message', 'label', 'result', 'text'];
    var VALUE_KEYS = ['value', 'amount', 'amt_cheered', 'gift_qty', 'quantity', 'total', 'count'];

    /* An alert's own number, by kind. A queued alert carries the fields of every kind (unused
       ones are 0), so the first one that is there says nothing. Kinds without a number of their
       own (a follow, a sub) have none, and an action that counts then counts 1. */
    var ALERT_VALUE_KEYS = {
        bit: ['amt_cheered', 'amount', 'quantity'],
        giftsub: ['gift_qty', 'quantity', 'amount'],
        donation: ['amount', 'donation_amount']
    };
    var ALERT_KINDS = { follow: 1, sub: 1, resub: 1, giftsub: 1, bit: 1, donation: 1, raid: 1, hype_train: 1, point: 1, streak: 1 };

    function ownNumber(payload) {
        var kind = payload.alert_type ? alertType(payload) : '';
        if (!ALERT_KINDS[kind]) { return first(payload, VALUE_KEYS); }
        var keys = ALERT_VALUE_KEYS[kind] || ['amount', 'count'];
        /* A train's total keeps growing, so only its end counts as an amount. */
        if (kind === 'hype_train') { keys = /end$/.test(String(payload.type || payload.alert_type)) ? ['total'] : []; }
        keys = ['value'].concat(keys);
        for (var i = 0; i < keys.length; i++) {
            var v = payload[keys[i]];
            if (v != null && v !== '' && v !== 0 && v !== '0') { return v; }
        }
        return '';
    }

    function first(obj, keys) {
        for (var i = 0; i < keys.length; i++) {
            if (obj[keys[i]] != null && obj[keys[i]] !== '') { return obj[keys[i]]; }
        }
        return '';
    }

    function shape(value, v) {
        if (value === '' || value == null) { return value; }
        var n = num(value);
        if (v.min !== '' && v.min != null && !isNaN(Number(v.min))) { n = Math.max(n, Number(v.min)); }
        if (v.max !== '' && v.max != null && !isNaN(Number(v.max))) { n = Math.min(n, Number(v.max)); }
        if (v.round !== '' && v.round != null && !isNaN(Number(v.round))) {
            var p = Math.pow(10, Math.max(0, Math.min(6, Number(v.round))));
            n = Math.round(n * p) / p;
        }
        return n;
    }

    /* One payload -> the item every action receives: value (number result), text, username. */
    /* An instant alert's alert_type only repeats its type ("cheer"): texts show the kind. */
    function repeatsType(payload) { return payload.alert_type != null && payload.alert_type === payload.type; }

    /* The payload's own alert_type / tier (only those it has). */
    function rawAlertFields(payload) {
        var out = {};
        ['alert_type', 'tier'].forEach(function (k) {
            if (k === 'alert_type' && repeatsType(payload)) { return; }
            if (Object.prototype.hasOwnProperty.call(payload, k)) { out[k] = payload[k]; }
        });
        if (payload.what_happened == null) { out.what_happened = whatHappened(payload); }
        return out;
    }

    /* {what_happened} in a text: what an alert says someone did, after their name ("cheered 100
       bits"). '' for anything that isn't an alert. */
    function whatHappened(payload) {
        function most() {
            return Array.prototype.reduce.call(arguments, function (top, key) { return Math.max(top, Number(payload[key]) || 0); }, 0);
        }
        function count(n, one, many) { return n.toLocaleString('en-US') + ' ' + (n === 1 ? one : many); }
        var n;
        switch (alertType(payload)) {
            case 'follow': return 'followed';
            case 'sub': return 'subscribed';
            case 'resub':
                n = most('cumulative_months', 'resub_month');
                return 'resubscribed' + (n > 1 ? ' (' + count(n, 'month', 'months') + ')' : '');
            case 'giftsub': return 'gifted ' + count(most('gift_qty', 'quantity') || 1, 'sub', 'subs');
            case 'bit':
                n = most('amt_cheered', 'amount', 'quantity');
                return n ? 'cheered ' + (String(payload.platform).toLowerCase() === 'kick' ? count(n, 'Kick', 'Kicks') : count(n, 'bit', 'bits')) : 'cheered';
            case 'donation':
                n = most('amount', 'donation_amount');
                return n ? 'tipped ' + (n % 1 ? n.toFixed(2) : n.toLocaleString('en-US')) + (payload.currency ? ' ' + payload.currency : '') : 'tipped';
            case 'raid':
                n = most('raider_count', 'viewers', 'quantity');
                return 'raided' + (n ? ' with ' + count(n, 'viewer', 'viewers') : '');
            case 'point': return 'redeemed ' + (payload.alert_name || payload.title || 'a reward');
            case 'streak':
                n = most('streak_count');
                return n ? 'watched ' + count(n, 'stream', 'streams') + ' in a row' : 'watched another stream';
            case 'hype_train':
                n = most('hype_train_level', 'level');
                return n ? 'Hype train level ' + n : 'Hype train';
        }
        return '';
    }

    function buildItem(feed, payload, valueKind, opts) {
        payload = (payload && typeof payload === 'object') ? payload : { value: payload };
        var raw0 = payload;
        /* Formulas see the alert kind as {alert_type}, whatever name the platform used. */
        var kind = alertType(payload);
        if (kind && payload.alert_type !== kind) { payload = Object.assign({}, payload, { alert_type: kind }); }
        /* ...and the sub tier as 1, 2 or 3 (some sources send "1000", "2000", "3000" or "prime"). */
        var tier = normalizeSubTier(payload.tier);
        if (tier != null && payload.tier !== tier) { payload = Object.assign({}, payload, { tier: tier }); }
        var v = (feed && feed.value) || {};
        var item = {};
        Object.keys(payload).forEach(function (k) { item[k] = payload[k]; });
        var who = first(payload, TEXT_KEYS);
        if (Array.isArray(who)) { who = text(who); }
        item.username = who == null ? '' : who;
        var base = ownNumber(raw0);
        var formula = String(v.number == null ? '' : v.number).trim();
        var value;
        if (formula) {
            /* A formula that is just one field ("{bpm}") has no value when the event lacks it
               (e.g. no reading yet). Anything more, like if({gift_qty} > 0, {gift_qty}, 1),
               runs with missing fields counted as 0. */
            var bare = /^\{\s*([^{}]+?)\s*\}$/.exec(formula);
            var raw = bare ? get(payload, bare[1]) : null;
            var missing = bare && (raw == null || raw === '' || (Array.isArray(raw) && !raw.length));
            value = missing ? '' : runNumber(formula, payload, opts);
        } else {
            value = (base == null || base === '') ? '' : (isNumeric(base) ? num(base) : base);
        }
        item.value = isNumeric(value) ? shape(value, v) : value;
        /* Shown value keeps the chosen decimals ("2.00"); item.value stays a number for actions. */
        var shown = item.value;
        if (isNumeric(shown) && v.round !== '' && v.round != null && !isNaN(Number(v.round))) {
            shown = Number(shown).toFixed(Math.max(0, Math.min(6, Number(v.round))));
        }
        var txt;
        if (v.text) {
            /* {alert_type} and {tier} read as the event sent them ("cheer", "1000"), the same as
               in an action's own Text (actionText); formulas and checks use the kinds above. */
            txt = render(v.text, Object.assign({}, item, rawAlertFields(raw0), { value: shown }));
        } else if (valueKind) {
            txt = shown === '' ? '' : String(shown);
        } else {
            txt = item.username !== '' ? String(item.username) : (shown === '' ? '' : String(shown));
        }
        var rich = v.text ? render(v.text, Object.assign({}, item, rawAlertFields(raw0), { value: shown }), true) : markValue(txt);
        if (txt === '' && v.fallback) { txt = rich = String(v.fallback); }
        item.text = txt;
        item.custom_text = !!v.text;
        /* The value as shown (kept out of the item's own fields). */
        Object.defineProperty(item, 'shown', { value: shown, enumerable: false, writable: true, configurable: true });
        /* The text for richHtml(): typed tags work, values from the event stay plain text. */
        Object.defineProperty(item, 'rich', { value: rich, enumerable: false, writable: true, configurable: true });
        return item;
    }

    var UNIT = { s: 1, min: 60, h: 3600 };

    /* A random amount, the way a counter's random change picks it (min..max, both included
       for whole numbers; random_float rounds to ``decimals``). */
    function randomAmount(action) {
        var lo, hi, t;
        if (action.amount === 'random_int') {
            lo = Math.floor(num(action.min));
            hi = Math.floor(action.max === '' || action.max == null ? lo : num(action.max));
            if (hi < lo) { t = lo; lo = hi; hi = t; }
            return lo + Math.floor(Math.random() * (hi - lo + 1));
        }
        lo = num(action.min);
        hi = action.max === '' || action.max == null ? lo : num(action.max);
        if (hi < lo) { t = lo; lo = hi; hi = t; }
        var raw = lo + Math.random() * (hi - lo);
        var dec = parseInt(action.decimals, 10);
        if (!isNaN(dec) && dec >= 0) {
            var p = Math.pow(10, dec);
            return Math.round(raw * p) / p;
        }
        return raw;
    }

    /* The amount one action works with: the formula result, a fixed number, a random number or
       a live value (``opts.source(action, item)`` reads it; else its fallback), times its unit. */
    function actionAmount(action, item, opts) {
        action = action || {};
        var base;
        if (action.amount === 'fixed') { base = num(action.fixed); }
        else if (action.amount === 'random_int' || action.amount === 'random_float') { base = randomAmount(action); }
        else if (action.amount === 'source') {
            base = opts && typeof opts.source === 'function' ? opts.source(action, item) : undefined;
            if (base === '' || base == null || !isNumeric(base)) {
                base = action.fallback === '' || action.fallback == null ? 1 : num(action.fallback);
            } else { base = num(base); }
        }
        else { base = item.value; }
        if (base === '' || base == null) { return base; }
        var unit = UNIT[action.unit] || 1;
        return unit === 1 ? base : num(base) * unit;
    }

    /* An action's own text ("Text" in the Action step), or null when it uses the Value step's.
       Fields come from the event itself ({message}, {user.name}); {value} is the Value step's
       result as shown. */
    function actionText(action, item, payload, marked) {
        if (!action || action.text == null || action.text === '') { return null; }
        item = item || {};
        var data = Object.assign({}, item, (payload && typeof payload === 'object') ? payload : {});
        if (payload && typeof payload === 'object' && repeatsType(payload) && item.alert_type) { data.alert_type = item.alert_type; }
        data.value = item.shown != null ? item.shown : item.value;
        if (data.what_happened == null) { data.what_happened = whatHappened(data); }
        return render(String(action.text), data, marked);
    }

    /* The same text for richHtml(). */
    function actionRich(action, item, payload) { return actionText(action, item, payload, true); }

    /* The requestId a Twitch API rule sends and listens for (Python: twitch_request_id). */
    function twitchRequestId(elementId, feedId) {
        function tok(v) {
            var s = String(v == null ? 'el' : v).replace(/[^a-zA-Z0-9_]/g, '_');
            return s || 'el';
        }
        return 'spore_tw_' + tok(elementId) + '_' + tok(feedId);
    }

    /* Rows to fire: one per entry of value.split_field (or just the payload). */
    function splitRows(feed, payload, valueKind) {
        var split = feed && feed.value && feed.value.split_field;
        if (!split || valueKind) { return [payload]; }
        var entries = get(payload, split);
        if (!Array.isArray(entries)) { return [payload]; }
        return entries.map(function (entry) {
            var row = {};
            Object.keys(payload || {}).forEach(function (k) { row[k] = payload[k]; });
            if (entry && typeof entry === 'object') {
                Object.keys(entry).forEach(function (k) { row[k] = entry[k]; });
                /* "Everyone's name" of a poll option or a song is what it is called. */
                if (row.username == null || row.username === '') { row.username = entryName(entry); }
            }
            else { row.username = String(entry); row.item = entry; }
            return row;
        });
    }

    /* ------------------------------------------------------------ old feeds */

    function numText(n) {
        var x = Number(n);
        if (!isFinite(x)) { return '0'; }
        return String(Math.round(x * 1e6) / 1e6);
    }

    /* An old feed (mapping + one target) as a v2 feed. Spore Studio converts feeds when a
       template is saved; this keeps overlays that still carry old feeds working. */
    function upgradeFeed(feed) {
        if (!feed || typeof feed !== 'object' || feed.v === 2 || Array.isArray(feed.actions)) { return feed; }
        var m = feed.mapping || {};
        var target = feed.target || {};
        var options = {};
        Object.keys(target.options || {}).forEach(function (k) { options[k] = target.options[k]; });
        var template = m.template || '';
        var tf = m.text_field || '';
        var vf = m.value_field || '';
        if (tf && tf !== 'username' && template) { template = template.split('{username').join('{' + tf); }
        if (!template && tf && tf !== 'username') { template = '{' + tf + '}'; }
        if ((m.prefix || m.suffix) && !template) { template = vf ? '{value}' : '{username}'; }
        if (template && (m.prefix || m.suffix)) { template = (m.prefix || '') + template + (m.suffix || ''); }
        var number = vf && vf !== 'value' ? '{' + vf + '}' : '';
        var action = { target: target.id || '', options: options, amount: 'result', fixed: 1, unit: '', when: '' };
        if (target.id === 'subathon_add') {
            var parts = [];
            var secs = Number(options.seconds == null ? 60 : options.seconds) || 0;
            if (secs) { parts.push(numText(secs)); }
            if (options.amount_field && Number(options.per_amount)) {
                parts.push('{' + options.amount_field + '} * ' + numText(options.per_amount));
            }
            number = parts.join(' + ') || '0';
            delete options.seconds; delete options.amount_field; delete options.per_amount;
        } else if (target.id === 'train_add') {
            if (options.amount_field) { number = '{' + options.amount_field + '}'; }
            else { action.amount = 'fixed'; action.fixed = 1; }
            delete options.amount_field;
        }
        var out = {};
        Object.keys(feed).forEach(function (k) {
            if (k !== 'mapping' && k !== 'target') { out[k] = feed[k]; }
        });
        out.v = 2;
        out.value = {
            number: number, text: template, split_field: m.split_field || '',
            round: (m.decimals == null || m.decimals === '') ? '' : Math.max(0, parseInt(m.decimals, 10) || 0), min: '', max: '', fallback: m.fallback || ''
        };
        out.actions = target.id ? [action] : [];
        return out;
    }

    /* How likely a prize wheel slice is compared with the others: 1 unless it says so. */
    function wheelChance(slice) {
        var n = Number(slice && slice.chance);
        return slice && slice.chance != null && slice.chance !== '' && isFinite(n) ? Math.min(1000, Math.max(0.1, n)) : 1;
    }

    /* Where each slice starts, in degrees, and 360 at the end: slice i goes from edges[i] to
       edges[i + 1]. A slice is as wide as its chance, so the wheel shows the real odds. */
    function wheelEdges(slices) {
        var chances = (slices || []).map(wheelChance);
        var total = chances.reduce(function (sum, c) { return sum + c; }, 0);
        var at = 0, edges = [0];
        chances.forEach(function (c, i) {
            at += c;
            edges.push(i === chances.length - 1 ? 360 : (at / total) * 360);
        });
        return edges;
    }

    /* Every slice's chance, or null when they are all the same. */
    function wheelChances(slices) {
        var chances = (slices || []).map(wheelChance);
        return chances.some(function (c) { return c !== chances[0]; }) ? chances : null;
    }

    var api = {
        wheelChance: wheelChance, wheelEdges: wheelEdges, wheelChances: wheelChances,
        get: get, text: text, entryName: entryName, entryText: entryText, list: list, alertKind: alertKind, alertType: alertType, normalizeSubTier: normalizeSubTier,
        isAlertPayload: isAlertPayload, whatHappened: whatHappened, tierMatches: tierMatches, alertKinds: alertKinds, rule: rule, filterPasses: filterPasses, filterReport: filterReport,
        mod: mod, render: render, formatText: formatText, richHtml: richHtml, actionRich: actionRich,
        tokenize: tokenize, parse: parse, compile: compile, fields: fields, run: run,
        runNumber: runNumber, runBool: runBool, truthy: truthy, num: num,
        FUNCTIONS: Object.keys(FUNCTIONS),
        ownNumber: ownNumber, buildItem: buildItem, actionAmount: actionAmount, actionText: actionText, randomAmount: randomAmount,
        twitchRequestId: twitchRequestId, splitRows: splitRows, UNITS: UNIT,
        upgradeFeed: upgradeFeed
    };
    root.SporeFeedCore = api;
    if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));
