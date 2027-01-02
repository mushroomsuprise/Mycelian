/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Spore Studio Hype Cup: every follow, sub, cheer, tip and raid drops a marble into a cup. A big
 * enough drop breaks the cup. Shared by overlays (spore_data_runtime.js hands it live alerts) and
 * the editor's canvas preview.
 *
 *   SporeHypeCup.config(get)              options from get(key) (block props, or data-spore-hc-*
 *                                         attributes through attrName(key))
 *   SporeHypeCup.readEvent(payload)       one shape for live alerts and preview samples
 *   SporeHypeCup.marblesFor(event, cfg)   the marbles that event drops
 *   SporeHypeCup.Sim(options)             physics and breaking; no page needed (tests run it in Node)
 *   SporeHypeCup.Cup(el, cfg, env)        the block: drawing, pictures, text, sound, saving
 *   SporeHypeCup.paintPreview(node, ...)  a still cup for the editor's canvas
 *
 * Distances inside the simulation are "cup units": the ready-made cups are about 330 units tall,
 * whatever their size on screen, so a resized cup behaves the same.
 */
(function (root) {
    if (!root || root.SporeHypeCup) { return; }

    /* Block defaults. Keep in step with HYPE_CUP_FIELDS (modules/spore_studio/hype_cup_fields.py);
       tests compare the two. JSON between the markers. */
    /* HC-DEFAULTS-BEGIN */
    var DEFAULTS = {
        "hc_cup": "jar",
        "hc_tint": "",
        "hc_glass": 100,
        "hc_outline_color": "",
        "hc_outline_width": 7,
        "hc_custom_back": "",
        "hc_custom_front": "",
        "hc_custom_shape": "straight",
        "hc_custom_width": 80,
        "hc_custom_rim": 5,
        "hc_custom_floor": 5,
        "hc_full": "spill",
        "hc_max_marbles": 150,
        "hc_marble_minutes": 0,
        "hc_spill": 15,
        "hc_break": true,
        "hc_break_by": "amount",
        "hc_break_strength": 22,
        "hc_break_weight": 8,
        "hc_crack_strength": 8,
        "hc_crack_weight": 3,
        "hc_cracks_to_break": 5,
        "hc_hp": 1000,
        "hc_hp_damage": "impact",
        "hc_hp_bar": "below",
        "hc_hp_numbers": true,
        "hc_heal": 0,
        "hc_damage_keep": true,
        "hc_break_min_fill": 0,
        "hc_blast": 100,
        "hc_shards": 52,
        "hc_break_flash": true,
        "hc_break_shake": true,
        "hc_after": "marble",
        "hc_rewards": "",
        "hc_reward_text": "{username} used {reward}",
        "hc_smash_stamp": true,
        "hc_smash_text": "SMASHED BY {username}",
        "hc_smash_color": "#b91c1c",
        "hc_smash_slowmo": true,
        "hc_mods": "[]",
        "hc_wall_bounce": 0.7,
        "hc_side_walls": true,
        "hc_top_wall": true,
        "hc_from_twitch": true,
        "hc_from_youtube": true,
        "hc_from_kick": true,
        "hc_from_tips": true,
        "hc_art": "twitch",
        "hc_own_image": "",
        "hc_no_media": "twitch",
        "hc_crop": "round",
        "hc_look": "art",
        "hc_tier_ring": true,
        "hc_month_tag": true,
        "hc_animate": false,
        "hc_goal": false,
        "hc_goal_height": 80,
        "hc_goal_label": "GOAL",
        "hc_goal_color": "#4ade80",
        "hc_goal_party": true,
        "hc_goal_then": "nothing",
        "hc_follow_on": true,
        "hc_follow_art": "same",
        "hc_follow_image": "",
        "hc_follow_avatar": true,
        "hc_follow_size": 48,
        "hc_follow_weight": 1,
        "hc_follow_text": "",
        "hc_sub_on": true,
        "hc_sub_art": "same",
        "hc_sub_image": "",
        "hc_sub_avatar": false,
        "hc_sub_size": 52,
        "hc_sub_weight": 1,
        "hc_sub_tiers": "prime | 1 | 1 | 1 |\n1 | 1 | 1 | 1 |\n2 | 1.25 | 2 | 1 |\n3 | 1.6 | 5 | 1 |",
        "hc_sub_months": "bigger",
        "hc_sub_month_size": 5.5,
        "hc_sub_month_max": 12,
        "hc_sub_cap": 12,
        "hc_sub_break": 0,
        "hc_sub_text": "",
        "hc_resub_on": true,
        "hc_resub_art": "same",
        "hc_resub_image": "",
        "hc_resub_avatar": false,
        "hc_resub_size": 52,
        "hc_resub_weight": 1,
        "hc_resub_tiers": "prime | 1 | 1 | 1 |\n1 | 1 | 1 | 1 |\n2 | 1.25 | 2 | 1 |\n3 | 1.6 | 5 | 1 |",
        "hc_resub_months": "bigger",
        "hc_resub_month_size": 5.5,
        "hc_resub_month_max": 12,
        "hc_resub_total": "ignore",
        "hc_resub_total_size": 1,
        "hc_resub_steps": "",
        "hc_resub_cap": 12,
        "hc_resub_break": 0,
        "hc_resub_text": "",
        "hc_gift_on": true,
        "hc_gift_art": "same",
        "hc_gift_image": "",
        "hc_gift_avatar": false,
        "hc_gift_size": 52,
        "hc_gift_weight": 1,
        "hc_gift_tiers": "prime | 1 | 1 | 1 |\n1 | 1 | 1 | 1 |\n2 | 1.25 | 2 | 1 |\n3 | 1.6 | 5 | 1 |",
        "hc_gift_months": "bigger",
        "hc_gift_month_size": 5.5,
        "hc_gift_month_max": 12,
        "hc_gift_count": "more",
        "hc_gift_cap": 50,
        "hc_gift_break": 20,
        "hc_gift_text": "",
        "hc_bits_on": true,
        "hc_bits_art": "same",
        "hc_bits_image": "",
        "hc_bits_avatar": false,
        "hc_bits_size": 44,
        "hc_bits_weight": 1,
        "hc_bits_min": 0,
        "hc_bits_mode": "one",
        "hc_bits_max_at": 10000,
        "hc_bits_per": 100,
        "hc_bits_tiers": "",
        "hc_bits_cap": 25,
        "hc_bits_break": 10000,
        "hc_bits_text": "",
        "hc_tip_on": true,
        "hc_tip_art": "same",
        "hc_tip_image": "",
        "hc_tip_avatar": false,
        "hc_tip_size": 50,
        "hc_tip_weight": 1.2,
        "hc_tip_min": 0,
        "hc_tip_mode": "one",
        "hc_tip_max_at": 100,
        "hc_tip_per": 1,
        "hc_tip_tiers": "0 | | | bronze\n10 | | | silver\n50 | | | gold",
        "hc_tip_cap": 25,
        "hc_tip_break": 100,
        "hc_tip_text": "",
        "hc_raid_on": true,
        "hc_raid_art": "same",
        "hc_raid_image": "",
        "hc_raid_avatar": true,
        "hc_raid_size": 60,
        "hc_raid_weight": 2,
        "hc_raid_min": 0,
        "hc_raid_mode": "one",
        "hc_raid_max_at": 500,
        "hc_raid_per": 10,
        "hc_raid_tiers": "",
        "hc_raid_cap": 25,
        "hc_raid_break": 0,
        "hc_raid_text": "",
        "hc_points_on": false,
        "hc_points_art": "same",
        "hc_points_image": "",
        "hc_points_avatar": false,
        "hc_points_size": 44,
        "hc_points_weight": 0.8,
        "hc_points_min": 0,
        "hc_points_mode": "one",
        "hc_points_max_at": 50000,
        "hc_points_per": 1000,
        "hc_points_cap": 25,
        "hc_points_break": 0,
        "hc_points_text": "",
        "hc_streak_on": true,
        "hc_streak_art": "same",
        "hc_streak_image": "",
        "hc_streak_avatar": false,
        "hc_streak_size": 46,
        "hc_streak_weight": 1,
        "hc_streak_min": 0,
        "hc_streak_mode": "one",
        "hc_streak_max_at": 50,
        "hc_streak_per": 1,
        "hc_streak_cap": 25,
        "hc_streak_break": 0,
        "hc_streak_text": "",
        "hc_train_on": true,
        "hc_train_art": "same",
        "hc_train_image": "",
        "hc_train_avatar": false,
        "hc_train_size": 60,
        "hc_train_weight": 2,
        "hc_train_min": 0,
        "hc_train_mode": "one",
        "hc_train_max_at": 10,
        "hc_train_per": 1,
        "hc_train_cap": 25,
        "hc_train_break": 0,
        "hc_train_text": "",
        "hc_min_size": 28,
        "hc_max_size": 150,
        "hc_gravity": 100,
        "hc_friction": 50,
        "hc_drop_from": "center",
        "hc_drop_gap": 120,
        "hc_fps": "60",
        "hc_bounce": 0.45,
        "hc_bounce_light": 1.6,
        "hc_bounce_heavy": 0.5,
        "hc_weight_light": 0.5,
        "hc_weight_heavy": 10,
        "hc_impact": 100,
        "hc_impact_shake": true,
        "hc_impact_dust": true,
        "hc_popup": true,
        "hc_popup_text": "{username} {amount}",
        "hc_popup_message_max": 60,
        "hc_popup_seconds": 2.5,
        "hc_popup_size": 42,
        "hc_popup_color": "",
        "hc_popup_amount_color": "",
        "hc_popup_bg": "",
        "hc_popup_place": "above",
        "hc_popup_x": 0,
        "hc_popup_y": 0,
        "hc_popup_anim": "pop",
        "hc_popup_dir": "up",
        "hc_popup_lines": 4,
        "hc_show_count": false,
        "hc_count_text": "{count} marbles",
        "hc_show_filled": false,
        "hc_filled_text": "Cups filled: {filled}",
        "hc_show_broken": false,
        "hc_broken_text": "Cups broken: {broken}",
        "hc_drop_sound": false,
        "hc_drop_file": "",
        "hc_drop_volume": 40,
        "hc_break_sound": true,
        "hc_break_file": "",
        "hc_break_volume": 40,
        "hc_keep": true,
        "hc_reset_hours": 8
    };
    /* HC-DEFAULTS-END */

    var EVENTS = ['follow', 'sub', 'resub', 'gift', 'bits', 'tip', 'raid', 'points', 'streak', 'train'];
    var EVENT_LABELS = {
        follow: 'Follow', sub: 'New sub', resub: 'Resub', gift: 'Gift subs', bits: 'Bits', tip: 'Tip',
        raid: 'Raid', points: 'Channel points', streak: 'Watch streak', train: 'Hype train'
    };
    var ART_BASE = '/assets/default_assets/spore_studio/hype_cup/';
    var CHEER_BASE = '/assets/default_assets/images/cheer';
    var CHEER_STEPS = [100000, 10000, 5000, 1000, 100, 1];
    var TICK_MS = 1000 / 60;

    /* ----- Options ----- */

    function attrName(key) { return 'data-spore-' + String(key).replace(/_/g, '-'); }

    function config(get) {
        var cfg = {};
        Object.keys(DEFAULTS).forEach(function (key) {
            var def = DEFAULTS[key];
            var raw = get ? get(key) : undefined;
            if (raw === undefined || raw === null) { cfg[key] = def; return; }
            if (typeof def === 'boolean') {
                cfg[key] = typeof raw === 'string' ? !/^(false|0|no|off|)$/i.test(raw.trim()) : !!raw;
            } else if (typeof def === 'number') {
                var n = raw === '' ? NaN : Number(raw);
                cfg[key] = isFinite(n) ? n : def;
            } else {
                cfg[key] = String(raw);
            }
        });
        return cfg;
    }

    function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

    function num(v, fallback) {
        if (v === null || v === undefined || v === '') { return fallback; }
        var digits = typeof v === 'number' ? v : String(v).replace(/[^0-9.\-]/g, '');
        var n = digits === '' ? NaN : Number(digits);
        return isFinite(n) ? n : fallback;
    }

    /* A table setting ("10 | 60 | 2 | silver" per line) as arrays of trimmed cells. */
    function parseRows(text) {
        return String(text || '').split(/\r?\n/).map(function (line) {
            return line.split('|').map(function (c) { return c.trim(); });
        }).filter(function (cells) { return cells[0] !== ''; });
    }

    /* The modifiers a reward names ("Glow, Meteor"), as places in names. A name may have commas
       of its own ("Big, heavy"): the longest name that fits wins. */
    function findMods(text, names) {
        function key(s) {
            return String(s || '').replace(/\|/g, '/').split(',').map(function (p) { return p.trim().toLowerCase(); }).join(',');
        }
        var parts = key(text).split(','), keys = names.map(key), at = [], i = 0;
        while (i < parts.length) {
            var found = -1, n = parts.length;
            for (; n > i; n--) {
                var want = parts.slice(i, n).join(',');
                found = want ? keys.indexOf(want) : -1;
                if (found >= 0) { break; }
            }
            if (found >= 0 && at.indexOf(found) < 0) { at.push(found); }
            i = found >= 0 ? n : i + 1;
        }
        return at;
    }

    /* ----- Alerts to events ----- */

    var KINDS = {
        follow: 'follow', sub: 'sub', subscribe: 'sub', new_sub: 'sub', resub: 'resub',
        giftsub: 'gift', gift_sub: 'gift', subgift: 'gift',
        cheer: 'bits', bit: 'bits', bits: 'bits',
        donation: 'tip', tip: 'tip', superchat: 'tip', super_chat: 'tip',
        raid: 'raid', point: 'points', points: 'points', channel_points: 'points',
        streak: 'streak', watch_streak: 'streak',
        hype_train: 'train', hype_train_start: 'train', hype_train_level: 'train', hype_train_end: 'train'
    };

    function firstNum(values) {
        for (var i = 0; i < values.length; i++) {
            var n = num(values[i], null);
            if (n) { return n; }
        }
        return 0;
    }

    function mediaUrl(dir, name) {
        var n = String(name || '').trim();
        if (!n) { return ''; }
        if (/^https?:\/\//i.test(n)) { return n; }
        var d = String(dir || '').trim();
        var full = (d ? d.replace(/[\\/]+$/, '') + '/' : '') + n.replace(/^[\\/]+/, '');
        if (/^https?:\/\//i.test(full)) { return full; }
        return '/' + full.replace(/\\/g, '/').replace(/^\/+/, '').split('/').map(function (part) {
            var plain = part;
            try { plain = decodeURIComponent(part); } catch (e) { /* a name with a bare % */ }
            return encodeURIComponent(plain);
        }).join('/');
    }

    /* The links a service sent with its alert: avatar, cheermote, badge, reward, emote, sticker, gift. */
    function readImages(images) {
        var out = {};
        Object.keys(images && typeof images === 'object' ? images : {}).forEach(function (k) {
            if (typeof images[k] === 'string' && /^(https:\/\/|\/)/i.test(images[k])) { out[k] = images[k]; }
        });
        return out;
    }

    var CHEERMOTES = /^(?:[a-z]*cheer|cheerwhal|biblethump|corgo|scoops|showlove|seemsgood|kappa|frankerz|heyguys|dansgame|elegiggle|trihard|kreygasm|4head|swiftrage|notlikethis|failfish|vohiyo|pjsalt|mrdestructoid|bitboss)$/i;

    /* A cheer's own words, without its cheermotes (Cheer100). Twitch's fragments say which words those
       are. Without them: its well-known ones, then a channel's own (Mossy50) when their numbers make up
       the rest of the cheer, so "GTA6" and "PS5" stay. */
    function cheerMessage(p, text, bits) {
        var parts = Array.isArray(p.fragments) ? p.fragments.filter(Boolean) : [];
        if (parts.some(function (f) { return f.type === 'cheermote'; })) {
            return parts.map(function (f) { return f.type === 'cheermote' ? ' ' : String(f.text || ''); }).join('');
        }
        var words = text.split(/\s+/).filter(Boolean), left = bits, groups = {}, all = 0;
        words = words.filter(function (w) {
            var m = /^([a-z0-9]*[a-z])(\d+)$/i.exec(w);
            if (!m || !CHEERMOTES.test(m[1])) { return true; }
            left -= Number(m[2]);
            return false;
        });
        if (!(left > 0)) { return words.join(' '); }
        words.forEach(function (w) {
            var m = /^([a-z0-9]*[a-z])(\d+)$/i.exec(w);
            if (!m) { return; }
            var name = '$' + m[1].toLowerCase();
            groups[name] = (groups[name] || 0) + Number(m[2]);
            all += Number(m[2]);
        });
        var one = Object.keys(groups).filter(function (name) { return groups[name] === left; })[0];
        if (!one && all !== left) { return words.join(' '); }
        return words.filter(function (w) {
            var m = /^([a-z0-9]*[a-z])\d+$/i.exec(w);
            return !m || (one && '$' + m[1].toLowerCase() !== one);
        }).join(' ');
    }

    /* Live alerts and the preview's samples name the same things differently; both end up here. */
    function readEvent(p) {
        if (!p || typeof p !== 'object') { return null; }
        var kind = KINDS[String(p.alert_type || p.alerttype || p.type || '').toLowerCase()];
        if (!kind) { return null; }
        var source = String(p.platform || p.source || '').toLowerCase();
        var ev = {
            kind: kind,
            id: String(p.alert_id || p.event_id || ''),
            user: String(p.username || p.user_name || p.conductor_name || p.display_name || ''),
            platform: source === 'youtube' || source === 'kick' ? source
                : (kind === 'tip' ? 'tips' : 'twitch'),
            anonymous: !!p.anonymous,
            amount: 0, tier: 1, prime: false, months: 1, total: 0, qty: 1,
            currency: String(p.currency || 'USD'), text: '', media: '', images: readImages(p.images),
            message: String(p.message || p.donation_message || p.user_input || '')
        };
        var media = p.alert_media && typeof p.alert_media === 'object' ? p.alert_media : p;
        ev.media = mediaUrl(media.gif_dir, media.gif_name);
        if (kind === 'bits') {
            ev.amount = firstNum([p.amt_cheered, p.amount, p.bits, p.quantity]);
            if (ev.platform === 'twitch') { ev.message = cheerMessage(p, ev.message, ev.amount); }
        }
        if (kind === 'tip') {
            ev.amount = firstNum([p.donation_amount, p.amount]);
            ev.text = String(p.donation_text || '');
        }
        if (kind === 'raid') { ev.amount = firstNum([p.raider_count, p.viewers, p.amount]); }
        if (kind === 'points') {
            ev.amount = firstNum([p.point_cost, p.cost, p.amount]);
            ev.text = String(p.alert_name || p.title || '');
            ev.reward = { id: String(p.twitch_reward_id || p.reward_id || ''), title: String(p.alert_name || p.reward_title || p.reward_name || p.title || '') };
        }
        if (kind === 'streak') { ev.amount = firstNum([p.streak_count, p.amount]); }
        if (kind === 'train') { ev.amount = firstNum([p.level, p.hype_train_level]) || 1; }
        if (kind === 'sub' || kind === 'resub' || kind === 'gift') {
            var t = String(p.tier === undefined || p.tier === null ? '' : p.tier).toLowerCase();
            var tn = num(t, 1);
            ev.tier = clamp(Math.floor(tn >= 1000 ? tn / 1000 : tn) || 1, 1, 3);
            ev.prime = kind === 'sub' && (p.is_prime === true || t === 'prime');
            ev.months = Math.max(1, firstNum([p.duration_months]) || 1);
            ev.total = firstNum([p.cumulative_months, p.resub_month, p.months]);
            if (kind === 'gift') { ev.qty = Math.max(1, firstNum([p.gift_qty, p.quantity, p.amount]) || 1); }
            ev.amount = kind === 'gift' ? ev.qty : (kind === 'resub' ? Math.max(ev.total, ev.months) : ev.months);
        }
        return ev;
    }

    function eventAllowed(ev, cfg) {
        return !!(ev && cfg['hc_' + ev.kind + '_on'] && cfg['hc_from_' + ev.platform]);
    }

    function money(amount, currency) {
        try {
            return new Intl.NumberFormat(undefined, {
                style: 'currency', currency: currency || 'USD',
                minimumFractionDigits: amount % 1 ? 2 : 0, maximumFractionDigits: 2
            }).format(amount);
        } catch (e) { return String(amount); }
    }

    function plural(n, one, many) { return n.toLocaleString() + ' ' + (n === 1 ? one : many); }

    /* What {amount} reads in the name popup. */
    function amountText(ev) {
        var tier = ev.tier > 1 ? 'tier ' + ev.tier + ' ' : '';
        switch (ev.kind) {
        case 'follow': return 'followed';
        case 'sub': return ev.prime ? 'Prime sub' : (tier ? 'tier ' + ev.tier + ' sub' : 'new sub') + (ev.months > 1 ? ' × ' + ev.months + ' months' : '');
        case 'resub': return tier + (ev.total > 1 ? 'resub, ' + ev.total + ' months' : 'resub');
        case 'gift': return '+' + plural(ev.qty, tier + 'gift sub', tier + 'gift subs') + (ev.months > 1 ? ' × ' + ev.months + ' months' : '');
        case 'bits': return '+' + plural(ev.amount, 'bit', 'bits');
        case 'tip': return '+' + (ev.text || money(ev.amount, ev.currency));
        case 'raid': return 'raid with ' + plural(ev.amount, 'viewer', 'viewers');
        case 'points': return ev.text || '+' + plural(ev.amount, 'point', 'points');
        case 'streak': return plural(ev.amount, 'stream', 'streams') + ' in a row';
        case 'train': return 'hype train level ' + ev.amount;
        default: return '';
        }
    }

    /* Marks around {amount} in a popup, so it can have its own color. */
    var AMOUNT_ON = '\u0001', AMOUNT_OFF = '\u0002';

    /* The viewer's own words, on one line and no longer than the popup allows. */
    function messageText(ev, cfg) {
        var max = Math.round(clamp(num(cfg.hc_popup_message_max, 60), 0, 500));
        var text = String(ev.message || '').replace(/[\u0000-\u001f\u007f]/g, ' ').replace(/\s+/g, ' ').trim();
        if (!max) { return ''; }
        return text.length > max ? text.slice(0, max).replace(/\s+$/, '') + '\u2026' : text;
    }

    /* The event's own popup text, else the main one. marked: keep the marks around the amount. */
    function popupText(ev, cfg, marked) {
        var user = (ev.user || (ev.anonymous ? 'Anonymous' : '')).replace(/[\u0000-\u001f\u007f]/g, '');
        if (ev.kind === 'train' && !ev.user) { user = ''; }
        var own = String(cfg['hc_' + ev.kind + '_text'] || '').trim();
        var amount = amountText(ev).replace(/[\u0000-\u001f\u007f]/g, '');
        var text = (own || String(cfg.hc_popup_text || '')).replace(/[\u0000-\u001f\u007f]/g, ' ')
            .split('{username}').join(user).split('{event}').join(EVENT_LABELS[ev.kind])
            .split('{message}').join(messageText(ev, cfg))
            .split('{amount}').join(amount ? AMOUNT_ON + amount + AMOUNT_OFF : '')
            .replace(/\s+/g, ' ').trim()
            .replace(/[\s:,\-\u2013\u2014]+$/, '');
        return marked ? text : text.split(AMOUNT_ON).join('').split(AMOUNT_OFF).join('');
    }

    /* ----- Channel point rewards -----
       hc_rewards, one reward per line: title | id | action | option | amount | cooldown s | also drop.
       The id (from the editor's reward list) wins; without one the title is matched. */

    var REWARD_ACTIONS = ['shake', 'quake', 'smash', 'empty', 'drop', 'launch', 'float', 'slowmo', 'break', 'damage', 'repair', 'mod'];

    function rewardRows(cfg) {
        return parseRows(cfg.hc_rewards).map(function (r, i) {
            var action = String(r[2] || '').toLowerCase();
            return {
                i: i, title: r[0] || '', id: r[1] || '', action: REWARD_ACTIONS.indexOf(action) >= 0 ? action : 'shake',
                option: r[3] || '', amount: num(r[4], 0), cooldown: Math.max(0, num(r[5], 0)), drop: /^(yes|true|on|1)$/i.test(r[6] || '')
            };
        });
    }

    function sameTitle(a, b) { return String(a).trim().toLowerCase() === String(b).trim().toLowerCase(); }

    /* Every row for a channel point redemption, top to bottom: one reward can do several things. */
    function matchRewards(ev, cfg) {
        if (!ev || ev.kind !== 'points' || !ev.reward) { return []; }
        var id = ev.reward.id, title = ev.reward.title;
        return rewardRows(cfg).filter(function (r) {
            return r.id && id ? r.id === id : !!title && sameTitle(r.title, title);
        });
    }

    /* {username} and {reward} in a setting's text. */
    function fillIn(text, user, reward) {
        var clean = function (v) { return String(v || '').replace(/[\u0000-\u001f\u007f]/g, ''); };
        var out = String(text || '').split('{username}').join(clean(user)).split('{reward}').join(clean(reward)).replace(/\s+/g, ' ').trim();
        return user ? out : out.replace(/\s+(by|from)$/i, '');
    }

    /* ----- Events to marbles ----- */

    /* The last row whose first number is at or below the amount. */
    function pickStep(rows, amount) {
        var best = null;
        var bestFrom = -Infinity;
        rows.forEach(function (r) {
            var from = num(r[0], null);
            if (from !== null && from <= amount && from >= bestFrom) { best = r; bestFrom = from; }
        });
        return best;
    }

    /* A picture cell: bronze, silver, gold... for a bundled one, or a path / link. */
    var ICONS = {
        bronze: 'coin_bronze', silver: 'coin_silver', gold: 'coin_gold', heart: 'heart', raid: 'raid',
        points: 'points', flame: 'flame', star: 'star', gift: 'gift', train: 'train', crown: 'crown'
    };

    function pictureArt(text) {
        var t = String(text || '').trim();
        if (!t) { return null; }
        var icon = ICONS[t.toLowerCase()];
        return icon ? { t: 'icon', n: icon } : { t: 'img', u: t };
    }

    /* What the service itself shows for this event (a link from the alert), then a bundled picture
       for when there is none or it doesn't load. */
    function serviceArt(ev) {
        var pics = ev.images || {}, chain = [];
        ['sticker', 'gift', 'emote', 'cheermote', 'badge', 'reward'].forEach(function (k) {
            if (!pics[k]) { return; }
            chain.push(k === 'cheermote' && pics.cheermote_moving ? { t: 'url', u: pics[k], m: pics.cheermote_moving } : { t: 'url', u: pics[k] });
        });
        if (ev.kind === 'bits' && ev.platform === 'twitch') { chain.push({ t: 'cheer', a: ev.amount }); }
        chain.push({ t: 'icon', n: bundledIcon(ev) });
        return chain;
    }

    function bundledIcon(ev) {
        switch (ev.kind) {
        case 'sub': return ev.prime ? 'crown' : 'star';
        case 'resub': return 'star';
        case 'tip': case 'bits': return ev.amount >= 50 ? 'coin_gold' : (ev.amount >= 10 ? 'coin_silver' : 'coin_bronze');
        case 'streak': return 'flame';
        case 'follow': return 'heart';
        default: return ev.kind; // gift, train, points, raid
        }
    }

    /* The marble's picture: {main, next...}. null when the event drops nothing (no alert media). */
    function artFor(ev, cfg, rowImage) {
        var p = 'hc_' + ev.kind + '_';
        var mode = cfg[p + 'art'];
        if (!mode || mode === 'same') { mode = cfg.hc_art; }
        var own = pictureArt(rowImage) || pictureArt(cfg[p + 'image']);
        var general = pictureArt(cfg.hc_own_image);
        var chain = [];
        if (mode === 'media') {
            if (ev.media) {
                chain.push({ t: 'media', u: ev.media });
            } else if (cfg.hc_no_media === 'none') {
                return null;
            } else if (cfg.hc_no_media === 'own' && (own || general)) {
                chain.push(own || general);
            }
        } else if (mode === 'own' && !own && general) {
            chain.push(general);
        }
        /* The viewer's picture and a Super Sticker come before the coins of the amount table. */
        if (mode !== 'own' && mode !== 'media' && !pictureArt(cfg[p + 'image'])) {
            if (cfg[p + 'avatar'] && ev.images.avatar && !ev.anonymous) { chain.push({ t: 'avatar', u: ev.images.avatar }); }
            if (ev.images.sticker) { chain.push({ t: 'url', u: ev.images.sticker }); }
        }
        if (own) { chain.push(own); }
        return chain.concat(serviceArt(ev));
    }

    function subRules(ev, cfg, out) {
        var p = 'hc_' + ev.kind + '_';
        var want = ev.prime ? 'prime' : String(ev.tier);
        var row = parseRows(cfg[p + 'tiers']).filter(function (r) { return r[0].toLowerCase() === want; })[0] || [];
        var size = num(row[1], 1);
        var weight = num(row[2], 1);
        var count = Math.max(0, Math.round(num(row[3], 1)));
        var image = row[4] || '';
        var months = Math.min(ev.months, Math.max(1, cfg[p + 'month_max']));
        out.tag = '';
        if (months > 1) {
            if (cfg[p + 'months'] === 'bigger') {
                size *= 1 + (months - 1) * cfg[p + 'month_size'] / 100;
                weight *= months;
                out.tag = ev.months + 'mo';
            } else if (cfg[p + 'months'] === 'more') {
                count *= months;
            }
        }
        if (ev.kind === 'gift' && ev.qty > 1) {
            if (cfg.hc_gift_count === 'more') {
                count *= ev.qty;
            } else if (cfg.hc_gift_count === 'bigger') {
                size *= 1 + Math.min(0.9, (ev.qty - 1) * 0.06);
                weight *= ev.qty;
            }
        }
        if (ev.kind === 'resub' && ev.total > 1) {
            if (cfg.hc_resub_total === 'grow') {
                size *= 1 + Math.min(120, ev.total - 1) * cfg.hc_resub_total_size / 100;
            } else if (cfg.hc_resub_total === 'steps') {
                var step = pickStep(parseRows(cfg.hc_resub_steps), ev.total);
                if (step) {
                    size *= num(step[1], 1);
                    weight *= num(step[2], 1);
                    image = step[3] || image;
                }
            }
        }
        out.size *= size;
        out.weight *= weight;
        out.count = count;
        out.image = image;
        out.tier = ev.tier;
    }

    function amountRules(ev, cfg, out) {
        var p = 'hc_' + ev.kind + '_';
        var lo = Math.max(0, cfg[p + 'min']);
        if (ev.amount < lo) { out.count = 0; return; }
        if (cfg[p + 'mode'] === 'many') {
            out.count = Math.max(1, Math.floor(ev.amount / Math.max(0.01, cfg[p + 'per'])));
        } else {
            /* The square root lets small amounts show a difference too. */
            var span = Math.max(0.01, cfg[p + 'max_at'] - lo);
            var t = Math.sqrt(clamp((ev.amount - lo) / span, 0, 1));
            var biggest = Math.max(out.size, cfg.hc_max_size);
            var grown = out.size + (biggest - out.size) * t;
            out.weight *= Math.pow(grown / out.size, 3);
            out.size = grown;
        }
        var row = cfg[p + 'tiers'] ? pickStep(parseRows(cfg[p + 'tiers']), ev.amount) : null;
        if (row) {
            out.size = num(row[1], out.size);
            out.weight = num(row[2], out.weight);
            out.image = row[3] || '';
        }
    }

    /* True when this event is worth enough to break the cup (the set amount, whatever it drops). */
    function breaksCup(ev, cfg) {
        var at = cfg['hc_' + ev.kind + '_break'];
        return !!(cfg.hc_break && cfg.hc_break_by === 'amount' && at > 0 && ev.amount >= at);
    }

    /* The alert's amount as a share of its Breaks the cup at amount: the damage Hit points takes by value. */
    function valueShare(ev, cfg) {
        var at = num(cfg['hc_' + ev.kind + '_break'], 0);
        return at > 0 && ev.amount > 0 ? ev.amount / at : 0;
    }

    /* [{size (px across), weight, art, tier, tag, breaks, id, val}]; empty when the event drops nothing. */
    function marblesFor(ev, cfg) {
        if (!eventAllowed(ev, cfg)) { return []; }
        var p = 'hc_' + ev.kind + '_';
        var out = { size: Math.max(1, cfg[p + 'size']), weight: Math.max(0.05, cfg[p + 'weight']), count: 1, image: '', tier: 1, tag: '' };
        if (ev.kind === 'sub' || ev.kind === 'resub' || ev.kind === 'gift') {
            subRules(ev, cfg, out);
        } else if (cfg[p + 'mode']) {
            amountRules(ev, cfg, out);
        }
        var art = artFor(ev, cfg, out.image);
        var cap = ev.kind === 'follow' ? 1 : Math.max(1, Math.round(cfg[p + 'cap']));
        var count = art ? Math.min(cap, Math.round(out.count)) : 0;
        var lo = Math.min(cfg.hc_min_size, cfg.hc_max_size);
        var hi = Math.max(cfg.hc_min_size, cfg.hc_max_size);
        var marbles = [];
        for (var i = 0; i < count; i++) {
            marbles.push({
                size: clamp(out.size, lo, hi), weight: Math.max(0.05, out.weight), art: art, tier: out.tier,
                tag: out.tag, breaks: i === 0 && breaksCup(ev, cfg), id: ev.id, kind: ev.kind, val: i === 0 ? valueShare(ev, cfg) : 0
            });
        }
        return marbles;
    }

    /* ----- Cups -----
       half: inner wall from rim to floor as [half width, y]; the other side is its mirror.
       box: the cup's outline with handles and foot [left, top, right, bottom], what fits the block. */
    function bowlCurve() {
        var pts = [[94, 60], [90, 78]];
        for (var i = 0; i < 19; i++) {
            var a = -0.93 + i * (1.18 + 0.93) / 18;
            pts.push([152 * Math.cos(a), 212 + 150 * Math.sin(a)]);
        }
        pts.push([0, 352]);
        return pts;
    }

    var CUPS = {
        jar: { half: [[88, 40], [88, 66], [118, 100], [120, 330], [104, 352], [0, 354]], box: [-126, 28, 126, 360] },
        mug: { half: [[116, 40], [108, 336], [98, 350], [0, 352]], box: [-122, 28, 192, 358] },
        goblet: { half: [[124, 40], [122, 110], [108, 170], [78, 222], [36, 250], [0, 256]], box: [-176, 28, 176, 358] },
        bowl: { half: bowlCurve(), box: [-160, 48, 160, 368] }
    };

    /* Inside shapes for uploaded cups: [share of the half width, share of the height]. */
    var SHAPES = {
        straight: [[1, 0], [1, 0.95], [0.92, 1], [0, 1]],
        tapered: [[1, 0], [0.76, 0.95], [0.68, 1], [0, 1]],
        jar: [[0.73, 0], [0.73, 0.08], [0.98, 0.19], [1, 0.92], [0.87, 0.99], [0, 1]],
        round: (function () {
            return bowlCurve().map(function (p) { return [p[0] / 152, (p[1] - 60) / 292]; });
        }())
    };

    /* The cup a block shows, in cup units. aspect: block width / height (uploaded cups fill the block). */
    function cupFor(cfg, aspect) {
        var name = cfg.hc_cup;
        if (name !== 'custom') {
            name = CUPS[name] ? name : 'jar';
            return { name: name, half: CUPS[name].half, box: CUPS[name].box };
        }
        var h = 330;
        var w = h * clamp(aspect || 0.8, 0.2, 5);
        var inner = w / 2 * clamp(cfg.hc_custom_width, 10, 100) / 100;
        var top = h * clamp(cfg.hc_custom_rim, 0, 90) / 100;
        var floor = Math.max(top + 30, h * (1 - clamp(cfg.hc_custom_floor, 0, 90) / 100));
        return {
            name: 'custom',
            half: (SHAPES[cfg.hc_custom_shape] || SHAPES.straight).map(function (p) {
                return [p[0] * inner, top + p[1] * (floor - top)];
            }),
            box: [-w / 2, 0, w / 2, h]
        };
    }

    function cupOutline(half) {
        var left = half.map(function (p) { return [-p[0], p[1]]; });
        var right = half.map(function (p) { return [p[0], p[1]]; }).reverse();
        return left.concat(right.slice(1));
    }

    /* ----- Simulation ----- */

    var GRAVITY = 1500;
    var MAX_SPEED = 3200;
    var WALL = 4;
    var QUIET_TICKS = 40;
    var HANG_TICKS = 60;
    var FULL = 0.97;      // the part of its height at which a cup counts as full
    var MAX_WAITING = 50; // actions that wait for a busy cup

    /* Cut the half of polygon P that is nearer to b than to a. */
    function clipHalf(P, a, b) {
        var mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2, nx = b[0] - a[0], ny = b[1] - a[1];
        var out = [];
        for (var i = 0; i < P.length; i++) {
            var p = P[i], q = P[(i + 1) % P.length];
            var u = (p[0] - mx) * nx + (p[1] - my) * ny;
            var v = (q[0] - mx) * nx + (q[1] - my) * ny;
            if (u <= 0) { out.push(p); }
            if (u * v < 0) {
                var t = u / (u - v);
                out.push([p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]);
            }
        }
        return out;
    }

    /* Voronoi pieces of the cup's box, small ones around the hit. */
    function shatter(hit, box, count, rng) {
        var w = box[2] - box[0], h = box[3] - box[1];
        var seeds = [];
        var near = Math.round(count * 0.38);
        for (var i = 0; i < count; i++) {
            if (i < near) {
                var a = rng() * Math.PI * 2, d = 12 + rng() * 95;
                seeds.push([hit[0] + Math.cos(a) * d, hit[1] + Math.sin(a) * d]);
            } else {
                seeds.push([box[0] + rng() * w, box[1] + rng() * h]);
            }
        }
        var pad = 8;
        return seeds.map(function (s, si) {
            var P = [[box[0] - pad, box[1] - pad], [box[2] + pad, box[1] - pad], [box[2] + pad, box[3] + pad], [box[0] - pad, box[3] + pad]];
            for (var j = 0; j < seeds.length && P.length; j++) {
                if (j !== si) { P = clipHalf(P, s, seeds[j]); }
            }
            return P;
        }).filter(function (P) { return P.length > 2; });
    }

    function makeRng(seed) {
        var s = (seed % 2147483646) + 1;
        return function () { s = (s * 16807) % 2147483647; return s / 2147483647; };
    }

    /*
     * o: cup {half, box}; arena {l, r, t, b} (the template's edges); rng; on(type, data); and
     * gravity, bounce, bounceLight, bounceHeavy, weightLight, weightHeavy, impact, impactShake,
     * friction, wallBounce, sideWalls, topWall, dropFrom, gapTicks,
     * full, maxMarbles, spill, breakOn, breakBy, breakStrength, breakWeight, crackStrength, crackWeight,
     * cracksToBreak, hp, hpDamage, minFill, blast, shards, after, goal, goalHeight, goalThen, smashSlowmo.
     * breakBy: amount (the alert's amount), impact (weight x speed), weight, hp (hit points).
     * on() types: spawn, land, thud, crack, boom, newcup, broken, full, emptied, goal, missed,
     * smash (a smash starts), smashed (it bursts the cup), damage (the cup took damage or was repaired).
     */
    function Sim(o) {
        this.o = Object.assign({
            gravity: 1, bounce: 0.45, bounceLight: 1, bounceHeavy: 1, weightLight: 0.5, weightHeavy: 10, impact: 0,
            impactShake: false, friction: 0.5, wallBounce: 0.7, sideWalls: true, topWall: true,
            dropFrom: 'center', gapTicks: 0, full: 'spill', maxMarbles: 150, spill: 0, breakOn: true, breakBy: 'amount',
            breakStrength: 22, breakWeight: 8, crackStrength: 0, crackWeight: 0, cracksToBreak: 5, hp: 1000, hpDamage: 'impact',
            minFill: 0, blast: 1, shards: 52, after: 'marble', goal: false, goalHeight: 0.8,
            goalThen: 'nothing', smashSlowmo: true
        }, o || {});
        this.rng = this.o.rng || Math.random;
        this.marbles = [];
        this.queue = [];
        this.shards = [];
        this.state = 'ok';
        this.t = 0;
        this.still = 0;
        this.cool = 0;
        this.fullTicks = 0;
        this.isFull = false;
        this.goalTicks = 0;
        this.goalDone = false;
        this.wobble = 0;
        this.cupY = 0;
        this.pairs = [];
        this.timeScale = 1;   // slow motion during a smash: the block ticks this much slower
        this.gScale = 1;      // Float: gravity for a while
        this.gTimer = 0;
        this.quakeT = 0;
        this.lidT = 0;        // a quake, float or launch: an unseen lid keeps the cup's marbles in
        this.sm = null;       // the smash being played
        this.waiting = [];    // smashes and other actions asked for while the cup was busy: [name, function]
        this.bounced = [];    // modified marbles that bounced this tick
        this.tool = null;     // what to draw for the smash: wrecking ball, hammer or bolt
        this.squash = 0;
        this.dark = 0;
        this.crackAmt = 0;
        this.hanging = 0;     // ticks the next drop waits for a marble that hangs in its way
        this.damage = 0;      // durability used up: 0 is a whole cup, 1 breaks it
        this.scarred = false; // the cracks of the damage have their own pattern (sim.cells, sim.hit)
        this.setCup(this.o.cup || { half: CUPS.jar.half, box: CUPS.jar.box }, this.o.arena || { l: -600, r: 600, t: -330, b: 390 });
    }

    Sim.prototype.emit = function (type, data) { if (this.o.on) { this.o.on(type, data); } };

    /* -1 (as light as Lightest at weight, or lighter) through 0 (weight 1) to 1 (Heaviest at weight). */
    Sim.prototype.heaviness = function (w) {
        var o = this.o, lw = Math.log(Math.max(0.01, w));
        if (lw <= 0) { return -clamp(lw / Math.log(clamp(o.weightLight, 0.01, 0.99)), 0, 1); }
        return clamp(lw / Math.log(clamp(o.weightHeavy, 1.01, 1000)), 0, 1);
    };

    /* How much of its speed a marble keeps when it bounces: Bounce at weight 1, times the light
       multiplier for light marbles and the heavy one for heavy marbles (in between on a log scale). */
    Sim.prototype.bounceFor = function (w) {
        var o = this.o, h = this.heaviness(w);
        var times = h < 0 ? 1 + (o.bounceLight - 1) * -h : 1 + (o.bounceHeavy - 1) * h;
        return clamp(o.bounce * Math.max(0, times), 0, 0.92);
    };

    Sim.prototype.bounceOf = function (b) {
        if (b.e === undefined) { b.e = this.bounceFor(b.w) * (b.eMul || 1); }
        return Math.min(0.97, b.e);
    };

    /* A heavy marble hitting hard shoves the marbles around where it lands. */
    Sim.prototype.thud = function (b, speed) {
        var o = this.o, h = this.heaviness(b.w);
        if (o.impact <= 0 || h <= 0.12 || speed < 250 || (b.thudAt !== undefined && this.t - b.thudAt < 20)) { return; }
        b.thudAt = this.t;
        var power = h * o.impact * Math.min(speed, 2600) / 1000, reach = b.r * (2 + 1.5 * power), B = this.marbles;
        for (var i = 0; i < B.length; i++) {
            var c = B[i];
            if (c === b) { continue; }
            var dx = c.x - b.x, dy = c.y - b.y, d = Math.sqrt(dx * dx + dy * dy);
            if (d > reach + c.r || d < 1e-6) { continue; }
            var push = 700 * power * (1 - Math.max(0, d - c.r) / reach) / Math.sqrt(Math.max(0.3, c.w));
            c.vx += dx / d * push;
            c.vy += (dy / d - 0.7) * push;
        }
        if (o.impactShake) { this.wobble = Math.max(this.wobble, Math.round(clamp(4 + power * 9, 4, 20))); }
        this.still = 0;
        this.emit('thud', { b: b, power: power, x: b.x, y: b.y + b.r });
    };

    Sim.prototype.setCup = function (cup, arena) {
        this.cup = cup;
        var pts = cupOutline(cup.half);
        this.segs = [];
        for (var i = 1; i < pts.length; i++) {
            var ex = pts[i][0] - pts[i - 1][0], ey = pts[i][1] - pts[i - 1][1];
            this.segs.push({ x: pts[i - 1][0], y: pts[i - 1][1], ex: ex, ey: ey, len2: ex * ex + ey * ey,
                y0: Math.min(pts[i - 1][1], pts[i][1]), y1: Math.max(pts[i - 1][1], pts[i][1]),
                x0: Math.min(pts[i - 1][0], pts[i][0]), x1: Math.max(pts[i - 1][0], pts[i][0]) });
        }
        this.rim = cup.half[0][1];
        this.neck = cup.half[0][0];
        this.floor = cup.half[cup.half.length - 1][1];
        this.wide = cup.half.reduce(function (m, p) { return Math.max(m, p[0]); }, 0);
        /* How far the inside reaches from the middle, every 4 units down from the rim. */
        this.halves = [];
        for (var y = this.rim, at = 1, h = cup.half; y <= this.floor; y += 4) {
            while (at < h.length - 1 && h[at][1] < y) { at++; }
            var share = (y - h[at - 1][1]) / Math.max(1e-6, h[at][1] - h[at - 1][1]);
            this.halves.push(h[at - 1][0] + (h[at][0] - h[at - 1][0]) * clamp(share, 0, 1));
        }
        /* A cup that hangs over an edge of the template keeps its marbles: that edge moves out. */
        this.arena = {
            l: Math.min(arena.l, -this.wide - 10), r: Math.max(arena.r, this.wide + 10),
            t: Math.min(arena.t, this.rim - 40), b: Math.max(arena.b, this.floor + 10)
        };
    };

    /* The widest marble that still falls through the rim. */
    Sim.prototype.maxRadius = function () { return this.neck * 0.62; };

    /* d: {r, w, breaks, ...}; anything else on it travels with the marble. */
    Sim.prototype.add = function (d, first) {
        d.r = clamp(d.r, 5, this.maxRadius());
        d.w = Math.max(0.05, d.w);
        this.still = 0;
        /* What breaks the cup never waits behind a long line of small marbles. */
        if (first || d.breaks) { this.queue.unshift(d); } else { this.queue.push(d); }
    };

    Sim.prototype.wake = function () { this.still = 0; };

    /* A marble placed straight into the scene (a modifier's fragments, clones, hatchlings), or null
       when the cup holds all it may. It never breaks the cup or counts as a drop. */
    Sim.prototype.spawnAt = function (d, x, y, vx, vy) {
        if (this.marbles.length >= this.o.maxMarbles) { return null; }
        this.serial = (this.serial || 0) + 1;
        var r = clamp(d.r, 3, this.maxRadius());
        var m = Object.assign(d, {
            r: r, w: Math.max(0.05, d.w), x: x, y: y, vx: vx || 0, vy: vy || 0, a: this.rng() * Math.PI * 2, born: this.serial,
            inside: true, incup: y - r > this.rim && Math.abs(x) < this.wide, touch: false, hit: false, re: true, breaks: false
        });
        m.e = undefined;
        this.marbles.push(m);
        this.still = 0;
        return m;
    };

    /* 0 (empty) to 1 (heaped up to the rim), from marbles that lie in the cup. */
    Sim.prototype.fill = function () {
        var top = this.floor, B = this.marbles;
        for (var i = 0; i < B.length; i++) {
            var b = B[i];
            /* One still on its way down (high above the rim, nothing touched yet) doesn't count, and
               neither does one that floats (a balloon under the rim of an empty cup). */
            if (b.touch && !(b.g <= 0) && b.y > this.rim - 60 && b.y - b.r < top && Math.abs(b.vy) < 60 && b.y < this.floor &&
                    Math.abs(b.x) < this.wide) { top = b.y - b.r; }
        }
        return clamp((this.floor - top) / (this.floor - this.rim), 0, 1);
    };

    Sim.prototype.removeOldest = function () {
        if (!this.marbles.length) { return; }
        var at = 0;
        for (var i = 1; i < this.marbles.length; i++) {
            if (this.marbles[i].born < this.marbles[at].born) { at = i; }
        }
        this.marbles.splice(at, 1);
        this.still = 0;
    };

    Sim.prototype.feed = function () {
        if (this.state !== 'ok' || !this.queue.length) { return; }
        if (this.cool > 0) { this.cool--; return; }
        var o = this.o, d = this.queue[0];
        var x = d.re || d.breaks ? 0 : (this.rng() - 0.5) * this.neck * (o.dropFrom === 'random' || d.pour ? 1.3 : 0.5);
        var reach = this.neck - d.r * 0.6;
        x = clamp(x, -Math.max(0, reach), Math.max(0, reach));
        var y = this.arena.t - d.r, B = this.marbles, neck = this.neck, block = null;
        /* A marble in the way of a drop from height y. */
        function inTheWay(b) {
            /* Poured marbles fall side by side at one speed, so they only need a gap of their own size. */
            var both = d.pour && b.pour, room = b.r + d.r + (both ? 6 : neck * 0.35);
            return Math.abs(b.y - y) < room && Math.abs(both ? b.x - x : b.x) < room ? room : 0;
        }
        for (var go = 0; go < 6; go++) {
            block = null;
            for (var i = 0; i < B.length && !(block && !block.hit); i++) { if (inTheWay(B[i])) { block = B[i]; } }
            if (!block) { break; }
            if (!block.hit) {   /* still falling: wait until it is out of the way, but not for one that hangs still */
                if (Math.abs(block.vy) > 5) { this.hanging = 0; }
                if (++this.hanging < HANG_TICKS) { return; }
            }
            /* The pile itself reaches up here (a cup close to the template's top): drop from above it. */
            y = block.y - inTheWay(block) - 1;
        }
        if (block) { return; }
        this.hanging = 0;
        if (!d.breaks && !d.re) {
            if (o.full === 'stop' && (this.isFull || this.marbles.length >= o.maxMarbles)) {
                this.queue.shift();
                this.emit('missed', d);
                return;
            }
            if (o.full === 'empty' && this.marbles.length >= o.maxMarbles) { this.reachFull(); return; }
            if (o.full === 'oldest' && this.isFull) { this.removeOldest(); }
        }
        while (this.marbles.length >= o.maxMarbles) { this.removeOldest(); }
        this.queue.shift();
        this.still = 0;
        this.cool = d.pour ? 0 : o.gapTicks;
        this.serial = (this.serial || 0) + 1;
        var m = Object.assign({}, d, { x: x, y: y, vx: 0, vy: 0, a: this.rng() * Math.PI * 2, born: this.serial, inside: false, touch: false });
        this.marbles.push(m);
        this.emit('spawn', m);
    };

    /* Open the floor; the cup is ready again once the marbles are gone. */
    Sim.prototype.empty = function () {
        this.still = 0;
        if (this.state === 'ok') { this.state = 'emptying'; this.t = 0; }
    };

    /* strength: 1 is the usual shake, 3 throws the marbles out. */
    Sim.prototype.shake = function (strength) {
        if (this.state !== 'ok') { return; }
        var k = clamp(num(strength, 1) || 1, 0.2, 3);
        this.still = 0;
        this.wobble = Math.round(26 * Math.min(2, k));
        for (var i = 0; i < this.marbles.length; i++) {
            var b = this.marbles[i];
            b.vy -= (380 + this.rng() * 420) * k;
            b.vx += (this.rng() - 0.5) * 500 * k;
        }
    };

    /* The cup rumbles for a while, tossing the marbles a little all the time. */
    Sim.prototype.quake = function (seconds) {
        this.quakeT = Math.max(this.quakeT, Math.round(clamp(num(seconds, 3), 0.2, 60) * 60));
        this.lidFor(this.quakeT);
        this.still = 0;
        for (var i = 0; i < this.marbles.length; i++) { this.marbles[i].jolt = 0; }
    };

    Sim.prototype.quakeStep = function () {
        this.quakeT--;
        this.still = 0;
        this.wobble = Math.max(this.wobble, 6);
        if (this.quakeT % 5 || (this.state !== 'ok' && this.state !== 'smash')) { return; }
        for (var i = 0; i < this.marbles.length; i++) {
            var b = this.marbles[i], f = 1 / Math.sqrt(Math.max(0.5, b.w));
            if (b.vy < -60 || (b.jolt && this.quakeT > b.jolt)) { continue; }  /* only the ones resting on something get jolted */
            b.jolt = this.quakeT - 15 - Math.floor(this.rng() * 30);  /* let it come back down before the next one */
            b.vx += (this.rng() - 0.5) * 220 * f;
            b.vy = -this.upTo(b, (60 + this.rng() * 260) * f) * (b.free ? 1 : 0.45 + this.rng() * 0.4);  /* the held ones hop short of the rim */
        }
    };

    /* An upward speed no faster than one that just reaches the rim, so a jolt never throws a marble out. */
    Sim.prototype.upTo = function (b, speed) {
        if (b.free) { return speed * 1.7; }
        var room = b.y - (this.rim + b.r * 1.5), g = GRAVITY * this.o.gravity * this.gScale;
        if (g < 0) { g *= -HELD; }
        if (g <= 0) { return room > 0 ? Math.min(speed, 300) : 0; }
        return room > 0 ? Math.min(speed, Math.sqrt(2 * g * room)) : 0;
    };

    /* Every marble jumps up; light ones higher. power 1 is a good hop. */
    Sim.prototype.launch = function (power) {
        if (this.state !== 'ok' && this.state !== 'smash') { return; }
        var k = clamp(num(power, 1), 0.05, 5);
        this.loosen();
        for (var i = 0; i < this.marbles.length; i++) {
            var b = this.marbles[i], f = (520 + this.rng() * 480) * k / Math.sqrt(Math.max(0.5, b.w));
            b.vy = -this.upTo(b, f - Math.min(b.vy, 0));
            b.vx += (this.rng() - 0.5) * 240 * Math.min(k, 1.5);
        }
        this.wobble = Math.max(this.wobble, 10);
        this.lidFor(0);
        this.still = 0;
    };

    var HELD = 0.3;  // through a gravity flip, the marbles that aren't knocked out still fall gently down

    /* Hold the marbles in for this many ticks, and two seconds more for the ones still in the air. */
    Sim.prototype.lidFor = function (ticks) { this.loosen(); this.lidT = Math.max(this.lidT, ticks + 120); };

    /* A loose marble that clears the rim tumbles outward over the edge, so it spills instead of
       dropping straight back in. */
    Sim.prototype.tumble = function () {
        for (var i = 0; i < this.marbles.length; i++) {
            var b = this.marbles[i];
            if (!b.free || b.out || b.y + b.r > this.rim) { continue; }
            b.out = true;
            var side = Math.abs(b.x) > 4 ? (b.x > 0 ? 1 : -1) : (this.rng() < 0.5 ? -1 : 1);
            b.vx = side * (170 + this.rng() * 170) + b.vx * 0.3;
        }
    };

    /* As the lid goes on, a share of the marbles (Knocked out) is loose: the lid doesn't hold them and
       a jolt isn't capped for them, so a quake or a launch spills some marbles but never empties the cup. */
    Sim.prototype.loosen = function () {
        if (this.lidT > 0) { return; }
        var p = clamp(num(this.o.spill, 0), 0, 1), rng = this.rng, top = [];
        for (var i = 0; i < this.marbles.length; i++) {
            var b = this.marbles[i];
            b.free = false;
            if (p > 0 && b.incup) { top.push({ b: b, y: b.y - rng() * b.r * 4 }); }
        }
        /* The top of the pile goes, give or take a marble or two: a buried one couldn't get out. */
        top.sort(function (a, c) { return a.y - c.y; });
        for (i = 0; i < Math.round(p * top.length); i++) { top[i].b.free = true; }
    };

    /* Low gravity for a while: the marbles drift up and float back down. */
    Sim.prototype.float = function (seconds) {
        this.setGravity(0.12);
        this.gTimer = Math.round(clamp(num(seconds, 5), 0.2, 120) * 60);
        this.lidFor(this.gTimer);
        this.launch(0.3);
    };

    /* Change gravity; marbles in the air keep the height they were going to reach, so none sails out. */
    Sim.prototype.setGravity = function (scale) {
        var k = scale * this.gScale > 0 ? Math.sqrt(scale / this.gScale) : 1;
        this.gScale = scale;
        for (var i = 0; i < this.marbles.length; i++) { if (this.marbles[i].vy < 0) { this.marbles[i].vy *= k; } }
    };

    /* ----- Smashes: a channel point reward breaks the cup with a show -----
       wreck: a wrecking ball (the reward's icon) swings in from a side and through the cup.
       hammer: a giant hammer swings down from above onto the rim; the cup squashes, then bursts.
       lightning: the template darkens, a bolt hits the rim, cracks glow and the glass blows out. */

    var HAMMER = { hw: 88, hh: 50 };   // the head: half its length, half its thickness (cup units)
    var SMASH_STYLES = ['wreck', 'hammer', 'lightning'];

    function easeOut(t) { return 1 - Math.pow(1 - t, 3); }
    function easeInOut(t) { return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2; }
    function unit(x, y) { var l = Math.sqrt(x * x + y * y) || 1; return [x / l, y / l]; }

    /* style: one of SMASH_STYLES, anything else picks one. data travels to the 'smash' and 'smashed' events. */
    Sim.prototype.smash = function (style, data) {
        if (!this.o.breakOn) { return; }
        if (SMASH_STYLES.indexOf(style) < 0) { style = SMASH_STYLES[Math.floor(this.rng() * SMASH_STYLES.length)]; }
        this.still = 0;
        if (this.state !== 'ok' || this.sm) {
            this.wait(style, function () { this.smash(style, data); });
            return;
        }
        this.sm = { style: style, t: 0, at: -1, side: this.rng() < 0.5 ? 1 : -1, data: data || {}, done: false };
        this.state = 'smash';
        this.t = 0;
        this.emit('smash', this.sm);
    };

    /* Breaking, emptying, getting a new cup, or about to be broken by a marble on its way. rumble:
       for what also goes on during a smash (quake, launch, low gravity). */
    Sim.prototype.busy = function (rumble) {
        if (rumble) { return this.state !== 'ok' && this.state !== 'smash'; }
        return this.state !== 'ok' || !!this.sm || this.doomed() || (this.waiting.length > 0 && !this.turn);
    };

    Sim.prototype.doomed = function () {
        function sure(b) { return b.force && b.breaks && !b.hit; }
        return this.queue.some(sure) || this.marbles.some(sure);
    };

    Sim.prototype.wait = function (name, action) {
        if (this.waiting.length < MAX_WAITING) { this.waiting.push([name, action]); }
        this.still = 0;
    };

    Sim.prototype.slow = function (v) { this.timeScale = this.o.smashSlowmo ? v : 1; };

    Sim.prototype.smashStep = function () {
        var sm = this.sm;
        SMASHES[sm.style].call(this, sm, sm.t++);
        if (sm.done && this.state === 'ok') {
            this.sm = null;
            this.tool = null;
            this.timeScale = 1;
            this.squash = 0;
            this.dark = 0;
            this.crackAmt = 0;
        }
    };

    Sim.prototype.smashCrack = function (hit) {
        this.hit = hit;
        this.cells = shatter(hit, this.cup.box, clamp(Math.round(this.o.shards), 8, 120), this.rng);
        this.crackAmt = 0.05;
        this.emit('crack', { x: hit[0], y: hit[1], smash: true });
    };

    /* Burst the cup from origin: away from it, with bias of the push along dirFor(x, y). */
    Sim.prototype.blastFrom = function (origin, force, dirFor, bias, tint) {
        var rng = this.rng, power = force * this.o.blast, i;
        this.state = 'boom';
        this.t = 0;
        this.big = null;
        this.blastAt = origin;
        this.crackAmt = 0;
        this.flashTint = tint || '';
        for (i = 0; i < this.marbles.length; i++) {
            var b = this.marbles[i], dx = b.x - origin[0], dy = b.y - origin[1], d = Math.sqrt(dx * dx + dy * dy) || 1;
            var f = power * (0.65 + rng() * 0.7) / (1 + d / 900) / Math.sqrt(Math.max(0.5, b.w)), u = dirFor(b.x, b.y);
            b.vx = (dx / d * (1 - bias) + u[0] * bias) * f;
            b.vy = (dy / d * (1 - bias) + u[1] * bias) * f - 120;
        }
        this.shards = this.cells.map(function (c) {
            var x = 0, y = 0;
            c.forEach(function (p) { x += p[0] / c.length; y += p[1] / c.length; });
            var sx = x - origin[0], sy = y - origin[1], len = Math.sqrt(sx * sx + sy * sy) || 1, u = dirFor(x, y);
            var f = power * 0.75 * (0.5 + rng() * 0.7);
            return { cell: c, ox: x, oy: y, x: x, y: y, a: 0, vx: (sx / len * (1 - bias) + u[0] * bias) * f,
                vy: (sy / len * (1 - bias) + u[1] * bias) * f - 100, va: (rng() - 0.5) * 11 };
        });
        this.emit('boom', { x: origin[0], y: origin[1], smash: this.sm ? this.sm.style : '' });
        this.emit('smashed', this.sm);
    };

    /* Each runs once a tick with the smash and its tick count. Times are ticks (60 a second). */
    var SMASHES = {
        wreck: function (sm, t) {
            var R = 52, L = 412, sd = sm.side, hitY = this.rim + (this.floor - this.rim) * 0.35;
            var hitAng = Math.asin(clamp((-this.wide - R) / L, -0.95, 0.95));
            var pivot = sm.pivot || (sm.pivot = [0, hitY - L * Math.cos(hitAng)]);
            var start = -1.45, pre = 15, T1 = 33, dt = t - pre, ang;
            /* Faster and faster into the cup, then straight through at most of its speed and away. */
            if (dt < 0) { ang = start; } else if (dt < T1) { ang = start + (hitAng - start) * (dt / T1) * (dt / T1); } else {
                ang = hitAng + 2 * (hitAng - start) / T1 * 0.7 * (dt - T1);
            }
            if (dt >= T1 && sm.at < 0) {
                sm.at = t;
                this.smashCrack([sd * -this.wide, hitY]);
                this.crackAmt = 0.4;
                this.slow(0.125);
            }
            if (sm.at >= 0) {
                var k = t - sm.at;
                if (k === 1) { this.blastFrom(this.hit, 1500, function () { return unit(sd, -0.35); }, 0.55); }
                if (k > 3) { this.slow(k < 15 ? 0.125 + (k - 4) / 11 * 0.875 : 1); }
                if (ang > 1.7) { sm.done = true; }
            }
            this.tool = ang <= 1.7 ? { kind: 'wreck', x: pivot[0], y: pivot[1], ang: ang * sd, len: L, r: R } : null;
        },
        /* Like driving a nail: the hand stays off to one side at the height of the rim, the hammer is
           raised overhead, and the head comes down in an arc onto the top of the cup, handle level at the hit.
           phi: the handle's angle above level; the head is at hand + L * (-side * cos phi, -sin phi). */
        hammer: function (sm, t) {
            var sd = sm.side, rim = this.rim, handY = rim - HAMMER.hw, out = 0, phi = 0;
            /* The handle fits the room above the cup, so the hammer raised overhead stays on the template. */
            var L = sm.len || (sm.len = clamp((handY - this.arena.t) * 1.05, 150, 300));
            if (sm.at < 0) {
                if (t < 16) { phi = 0.7 + (1.6 - 0.7) * easeOut(t / 16); }              // raised up beside the cup
                else if (t < 24) { phi = 1.6 + 0.12 * easeInOut((t - 16) / 8); }       // a little further back
                else {                                                                  // and down onto it
                    var u = Math.min(1, (t - 24) / 10);
                    phi = 1.72 * (1 - Math.pow(u, 2.2));
                    if (u >= 1) { sm.at = t; this.smashCrack([0, rim + 12]); this.slow(0.175); }
                }
            }
            if (sm.at >= 0) {
                var k = t - sm.at;
                if (k < 3) { this.squash = Math.sin(Math.min(1, (k + 1) / 3) * Math.PI / 2); this.crackAmt = (k + 1) / 3; }
                if (k === 3) {
                    this.blastFrom([0, rim + 30], 1650, function (x) { return unit(x >= 0 ? 1 : -1, -0.12); }, 0.65);
                    this.slow(0.25);
                }
                if (k >= 3) {
                    var v = k - 3;
                    phi = v < 8 ? 0.35 * Math.sin(v / 8 * Math.PI / 2) : 0.35 + 0.9 * easeInOut(Math.min(1, (v - 8) / 30));  // bounces up
                    out = v < 8 ? 0 : 700 * easeInOut(Math.min(1, (v - 8) / 30));                                         // and is taken away
                    this.squash = Math.max(0, 1 - v / 2);
                    sm.ring = Math.min(1, v / 14);
                    if (v === 3) { this.slow(1); }
                    if (v >= 40) { sm.done = true; }
                }
            }
            var hx = sd * (L + out), x = hx - sd * L * Math.cos(phi), y = handY - L * Math.sin(phi);
            this.tool = sm.done ? null : { kind: 'hammer', x: x, y: y, ang: Math.atan2(handY - y, hx - x), flip: sd < 0, len: L };
        },
        lightning: function (sm, t) {
            var sd = sm.side, rim = this.rim, k = t - 28;
            this.tool = null;
            if (k < 0) { this.dark = 0.62 * Math.min(1, t / 24); return; }
            if (k === 0) { sm.at = t; sm.to = [sd * 26, rim + 4]; this.smashCrack(sm.to); this.slow(0.2); }
            if (k < 7) {
                this.crackAmt = Math.min(1, (k + 1) / 6);
                this.dark = 0.62;
                sm.white = k === 0 ? 1 : (k === 2 ? 0.6 : 0);
                this.tool = { kind: 'bolt', to: sm.to, top: this.arena.t };
            }
            if (k === 7) {
                sm.white = 0;
                this.blastFrom([sd * 26, rim + 10], 1500, function (x, y) { return unit(x * 0.6, (y - rim) * 0.25 + 30); }, 0.35, 'blue');
                this.slow(1);
            }
            if (k > 7) {
                this.dark = Math.max(0, 0.62 - (k - 7) * 0.03);
                if (!this.dark) { sm.done = true; }
            }
        }
    };

    /* A full cup counts as 97% (fill), so a goal at the very top is reached there too. */
    Sim.prototype.goalAt = function () { return Math.min(FULL, this.o.goalHeight); };

    Sim.prototype.reachGoal = function () {
        this.goalDone = true;
        this.goalTicks = 0;
        this.emit('goal', {});
        if (this.o.goalThen === 'empty' && this.state === 'ok') { this.empty(); }
    };

    Sim.prototype.reachFull = function () {
        /* Before a full cup empties: it reached its goal line too. */
        if (this.o.goal && !this.goalDone && this.fill() >= this.goalAt()) { this.reachGoal(); }
        this.isFull = true;
        this.fullTicks = 0;
        this.emit('full', {});
        if (this.o.full === 'empty') { this.empty(); }
    };

    /* Nothing moves and nothing waits: the page can stop drawing until the next drop. */
    Sim.prototype.asleep = function () {
        return this.state === 'ok' && !this.queue.length && this.still >= QUIET_TICKS && this.wobble <= 0 &&
            !this.sm && !this.waiting.length && this.quakeT <= 0 && this.gTimer <= 0 &&
            !(this.fullTicks > 0 && !this.isFull) && !(this.goalTicks > 0 && !this.goalDone);
    };

    /* One 60th of a second. False when there was nothing to do. */
    Sim.prototype.tick = function () {
        if (this.asleep()) { return false; }
        this.t++;
        if (this.wobble > 0) { this.wobble--; }
        if (this.quakeT > 0) { this.quakeStep(); }
        if (this.lidT > 0) { this.tumble(); }
        if (this.lidT > 0 && --this.lidT === 0) { this.marbles.forEach(function (b) { b.free = b.out = false; }); }
        if (this.gTimer > 0 && --this.gTimer === 0) { this.setGravity(1); }
        if (this.sm) {
            this.smashStep();
        } else if (this.waiting.length && this.state === 'ok' && !this.doomed()) {
            this.turn = true;
            this.waiting.shift()[1].call(this);
            this.turn = false;
        }
        this.feed();
        this.bounced = [];
        this.step();
        /* Told after the step: what a bounce does may add or take away marbles. */
        for (var h = 0; h < this.bounced.length; h++) {
            if (this.bounced.indexOf(this.bounced[h]) === h) { this.emit('bounce', this.bounced[h]); }
        }
        var B = this.marbles, fast = 0, i;
        for (i = 0; i < B.length; i++) {
            var v = B[i].vx * B[i].vx + B[i].vy * B[i].vy;
            if (v > fast) { fast = v; }
            if (B[i].grow) { this.growMarble(B[i]); fast = Infinity; }
            if (B[i].fx && B[i].hit && !B[i].rested) {
                B[i].calm = v < 120 ? (B[i].calm || 0) + 1 : 0;
                if (B[i].calm >= 20) { B[i].rested = true; this.emit('rest', B[i]); }
            }
        }
        if (fast > 36) { this.still = 0; } else { this.still++; }
        if (this.state === 'ok') { this.checkHits(); }
        if (this.state === 'ok') { this.checkLevels(); }
        if (this.state === 'crack' && this.t >= 9) { this.explode(); }
        if (this.state === 'boom') { this.moveShards(); }
        if (this.state === 'newcup') { this.bringCup(); }
        if (this.state === 'emptying') { this.finishEmpty(); }
        return true;
    };

    Sim.prototype.growMarble = function (b) {
        b.r = Math.min(b.grow, b.r * 1.04 + 0.1);
        if (b.r >= b.grow) { b.grow = 0; }
    };

    /* A marble's first touch: the landing sound, and the test for breaking the cup. */
    Sim.prototype.checkHits = function () {
        var o = this.o;
        for (var i = 0; i < this.marbles.length; i++) {
            var b = this.marbles[i];
            if (b.hit || !b.touch) { continue; }
            b.hit = true;
            this.emit('land', b);
            this.thud(b, b.speed || 0);
            if (!o.breakOn || b.re) { continue; }
            if (b.breaks) {
                if (b.force || this.fill() >= o.minFill) { this.crack(b); return; }
                continue;
            }
            if (!b.pour && this.hitCup(b)) { this.crack(b); return; }  // small poured marbles (Fill, Drop small marbles) don't wear it down
        }
    };

    /* What a landing does to the cup in the hit modes: true when it breaks it. */
    Sim.prototype.hitCup = function (b) {
        var o = this.o, by = o.breakBy, impact = b.w * Math.max(700, b.speed || 0) / 1000;
        if (by === 'impact' || by === 'weight') {
            var v = by === 'impact' ? impact : b.w, crackAt = by === 'impact' ? o.crackStrength : o.crackWeight;
            if (v >= (by === 'impact' ? o.breakStrength : o.breakWeight) && this.fill() >= o.minFill) {
                return true;
            }
            if (crackAt > 0 && v >= crackAt) { return this.hurt(this.crackShare(), b, 1); }
        } else if (by === 'hp') {
            var hp = Math.max(1, num(o.hp, 1000)), pts = o.hpDamage === 'weight' ? 10 * b.w : o.hpDamage === 'marble' ? 10
                : o.hpDamage === 'value' ? (b.val || 0) * hp : 10 * impact;
            if (pts > 0) { return this.hurt(pts / hp, b, 0); }
        }
        return false;
    };

    /* One crack's share of the durability; with no number of cracks set, cracks only show. */
    Sim.prototype.crackShare = function () { return this.o.cracksToBreak >= 1 ? 1 / Math.round(this.o.cracksToBreak) : 0.12; };

    /* Damage toward breaking (share of the whole durability). True once it is used up, when the
       caller breaks the cup its own way; a cup below Only when this full waits at no durability. */
    Sim.prototype.hurt = function (share, b, crack) {
        if (!this.o.breakOn || this.state !== 'ok' || !(share > 0)) { return false; }
        this.scar(b);
        var by = this.o.breakBy, cap = crack && (by === 'impact' || by === 'weight') && !(this.o.cracksToBreak >= 1) ? 0.96 : 1;
        this.damage = Math.min(cap, this.damage + share);
        if (this.damage > 1 - 1e-6) { this.damage = 1; }
        this.wobble = Math.max(this.wobble, crack ? 10 : 4);
        this.still = 0;
        this.emit('damage', { damage: this.damage, share: share, crack: !!crack, x: b ? b.x : 0, y: b ? b.y : this.rim, marble: b || null });
        return this.damage >= 1 && this.fill() >= this.o.minFill && !this.doomed();
    };

    /* Repair a share of the durability (all of it with 1). */
    Sim.prototype.repair = function (share) {
        if (!(this.damage > 0)) { return; }
        this.damage = Math.max(0, this.damage - share);
        if (this.damage < 1e-4) { this.damage = 0; this.scarred = false; }
        this.emit('damage', { damage: this.damage, share: -share, repair: true });
    };

    /* The pattern the damage cracks along, from where the first hit landed. */
    Sim.prototype.scar = function (b) {
        if (this.scarred && this.cells) { return; }
        this.hit = b && b.y > this.rim ? [b.x, b.y + b.r] : [(this.rng() - 0.5) * this.wide, this.rim + (this.floor - this.rim) * (0.35 + this.rng() * 0.3)];
        this.cells = shatter([this.hit[0], this.hit[1] + 40], this.cup.box, clamp(Math.round(this.o.shards), 8, 120), this.rng);
        this.scarred = true;
    };

    Sim.prototype.crack = function (b) {
        this.state = 'crack';
        this.t = 0;
        this.big = b;
        this.hit = [b.x, b.y + b.r];
        this.cells = shatter([b.x, b.y + b.r + 40], this.cup.box, clamp(Math.round(this.o.shards), 8, 120), this.rng);
        this.emit('crack', b);
    };

    /* Full cup and goal line: only marbles that stay there count, not one falling past. */
    Sim.prototype.checkLevels = function () {
        /* Marbles adrift (low or no gravity, a flip) say nothing about how full the cup is. */
        if (this.gScale !== 1) { this.fullTicks = this.goalTicks = 0; return; }
        var level = this.fill();
        if (level < 0.85) { this.isFull = false; }
        if (level >= FULL && !this.isFull) {
            if (++this.fullTicks >= 30) { this.reachFull(); }
        } else { this.fullTicks = 0; }
        if (!this.o.goal) { return; }
        if (level < this.o.goalHeight - 0.08) { this.goalDone = false; }
        if (level >= this.goalAt() && !this.goalDone) {
            if (++this.goalTicks >= 60) { this.reachGoal(); }
        } else { this.goalTicks = 0; }
    };

    Sim.prototype.finishEmpty = function () {
        var left = false;
        for (var i = 0; i < this.marbles.length; i++) {
            if (this.marbles[i].y - this.marbles[i].r < this.floor + 12) { left = true; break; }
        }
        if ((!left && this.t > 20) || this.t > 240) {
            if (left) { this.marbles = []; }
            this.state = 'ok';
            this.isFull = false;
            this.goalDone = false;
            this.still = 0;
            this.emit('emptied', {});
        }
    };

    /* Up and outward from the cup's floor, so marbles bounce around before they fall out of sight. */
    Sim.prototype.explode = function () {
        var rng = this.rng, big = this.big, power = this.o.blast, floor = this.floor, i;
        var px = big.x;
        this.state = 'boom';
        this.t = 0;
        this.blastAt = [big.x, big.y + big.r * 0.5];
        for (i = 0; i < this.marbles.length; i++) {
            var b = this.marbles[i];
            if (b === big) { b.vy = -260 * power; continue; }
            var dx = (b.x - px) * 1.5 + (rng() - 0.5) * 60;
            var dy = b.y - (floor + 70);
            var d = Math.hypot(dx, dy) || 1;
            var f = (1250 * power * (0.65 + rng() * 0.7) / (1 + d / 900)) / Math.sqrt(Math.max(0.5, b.w));
            b.vx += dx / d * f;
            b.vy = Math.min(0, b.vy) * 0.3 + dy / d * f;
        }
        this.shards = this.cells.map(function (c) {
            var x = 0, y = 0;
            c.forEach(function (p) { x += p[0] / c.length; y += p[1] / c.length; });
            var sx = (x - px) * 1.3, sy = y - (floor + 90);
            var len = Math.hypot(sx, sy) || 1;
            var f = 900 * power * (0.5 + rng() * 0.7);
            return { cell: c, ox: x, oy: y, x: x, y: y, a: 0, vx: sx / len * f, vy: sy / len * f, va: (rng() - 0.5) * 11 };
        });
        this.emit('boom', big);
    };

    Sim.prototype.moveShards = function () {
        var g = GRAVITY * this.o.gravity / 60, A = this.arena;
        for (var i = 0; i < this.shards.length; i++) {
            var s = this.shards[i];
            s.vy += g;
            s.x += s.vx / 60;
            s.y += s.vy / 60;
            s.a += s.va / 60;
            this.bounceOffEdges(s, 14, this.o.wallBounce * 0.8);
        }
        this.shards = this.shards.filter(function (s) { return s.y < A.b + 60; });
        if (this.t <= 125) { return; }
        this.shards = [];
        this.state = 'newcup';
        this.t = 0;
        this.cupY = -2000;
        this.damage = 0;
        this.scarred = false;
        this.emit('newcup', {});
        this.emit('damage', { damage: 0, share: 0, fresh: true });
    };

    /* A fresh cup drops in from above; the marble that broke the last one lands in it. */
    Sim.prototype.bringCup = function () {
        var away = this.floor - this.arena.t + 60;
        this.cupY = -away * Math.pow(1 - Math.min(1, this.t / 22), 2);
        if (this.t < 30) { return; }
        this.cupY = 0;
        this.state = 'ok';
        this.still = 0;
        this.isFull = false;
        this.goalDone = false;
        var big = this.big;
        this.big = null;
        this.emit('broken', {});
        if (!big) { return; }
        var at = this.marbles.indexOf(big);
        if (this.o.after === 'marble' && !big.force) {
            if (at < 0) { this.add(Object.assign({}, big, { re: true, breaks: false, hit: false, touch: false, speed: 0 }), true); }
        } else if (at >= 0) {
            this.marbles.splice(at, 1);
        }
    };

    Sim.prototype.bounceOffEdges = function (b, r, e) {
        var A = this.arena, o = this.o, l = A.l, rt = A.r;
        if (o.sideWalls) {
            /* A marble that went over the rim, with little space between cup and edge, slips past the
               edge: wedged there (beside another one on the rim), it would hold up what spills after it. */
            if (b.hit && !b.incup && this.state === 'ok') {
                var need = this.wide + 4 * r + 2 * WALL;
                l = Math.min(l, -need);
                rt = Math.max(rt, need);
            }
            if (b.x - r < l) { b.x = l + r; if (b.vx < 0) { b.vx *= -e; } }
            if (b.x + r > rt) { b.x = rt - r; if (b.vx > 0) { b.vx *= -e; } }
        }
        if (b.y - r >= A.t) { b.inside = true; } else if (b.inside && o.topWall && !b.out) {  /* spilled ones fly on out */
            b.y = A.t + r;
            if (b.vy < 0) { b.vy *= -e; }
        }
    };

    /* Marbles that may touch during this tick, as index pairs (a sweep over x). */
    Sim.prototype.findPairs = function () {
        var B = this.marbles, P = this.pairs, I = [], i, j;
        P.length = 0;
        for (i = 0; i < B.length; i++) { I.push(i); }
        I.sort(function (m, n) { return (B[m].x - B[m].r) - (B[n].x - B[n].r); });
        for (i = 0; i < I.length; i++) {
            var a = B[I[i]], far = a.x + a.r + 24;
            for (j = i + 1; j < I.length; j++) {
                var b = B[I[j]];
                if (b.x - b.r > far) { break; }
                if (Math.abs(b.y - a.y) < a.r + b.r + 24 && !a.ghost && !b.ghost) { P.push(I[i], I[j]); }
            }
        }
    };

    Sim.prototype.step = function () {
        var B = this.marbles, n = B.length, o = this.o, i, q, it, s;
        if (!n) { return; }
        var open = this.state === 'boom' || this.state === 'emptying' || this.state === 'newcup';
        var fastest = 0;
        for (i = 0; i < n; i++) {
            var v2 = B[i].vx * B[i].vx + B[i].vy * B[i].vy;
            if (v2 > fastest) { fastest = v2; }
        }
        /* Slow piles need fewer steps; fast marbles need more to never skip through the glass. */
        var subs = fastest < 40000 ? 2 : (fastest < 490000 ? 3 : 4);
        var dt = 1 / 60 / subs, gdt = GRAVITY * o.gravity * this.gScale * dt;
        var slowGrip = 1 - 0.12 * o.friction, fastGrip = 1 - 0.008 * o.friction;
        this.findPairs();
        var P = this.pairs, segs = this.segs, wide = this.wide, neck = this.neck, rim = this.rim, floor = this.floor, lid = this.lidT > 0;
        for (s = 0; s < subs; s++) {
            var hits = null;
            for (i = 0; i < n; i++) {
                var m = B[i];
                m.nx = 0; m.ny = 0;
                m.ux = m.vx; m.uy = m.vy;
                if (gdt < 0 && lid && m.incup && !m.free) { m.vy -= gdt * HELD; }  /* held through a flip: they heave, not pin to the rim */
                else { m.vy += m.g === undefined ? gdt : gdt * (m.g < 0 && !m.incup ? 1 : m.g); }
                m.px = m.x; m.py = m.y;
                m.x += m.vx * dt;
                m.y += m.vy * dt;
            }
            for (it = 0; it < 4; it++) {
                for (q = 0; q < P.length; q += 2) {
                    var a = B[P[q]], b = B[P[q + 1]], dx = b.x - a.x, reach = a.r + b.r;
                    if (dx > reach || dx < -reach) { continue; }
                    var dy = b.y - a.y, d2 = dx * dx + dy * dy;
                    if (d2 >= reach * reach || d2 < 1e-6) { continue; }
                    var d = Math.sqrt(d2), wa = 1 / a.w, wb = 1 / b.w;
                    if (it === 0) {
                        var hx = dx / d, hy = dy / d, v = (b.ux - a.ux) * hx + (b.uy - a.uy) * hy;
                        if (!a.hit || !b.hit) { this.touch(a); this.touch(b); }
                        if (v < -160) { (hits = hits || []).push([a, b, hx, hy, v]); }
                    }
                    var k = (reach - d) / d / (wa + wb);
                    a.x -= dx * k * wa; a.y -= dy * k * wa;
                    b.x += dx * k * wb; b.y += dy * k * wb;
                }
                if (open) { continue; }
                for (i = 0; i < n; i++) {
                    var c = B[i], lim = c.r + WALL;
                    if (c.x > wide + lim || c.x < -wide - lim || c.y < rim - lim || c.y > floor + lim) { continue; }
                    for (q = 0; q < segs.length; q++) {
                        var g = segs[q];
                        if (c.y < g.y0 - lim || c.y > g.y1 + lim || c.x < g.x0 - lim || c.x > g.x1 + lim) { continue; }
                        var u = ((c.x - g.x) * g.ex + (c.y - g.y) * g.ey) / g.len2;
                        u = u < 0 ? 0 : (u > 1 ? 1 : u);
                        var wx = c.x - g.x - u * g.ex, wy = c.y - g.y - u * g.ey, wd = Math.sqrt(wx * wx + wy * wy);
                        if (wd >= lim || wd < 1e-6) { continue; }
                        wx /= wd; wy /= wd;
                        c.x += wx * (lim - wd);
                        c.y += wy * (lim - wd);
                        if (!c.nx && !c.ny) { c.nx = wx; c.ny = wy; if (!c.hit) { this.touch(c); } }
                    }
                    if (!c.incup) { c.incup = c.y - c.r > rim && Math.abs(c.x) < this.halves[Math.min(this.halves.length - 1, (c.y - rim) >> 2)]; }
                    else if (c.incup && c.y < rim && Math.abs(c.x) > neck) { c.incup = false; }
                    if ((lid || c.g < 0) && c.incup && !c.free && c.y - c.r < rim) {
                        c.y = rim + c.r;
                        if (!c.nx && !c.ny) { c.nx = 0; c.ny = 1; }
                    }
                }
            }
            for (i = 0; i < n; i++) { this.settle(B[i], dt, slowGrip, fastGrip); }
            if (hits) { this.rebound(hits); }
        }
        var A = this.arena, up = this.gScale < 0;
        this.marbles = B.filter(function (b) {
            return b.y - b.r < A.b + 40 && !(up && b.out && b.y + b.r < A.t - 40) && (o.sideWalls || (b.x + b.r > A.l - 40 && b.x - b.r < A.r + 40));
        });
    };

    Sim.prototype.touch = function (b) {
        if (b.touch) { return; }
        b.touch = true;
        b.speed = Math.hypot(b.ux, b.uy);
    };

    /* Speeds from where each marble ended up, plus bounce and grip on the glass. */
    Sim.prototype.settle = function (b, dt, slowGrip, fastGrip) {
        b.vx = (b.x - b.px) / dt * 0.998;
        b.vy = (b.y - b.py) / dt * 0.998;
        if (b.nx || b.ny) {
            var nx = b.nx, ny = b.ny;
            var e = this.bounceOf(b);
            var into = b.ux * nx + b.uy * ny, out = b.vx * nx + b.vy * ny;
            if (into < -400 && b.hit && b.w > 1.2) { this.thud(b, -into); }
            if (b.fx && b.hit && into < -250) { this.bounced.push(b); }
            if (into < -90) {
                var add = -e * into - out;
                if (add > 0) { b.vx += nx * add; b.vy += ny * add; }
            }
            var along = -b.vx * ny + b.vy * nx;
            var lost = along * (1 - (Math.abs(along) < 40 ? slowGrip : fastGrip));
            b.vx += ny * lost;
            b.vy -= nx * lost;
        }
        var sp = Math.sqrt(b.vx * b.vx + b.vy * b.vy);
        if (sp > MAX_SPEED) { b.vx *= MAX_SPEED / sp; b.vy *= MAX_SPEED / sp; }
        b.a += b.vx * dt / b.r;
        this.bounceOffEdges(b, b.r, this.o.wallBounce);
    };

    Sim.prototype.rebound = function (hits) {
        for (var i = 0; i < hits.length; i++) {
            var a = hits[i][0], b = hits[i][1], nx = hits[i][2], ny = hits[i][3], v = hits[i][4];
            var e = (this.bounceOf(a) + this.bounceOf(b)) / 2 * 0.6;
            var wa = 1 / a.w, wb = 1 / b.w;
            var rel = (b.vx - a.vx) * nx + (b.vy - a.vy) * ny;
            var j = (-e * v - rel) / (wa + wb);
            if (j <= 0) { continue; }
            if (v < -250) { if (a.fx && a.hit) { this.bounced.push(a); } if (b.fx && b.hit) { this.bounced.push(b); } }
            a.vx -= nx * j * wa; a.vy -= ny * j * wa;
            b.vx += nx * j * wb; b.vy += ny * j * wb;
        }
    };

    /* ----- Pictures -----
       Shared by every cup on the page. Until a picture has loaded (or when it can't), a marble
       shows the next one in its chain, which ends in a bundled one. */
    var pictures = {};
    var watchers = [];

    function picturesChanged() {
        watchers = watchers.filter(function (cup) { return !cup.dead; });
        watchers.forEach(function (cup) { cup.redraw(); });
    }

    function rootDocument() { return root.document; }

    function newCanvas(w, h) {
        var c = rootDocument().createElement('canvas');
        c.width = Math.max(1, Math.ceil(w));
        c.height = Math.max(1, Math.ceil(h));
        return c;
    }

    /* The circle around what is actually visible in a picture, so square badges and pictures with
       empty margins both fill their marble without sticking out. */
    function visibleCircle(src, w, h) {
        var guess = { cx: w / 2, cy: h / 2, rad: Math.hypot(w, h) / 2 * 0.86 };
        try {
            var n = 64, k = n / Math.max(w, h), c = newCanvas(n, n), g = c.getContext('2d');
            g.drawImage(src, 0, 0, w * k, h * k);
            var px = g.getImageData(0, 0, n, n).data, x0 = n, y0 = n, x1 = -1, y1 = -1, pts = [];
            for (var y = 0; y < n; y++) {
                for (var x = 0; x < n; x++) {
                    if (px[(y * n + x) * 4 + 3] < 40) { continue; }
                    pts.push([x + 0.5, y + 0.5]);
                    if (x < x0) { x0 = x; } if (x > x1) { x1 = x; }
                    if (y < y0) { y0 = y; } if (y > y1) { y1 = y; }
                }
            }
            if (!pts.length) { return guess; }
            var cx = (x0 + x1 + 1) / 2, cy = (y0 + y1 + 1) / 2, far = 0;
            pts.forEach(function (p) { far = Math.max(far, Math.hypot(p[0] - cx, p[1] - cy)); });
            return { cx: cx / k, cy: cy / k, rad: Math.max(1, far / k) };
        } catch (e) {
            return guess; // another site's picture: the browser doesn't let us look at it
        }
    }

    function loadPicture(url) {
        var pic = pictures[url];
        if (pic) { return pic; }
        pic = pictures[url] = { url: url, state: 'loading', src: null, w: 0, h: 0, fit: null };
        function ready(src, w, h) {
            if (!w || !h) { pic.state = 'bad'; picturesChanged(); return; }
            /* One still frame, shrunk once: big GIFs and videos cost nothing after this. */
            var k = Math.min(1, 512 / Math.max(w, h)), c = newCanvas(w * k, h * k);
            c.getContext('2d').drawImage(src, 0, 0, c.width, c.height);
            pic.src = c;
            pic.w = c.width;
            pic.h = c.height;
            pic.fit = visibleCircle(c, c.width, c.height);
            pic.state = 'ok';
            picturesChanged();
        }
        function failed() { pic.state = 'bad'; picturesChanged(); }
        if (/\.(mp4|webm|mov|m4v)(\?|#|$)/i.test(url)) {
            var video = rootDocument().createElement('video');
            video.muted = true;
            video.preload = 'auto';
            video.onloadeddata = function () {
                ready(video, video.videoWidth, video.videoHeight);
                video.removeAttribute('src');
                video.load();
            };
            video.onerror = function () { if (pic.state === 'loading') { failed(); } };
            video.src = url;
            return pic;
        }
        function load(readable) {
            var img = new root.Image();
            if (readable) { img.crossOrigin = 'anonymous'; }
            img.onload = function () { ready(img, img.naturalWidth || 128, img.naturalHeight || 128); };
            img.onerror = function () { if (readable) { load(false); } else { failed(); } };
            img.src = url;
        }
        load(/^https?:/i.test(url));
        return pic;
    }

    function icon(name) { return ART_BASE + name + '.svg'; }

    /* Where one entry of a marble's picture chain is loaded from. */
    function artUrl(art) {
        if (art.t === 'icon') { return icon(art.n); }
        if (art.t === 'cheer') {
            var step = CHEER_STEPS.filter(function (from) { return from <= Math.max(1, art.a); })[0];
            return CHEER_BASE + step + '.gif';
        }
        return String(art.u || '');
    }

    function animatedUrl(art) {
        if (art.t === 'url') { return art.m || ''; }
        if (art.t === 'cheer') { return artUrl(art); }
        return (art.t === 'media' || art.t === 'img') && /\.gif(\?|#|$)/i.test(art.u) ? art.u : '';
    }

    /* The best picture of a chain that is loaded now; asks for the better ones on the way. */
    function pictureFor(chain) {
        for (var i = 0; i < (chain || []).length; i++) {
            var url = artUrl(chain[i]), pic = url ? loadPicture(url) : null;
            if (pic && pic.state === 'ok') { return { pic: pic, art: chain[i] }; }
        }
        return null;
    }

    /* ----- Drawing the cup ----- */

    function rgba(text, fallback, alpha) {
        var t = String(text || '').trim(), m, c = null;
        if ((m = /^#([0-9a-f]{3,8})$/i.exec(t))) {
            var h = m[1];
            if (h.length < 6) { h = h.split('').map(function (x) { return x + x; }).join(''); }
            c = [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
        } else if ((m = /^rgba?\(([^)]+)\)$/i.exec(t))) {
            c = m[1].split(/[\s,\/]+/).slice(0, 3).map(Number);
        }
        if (!c || c.some(isNaN)) { c = fallback; }
        return 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',' + Math.round(clamp(alpha, 0, 1) * 1000) / 1000 + ')';
    }

    function roundRect(c, x, y, w, h, r) {
        c.beginPath();
        c.moveTo(x + r, y);
        c.arcTo(x + w, y, x + w, y + h, r);
        c.arcTo(x + w, y + h, x, y + h, r);
        c.arcTo(x, y + h, x, y, r);
        c.arcTo(x, y, x + w, y, r);
        c.closePath();
    }

    function smoothPath(c, pts) {
        c.beginPath();
        c.moveTo(pts[0][0], pts[0][1]);
        for (var i = 1; i < pts.length - 1; i++) { c.arcTo(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], 14); }
        c.lineTo(pts[pts.length - 1][0], pts[pts.length - 1][1]);
    }

    function cupInk(cup, cfg) {
        var gold = cup.name === 'goblet', glass = clamp(cfg.hc_glass, 0, 400) / 100;
        var line = cfg.hc_outline_color;
        return {
            gold: gold, width: clamp(cfg.hc_outline_width, 0, 40), glass: glass,
            fill: rgba(cfg.hc_tint, gold ? [255, 205, 90] : [190, 220, 255], (cfg.hc_tint ? 0.22 : (gold ? 0.16 : 0.13)) * glass),
            shine: function (a) { return rgba('', [255, 255, 255], a * glass); },
            soft: line ? rgba(line, [255, 255, 255], 0.6) : (gold ? '#e8ab25' : 'rgba(215,235,255,.55)'),
            sharp: line ? rgba(line, [255, 255, 255], 0.95) : (gold ? '#ffe9a8' : 'rgba(255,255,255,.9)'),
            metal: line || ''
        };
    }

    function drawCupBack(c, cup, ink) {
        var w = cup.half[0][0], rim = cup.half[0][1];
        smoothPath(c, cupOutline(cup.half));
        c.closePath();
        c.fillStyle = ink.fill;
        c.fill();
        c.beginPath();
        c.ellipse(0, rim, w + 3, 9, 0, Math.PI, 0);
        c.lineWidth = ink.width * 0.57;
        c.strokeStyle = ink.soft;
        if (ink.width) { c.stroke(); }
        if (cup.name === 'mug') {
            c.beginPath();
            c.moveTo(112, 95);
            c.bezierCurveTo(205, 80, 205, 285, 106, 268);
            c.lineWidth = 24;
            c.strokeStyle = rgba(ink.metal, [190, 220, 255], 0.28);
            c.stroke();
            c.lineWidth = Math.max(1, ink.width * 0.43);
            c.strokeStyle = ink.sharp;
            [-12, 12].forEach(function (o) {
                c.beginPath();
                c.moveTo(112, 95 + o);
                c.bezierCurveTo(205 - o, 80 + o, 205 - o, 285 - o, 106, 268 - o);
                c.stroke();
            });
        }
        if (!ink.gold) { return; }
        var g = c.createLinearGradient(-70, 0, 70, 0);
        g.addColorStop(0, ink.metal || '#9a6408');
        g.addColorStop(0.35, ink.metal ? rgba('', [255, 255, 255], 0.9) : '#ffe08a');
        g.addColorStop(0.6, ink.metal || '#e0a11b');
        g.addColorStop(1, ink.metal || '#8a5604');
        c.fillStyle = g;
        c.beginPath();
        c.moveTo(-34, 252);
        c.quadraticCurveTo(-8, 272, -10, 308);
        c.quadraticCurveTo(-18, 334, -72, 342);
        c.lineTo(-72, 356);
        c.lineTo(72, 356);
        c.lineTo(72, 342);
        c.quadraticCurveTo(18, 334, 10, 308);
        c.quadraticCurveTo(8, 272, 34, 252);
        c.closePath();
        c.fill();
        c.lineWidth = 9;
        c.strokeStyle = ink.metal || '#e0a11b';
        [-1, 1].forEach(function (s) {
            c.beginPath();
            c.moveTo(s * 124, 70);
            c.bezierCurveTo(s * 185, 60, s * 170, 170, s * 104, 178);
            c.stroke();
        });
    }

    function drawCupFront(c, cup, ink) {
        var pts = cupOutline(cup.half), w = cup.half[0][0], rim = cup.half[0][1], i;
        c.save();
        smoothPath(c, pts);
        c.closePath();
        c.clip();
        var g = c.createLinearGradient(-150, 0, 150, 0);
        g.addColorStop(0, ink.shine(0.34));
        g.addColorStop(0.22, ink.shine(0.05));
        g.addColorStop(0.8, ink.shine(0));
        g.addColorStop(1, ink.shine(0.26));
        c.fillStyle = g;
        c.fillRect(cup.box[0], 0, cup.box[2] - cup.box[0], 400);
        c.fillStyle = ink.shine(0.3);
        roundRect(c, -w * 0.8, rim + 60, 13, 130, 6);
        c.fill();
        roundRect(c, -w * 0.8, rim + 200, 13, 20, 6);
        c.fill();
        if (cup.name === 'mug') {
            c.strokeStyle = ink.shine(0.16);
            c.lineWidth = 3;
            for (i = -2; i < 3; i++) {
                c.beginPath();
                c.moveTo(i * 42, 80);
                c.lineTo(i * 40, 330);
                c.stroke();
            }
        }
        c.restore();
        if (!ink.width) { return; }
        smoothPath(c, pts);
        c.lineJoin = 'round';
        c.lineCap = 'round';
        c.lineWidth = ink.width;
        c.strokeStyle = ink.soft;
        c.stroke();
        c.lineWidth = ink.width * 0.29;
        c.strokeStyle = ink.sharp;
        c.stroke();
        c.beginPath();
        c.ellipse(0, rim, w + 3, 9, 0, 0, Math.PI);
        c.lineWidth = ink.width * 0.71;
        c.strokeStyle = ink.gold && !ink.metal ? '#ffd45e' : ink.sharp;
        c.stroke();
        if (cup.name === 'jar') {
            c.lineWidth = ink.width * 0.43;
            c.strokeStyle = ink.soft;
            [52, 62].forEach(function (y) {
                c.beginPath();
                c.ellipse(0, y, w + 4, 8, 0, 0, Math.PI);
                c.stroke();
            });
        }
    }

    /* An uploaded cup picture, as large as fits the block, standing on its bottom edge. */
    function drawCupPicture(c, cup, url) {
        var pic = loadPicture(url);
        if (pic.state !== 'ok') { return false; }
        var b = cup.box, w = b[2] - b[0], h = b[3] - b[1], k = Math.min(w / pic.w, h / pic.h);
        c.drawImage(pic.src, -pic.w * k / 2, b[3] - pic.h * k, pic.w * k, pic.h * k);
        return true;
    }

    /* ----- Drawing a marble ----- */

    var RING = { 2: '#dfe6f2', 3: '#ffc93c' };
    var PLAIN = 'rgba(200,215,255,.35)'; // until a picture has loaded

    /* One marble's finished look, drawn once per picture and size and reused every frame. */
    function marbleSprite(found, R, o) {
        var c = newCanvas(R * 2 + 4, R * 2 + 4), g = c.getContext('2d'), q = R;
        g.translate(R + 2, R + 2);
        if (o.glass) {
            g.beginPath();
            g.arc(0, 0, R, 0, 7);
            g.fillStyle = 'rgba(150,190,255,.20)';
            g.fill();
            q = R * 0.76;
        }
        var ring = o.ring && RING[o.ring];
        var rw = ring ? Math.max(2, R * 0.13) : 0;
        if (ring && !o.glass) { q -= rw; }
        if (!found) {
            g.beginPath();
            g.arc(0, 0, q, 0, 7);
            g.fillStyle = PLAIN;
            g.fill();
        } else {
            var pic = found.pic, t = found.art.t, k;
            if (t === 'avatar' || ((t === 'media' || t === 'img') && o.round)) {
                g.save();
                g.beginPath();
                g.arc(0, 0, q, 0, 7);
                g.clip();
                k = 2 * q / Math.min(pic.w, pic.h);
                g.drawImage(pic.src, -pic.w * k / 2, -pic.h * k / 2, pic.w * k, pic.h * k);
                g.restore();
                if (!ring) {
                    g.beginPath();
                    g.arc(0, 0, q - Math.max(1, R * 0.03), 0, 7);
                    g.lineWidth = Math.max(1, R * 0.06);
                    g.strokeStyle = 'rgba(255,255,255,.75)';
                    g.stroke();
                }
            } else {
                k = q / pic.fit.rad;
                g.drawImage(pic.src, -pic.fit.cx * k, -pic.fit.cy * k, pic.w * k, pic.h * k);
            }
        }
        if (ring) {
            g.beginPath();
            g.arc(0, 0, R - rw / 2, 0, 7);
            g.lineWidth = rw;
            g.strokeStyle = ring;
            g.stroke();
        }
        return c;
    }

    /* The clear marble's highlights don't turn with it, so they are a sprite of their own. */
    function glassSprite(R) {
        var c = newCanvas(R * 2 + 4, R * 2 + 4), g = c.getContext('2d');
        g.translate(R + 2, R + 2);
        var f = g.createRadialGradient(-R * 0.3, -R * 0.4, R * 0.1, 0, 0, R);
        f.addColorStop(0, 'rgba(255,255,255,.28)');
        f.addColorStop(0.6, 'rgba(255,255,255,0)');
        f.addColorStop(1, 'rgba(20,30,80,.35)');
        g.beginPath();
        g.arc(0, 0, R, 0, 7);
        g.fillStyle = f;
        g.fill();
        g.beginPath();
        g.arc(0, 0, R - 0.75, 0, 7);
        g.lineWidth = 1.5;
        g.strokeStyle = 'rgba(255,255,255,.6)';
        g.stroke();
        g.beginPath();
        g.ellipse(-R * 0.4, -R * 0.6, R * 0.3, R * 0.13, -0.6, 0, 7);
        g.fillStyle = 'rgba(255,255,255,.8)';
        g.fill();
        return c;
    }

    function tagSprite(text, R) {
        var size = Math.max(9, Math.round(R * 0.5)), font = '800 ' + size + 'px Arial, Helvetica, sans-serif';
        var m = newCanvas(1, 1).getContext('2d');
        m.font = font;
        var w = Math.ceil(m.measureText(text).width + size * 0.8), h = Math.ceil(size * 1.3);
        var c = newCanvas(w + 2, h + 2), g = c.getContext('2d');
        roundRect(g, 1, 1, w, h, h / 2 - 0.5);
        g.fillStyle = '#101117';
        g.fill();
        g.lineWidth = 1.2;
        g.strokeStyle = '#ffffff';
        g.stroke();
        g.font = font;
        g.textAlign = 'center';
        g.textBaseline = 'middle';
        g.fillStyle = '#ffffff';
        g.fillText(text, w / 2 + 1, h / 2 + 1.5);
        return c;
    }

    /* ----- Sound ----- */

    var audio = null, audioRest = 0;

    /* Opening the sound device can take over 100 ms, so a cup with built-in sounds opens it soon
     * after loading and not in the middle of a break. It is paused whenever nothing is playing. */
    function audioContext() {
        var AC = root.AudioContext || root.webkitAudioContext;
        if (!audio && AC) { audio = new AC(); }
        if (!audio) { return null; }
        if (audio.state === 'suspended' && audio.resume) { quietly(audio.resume()); }
        clearTimeout(audioRest);
        audioRest = setTimeout(function () { if (audio.suspend) { quietly(audio.suspend()); } }, 3000);
        return audio;
    }

    function quietly(promise) {
        if (promise && promise.catch) { promise.catch(function () { /* the browser blocks sound until a click */ }); }
    }

    /* failed(): the file can't be played (the editor's Play button). Returns the sound. */
    function playFile(url, volume, failed) {
        if (!root.Audio) { return null; }
        var a = new root.Audio(url);
        a.volume = clamp(volume / 100, 0, 1);
        var played = a.play();
        if (failed && played && played.catch) { played.catch(failed); }
        quietly(played);
        return a;
    }

    function ping(ctx, at, freq, length, gain) {
        var osc = ctx.createOscillator(), g = ctx.createGain();
        osc.type = 'triangle';
        osc.frequency.value = freq;
        g.gain.setValueAtTime(gain, at);
        g.gain.exponentialRampToValueAtTime(0.0001, at + length);
        osc.connect(g);
        g.connect(ctx.destination);
        osc.start(at);
        osc.stop(at + length);
    }

    /* Built-in sounds, made on the spot: a clink, and glass breaking. */
    /* heavy: -1 (lightest, a high tink) to 1 (heaviest, a low clunk). */
    function clink(volume, heavy) {
        var ctx = audioContext(), h = typeof heavy === 'number' ? heavy : (heavy ? 1 : 0);
        if (!ctx) { return; }
        ping(ctx, ctx.currentTime, 1900 - h * (h > 0 ? 1000 : 700) + Math.random() * 600, 0.12 + Math.max(0, h) * 0.1, 0.35 * volume / 100);
    }

    function crash(volume) {
        var ctx = audioContext();
        if (!ctx) { return; }
        var t = ctx.currentTime, len = Math.floor(ctx.sampleRate * 0.7), v = volume / 100;
        var buffer = ctx.createBuffer(1, len, ctx.sampleRate), d = buffer.getChannelData(0);
        for (var i = 0; i < len; i++) { d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 3.5); }
        var src = ctx.createBufferSource(), high = ctx.createBiquadFilter(), g = ctx.createGain();
        src.buffer = buffer;
        high.type = 'highpass';
        high.frequency.value = 2200;
        g.gain.value = 0.9 * v;
        src.connect(high);
        high.connect(g);
        g.connect(ctx.destination);
        src.start(t);
        for (i = 0; i < 12; i++) { ping(ctx, t + Math.random() * 0.5, 2200 + Math.random() * 4200, 0.1 + Math.random() * 0.2, 0.16 * v); }
    }

    /* ----- The block ----- */

    /* The stock template's cup block. Marble sizes are set for a cup drawn this big. */
    /* A giant hammer: head centered on (x, y), handle straight up from it, turned by rot. Cup units. */
    /* A sledgehammer, head at (x, y): the handle runs along +x to the hand, the head across it along y,
       its striking face at the +y end (the end that leads the swing). */
    function drawHammer(c, tool) {
        var hw = HAMMER.hw, hh = HAMMER.hh, L = tool.len;
        c.translate(tool.x, tool.y);
        c.rotate(tool.ang);
        if (tool.flip) { c.scale(1, -1); }
        function box(x0, y0, x1, y1, fill, line) {
            c.beginPath();
            c.rect(x0, y0, x1 - x0, y1 - y0);
            c.fillStyle = fill;
            c.fill();
            if (line) { c.lineWidth = line[1]; c.strokeStyle = line[0]; c.stroke(); }
        }
        box(hh - 4, -11, L + 20, 11, '#926034', ['#5a381c', 2]);   // handle
        box(L - 70, -14, L + 24, 14, '#cd3434');                    // grip
        box(-hh, -hw, hh, hw, '#484e5e', ['#1c1e26', 4]);           // head
        box(-hh, -hw, hh, -hw + 18, '#9ea6b8');                     // back end band
        box(-hh, hw - 30, hh, hw - 14, '#9ea6b8');                  // face band
        box(-hh + 8, -hw + 26, -hh + 18, hw - 36, '#7a8294');       // shine
        box(-hh - 4, hw - 14, hh + 4, hw, '#2c303a');               // striking face
    }

    /* A jagged bolt from the top of the template to the hit, new every few frames. */
    function drawBolt(c, tool, seed) {
        var rng = makeRng(seed * 7919 + 13), to = tool.to, top = tool.top - 20, x = to[0] + (rng() - 0.5) * 180, steps = 11, pts = [[x, top]], i;
        for (i = 1; i <= steps; i++) {
            var t = i / steps;
            pts.push([x + (to[0] - x) * t + (i < steps ? (rng() - 0.5) * 52 : 0), top + (to[1] - top) * t]);
        }
        var branches = [];
        for (i = 0; i < 3; i++) {
            var at = pts[2 + Math.floor(rng() * (steps - 4))], bx = at[0], by = at[1], br = [[bx, by]];
            for (var j = 0; j < 4; j++) {
                bx += (rng() - 0.5) * 68 + (rng() > 0.5 ? 18 : -18);
                by += 14 + rng() * 16;
                br.push([bx, by]);
            }
            branches.push(br);
        }
        function path(P) { c.beginPath(); P.forEach(function (p, n) { if (n) { c.lineTo(p[0], p[1]); } else { c.moveTo(p[0], p[1]); } }); }
        c.lineJoin = 'round';
        c.shadowColor = 'rgba(120,190,255,1)';
        c.shadowBlur = 24;
        c.strokeStyle = 'rgba(160,210,255,.85)';
        c.lineWidth = 12;
        path(pts);
        c.stroke();
        c.lineWidth = 5;
        branches.forEach(function (b) { path(b); c.stroke(); });
        c.shadowBlur = 6;
        c.strokeStyle = '#f0f8ff';
        c.lineWidth = 4;
        path(pts);
        c.stroke();
        c.lineWidth = 2;
        branches.forEach(function (b) { path(b); c.stroke(); });
    }

    var STOCK_W = 480, STOCK_H = 630;

    /* How many pixels one cup unit is when the block has its stock size. */
    function stockScale(cup, textH) {
        var box = cup.box, h = Math.max(20, STOCK_H - textH);
        /* An uploaded cup takes the block's shape, so only its height compares. */
        if (cup.name === 'custom') { return h / (box[3] - box[1]); }
        return Math.min(STOCK_W / (box[2] - box[0]), h / (box[3] - box[1]));
    }

    var CSS = [
        '.spore-hype_cup { overflow: visible !important; }',
        '.spore-hc-layer { position: absolute; pointer-events: none; }',
        '.spore-hc-moving { position: absolute; left: 0; top: 0; width: 100%; height: 100%; pointer-events: none; }',
        '.spore-hc-moving img { position: absolute; left: 0; top: 0; object-fit: contain; will-change: transform; }',
        /* Name popups. The outer box holds the place in the stack, the inner one moves. --mx and --my
         * are the direction they move in, so one set of animations serves up, down, left and right. */
        '.spore-hc-popups { position: absolute; width: 0; height: 0; pointer-events: none; --mx: 0; --my: -1; }',
        '.spore-hc-popup { position: absolute; left: 0; transform: translateX(-50%); white-space: nowrap; line-height: 1.2; text-align: center;',
        '  transition: bottom .25s ease-out, top .25s ease-out; }',
        '.spore-hc-at-above .spore-hc-popup { bottom: 0; }',
        '.spore-hc-at-below .spore-hc-popup { top: 0; }',
        '.spore-hc-at-middle .spore-hc-popup { bottom: 0; transform: translate(-50%, 50%); }',
        '.spore-hc-popup__in { display: inline-block; text-shadow: 0 2px 4px rgba(0,0,0,.85), 0 0 2px rgba(0,0,0,.9);',
        '  animation: var(--hc-anim, spore-hc-pop) var(--hc-popup, 2.5s) ease-out both; }',
        '.spore-hc-popup__in.spore-hc-boxed { padding: .12em .55em .18em; border-radius: .6em; }',
        '.spore-hc-still .spore-hc-popup__in { animation: none; }',
        '@keyframes spore-hc-pop { 0% { opacity: 0; transform: translate(calc(var(--mx) * -.6em), calc(var(--my) * -.6em)) scale(.8); }',
        '  12% { opacity: 1; transform: translate(0, 0) scale(1.06); } 20% { transform: translate(0, 0) scale(1); } 75% { opacity: 1; }',
        '  100% { opacity: 0; transform: translate(calc(var(--mx) * 1em), calc(var(--my) * 1em)) scale(1); } }',
        '@keyframes spore-hc-slide { 0% { opacity: 0; transform: translate(calc(var(--mx) * -4em), calc(var(--my) * -4em)); }',
        '  14% { opacity: 1; transform: translate(0, 0); } 82% { opacity: 1; transform: translate(0, 0); }',
        '  100% { opacity: 0; transform: translate(calc(var(--mx) * 4em), calc(var(--my) * 4em)); } }',
        '@keyframes spore-hc-fade { 0% { opacity: 0; transform: translate(calc(var(--mx) * -.3em), calc(var(--my) * -.3em)); }',
        '  15% { opacity: 1; transform: translate(0, 0); } 80% { opacity: 1; }',
        '  100% { opacity: 0; transform: translate(calc(var(--mx) * .3em), calc(var(--my) * .3em)); } }',
        '@keyframes spore-hc-zoom { 0% { opacity: 0; transform: scale(.2); } 14% { opacity: 1; transform: scale(1.12); } 22% { transform: scale(1); }',
        '  80% { opacity: 1; transform: translate(0, 0) scale(1); }',
        '  100% { opacity: 0; transform: translate(calc(var(--mx) * .6em), calc(var(--my) * .6em)) scale(1.3); } }',
        '@keyframes spore-hc-bounce { 0% { opacity: 0; transform: translate(calc(var(--mx) * -3em), calc(var(--my) * -3em)); }',
        '  10% { opacity: 1; transform: translate(0, 0); } 15% { transform: translate(calc(var(--mx) * -.7em), calc(var(--my) * -.7em)); }',
        '  20% { transform: translate(0, 0); } 24% { transform: translate(calc(var(--mx) * -.25em), calc(var(--my) * -.25em)); }',
        '  28% { transform: translate(0, 0); } 80% { opacity: 1; } 100% { opacity: 0; } }',
        '.spore-hc-stamp { position: absolute; transform: translate(-50%, -50%) rotate(-8deg); padding: .28em .55em .3em; border: .11em solid #fff;',
        '  border-radius: .25em; background: #b91c1c; color: #fff; font-family: Impact, "Arial Black", Arial, sans-serif; letter-spacing: .02em;',
        '  white-space: nowrap; line-height: 1; text-shadow: 0 .06em 0 rgba(60,0,0,.9); box-shadow: 0 .12em .5em rgba(0,0,0,.55);',
        '  pointer-events: none; animation: spore-hc-stamp 2.6s ease-out both; }',
        '@keyframes spore-hc-stamp { 0% { opacity: 0; transform: translate(-50%, -50%) rotate(-8deg) scale(2.4); }',
        '  13% { opacity: 1; transform: translate(-50%, -50%) rotate(-8deg) scale(.94); } 19% { transform: translate(-50%, -50%) rotate(-8deg) scale(1.05); }',
        '  25% { transform: translate(-50%, -50%) rotate(-8deg) scale(1); } 82% { opacity: 1; }',
        '  100% { opacity: 0; transform: translate(-50%, -50%) rotate(-8deg) scale(1); } }',
        '.spore-hc-counts { position: absolute; left: 0; right: 0; bottom: 0; text-align: center; white-space: nowrap; line-height: 1.3;',
        '  text-shadow: 0 2px 4px rgba(0,0,0,.85), 0 0 2px rgba(0,0,0,.9); pointer-events: none; }'
    ].join('\n');

    function ensureStyles(doc) {
        doc = doc || rootDocument();
        if (!doc || doc.getElementById('spore-hype-cup-css')) { return; }
        var tag = doc.createElement('style');
        tag.id = 'spore-hype-cup-css';
        tag.textContent = CSS;
        (doc.head || doc.documentElement).appendChild(tag);
    }

    /*
     * env: layout() -> {x, y, w, h, W, H} (the block inside the template, in template pixels);
     *      emit(event, data); save(doc); load(callback); preview (test page:
     *      nothing is saved, repeated alert ids are fine); still (editor canvas: one picture).
     */
    function Cup(el, cfg, env) {
        var self = this;
        this.el = el;
        this.cfg = cfg;
        this.env = env || {};
        this.stats = { total: 0, filled: 0, broken: 0, missed: 0 };
        this.sprites = {};
        this.spriteCount = 0;
        this.seen = {};
        this.seenIds = [];
        this.recent = {};
        this.recentIds = [];
        this.rewardAt = {};
        this.slowUntil = 0;
        this.sparks = [];
        this.numbers = [];    // damage numbers floating off the cup
        this.healAt = 0;
        this.movers = [];
        this.flash = 0;
        this.raf = 0;
        this.last = 0;
        this.owed = 0;
        this.ready = !this.env.load;
        this.build();
        /* The editor draws its canvas anew all the time: forget the cups that are gone from it. */
        this.made = Date.now();
        watchers = watchers.filter(function (c) {
            return !c.dead && !(c.env.still && c.el.isConnected === false && Date.now() - c.made > 2000);
        });
        watchers.push(this);
        if (this.env.still) { return; }
        this.onVisible = function () { self.visibilityChanged(); };
        el.ownerDocument.addEventListener('visibilitychange', this.onVisible);
        if (cfg.hc_marble_minutes > 0) {
            this.ageTimer = setInterval(function () { self.dropOld(); }, 5000);
        }
        if (cfg.hc_break && cfg.hc_heal > 0) {
            this.healTimer = setInterval(function () { if (self.heal()) { self.redraw(); self.saveSoon(); } }, 2000);
        }
        if (this.env.load) {
            this.env.load(function (doc) { self.restore(doc); self.ready = true; self.wake(); });
        }
        if ((cfg.hc_break_sound && !cfg.hc_break_file) || (cfg.hc_drop_sound && !cfg.hc_drop_file)) {
            this.soundTimer = setTimeout(audioContext, 600);
        }
        this.redraw();
    }

    Cup.prototype.hidden = function () {
        var d = this.el.ownerDocument;
        return !!(d && d.visibilityState === 'hidden');
    };

    Cup.prototype.build = function () {
        var cfg = this.cfg, el = this.el, doc = el.ownerDocument, self = this;
        ensureStyles(doc);
        var L = this.env.layout ? this.env.layout() : { x: 0, y: 0, w: 480, h: 600, W: 480, H: 600 };
        this.L = L;
        el.textContent = '';
        this.counts = null;
        var textH = 0;
        if (cfg.hc_show_count || cfg.hc_show_filled || cfg.hc_show_broken) {
            this.counts = doc.createElement('div');
            this.counts.className = 'spore-hc-counts';
            var fs = 0;
            try { fs = parseFloat(doc.defaultView.getComputedStyle(el).fontSize); } catch (e) { fs = 0; }
            textH = Math.min(L.h * 0.4, (fs || 28) * 1.45);
        }
        var cupH = Math.max(20, L.h - textH);
        this.cup = cupFor(cfg, L.w / cupH);
        var box = this.cup.box;
        var s = this.s = Math.min(L.w / (box[2] - box[0]), cupH / (box[3] - box[1]));
        this.unit = stockScale(this.cup, textH ? Math.min(STOCK_H * 0.4, textH) : 0);
        this.X = L.x + L.w / 2 - s * (box[0] + box[2]) / 2;
        this.Y = L.y + cupH - s * box[3];
        /* The still preview only draws around the block; a live cup draws on the whole template. */
        this.view = this.env.still ? { x: L.x - 110, y: L.y - 40, w: L.w + 220, h: L.h + 60 } : { x: 0, y: 0, w: L.W, h: L.H };
        this.dpr = clamp((doc.defaultView && doc.defaultView.devicePixelRatio) || 1, 1, 2);
        this.canvas = this.layer();
        this.c = this.canvas.getContext('2d');
        this.f = this.c;
        if (cfg.hc_animate && !this.env.still) {
            this.moving = doc.createElement('div');
            this.moving.className = 'spore-hc-layer';
            this.place(this.moving);
            this.moving.style.overflow = 'hidden';
            el.appendChild(this.moving);
            this.front = this.layer();
            this.f = this.front.getContext('2d');
        }
        this.popups = this.popupHost(doc, L);
        el.appendChild(this.popups);
        if (this.counts) { el.appendChild(this.counts); }
        this.sim = new Sim({
            cup: this.cup,
            arena: { l: -this.X / s, r: (L.W - this.X) / s, t: -this.Y / s, b: (L.H - this.Y) / s },
            gravity: clamp(cfg.hc_gravity, 10, 400) / 100, bounce: clamp(cfg.hc_bounce, 0, 0.85),
            bounceLight: clamp(cfg.hc_bounce_light, 0, 3), bounceHeavy: clamp(cfg.hc_bounce_heavy, 0, 3),
            weightLight: clamp(cfg.hc_weight_light, 0.05, 0.99), weightHeavy: clamp(cfg.hc_weight_heavy, 1.1, 500),
            impact: clamp(cfg.hc_impact, 0, 300) / 100, impactShake: cfg.hc_impact_shake,
            friction: clamp(cfg.hc_friction, 0, 100) / 100,
            wallBounce: clamp(cfg.hc_wall_bounce, 0, 0.95), sideWalls: cfg.hc_side_walls, topWall: cfg.hc_top_wall,
            dropFrom: cfg.hc_drop_from, gapTicks: Math.round(clamp(cfg.hc_drop_gap, 0, 10000) / TICK_MS),
            full: cfg.hc_full, maxMarbles: Math.round(clamp(cfg.hc_max_marbles, 1, 400)),
            spill: clamp(cfg.hc_spill, 0, 100) / 100,
            breakOn: cfg.hc_break, breakBy: cfg.hc_break_by, breakStrength: Math.max(0.1, cfg.hc_break_strength),
            breakWeight: Math.max(0.05, cfg.hc_break_weight), crackStrength: Math.max(0, cfg.hc_crack_strength),
            crackWeight: Math.max(0, cfg.hc_crack_weight), cracksToBreak: clamp(cfg.hc_cracks_to_break, 0, 500),
            hp: clamp(cfg.hc_hp, 1, 1e7), hpDamage: cfg.hc_hp_damage,
            minFill: clamp(cfg.hc_break_min_fill, 0, 100) / 100, blast: clamp(cfg.hc_blast, 10, 300) / 100,
            shards: cfg.hc_shards, after: cfg.hc_after, goal: cfg.hc_goal,
            goalHeight: clamp(cfg.hc_goal_height, 5, 100) / 100, goalThen: cfg.hc_goal_then, smashSlowmo: cfg.hc_smash_slowmo,
            rng: this.env.rng, on: function (type, data) { self.simEvent(type, data); }
        });
        var Mods = root.SporeHypeCupMods;
        this.mods = Mods && Mods.parse(cfg.hc_mods).length ? Mods.attach(this, INNER) : null;
        this.paintCup();
        this.updateCounts();
    };

    var POPUP_LINE = 1.25;   // a name's height, in its own size
    var POPUP_PLACES = { above: 1, middle: 1, below: 1 };
    var POPUP_ANIMS = { pop: 1, slide: 1, fade: 1, zoom: 1, bounce: 1, none: 1 };
    var POPUP_DIRS = { up: [0, -1], down: [0, 1], left: [-1, 0], right: [1, 0] };

    /* Where name popups go: above, inside or below the cup, nudged by the offsets. Their size and
     * the offsets are for the stock cup, so they grow and shrink with it like the marbles. With no
     * room there inside the template (a cup at its top), they stand at the template's edge instead
     * and earlier names move the other way, over the cup. */
    Cup.prototype.popupHost = function (doc, L) {
        var cfg = this.cfg, s = this.s, half = this.cup.half, k = s / this.unit;
        var place = POPUP_PLACES[cfg.hc_popup_place] ? cfg.hc_popup_place : 'above';
        var anim = POPUP_ANIMS[cfg.hc_popup_anim] ? cfg.hc_popup_anim : 'pop';
        var dir = POPUP_DIRS[cfg.hc_popup_dir] || POPUP_DIRS.up;
        var size = clamp(num(cfg.hc_popup_size, 42), 4, 400) * k;
        var rim = half[0][1], floor = half[half.length - 1][1];
        var y = place === 'middle' ? this.Y + s * (rim + floor) / 2 - L.y
            : place === 'below' ? L.h + size * 0.2 /* under the block, so under any counters too */
            : this.Y + s * (rim - 26) - L.y;
        y += num(cfg.hc_popup_y, 0) * k;
        var A = this.around(), line = size * POPUP_LINE * (place === 'middle' ? 0.5 : 1);
        if (A && place !== 'below' && A.y + y - line < 0) {
            y = (place === 'middle' ? line : 0) - A.y;
            if (place === 'above') { place = 'below'; }
        } else if (A && place !== 'above' && A.y + y + line > A.H) {
            y = A.H - A.y - (place === 'middle' ? line : 0);
            if (place === 'below') { place = 'above'; }
        }
        var host = doc.createElement('div');
        host.className = 'spore-hc-popups spore-hc-at-' + place + (this.env.still ? ' spore-hc-still' : '');
        host.style.left = (this.X - L.x + num(cfg.hc_popup_x, 0) * k) + 'px';
        host.style.top = y + 'px';
        host.style.fontSize = Math.round(size * 100) / 100 + 'px';
        if (cfg.hc_popup_color) { host.style.color = cfg.hc_popup_color; }
        host.style.setProperty('--hc-popup', clamp(cfg.hc_popup_seconds, 0.5, 30) + 's');
        host.style.setProperty('--hc-anim', anim === 'none' ? 'none' : 'spore-hc-' + anim);
        host.style.setProperty('--mx', String(dir[0]));
        host.style.setProperty('--my', String(dir[1]));
        this.popupPlace = place;
        return host;
    };

    /* The block's place in the template, {x, y, W, H}; the editor's picture may not know it (null). */
    Cup.prototype.around = function () { return this.env.still ? this.env.at || null : this.L; };

    Cup.prototype.place = function (node) {
        var v = this.view;
        node.style.left = (v.x - this.L.x) + 'px';
        node.style.top = (v.y - this.L.y) + 'px';
        node.style.width = v.w + 'px';
        node.style.height = v.h + 'px';
    };

    Cup.prototype.layer = function () {
        var c = this.el.ownerDocument.createElement('canvas');
        c.className = 'spore-hc-layer';
        c.width = Math.max(1, Math.round(this.view.w * this.dpr));
        c.height = Math.max(1, Math.round(this.view.h * this.dpr));
        this.place(c);
        this.el.appendChild(c);
        return c;
    };

    /* The glass, drawn once: its back (behind the marbles) and its front. */
    Cup.prototype.paintCup = function () {
        var cfg = this.cfg, cup = this.cup, k = this.s * this.dpr, b = cup.box, pad = 14, self = this;
        this.cupAt = [b[0] - pad, b[1] - pad, b[2] - b[0] + pad * 2, b[3] - b[1] + pad * 2];
        function sheet(draw) {
            var c = newCanvas(self.cupAt[2] * k, self.cupAt[3] * k), g = c.getContext('2d');
            g.scale(k, k);
            g.translate(-self.cupAt[0], -self.cupAt[1]);
            draw(g);
            return c;
        }
        var ink = cupInk(cup, cfg), own = cup.name === 'custom', shown = false;
        this.cupBack = sheet(function (g) {
            if (own) { shown = !!cfg.hc_custom_back && drawCupPicture(g, cup, cfg.hc_custom_back); } else { drawCupBack(g, cup, ink); }
        });
        this.cupFront = sheet(function (g) {
            if (own && cfg.hc_custom_front) { shown = drawCupPicture(g, cup, cfg.hc_custom_front) || shown; }
            if (!own) { drawCupFront(g, cup, ink); return; }
            if (!shown) { drawCupBack(g, cup, ink); drawCupFront(g, cup, ink); }
            if (self.env.still) {
                /* In the editor only: where the inside walls are, to line them up with the picture. */
                smoothPath(g, cupOutline(cup.half));
                g.setLineDash([8, 6]);
                g.lineWidth = 2;
                g.strokeStyle = '#f472b6';
                g.stroke();
            }
        });
        this.cutShards = null;
    };

    /* Each shard is its piece of the cup, cut out once when the cup breaks. */
    Cup.prototype.cut = function () {
        var k = this.s * this.dpr, at = this.cupAt, cup = this.cup, self = this;
        var pieces = this.sim.shards.map(function (s) {
            var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
            s.cell.forEach(function (p) {
                x0 = Math.min(x0, p[0]); y0 = Math.min(y0, p[1]); x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]);
            });
            var c = newCanvas((x1 - x0) * k + 2, (y1 - y0) * k + 2), g = c.getContext('2d');
            g.scale(k, k);
            g.translate(-x0, -y0);
            g.beginPath();
            s.cell.forEach(function (p, i) { if (i) { g.lineTo(p[0], p[1]); } else { g.moveTo(p[0], p[1]); } });
            g.closePath();
            g.save();
            g.clip();
            g.drawImage(self.cupBack, at[0], at[1], at[2], at[3]);
            g.drawImage(self.cupFront, at[0], at[1], at[2], at[3]);
            g.restore();
            /* Bright broken edges, only where there is glass. */
            smoothPath(g, cupOutline(cup.half));
            g.closePath();
            g.clip();
            g.beginPath();
            s.cell.forEach(function (p, i) { if (i) { g.lineTo(p[0], p[1]); } else { g.moveTo(p[0], p[1]); } });
            g.closePath();
            g.fillStyle = 'rgba(200,225,255,.20)';
            g.fill();
            g.lineWidth = 3;
            g.strokeStyle = 'rgba(255,255,255,.9)';
            g.stroke();
            s.img = c;
            s.ax = x0 - s.ox;
            s.ay = y0 - s.oy;
            return s;
        });
        return pieces;
    };

    /* Marble sizes are pixels on a cup at its stock size, so marbles grow and shrink with the cup. */
    Cup.prototype.radius = function (px) { return px / 2 / this.unit; };

    /* ----- Drops ----- */

    Cup.prototype.remember = function (id) {
        if (!id || this.env.preview) { return false; }
        if (this.seen[id]) { return true; }
        this.seen[id] = true;
        this.seenIds.push(id);
        if (this.seenIds.length > 300) { delete this.seen[this.seenIds.shift()]; }
        return false;
    };

    Cup.prototype.keep = function (ev, count) {
        if (!ev.id) { return; }
        this.recent[ev.id] = { ev: ev, count: count };
        this.recentIds.push(ev.id);
        if (this.recentIds.length > 60) { delete this.recent[this.recentIds.shift()]; }
    };

    /* One alert. Returns how many marbles it dropped. A channel point reward in Channel point
       actions does its action first, and drops its marble too only when that row says so. */
    Cup.prototype.drop = function (payload) {
        var ev = readEvent(payload), self = this, cfg = this.cfg;
        if (!ev) { return 0; }
        if (this.mods) { this.mods.note(ev); }
        var rows = matchRewards(ev, cfg);
        if ((!rows.length && !eventAllowed(ev, cfg)) || this.remember(ev.id)) { return 0; }
        if (rows.length) {
            this.keep(ev, 0);
            this.useReward(rows, ev);
            if (!rows.some(function (r) { return r.drop; }) || !eventAllowed(ev, cfg)) { return 0; }
        }
        return this.queueAll(ev, marblesFor(ev, cfg));
    };

    /* The alert's marbles, with what the modifiers do to them (only: one modifier, conditions or not). */
    Cup.prototype.queueAll = function (ev, list, only) {
        var self = this;
        if (this.mods) { list = this.mods.onDrop(ev, list, only); }
        if (!list.length) { return 0; }
        this.keep(ev, list.length);
        pictureFor(list[0].art);
        list.forEach(function (m, i) {
            self.queueMarble(m, i === 0 && self.cfg.hc_popup ? popupText(ev, self.cfg, true) : '');
        });
        this.wake();
        return list.length;
    };

    /* One marble with the modifiers at index (a number or a list), whatever their conditions say. */
    Cup.prototype.dropWithMod = function (ev, index) {
        var list0 = this.mods ? [].concat(index).filter(function (i) { return this.mods.list[i]; }, this) : [];
        if (!list0.length || !ev) { return 0; }
        index = list0.length === 1 ? list0[0] : list0;
        var on = {};
        on['hc_' + ev.kind + '_on'] = true;
        on['hc_from_' + ev.platform] = true;
        var list = marblesFor(ev, Object.assign({}, this.cfg, on)).slice(0, 1);
        if (!list.length) {
            list = [{ size: Math.max(this.cfg.hc_min_size, 70), weight: 2, art: serviceArt(ev), tier: ev.tier || 1, tag: '', id: ev.id, kind: ev.kind }];
        }
        list[0].breaks = false;
        return this.queueAll(ev, list, index);
    };

    Cup.prototype.testMod = function (index) {
        var M = root.SporeHypeCupMods, mod = this.mods && this.mods.list[num(index, -1)];
        if (!mod) { return 0; }
        var payload = M.sampleEvent(mod);
        payload.alert_id = 'mod-test-' + Date.now() + '-' + Math.round(Math.random() * 1e6);
        return this.dropWithMod(readEvent(payload), num(index, -1));
    };

    /* Modifiers by name; several, split by commas, go on the same marble. */
    Cup.prototype.runMod = function (name, ev) {
        if (!this.mods) { return 0; }
        var at = findMods(name, this.mods.list.map(function (m) { return m.name; }));
        return at.length ? this.dropWithMod(ev, at) : 0;
    };

    Cup.prototype.queueMarble = function (m, popup, first) {
        this.sim.add(Object.assign({
            r: this.radius(m.size), w: m.weight, art: m.art, tier: m.tier || 1, tag: m.tag || '', breaks: !!m.breaks,
            force: !!m.force, pour: !!m.pour, id: m.id || '', popup: popup || '', at: Date.now(), val: m.val || 0
        }, m.extra || null), first);
    };

    /* Twitch tells how many months a gift bomb paid for after its alert: resize or add marbles. */
    Cup.prototype.setMonths = function (id, months) {
        var known = this.recent[String(id || '')], self = this;
        months = Math.round(num(months, 0));
        if (!known || months <= 1 || known.ev.months === months) { return; }
        known.ev.months = months;
        var list = marblesFor(known.ev, this.cfg);
        if (!list.length) { return; }
        this.sim.queue.concat(this.sim.marbles).forEach(function (b) {
            if (b.id !== known.ev.id || b.re) { return; }
            var r = Math.min(self.radius(list[0].size), self.sim.maxRadius());
            if (b.born && r > b.r) { b.grow = r; } else { b.r = r; }
            b.w = list[0].weight;
            b.e = undefined;
            b.tag = list[0].tag;
        });
        list.slice(known.count).forEach(function (m) { m.breaks = false; self.queueMarble(m, ''); });
        known.count = Math.max(known.count, list.length);
        this.wake();
    };

    /* Pictures the service needed a moment for (an avatar, the first badge): put them on the marbles. */
    Cup.prototype.setImages = function (id, images) {
        var known = this.recent[String(id || '')], found = readImages(images);
        if (!known || !Object.keys(found).length) { return; }
        known.ev.images = Object.assign({}, known.ev.images, found);
        var list = marblesFor(known.ev, this.cfg);
        if (!list.length) { return; }
        this.sim.queue.concat(this.sim.marbles).forEach(function (b) { if (b.id === known.ev.id) { b.art = list[0].art; } });
        pictureFor(list[0].art);
        this.redraw();
    };

    Cup.prototype.empty = function () { this.act('empty'); };
    Cup.prototype.shake = function (strength) { this.act('shake', { amount: strength }); };

    /* Actions that need a cup that isn't busy; the ones with 2 go on during a smash. */
    var ON_THE_CUP = { shake: 1, quake: 2, launch: 2, float: 2, empty: 1, damage: 1, repair: 1 };

    /* A redemption of a reward in Channel point actions: the actions of its rows, without the ones
       that are cooling down. */
    Cup.prototype.useReward = function (rows, ev) {
        var now = Date.now(), cfg = this.cfg, user = ev.user || (ev.anonymous ? 'Anonymous' : ''), self = this;
        rows = rows.filter(function (row) { return !(row.cooldown > 0 && now - (self.rewardAt[row.i] || -Infinity) < row.cooldown * 1000); });
        if (!rows.length) { return false; }
        if (cfg.hc_popup && cfg.hc_reward_text) { this.popup(fillIn(cfg.hc_reward_text, user, ev.reward.title)); }
        this.send('cup_reward_used', { reward: ev.reward.title, action: rows.map(function (r) { return r.action; }).join(', '), username: user });
        rows.forEach(function (row) {
            self.rewardAt[row.i] = now;
            self.act(row.action, { amount: row.amount, option: row.option, style: row.option, user: user, reward: ev.reward.title, ev: ev });
        });
        return true;
    };

    /*
     * One of the cup's actions, from a reward, a rule or the preview. o: {amount, style, option,
     * user, reward, ev, now}. amount: shake strength, quake / float / slowmo seconds, drop count,
     * launch %. While the cup breaks or empties there is nothing to act on: the action waits for the
     * new cup, unless now is set (a modifier's effect belongs to its moment).
     */
    Cup.prototype.act = function (action, o) {
        o = o || {};
        var n = num(o.amount, 0), self = this;
        if (ON_THE_CUP[action] && !o.now && this.sim.busy(ON_THE_CUP[action] === 2)) {
            if (action === 'empty' && this.sim.state === 'emptying') { return; }
            this.sim.wait(action, function () { self.act(action, o); });
            this.wake();
            return;
        }
        switch (action) {
        case 'shake': this.sim.shake(n > 0 ? n : 1); break;
        case 'quake': this.sim.quake(n > 0 ? n : 3); break;
        case 'smash': this.sim.smash(o.style, { user: o.user || '', reward: o.reward || '', ev: o.ev || null }); break;
        case 'empty': this.sim.queue = []; this.sim.empty(); break;
        case 'drop': this.fill(n > 0 ? n : 30); return;
        case 'launch': this.sim.launch(n > 0 ? n / 100 : 1); break;
        case 'float': this.sim.float(n > 0 ? n : 5); break;
        case 'slowmo': this.slowUntil = Date.now() + (n > 0 ? clamp(n, 0.5, 60) : 3) * 1000; break;
        case 'break': this.breakNow(); return;
        case 'damage': this.damage(n > 0 ? n : 10, o.style, o.user, o.reward); break;
        case 'repair': this.sim.repair(n > 0 ? clamp(n, 0, 100) / 100 : 1); break;
        case 'mod': this.runMod(o.option, o.ev || readEvent({ type: 'points', username: o.user || '', alert_name: o.reward || '' })); break;
        default: return;
        }
        this.wake();
    };

    /* Damage the cup by percent of its durability; used up, it breaks with style (a smash, or the coin). */
    Cup.prototype.damage = function (percent, style, user, reward) {
        if (!this.sim.hurt(clamp(num(percent, 10), 0, 100) / 100, null, 1)) { return; }
        if (style === 'coin' || !style) { this.breakNow(); } else { this.sim.smash(style, { user: user || '', reward: reward || '' }); }
    };

    /* Repairs per minute (a share of the durability), for the time since the last look. True when it changed. */
    Cup.prototype.heal = function () {
        var per = num(this.cfg.hc_heal, 0), now = Date.now(), sim = this.sim, was = sim.damage;
        var mins = this.healAt ? (now - this.healAt) / 60000 : 0;
        this.healAt = now;
        if (!(per > 0) || !(was > 0) || sim.state !== 'ok' || !(mins > 0)) { return false; }
        sim.repair(per / 100 * mins);
        return sim.damage !== was;
    };

    /* Small mixed marbles, to see a full cup (a rule or the preview's Fill button). */
    Cup.prototype.fill = function (count) {
        var n = Math.round(clamp(num(count, 40), 1, 200)), rng = this.sim.rng;
        var lo = Math.max(10, Math.min(this.cfg.hc_min_size, this.cfg.hc_max_size));
        for (var i = 0; i < n; i++) {
            var e = SAMPLES[Math.floor(rng() * SAMPLES.length)];
            var size = lo * (1 + rng() * 0.5), r = this.radius(size);
            this.queueMarble({ size: size, weight: r * r / 200, art: serviceArt(readEvent(e)), pour: true }, '');
        }
        this.wake();
    };

    Cup.prototype.breakNow = function () {
        if (!this.cfg.hc_break) { return; }
        this.queueMarble({
            size: Math.max(this.cfg.hc_max_size * 0.6, 60), weight: 45, art: [{ t: 'icon', n: 'coin_gold' }], breaks: true, force: true
        }, '', true);
        this.wake();
    };

    Cup.prototype.dropOld = function () {
        var limit = Date.now() - this.cfg.hc_marble_minutes * 60000, before = this.sim.marbles.length;
        this.sim.marbles = this.sim.marbles.filter(function (b) { return !(b.at < limit); });
        if (this.sim.marbles.length !== before) { this.wake(); }
    };

    /* ----- What the simulation tells us ----- */

    Cup.prototype.simEvent = function (type, d) {
        var cfg = this.cfg, self = this;
        if (this.env.still) { return; }
        if (this.mods) { this.mods.event(type, d); }
        if (type === 'spawn') {
            if (!d.re) { this.stats.total++; }
            if (d.popup) { this.popup(d.popup); }
        } else if (type === 'land') {
            var now = Date.now();
            if (cfg.hc_drop_sound && now - (this.clinked || 0) > 70) {
                this.clinked = now;
                if (cfg.hc_drop_file) { playFile(cfg.hc_drop_file, cfg.hc_drop_volume); } else { clink(cfg.hc_drop_volume, this.sim.heaviness(d.w)); }
            }
        } else if (type === 'smashed') {
            this.stampFor(d);
            this.send('cup_smashed', { style: d ? d.style : '', username: d && d.data ? d.data.user : '' });
        } else if (type === 'thud') {
            if (cfg.hc_impact_dust) { this.dust(d.x, d.y, d.power); }
        } else if (type === 'damage') {
            this.hurtBy(d);
        } else if (type === 'boom') {
            this.stats.broken++;
            this.cut();
            this.flash = 0;
            if (cfg.hc_break_sound) {
                if (cfg.hc_break_file) { playFile(cfg.hc_break_file, cfg.hc_break_volume); } else { crash(cfg.hc_break_volume); }
            }
            this.send('cup_broken', { count: this.stats.broken });
        } else if (type === 'full') {
            this.stats.filled++;
            this.send('cup_full', { count: this.stats.filled });
        } else if (type === 'emptied') {
            this.send('cup_emptied', { count: this.stats.filled });
        } else if (type === 'goal') {
            if (cfg.hc_goal_party) { this.party(); this.popup(cfg.hc_goal_label || 'Goal!'); }
            this.send('cup_goal_reached', { label: cfg.hc_goal_label, percent: cfg.hc_goal_height });
        } else if (type === 'missed') {
            this.stats.missed++;
            if (d.popup) { this.popup(d.popup); }
        }
        if (this.counts) { setTimeout(function () { self.updateCounts(); }, 0); }
    };

    Cup.prototype.send = function (event, data) { if (this.env.emit) { this.env.emit(event, data); } };

    /* Durability changed: a floating number for hit points, a crack sound, the rules' output. */
    Cup.prototype.hurtBy = function (d) {
        var cfg = this.cfg, hp = this.hpMax(), left = Math.ceil(hp * (1 - this.sim.damage) - 1e-6);
        this.healAt = this.healAt || Date.now();
        if (d.share > 0 && cfg.hc_break_by === 'hp' && cfg.hc_hp_numbers) {
            var pts = Math.max(1, Math.round(d.share * hp));
            this.numbers.push({ x: d.x + (Math.random() - 0.5) * 20, y: d.y - 10, t: 0, text: '-' + pts, size: clamp(12 + Math.sqrt(pts) * 1.6, 14, 34) });
            if (this.numbers.length > 30) { this.numbers.shift(); }
        }
        if (d.crack && cfg.hc_break_sound) { clink(cfg.hc_break_volume, 1); }
        if (!d.fresh) { this.send('cup_damaged', { hp: left, max: hp, percent: Math.round((1 - this.sim.damage) * 100), repaired: !!d.repair }); }
        this.saveSoon();
    };

    Cup.prototype.hpMax = function () { return Math.max(1, Math.round(clamp(num(this.cfg.hc_hp, 1000), 1, 1e7))); };

    /* "SMASHED BY ..." slammed onto the middle of the cup, wherever the cup is. */
    Cup.prototype.stampFor = function (sm) {
        var cfg = this.cfg, data = (sm && sm.data) || {};
        if (!cfg.hc_smash_stamp || this.env.still || !this.el.ownerDocument) { return; }
        var text = fillIn(cfg.hc_smash_text, data.user, data.reward);
        if (!text) { return; }
        var doc = this.el.ownerDocument, node = doc.createElement('div'), half = this.cup.half, k = this.s / this.unit;
        node.className = 'spore-hc-stamp';
        node.textContent = text;
        node.style.left = (this.X - this.L.x) + 'px';
        node.style.top = (this.Y + this.s * (half[0][1] + half[half.length - 1][1]) / 2 - this.L.y) + 'px';
        node.style.fontSize = Math.round(46 * k * 100) / 100 + 'px';
        if (cfg.hc_smash_color) { node.style.background = cfg.hc_smash_color; }
        this.el.appendChild(node);
        setTimeout(function () { if (node.parentNode) { node.parentNode.removeChild(node); } }, 2700);
    };

    Cup.prototype.popup = function (text) {
        var host = this.popups, seconds = clamp(this.cfg.hc_popup_seconds, 0.5, 30);
        if (!text || !host) { return; }
        var cfg = this.cfg, doc = this.el.ownerDocument, lines = Math.round(clamp(num(cfg.hc_popup_lines, 4), 1, 20));
        var node = doc.createElement('div'), inner = doc.createElement('span');
        node.className = 'spore-hc-popup';
        inner.className = 'spore-hc-popup__in' + (cfg.hc_popup_bg ? ' spore-hc-boxed' : '');
        if (cfg.hc_popup_bg) { inner.style.background = cfg.hc_popup_bg; }
        /* Plain text only; the amount (between its marks) can have a color of its own. */
        String(text).split(AMOUNT_ON).forEach(function (part, i) {
            var cut = i ? part.split(AMOUNT_OFF) : [part];
            if (cut.length > 1) {
                var amount = doc.createElement('span');
                amount.className = 'spore-hc-popup__amount';
                amount.textContent = cut[0];
                if (cfg.hc_popup_amount_color) { amount.style.color = cfg.hc_popup_amount_color; }
                inner.appendChild(amount);
                cut = cut.slice(1);
            }
            var rest = cut.join('');
            if (rest) { inner.appendChild(doc.createTextNode(rest)); }
        });
        node.appendChild(inner);
        /* Earlier names move a line away from the cup: up above and inside it, down below it. */
        var step = cfg.hc_popup_bg ? 1.55 : 1.25, side = this.popupPlace === 'below' ? 'top' : 'bottom';
        Array.prototype.slice.call(host.children).forEach(function (n) {
            n.__line = (n.__line || 0) + 1;
            n.style[side] = n.__line * step + 'em';
        });
        host.appendChild(node);
        while (host.children.length > lines) { host.removeChild(host.firstChild); }
        /* A long name beside the template's edge moves in, so all of it shows. */
        var A = this.around(), half = (node.offsetWidth || 0) / 2;
        if (A && half) {
            var x = A.x + (parseFloat(host.style.left) || 0);
            node.style.left = Math.max(half, Math.min(x, Math.max(half, A.W - half))) - x + 'px';
        }
        if (this.env.still) { return; }
        setTimeout(function () { if (node.parentNode) { node.parentNode.removeChild(node); } }, seconds * 1000);
    };

    Cup.prototype.updateCounts = function () {
        if (!this.counts) { return; }
        var cfg = this.cfg, v = { count: this.sim.marbles.length, total: this.stats.total, filled: this.stats.filled, broken: this.stats.broken };
        if (this.env.still) { v = { count: this.sim.marbles.length, total: 128, filled: 3, broken: 1 }; }
        var parts = [];
        if (cfg.hc_show_count) { parts.push(cfg.hc_count_text); }
        if (cfg.hc_show_filled) { parts.push(cfg.hc_filled_text); }
        if (cfg.hc_show_broken) { parts.push(cfg.hc_broken_text); }
        var text = parts.join(' \u00b7 ');
        Object.keys(v).forEach(function (k) { text = text.split('{' + k + '}').join(v[k].toLocaleString()); });
        if (this.counts.textContent !== text) { this.counts.textContent = text; }
    };

    /* A puff of dust where a heavy marble lands, rolling out along the floor. */
    Cup.prototype.dust = function (x, y, power) {
        var n = Math.round(clamp(4 + power * 5, 4, 16));
        for (var i = 0; i < n; i++) {
            var side = i % 2 ? 1 : -1;
            this.sparks.push({
                k: 'dust', x: x + side * Math.random() * 10, y: y - 4, vx: side * (120 + Math.random() * 260) * Math.min(2, 0.6 + power * 0.5),
                vy: -40 - Math.random() * 120, a: 0, r: 5 + Math.random() * 6, life: 26 + Math.random() * 18, max: 44, c: 'rgba(230,225,215,'
            });
        }
        this.wake();
    };

    Cup.prototype.party = function () {
        var colors = ['#f472b6', '#facc15', '#4ade80', '#60a5fa', '#c084fc'];
        for (var i = 0; i < 70; i++) {
            this.sparks.push({
                x: (Math.random() - 0.5) * this.cup.half[0][0] * 2, y: this.cup.half[0][1], vx: (Math.random() - 0.5) * 700,
                vy: -500 - Math.random() * 600, a: Math.random() * 6, life: 80 + Math.random() * 50, c: colors[i % colors.length]
            });
        }
    };

    /* ----- The loop: runs only while something moves ----- */

    Cup.prototype.wake = function () {
        var self = this;
        this.sim.wake();
        this.clean = false;
        if (this.env.still || this.dead) { return; }
        if (this.hidden()) { this.saveSoon(); return; }
        if (this.raf || !this.ready) { return; }
        this.last = 0;
        this.owed = 0;
        this.raf = root.requestAnimationFrame(function (t) { self.frame(t); });
    };

    Cup.prototype.frame = function (now) {
        var self = this;
        this.raf = 0;
        if (this.dead || this.hidden()) { return; }
        if (this.last && String(this.cfg.hc_fps) === '30' && now - this.last < 31) {
            this.raf = root.requestAnimationFrame(function (t) { self.frame(t); });
            return;
        }
        this.owed += (this.last ? Math.min(100, now - this.last) : TICK_MS) * this.speed();
        this.last = now;
        var ran = 0, busy = true;
        while (this.owed > TICK_MS - 1 && ran < 4) {
            this.owed = Math.max(0, this.owed - TICK_MS);
            ran++;
            busy = this.tick();
        }
        if (ran === 4) { this.owed = 0; } // a slow computer slows the cup down instead of piling up work
        if (ran || this.sim.sm) { this.draw(); }  // the bolt flickers even between slow ticks
        /* Something in this frame may have woken the cup already (a landing's dust does): one loop only. */
        if (this.raf) { return; }
        if (busy) {
            this.raf = root.requestAnimationFrame(function (t) { self.frame(t); });
        } else {
            this.rest();
        }
    };

    Cup.prototype.tick = function () {
        var moved = this.sim.tick(), i, mods = this.mods;
        if (mods && mods.tick()) { moved = true; }
        if (this.sim.state === 'boom') { this.flash++; }
        for (i = this.numbers.length - 1; i >= 0; i--) {
            if (++this.numbers[i].t > 70) { this.numbers.splice(i, 1); }
        }
        if (this.numbers.length) { moved = true; }
        var hpLeft = 1 - this.sim.damage;
        if (this.hpShown === undefined || this.hpShown < hpLeft) { this.hpShown = hpLeft; }
        if (this.hpShown > hpLeft) { this.hpShown = Math.max(hpLeft, this.hpShown - 0.006); moved = true; }
        for (i = this.sparks.length - 1; i >= 0; i--) {
            var p = this.sparks[i];
            if (p.k && p.k !== 'dust') {
                if (!mods || !mods.stepParticle(p, this.sparks)) { this.sparks.splice(i, 1); }
                continue;
            }
            if (p.k === 'dust') { p.vx *= 0.9; p.vy = p.vy * 0.9 - 4; p.r += 0.6; } else { p.vy += 1000 / 60; }
            p.x += p.vx / 60;
            p.y += p.vy / 60;
            p.a += 0.15;
            if (--p.life <= 0) { this.sparks.splice(i, 1); }
        }
        return moved || this.sparks.length > 0;
    };

    /* Slow motion: a smash's own, times Slow motion from a reward. */
    Cup.prototype.speed = function () { return this.sim.timeScale * (Date.now() < this.slowUntil ? 0.35 : 1); };

    Cup.prototype.rest = function () {
        this.draw();
        this.updateCounts();
        this.saveSoon();
    };

    Cup.prototype.visibilityChanged = function () {
        if (this.hidden()) {
            if (this.raf) { root.cancelAnimationFrame(this.raf); this.raf = 0; }
            this.saveSoon();
        } else { this.wake(); }
    };

    /* A picture arrived, or the cup was just built: one new frame, unless the loop draws anyway. */
    Cup.prototype.redraw = function () {
        var self = this;
        if (this.dead || this.drawSoon) { return; }
        this.drawSoon = true;
        root.setTimeout(function () {
            self.drawSoon = false;
            if (self.dead) { return; }
            if (self.env.still && self.el.isConnected === false) { self.dead = true; return; }
            self.sprites = {};
            self.spriteCount = 0;
            if (self.cup.name === 'custom') { self.paintCup(); }
            if (!self.raf) { self.draw(); }
        }, 0);
    };

    /* ----- Drawing a frame ----- */

    Cup.prototype.spriteFor = function (b) {
        var r = b.grow || b.r, R = Math.max(2, Math.round(r * this.s * this.dpr));
        var key = R + '|' + (b.tier || 1) + '|' + (b.artKey || (b.artKey = JSON.stringify(b.art || [])));
        var hit = this.sprites[key];
        if (hit) { return hit; }
        if (this.spriteCount > 250) { this.sprites = {}; this.spriteCount = 0; }
        var found = pictureFor(b.art);
        this.spriteCount++;
        hit = this.sprites[key] = {
            R: R, found: found, img: marbleSprite(found, R, {
                glass: this.cfg.hc_look === 'glass', round: this.cfg.hc_crop !== 'whole', ring: this.cfg.hc_tier_ring ? b.tier : 0
            })
        };
        return hit;
    };

    Cup.prototype.cached = function (key, make) {
        if (!this.sprites[key]) { this.sprites[key] = make(); this.spriteCount++; }
        return this.sprites[key];
    };

    /* Clear what the last frame painted rather than the whole template. */
    Cup.prototype.clear = function (c, area) {
        c.setTransform(1, 0, 0, 1, 0, 0);
        if (area) { c.clearRect(area[0], area[1], area[2] - area[0], area[3] - area[1]); }
    };

    Cup.prototype.draw = function () {
        var sim = this.sim, k = this.s * this.dpr, c = this.c, f = this.f, self = this;
        var ox = (this.X - this.view.x) * this.dpr, oy = (this.Y - this.view.y) * this.dpr;
        var W = this.canvas.width, H = this.canvas.height;
        this.clear(c, this.painted);
        if (f !== c) { this.clear(f, this.painted); }
        var dx = 0, dy = 0, state = sim.state;
        if (this.cfg.hc_break_shake && state === 'crack') { dx = (Math.random() - 0.5) * 5; dy = (Math.random() - 0.5) * 5; }
        if (this.cfg.hc_break_shake && state === 'boom' && sim.t < 22) {
            dx = (Math.random() - 0.5) * (22 - sim.t) * 0.5;
            dy = (Math.random() - 0.5) * (22 - sim.t) * 0.5;
        }
        if (sim.wobble > 0) { dx += Math.sin(sim.wobble * 1.3) * sim.wobble * 0.28; }
        if (sim.quakeT > 0) { dy += (Math.random() - 0.5) * 6; }
        var at = this.cupAt, hasCup = state !== 'boom';
        var x0 = at[0], y0 = at[1] + Math.min(0, sim.cupY), x1 = at[0] + at[2], y1 = at[1] + at[3];
        /* A hammer squashes the cup and what is in it toward its floor. */
        var sx = 1 + 0.14 * sim.squash, sy = 1 - 0.2 * sim.squash, fy = sim.floor;
        function base(g) { g.setTransform(k * sx, 0, 0, k * sy, ox + dx * k, oy + (fy * (1 - sy) + dy) * k); }
        function plain(g) { g.setTransform(k, 0, 0, k, ox + dx * k, oy + dy * k); }
        function reach(x, y, r) {
            if (x - r < x0) { x0 = x - r; } if (x + r > x1) { x1 = x + r; }
            if (y - r < y0) { y0 = y - r; } if (y + r > y1) { y1 = y + r; }
        }
        /* A smash draws over the whole template (the ball swings in from its edge, the sky darkens). */
        var whole = !!sim.sm || sim.dark > 0;
        if (sim.dark > 0) {
            c.setTransform(1, 0, 0, 1, 0, 0);
            c.fillStyle = 'rgba(0,0,12,' + sim.dark.toFixed(3) + ')';
            c.fillRect(0, 0, W, H);
        }
        base(c);
        if (hasCup) { c.drawImage(this.cupBack, at[0], at[1] + sim.cupY, at[2], at[3]); }
        if (this.cfg.hc_break_flash && state === 'boom' && sim.t < 16) {
            var p = sim.blastAt, al = 1 - sim.t / 16, g = c.createRadialGradient(p[0], p[1], 5, p[0], p[1], 210), blue = sim.flashTint === 'blue';
            plain(c);
            g.addColorStop(0, blue ? 'rgba(235,245,255,' + al * 0.95 + ')' : 'rgba(255,250,215,' + al * 0.95 + ')');
            g.addColorStop(0.35, blue ? 'rgba(120,190,255,' + al * 0.5 + ')' : 'rgba(255,205,90,' + al * 0.5 + ')');
            g.addColorStop(1, blue ? 'rgba(80,150,255,0)' : 'rgba(255,170,60,0)');
            c.fillStyle = g;
            c.fillRect(p[0] - 215, p[1] - 215, 430, 430);
            reach(p[0], p[1], 216);
        }
        var glass = this.cfg.hc_look === 'glass', movers = 0, mods = this.mods;
        var view = mods ? { ox: ox, oy: oy, k: k, sx: sx, sy: sy, fy: fy, dx: dx, dy: dy, reach: reach } : null;
        if (mods) { mods.drawUnder(c, view); }
        sim.marbles.forEach(function (b) {
            var sp = self.spriteFor(b), R = b.r, half = R * (sp.R + 2) / sp.R, look = b.look;
            var cos = Math.cos(b.a) * k, sin = Math.sin(b.a) * k, mx = ox + (b.x * sx + dx) * k, my = oy + (fy + (b.y - fy) * sy + dy) * k;
            reach(b.x, b.y, R * 1.35 + 2);
            if (look && mods.drawMarble(c, b, sp, mx, my, k, half)) {
                /* drawn its own way: hidden, see-through, recolored */
            } else if (self.moving && movers < 40 && self.animate(b, sp, movers)) { movers++; } else {
                c.setTransform(cos, sin, -sin, cos, mx, my);
                c.drawImage(sp.img, -half, -half, half * 2, half * 2);
            }
            if (glass) {
                c.setTransform(k, 0, 0, k, mx, my);
                c.drawImage(self.cached('glass' + sp.R, function () { return glassSprite(sp.R); }), -half, -half, half * 2, half * 2);
            }
            if (b.tag && self.cfg.hc_month_tag) {
                var tag = self.cached('tag' + sp.R + b.tag, function () { return tagSprite(b.tag, sp.R); });
                c.setTransform(1, 0, 0, 1, mx, my);
                c.drawImage(tag, -tag.width / 2, sp.R * 0.45);
                reach(b.x, b.y + R * 0.8, Math.max(tag.width, tag.height) / k / 2 + 2);
            }
        });
        this.parkMovers(movers);
        base(f);
        if (hasCup) { f.drawImage(this.cupFront, at[0], at[1] + sim.cupY, at[2], at[3]); }
        if (this.cfg.hc_goal && hasCup && sim.cupY === 0) { this.drawGoal(f, reach); }
        if (state === 'crack') { this.drawCracks(f, 40 + sim.t * 30, false); }
        if (state === 'smash' && sim.crackAmt > 0) { this.drawCracks(f, 40 + sim.crackAmt * 330, !!sim.sm && sim.sm.style === 'lightning'); }
        if (sim.damage > 0 && sim.scarred && sim.cells && (state === 'ok' || (state === 'smash' && !(sim.crackAmt > 0)))) {
            this.drawCracks(f, 30 + sim.damage * 330, false);
        }
        if (this.cfg.hc_break && this.cfg.hc_break_by === 'hp' && this.cfg.hc_hp_bar !== 'off' && hasCup) { this.drawHp(f, plain, reach); }
        if (this.numbers.length) { this.drawNumbers(f, plain, reach); }
        if (state === 'boom') { this.drawShards(f, base, reach); }
        if (sim.sm) { this.drawSmash(f, plain); }
        if (mods) { mods.drawOver(f, view); }
        this.sparks.forEach(function (s) {
            if (s.k && s.k !== 'dust') { if (mods) { mods.drawParticle(f, s, view); } return; }
            if (s.k === 'dust') {
                f.setTransform(k, 0, 0, k, ox + s.x * k, oy + s.y * k);
                f.globalAlpha = 1;
                f.fillStyle = s.c + (0.32 * s.life / s.max).toFixed(3) + ')';
                f.beginPath();
                f.arc(0, 0, s.r, 0, 7);
                f.fill();
                reach(s.x, s.y, s.r + 2);
                return;
            }
            f.setTransform(Math.cos(s.a) * k, Math.sin(s.a) * k, -Math.sin(s.a) * k, Math.cos(s.a) * k, ox + s.x * k, oy + s.y * k);
            f.globalAlpha = Math.min(1, s.life / 25);
            f.fillStyle = s.c;
            f.fillRect(-4, -2.5, 8, 5);
            reach(s.x, s.y, 8);
        });
        f.globalAlpha = 1;
        if (sim.sm && sim.sm.white) {
            f.setTransform(1, 0, 0, 1, 0, 0);
            f.fillStyle = 'rgba(235,245,255,' + (0.78 * sim.sm.white).toFixed(3) + ')';
            f.fillRect(0, 0, W, H);
        }
        if (whole) { this.painted = [0, 0, W, H]; return; }
        var m = 4 + 14 * this.dpr; // room for the shake
        this.painted = [Math.max(0, Math.floor(ox + x0 * k - m)), Math.max(0, Math.floor(oy + y0 * k - m)),
            Math.min(W, Math.ceil(ox + x1 * k + m)), Math.min(H, Math.ceil(oy + y1 * k + m))];
    };

    /* "Animate cheermotes": a canvas can't play a GIF, so a moving marble is a real picture on top
       of it, swapped for the still one as soon as it slows down. */
    Cup.prototype.animate = function (b, sp, slot) {
        if (!sp.found || b.vx * b.vx + b.vy * b.vy < 900) { return false; }
        var url = animatedUrl(sp.found.art);
        if (!url) { return false; }
        var img = this.movers[slot];
        if (!img) {
            img = this.movers[slot] = this.el.ownerDocument.createElement('img');
            img.alt = '';
            this.moving.appendChild(img);
        }
        if (img.__url !== url) { img.__url = url; img.src = url; }
        var size = b.r * 2 * this.s, service = sp.found.art.t === 'url' || sp.found.art.t === 'cheer';
        img.style.display = 'block';
        img.style.width = img.style.height = size + 'px';
        img.style.borderRadius = !service &&  this.cfg.hc_crop !== 'whole' ? '50%' : '0';
        img.style.objectFit = !service &&  this.cfg.hc_crop !== 'whole' ? 'cover' : 'contain';
        img.style.transform = 'translate(' + (this.X - this.view.x + b.x * this.s - size / 2) + 'px,' +
            (this.Y - this.view.y + b.y * this.s - size / 2) + 'px) rotate(' + b.a + 'rad)';
        return true;
    };

    Cup.prototype.parkMovers = function (used) {
        for (var i = used; i < this.movers.length; i++) {
            if (this.movers[i].style.display !== 'none') { this.movers[i].style.display = 'none'; }
        }
    };

    /* The HP bar, under the cup or over its rim: what is left of its hit points, with the last hit
       showing white for a moment as the bar runs down. */
    Cup.prototype.drawHp = function (c, plain, reach) {
        var sim = this.sim, box = this.cup.box, max = this.hpMax(), left = 1 - sim.damage;
        var shown = this.hpShown === undefined ? left : Math.max(left, this.hpShown);
        var w = Math.min(240, (box[2] - box[0]) * 0.8), h = 18, x = -w / 2;
        var y = (this.cfg.hc_hp_bar === 'above' ? sim.rim - 40 : box[3] + 10) + Math.min(0, sim.cupY);
        function bar(x0, wide, r) {
            c.beginPath();
            c.moveTo(x0 + r, y);
            c.arcTo(x0 + wide, y, x0 + wide, y + h, r);
            c.arcTo(x0 + wide, y + h, x0, y + h, r);
            c.arcTo(x0, y + h, x0, y, r);
            c.arcTo(x0, y, x0 + wide, y, r);
            c.closePath();
        }
        plain(c);
        c.save();
        bar(x - 2, w + 4, 10);
        c.fillStyle = 'rgba(8,8,20,0.72)';
        c.fill();
        c.lineWidth = 2;
        c.strokeStyle = 'rgba(255,255,255,0.85)';
        c.stroke();
        bar(x, w, 8);
        c.clip();
        if (shown > left) { c.fillStyle = 'rgba(255,255,255,0.9)'; c.fillRect(x, y, w * shown, h); }
        c.fillStyle = 'hsl(' + Math.round(120 * left) + ',85%,50%)';
        c.fillRect(x, y, w * left, h);
        c.fillStyle = 'rgba(255,255,255,0.25)';
        c.fillRect(x, y, w * left, h * 0.4);
        c.restore();
        c.font = '800 12px sans-serif';
        c.textAlign = 'center';
        c.textBaseline = 'middle';
        c.lineWidth = 3;
        c.strokeStyle = 'rgba(0,0,0,0.8)';
        var text = 'HP ' + Math.max(0, Math.ceil(max * left - 1e-6)) + ' / ' + max;
        c.strokeText(text, 0, y + h / 2 + 1);
        c.fillStyle = '#fff';
        c.fillText(text, 0, y + h / 2 + 1);
        reach(x - 6, y - 4, 4);
        reach(x + w + 6, y + h + 4, 4);
    };

    /* Damage numbers float up and fade. */
    Cup.prototype.drawNumbers = function (c, plain, reach) {
        plain(c);
        c.textAlign = 'center';
        c.textBaseline = 'middle';
        this.numbers.forEach(function (n) {
            var t = n.t / 70, y = n.y - 50 * (1 - Math.pow(1 - t, 2)), pop = n.t < 6 ? 1 + (6 - n.t) * 0.08 : 1;
            c.globalAlpha = t < 0.7 ? 1 : (1 - t) / 0.3;
            c.font = '900 ' + Math.round(n.size * pop) + 'px sans-serif';
            c.lineWidth = 4;
            c.strokeStyle = 'rgba(40,0,0,0.85)';
            c.strokeText(n.text, n.x, y);
            c.fillStyle = '#ff6b5a';
            c.fillText(n.text, n.x, y);
            reach(n.x, y, n.size * 1.6 + 4);
        });
        c.globalAlpha = 1;
    };

    Cup.prototype.drawGoal = function (c, reach) {
        var cfg = this.cfg, half = this.cup.half, rim = half[0][1], floor = half[half.length - 1][1];
        var y = floor - (floor - rim) * clamp(cfg.hc_goal_height, 5, 100) / 100, w = half[0][0], i;
        for (i = 1; i < half.length; i++) {
            if (y >= half[i - 1][1] && y <= half[i][1]) {
                var t = (y - half[i - 1][1]) / Math.max(0.01, half[i][1] - half[i - 1][1]);
                w = half[i - 1][0] + (half[i][0] - half[i - 1][0]) * t;
            }
        }
        var color = rgba(cfg.hc_goal_color, [74, 222, 128], 1);
        c.save();
        c.setLineDash([9, 6]);
        c.lineWidth = 3;
        c.strokeStyle = color;
        c.beginPath();
        c.moveTo(-w, y);
        c.lineTo(w + 14, y);
        c.stroke();
        c.setLineDash([]);
        var text = String(cfg.hc_goal_label || '');
        if (text) {
            c.font = '700 14px Arial, Helvetica, sans-serif';
            var tw = c.measureText(text).width;
            c.fillStyle = color;
            roundRect(c, w + 14, y - 12, tw + 18, 24, 11.9);
            c.fill();
            c.fillStyle = 'rgba(5,12,20,.92)';
            c.textBaseline = 'middle';
            c.fillText(text, w + 23, y + 1);
            reach(w + 23 + tw, y, 16);
        }
        c.restore();
    };

    /* r: how far the cracks reach from the hit. hot: white-hot cracks with an orange and blue glow. */
    Cup.prototype.drawCracks = function (c, r, hot) {
        var sim = this.sim;
        c.save();
        smoothPath(c, cupOutline(this.cup.half));
        c.closePath();
        c.clip();
        c.beginPath();
        c.arc(sim.hit[0], sim.hit[1] + 40, r, 0, 7);
        c.clip();
        c.beginPath();
        sim.cells.forEach(function (P) {
            P.forEach(function (p, i) { if (i) { c.lineTo(p[0], p[1]); } else { c.moveTo(p[0], p[1]); } });
            c.closePath();
        });
        if (hot) {
            c.shadowColor = 'rgba(255,160,50,.95)';
            c.shadowBlur = 18 * this.dpr;
            c.lineWidth = 4;
            c.strokeStyle = 'rgba(255,190,90,.9)';
            c.stroke();
            c.shadowColor = 'rgba(120,190,255,.9)';
        }
        c.lineWidth = 2.6;
        c.strokeStyle = 'rgba(255,255,255,.95)';
        c.stroke();
        c.restore();
    };

    /* The wrecking ball, hammer or bolt, and the hammer's shockwave. plain: cup units, unsquashed. */
    Cup.prototype.drawSmash = function (c, plain) {
        var sim = this.sim, sm = sim.sm, tool = sim.tool;
        plain(c);
        if (sm.ring !== undefined && sm.ring < 1) {
            var r = sm.ring;
            c.beginPath();
            c.ellipse(0, sim.floor, 60 + 420 * r, 14 + 60 * r, 0, 0, 7);
            c.lineWidth = 6;
            c.strokeStyle = 'rgba(255,240,200,' + (0.85 * (1 - r)).toFixed(3) + ')';
            c.stroke();
        }
        if (!tool) { return; }
        c.save();
        if (tool.kind === 'wreck') { this.drawWreck(c, tool, sm); }
        if (tool.kind === 'hammer') { drawHammer(c, tool); }
        if (tool.kind === 'bolt') { drawBolt(c, tool, Math.floor(Date.now() / 70)); }
        c.restore();
    };

    Cup.prototype.drawWreck = function (c, tool, sm) {
        var bx = tool.x + tool.len * Math.sin(tool.ang), by = tool.y + tool.len * Math.cos(tool.ang), R = tool.r;
        c.setLineDash([11, 7]);
        c.lineWidth = 5;
        c.strokeStyle = '#7e8494';
        c.beginPath();
        c.moveTo(tool.x, tool.y);
        c.lineTo(bx, by);
        c.stroke();
        c.setLineDash([]);
        var g = c.createRadialGradient(bx - R * 0.4, by - R * 0.45, R * 0.1, bx, by, R);
        g.addColorStop(0, '#c9ced8');
        g.addColorStop(0.45, '#5d6372');
        g.addColorStop(1, '#2c2f38');
        c.fillStyle = g;
        c.beginPath();
        c.arc(bx, by, R, 0, 7);
        c.fill();
        /* The reward's own icon in the ball (it may arrive a moment after the redemption). */
        var ev = sm.data && sm.data.ev, url = ev && ev.images && ev.images.reward, ir = R * 0.58, pic = null;
        try {
            pic = url ? loadPicture(url) : null;
            if (!pic || pic.state !== 'ok') { pic = loadPicture(icon('points')); }
        } catch (e) { pic = null; }
        c.fillStyle = '#9147ff';
        c.beginPath();
        c.arc(bx, by, ir, 0, 7);
        c.fill();
        if (pic && pic.state === 'ok' && pic.fit) {
            var q = ir / pic.fit.rad;
            c.save();
            c.clip();
            c.drawImage(pic.src, bx - pic.fit.cx * q, by - pic.fit.cy * q, pic.w * q, pic.h * q);
            c.restore();
        }
        c.lineWidth = 4;
        c.strokeStyle = '#ffffff';
        c.beginPath();
        c.arc(bx, by, ir, 0, 7);
        c.stroke();
    };

    Cup.prototype.drawShards = function (c, base, reach) {
        var sim = this.sim, k = this.s * this.dpr, p = sim.blastAt;
        sim.shards.forEach(function (s) {
            if (!s.img) { return; }
            base(c);
            c.translate(s.x, s.y);
            c.rotate(s.a);
            c.drawImage(s.img, s.ax, s.ay, s.img.width / k, s.img.height / k);
            reach(s.x, s.y, Math.hypot(s.img.width, s.img.height) / k + 2);
        });
        base(c);
        if (!this.cfg.hc_break_flash || sim.t >= 20) { return; }
        var r = 30 + sim.t * 17;
        c.beginPath();
        c.arc(p[0], p[1], r, 0, 7);
        c.lineWidth = 7 * (1 - sim.t / 20) + 1;
        c.strokeStyle = 'rgba(255,255,255,' + (1 - sim.t / 20) * 0.8 + ')';
        c.stroke();
        reach(p[0], p[1], r + 8);
    };

    /* ----- Saving ----- */

    /* Same cup, same size: marbles can go back exactly where they were. */
    Cup.prototype.shapeKey = function () {
        return this.cup.name + '|' + this.s.toFixed(3) + '|' + this.cup.half.map(function (p) { return Math.round(p[0]) + ',' + Math.round(p[1]); }).join(' ');
    };

    Cup.prototype.saveSoon = function () {
        var self = this;
        if (!this.env.save || !this.ready || this.env.preview || !this.cfg.hc_keep) { return; }
        clearTimeout(this.saveTimer);
        this.saveTimer = setTimeout(function () { self.env.save(self.snapshot()); }, 400);
    };

    Cup.prototype.snapshot = function () {
        var arts = [], index = {}, unit = this.unit, mods = this.mods;
        function pack(b, placed) {
            var key = JSON.stringify(b.art || []);
            if (index[key] === undefined) { index[key] = arts.length; arts.push(b.art || []); }
            var row = [Math.round(b.r * unit * 20) / 10, Math.round(b.w * 100) / 100, index[key], b.tier || 1, b.tag || '', b.at || 0];
            row = placed ? row.concat([Math.round(b.x * 10) / 10, Math.round(b.y * 10) / 10, Math.round(b.a * 100) / 100]) : row.concat([b.breaks ? 1 : 0]);
            var kept = mods ? mods.keep(b, placed) : null;
            return kept ? row.concat([kept]) : row;
        }
        var floor = this.sim.floor, wide = this.sim.wide;
        return {
            v: 1, saved: Date.now(), shape: this.shapeKey(), arts: arts, stats: this.stats, nth: mods ? mods.nth : 0,
            damage: this.cfg.hc_damage_keep ? Math.round(this.sim.damage * 10000) / 10000 : 0,
            marbles: this.sim.marbles.filter(function (b) { return b.y < floor && Math.abs(b.x) < wide; }).map(function (b) { return pack(b, true); }),
            waiting: this.sim.queue.map(function (b) { return pack(b, false); })
        };
    };

    Cup.prototype.restore = function (doc) {
        var cfg = this.cfg, self = this;
        if (!doc || typeof doc !== 'object' || !cfg.hc_keep || !Array.isArray(doc.marbles)) { return; }
        if (cfg.hc_reset_hours > 0 && Date.now() - num(doc.saved, 0) > cfg.hc_reset_hours * 3600000) { return; }
        var arts = Array.isArray(doc.arts) ? doc.arts : [], same = doc.shape === this.shapeKey(), st = doc.stats || {};
        ['total', 'filled', 'broken', 'missed'].forEach(function (k) { self.stats[k] = Math.max(0, num(st[k], 0)); });
        if (this.mods) { this.mods.nth = Math.max(0, Math.round(num(doc.nth, 0))); }
        function base(row, extra) {
            var art = Array.isArray(arts[row[2]]) ? arts[row[2]] : [];
            var b = {
                r: clamp(self.radius(num(row[0], 40)), 3, self.sim.maxRadius()), w: Math.max(0.05, num(row[1], 1)), art: art,
                tier: num(row[3], 1), tag: String(row[4] || ''), at: num(row[5], 0) || Date.now()
            };
            if (self.mods && row[extra] && typeof row[extra] === 'object') { self.mods.unkeep(b, row[extra], extra === 9); }
            return b;
        }
        doc.marbles.slice(0, this.sim.o.maxMarbles).forEach(function (row) {
            var b = base(row, 9);
            if (same) {
                self.sim.serial = (self.sim.serial || 0) + 1;
                self.sim.marbles.push(Object.assign(b, {
                    x: num(row[6], 0), y: num(row[7], 0), a: num(row[8], 0), vx: 0, vy: 0, born: self.sim.serial, inside: true, hit: true, touch: true, rested: true
                }));
                if (self.mods) { self.mods.resume(b); }
            } else { self.sim.add(Object.assign(b, { re: true })); }
        });
        (Array.isArray(doc.waiting) ? doc.waiting : []).slice(0, 400).forEach(function (row) {
            self.sim.add(Object.assign(base(row, 7), { breaks: !!row[6] }));
        });
        /* Damage stays until the cup breaks (Repairs keeps counting while the overlay was closed). */
        if (cfg.hc_break && cfg.hc_damage_keep && num(doc.damage, 0) > 0) {
            this.sim.damage = clamp(num(doc.damage, 0), 0, 1);
            this.sim.scar(null);
            this.hpShown = 1 - this.sim.damage;
            this.healAt = num(doc.saved, 0) || Date.now();
            this.heal();
        }
        /* A cup that was already full stays "full": reloading must not count it again. */
        this.sim.isFull = this.sim.fill() >= FULL;
        this.sim.goalDone = cfg.hc_goal && this.sim.fill() >= this.sim.goalAt();
        this.updateCounts();
    };

    Cup.prototype.destroy = function () {
        this.dead = true;
        if (this.mods) { this.mods.destroy(); }
        if (this.raf) { root.cancelAnimationFrame(this.raf); this.raf = 0; }
        clearInterval(this.ageTimer);
        clearInterval(this.healTimer);
        clearTimeout(this.soundTimer);
        clearTimeout(this.saveTimer);
        if (this.onVisible) { this.el.ownerDocument.removeEventListener('visibilitychange', this.onVisible); }
    };

    /* ----- Editor preview ----- */

    var SAMPLES = [
        { type: 'cheer', amt_cheered: 1 }, { type: 'cheer', amt_cheered: 100 }, { type: 'sub', tier: 1 }, { type: 'donation', donation_amount: 3 },
        { type: 'follow', username: '' }, { type: 'cheer', amt_cheered: 1000 }, { type: 'donation', donation_amount: 20 },
        { type: 'resub', tier: 2, cumulative_months: 14 }, { type: 'giftsub', tier: 1, gift_qty: 3 }, { type: 'raid', raider_count: 40 },
        { type: 'sub', tier: 1 }, { type: 'cheer', amt_cheered: 5000 }, { type: 'streak', streak_count: 5 }, { type: 'sub', tier: 3, duration_months: 3 },
        { type: 'donation', donation_amount: 60 }, { type: 'follow', username: '' }, { type: 'hype_train_start', level: 2 }, { type: 'points', point_cost: 500 }
    ];
    var settled = {};
    var settledKeys = [];

    /* A cup with sample marbles at rest. Where they settle is worked out once per set of options. */
    function paintPreview(node, cfg, size) {
        var still = Object.assign({}, cfg, { hc_break: false, hc_goal_then: 'nothing', hc_full: 'spill' });
        /* Painted again while the block is being resized: the cup drawn before is done with. */
        if (node.__sporeHcPreview) { node.__sporeHcPreview.destroy(); }
        var cup = node.__sporeHcPreview = new Cup(node, still, {
            still: true, at: size.at, rng: makeRng(11),
            layout: function () { return { x: 0, y: 0, w: size.w, h: size.h, W: size.w, H: size.h }; }
        });
        /* Marbles are sized in cup units, so the same pile fits a stock cup at any size and is
         * settled once. An uploaded cup takes the block's shape, so its pile goes with that. */
        var shape = cup.cup.name === 'custom' ? Math.round(size.w / size.h * 50) : 0;
        var key = JSON.stringify([cfg, shape]), rest = settled[key];
        if (!rest) {
            SAMPLES.forEach(function (p) { marblesFor(readEvent(p), still).forEach(function (m) { cup.queueMarble(m, ''); }); });
            cup.sim.queue = cup.sim.queue.slice(0, 40);
            cup.sim.o.gapTicks = 0;
            for (var i = 0; i < 1500 && cup.sim.tick(); i++) {
                if (cup.sim.fill() > 0.72) { cup.sim.queue = []; } // enough to show, and the rest settles
            }
            rest = settled[key] = cup.sim.marbles.map(function (b) { return Object.assign({}, b); });
            settledKeys.push(key);
            if (settledKeys.length > 30) { delete settled[settledKeys.shift()]; }
        }
        cup.sim.marbles = rest.map(function (b) { return Object.assign({}, b); });
        cup.updateCounts();
        /* A sample name, so its size, place and colors can be set on the canvas. */
        if (cfg.hc_popup) { cup.popup(popupText(readEvent(PREVIEW_POPUP), still, true)); }
        cup.draw();
        return cup;
    }

    var PREVIEW_POPUP = { type: 'cheer', amt_cheered: 100, username: 'Mossling', message: 'Cheer100 Let\'s go!' };

    /* A small empty cup for the editor's cup picker. */
    function cupThumb(name, w, h, props) {
        var cfg = config(function (key) { return key === 'hc_cup' ? name : (props || {})[key]; });
        var cup = cupFor(cfg, w / h), b = cup.box, c = newCanvas(w * 2, h * 2), g = c.getContext('2d');
        if (!g) { return null; }
        c.style.width = w + 'px';
        c.style.height = h + 'px';
        var k = Math.min(w * 2 / (b[2] - b[0] + 16), h * 2 / (b[3] - b[1] + 16));
        g.translate(w - k * (b[0] + b[2]) / 2, h * 2 - k * (b[3] + 8));
        g.scale(k, k);
        var ink = cupInk(cup, cfg);
        drawCupBack(g, cup, ink);
        drawCupFront(g, cup, ink);
        return c;
    }

    /* For hype_cup_mods.js. */
    var INNER = {
        GRAVITY: GRAVITY, TICK_MS: TICK_MS, ICONS: ICONS, SMASH_STYLES: SMASH_STYLES, clamp: clamp, num: num, fillIn: fillIn,
        pictureArt: pictureArt, pictureFor: pictureFor, serviceArt: serviceArt, playFile: playFile, clink: clink, crash: crash, shatter: shatter, icon: icon
    };

    root.SporeHypeCup = {
        DEFAULTS: DEFAULTS, EVENTS: EVENTS, EVENT_LABELS: EVENT_LABELS, CUPS: CUPS, SHAPES: SHAPES, ICONS: ICONS, SAMPLES: SAMPLES,
        attrName: attrName, config: config, rewardRows: rewardRows, matchRewards: matchRewards, fillIn: fillIn,
        SMASH_STYLES: SMASH_STYLES, REWARD_ACTIONS: REWARD_ACTIONS, parseRows: parseRows, findMods: findMods, readEvent: readEvent, eventAllowed: eventAllowed,
        marblesFor: marblesFor, breaksCup: breaksCup, popupText: popupText, amountText: amountText, mediaUrl: mediaUrl, artUrl: artUrl,
        cupFor: cupFor, cupOutline: cupOutline, makeRng: makeRng, Sim: Sim, Cup: Cup,
        ensureStyles: ensureStyles, paintPreview: paintPreview, cupThumb: cupThumb, INNER: INNER
    };
}(typeof window !== 'undefined' ? window : this));
