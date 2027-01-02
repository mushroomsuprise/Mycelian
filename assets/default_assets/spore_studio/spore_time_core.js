/* Spore Studio time core: what Clock and Timer blocks show, and when a countdown to a clock
 * time or a date is over.
 *
 * Shared by the Spore Studio editor (loaded with a <script> tag) and every overlay
 * (spore_data_codegen.load_data_runtime_js puts it in front of the data runtime), so the
 * canvas and the live overlay show exactly the same text.
 * No DOM. Every function takes the time it works with, so nothing here reads the clock itself.
 */
(function (root) {
    'use strict';

    function two(n) { return (n < 10 ? '0' : '') + n; }

    /* ------------------------------------------------------------ time zones */

    var ZONE_NAME = /^[A-Za-z0-9_+\-\/]{1,64}$/;
    var zoneFormats = {};

    /* The formatter of a named time zone ("Europe/Amsterdam"), or null for a name this browser
       doesn't know. It follows the zone's own summer time. */
    function zoneFormat(name) {
        var key = String(name || '').trim();
        if (!ZONE_NAME.test(key)) { return null; }
        if (!Object.prototype.hasOwnProperty.call(zoneFormats, key)) {
            try {
                zoneFormats[key] = new Intl.DateTimeFormat('en-US', {
                    timeZone: key, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric',
                    hour: 'numeric', minute: 'numeric', second: 'numeric'
                });
            } catch (e) { zoneFormats[key] = null; }
        }
        return zoneFormats[key];
    }

    function zoneOk(name) { return !!zoneFormat(name); }

    /* {year, month, day, hour, minute, second} of a moment, as the clock's zone reads it. */
    function parts(spec, at) {
        var s = spec || {};
        var named = s.timezone === 'named' ? zoneFormat(s.timezone_name) : null;
        if (named) {
            var out = {};
            named.formatToParts(at).forEach(function (p) {
                if (p.type !== 'literal') { out[p.type] = parseInt(p.value, 10); }
            });
            out.hour = out.hour % 24;
            return out;
        }
        if (s.timezone === 'utc' || s.timezone === 'offset') {
            /* The UTC hours: this computer's own zone would add its summer time to them. */
            var shift = s.timezone === 'offset' ? (parseInt(s.timezone_offset_minutes, 10) || 0) : 0;
            var d = new Date(at.getTime() + shift * 60000);
            return { year: d.getUTCFullYear(), month: d.getUTCMonth() + 1, day: d.getUTCDate(),
                hour: d.getUTCHours(), minute: d.getUTCMinutes(), second: d.getUTCSeconds() };
        }
        return { year: at.getFullYear(), month: at.getMonth() + 1, day: at.getDate(),
            hour: at.getHours(), minute: at.getMinutes(), second: at.getSeconds() };
    }

    /* ------------------------------------------------------------ clock text */

    var dateFormats = {};

    /* A day or month written in the clock's language; '' follows this computer. */
    function dateWords(p, language, options) {
        var key = String(language || '') + JSON.stringify(options);
        if (!dateFormats[key]) {
            var opts = { timeZone: 'UTC' };
            Object.keys(options).forEach(function (k) { opts[k] = options[k]; });
            try { dateFormats[key] = new Intl.DateTimeFormat(language || undefined, opts); }
            catch (e) { dateFormats[key] = new Intl.DateTimeFormat(undefined, opts); }
        }
        return dateFormats[key].format(new Date(Date.UTC(p.year, p.month - 1, p.day, 12)));
    }

    var CLOCK_TOKENS = {
        h: function (p) { return String(p.hour % 12 || 12); },
        hh: function (p) { return two(p.hour % 12 || 12); },
        ampm: function (p) { return p.hour < 12 ? 'AM' : 'PM'; },
        weekday: function (p, lang) { return dateWords(p, lang, { weekday: 'long' }); },
        weekday_short: function (p, lang) { return dateWords(p, lang, { weekday: 'short' }); },
        day: function (p) { return String(p.day); },
        month: function (p, lang) { return dateWords(p, lang, { month: 'long' }); },
        month_short: function (p, lang) { return dateWords(p, lang, { month: 'short' }); },
        month_number: function (p) { return String(p.month); },
        year: function (p) { return String(p.year); },
        date: function (p, lang) { return dateWords(p, lang, { day: 'numeric', month: 'long', year: 'numeric' }); },
        date_short: function (p, lang) { return dateWords(p, lang, { day: '2-digit', month: '2-digit', year: 'numeric' }); }
    };
    var CLOCK_TOKEN_RE = new RegExp('\\{(' + Object.keys(CLOCK_TOKENS).join('|') + ')\\}|HH|mm|ss', 'g');

    /* What a clock shows. HH, mm and ss work with and without words around them, as they always
       did; everything is replaced in one go, so a month name is never read as a token. */
    function clockText(spec, at) {
        var s = spec || {};
        var p = parts(s, at);
        return String(s.format || 'HH:mm:ss').replace(CLOCK_TOKEN_RE, function (all, token) {
            if (token) { return CLOCK_TOKENS[token](p, s.language); }
            return two(all === 'HH' ? p.hour : all === 'mm' ? p.minute : p.second);
        });
    }

    /* ------------------------------------------------------------ countdowns */

    /* "19:00", "7:30 pm", "7pm" -> minutes after midnight, or null. */
    function parseTime(text) {
        var m = /^\s*(\d{1,2})(?:\s*[:.]\s*(\d{2}))?(?:[:.]\d{2})?\s*([ap])?\.?\s*(?:m\.?)?\s*$/i.exec(String(text == null ? '' : text));
        if (!m) { return null; }
        var h = parseInt(m[1], 10);
        var min = m[2] ? parseInt(m[2], 10) : 0;
        if (m[3]) {
            if (h < 1 || h > 12) { return null; }
            h = h % 12 + (m[3].toLowerCase() === 'p' ? 12 : 0);
        } else if (!m[2]) { return null; }
        return h > 23 || min > 59 ? null : h * 60 + min;
    }

    /* "2027-03-01" -> [2027, 3, 1], or null. */
    function parseDay(text) {
        var m = /^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$/.exec(String(text == null ? '' : text));
        if (!m) { return null; }
        var d = [parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10)];
        var check = new Date(d[0], d[1] - 1, d[2]);
        return check.getMonth() === d[1] - 1 && check.getDate() === d[2] ? d : null;
    }

    function isTarget(mode) { return mode === 'to_time' || mode === 'to_date'; }

    var STAY_HOURS = 4;

    /* When a countdown to a clock time or date ends, in milliseconds, or null when it has no
       usable time. Worked out from this computer's clock alone, so every copy of an overlay
       agrees and a refresh changes nothing. A clock time stays over for `stay_hours` after it
       passed, then the countdown goes on to the next day. */
    function target(spec, now) {
        var s = spec || {};
        var time = parseTime(s.until_time);
        if (s.mode === 'to_date') {
            var day = parseDay(s.until_date);
            if (!day) { return null; }
            var at = time == null ? 0 : time;
            return new Date(day[0], day[1] - 1, day[2], Math.floor(at / 60), at % 60).getTime();
        }
        if (s.mode !== 'to_time' || time == null) { return null; }
        var stay = Number(s.stay_hours === '' || s.stay_hours == null ? STAY_HOURS : s.stay_hours);
        stay = (isFinite(stay) ? Math.min(23, Math.max(0, stay)) : STAY_HOURS) * 3600000;
        var today = new Date(now);
        for (var add = -1; add <= 1; add++) {
            var t = new Date(today.getFullYear(), today.getMonth(), today.getDate() + add, Math.floor(time / 60), time % 60).getTime();
            if (now < t + stay) { return t; }
        }
        return null;
    }

    /* Whole seconds until `at`, never below 0. */
    function secondsLeft(at, now) { return at == null ? 0 : Math.max(0, Math.ceil((at - now) / 1000)); }

    var TIMER_TOKEN_RE = /\{(time|hours_in_day|hh|h|mm|m|total|ss|s|d)\}/g;

    /* A number of seconds in a timer's format. Without hours in the format they count as minutes
       (90:00), without minutes as seconds; {d} and {hours_in_day} split the hours into days. */
    function timerText(format, seconds) {
        var fmt = String(format || '{mm}:{ss}');
        var shown = Math.max(0, Math.floor(Number(seconds) || 0));
        var hours = /\{(time|hh|h|hours_in_day)\}/.test(fmt);
        var days = /\{d\}/.test(fmt);
        var minutes = hours || /\{mm?\}/.test(fmt);
        var hh = Math.floor(shown / 3600);
        var mm = Math.floor((hours ? shown % 3600 : (days ? shown % 86400 : shown)) / 60);
        var ss = minutes ? shown % 60 : (days ? shown % 86400 : shown);
        var values = {
            time: two(hh) + ':' + two(mm) + ':' + two(ss), hours_in_day: two(hh % 24), d: String(Math.floor(shown / 86400)),
            hh: two(hh), h: String(hh), mm: two(mm), m: String(mm), total: String(shown), ss: two(ss), s: String(ss)
        };
        return fmt.replace(TIMER_TOKEN_RE, function (all, token) { return values[token]; });
    }

    var api = {
        parts: parts, zoneOk: zoneOk, clockText: clockText, parseTime: parseTime, parseDay: parseDay,
        isTarget: isTarget, target: target, secondsLeft: secondsLeft, timerText: timerText,
        CLOCK_TOKENS: Object.keys(CLOCK_TOKENS), STAY_HOURS: STAY_HOURS
    };
    root.SporeTimeCore = api;
    if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));
