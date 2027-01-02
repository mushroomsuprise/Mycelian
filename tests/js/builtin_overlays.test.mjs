// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// The hand-written overlays that ship with Mycelian, each opened with its own shipped settings.
// A small stand-in server answers what the pages ask for (settings, saved data), and storage and
// clock carry over, so a page can be reloaded the way OBS does it.

import test from "node:test";
import assert from "node:assert/strict";
import { readSource, run, makeWindow, makeIo, makeFetch, settle, FakeClock } from "./helpers/env.mjs";
import { renderJinja } from "./helpers/overlay_runner.mjs";

/* One Mycelian (settings and database) and the browsers that open its overlays. */
function makeServer(name, changes = {}) {
    const config = JSON.parse(readSource(`templates/template_configs/${name}.json`));
    const server = {
        clock: new FakeClock(), db: {}, readable: true, pages: [],
        set(values) { for (const e of config.elements) { if (e.id in values) { e.value = values[e.id]; } } },
        // Save in Source Settings
        async save(values) {
            server.set(values);
            for (const p of server.pages) { p.socket._recv("template_config_updated", { template: name }); }
            await settle();
        },
        send(event, data) { for (const p of server.pages) { p.socket._recv(event, data); } },
        // remote: a computer that may read the database but not write it
        async open({ storage = {}, query = "", remote = false } = {}) {
            const values = Object.fromEntries(config.elements.filter((e) => e.id).map((e) => [e.id, e.value]));
            const html = renderJinja(readSource(`templates/${name}.html`), values);
            const body = html.slice(html.indexOf(">", html.search(/<body[\s>]/i)) + 1, html.lastIndexOf("</body>"));
            const win = makeWindow({ url: `http://127.0.0.1:5000/${name}${query}`, clock: server.clock,
                localStorage: storage, fetch: makeFetch([["/api/all-template-configs", () => ({ [name]: config })], ["/api/template-config/", () => config]]) });
            win.document.body.innerHTML = body.replace(/<script[^>]*>[\s\S]*?<\/script>/gi, "");
            const socket = makeIo()("http://x");
            const emit = socket.emit;
            socket.emit = (event, data) => {
                emit.call(socket, event, data);
                if (event === "set_data" && !remote) { server.db[data.path] = structuredClone(data.data); }
                if (event === "get_data") {
                    const reply = server.readable ? { ...(server.db[data.path] || {}), path: data.path } : { error: "unreadable", path: data.path };
                    server.clock.setTimeout(() => { if (page.open) { socket._recv("get_data", reply); } }, 5);
                }
                return socket;
            };
            win.MycelianLog = { init() {}, log() {}, warn() {}, error() {} };
            win.MycelianOverlay = { connect: () => socket };
            const page = { win, socket, doc: win.document, open: true,
                get: (code) => { run(win, `window.__v = (${code});`); return win.__v; },
                text: (id) => win.document.getElementById(id).textContent,
                close: () => { page.open = false; server.pages.splice(server.pages.indexOf(page), 1); },
                storage: () => Object.fromEntries(win.localStorage._m) };
            for (const m of html.matchAll(/<script(?![^>]*\bsrc\s*=)[^>]*>([\s\S]*?)<\/script>/gi)) { run(win, m[1]); }
            server.pages.push(page);
            await settle();
            socket.connect();
            server.clock.tick(3000);
            await settle();
            return page;
        },
        async reload(page, opts = {}) { page.close(); return server.open({ storage: page.storage(), ...opts }); },
    };
    server.set(changes);
    return server;
}

const cheer = (bits, more) => ({ type: "bits", username: "Fan", amt_cheered: bits, ...more });
const gift = (subs, more) => ({ type: "giftsub", username: "Fan", gift_qty: subs, tier: 1, ...more });

const BARS = [
    { name: "bitbar", add: cheer, value: "bitbarData.currentBits", start: "DefaultCurrentBits", unit: "bits" },
    { name: "subbar", add: gift, value: "subbarData.currentSubs", start: "DefaultCurrentSubs", unit: "subs" },
];

/* ------------------------------------------------------------------ bars: progress */

