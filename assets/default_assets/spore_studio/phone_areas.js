/*
 * Spore Studio: the parts of a vertical canvas that phone apps cover.
 *
 * TikTok, Shorts and Reels draw their own buttons, name and caption over a vertical video. The
 * "Phone areas" switch on the zoom bar shades those parts while you edit. Every app is a little
 * different and they change, so the areas are a rough guide. They are only drawn in the editor:
 * the overlay never has them.
 *
 * The switch is there for tall canvases only. editor.js calls refresh() when the canvas size or
 * the template changes.
 */
(function () {
    "use strict";

    var PREF = "mycelian-spore-phone-areas";
    var TALL = 1.6;          /* height : width from which a canvas is a phone's (9:16 is 1.78) */
    /* In percent of the canvas. */
    var AREAS = [
        { key: "top", x: 0, y: 0, w: 100, h: 12, text: "App menu" },
        { key: "side", x: 85, y: 45, w: 15, h: 33, text: "Buttons" },
        { key: "bottom", x: 0, y: 78, w: 100, h: 22, text: "Name and caption" }
    ];
    var H = null;            /* {size(), prefGet, prefSet}, from editor.js */

    function bind(host) { H = host; }

    function tall() {
        var s = H && H.size();
        return !!(s && s.w > 0 && s.h / s.w >= TALL);
    }

    function on() { return !!H && H.prefGet(PREF) === "1"; }

    function draw(host, size) {
        var box = document.createElement("div");
        box.id = "ss-phone-areas";
        box.className = "ss-phone-areas";
        box.setAttribute("aria-hidden", "true");
        box.style.fontSize = Math.max(10, Math.round(size.w / 42)) + "px";
        AREAS.forEach(function (a) {
            var part = document.createElement("div");
            part.className = "ss-phone-areas__part ss-phone-areas__part--" + a.key;
            part.style.left = a.x + "%";
            part.style.top = a.y + "%";
            part.style.width = a.w + "%";
            part.style.height = a.h + "%";
            var label = document.createElement("span");
            label.textContent = a.text;
            part.appendChild(label);
            box.appendChild(part);
        });
        host.appendChild(box);
    }

    function refresh() {
        var show = tall();
        var btn = document.getElementById("ss-zoom-phone");
        if (btn) {
            btn.hidden = !show;
            btn.setAttribute("aria-pressed", on() ? "true" : "false");
        }
        var old = document.getElementById("ss-phone-areas");
        if (old && old.parentNode) { old.parentNode.removeChild(old); }
        var host = document.getElementById("ss-stage-scale");
        if (show && on() && host) { draw(host, H.size()); }
    }

    /* The shaded parts in canvas pixels ([] while they don't show): new blocks stay out of them. */
    function boxes() {
        if (!tall() || !on()) { return []; }
        var s = H.size();
        return AREAS.map(function (a) { return { x: a.x * s.w / 100, y: a.y * s.h / 100, w: a.w * s.w / 100, h: a.h * s.h / 100 }; });
    }

    function set(value) {
        H.prefSet(PREF, value ? "1" : "0");
        refresh();
    }

    window.SporePhoneAreas = {
        AREAS: AREAS,
        bind: bind,
        tall: tall,
        on: on,
        set: set,
        boxes: boxes,
        refresh: refresh
    };
})();
