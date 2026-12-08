/*
 * Spore Studio canvas tools: resize-handle math, snapping and the pink snap guides.
 *
 * Pure geometry (no editor state): editor.js passes boxes in one coordinate space (the
 * canvas, or the inside of the container a block sits in) and gets boxes back.
 * A box is {x, y, w, h} in canvas pixels; the zoom never changes these numbers.
 */
(function () {
    "use strict";

    /* The eight handles. "se" comes first: code that grabs the first handle gets the
       bottom-right one, which used to be the only handle. */
    var HANDLES = ["se", "n", "ne", "e", "s", "sw", "w", "nw"];

    var HANDLE_LABELS = {
        n: "top edge", s: "bottom edge", e: "right edge", w: "left edge",
        ne: "top-right corner", nw: "top-left corner", se: "bottom-right corner", sw: "bottom-left corner"
    };

    /* How close (in screen pixels) an edge has to come before it snaps. */
    var SNAP_SCREEN_PX = 6;

    function num(v, d) {
        var n = Number(v);
        return isFinite(n) ? n : d;
    }

    function sides(dir) {
        dir = String(dir || "");
        return {
            n: dir.indexOf("n") >= 0,
            s: dir.indexOf("s") >= 0,
            e: dir.indexOf("e") >= 0,
            w: dir.indexOf("w") >= 0
        };
    }

    /*
     * The box after dragging handle `dir` by (dx, dy).
     * opts.min {w, h}: smallest size. opts.keepRatio: keep the starting width:height
     * (Shift). opts.lead "x" | "y": which axis decides under keepRatio (default: the one
     * that changed more). opts.bounds {x, y}: the left/top edges can't go past these
     * (blocks on the canvas itself stay inside its top-left corner, like dragging).
     * Left and top handles move the position too, so the opposite edge stays put.
     * Whole pixels out.
     */
    function resizeBox(orig, dir, dx, dy, opts) {
        opts = opts || {};
        var s = sides(dir);
        var ox = num(orig.x, 0);
        var oy = num(orig.y, 0);
        var ow = Math.max(1, num(orig.w, 1));
        var oh = Math.max(1, num(orig.h, 1));
        var min = opts.min || {};
        var minW = Math.max(1, num(min.w, 1));
        var minH = Math.max(1, num(min.h, 1));
        dx = num(dx, 0);
        dy = num(dy, 0);
        var horiz = s.e || s.w;
        var vert = s.n || s.s;
        var bounds = opts.bounds || null;
        var w = ow + (s.e ? dx : (s.w ? -dx : 0));
        var h = oh + (s.s ? dy : (s.n ? -dy : 0));
        // The left/top edge can't cross the bound (the opposite edge stays where it is).
        if (bounds && s.w && bounds.x != null && ox + ow - w < bounds.x) { w = ox + ow - bounds.x; }
        if (bounds && s.n && bounds.y != null && oy + oh - h < bounds.y) { h = oy + oh - bounds.y; }
        if (opts.keepRatio && (horiz || vert)) {
            var lead = opts.lead;
            if (horiz && vert) {
                if (lead !== "x" && lead !== "y") {
                    lead = Math.abs(w / ow - 1) >= Math.abs(h / oh - 1) ? "x" : "y";
                }
            } else {
                lead = horiz ? "x" : "y";
            }
            var scale = lead === "x" ? w / ow : h / oh;
            // The other side follows the ratio, so it mustn't cross a bound either.
            if (bounds && s.w && bounds.x != null) { scale = Math.min(scale, (ox + ow - bounds.x) / ow); }
            if (bounds && s.n && bounds.y != null) { scale = Math.min(scale, (oy + oh - bounds.y) / oh); }
            scale = Math.max(scale, minW / ow, minH / oh);
            w = ow * scale;
            h = oh * scale;
        } else {
            w = Math.max(minW, w);
            h = Math.max(minH, h);
        }
        w = Math.max(minW, Math.round(w));
        h = Math.max(minH, Math.round(h));
        var x;
        var y;
        // The edge (or the middle) that isn't dragged stays put.
        if (s.w) { x = ox + ow - w; } else if (s.e) { x = ox; } else { x = Math.round(ox + (ow - w) / 2); }
        if (s.n) { y = oy + oh - h; } else if (s.s) { y = oy; } else { y = Math.round(oy + (oh - h) / 2); }
        return { x: Math.round(x), y: Math.round(y), w: w, h: h };
    }

    function boxOf(b) {
        return { x: num(b.x, 0), y: num(b.y, 0), w: Math.max(0, num(b.w, 0)), h: Math.max(0, num(b.h, 0)) };
    }

    /*
     * Lines a moving box can snap to: the frame's edges and centre lines (the canvas, or
     * the inside of the parent container) and each other box's edges and centres.
     * frame {x, y, w, h, kind}; boxes [{x, y, w, h, id}].
     * Returns {x: [{v, box, kind}], y: [...]}, kind "canvas" | "parent" | "element".
     */
    function snapTargets(frame, boxes) {
        var out = { x: [], y: [] };
        function add(b, kind, id) {
            var bb = boxOf(b);
            var entry = function (v) { return { v: v, box: bb, kind: kind, id: id || "" }; };
            out.x.push(entry(bb.x), entry(bb.x + bb.w / 2), entry(bb.x + bb.w));
            out.y.push(entry(bb.y), entry(bb.y + bb.h / 2), entry(bb.y + bb.h));
        }
        if (frame) { add(frame, frame.kind || "canvas", ""); }
        (boxes || []).forEach(function (b) {
            if (b) { add(b, "element", b.id); }
        });
        return out;
    }

    /* The smallest move (within threshold) that lines one of `values` up with a target. 0 = none. */
    function bestSnap(values, targets, threshold) {
        var best = null;
        (targets || []).forEach(function (t) {
            values.forEach(function (v) {
                var d = t.v - v;
                if (Math.abs(d) <= threshold && (best === null || Math.abs(d) < Math.abs(best) - 1e-9)) { best = d; }
            });
        });
        return best === null ? 0 : best;
    }

    function xEdges(b) { return [b.x, b.x + b.w / 2, b.x + b.w]; }
    function yEdges(b) { return [b.y, b.y + b.h / 2, b.y + b.h]; }

    /*
     * Guide lines for every target an edge of `box` lines up with (half a pixel either way,
     * so a rounded centre still counts), and one distance label per axis: the gap to the
     * nearest lined-up block, measured along the line.
     * which {x: [edge values], y: [...]}: the edges to check (all of them by default).
     */
    function findGuides(box, targets, which) {
        var b = boxOf(box);
        which = which || { x: xEdges(b), y: yEdges(b) };
        var lines = [];
        var labels = [];
        ["x", "y"].forEach(function (axis) {
            var byV = {};
            var bestGap = null;
            var vals = which[axis] || [];
            ((targets && targets[axis]) || []).forEach(function (t) {
                var hit = vals.some(function (v) { return Math.abs(t.v - v) <= 0.51; });
                if (!hit) { return; }
                var tb = t.box;
                // A vertical line (axis x) runs top to bottom over both boxes; a horizontal one left to right.
                var from = axis === "x" ? Math.min(b.y, tb.y) : Math.min(b.x, tb.x);
                var to = axis === "x" ? Math.max(b.y + b.h, tb.y + tb.h) : Math.max(b.x + b.w, tb.x + tb.w);
                var key = String(Math.round(t.v * 2) / 2);
                if (!byV[key]) {
                    byV[key] = { axis: axis, v: t.v, from: from, to: to };
                    lines.push(byV[key]);
                } else {
                    byV[key].from = Math.min(byV[key].from, from);
                    byV[key].to = Math.max(byV[key].to, to);
                }
                if (t.kind !== "element") { return; }
                // The gap between the two boxes along the line (none when they overlap).
                var gapFrom;
                var gapTo;
                if (axis === "x") {
                    if (tb.y + tb.h <= b.y) { gapFrom = tb.y + tb.h; gapTo = b.y; }
                    else if (b.y + b.h <= tb.y) { gapFrom = b.y + b.h; gapTo = tb.y; }
                } else {
                    if (tb.x + tb.w <= b.x) { gapFrom = tb.x + tb.w; gapTo = b.x; }
                    else if (b.x + b.w <= tb.x) { gapFrom = b.x + b.w; gapTo = tb.x; }
                }
                if (gapFrom == null) { return; }
                var gap = gapTo - gapFrom;
                if (gap <= 0 || (bestGap && bestGap.gap <= gap)) { return; }
                bestGap = { gap: gap, axis: axis, v: t.v, from: gapFrom, to: gapTo };
            });
            if (bestGap) {
                var mid = (bestGap.from + bestGap.to) / 2;
                labels.push({
                    axis: axis,
                    x: axis === "x" ? bestGap.v : mid,
                    y: axis === "x" ? mid : bestGap.v,
                    from: bestGap.from,
                    to: bestGap.to,
                    gap: Math.round(bestGap.gap),
                    text: Math.round(bestGap.gap) + " px"
                });
            }
        });
        return { lines: lines, labels: labels };
    }

    /* A dragged box (x, y may be fractional): snapped to whole pixels, plus its guides. */
    function snapMove(box, targets, threshold) {
        var b = boxOf(box);
        var dx = targets ? bestSnap(xEdges(b), targets.x, threshold) : 0;
        var dy = targets ? bestSnap(yEdges(b), targets.y, threshold) : 0;
        var out = { x: Math.round(b.x + dx), y: Math.round(b.y + dy), w: b.w, h: b.h };
        var guides = targets ? findGuides(out, targets) : { lines: [], labels: [] };
        return { x: out.x, y: out.y, snappedX: dx !== 0, snappedY: dy !== 0, guides: guides };
    }

    /* resizeBox, with the dragged edges pulled onto nearby targets. Returns {box, guides}. */
    function snapResize(orig, dir, dx, dy, opts, targets, threshold) {
        opts = opts || {};
        var box = resizeBox(orig, dir, dx, dy, opts);
        if (!targets) { return { box: box, guides: { lines: [], labels: [] } }; }
        var s = sides(dir);
        var sx = s.e ? bestSnap([box.x + box.w], targets.x, threshold)
            : (s.w ? bestSnap([box.x], targets.x, threshold) : 0);
        var sy = s.s ? bestSnap([box.y + box.h], targets.y, threshold)
            : (s.n ? bestSnap([box.y], targets.y, threshold) : 0);
        var o = {};
        Object.keys(opts).forEach(function (k) { o[k] = opts[k]; });
        if (opts.keepRatio && (s.e || s.w) && (s.n || s.s) && (sx || sy)) {
            // One axis leads; the other follows the ratio. The closer snap wins.
            if (sx && (!sy || Math.abs(sx) <= Math.abs(sy))) { o.lead = "x"; sy = 0; } else { o.lead = "y"; sx = 0; }
        }
        if (sx || sy) { box = resizeBox(orig, dir, dx + sx, dy + sy, o); }
        var which = {
            x: s.e ? [box.x + box.w] : (s.w ? [box.x] : []),
            y: s.s ? [box.y + box.h] : (s.n ? [box.y] : [])
        };
        return { box: box, guides: findGuides(box, targets, which) };
    }

    /* ------------------------------------------------------------------ guides on the canvas */

    function guideLayer(stage, create) {
        if (!stage) { return null; }
        var layer = null;
        for (var i = stage.children.length - 1; i >= 0; i--) {
            if (stage.children[i].classList && stage.children[i].classList.contains("ss-snap-layer")) {
                layer = stage.children[i];
                break;
            }
        }
        if (!layer && create) {
            layer = document.createElement("div");
            layer.className = "ss-snap-layer";
            layer.setAttribute("aria-hidden", "true");
        }
        // Always the last child, so it draws over every block.
        if (layer && create && stage.lastChild !== layer) { stage.appendChild(layer); }
        return layer;
    }

    /*
     * Draw guides on the stage. origin {x, y}: where the boxes' coordinate space starts on
     * the stage (a container's inside, for nested blocks). Lines and labels keep their
     * size on screen through the stage's --ss-zoom.
     */
    function renderGuides(stage, guides, origin) {
        var hasAny = guides && ((guides.lines && guides.lines.length) || (guides.labels && guides.labels.length));
        if (!hasAny) { clearGuides(stage); return; }
        var layer = guideLayer(stage, true);
        if (!layer) { return; }
        var ox = (origin && origin.x) || 0;
        var oy = (origin && origin.y) || 0;
        layer.textContent = "";
        (guides.lines || []).forEach(function (g) {
            var line = document.createElement("div");
            line.className = "ss-snap-guide ss-snap-guide--" + (g.axis === "x" ? "v" : "h");
            if (g.axis === "x") {
                line.style.left = (ox + g.v) + "px";
                line.style.top = (oy + g.from) + "px";
                line.style.height = Math.max(0, g.to - g.from) + "px";
            } else {
                line.style.top = (oy + g.v) + "px";
                line.style.left = (ox + g.from) + "px";
                line.style.width = Math.max(0, g.to - g.from) + "px";
            }
            layer.appendChild(line);
        });
        (guides.labels || []).forEach(function (l) {
            // The measured gap, drawn as a short bracket with its size in the middle.
            var gap = document.createElement("div");
            gap.className = "ss-snap-gap ss-snap-gap--" + (l.axis === "x" ? "v" : "h");
            if (l.axis === "x") {
                gap.style.left = (ox + l.x) + "px";
                gap.style.top = (oy + l.from) + "px";
                gap.style.height = Math.max(0, l.to - l.from) + "px";
            } else {
                gap.style.top = (oy + l.y) + "px";
                gap.style.left = (ox + l.from) + "px";
                gap.style.width = Math.max(0, l.to - l.from) + "px";
            }
            layer.appendChild(gap);
            var tag = document.createElement("div");
            tag.className = "ss-snap-label";
            tag.style.left = (ox + l.x) + "px";
            tag.style.top = (oy + l.y) + "px";
            tag.textContent = l.text;
            layer.appendChild(tag);
        });
    }

    function clearGuides(stage) {
        var layer = guideLayer(stage, false);
        if (layer && layer.parentNode) { layer.parentNode.removeChild(layer); }
    }

    window.SporeCanvasTools = {
        HANDLES: HANDLES,
        HANDLE_LABELS: HANDLE_LABELS,
        SNAP_SCREEN_PX: SNAP_SCREEN_PX,
        resizeBox: resizeBox,
        snapTargets: snapTargets,
        bestSnap: bestSnap,
        findGuides: findGuides,
        snapMove: snapMove,
        snapResize: snapResize,
        renderGuides: renderGuides,
        clearGuides: clearGuides
    };
})();