for (const { name, add, value, start, unit } of BARS) {
    const goal = "DefaultGoal";

    test(`${name}: progress survives a refresh, an OBS without storage and a settings save`, async () => {
        const server = makeServer(name, { [goal]: 1000 });
        let page = await server.open();
        server.send("instant_alert", add(40));
        server.clock.tick(3000);
        assert.equal(page.get(value), 40);
        page = await server.reload(page);
        assert.equal(page.get(value), 40);
        assert.equal(page.text("progressText"), `40/1000 ${unit}`);
        page = await server.reload(page, { storage: {} });  // another computer, or OBS with its cache cleared
        assert.equal(page.get(value), 40);
        await server.save({ DefaultTitle: "New title" });
        assert.equal(page.get(value), 40);
    });

    test(`${name}: a source opened later shows what the other one counted`, async () => {
        const server = makeServer(name, { [goal]: 1000 });
        const first = await server.open();
        const second = await server.open();
        server.send("instant_alert", add(10));
        server.clock.tick(3000);
        second.close();
        server.send("instant_alert", add(5));
        server.clock.tick(3000);
        const again = await server.open({ storage: second.storage() });
        assert.deepEqual([first.get(value), again.get(value)], [15, 15]);
    });

    test(`${name}: on a second computer, which may not write the database, progress stays too`, async () => {
        const server = makeServer(name, { [goal]: 1000 });
        let page = await server.open({ remote: true });
        server.send("instant_alert", add(30));
        server.clock.tick(3000);
        page = await server.reload(page, { remote: true });
        assert.equal(page.get(value), 30);
    });

    test(`${name}: starts over when the user resets it or changes the start value`, async () => {
        const server = makeServer(name, { [goal]: 1000 });
        let page = await server.open();
        server.send("instant_alert", add(40));
        server.clock.tick(3000);
        await server.save({ [start]: 7 });
        assert.equal(page.get(value), 7);
        server.send("instant_alert", add(1));
        server.clock.tick(3000);
        server.send(`${name}_reset`, {});
        page = await server.reload(page);
        assert.equal(page.get(value), 7);
        page.close();
        server.set({ [start]: 20 });  // changed while OBS was closed
        page = await server.open({ storage: page.storage() });
        assert.equal(page.get(value), 20);
    });

    test(`${name}: reset uses the settings of now, not those the page was opened with`, async () => {
        const server = makeServer(name, { [goal]: 1000 });
        const page = await server.open();
        await server.save({ [goal]: 500, DefaultTitle: "New title" });
        server.send("instant_alert", add(40));
        server.clock.tick(3000);
        server.send(`${name}_reset`, {});
        assert.equal(page.text("progressText"), `0/500 ${unit}`);
        assert.equal(page.text(`${name}Title`), "New title");
    });

    test(`${name}: nothing is saved while the saved progress can't be read`, async () => {
        const server = makeServer(name, { [goal]: 1000 });
        let page = await server.open();
        server.send("instant_alert", add(40));
        server.clock.tick(3000);
        server.readable = false;
        page = await server.reload(page, { storage: {} });
        server.send("instant_alert", add(5));
        server.clock.tick(3000);
        assert.equal(Object.values(server.db)[0][value.split(".")[1]], 40);
        server.readable = true;
        server.clock.tick(6000);  // it asks again
        assert.equal(page.get(value), 45);
        page = await server.reload(page);
        assert.equal(page.get(value), 45);
    });

    test(`${name}: progress an older version kept in the browser is taken over`, async () => {
        const server = makeServer(name, { [goal]: 1000 });
        const old = { [value.split(".")[1]]: 33, goal: 1000, title: "x", message: "y", timestamp: 1_600_000_000_000 };
        const page = await server.open({ storage: { [`${name}_state`]: JSON.stringify(old) } });
        assert.equal(page.get(value), 33);
        const elsewhere = await server.open();
        assert.equal(elsewhere.get(value), 33);
    });

    test(`${name}: previews and the event simulator don't change the saved progress`, async () => {
        const server = makeServer(name, { [goal]: 1000 });
        let page = await server.open();
        server.send("instant_alert", add(40));
        server.clock.tick(3000);
        const saved = JSON.stringify(server.db);
        const preview = await server.open({ query: "?__preview_token=t" });
        assert.equal(preview.get(value), 40);
        server.send("instant_alert", add(500, { simulated: true }));
        server.clock.tick(3000);
        assert.deepEqual(preview.storage(), {});
        preview.close();
        assert.equal(JSON.stringify(server.db), saved);
        page = await server.reload(page);
        assert.equal(page.get(value), 40);
    });

    test(`${name}: a full bar still resets itself when the page was reloaded while it waited`, async () => {
        const server = makeServer(name, { [goal]: 50, AutoReset: true, ResetDelay: 20 });
        let page = await server.open();
        server.send("instant_alert", add(60));
        server.clock.tick(5000);
        page = await server.reload(page);
        assert.equal(page.get(value), 60);
        server.clock.tick(21000);
        assert.equal(page.get(value), 0);
    });

    test(`${name}: uses the container background, padding and corners from the settings`, async () => {
        const server = makeServer(name, { ContainerBG: "#112233", ContainerPadding: 17, ContainerRadius: 9 });
        const page = await server.open();
        const { style } = page.doc.getElementById(`${name}Container`);
        assert.deepEqual([style.background, style.padding, style.borderRadius], ["#112233", "17px", "9px"]);
        await server.save({ ContainerBG: "#445566" });
        assert.equal(style.background, "#445566");
    });

    test(`${name}: offers its reset in Source Controls and connectors`, () => {
        const config = JSON.parse(readSource(`templates/template_configs/${name}.json`));
        assert.equal(config.dynamic_controls.elements.find((e) => e.type === "button").action, "reset");
        assert.equal(config.connector_actions.reset.trigger, "reset");
    });
}

