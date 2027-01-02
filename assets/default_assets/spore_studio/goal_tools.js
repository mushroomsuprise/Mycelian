/*
 * Spore Studio goal tools: "Add a counter for this bar" in the Progress bar block. A bar without a
 * counter stays empty, so one click makes the counter, links it, writes the goal behind the count
 * and adds the rule that counts.
 *
 * editor.js hands in the form helpers and adds the block (addCounterForBar), so nothing here knows
 * the editor's state.
 */
(function () {
    "use strict";

    /* `recipe`: the Counter block's recipe that counts it (data_feed_registry.py); "" adds no rule. */
    var KINDS = [
        { value: "count_subs", label: "Subs, resubs and gifted subs", words: "subs", id: "sub_goal" },
        { value: "count_follows", label: "Follows", words: "follows", id: "follow_goal" },
        { value: "count_bits", label: "Bits", words: "bits", id: "bits_goal" },
        { value: "count_tips", label: "Tips", words: "tips", id: "tip_goal" },
        { value: "", label: "Nothing yet, I'll add a rule myself", words: "", id: "goal_counter" }
    ];
    var COUNTER_HEIGHT = 32;
    var GAP = 8;
    var picked = KINDS[0].value;

    function kind(id) { return KINDS.filter(function (k) { return k.value === id; })[0] || KINDS[0]; }

    /* The number the bar is full at, or null when another counter decides it. */
    function fixedMax(source) {
        var max = Number(source && source.max);
        return source && source.max_kind !== "counter" && max > 0 && isFinite(max) ? max : null;
    }

    /* The counter a bar gets: right above it (below when there is no room), as wide as the bar. */
    function counterSpec(bar, id) {
        var k = kind(id);
        var pos = bar.position || {};
        var size = bar.size || {};
        var y = (Number(pos.y) || 0) - COUNTER_HEIGHT - GAP;
        var max = fixedMax(bar.progress_source);
        return {
            idPrefix: k.id,
            recipe: k.value,
            x: Number(pos.x) || 0,
            y: y >= 0 ? y : (Number(pos.y) || 0) + (Number(size.h) || 0) + GAP,
            size: { w: Math.max(120, Number(size.w) || 0), h: COUNTER_HEIGHT },
            counter: {
                initial_value: 0,
                persist: true,
                // The goal as text, not as the counter's Max: a count may go past the goal.
                format: "{value}" + (max == null ? "" : " / " + max) + (k.words ? " " + k.words : "")
            },
            props: { font_size: 22 }
        };
    }

    /* After a new Max on the bar, its counter says the new goal: "12 / 50" becomes "12 / 75", and
       a counter with the old number as its own Max gets the new one. */
    function followMax(el, oldMax, newMax) {
        var counter = el && el.counter;
        if (!counter || counter.progressive || !(oldMax > 0) || !(newMax > 0)) { return; }
        if (counter.max != null && counter.max !== "" && Number(counter.max) === Number(oldMax)) { counter.max = newMax; }
        var format = String(counter.format || "").replace(/(\/\s*)(\d+)(?![\d.,])/g, function (all, slash, n) {
            return Number(n) === Number(oldMax) ? slash + newMax : all;
        });
        if (format !== counter.format && counter.format) {
            counter.format = format;
            if (el.props) { el.props.text = format; }
        }
    }

    /* Instead of the rows below when a rule sets the bar, such as "Follower goal from the real total". */
    function filledByRule(host) {
        var note = document.createElement("div");
        note.className = "ss-binding-row__hint";
        note.textContent = "A rule on the Behavior tab fills this bar, so it needs no counter.";
        host.appendChild(note);
    }

    /* Under "Counter that fills the bar" while none is picked. */
    function addCounterRows(host, kit, add) {
        var note = document.createElement("div");
        note.className = "ss-binding-row__hint";
        note.textContent = "No counter fills this bar yet, so it stays empty on stream.";
        host.appendChild(note);
        host.appendChild(kit.plainRow("What it counts", kit.select(KINDS, picked, function (v) { picked = v; }),
            "The new counter gets a rule that counts this. Change it later on the counter's Behavior tab."));
        var button = document.createElement("button");
        button.type = "button";
        button.className = "ss-btn ss-btn--primary ss-goal-add";
        button.textContent = "Add a counter for this bar";
        button.title = "Adds a Counter block above the bar that fills it. The count is remembered after a refresh.";
        button.addEventListener("click", function () { add(picked); });
        host.appendChild(button);
    }

    /* A Counter whose text shows {max} while it has none: a line that says what to do. */
    function missingMax(counter) {
        if (!counter || String(counter.format || "").indexOf("{max}") < 0) { return ""; }
        var goals = counter.progressive && (counter.goals || []).some(function (g) { return g !== "" && g != null && isFinite(Number(g)); });
        if (goals || (counter.max != null && counter.max !== "")) { return ""; }
        return "{max} shows nothing yet: set Max above.";
    }

    window.SporeGoalTools = {
        KINDS: KINDS, counterSpec: counterSpec, followMax: followMax, addCounterRows: addCounterRows, filledByRule: filledByRule, missingMax: missingMax
    };
})();
