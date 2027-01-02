/*
 * Sums for the Scenes editor (container_editor.js): where boxes go when the scene changes size,
 * is a box out of sight, do two boxes lie on top of each other. No page, no state: plain boxes
 * ({x, y, w, h}) in scene pixels in, plain boxes out.
 */
(function () {
    "use strict";

    function overlapArea(a, b) {
        var w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
        var h = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
        return w > 0 && h > 0 ? w * h : 0;
    }

    /* One box lies (mostly) on the other, like a poll on a full-screen background. */
    function onTopOfEachOther(a, b) {
        return overlapArea(a, b) * 2 >= Math.min(a.w * a.h, b.w * b.h);
    }

    /* Nothing of the box is inside the scene, so nobody sees it. */
    function outside(box, scene) {
        return box.x + box.w <= 0 || box.y + box.h <= 0 || box.x >= scene.width || box.y >= scene.height;
    }

    /* The place nearest to where the box is now that is inside the scene. */
    function inside(box, scene) {
        return {
            x: Math.max(0, Math.min(box.x, scene.width - box.w)),
            y: Math.max(0, Math.min(box.y, scene.height - box.h))
        };
    }

    function centered(box, scene) {
        return { x: Math.round((scene.width - box.w) / 2), y: Math.round((scene.height - box.h) / 2) };
    }

    /*
     * The scene gets another resolution and its boxes go along: everything by the same factor
     * (nothing is stretched) and in the middle when the new shape is different. A box that
     * filled the scene fills the new one. What is in a box shrinks or grows with it: it is drawn
     * at the box's old size and scaled ("Scale from design size"), except in a shared space,
     * where templates lay themselves out in the room there is. Changes ``model``.
     */
    function resizeScene(model, width, height) {
        var oldW = model.width;
        var oldH = model.height;
        var k = Math.min(width / oldW, height / oldH);
        var left = (width - oldW * k) / 2;
        var top = (height - oldH * k) / 2;
        var sameShape = Math.abs(oldW * k - width) < 1 && Math.abs(oldH * k - height) < 1;
        function scaled(slot, boxW, boxH) {
            if (k === 1 || slot.fit !== "native" || slot.link) { return; }
            slot.fit = "scale";
            slot.design_width = Math.max(1, boxW - slot.padding.l - slot.padding.r);
            slot.design_height = Math.max(1, boxH - slot.padding.t - slot.padding.b);
        }
        function px(value, most) { return Math.max(0, Math.min(most, Math.round(value * k))); }
        model.slots.forEach(function (slot) {
            var fills = slot.x === 0 && slot.y === 0 && slot.w === oldW && slot.h === oldH;
            if (sameShape || !fills) { scaled(slot, slot.w, slot.h); }
            if (fills) {
                slot.w = width;
                slot.h = height;
            } else {
                // Edges are rounded, not sizes: boxes that touched still touch.
                var x = Math.round(left + slot.x * k);
                var y = Math.round(top + slot.y * k);
                slot.w = Math.max(1, Math.round(left + (slot.x + slot.w) * k) - x);
                slot.h = Math.max(1, Math.round(top + (slot.y + slot.h) * k) - y);
                slot.x = x;
                slot.y = y;
            }
            ["t", "r", "b", "l"].forEach(function (side) { slot.padding[side] = px(slot.padding[side], 400); });
            if (slot.link) {
                slot.link.min_px = px(slot.link.min_px || 0, 7680);
                if (slot.link.max_px != null) { slot.link.max_px = px(slot.link.max_px, 7680); }
            }
        });
        model.spacing = px(model.spacing || 0, 200);
        model.width = width;
        model.height = height;
    }

    window.MycelianContainerTools = {
        onTopOfEachOther: onTopOfEachOther,
        outside: outside,
        inside: inside,
        centered: centered,
        resizeScene: resizeScene
    };
})();
