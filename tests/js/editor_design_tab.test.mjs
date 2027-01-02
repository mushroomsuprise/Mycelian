// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// The Design tab of Spore Studio (assets/default_assets/spore_studio/editor.js renderProperties):
// section order and names, Style sub-groups (PROP_GROUPS), the on/off checklist, remembered
// open sections, openPropertySection() and the header card's ⋯ menu.

import test from "node:test";
import assert from "node:assert/strict";
import { bootEditor, blankModel, prop, setValue, buttonByText } from "./helpers/editor_env.mjs";
import { plain } from "./helpers/env.mjs";

async function blank(extra = {}, opts = {}) {
    return bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", extra) } }, opts));
}
const host = (s) => s.$("#ss-properties-host");
const sectionNames = (s) => host(s).querySelectorAll(":scope > details.ss-collapse > summary.ss-collapse__summary").map((x) => x.dataset.section);
function details(s, name) {
    const sum = host(s).querySelectorAll("summary.ss-collapse__summary").find((x) => x.dataset.section === name);
    return sum ? sum.parentNode : null;
}
const body = (s, name) => { const d = details(s, name); return d ? d.querySelector(".ss-collapse__body") : null; };
const groupNames = (root) => root.querySelectorAll(".ss-prop-group").map((g) => g.dataset.group);

// Props that make every conditional field show (the offset only exists for "offset", the game
// picker only for chosen games).
const SHOW_ALL = { clock: { timezone: "offset" }, game_panel: { game_source: "selected" } };

test("every block type: each schema field shows exactly once, in Content or Style as grouped", async () => {
    const s = await blank();
    const types = Object.keys(s.E.ELEMENT_PROP_SCHEMA);
    assert.ok(types.length >= 40, "all block types are checked");
    for (const type of types) {
        const el = await s.add(type, 10, 10, SHOW_ALL[type]);
        assert.ok(el, type + " can be added");
        const content = body(s, "Content");
        const style = body(s, "Style");
        for (const entry of s.E.ELEMENT_PROP_SCHEMA[type]) {
            const all = host(s).querySelectorAll('[data-prop="' + entry.key + '"]');
            // `when`: the field only shows while another setting gives it a purpose.
            const now = (k) => el.props[k] === undefined ? s.win.SporeStyleFields.unsetValue(s.E.ELEMENT_PROP_SCHEMA[type], k) : el.props[k];
            const hidden = Object.keys(entry.when || {}).some((k) => !entry.when[k].includes(now(k))) || !!(entry.whenSet && !el.props[entry.whenSet]) || !!(entry.shown && !entry.shown(el.props));
            assert.equal(all.length, hidden ? 0 : 1, type + "." + entry.key + (hidden ? " is hidden" : " shows once on the Design tab"));
            if (hidden) { continue; }
            const inContent = entry.group === s.E.CONTENT_GROUP || !!entry.in_content;
            const where = inContent ? content : style;
            assert.ok(where && where.contains(all[0]), type + "." + entry.key + " sits in " + (inContent ? "Content" : "Style"));
            if (entry.group && entry.group !== s.E.CONTENT_GROUP) {
                const group = all[0].closest(".ss-prop-group");
                assert.equal(group && group.dataset.group, entry.group, type + "." + entry.key + " is under its heading");
            }
        }
        s.E.removeElementAndDescendants(el.id);
        s.E.state.selectedId = null;
    }
});

test("PROP_GROUPS: grouped blocks put every Style field in a named group; long lists are grouped", async () => {
    const { E } = await blank();
    // Keys of the shared text lists may be missing on a block (no Align on the train meter).
    const shared = new Set(E.PG_TEXT.concat(E.PG_ALIGN, ["background_color"]));
    for (const type of Object.keys(E.PROP_GROUPS)) {
        const keys = new Set(E.ELEMENT_PROP_SCHEMA[type].map((e) => e.key));
        const spec = E.PROP_GROUPS[type];
        const listed = (spec.content || []).concat(...(spec.groups || []).map((g) => g[1]), ...(spec.settings || []).map((g) => g[1]));
        for (const k of listed) {
            assert.ok(keys.has(k) || shared.has(k), type + ": PROP_GROUPS lists " + k + ", which the block doesn't have");
        }
        if (spec.groups) {
            const groups = E.propGroupsFor(type, false);
            assert.ok(groups.every((g) => g.name && g.name !== "More"), type + ": every Style field has a group");
        }
    }
    for (const type of Object.keys(E.ELEMENT_PROP_SCHEMA)) {
        const style = E.ELEMENT_PROP_SCHEMA[type].filter((e) => e.group !== E.CONTENT_GROUP && !e.in_content);
        if (style.length > 10) {
            assert.ok(E.PROP_GROUPS[type] && E.PROP_GROUPS[type].groups, type + " has " + style.length + " Style fields and needs groups");
        }
        const n = E.propGroupsFor(type, false).reduce((a, g) => a + g.entries.length, 0) +
            E.propGroupsFor(type, true).reduce((a, g) => a + g.entries.length, 0);
        assert.equal(n, E.ELEMENT_PROP_SCHEMA[type].length, type + ": every field lands in exactly one place");
    }
    // The shared text list itself is not changed by the copies.
    assert.equal(E.TEXT_STYLE_SCHEMA.some((e) => e.group), false);
});

