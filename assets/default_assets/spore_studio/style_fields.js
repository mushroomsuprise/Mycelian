/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * The editor's fields for the style settings of block_style.js: text effect, box (padding, corners,
 * border, opacity), shadow, picture fit, long texts, number format, and where a slide comes from.
 *
 * editor.js calls extend() once with its property lists, and the small helpers below while it
 * draws the panel. No editor state in here.
 */
(function (root) {
    'use strict';

    var EFFECTS = ['shadow', 'outline', 'glow'];

    /* `unset`: what a block without the setting does. It shows as that choice, and choosing it
       takes the setting out again, so the block is saved as it was. */
    var TEXT_EFFECT = [
        { key: 'text_effect', label: 'Text effect', type: 'select', unset: 'none', redraw: true,
          tooltip: 'Makes text easy to read on a busy picture or a game',
          options: [{ value: 'none', label: 'None' }, { value: 'shadow', label: 'Shadow' },
              { value: 'outline', label: 'Outline' }, { value: 'glow', label: 'Glow' }] },
        { key: 'text_effect_color', label: 'Effect color', type: 'color', when: { text_effect: EFFECTS },
          tooltip: 'Leave empty for black. A glow without a color has the color of the text.' },
        { key: 'text_effect_strength', label: 'Effect strength (px)', type: 'number', min: 0, max: 40, step: 0.5, placeholder: '3',
          when: { text_effect: EFFECTS }, tooltip: 'How thick the outline is, or how far the shadow or glow reaches' }
    ];
    var PADDING = { key: 'padding', label: 'Padding (px)', type: 'number', min: 0, max: 1000,
        tooltip: "Space between the block's edge and what is in it. Leave empty for the block's usual space." };
    var RADIUS = { key: 'border_radius', label: 'Corner radius (px)', type: 'number', min: 0, max: 2000,
        tooltip: "Rounds the block's corners. Leave empty for the block's usual corners." };
    var BORDER = [
        { key: 'border_width', label: 'Border width (px)', type: 'number', min: 0, max: 200, placeholder: '0',
          tooltip: 'Thickness of a line around the block. 0 hides it.' },
        { key: 'border_color', label: 'Border color', type: 'color',
          tooltip: "Color of the line around the block. Leave empty for the text's color." }
    ];
    var OPACITY = { key: 'opacity', label: 'Opacity (0–1)', type: 'number', step: 0.05, min: 0, max: 1, placeholder: '1',
        tooltip: '0 is invisible, 0.5 is half see-through, 1 is fully solid' };
    var SHADOW = [
        { key: 'shadow', label: 'Shadow', type: 'select', unset: 'none', redraw: true,
          tooltip: 'A shadow or glow around the block. Behind a picture it follows the shape of the picture.',
          options: [{ value: 'none', label: 'None' }, { value: 'shadow', label: 'Shadow' }, { value: 'glow', label: 'Glow' }] },
        { key: 'shadow_color', label: 'Shadow color', type: 'color', when: { shadow: ['shadow', 'glow'] },
          tooltip: 'Leave empty for a soft black shadow or a white glow' },
        { key: 'shadow_strength', label: 'Shadow strength (px)', type: 'number', min: 0, max: 200, placeholder: '12',
          when: { shadow: ['shadow', 'glow'] }, tooltip: 'How far the shadow or glow reaches' }
    ];
    var FOCUS = [];
    ['top', 'center', 'bottom'].forEach(function (v) {
        ['left', 'center', 'right'].forEach(function (h) {
            var words = v === 'center' ? (h === 'center' ? 'Center' : h) : v + (h === 'center' ? '' : ' ' + h);
            FOCUS.push({ value: h + ' ' + v, label: words.charAt(0).toUpperCase() + words.slice(1) });
        });
    });
    function fitFields(unset) {
        return [
            { key: 'object_fit', label: 'Fit', type: 'select', unset: unset, redraw: true,
              tooltip: 'How the picture fills the block. Show all keeps its shape, Fill and crop cuts off what sticks out, Stretch pulls it to the size of the block.',
              options: [{ value: 'contain', label: 'Show all' }, { value: 'cover', label: 'Fill and crop' }, { value: 'fill', label: 'Stretch' }] },
            { key: 'object_position', label: 'Focus', type: 'select', unset: 'center center', when: { object_fit: ['contain', 'cover'] },
              tooltip: 'The part of the picture that stays in view when it is cropped, or the side it sits on when there is room left',
              options: FOCUS }
        ];
    }
    var LONG_TEXT = { key: 'text_fit', label: 'If the text is too long', type: 'select', unset: 'wrap', when: { scroll: [undefined, null, false] },
        tooltip: 'Wrap goes on below the block. Shrink to fit makes the letters smaller until it all fits. Cut off ends with "…".',
        options: [{ value: 'wrap', label: 'Wrap' }, { value: 'shrink', label: 'Shrink to fit' }, { value: 'cut', label: 'Cut off with "…"' }] };
    var LINE_BREAKS = { key: 'line_breaks', label: 'Keep line breaks', type: 'checkbox',
        tooltip: 'Enter in the text starts a new line in the overlay too' };
    var NUMBERS = [
        { key: 'num_decimals', label: 'Decimals', type: 'number', min: 0, max: 6, step: 1, placeholder: 'As it is',
          tooltip: 'How many digits after the point, 0 to 6. Leave empty to show the number as it is.' },
        { key: 'num_separator', label: 'Thousands separator', type: 'select', unset: 'none',
          tooltip: 'How big numbers are written',
          options: [{ value: 'none', label: 'None (1234.5)' }, { value: 'comma', label: '1,234.5' }, { value: 'dot', label: '1.234,5' },
              { value: 'space', label: '1 234,5' }, { value: 'apostrophe', label: "1'234.5" }] }
    ];
    var BAR_TEXT = { key: 'bar_text', label: 'Text on the bar', type: 'text', redraw: true, placeholder: '{value} / {max}',
        tooltip: 'Words on top of the bar. {value}, {max}, {left} and {percent} become numbers. Leave empty for none.' };

    /* What each block gets: e = text effect, p = padding, r = corner radius, b = border,
       o = opacity, s = shadow. Left out where it would do nothing or the block has its own. */
    var BOX = {
        text: 'eprbos', counter: 'eprbos', data_display: 'eprbos', marquee: 'eprbos', clock: 'eprbos', timer: 'eprbos',
        image: 'bs', video: 'bos', container: 'os', progress_bar: 'os', shape: 's', gradient: 's', divider: 's',
        list: 'eprbos', now_playing: 'eprbos', leaderboard: 'eprbos', subathon_timer: 'eprbos', train_meter: 'eprbos',
        credits: 'erbos', trivia: 'eprbos', marble_race: 'eprbos', bar_race: 'eprbos', plinko: 'eprbos',
        ad_countdown: 'eprbos', live_chart: 'eprbos', song_queue: 'epros', viewer_queue: 'epros', qa_card: 'epros',
        shoutout_card: 'epros', instant_replay: 'eros', stat_card: 'epos', game_panel: 'ebos', archipelago_feed: 'bos',
        poll: 'eo', prediction: 'eo', wheel: 'eo', qr: 'rbos', embed: 'rbos', cam_frame: 'eo',
        confetti: 'o', emote_rain: 'o', hype_cup: 'o',
        emote_combo: 'eprbos', stream_schedule: 'eprbos', bingo_card: 'eprbos', splits: 'eprbos', clip_player: 'eo', chat_avatars: 'eo',
        chat_box: 'eprbos', slideshow: 'eprbos'
    };
    var TEXT_GROUP = 'Text effect', BOX_GROUP = 'Box & shadow';

    function keyOf(e) { return e.key; }

    /* A lone Opacity joins a group that is there already; more of them get a group of their own. */
    function placeBox(groups, keys) {
        var home = keys.length > 1 ? null : ['Border & shadow', 'Background', 'Colors', 'Pieces', 'Look'].filter(function (name) {
            return groups.some(function (g) { return g[0] === name; });
        })[0];
        if (!home) { return groups.concat([[keys.length > 1 ? BOX_GROUP : 'Look', keys]]); }
        return groups.map(function (g) { return g[0] === home ? [g[0], g[1].concat(keys)] : g; });
    }

    /* Adds the fields to the editor's lists (before they are grouped). api: { schema, groups, textStyle }. */
    function extend(api) {
        Object.keys(BOX).forEach(function (type) {
            var schema = api.schema[type];
            if (!schema) { return; }
            var has = {};
            schema.forEach(function (e) { has[e.key] = true; });
            function fresh(list) { return list.filter(function (e) { return !has[e.key]; }); }
            var code = BOX[type], box = [];
            if (code.indexOf('p') >= 0) { box.push(PADDING); }
            if (code.indexOf('r') >= 0) { box.push(RADIUS); }
            if (code.indexOf('b') >= 0) { box = box.concat(BORDER); }
            if (code.indexOf('o') >= 0) { box.push(OPACITY); }
            if (code.indexOf('s') >= 0) { box = box.concat(SHADOW); }
            box = fresh(box);
            var effect = code.indexOf('e') >= 0 ? TEXT_EFFECT : [];
            var spec = api.groups[type];
            if (type === 'image') { box = fitFields('fill').concat(box); }
            if (type === 'progress_bar') {
                var bar = api.textStyle.filter(function (e) { return ['font_family', 'font_size', 'color', 'font_weight'].indexOf(e.key) >= 0; })
                    .concat(TEXT_EFFECT).map(function (e) { return Object.assign({ whenSet: 'bar_text' }, e); });
                schema = schema.concat([BAR_TEXT], NUMBERS.map(function (e) { return Object.assign({ whenSet: 'bar_text' }, e); }), bar);
                spec.content = (spec.content || []).concat(['bar_text', 'num_decimals', 'num_separator']);
                spec.groups = spec.groups.concat([['Text on the bar', bar.map(function (e) { return e.key; })]]);
            }
            if (type === 'video') {
                var fit = fitFields('cover');
                schema = schema.concat(fit);
                spec.groups = [['Picture', fit.map(function (e) { return e.key; })]].concat(spec.groups);
            }
            if (type === 'text' || type === 'counter' || type === 'data_display') {
                schema = schema.concat([LONG_TEXT]);
                spec.groups = spec.groups.map(function (g) { return g[0] === 'Alignment & spacing' ? [g[0], g[1].concat(['text_fit'])] : g; });
            }
            if (type === 'text') {
                schema = schema.concat([LINE_BREAKS]);
                spec.content = spec.content.concat(['line_breaks']);
            }
            if (type === 'counter' || type === 'data_display' || type === 'stat_card') {
                schema = schema.concat(NUMBERS);
                spec.settings = (spec.settings || []).concat([['Numbers', ['num_decimals', 'num_separator']]]);
            }
            api.schema[type] = schema.concat(effect, box);
            /* A block with a plain list of fields keeps that; the others get named groups. */
            if (!spec || !(spec.groups || spec.settings)) { return; }
            spec.groups = spec.groups || [['Look', schema.map(function (e) { return e.key; })]];
            if (effect.length) { spec.groups = spec.groups.concat([[TEXT_GROUP, effect.map(keyOf)]]); }
            if (box.length) { spec.groups = placeBox(spec.groups, box.map(keyOf)); }
        });
    }

    /* New blocks only: a picture keeps its shape, Enter in a text starts a new line, and every
       service's emotes rain. Not in the editor's defaults, because those also fill in what an older block doesn't have. */
    var NEW_PROPS = { image: { object_fit: 'contain' }, text: { line_breaks: true },
        emote_rain: { rain_kick: true, rain_7tv: true, rain_bttv: true, rain_ffz: true } };

    /* The same for a block with a file of its own (its editor.start). */
    function startWith(type, props) { NEW_PROPS[type] = props; }

    /* What a block that is added now starts with. */
    function newProps(type, defaults) { return Object.assign({}, defaults[type], NEW_PROPS[type]); }

    /* What a setting stands for on this block when it isn't set. */
    function unsetValue(schema, key) {
        for (var i = 0; i < (schema || []).length; i++) {
            if (schema[i].key === key) { return schema[i].unset; }
        }
        return undefined;
    }

    /* Blocks whose border and padding count inside W and H from the first time they get one. The
       others could have a border before, and keep drawing it the way they did. */
    var OLD_BORDER = { container: 1, shape: 1, gradient: 1, progress_bar: 1, stat_card: 1, poll: 1, prediction: 1, instant_replay: 1 };

    /* Called before a setting changes. Sets what has to go with it. */
    function beforeSet(el, key, value) {
        var props = el.props || {};
        function some(k) { return Number(props[k]) > 0; }
        if ((key === 'border_width' || key === 'padding') && Number(value) > 0 && el.border_inside !== true &&
                !OLD_BORDER[el.type] && !some('border_width') && !some('padding')) {
            el.border_inside = true;
        }
        if (key === 'text' && el.type === 'text' && props.line_breaks === undefined &&
                /\n/.test(String(value)) && !/\n/.test(String(props.text || ''))) {
            props.line_breaks = true;
        }
        if (key === 'bar_text' && value && !props.bar_text) {
            if (!props.color) { props.color = '#ffffff'; }
            if (!props.font_size) { props.font_size = Math.max(8, Math.min(32, Math.round(((el.size && el.size.h) || 30) * 0.55))); }
            if (!props.font_family) { props.font_family = 'Arial'; }
        }
    }

    /* ------------------------------------------------------------ slides (Motion tab) */

    var SIDE_WORDS = { left: 'Left', right: 'Right', top: 'Top', bottom: 'Bottom' };
    function sides(usual) {
        return [{ value: '', label: 'Usual (' + usual + ')' }].concat(Object.keys(SIDE_WORDS).map(function (k) { return { value: k, label: SIDE_WORDS[k] }; }));
    }
    function distances(off) {
        return [{ value: '', label: 'Short' }, { value: 'long', label: 'Long' }].concat(off ? [{ value: 'off', label: off }] : []);
    }
    var MOVES_IN = ['slideIn', 'slideOut', 'bounce'];
    var SLIDE_FIELDS = {
        anim_in: [
            { key: 'anim_in_side', label: 'Comes from', type: 'select', blank: true, when: { anim_in: MOVES_IN },
              tooltip: 'The side the block comes in from. Usual is the left for a slide and the top for a bounce.', options: sides('left or top') },
            { key: 'anim_in_distance', label: 'Entrance distance', type: 'select', blank: true, when: { anim_in: MOVES_IN },
              tooltip: 'How far the block moves while it comes in', options: distances('From outside the canvas') }
        ],
        anim_out: [
            { key: 'anim_out_side', label: 'Goes to', type: 'select', blank: true, when: { anim_out: MOVES_IN },
              tooltip: 'The side the block leaves to. Usual is the right for a slide and the bottom for a bounce.', options: sides('right or below') },
            { key: 'anim_out_distance', label: 'Exit distance', type: 'select', blank: true, when: { anim_out: MOVES_IN },
              tooltip: 'How far the block moves while it leaves', options: distances('Off the canvas') }
        ]
    };

    /* " from the top, from outside the canvas": where a rule's slide comes from or goes to, in words.
       options: the action's; dir: "in" or "out". "" for the usual one. */
    function slideWords(options, dir) {
        var kind = options['anim_' + dir], side = options['anim_' + dir + '_side'], far = options['anim_' + dir + '_distance'];
        if (MOVES_IN.indexOf(kind) < 0) { return ''; }
        return (SIDE_WORDS[side] ? (dir === 'in' ? ' from the ' : ' to the ') + SIDE_WORDS[side].toLowerCase() : '') +
            (far === 'long' ? ', a long way' : far === 'off' ? (dir === 'in' ? ', from outside the canvas' : ', off the canvas') : '');
    }

    /* ANIMATION_SCHEMA with the slide fields under Entrance and Exit. */
    function animationFields(schema) {
        var out = [];
        schema.forEach(function (e) { out.push(e); (SLIDE_FIELDS[e.key] || []).forEach(function (f) { out.push(f); }); });
        return out;
    }

    function slideFieldShown(anims, entry) {
        return Object.keys(entry.when || {}).every(function (k) { return entry.when[k].indexOf((anims || {})[k]) >= 0; });
    }

    /* Two selects for an effect or a value animation that moves. target: the object that holds
       `side` and `distance`; changed() runs after a change. */
    function slideControls(target, name, effect, changed) {
        var line = document.createElement('div');
        line.className = 'ss-slide-row';
        [['side', 'Direction', sides(effect === 'bounce' ? 'top' : 'left')], ['distance', 'Distance', distances(effect ? '' : 'From outside the canvas')]].forEach(function (f) {
            var sel = document.createElement('select');
            sel.setAttribute('aria-label', name + ' ' + f[1].toLowerCase());
            sel.title = f[0] === 'side' ? 'Which way it moves' : 'How far it moves';
            f[2].forEach(function (o) {
                var op = document.createElement('option');
                op.value = o.value;
                op.textContent = o.value || f[0] === 'distance' ? o.label : 'Usual direction';
                if (o.value === String(target[f[0]] || '')) { op.selected = true; }
                sel.appendChild(op);
            });
            sel.addEventListener('change', function () {
                if (sel.value) { target[f[0]] = sel.value; } else { delete target[f[0]]; }
                changed();
            });
            line.appendChild(sel);
        });
        return line;
    }

    /* ------------------------------------------------------------ colors of the open template */

    var COLOR_RE = /#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})\b|rgba?\([\d\s.,%/]+\)/gi;
    var COLOR_KEY_RE = /colou?r|background|fill|stops|accent|_bg$|^(?:value|fixed)$/i;

    /* One spelling for the same color: #ABC, #aabbcc and rgb(170,187,204) are one. */
    function colorKey(text) {
        var t = String(text).toLowerCase().replace(/\s+/g, '');
        if (t.charAt(0) === '#') {
            if (t.length < 6) { t = '#' + t.slice(1).split('').map(function (c) { return c + c; }).join(''); }
            return t.length === 9 && t.slice(7) === 'ff' ? t.slice(0, 7) : t;
        }
        var m = t.match(/^rgba?\((\d+),(\d+),(\d+)(?:,([\d.]+))?\)$/);
        if (m && (m[4] === undefined || Number(m[4]) === 1)) {
            return '#' + [m[1], m[2], m[3]].map(function (n) { return ('0' + Math.min(255, Number(n)).toString(16)).slice(-2); }).join('');
        }
        return t;
    }

    /* Every color the blocks of this template use, the most used first. */
    function templateColors(model, limit) {
        var found = {};
        function add(text) {
            (String(text).match(COLOR_RE) || []).forEach(function (c) {
                var k = colorKey(c);
                if (/^rgba\(.*,0(?:\.0+)?\)$/.test(k)) { return; }
                found[k] = found[k] || { color: k.charAt(0) === '#' ? k : c, n: 0 };
                found[k].n += 1;
            });
        }
        function walk(node, colored) {
            if (typeof node === 'string') { if (colored) { add(node); } return; }
            if (!node || typeof node !== 'object') { return; }
            Object.keys(node).forEach(function (k) { walk(node[k], COLOR_KEY_RE.test(k) || (colored && Array.isArray(node))); });
        }
        ((model && model.elements) || []).forEach(function (el) { walk({ props: el.props, wheel_segments: el.wheel_segments, data_feed: el.data_feed }, false); });
        return Object.keys(found).map(function (k) { return found[k]; })
            .sort(function (a, b) { return b.n - a.n; }).slice(0, limit || 16).map(function (f) { return f.color; });
    }

    /* ------------------------------------------------------------ one setting back to its default */

    function same(a, b) { return JSON.stringify(a === undefined ? null : a) === JSON.stringify(b === undefined ? null : b); }

    /* { value } a setting goes back to (undefined: taken out), or null when it is at its default.
       given: what a new block of this type has. */
    function resetTo(el, entry, given) {
        var now = (el.props || {})[entry.key];
        var back = given ? given[entry.key] : undefined;
        if (now === undefined || same(now, back)) { return null; }
        if ((now === null || now === '') && (back === undefined || back === '' || back === null)) { return null; }
        if (back === undefined && (now === entry.unset || (entry.type === 'checkbox' && now === false) ||
                (entry.type === 'bold' && !/^(bold|[6-9]00)$/.test(String(now))) || (entry.type === 'italic' && now !== 'italic'))) { return null; }
        return { value: back };
    }

    root.SporeStyleFields = {
        BOX: BOX, TEXT_EFFECT: TEXT_EFFECT, NUMBERS: NUMBERS,
        extend: extend, unsetValue: unsetValue, beforeSet: beforeSet,
        newProps: newProps, startWith: startWith, animationFields: animationFields, slideFieldShown: slideFieldShown, slideControls: slideControls, slideWords: slideWords,
        templateColors: templateColors, resetTo: resetTo
    };
})(typeof window !== 'undefined' ? window : globalThis);
