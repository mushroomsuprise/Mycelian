/*
 * Spore Studio: a test alert with your own name, amount, tier, months and message.
 *
 * One small form used in two places: under "Custom…" in Preview, and under "Your own details…" in
 * the rule window's test. The server turns the values into an alert shaped like a real one
 * (preview_mocks.build_custom_alert_payload), so this file only collects and remembers them.
 *
 *   SporeTestAlert.build({
 *     kinds: [{id, label, fields, amount_label, amount}],   // catalog.test_alerts
 *     longest: "WWW…",                                       // catalog.longest_name
 *     prefs: SporeUiPrefs, formRow, inputEl, numberEl, buildChoiceSelect,   // editor.js helpers
 *     kind: "bit",                       // start with this kind instead of the remembered one
 *     onChange: function (values) {},    // after every change
 *     onSend: function (values, times) {}
 *   }) -> { node, values(), setKind(id), setBlocked(why), focus() }
 */
(function () {
    "use strict";

    var KEY = "mycelian-spore-test-alert";
    var TIERS = [{ id: "1", label: "Tier 1" }, { id: "2", label: "Tier 2" }, { id: "3", label: "Tier 3" }];
    var MANY = 5;

    function read(prefs) {
        var got = null;
        try { got = JSON.parse((prefs && prefs.get(KEY)) || "null"); } catch (err) { got = null; }
        got = got && typeof got === "object" && !Array.isArray(got) ? got : {};
        var text = function (k) { return typeof got[k] === "string" ? got[k] : ""; };
        return {
            kind: text("kind"), name: text("name"), tier: text("tier") || "1", months: text("months") || "12",
            message: text("message"), reward: text("reward"), longest: got.longest === true,
            amounts: got.amounts && typeof got.amounts === "object" && !Array.isArray(got.amounts) ? got.amounts : {}
        };
    }

    function build(o) {
        var mine = read(o.prefs);
        var kinds = o.kinds || [];
        var row = function () { return kinds.filter(function (k) { return k.id === mine.kind; })[0] || kinds[0] || { id: "follow", fields: ["name"] }; };
        if (o.kind && kinds.some(function (k) { return k.id === o.kind; })) { mine.kind = o.kind; }
        mine.kind = row().id;

        var node = document.createElement("div");
        node.className = "ss-testalert";
        node.setAttribute("role", "group");
        node.setAttribute("aria-label", "Test alert with your own details");
        var fields = document.createElement("div");
        fields.className = "ss-testalert__fields";
        var bar = document.createElement("div");
        bar.className = "ss-testalert__bar";
        node.appendChild(fields);
        node.appendChild(bar);

        function amount(k) { var a = mine.amounts[k.id]; return a == null || a === "" ? k.amount : a; }

        /* What the server is asked for: only what this kind of alert has. */
        function values() {
            var k = row();
            var has = function (f) { return (k.fields || []).indexOf(f) >= 0; };
            var out = { kind: k.id };
            if (has("name")) { out.name = mine.longest ? String(o.longest || "") : mine.name.trim(); }
            if (has("amount")) { out.amount = amount(k); }
            if (has("tier")) { out.tier = mine.tier === "prime" && k.id !== "sub" ? "1" : mine.tier; }
            if (has("months")) { out.months = mine.months; }
            if (has("message")) { out.message = mine.message; }
            if (has("reward")) { out.reward = mine.reward; }
            return out;
        }

        function changed() {
            if (o.prefs) { o.prefs.set(KEY, JSON.stringify(mine)); }
            if (o.onChange) { o.onChange(values()); }
        }

        function textBox(key, label, placeholder, tip, max) {
            var input = o.inputEl("text", mine[key], function (v) { mine[key] = String(v || ""); changed(); });
            input.placeholder = placeholder;
            input.maxLength = max;
            input.setAttribute("data-ta", key);
            fields.appendChild(o.formRow(label, input, tip));
            return input;
        }

        function draw() {
            var k = row();
            var has = function (f) { return (k.fields || []).indexOf(f) >= 0; };
            fields.textContent = "";
            var kind = o.buildChoiceSelect(k.id, kinds, function (v) { mine.kind = v; draw(); changed(); focus("kind"); });
            kind.setAttribute("data-ta", "kind");
            fields.appendChild(o.formRow("Alert", kind, "Which kind of alert to send"));
            if (has("name")) {
                var name = textBox("name", "Name", "Random name", "Who the alert is from. Empty picks a name for you.", 100);
                if (mine.longest) {
                    name.value = String(o.longest || "");
                    name.disabled = true;
                }
            }
            if (has("reward")) { textBox("reward", "Reward", "Hydrate", "The name of the channel point reward", 100); }
            if (has("amount")) {
                var num = o.numberEl(amount(k), function (v) { mine.amounts[k.id] = v; changed(); });
                num.min = "0";
                num.step = k.id === "donation" ? "0.01" : "1";
                num.setAttribute("data-ta", "amount");
                fields.appendChild(o.formRow(k.amount_label || "Amount", num));
            }
            if (has("tier")) {
                var tiers = k.id === "sub" ? TIERS.concat([{ id: "prime", label: "Prime" }]) : TIERS;
                var now = mine.tier === "prime" && k.id !== "sub" ? "1" : mine.tier;
                var tier = o.buildChoiceSelect(now, tiers, function (v) { mine.tier = v; changed(); });
                tier.setAttribute("data-ta", "tier");
                fields.appendChild(o.formRow("Tier", tier));
            }
            if (has("months")) {
                var months = o.numberEl(mine.months, function (v) { mine.months = String(v); changed(); });
                months.min = "1";
                months.step = "1";
                months.setAttribute("data-ta", "months");
                fields.appendChild(o.formRow("Months", months, "How many months they have subscribed in total"));
            }
            if (has("message")) { textBox("message", "Message", "No message", "", 500).parentNode.className += " ss-testalert__wide"; }
            longest.hidden = !has("name");
        }

        function focus(key) {
            var el = fields.querySelector('[data-ta="' + (key || "kind") + '"]');
            if (el && el.focus) { el.focus(); }
        }

        function button(text, tip, onClick) {
            var b = document.createElement("button");
            b.type = "button";
            b.className = "ss-btn ss-btn--sm";
            b.textContent = text;
            b.title = tip;
            b.addEventListener("click", onClick);
            bar.appendChild(b);
            return b;
        }
        function send(times) {
            // A box that still has the focus hasn't told its value yet.
            var at = document.activeElement;
            if (at && at.blur && fields.contains(at)) { at.blur(); at.focus(); }
            if (o.onSend) { o.onSend(values(), times); }
        }
        var longest = button("Longest name", "Use a name of 25 wide letters, to see if it fits", function () {
            mine.longest = !mine.longest;
            longest.setAttribute("aria-pressed", mine.longest ? "true" : "false");
            longest.classList.toggle("is-on", mine.longest);
            draw();
            changed();
        });
        longest.setAttribute("data-ta", "longest");
        longest.setAttribute("aria-pressed", mine.longest ? "true" : "false");
        longest.classList.toggle("is-on", mine.longest);
        var one = button("Send", "Send this alert to the preview", function () { send(1); });
        one.setAttribute("data-ta", "send");
        one.classList.add("ss-btn--primary");
        var many = button(MANY + " in a row", "Send " + MANY + " of these at once, to see how the overlay handles a rush", function () { send(MANY); });
        many.setAttribute("data-ta", "many");
        fields.addEventListener("keydown", function (ev) {
            if (ev.key !== "Enter" || !ev.target || ev.target.tagName !== "INPUT") { return; }
            ev.preventDefault();
            send(1);
        });
        draw();

        return {
            node: node, values: values, focus: focus,
            setKind: function (id) {
                if (id === mine.kind || !kinds.some(function (k) { return k.id === id; })) { return; }
                mine.kind = id;
                draw();
            },
            /* why: why nothing can be sent now, or "". */
            setBlocked: function (why) {
                [one, many].forEach(function (b) { b.disabled = !!why; });
            }
        };
    }

    window.SporeTestAlert = { build: build, KEY: KEY, MANY: MANY };
})();