test("the bit bar shows removed bits with one minus sign", async () => {
    const server = makeServer("bitbar");
    const page = await server.open();
    server.send("bitbar_add_bits", { bits_amount: 300 });
    assert.equal(page.text("bitIndicator"), "+300 bits");
    server.clock.tick(3000);
    server.send("bitbar_remove_bits", { bits_amount: 100 });
    assert.equal(page.text("bitIndicator"), "-100 bits");
    assert.equal(page.get("bitbarData.currentBits"), 200);
});

/* ------------------------------------------------------------------ counter */

const count = (page) => page.text("counterText");

test("the counter keeps its count through a refresh and a settings save", async () => {
    const server = makeServer("counter");
    let page = await server.open();
    for (let i = 0; i < 5; i++) { server.send("counter_increment", {}); server.clock.tick(2000); }
    assert.equal(count(page), "Counter: 5");
    page = await server.reload(page);
    assert.equal(count(page), "Counter: 5");
    page = await server.reload(page, { storage: {} });
    assert.equal(count(page), "Counter: 5");
    await server.save({ FontSize: 99 });
    server.clock.tick(2000);
    assert.equal(count(page), "Counter: 5");
});

test("the counter starts over when its message setting changes, also while OBS is closed", async () => {
    const server = makeServer("counter");
    let page = await server.open();
    server.send("counter_update", { value: 12 });
    await server.save({ Message: "Deaths: 3" });
    server.clock.tick(2000);
    assert.equal(count(page), "Deaths: 3");
    server.send("counter_increment", {});
    page.close();
    server.set({ Message: "Wins: 1" });
    page = await server.open({ storage: page.storage() });
    assert.equal(count(page), "Wins: 1");
});

test("the counter takes over the count an older version kept in the browser", async () => {
    const server = makeServer("counter");
    const old = JSON.stringify({ message: "Counter: 8", lastUpdate: 1, timestamp: 1_600_000_000_000 });
    const page = await server.open({ storage: { counter_state: old } });
    assert.equal(count(page), "Counter: 8");
    assert.equal(count(await server.open()), "Counter: 8");
});

test("the counter counts changes that arrive before the saved count does", async () => {
    const server = makeServer("counter");
    let page = await server.open();
    server.send("counter_update", { value: 10 });
    server.readable = false;
    page = await server.reload(page, { storage: {} });
    server.send("counter_increment", {});
    server.readable = true;
    server.clock.tick(6000);
    assert.equal(count(page), "Counter: 11");
});

test("the counter counts two changes that come together", async () => {
    const server = makeServer("counter");
    const page = await server.open();
    server.send("counter_update", { value: 1 });
    server.clock.tick(2000);
    server.send("counter_increase_counter", { increment_value: 3 });
    server.send("counter_increase_counter", { increment_value: 3 });
    server.clock.tick(2000);
    assert.equal(count(page), "Counter: 7");
});

