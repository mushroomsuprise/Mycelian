/*
 * Spore Studio memory tools: what an overlay knows as soon as it loads. The live values about
 * latest and top supporters, "Fill when the overlay loads" of a List, and "Use the last one when
 * the overlay loads" of a rule on alerts.
 *
 * The overlay reads them from Mycelian (spore_data_runtime.js, modules/spore_stats.py). editor.js
 * hands in a kit of form helpers (see panelKit there), so nothing here knows the editor's state.
 */
(function () {
    "use strict";

    var PERSON = /^(latest|top)\.([a-z_]+)\.(username|amount|currency)$/;
    var ALERT_EVENTS = ["instant_alert", "next_alert"];
    /* What a rule can do for an alert from before (SPORE_FILL_ACTIONS in the overlay). */
    var FILL_ACTIONS = ["set_text", "set_src", "set_style", "set_qr_text"];
    var SAMPLE_AMOUNTS = { giftsub: 3, gift_subs: 25, bit: 500, bits: 5000, donation: 10, donations: 100, raid: 25 };

    /* ------------------------------------------------------------ latest and top supporters */

    function isPerson(sourceId) { return PERSON.test(String(sourceId || "")); }

    /* "Top ..." values ask for a period, "Latest ..." ones don't. */
    function hasPeriod(sourceId) { return isPerson(sourceId) && String(sourceId).indexOf("top.") === 0; }

    function period(spec, periods) {
        var id = String(spec.top_period || "session");
        return (periods || []).filter(function (p) { return p.id === id; })[0] || (periods || [])[0] || { id: "session", label: "This stream" };
    }

    function periodWords(spec, periods) { return hasPeriod(spec.source) ? period(spec, periods).label : ""; }

    function periodRow(host, spec, periods, kit, onChange) {
        if (!hasPeriod(spec.source)) { return; }
        var sel = kit.select((periods || []).map(function (p) { return { value: p.id, label: p.label }; }), period(spec, periods).id, function (v) {
            spec.top_period = v;
            onChange();
        });
        host.appendChild(kit.plainRow("Period", sel, "Which bits, gifted subs or tips count"));
    }

    /* The person a "Latest ..." or "Top ..." value stands for, made up for previews and tests. */
    function samplePerson(sourceId) {
        var m = PERSON.exec(String(sourceId || ""));
        if (!m) { return null; }
        var out = { username: "StreamFan42" };
        if (SAMPLE_AMOUNTS[m[2]] != null) { out.amount = SAMPLE_AMOUNTS[m[2]]; }
        if (m[2] === "donation") { out.currency = "USD"; }
        return out;
    }

    function sampleValue(sourceId) {
        var who = samplePerson(sourceId);
        var m = PERSON.exec(String(sourceId || ""));
        return who && who[m[3]] != null ? who[m[3]] : "";
    }

    /* What a text can show of that person, besides {value}. */
    function personFields(sourceId) {
        var who = samplePerson(sourceId) || {};
        return [
            { key: "username", label: "Username", type: "string" },
            { key: "amount", label: "Amount", type: "number" },
            { key: "currency", label: "Currency", type: "string" }
        ].filter(function (f) { return who[f.key] != null; });
    }

    /* ------------------------------------------------------------ lists and rules that fill */

    function fillCount(value) { return Math.max(0, Math.min(200, parseInt(value, 10) || 0)); }

    function listFillRow(host, props, kit) {
        host.appendChild(kit.row("fill_last", "Fill when the overlay loads", kit.number(fillCount(props.fill_last), function (v) {
            props.fill_last = fillCount(v);
            kit.changed();
        }), "Starts with this many of the last alerts this list's rules fit, so its rows survive a refresh in OBS. " +
            "Test alerts are left out and nothing is counted again. 0 starts with an empty list."));
    }

    function listensToAlerts(feed) {
        var s = (feed && feed.source) || {};
        return s.kind === "event" && (s.events || []).some(function (e) { return ALERT_EVENTS.indexOf(e) >= 0; });
    }

    function canFill(feed) {
        return listensToAlerts(feed) && (feed.actions || []).some(function (a) { return a && FILL_ACTIONS.indexOf(a.target) >= 0; });
    }

    /* On the Source step of a rule on alerts that shows something. */
    function ruleFillRow(host, feed, kit, onChange) {
        if (!canFill(feed)) { return; }
        var wrap = kit.toggle(feed.source.fill_last === true, function (on) {
            if (on) { feed.source.fill_last = true; } else { delete feed.source.fill_last; }
            onChange();
        });
        var box = wrap.querySelector("input");
        if (box) { box.setAttribute("data-fd", "fill-last"); }
        host.appendChild(kit.plainRow("Use the last one when the overlay loads", wrap,
            "Shows the newest alert this rule fits as soon as the overlay loads, so a name doesn't disappear when OBS refreshes. " +
            "Sets text, pictures, colors and QR codes only. Nothing plays or is counted again."));
    }

    window.SporeMemoryTools = {
        FILL_ACTIONS: FILL_ACTIONS, isPerson: isPerson, hasPeriod: hasPeriod, periodWords: periodWords, periodRow: periodRow,
        samplePerson: samplePerson, sampleValue: sampleValue, personFields: personFields, fillCount: fillCount,
        listFillRow: listFillRow, canFill: canFill, ruleFillRow: ruleFillRow
    };
})();
