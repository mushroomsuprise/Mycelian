/*
 * Shapes of the Progress bar block in the editor: how the canvas draws them (the overlay's CSS is
 * BAR_SHAPE_CSS in modules/spore_studio/bar_shapes.py) and what happens to the block's box when
 * another shape is picked.
 */
(function () {
    "use strict";

    var OPTIONS = [
        { value: "right", label: "Left to right" },
        { value: "left", label: "Right to left" },
        { value: "up", label: "Bottom to top" },
        { value: "down", label: "Top to bottom" },
        { value: "ring", label: "Ring" }
    ];
    var RING_THICKNESS = 16;

    function shapeOf(props) {
        var value = String((props && props.bar_shape) || "").trim().toLowerCase();
        return OPTIONS.some(function (o) { return o.value === value; }) ? value : "right";
    }

    function thicknessOf(props) {
        var n = parseFloat(props && props.thickness);
        return n >= 1 && isFinite(n) ? Math.min(n, 4096) : RING_THICKNESS;
    }

    function mask(node, image) {
        node.style.webkitMaskImage = image;
        node.style.maskImage = image;
    }

    /* Draw the track and the fill (made for a left to right bar) in the block's shape. */
    function paint(track, fill, props, pct) {
        var shape = shapeOf(props);
        var s = fill.style;
        if (shape === "left") {
            s.left = "auto";
            s.right = "0";
        } else if (shape === "up" || shape === "down") {
            s.width = "100%";
            s.height = pct + "%";
            if (shape === "up") {
                s.top = "auto";
                s.bottom = "0";
            }
        } else if (shape === "ring") {
            var edge = "calc(100% - " + thicknessOf(props) + "px";
            var line = Math.max(0, parseFloat(props.border_width) || 0);
            s.width = "100%";
            s.borderRadius = "0";
            mask(fill, "conic-gradient(#000 " + pct + "%, transparent " + pct + "%)");
            track.style.border = "0";
            mask(track, "radial-gradient(circle closest-side, transparent " + edge + " - 0.5px), #000 " + edge +
                " + 0.5px), #000 calc(100% - 1px), transparent 100%)");
            if (line && props.border_color) {
                var ring = document.createElement("div");
                ring.style.position = "absolute";
                ring.style.inset = "0";
                ring.style.background = "radial-gradient(circle closest-side, transparent " + edge + "), " +
                    props.border_color + " " + edge + "), " + props.border_color + " " + edge + " + " + line + "px), transparent " +
                    edge + " + " + line + "px), transparent calc(100% - " + line + "px), " + props.border_color + " calc(100% - " + line + "px))";
                track.appendChild(ring);
            }
        }
    }

    function group(shape) { return shape === "ring" ? "ring" : shape === "up" || shape === "down" ? "tall" : "wide"; }

    /*
     * The box for another shape: a lying bar stands up, a ring gets a square, and going back from
     * a ring gives the bar the length and height it had (el.bar_box). The middle stays in place.
     * Returns {x, y, w, h}, or null when the box can stay as it is. Notes the old box in ``el``.
     */
    function boxFor(el, from, to) {
        var size = el.size || {};
        var w = Number(size.w) || 0;
        var h = Number(size.h) || 0;
        var a = group(shapeOf({ bar_shape: from }));
        var b = group(shapeOf({ bar_shape: to }));
        if (a === b || !w || !h) { return null; }
        var long = Math.max(w, h);
        var short = Math.min(w, h);
        if (b === "ring") {
            el.bar_box = { long: long, short: short };
            // 160 is a good size for a ring; a bar that is smaller or already square keeps its length.
            long = short = long > short * 1.5 ? Math.max(short, Math.min(long, 160)) : short;
        } else if (a === "ring") {
            long = el.bar_box ? el.bar_box.long : long;
            short = el.bar_box ? el.bar_box.short : Math.max(12, Math.round(long / 8));
            delete el.bar_box;
        }
        var nw = b === "tall" ? short : long;
        var nh = b === "tall" ? long : short;
        if (nw === w && nh === h) { return null; }
        var pos = el.position || {};
        return {
            x: Math.round((Number(pos.x) || 0) + (w - nw) / 2), y: Math.round((Number(pos.y) || 0) + (h - nh) / 2), w: nw, h: nh
        };
    }

    window.SporeBarShapes = {
        OPTIONS: OPTIONS,
        RING_THICKNESS: RING_THICKNESS,
        shapeOf: shapeOf,
        paint: paint,
        boxFor: boxFor
    };
})();