test("the counter resets to the value the connector asks for, also below zero", async () => {
    const server = makeServer("counter");
    const page = await server.open();
    const now = () => { server.clock.tick(2000); return count(page); };
    server.send("counter_reset_counter", { reset_value: 50 });
    assert.equal(now(), "Counter: 50");
    server.send("counter_reset_counter", { reset_value: -5 });
    assert.equal(now(), "Counter: -5");
    server.send("counter_increment", {});
    assert.equal(now(), "Counter: -4");
    server.send("counter_decrement", {});
    assert.equal(now(), "Counter: -4");  // minus stops at zero, it doesn't jump there
    server.send("counter_reset", {});
    assert.equal(now(), "Counter: 0");
});

test("the counter uses the text shadow and background corners from the settings", async () => {
    const server = makeServer("counter", { ShowBackground: true, BackgroundRadius: 12 });
    const page = await server.open();
    const shadow = page.get("document.getElementById('counterText').style.textShadow");
    assert.equal(shadow, "2px 2px 4px rgba(0,0,0,0.8)");
    assert.equal(page.doc.querySelector(".counter-background").style.borderRadius, "12px");
});

/* ------------------------------------------------------------------ title */

const openTitle = async () => {
    const server = makeServer("title");
    const page = await server.open();
    server.send("streamer-info", { user_id: "1", current_category: "Chess" });
    server.clock.tick(2000);
    return [server, page, () => page.text("titleText")];
};
const follow = (name, more) => ({ title_text: `${name} just followed!`, display_duration: 10, set_custom: false, ...more });

test("after two timed titles that overlap, the title goes back to the category", async () => {
    const [server, , shown] = await openTitle();
    server.send("title_change_title", follow("Ann"));
    server.clock.tick(4000);
    server.send("title_change_title", follow("Bob"));
    server.clock.tick(9000);
    assert.equal(shown(), "Bob just followed!");
    server.clock.tick(5000);
    assert.equal(shown(), "Chess");
    server.send("twitch_data_update", { current_category: "Just Chatting" });
    server.clock.tick(3000);
    assert.equal(shown(), "Just Chatting");
});

test("a refresh between two timed titles doesn't change what comes back", async () => {
    const [server, page] = await openTitle();
    server.send("title_change_title", follow("Ann"));
    const again = await server.reload(page);
    server.send("title_change_title", follow("Bob"));
    server.clock.tick(12000);
    assert.equal(again.get("titleData.showCategory"), true);
});

test("Show Category switched during a timed title is what comes back after it", async () => {
    const [server, page] = await openTitle();
    server.send("title_change_title", follow("Ann"));
    server.send("title_toggle_show_category", { enabled: false });
    server.send("title_change_title", follow("Bob"));
    server.clock.tick(12000);
    assert.equal(page.get("titleData.showCategory"), false);
});

test("a title wipe moves the way its name says", async () => {
    const [, page] = await openTitle();
    const moves = (direction) => page.get(`(settings.wipeDirection = '${direction}', JSON.stringify(wipeOffsets()))`);
    const wipe = (axis, enter, exit) => JSON.stringify({ axis, enter, exit });
    assert.equal(moves("left-to-right"), wipe("X", "-100%", "100%"));
    assert.equal(moves("right-to-left"), wipe("X", "100%", "-100%"));
    assert.equal(moves("top-to-bottom"), wipe("Y", "-100%", "100%"));
    assert.equal(moves("bottom-to-top"), wipe("Y", "100%", "-100%"));
});

/* ------------------------------------------------------------------ Bit Boss */

test("Bit Boss plays the death sound once and ignores the excluded users", async () => {
    const server = makeServer("bitboss");
    const page = await server.open();
    assert.equal(page.doc.getElementById("deathAudio").hasAttribute("loop"), false);
    const counts = (name) => page.get(`shouldProcessAlert({ type: 'bits', username: '${name}', amt_cheered: 100 })`);
    assert.deepEqual([counts("StreamElements"), counts("Fan")], [false, true]);
    await server.save({ ExcludedUsers: "Fan, 'other'" });
    assert.deepEqual([counts("Fan"), counts("Other"), counts("StreamElements")], [false, false, true]);
});