test("sections: Content, Style, Position, Visibility, Advanced divider, then Transformations ... Element info", async () => {
    const s = await blank();
    await s.add("poll");
    assert.deepEqual(sectionNames(s).slice(0, 4), ["Content", "Style", "Position", "Visibility"]);
    const names = sectionNames(s);
    assert.equal(names[names.length - 1], "Element info");
    assert.ok(names.indexOf("Transformations") > names.indexOf("Visibility"));
    // Rules (once Live data) live on the Behavior tab.
    assert.equal(names.includes("Live data"), false);
    assert.equal(names.includes("Appearance") || names.includes("Layout") || names.includes("Data feed") || names.includes("Element"), false);
    const divider = host(s).querySelector(".ss-prop-divider");
    assert.equal(divider.textContent, "Advanced");
    assert.equal(divider.nextElementSibling.querySelector("summary").dataset.section, "Transformations");
    // Poll words live in Content; Style is split into headings in PROP_GROUPS order.
    assert.ok(prop(body(s, "Content"), "Title"));
    assert.ok(prop(body(s, "Content"), "Footer note"));
    assert.deepEqual(groupNames(body(s, "Style")), ["Layout", "Show/hide", "Colors", "Text", "Bars & spacing", "Border & shadow", "Text effect"]);
    // How it behaves (D2): page rotation and what happens after a winner are Content settings, not looks.
    assert.deepEqual(groupNames(body(s, "Content")), ["Rotating pages", "After a winner"]);
    // Element info: plain labels, same id/category logic; the delete button sits there too.
    const info = body(s, "Element info");
    assert.ok(info.querySelectorAll(".ss-form-row label").find((l) => l.textContent === "Name (used in code)"));
    assert.ok(info.querySelectorAll(".ss-form-row label").find((l) => l.textContent === "Layer group"));
    assert.ok(info.querySelectorAll("button").find((b) => b.textContent === "Delete element"));
});

test("blocks with no content (shape) have no Content section; a text block shows its words on the header", async () => {
    const s = await blank();
    await s.add("container");
    assert.deepEqual(groupNames(body(s, "Content")), [], "a container has one thing in Content: how it arranges its blocks");
    assert.equal(details(s, "Content").querySelector(".ss-collapse__sum").textContent, "Free");
    await s.add("shape");
    assert.equal(details(s, "Content"), null);
    assert.equal(sectionNames(s)[0], "Style");
    const t = await s.add("text", 0, 0, { text: "Subs = Gitaroo Man Plat Run" });
    assert.equal(details(s, "Content").querySelector(".ss-collapse__sum").textContent, "“Subs = Gitaroo Man Plat…”");
    setValue(s.win, prop(body(s, "Content"), "Text").control, "Hello", ["change"]);
    assert.equal(t.props.text, "Hello");
    assert.equal(details(s, "Content").querySelector(".ss-collapse__sum").textContent, "“Hello”", "the summary follows the edit");
    // Wheel: slices and result under their own headings in Content.
    await s.add("wheel");
    assert.deepEqual(groupNames(body(s, "Content")), ["Slices", "Result", "Spin", "Sound"]);
    assert.deepEqual(groupNames(body(s, "Style")), ["Colors", "Text effect", "Result text"]);
    assert.match(details(s, "Content").querySelector(".ss-collapse__sum").textContent, /slices$/);
});

