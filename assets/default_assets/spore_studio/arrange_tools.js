/*
 * Spore Studio arranging: the math behind Align, Distribute, the selection box, and where a new
 * block goes and how big it starts. Boxes are {id?, x, y, w, h} in one coordinate space. No DOM,
 * no model: multi_select.js and editor.js use the answers.
 */
(function () {
    "use strict";

    var ALIGNS = ["left", "center", "right", "top", "middle", "bottom"];

    function num(v) { var n = Number(v); return isFinite(n) ? n : 0; }
    function boxOf(b) { return { id: b.id, x: num(b.x), y: num(b.y), w: num(b.w), h: num(b.h) }; }

    /* The box around all boxes, or null. */
    function union(boxes) {
        if (!boxes || !boxes.length) { return null; }
        var l = Infinity, t = Infinity, r = -Infinity, b = -Infinity;
        boxes.map(boxOf).forEach(function (x) {
            l = Math.min(l, x.x);
            t = Math.min(t, x.y);
            r = Math.max(r, x.x + x.w);
            b = Math.max(b, x.y + x.h);
        });
        return { x: l, y: t, w: r - l, h: b - t };
    }

    /* How far each box moves to line up inside ``frame`` (left out: the box around them all). */
    function align(boxes, how, frame) {
        var f = frame || union(boxes);
        if (!f || ALIGNS.indexOf(how) < 0) { return []; }
        return boxes.map(boxOf).map(function (b) {
            var x = b.x, y = b.y;
            if (how === "left") { x = f.x; }
            else if (how === "center") { x = f.x + (f.w - b.w) / 2; }
            else if (how === "right") { x = f.x + f.w - b.w; }
            else if (how === "top") { y = f.y; }
            else if (how === "middle") { y = f.y + (f.h - b.h) / 2; }
            else { y = f.y + f.h - b.h; }
            return { id: b.id, dx: Math.round(x) - b.x, dy: Math.round(y) - b.y };
        });
    }

    /* The same gap between neighbours. The outer two stay; axis "x" or "y". Needs three boxes. */
    function distribute(boxes, axis) {
        var at = axis === "y" ? "y" : "x";
        var len = at === "x" ? "w" : "h";
        var list = (boxes || []).map(boxOf);
        if (list.length < 3) { return []; }
        list.sort(function (a, b) { return (a[at] + a[len] / 2) - (b[at] + b[len] / 2); });
        var first = list[0];
        var last = list[list.length - 1];
        var taken = list.reduce(function (sum, b) { return sum + b[len]; }, 0);
        var gap = (last[at] + last[len] - first[at] - taken) / (list.length - 1);
        var next = first[at];
        return list.map(function (b, i) {
            var to = i === 0 || i === list.length - 1 ? b[at] : Math.round(next);
            next += b[len] + gap;
            return { id: b.id, dx: at === "x" ? to - b.x : 0, dy: at === "y" ? to - b.y : 0 };
        });
    }

    function overlap(a, b) {
        return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
    }

    function contains(outer, inner) {
        return outer.x <= inner.x && outer.y <= inner.y &&
            outer.x + outer.w >= inner.x + inner.w && outer.y + outer.h >= inner.y + inner.h;
    }

    /* The box between two points, whichever way it was drawn. */
    function boxBetween(a, b) {
        return { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y) };
    }

    /*
     * What a selection box catches. nodes: [{id, box, kids}] front or back first, kids the same
     * way. A block counts when the box touches it, but not when the box was drawn inside it (a
     * background, a panel): then the blocks in it are looked at instead.
     */
    function caught(rect, nodes) {
        var out = [];
        (nodes || []).forEach(function (n) {
            var b = boxOf(n.box);
            if (contains(b, rect)) { out = out.concat(caught(rect, n.kids)); return; }
            if (overlap({ x: b.x, y: b.y, w: Math.max(b.w, 1), h: Math.max(b.h, 1) }, rect)) { out.push(n.id); }
        });
        return out;
    }

    /* A move of several boxes that keeps them together at the top and left edge. */
    function keepInside(boxes, dx, dy) {
        var u = union(boxes);
        if (!u) { return { dx: dx, dy: dy }; }
        return {
            dx: dx < 0 ? Math.max(dx, Math.min(0, -u.x)) : dx,
            dy: dy < 0 ? Math.max(dy, Math.min(0, -u.y)) : dy
        };
    }

    var CASCADE = 24;
    var GAP = 16;

    /*
     * A place for a new block near where it would land (``want``): the nearest spot inside
     * ``area`` that touches no other block, else a step down and to the right of the blocks that
     * sit right there, so two new blocks never lie exactly on top of each other. Blocks that fill
     * most of the area (backgrounds) don't count.
     */
    function freeSpot(want, others, area) {
        var w = boxOf(want);
        var all = (others || []).map(boxOf);
        var room = area && area.w > 0 && area.h > 0 ? boxOf(area) : null;
        var busy = room ? all.filter(function (b) { return b.w * b.h < room.w * room.h * 0.6; }) : all;
        function free(x, y) {
            var b = { x: x, y: y, w: w.w, h: w.h };
            return !busy.some(function (o) { return overlap(b, o); });
        }
        if (free(w.x, w.y)) { return { x: w.x, y: w.y }; }
        var best = null;
        if (room && w.w <= room.w && w.h <= room.h) {
            var xs = [w.x], ys = [w.y];
            busy.forEach(function (o) {
                xs.push(o.x, o.x + o.w + GAP, o.x - w.w - GAP);
                ys.push(o.y, o.y + o.h + GAP, o.y - w.h - GAP);
            });
            xs.forEach(function (x) {
                if (x < room.x || x + w.w > room.x + room.w) { return; }
                ys.forEach(function (y) {
                    if (y < room.y || y + w.h > room.y + room.h || !free(x, y)) { return; }
                    /* Straight below reads best, so going sideways or up costs a little more. */
                    var d = Math.abs(x - w.x) * 1.2 + Math.abs(y - w.y) + (y < w.y ? 1 : 0);
                    if (!best || d < best.d) { best = { x: x, y: y, d: d }; }
                });
            });
        }
        if (best) { return { x: Math.round(best.x), y: Math.round(best.y) }; }
        var x = w.x, y = w.y;
        function same(o) { return Math.abs(o.x - x) < CASCADE / 2 && Math.abs(o.y - y) < CASCADE / 2; }
        for (var n = 0; n < 40 && all.some(same); n++) {
            x += CASCADE;
            y += CASCADE;
            /* At the bottom or right edge it starts again near the top, a little further along. */
            if (room && y + w.h > room.y + room.h) { y = Math.max(0, room.y) + (n % 5) * 5; }
            if (room && x + w.w > room.x + room.w) { x = Math.max(0, room.x) + (n % 7) * 5; }
        }
        return { x: Math.round(x), y: Math.round(y) };
    }

    /*
     * How much bigger than its usual size a new block starts on a big canvas: 1 up to 720p, 2 on
     * 1080p and on a 1080 x 1920 phone canvas. Never so big that it fills more than 60% of it.
     */
    function newBlockScale(size, canvas, area) {
        var side = Math.min(num(canvas && canvas.w), num(canvas && canvas.h));
        var k = Math.min(4, side / 540);
        var room = area || canvas;
        if (size && size.w > 0 && size.h > 0 && room) {
            k = Math.min(k, num(room.w) * 0.6 / size.w, num(room.h) * 0.6 / size.h);
        }
        return Math.max(1, Math.floor(k * 2) / 2);
    }

    window.SporeArrange = {
        ALIGNS: ALIGNS,
        union: union,
        align: align,
        distribute: distribute,
        overlap: overlap,
        contains: contains,
        boxBetween: boxBetween,
        caught: caught,
        keepInside: keepInside,
        freeSpot: freeSpot,
        newBlockScale: newBlockScale
    };
})();