test("a Bit Boss without a Twitch account gets the default picture", async () => {
    const server = makeServer("bitboss");
    const page = await server.open();
    const picture = page.get("defaultAvatar");
    const avatarOf = (name) => server.send("twitch-api-response", { requestId: `boss-avatar-${name}`, success: true,
        data: { data: [{ login: name, profile_image_url: `https://x/${name}.png` }] } });
    server.send("instant_alert", { ...cheer(99999), username: "alice" });
    avatarOf("alice");
    server.clock.tick(15000);
    assert.equal(page.get("currentBoss.avatar"), "https://x/alice.png");
    const hp = page.get("currentBoss.currentHP");
    server.send("bitboss_kill_boss", {});
    assert.equal(page.text("damageIndicator"), `-${hp}`);  // what the old boss had left
    avatarOf("alice");  // a late answer about the boss before
    server.clock.tick(15000);
    assert.equal(page.get("currentBoss.avatar"), picture);
    assert.equal(page.doc.getElementById("bossAvatar").src, picture);
    server.send("instant_alert", { ...cheer(99999), username: "Anonymous", anonymous: true });
    server.clock.tick(15000);
    assert.deepEqual([page.get("currentBoss.name"), page.get("currentBoss.avatar")], ["Anonymous", picture]);
});

/* ------------------------------------------------------------------ roulette */

test("the roulette lands on the option with that number when others are turned off", async () => {
    const server = makeServer("roulette", { Option2Enabled: false });
    const page = await server.open();
    const land = (n) => {
        server.send("roulette_land_on_option", { target_option: String(n) });
        server.clock.tick(60000);
        return page.get("rouletteData.lastResult");
    };
    assert.equal(land(5), page.get("optionNames[4]"));
    assert.equal(land(25), page.get("optionNames[24]"));
    page.get("rouletteData.lastResult = null");
    assert.equal(land(2), null);  // turned off: the wheel doesn't spin
    assert.equal(page.get("rouletteData.isSpinning"), false);
    assert.ok(page.win.__console.some(([kind, a]) => kind === "warn" && /turned off/.test(a[0])));
    server.send("roulette_update", { options: ["A", "B", "C"], colors: ["#111", "#222", "#333"] });
    assert.equal(land(2), "B");  // options sent by someone else count by their place
});

test("the roulette applies a new result sound volume at once", async () => {
    const server = makeServer("roulette", { EnableSound: true, ResultSoundFile: "result.mp3", ResultSoundVolume: 0.2 });
    const page = await server.open();
    await server.save({ ResultSoundVolume: 0.7 });
    assert.equal(page.get("resultAudio.volume"), 0.7);
});

test("the roulette shows its default result text while there is no result", async () => {
    const server = makeServer("roulette", { DefaultResultText: "Spin me", AutoHideWheel: false });
    const page = await server.open();
    const shown = () => [page.text("resultDisplay"), page.doc.getElementById("resultDisplay").classList.contains("placeholder")];
    assert.deepEqual(shown(), ["Spin me", true]);
    server.send("roulette_land_on_option", { target_option: "1" });
    for (let i = 0; i < 60 && !page.get("rouletteData.lastResult"); i++) { server.clock.tick(1000); }
    server.clock.tick(700);
    assert.deepEqual(shown(), [page.get("optionNames[0]"), false]);
    server.clock.tick(60000);
    assert.deepEqual(shown(), ["Spin me", true]);
    await server.save({ DefaultResultText: "" });
    assert.deepEqual(shown(), ["", false]);
});

/* ------------------------------------------------------------------ Spotify */

const song = (playing, more) => ({ track_name: "Moss", artist_name: "The Spores", is_playing: playing,
    track_length_seconds: 100, current_tracktime_seconds: 5, ...more });
const nothing = { track_name: "Nothing playing", artist_name: "Nothing playing", is_playing: false };

test("the Spotify widget stays when Hide When Nothing Playing is off", async () => {
    const server = makeServer("spotify", { HideWhenNotPlaying: false, NothingPlayingOpacity: 0.4 });
    const page = await server.open();
    const box = page.doc.getElementById("spotify-container");
    const play = (data) => { server.send("spotify_data_update", data); server.clock.tick(3000); };
    const state = () => [box.classList.contains("visible"), box.classList.contains("hidden"), String(box.style.opacity)];
    play(song(false));
    assert.deepEqual(state(), [true, false, ""]);
    play(nothing);
    assert.deepEqual(state(), [true, false, "0.4"]);
    play(song(true));
    assert.deepEqual(state(), [true, false, ""]);
});