test("Show/hide toggles: a two-column checklist with short labels, expose chips, tooltips and undo", async () => {
    const s = await blank();
    const poll = await s.add("poll");
    const show = body(s, "Style").querySelector('.ss-prop-group[data-group="Show/hide"]');
    const list = show.querySelector(".ss-prop-checklist");
    assert.ok(list);
    const labels = list.querySelectorAll(".ss-form-prop__label").map((l) => l.textContent);
    assert.deepEqual(labels, ["Keywords", "Rank numbers", "Total votes", "Counts", "Percent", "Timer", "Timer bar", "Highlight the leader"]);
    const kw = prop(show, "Keywords");
    assert.equal(kw.wrap.dataset.prop, "show_keywords");
    assert.ok(kw.wrap.querySelector(".ss-form-prop__label").getAttribute("data-ss-tip"), "the tooltip stays");
    const before = !!poll.props.show_keywords;
    setValue(s.win, kw.control, !before, ["change"]);
    assert.equal(poll.props.show_keywords, !before);
    s.clock.tick(1000);
    s.E.undo();
    assert.equal(!!s.E.selectedElement().props.show_keywords, before, "undo puts the toggle back");
    // The Source Settings chip still works on a checklist row (when the exporter writes the field).
    const chip = prop(body(s, "Style").querySelector('.ss-prop-group[data-group="Show/hide"]'), "Keywords").expose;
    if (chip) {
        const was = chip.checked;
        setValue(s.win, chip, !was, ["change"]);
        assert.equal(s.E.selectedElement().source_settings_expose.show_keywords, !was);
    }
    // A lone toggle after other fields stays a row of its own in its group.
    const bars = body(s, "Style").querySelector('.ss-prop-group[data-group="Bars & spacing"] .ss-prop-checklist');
    assert.equal(bars.children.length, 1);
});

test("open sections are remembered per section across elements; old section names still count", async () => {
    const s = await blank();
    const a = await s.add("text");
    assert.equal(details(s, "Content").open, true, "Content opens the first time");
    assert.equal(details(s, "Style").open, true, "Style opens the first time");
    assert.equal(details(s, "Position").open, false);
    assert.equal(details(s, "Element info").open, false);
    details(s, "Position").querySelector("summary").click();
    details(s, "Style").querySelector("summary").click();
    const saved = JSON.parse(s.E.uiPrefGet("mycelian-spore-inspector-sections"));
    assert.equal(saved.Position, true);
    assert.equal(saved.Style, false);
    await s.add("counter");
    assert.equal(details(s, "Position").open, true, "Position stays open for the next element");
    assert.equal(details(s, "Style").open, false);
    s.select(a.id);
    assert.equal(details(s, "Position").open, true);
    // Saved under the names the panel used before.
    const old = await blank({}, { localStorage: { "mycelian-spore-inspector-sections": JSON.stringify({ Layout: true, Appearance: false, "Data feed": true }) } });
    await old.add("text");
    assert.equal(details(old, "Position").open, true);
    assert.equal(details(old, "Style").open, false);
    assert.equal(details(old, "Live data"), null, "an old Live data choice opens nothing on the Design tab");
});

test("openPropertySection opens a section by its new or old name and shows its tab", async () => {
    const s = await blank();
    assert.equal(s.E.openPropertySection("Style"), false, "nothing selected");
    await s.add("text");
    const api = s.win.SporeStudioEditor;
    assert.equal(typeof api.openPropertySection, "function");
    // Live data, feeds and rules are on the Behavior tab now: its first rule or + New rule.
    for (const name of ["Data feed", "live data", "feed", "Rules", "react"]) {
        s.win.SporeStudioShell.showInspectorTab("design");
        assert.equal(api.openPropertySection(name), true, name);
        assert.equal(s.win.SporeStudioShell.activeInspectorTab(), "behavior", name);
        assert.equal(s.doc.activeElement.textContent, "New rule", name + ": + New rule (no rules yet)");
    }
    s.E.selectedElement().data_feed = [{ id: "r1", source: { kind: "event", events: ["next_alert"] }, actions: [{ target: "set_text" }] }];
    s.E.renderBindings();
    assert.equal(api.openPropertySection("live data"), true);
    assert.equal(s.doc.activeElement.closest("[data-feed-id]").getAttribute("data-feed-id"), "r1", "the first rule's Edit button");
    assert.match(s.doc.activeElement.getAttribute("aria-label"), /^Edit/);
    assert.equal(api.openRules(), true);
    assert.equal(api.openPropertySection("Layout"), true);
    assert.equal(details(s, "Position").open, true);
    assert.equal(api.openPropertySection("element info"), true);
    assert.equal(details(s, "Element info").open, true);
    assert.equal(api.openPropertySection("Animations"), true);
    assert.equal(s.win.SporeStudioShell.activeInspectorTab(), "motion");
    // The Motion header is fixed open: focus its first field (Entrance), not the dead header (VI7).
    assert.equal(s.doc.activeElement.tagName, "SELECT");
    assert.ok(s.$("#ss-motion-host").contains(s.doc.activeElement));
    assert.equal(api.openPropertySection("Appearance"), true);
    assert.equal(s.win.SporeStudioShell.activeInspectorTab(), "design");
    assert.equal(api.openPropertySection("Outputs"), false, "a text block has no Outputs");
    assert.equal(api.openPropertySection("nonsense"), false);
    // A search jump is not a choice to remember.
    assert.equal(s.E.uiPrefGet("mycelian-spore-inspector-sections"), null);
});

test("header card: type and place, and a ⋯ menu (layer menu when present, else Duplicate / Delete)", async () => {
    const s = await blank();
    const box = await s.add("container");
    const t = await s.add("text", 0, 0, null, box.id);
    // Without the layer menu the header falls back to Duplicate / Delete.
    const layerItems = s.win.SporeStudioEditor.elementMenuItems;
    s.win.SporeStudioEditor.elementMenuItems = undefined;
    const head = host(s).querySelector(".ss-elhead");
    assert.equal(head.querySelector(".ss-elhead__sub").textContent, "Text · in " + box.id);
    const more = head.querySelector(".ss-elhead__more");
    assert.ok(more.getAttribute("aria-label"));
    more.click();
    const items = () => s.doc.querySelectorAll(".ss-menu .ss-menu__item").map((b) => b.querySelector(".ss-menu__label").textContent);
    assert.deepEqual(items(), ["Duplicate", "Delete"]);
    assert.equal(more.getAttribute("aria-expanded"), "true");
    s.doc.querySelectorAll(".ss-menu .ss-menu__item")[0].click();
    const count = s.E.state.model.elements.length;
    assert.equal(count, 3, "duplicated");
    s.select(t.id);
    host(s).querySelector(".ss-elhead__more").click();
    s.doc.querySelectorAll(".ss-menu .ss-menu__item")[1].click();
    assert.equal(s.E.state.model.elements.some((e) => e.id === t.id), false, "deleted");
    s.E.undo();
    assert.ok(s.E.state.model.elements.some((e) => e.id === t.id), "undo brings it back");
    // The layer context menu's items win when the facade offers them.
    s.win.SporeStudioEditor.elementMenuItems = layerItems;
    s.select(box.id);
    host(s).querySelector(".ss-elhead__more").click();
    assert.ok(items().includes("Bring to front") && items().includes("Rename…"), "the real layer menu");
    s.win.SporeStudioShell.closeMenu();
    let asked = null;
    s.win.SporeStudioEditor.elementMenuItems = (id) => { asked = id; return [{ label: "Rename…", onSelect() {} }]; };
    s.select(box.id);
    host(s).querySelector(".ss-elhead__more").click();
    assert.equal(asked, box.id);
    assert.deepEqual(items(), ["Rename…"]);
});


/* ------------------------------------------------------------------ design QA round (D-bugs) */

test("D2: timing, playback, sound, counts and refresh settings sit in Content; Style keeps the looks", async () => {
    const s = await blank();
    const expect = {
        shoutout_card: [["Timing & clip"], "so_seconds"],
        instant_replay: [["Playback"], "replay_volume"],
        video: [["Playback", "Sound"], "autoplay"],
        audio: [["Sound"], "volume"],
        wheel: [["Spin", "Sound"], "spin_ms"],
        train_meter: [["Options"], "window_s"],
        leaderboard: [["Updates"], "refresh_s"],
        embed: [["Updates"], "refresh_seconds"],
        subathon_timer: [["Options"], "subathon_autostart"],
        emote_rain: [["Limits", "Burst"], "burst_emotes"],
        confetti: [["Burst"], "particle_count"],
        viewer_queue: [["Options"], "vq_rows"],
        credits: [["Roll"], "scroll_speed"],
        prediction: [["After the result"], "autohide_seconds"]
    };
    for (const [type, [groups, key]] of Object.entries(expect)) {
        const el = await s.add(type);
        for (const g of groups) { assert.ok(groupNames(body(s, "Content")).includes(g), type + ": " + g + " is in Content"); }
        assert.ok(body(s, "Content").querySelector('[data-prop="' + key + '"]'), type + "." + key + " is in Content");
        const style = body(s, "Style");
        if (style) { for (const g of groups) { assert.equal(groupNames(style).includes(g), false, type + ": no " + g + " in Style"); } }
        s.E.removeElementAndDescendants(el.id);
        s.E.state.selectedId = null;
    }
    // The instant replay's picture fit is a look and stays in Style.
    await s.add("instant_replay");
    assert.ok(body(s, "Style").querySelector('[data-prop="video_fit"]'));
});