test("the Spotify widget still hides with that setting on", async () => {
    const server = makeServer("spotify");
    const page = await server.open();
    const hidden = () => page.doc.getElementById("spotify-container").classList.contains("hidden");
    server.send("spotify_data_update", song(false));
    server.clock.tick(3000);
    assert.equal(hidden(), true);
    server.send("spotify_data_update", song(true));
    server.clock.tick(3000);
    assert.equal(hidden(), false);
    server.send("spotify_data_update", nothing);
    server.clock.tick(3000);
    assert.equal(hidden(), true);
});

test("the Spotify settings count when they arrive after the first song", async () => {
    const server = makeServer("spotify", { HideWhenNotPlaying: false });
    const page = await server.open();
    run(page.win, "window.spotifyConfig = undefined;");
    server.send("spotify_data_update", song(false));
    assert.equal(page.doc.getElementById("spotify-container").classList.contains("hidden"), true);
    page.get("loadTemplateConfig()");
    await settle();
    server.clock.tick(3000);
    assert.equal(page.doc.getElementById("spotify-container").classList.contains("visible"), true);
});

test("the Spotify widget names its own font as its default, and hovering can be turned off", async () => {
    const html = readSource("templates/spotify.html");
    const server = makeServer("spotify");
    const page = await server.open();
    const font = page.doc.documentElement.style.getPropertyValue("--font-family");
    assert.match(html, new RegExp(`@font-face\\s*\\{\\s*font-family: ${font};\\s*src: url\\("/assets/default_assets/fonts/Renogare.ttf"\\)`));
    assert.match(html, /\.spotify-container\.hover-effects:hover/);
    const hover = () => page.doc.getElementById("spotify-container").classList.contains("hover-effects");
    assert.equal(hover(), true);
    server.set({ EnableHoverEffects: false });
    assert.equal(await server.reload(page).then((p) => p.doc.getElementById("spotify-container").classList.contains("hover-effects")), false);
});

/* ------------------------------------------------------------------ trophies */

const psn = (game, earned, defined) => ({ current_game_name: game,
    current_game_trophies: { earned: { bronze: earned }, defined: { bronze: defined } } });

test("the trophies overlay announces only trophies earned while it watched", async () => {
    const server = makeServer("trophies");
    const page = await server.open();
    const change = page.doc.getElementById("trophyChange");
    const send = (data) => {
        change.textContent = "";
        server.send("psn_data_update", data);
        server.clock.tick(3000);
        return change.textContent;
    };
    assert.equal(send(psn("Game A", 12, 50)), "");  // earned before the overlay was opened
    assert.equal(send(psn("Game A", 13, 50)), "+1 trophy");
    assert.equal(send(psn("Game A", 15, 50)), "+2 trophies");
    assert.equal(send(psn("Game B", 28, 40)), "");
    assert.equal(send(psn("Game B", 38, 50)), "");  // now with the trophies of an add-on
    assert.equal(send(psn("Game B", 39, 50)), "+1 trophy");
});

test("the trophies overlay uses its container settings and keeps platinum effects off", async () => {
    const server = makeServer("trophies", { ContainerBG: "#aa0000", ContainerPadding: 30, ContainerRadius: 8, ShowPlatinumEffects: false });
    const page = await server.open();
    const { style } = page.doc.getElementById("trophyContainer");
    assert.deepEqual([style.background, style.padding, style.borderRadius], ["#aa0000", "30px", "8px"]);
    assert.equal(page.get("settings.showPlatinumEffects"), false);
});

/* ------------------------------------------------------------------ settings without effect */

test("every setting of these overlays is used by the page", () => {
    // Read under a name put together in the page (the grid of the Factorio panels).
    const built = /^(Production|Consumption|Fluids|Power|Science|Planets|Misc)(GridCol|GridRow|ColSpan|RowSpan|MaxRows)$/;
    // Read by the Factorio hook (modules/game_hooks/factorio_hook.py), not by the page.
    const hook = new Set(["FactorioDataDir", "FluidItems", "ProductionItems", "ProductionPrecision", "ProductionTopN", "StalenessSeconds"]);
    for (const name of ["title", "bitbar", "subbar", "counter", "bitboss", "roulette", "spotify", "trophies", "factorio"]) {
        const html = readSource(`templates/${name}.html`);
        const { elements } = JSON.parse(readSource(`templates/template_configs/${name}.json`));
        const unused = elements.map((e) => e.id).filter((id) => id && !new RegExp(`\\b${id}\\b`).test(html))
            .filter((id) => !(name === "factorio" && (built.test(id) || hook.has(id))));
        assert.deepEqual(unused, [], name);
    }
});