test("D3/D5: selects show plain words, the saved value stays the keyword", async () => {
    const s = await blank();
    const optionLabels = (sel) => sel.options.map((o) => [o.value, o.textContent]);
    const clock = await s.add("clock");
    const tz = prop(body(s, "Content"), "Timezone");
    assert.deepEqual(optionLabels(tz.control).filter((o) => o[0]), [["local", "This computer"], ["named", "Another place"], ["utc", "UTC"], ["offset", "UTC + offset"]]);
    assert.match(tz.wrap.querySelector(".ss-form-prop__label").getAttribute("data-ss-tip"), /PC running OBS/);
    assert.doesNotMatch(tz.wrap.querySelector(".ss-form-prop__label").getAttribute("data-ss-tip"), /viewer clock/);
    setValue(s.win, tz.control, "utc", ["change"]);
    assert.equal(clock.props.timezone, "utc");
    const wheel = await s.add("wheel");
    const easing = prop(body(s, "Content"), "Easing").control;
    assert.ok(optionLabels(easing).some((o) => o[0] === "ease-out" && o[1] === "Slow finish"));
    assert.ok(optionLabels(easing).every((o) => o[0] === "" || o[0] !== o[1]), "no raw keyword shown");
    setValue(s.win, easing, "ease-in-out", ["change"]);
    assert.equal(wheel.props.easing, "ease-in-out");
    await s.add("leaderboard");
    assert.ok(optionLabels(prop(body(s, "Content"), "Period").control).some((o) => o[0] === "all" && o[1] === "All time"));
    // Every schema select across the blocks: no option shows its raw lowercase keyword.
    for (const [type, entries] of Object.entries(s.E.ELEMENT_PROP_SCHEMA)) {
        for (const e of entries) {
            if (e.type !== "select") { continue; }
            for (const o of e.options) {
                assert.equal(typeof o, "object", type + "." + e.key + " option " + o + " has a label");
            }
        }
    }
});

test("D6/D9/D16/D20: names don't collide and copy is plain", async () => {
    const s = await blank();
    await s.add("text");
    assert.ok(body(s, "Style").querySelectorAll(".ss-style-prop .ss-form-prop__label").every((l) => l.textContent === "Text style"));
    const infoTip = details(s, "Element info").querySelector("summary").getAttribute("data-ss-tip");
    assert.doesNotMatch(infoTip, /Drag|Alt/);
    const chipTip = body(s, "Style").querySelector(".ss-form-prop__expose").getAttribute("data-ss-tip");
    assert.match(chipTip, /fixed in the overlay/);
    await s.add("progress_bar");
    assert.ok(groupNames(body(s, "Style")).includes("Fill animation"));
    assert.equal(groupNames(body(s, "Style")).includes("Motion"), false);
    await s.add("poll");
    assert.ok(prop(body(s, "Style"), "Poll look"));
    // A Show rule that is turned off: Auto says visible because no Show rule is on.
    const t = await s.add("text");
    t.bindings = [{ id: "b1", event: "follow", action: "show", enabled: false }];
    s.E.renderProperties();
    const vis = body(s, "Visibility").querySelector("select");
    assert.equal(vis.options[0].textContent, "Auto: visible (no Show rule turned on)");
});

test("D11: gradient stops are labelled, stay in order, and the last two can't be removed", async () => {
    const s = await blank();
    const g = await s.add("gradient");
    const content = () => body(s, "Content");
    const rows = () => content().querySelectorAll(".ss-gradient-stop-row:not(.ss-gradient-stop-row--head)");
    assert.ok(content().querySelector(".ss-gradient-stop-row--head").textContent.includes("Position"));
    assert.equal(rows()[0].querySelector("input[type='number']").getAttribute("aria-label"), "Stop 1 position (%)");
    assert.equal(rows()[0].querySelector("button.ss-btn--ghost").disabled, true, "two stops: neither can be removed");
    // Add goes into the widest gap, in order, and takes focus.
    buttonByText(content(), "+ Add stop").click();
    assert.deepEqual(plain(g.props.color_stops.map((x) => x.stop)), [0, 50, 100]);
    assert.ok(s.doc.activeElement === rows()[1].querySelector("input[type='number']"), "the new stop's position has focus");
    setValue(s.win, rows()[1].querySelector("input[type='number']"), "90", ["change"]);
    setValue(s.win, rows()[0].querySelector("input[type='number']"), "95", ["change"]);
    assert.deepEqual(plain(g.props.color_stops.map((x) => x.stop)), [90, 95, 100], "stops sort by position");
    // Remove one: focus moves to the row that took its place.
    rows()[0].querySelector("button.ss-btn--ghost").click();
    assert.equal(g.props.color_stops.length, 2);
    assert.ok(s.doc.activeElement && s.doc.activeElement !== s.doc.body, "focus stays in the list (D14)");
    rows()[0].querySelector("button.ss-btn--ghost").click();
    assert.equal(g.props.color_stops.length, 2, "a gradient keeps two stops");
});

test("D12: closed Content summaries say something useful", async () => {
    const s = await blank();
    const sum = () => details(s, "Content").querySelector(".ss-collapse__sum").textContent;
    await s.add("counter");
    assert.equal(sum(), "“{value}”");
    await s.add("timer");
    assert.match(sum(), /^Count down · \d+:\d\d$/);
    await s.add("progress_bar");
    assert.equal(sum(), "No counter picked");
    await s.add("list");
    assert.equal(sum(), "8 rows");
    await s.add("trivia");
    assert.equal(sum(), "“Trivia”");
    await s.add("image");
    assert.equal(sum(), "No file yet");
    await s.add("prediction");
    assert.doesNotMatch(sum(), /locked/i);
    // VI8: these were blank.
    await s.add("poll");
    assert.equal(sum(), "Up to 6 options");
    await s.add("confetti");
    assert.equal(sum(), "150 pieces a burst");
    await s.add("emote_rain");
    assert.equal(sum(), "Emotes from chat");
    await s.add("embed");
    assert.equal(sum(), "No web address yet");
    await s.add("game_panel");
    assert.equal(sum(), "No game picked");
    const cam = await s.add("cam_frame");
    assert.equal(sum(), "No name tag");
    cam.props.frame_label = "Steven";
    s.select(cam.id);
    assert.equal(sum(), "“Steven”");
});

test("VI9: emote rain's movement field isn't called Motion (that's a tab)", async () => {
    const s = await blank();
    await s.add("emote_rain");
    const labels = s.$$("#ss-properties-host label").map((l) => l.textContent.trim());
    assert.ok(labels.includes("How they move"), labels.join(", "));
    assert.ok(!labels.includes("Motion"));
});

test("D13: the Source Settings legend sits in Content when Content has the chips", async () => {
    const s = await blank();
    for (const type of ["counter", "wheel", "timer", "progress_bar", "list"]) {
        await s.add(type);
        assert.ok(body(s, "Content").querySelector(".ss-expose-legend"), type + ": legend in Content");
        const style = body(s, "Style");
        assert.ok(!style || !style.querySelector(".ss-expose-legend"), type + ": explained once");
    }
});

test("D19: the timer's preset format has its own Source Settings chip", async () => {
    const s = await blank();
    const t = await s.add("timer");
    const fmt = prop(body(s, "Content"), "Format");
    assert.ok(fmt && fmt.expose, "the preset list carries the chip");
    assert.equal(fmt.wrap.dataset.prop, "format");
    setValue(s.win, fmt.expose, false, ["change"]);
    assert.equal(t.source_settings_expose.format, false);
    s.E.renderProperties();
    assert.equal(prop(body(s, "Content"), "Format").expose.checked, false, "turning it off sticks without picking Custom");
});

test("D14: renaming in Element info keeps focus on the Name field", async () => {
    const s = await blank();
    const t = await s.add("text");
    const name = () => body(s, "Element info").querySelectorAll(".ss-form-row").find((r) => r.querySelector("label").textContent === "Name (used in code)").querySelector("input");
    name().focus();
    setValue(s.win, name(), "headline", ["change"]);
    assert.equal(t.id, "headline");
    assert.ok(s.doc.activeElement === name(), "focus is back on the Name field, not the page");
});
