# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared layout for the Settings integration tabs (Twitch, OBS, PSN, Spotify, YouTube,
Streamlabs, StreamElements, Discord).

Page structure: a header (brand mark, title, connection pills, unsaved tag, help, Discard,
Save) over a two-column body. The left column holds account cards (who is connected, what
to do next, folded credentials); the right column holds settings rows and lists. Theme
variables only; scoped under ``.itg``.
"""

from __future__ import annotations

import logging
import re
import time
import webbrowser
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from nicegui import context, ui
from ...ui_kit import esc as _shared_esc
from ...ui_tooltip import clickable, icon_label

from ...ui_buttons import outline_button, primary_button
from ..service_brand_icons import OBS_HALO_ATTRS, SERVICE_BRAND_SVG

logger = logging.getLogger(__name__)

BRAND_COLORS = {
    "twitch": "#9146FF",
    "obs": "#8A8A96",
    "psn": "#0070CC",
    "steam": "#66C0F4",
    "retro": "#4C8DF0",
    "spotify": "#1DB954",
    "youtube": "#FF0000",
    "streamlabs": "#80F5D2",
    "streamelements": "#5A6CFF",
    "discord": "#5865F2",
}

INTEGRATION_CSS = """
.itg { width: 100%; color: var(--color-text-primary); }
.itg * { box-sizing: border-box; }
.itg .q-btn.text-white :is(span, div, i) { color: #fff; }
body:not(.body--dark) .itg :is(p, span, div, label):not([class]) { color: inherit; }
@layer overrides { .itg .q-btn.disabled { opacity: .38 !important; } }
.itg-icon { font-family: 'Material Icons'; font-weight: normal; font-style: normal; line-height: 1; letter-spacing: normal;
  text-transform: none; white-space: nowrap; font-feature-settings: 'liga'; -webkit-font-smoothing: antialiased; }

.itg-shell { background: var(--color-bg-surface); border: 1px solid var(--color-border-subtle); border-radius: 12px; overflow: hidden; }

/* Header */
.itg-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 10px 12px; border-bottom: 1px solid var(--color-border-subtle); }
.itg-title { display: flex; align-items: center; gap: 10px; min-width: 0; }
.itg-brand { width: 34px; height: 34px; border-radius: 9px; display: flex; align-items: center; justify-content: center; flex: 0 0 auto;
  color: var(--color-text-primary);
  background: color-mix(in srgb, var(--brand) 14%, transparent); border: 1px solid color-mix(in srgb, var(--brand) 38%, transparent); }
.itg-brand svg { width: 19px; height: 19px; }
.itg-tile { width: 34px; height: 34px; border-radius: 9px; display: flex; align-items: center; justify-content: center; flex: 0 0 auto;
  background: var(--color-primary-light); border: 1px solid var(--color-border-accent); }
.itg-tile .itg-icon { font-size: 19px; color: var(--color-primary); }
.itg-title-name { font-size: .95rem; font-weight: 650; line-height: 1.15; color: var(--color-text-primary); }
.itg-title-sub { font-size: .72rem; color: var(--color-text-muted); }
.itg-pills { display: flex; flex-wrap: wrap; gap: 6px; }
.itg-spacer { flex: 1 1 auto; }
.itg-head .q-btn { min-height: 30px; font-size: .8rem; }
.itg-head .q-btn .q-icon { font-size: 17px; }
.itg-head .help-inline-icon, .itg-head .help-inline-icon .q-icon { color: var(--color-text-muted); }

/* Pills */
.itg-pill { --st: var(--color-text-muted); display: inline-flex; align-items: center; gap: 5px; height: 24px; padding: 0 9px; border-radius: 999px;
  font-size: .7rem; font-weight: 650; white-space: nowrap; color: var(--st);
  background: color-mix(in srgb, var(--st) 12%, transparent); border: 1px solid color-mix(in srgb, var(--st) 30%, transparent); }
.itg-pill .itg-icon { font-size: 14px; color: var(--st); }
.itg-pill .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--st); }
.itg-pill.is-ok { --st: var(--color-success); }
.itg-pill.is-warn, .itg-pill.is-edit { --st: var(--color-warning); }
.itg-pill.is-error { --st: var(--color-error); }
.itg-pill.is-busy { --st: var(--color-info); }

/* Body */
.itg-body { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr); }
.itg-col { min-width: 0; }
.itg-col + .itg-col { border-left: 1px solid var(--color-border-subtle); }
.itg-wide { grid-column: 1 / -1; border-top: 1px solid var(--color-border-subtle); }
.itg-wide.is-top { border-top: none; }
@media (max-width: 1050px) {
  .itg-body { grid-template-columns: 1fr; }
  .itg-col + .itg-col { border-left: none; border-top: 1px solid var(--color-border-subtle); }
}
.itg-sec { padding: 12px 14px; border-top: 1px solid var(--color-border-subtle); }
.itg-col > .itg-sec:first-child, .itg-wide > .itg-sec:first-child { border-top: none; }
.itg-sec-head { display: flex; align-items: center; gap: 6px; margin-bottom: 8px; font-size: .68rem; font-weight: 650; letter-spacing: .06em;
  text-transform: uppercase; color: var(--color-text-muted); }
.itg-sec-head .itg-icon { font-size: 14px; color: var(--color-primary); }
.itg-sec-right { margin-left: auto; text-transform: none; letter-spacing: 0; font-weight: 500; color: var(--color-text-muted); }

/* Account card */
.itg-acct { border: 1px solid var(--color-border-subtle); border-radius: 10px; background: var(--color-bg-base); overflow: hidden; }
.itg-acct + .itg-acct { margin-top: 10px; }
.itg-acct-top { display: flex; align-items: center; gap: 11px; padding: 11px 12px; flex-wrap: wrap; }
.itg-acct-who { display: flex; align-items: center; gap: 11px; min-width: 0; flex: 1 1 260px; }
.itg-ava { width: 40px; height: 40px; border-radius: 50%; flex: 0 0 auto; display: flex; align-items: center; justify-content: center;
  font-weight: 750; font-size: 1rem; color: #fff; background: linear-gradient(135deg, var(--brand), color-mix(in srgb, var(--brand) 55%, #000)); }
.itg-ava.is-empty { color: var(--color-text-primary); background: var(--color-bg-surface); border: 1px dashed var(--color-border-default); }
.itg-ava.has-photo { position: relative; overflow: hidden; box-shadow: 0 0 0 2px color-mix(in srgb, var(--brand) 55%, transparent); }
.itg-ava.has-photo img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; border-radius: 50%; }
.itg-ava.is-empty svg { width: 18px; height: 18px; opacity: .55; }
.itg-acct-kicker { font-size: .64rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--color-text-muted); }
.itg-acct-name { font-size: .92rem; font-weight: 650; color: var(--color-text-primary); line-height: 1.25; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.itg-acct-state { display: flex; align-items: center; gap: 6px; font-size: .74rem; color: var(--color-text-secondary); }
.itg-acct-state .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--st, var(--color-text-muted)); flex: 0 0 auto; }
.itg-acct-state.is-ok { --st: var(--color-success); }
.itg-acct-state.is-warn, .itg-acct-state.is-busy { --st: var(--color-warning); }
.itg-acct-state.is-error { --st: var(--color-error); }
.itg-acct-state.is-off { --st: var(--color-text-muted); }
.itg-acct-actions { margin-left: auto; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
.itg-acct-actions .q-btn { min-height: 30px; font-size: .78rem; }
.itg-ibtn.q-btn { color: var(--color-text-muted); }
.itg-ibtn.q-btn:hover { color: var(--color-text-primary); }

.itg-meta { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); border-top: 1px solid var(--color-border-subtle); }
.itg-meta > div { padding: 8px 12px; border-left: 1px solid var(--color-border-subtle); min-width: 0; }
.itg-meta > div:first-child { border-left: none; }
.itg-meta .k { font-size: .62rem; font-weight: 700; letter-spacing: .05em; text-transform: uppercase; color: var(--color-text-muted); }
.itg-meta .v { font-size: .8rem; font-weight: 600; color: var(--color-text-primary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.itg-meta .v .itg-meta-ava { width: 16px; height: 16px; border-radius: 50%; object-fit: cover; vertical-align: -3px; margin-right: 5px; }
.itg-meta .s { font-size: .68rem; color: var(--color-text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.itg-meta .v.is-warn { color: var(--color-warning); }
.itg-meta .v.is-error { color: var(--color-error); }
.itg-meta .v.is-ok { color: var(--color-success); }
.itg-extra { border-top: 1px solid var(--color-border-subtle); padding: 10px 12px; }
.itg-media { display: flex; gap: 11px; align-items: center; min-width: 0; }
.itg-media-art { width: 40px; height: 40px; border-radius: 6px; flex: 0 0 auto; display: flex; align-items: center; justify-content: center;
  background: linear-gradient(135deg, var(--brand), color-mix(in srgb, var(--brand) 40%, #000)); }
.itg-media-art .itg-icon { font-size: 20px; color: #fff; }
.itg-media.is-muted .itg-media-art { background: var(--color-bg-surface); border: 1px dashed var(--color-border-default); }
.itg-media.is-muted .itg-media-art .itg-icon { color: var(--color-text-muted); }
.itg-media-text { min-width: 0; }
.itg-media-title { font-size: .84rem; font-weight: 650; color: var(--color-text-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.itg-media.is-muted .itg-media-title { font-weight: 500; color: var(--color-text-secondary); }
.itg-media-sub { font-size: .74rem; color: var(--color-text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* Credentials fold */
.itg-fold { border-top: 1px solid var(--color-border-subtle); width: 100%; }
.itg-fold .q-expansion-item__container, .itg-fold .q-expansion-item__content { width: 100%; }
.itg-fold .q-expansion-item__container > .q-item { min-height: 40px; padding: 0 12px; align-items: center; }
.itg-fold .q-expansion-item__container > .q-item > *:first-child { align-self: center; }
.itg-fold .q-item .q-icon { font-size: 17px; color: var(--color-text-muted); }
.itg-fold-head { display: flex; align-items: center; gap: 8px; width: 100%; }
.itg-fold-head .itg-icon { font-size: 17px; color: var(--color-text-muted); }
.itg-fold-title { font-size: .78rem; font-weight: 600; color: var(--color-text-secondary); }
.itg-fold-tag { display: inline-flex; align-items: center; gap: 3px; font-size: .66rem; font-weight: 650; color: var(--color-success); }
.itg-fold-tag.is-missing { color: var(--color-warning); }
.itg-fold-tag .itg-icon { font-size: 13px; color: inherit; }
.itg-fold-body { padding: 4px 12px 12px; width: 100%; }

/* Fields */
.itg-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.itg-fields.is-one { grid-template-columns: 1fr; }
.itg-fields + .itg-fields { margin-top: 10px; }
.itg-row + .itg-fields, div + .itg-fields { margin-top: 8px; }
@media (max-width: 640px) { .itg-fields { grid-template-columns: 1fr; } }
.itg-field-label { display: flex; align-items: center; gap: 5px; margin-bottom: 4px; font-size: .72rem; font-weight: 600; color: var(--color-text-secondary); }
.itg-field-label .itg-icon { font-size: 14px; color: var(--color-text-muted); cursor: help; }
.itg .q-field--outlined .q-field__control { min-height: 34px; height: 34px; border-radius: 8px; padding: 0 10px; }
.itg .q-field--outlined .q-field__native, .itg .q-field--outlined .q-field__marginal { min-height: 34px; height: 34px; font-size: .82rem; }
.itg .q-field--outlined.q-textarea .q-field__control { height: auto; min-height: 76px; padding-top: 6px; padding-bottom: 6px; }
.itg .q-field--outlined.q-textarea .q-field__native { height: auto; min-height: 60px; padding-top: 2px; line-height: 1.5; }
.itg .q-field--outlined .q-chip { margin: 2px; background: var(--color-primary-light) !important; color: var(--color-text-primary) !important; }
.itg .itg-icon.is-ok { color: var(--color-success); }
.itg-hint { display: flex; align-items: flex-start; gap: 6px; margin-top: 8px; font-size: .72rem; line-height: 1.4; color: var(--color-text-muted); }
.itg-usage-head { display: flex; justify-content: flex-end; margin-top: 6px; }
.itg-usage-range .q-btn { font-size: .7rem; min-height: 24px; padding: 0 8px; }
.itg-hint .itg-icon { font-size: 14px; margin-top: 1px; color: var(--color-text-muted); }
.itg-hint.is-warn, .itg-hint.is-warn .itg-icon { color: var(--color-warning); }
.itg-link { color: color-mix(in srgb, var(--color-primary) 60%, var(--color-text-primary)); font-weight: 600; cursor: pointer; text-decoration: none; }
.itg-link:hover { text-decoration: underline; }
.itg-copy { display: flex; align-items: center; gap: 8px; margin-top: 10px; padding: 4px 4px 4px 10px; border-radius: 8px; min-height: 36px;
  background: var(--color-bg-surface); border: 1px solid var(--color-border-subtle); font-size: .74rem; }
.itg-copy-k { color: var(--color-text-muted); white-space: nowrap; }
.itg-copy-v { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: .76rem;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace; color: var(--color-text-primary); }
.itg-copy-v.is-empty { font-family: inherit; color: var(--color-text-muted); }

/* One-line rows */
.itg-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 40px; padding: 4px 0; }
.itg-row + .itg-row { border-top: 1px dashed color-mix(in srgb, var(--color-border-subtle) 70%, transparent); }
.itg-row-text { min-width: 0; }
.itg-row-title { font-size: .84rem; color: var(--color-text-primary); }
.itg-row-sub { font-size: .72rem; color: var(--color-text-muted); line-height: 1.35; }
.itg-row-ctrl { flex: 0 0 auto; display: flex; align-items: center; gap: 8px; }
.itg-row.is-dim { opacity: .45; }

/* Steps */
.itg-steps { display: flex; flex-direction: column; gap: 8px; counter-reset: s; }
.itg-step { display: flex; gap: 10px; align-items: flex-start; font-size: .8rem; color: var(--color-text-secondary); line-height: 1.45; }
.itg-step::before { counter-increment: s; content: counter(s); flex: 0 0 auto; width: 20px; height: 20px; border-radius: 50%; display: flex;
  align-items: center; justify-content: center; font-size: .68rem; font-weight: 750; color: var(--color-primary);
  background: var(--color-primary-light); border: 1px solid var(--color-border-accent); }
.itg-step b { color: var(--color-text-primary); font-weight: 650; }
.itg-step.is-done::before { content: 'check'; font-family: 'Material Icons'; font-size: 13px; color: var(--color-success);
  background: color-mix(in srgb, var(--color-success) 14%, transparent); border-color: color-mix(in srgb, var(--color-success) 35%, transparent); }

/* Lists */
.itg-list { border: 1px solid var(--color-border-subtle); border-radius: 9px; overflow: hidden; }
.itg-list.is-scroll { max-height: 340px; overflow-y: auto; }
.itg-li { display: flex; align-items: center; gap: 10px; min-height: 38px; padding: 3px 6px 3px 10px; font-size: .8rem; background: var(--color-bg-base); }
.itg-li + .itg-li { border-top: 1px solid var(--color-border-subtle); }
.itg-li.is-click { cursor: pointer; }
.itg-li.is-click:hover { background: color-mix(in srgb, var(--color-primary) 6%, var(--color-bg-base)); }
.itg-li.is-active { background: color-mix(in srgb, var(--color-primary) 12%, var(--color-bg-base)); }
.itg-li-icon { font-size: 16px; color: var(--color-text-muted); }
.itg-li-main { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--color-text-primary); }
.itg-li-muted { color: var(--color-text-muted); font-size: .72rem; white-space: nowrap; }
.itg-empty { padding: 12px; font-size: .76rem; text-align: center; color: var(--color-text-muted); background: var(--color-bg-base); }
.itg-list-foot { padding: 6px 10px; font-size: .7rem; color: var(--color-text-muted); background: var(--color-bg-surface);
  border-top: 1px solid var(--color-border-subtle); }
.itg-add { display: flex; gap: 8px; align-items: center; margin-top: 8px; }
.itg-add > .q-field { flex: 1 1 auto; min-width: 0; }
.itg-tokens { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.itg-token { display: inline-flex; align-items: center; height: 22px; padding: 0 8px; border-radius: 6px; font-size: .72rem;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace; color: var(--color-text-secondary);
  background: var(--color-bg-base); border: 1px solid var(--color-border-subtle); cursor: pointer; }
.itg-token:hover { color: var(--color-text-primary); border-color: var(--color-border-accent); }

/* Banner */
.itg-banner { display: flex; gap: 10px; align-items: flex-start; margin: 12px 14px 0; padding: 10px 12px; border-radius: 9px; font-size: .78rem;
  color: var(--color-text-secondary); background: color-mix(in srgb, var(--color-warning) 10%, transparent);
  border: 1px solid color-mix(in srgb, var(--color-warning) 35%, transparent); }
.itg-banner > .itg-icon { font-size: 18px; color: var(--color-warning); }
.itg-banner b { color: var(--color-text-primary); }

/* Detail panel (PSN game cache) */
.itg-detail { border: 1px solid var(--color-border-subtle); border-radius: 10px; background: var(--color-bg-base); padding: 12px; min-width: 0; }
.itg-kv { display: grid; grid-template-columns: 140px minmax(0, 1fr); gap: 6px 12px; font-size: .78rem; margin-bottom: 12px; }
.itg-kv .k { color: var(--color-text-muted); }
.itg-kv .v { color: var(--color-text-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.itg-kv .v.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .74rem; }
.itg-split { display: grid; grid-template-columns: minmax(0, .9fr) minmax(0, 1.1fr); gap: 14px; align-items: start; }
@media (max-width: 900px) { .itg-split { grid-template-columns: 1fr; } }
.itg-actions-end { display: flex; justify-content: flex-end; gap: 8px; margin-top: 10px; }
.itg-btns { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 10px 0 8px; }
.itg-btns:last-child { margin-bottom: 0; }
.itg-form { margin-top: 8px; }
.itg-form .q-btn, .itg-li .q-btn { min-height: 28px; font-size: .78rem; }
.itg-sec > .itg-actions-end .q-btn { min-height: 30px; font-size: .78rem; }

/* A page shown as a window (page_dialog) */
.itg.is-window .itg-shell { display: flex; flex-direction: column; max-height: calc(100vh - 72px); }
.itg.is-window .itg-head { flex: 0 0 auto; }
.itg.is-window .itg-body { grid-template-columns: minmax(0, 1fr); overflow-y: auto; }
/* ... or as the whole page of a native window (clips_window.py) */
.itg.is-page { height: 100%; }
.itg.is-page .itg-shell { height: 100%; max-height: none; border: 0; border-radius: 0; }
.itg.is-page .itg-body { flex: 1 1 auto; min-height: 0; align-content: start; }
@media (max-width: 760px) { .itg.is-page .itg-title-sub { display: none; } }

/* Go Live: checklist rows and sound pads */
.itg-li-text { flex: 1 1 auto; min-width: 0; padding: 5px 0; }
.itg-li-text .itg-row-sub { overflow-wrap: anywhere; }
.itg-check-icon { display: flex; }
.itg-check-icon .itg-icon { font-size: 19px; color: var(--color-success); }
.itg-check.is-warn .itg-check-icon .itg-icon { color: var(--color-warning); }
.itg-check.is-problem .itg-check-icon .itg-icon { color: var(--color-error); }
.sbd-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(124px, 1fr)); gap: 8px; }
.itg.is-window .itg-fold .nicegui-expansion-content { padding: 0; }
.itg.is-window .sbd-grid { max-height: 48vh; overflow-y: auto; }
.sbd-empty { grid-column: 1 / -1; border: 1px solid var(--color-border-subtle); border-radius: 9px; }
.sbd-pad { border-radius: 10px; overflow: hidden; min-width: 0; border: 1px solid color-mix(in srgb, var(--pad) 55%, var(--color-border-subtle));
  background: color-mix(in srgb, var(--pad) 20%, var(--color-bg-base)); }
.sbd-pad:hover { background: color-mix(in srgb, var(--pad) 32%, var(--color-bg-base)); }
.sbd-play.q-btn { width: 100%; min-height: 58px; border-radius: 0; font-size: .82rem; font-weight: 650; line-height: 1.25;
  color: var(--color-text-primary) !important; overflow-wrap: anywhere; }
.sbd-tools { display: flex; justify-content: center; background: var(--color-bg-surface); border-top: 1px solid var(--color-border-subtle); }
.sbd-slider { width: 180px; margin-right: 8px; }
.bng-board { display: grid; gap: 6px; }
.bng-cell.q-btn { min-height: 54px; padding: 4px 6px; border-radius: 9px; font-size: .74rem; font-weight: 600; line-height: 1.2; overflow-wrap: anywhere;
  color: var(--color-text-primary) !important; background: var(--color-bg-base) !important; border: 1px solid var(--color-border-subtle); }
.bng-cell.q-btn:hover { background: color-mix(in srgb, var(--color-primary) 10%, var(--color-bg-base)) !important; }
.bng-cell.is-done.q-btn { background: color-mix(in srgb, var(--color-success) 24%, var(--color-bg-base)) !important; border-color: var(--color-success); }
.bng-cell .q-btn__content { flex-direction: column; flex-wrap: nowrap; }
.bng-cell small { display: block; font-size: .64rem; font-weight: 700; color: var(--color-text-muted); }

/* Template packs: cards with a picture */
.pk-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 12px; }
.pk-card { display: flex; flex-direction: column; min-width: 0; border-radius: 10px; overflow: hidden; cursor: pointer; background: var(--color-bg-base);
  border: 1px solid var(--color-border-subtle); }
.pk-card:hover { border-color: var(--color-primary); }
.pk-card:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; }
.pk-pic { position: relative; aspect-ratio: 16 / 9; display: flex; align-items: center; justify-content: center; overflow: hidden;
  background: color-mix(in srgb, var(--color-primary) 12%, var(--color-bg-base)); }
.pk-pic .itg-icon { font-size: 34px; color: var(--color-primary); }
.pk-pic img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
.pk-pic.is-large { border-radius: 10px; border: 1px solid var(--color-border-subtle); }
.pk-text { padding: 9px 11px 11px; min-width: 0; }
.pk-name { font-size: .88rem; font-weight: 650; color: var(--color-text-primary); overflow-wrap: anywhere; }
.pk-by { font-size: .72rem; color: var(--color-text-muted); }
.pk-about { margin-top: 4px; font-size: .75rem; line-height: 1.4; color: var(--color-text-secondary); overflow-wrap: anywhere; }
.pk-card .pk-about { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.pk-code { display: inline-flex; margin-top: 6px; }
.pk-detail { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 16px; align-items: start; }
@media (max-width: 820px) { .pk-detail { grid-template-columns: minmax(0, 1fr); } }
.pk-picks { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 0 12px; max-height: 190px; overflow-y: auto; }

/* Choice cards (one of several, e.g. database type) */
.itg-choices { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
@media (max-width: 760px) { .itg-choices { grid-template-columns: 1fr; } }
.itg-choice { position: relative; display: flex; flex-direction: column; gap: 4px; padding: 10px 12px; border-radius: 10px; cursor: pointer;
  background: var(--color-bg-base); border: 1px solid var(--color-border-subtle); }
.itg-choice:hover { border-color: var(--color-border-default); }
.itg-choice.is-on { border-color: var(--color-primary); background: color-mix(in srgb, var(--color-primary) 9%, var(--color-bg-base));
  box-shadow: 0 0 0 1px var(--color-primary) inset; }
.itg-choice-top { display: flex; align-items: center; gap: 8px; }
.itg-choice-top .itg-icon { font-size: 18px; color: var(--color-text-muted); }
.itg-choice.is-on .itg-choice-top .itg-icon { color: var(--color-primary); }
.itg-choice-name { font-size: .84rem; font-weight: 650; color: var(--color-text-primary); }
.itg-choice-sub { font-size: .72rem; line-height: 1.35; color: var(--color-text-muted); }
.itg-choice-check { margin-left: auto; width: 16px; height: 16px; border-radius: 50%; border: 1.5px solid var(--color-border-default); flex: 0 0 auto; }
.itg-choice.is-on .itg-choice-check { border: 5px solid var(--color-primary); }
.itg-choice-tag { position: absolute; top: -8px; right: 10px; padding: 0 7px; height: 16px; display: inline-flex; align-items: center;
  border-radius: 999px; font-size: .6rem; font-weight: 700; letter-spacing: .04em; text-transform: uppercase;
  color: var(--color-success); background: var(--color-bg-surface); border: 1px solid color-mix(in srgb, var(--color-success) 40%, transparent); }

/* Tool rows (an action with a title and description) */
.itg-tool { display: flex; align-items: center; gap: 12px; padding: 10px 12px; border-radius: 10px; background: var(--color-bg-base);
  border: 1px solid var(--color-border-subtle); }
.itg-tool + .itg-tool { margin-top: 8px; }
.itg-tool-icon { width: 34px; height: 34px; border-radius: 8px; display: flex; align-items: center; justify-content: center;
  background: var(--color-primary-light); flex: 0 0 auto; }
.itg-tool-icon .itg-icon { font-size: 20px; color: var(--color-primary); }
.itg-tool-text { flex: 1 1 auto; min-width: 0; }
.itg-tool-title { font-size: .84rem; font-weight: 650; color: var(--color-text-primary); }
.itg-tool-sub { font-size: .72rem; line-height: 1.35; color: var(--color-text-muted); }
.itg-tool .q-btn { min-height: 30px; font-size: .78rem; }

/* Icon tile in an account card (pages without a brand) */
.itg-acct-tile { width: 40px; height: 40px; border-radius: 10px; }
.itg-acct-tile .itg-icon { font-size: 21px; }
.itg-choice:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; }
.itg-num { width: 86px; }
.itg-unit { width: 40px; font-size: .72rem; color: var(--color-text-muted); }

/* Small dialogs (wrap in a div with class itg and style width:auto) */
.itg-dialog { width: 460px; max-width: calc(100vw - 48px); padding: 16px; }
.itg-dialog.is-wide { width: 520px; }
.itg-dialog.is-danger { border-color: color-mix(in srgb, var(--color-error) 45%, var(--color-border-subtle)); }
.itg-dialog-title { display: flex; align-items: center; gap: 8px; font-size: 1.02rem; font-weight: 700; color: var(--color-text-primary); }
.itg-dialog-title .itg-icon { font-size: 20px; color: var(--color-error); }
.itg-dialog-sub { margin-top: 4px; font-size: .78rem; line-height: 1.45; color: var(--color-text-muted); }
.itg-dialog .itg-actions-end { margin-top: 16px; }
.itg-dialog .q-btn { min-height: 30px; font-size: .8rem; }
.itg-dialog-arrow { padding-bottom: 8px; }
.itg-dialog-arrow .itg-icon { font-size: 18px; color: var(--color-text-muted); }

/* Database Explorer */
.dbx { display: flex; flex-direction: column; height: 100%; background: var(--color-bg-base); }
.dbx-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 10px 12px; background: var(--color-bg-surface);
  border-bottom: 1px solid var(--color-border-subtle); }
.dbx-head .q-btn { min-height: 30px; font-size: .8rem; }
.dbx-main { flex: 1 1 auto; display: grid; grid-template-columns: 320px minmax(0, 1fr); min-height: 0; }
.dbx-side { display: flex; flex-direction: column; min-height: 0; border-right: 1px solid var(--color-border-subtle); background: var(--color-bg-surface); }
.dbx-search { padding: 10px; border-bottom: 1px solid var(--color-border-subtle); }
.dbx-tree { flex: 1 1 auto; overflow-y: auto; padding: 6px; min-height: 0; }
.dbx-node { display: flex; align-items: center; gap: 6px; height: 28px; padding: 0 8px; border-radius: 6px; font-size: .8rem;
  color: var(--color-text-secondary); cursor: pointer; white-space: nowrap; min-width: 0; }
.dbx-node:hover { background: color-mix(in srgb, var(--color-primary) 7%, transparent); color: var(--color-text-primary); }
.dbx-node.is-on { background: color-mix(in srgb, var(--color-primary) 16%, transparent); color: var(--color-text-primary); font-weight: 600; }
.dbx-node .itg-icon { font-size: 16px; color: var(--color-text-muted); }
.dbx-node .chev { width: 16px; flex: 0 0 auto; border-radius: 4px; }
.dbx-node .chev:hover { color: var(--color-text-primary); }
.dbx-node .fold { color: var(--color-warning); }
.dbx-node .leaf { color: var(--color-info); }
.dbx-node .nm { min-width: 0; overflow: hidden; text-overflow: ellipsis; color: inherit; }
.dbx-node .n { margin-left: auto; padding-left: 8px; font-size: .66rem; color: var(--color-text-muted); }
.dbx-node.is-more { font-size: .74rem; font-weight: 600; color: color-mix(in srgb, var(--color-primary) 60%, var(--color-text-primary)); }
.dbx-tree-note { padding: 14px 10px; font-size: .76rem; text-align: center; color: var(--color-text-muted); }
.dbx-side-foot { padding: 7px 12px; font-size: .7rem; color: var(--color-text-muted); border-top: 1px solid var(--color-border-subtle); }
.dbx-content { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.dbx-crumbs { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; padding: 8px 14px; font-size: .78rem; min-height: 37px;
  border-bottom: 1px solid var(--color-border-subtle); color: var(--color-text-muted); }
.dbx-crumbs .itg-icon { font-size: 16px; color: var(--color-text-muted); }
.dbx-crumb { color: color-mix(in srgb, var(--color-primary) 60%, var(--color-text-primary)); font-weight: 600; cursor: pointer; }
.dbx-crumb:hover { text-decoration: underline; }
.dbx-crumb-sep { color: var(--color-text-muted); }
.dbx-crumb-cur { color: var(--color-text-primary); font-weight: 650; }
.dbx-body { flex: 1 1 auto; overflow-y: auto; padding: 14px; display: flex; flex-direction: column; gap: 12px; min-height: 0; }
.dbx-item { display: flex; align-items: flex-start; gap: 12px; }
.dbx-item-name { font-size: 1.05rem; font-weight: 700; color: var(--color-text-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dbx-item-path { display: flex; align-items: center; gap: 4px; min-width: 0; }
.dbx-path-text { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .76rem; color: var(--color-text-muted);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dbx-item-meta { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.dbx-chip { display: inline-flex; align-items: center; height: 20px; padding: 0 8px; border-radius: 999px; font-size: .66rem; font-weight: 650;
  color: var(--color-text-secondary); background: var(--color-bg-surface); border: 1px solid var(--color-border-subtle); }
.dbx-editor { border: 1px solid var(--color-border-subtle); border-radius: 10px; overflow: hidden; background: var(--color-bg-surface);
  display: flex; flex-direction: column; flex: 1 1 auto; min-height: 420px; }
.dbx-editor-bar { display: flex; align-items: center; gap: 8px; padding: 6px 8px 6px 12px; border-bottom: 1px solid var(--color-border-subtle);
  font-size: .76rem; color: var(--color-text-secondary); }
.dbx-editor-bar .q-btn { min-height: 26px; font-size: .74rem; }
.dbx-bar-label { font-size: .76rem; font-weight: 650; color: var(--color-text-primary); }
.dbx-valid { display: inline-flex; align-items: center; gap: 4px; font-size: .72rem; font-weight: 650; color: var(--color-success);
  min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dbx-valid .itg-icon { font-size: 14px; color: inherit; }
.dbx-valid.is-bad { color: var(--color-error); }
.dbx-valid span { color: inherit; }
.dbx-cm { flex: 1 1 auto; min-height: 0; }
.dbx-cm .cm-editor { height: 100%; font-size: 13px; background: var(--color-bg-base); }
.dbx-cm .cm-gutters { background: var(--color-bg-surface); border-right: 1px solid var(--color-border-subtle); color: var(--color-text-muted); }
.dbx-cm.is-small { flex: none; height: 120px; border: 1px solid var(--color-border-subtle); border-radius: 8px; overflow: hidden; }
.dbx-editor-foot { display: flex; align-items: center; gap: 10px; padding: 8px 12px; border-top: 1px solid var(--color-border-subtle); }
.dbx-editor-foot .q-btn { min-height: 30px; font-size: .78rem; }
.dbx-kbd { font-size: .7rem; color: var(--color-text-muted); }
.dbx-kbd kbd { font-family: inherit; padding: 1px 5px; border-radius: 4px; color: var(--color-text-secondary);
  border: 1px solid var(--color-border-default); background: var(--color-bg-base); }
.dbx-del.q-btn, .dbx-del.q-btn .q-icon, .dbx-del.q-btn span { color: var(--color-error); }
.dbx-empty { flex: 1 1 auto; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; padding: 40px 16px; }
.dbx-empty .itg-icon { font-size: 44px; color: var(--color-text-muted); opacity: .6; }
.dbx-empty-title { font-size: .98rem; font-weight: 650; color: var(--color-text-secondary); }
.dbx-empty-sub { font-size: .76rem; color: var(--color-text-muted); }
"""

_STYLE_ID = "mycelian-integrations"


def inject_integration_styles() -> None:
    from ...help_system.help_render import inject_page_stylesheet, promote_color_importance, scope_selectors

    inject_page_stylesheet(_STYLE_ID, promote_color_importance(scope_selectors(INTEGRATION_CSS, ".itg")))


esc = _shared_esc  # one escape helper app-wide (modules/ui_kit.py)


def icon_html(name: str) -> str:
    return f'<span class="itg-icon">{esc(name)}</span>'


def brand_svg(key: str) -> str:
    svg = re.sub(r'width="[^"]+" height="[^"]+"', "", SERVICE_BRAND_SVG.get(key, ""), count=1)
    # The OBS mark is near-black: draw it in the text color so it shows on dark themes.
    if key == "obs":
        return svg.replace('fill="#302E31"', 'fill="currentColor"').replace(OBS_HALO_ATTRS, "")
    return svg


def pill_html(kind: str, text: str, icon: Optional[str] = None) -> str:
    """kind: ok | warn | error | busy | off | edit."""
    inner = icon_html(icon) if icon else '<span class="dot"></span>'
    return f'<span class="itg-pill is-{esc(kind)}">{inner}{esc(text)}</span>'


def open_url(url: str) -> None:
    """Open in the system browser, not inside the app window."""
    if url:
        webbrowser.open(url, new=2)


def link(label: str, url: str) -> Any:
    """Inline text link that opens the system browser."""
    el = ui.label(label).classes("itg-link")
    clickable(el).on("click", lambda _e, u=url: open_url(u))
    return el


def copy_to_clipboard(text: str, what: str = "Copied") -> None:
    from ...notification_engine import copy_text_to_clipboard, notify

    if copy_text_to_clipboard(text or ""):
        notify("", type="success", source="app", title=what)
    else:
        ui.run_javascript("navigator.clipboard.writeText(" + _js_string(text or "") + ")")
        notify("", type="success", source="app", title=what)


def _js_string(text: str) -> str:
    import json

    return json.dumps(text)


class IntegrationPage:
    """Header + two-column body for one integration tab.

    ``is_dirty`` is polled to show the "Unsaved changes" tag and enable Discard, so tabs
    only need to keep their own dirty flag up to date. Pages with nothing to save leave
    out ``on_save`` (no Save / Discard buttons, no poll).
    """

    def __init__(
        self,
        parent: Any,
        key: str,
        title: str,
        subtitle: str,
        *,
        on_save: Optional[Callable[[], Any]] = None,
        on_discard: Optional[Callable[[], Any]] = None,
        is_dirty: Callable[[], bool] = lambda: False,
        help_topic: str = "",
        help_tooltip: str = "",
        icon: str = "",
    ) -> None:
        """``key`` picks the brand mark and colour; pass ``icon`` (a Material icon) for pages
        without a brand (Game Hooks, Database)."""
        inject_integration_styles()
        self._is_dirty = is_dirty
        self._last_dirty: Optional[bool] = None
        self._status_html = ""
        self._dirty_tag: Any = None
        self.discard_button: Any = None
        self.save_button: Any = None
        self._timer: Any = None
        self._extra_timers: List[Any] = []
        with parent:
            self.root = ui.element("div").classes("itg").style(f"--brand:{BRAND_COLORS.get(key, 'var(--color-primary)')}")
            with self.root:
                with ui.element("div").classes("itg-shell"):
                    # Pages can add their own buttons at the end: ``with page.head:``.
                    self.head = ui.element("div").classes("itg-head")
                    with self.head:
                        mark = (
                            f'<span class="itg-tile">{icon_html(icon)}</span>'
                            if icon
                            else f'<span class="itg-brand">{brand_svg(key)}</span>'
                        )
                        ui.html(
                            f'{mark}'
                            f'<span><div class="itg-title-name">{esc(title)}</div>'
                            f'<div class="itg-title-sub">{esc(subtitle)}</div></span>',
                            sanitize=False,
                        ).classes("itg-title")
                        self._pills = ui.html("", sanitize=False).classes("itg-pills")
                        if on_save is not None:
                            self._dirty_tag = ui.html("", sanitize=False)
                        ui.element("div").classes("itg-spacer")
                        if help_topic:
                            from ...help_system.contextual_help import help_button

                            help_button(topic_id=help_topic, tooltip=help_tooltip or f"{title} setup help", size="sm")
                        if on_save is not None:
                            self.discard_button = outline_button("Discard", on_discard).props("dense").classes("px-3")
                            self.save_button = primary_button("Save", on_save, icon="check").props("dense").classes("px-4")
                    self.body = ui.element("div").classes("itg-body")
            if on_save is not None:
                self._timer = ui.timer(0.5, self.refresh_dirty)
        self.refresh_dirty()

    def column(self) -> Any:
        with self.body:
            return ui.element("div").classes("itg-col")

    def wide(self, *, top: bool = False) -> Any:
        with self.body:
            return ui.element("div").classes("itg-wide" + (" is-top" if top else ""))

    def set_status(self, pills: Sequence[Tuple[str, str]]) -> None:
        """Connection pills in the header: [(kind, text), ...]."""
        content = "".join(pill_html(kind, text) for kind, text in pills)
        if content != self._status_html:
            self._status_html = content
            self._pills.set_content(content)

    def refresh_dirty(self) -> None:
        if self._dirty_tag is None:
            return
        try:
            dirty = bool(self._is_dirty())
        except Exception:
            dirty = False
        if dirty == self._last_dirty:
            return
        self._last_dirty = dirty
        self._dirty_tag.set_content(pill_html("edit", "Unsaved changes", "edit") if dirty else "")
        if dirty:
            self.discard_button.props(remove="disable")
        else:
            self.discard_button.props("disable")

    def set_active(self, active: bool) -> None:
        """Pause the dirty poll (and timers added with ``add_timer``) while the tab is hidden."""
        if self._timer is not None:
            self._timer.active = active
        for timer in self._extra_timers:
            timer.active = active

    def add_timer(self, timer: Any) -> None:
        """A timer that should run only while this page is showing."""
        self._extra_timers.append(timer)


def tool_row(icon: str, title: str, sub: str) -> Any:
    """An action line (icon, title, description); returns the container for its button(s)."""
    with ui.element("div").classes("itg-tool"):
        ui.html(f'<span class="itg-tool-icon">{icon_html(icon)}</span>', sanitize=False)
        ui.html(f'<div class="itg-tool-title">{esc(title)}</div><div class="itg-tool-sub">{esc(sub)}</div>', sanitize=False).classes(
            "itg-tool-text"
        )
        return ui.element("div").classes("flex items-center gap-2")


def section(icon: str, title: str, right: str = "") -> Any:
    """A titled block in a column. ``right``: small HTML shown at the end of the heading."""
    sec = ui.element("div").classes("itg-sec")
    with sec:
        head = f'{icon_html(icon)}{esc(title)}'
        if right:
            head += f'<span class="itg-sec-right">{right}</span>'
        ui.html(head, sanitize=False).classes("itg-sec-head")
    return sec


def button_row() -> Any:
    """Buttons of a section, in a row with room above and below."""
    return ui.element("div").classes("itg-btns")


class AccountCard:
    """Who is connected, its state, actions, details and folded credentials.

    Build order inside the card: top row (avatar, name, state, ``actions``), details
    (``set_meta``), then anything added with ``extra()`` or ``credentials()``.
    """

    def __init__(self, key: str, kicker: str) -> None:
        self.key = key
        self.kicker = kicker
        self._top = ""
        self._meta_content = ""
        self.card = ui.element("div").classes("itg-acct")
        with self.card:
            with ui.element("div").classes("itg-acct-top"):
                self._who = ui.html("", sanitize=False).classes("itg-acct-who")
                self.actions = ui.element("div").classes("itg-acct-actions")
            self._meta = ui.html("", sanitize=False).classes("w-full")
            self._meta.set_visibility(False)
        self.set("", "off", "")

    def set(
        self,
        name: str,
        state_kind: str,
        state_text: str,
        *,
        initial: Optional[str] = None,
        icon: Optional[str] = None,
        photo_url: Optional[str] = None,
    ) -> None:
        """``initial``: a letter for the avatar; ``icon``: a Material icon tile instead (pages
        without a brand); neither shows the muted brand mark. ``photo_url``: the account's
        profile picture, drawn over the letter (which stays if the picture can't load)."""
        photo = str(photo_url or "").strip()
        if photo and not photo.startswith("https://"):
            photo = ""
        if icon:
            ava = f'<span class="itg-tile itg-acct-tile">{icon_html(icon)}</span>'
        elif photo:
            # Not loading="lazy": WebKit may never start a lazy image added to an open page.
            ava = (
                f'<div class="itg-ava has-photo">{esc((initial or name or "?")[:1].upper())}'
                f'<img src="{esc(photo)}" alt="" referrerpolicy="no-referrer" '
                'onerror="this.remove()"></div>'
            )
        elif initial:
            ava = f'<div class="itg-ava">{esc(initial[:1].upper())}</div>'
        else:
            ava = f'<div class="itg-ava is-empty">{brand_svg(self.key)}</div>'
        content = (
            f'{ava}<div style="min-width:0"><div class="itg-acct-kicker">{esc(self.kicker)}</div>'
            f'<div class="itg-acct-name">{esc(name)}</div>'
            f'<div class="itg-acct-state is-{esc(state_kind)}"><span class="dot"></span><span>{esc(state_text)}</span></div></div>'
        )
        if content != self._top:
            self._top = content
            self._who.set_content(content)

    def set_meta(self, rows: Iterable[Tuple[str, ...]]) -> None:
        """Detail cells: (label, value, sub-line, value class ok|warn|error|"") and an optional
        fifth item, a profile picture URL shown small before the value."""

        def cell(k: str, v: str, s: str, c: str, photo: Optional[str] = None) -> str:
            photo = str(photo or "").strip()
            img = (
                f'<img class="itg-meta-ava" src="{esc(photo)}" alt="" referrerpolicy="no-referrer" onerror="this.remove()">'
                if photo.startswith("https://")
                else ""
            )
            return (
                f'<div><div class="k">{esc(k)}</div><div class="v {esc(c)}">{img}{esc(v)}</div>'
                + (f'<div class="s">{esc(s)}</div>' if s else "")
                + "</div>"
            )

        cells = "".join(cell(*row) for row in rows)
        content = f'<div class="itg-meta">{cells}</div>' if cells else ""
        if content != self._meta_content:
            self._meta_content = content
            self._meta.set_content(content)
            self._meta.set_visibility(bool(cells))

    def extra(self) -> Any:
        """A padded strip under the details (e.g. now playing, invite link)."""
        with self.card:
            return ui.element("div").classes("itg-extra")

    def credentials(self, title: str, *, opened: bool = False) -> "CredentialsFold":
        with self.card:
            return CredentialsFold(title, opened=opened)


class CredentialsFold:
    """Collapsible credentials area with a Saved / Needed to connect tag. Other ``icon``: any folded part of a page."""

    def __init__(self, title: str, *, opened: bool = False, icon: str = "vpn_key") -> None:
        self.title = title
        self.icon = icon
        self._tag_state: Optional[bool] = None
        self.expansion = ui.expansion(value=opened).classes("itg-fold").props("dense")
        with self.expansion.add_slot("header"):
            self._head = ui.html("", sanitize=False).classes("itg-fold-head")
        with self.expansion:
            self.body = ui.element("div").classes("itg-fold-body")
        self.set_saved(None)

    def set_saved(self, saved: Optional[bool], missing_text: str = "Needed to connect") -> None:
        tag = ""
        if saved is True:
            tag = f'<span class="itg-fold-tag">{icon_html("check_circle")}Saved</span>'
        elif saved is False:
            tag = f'<span class="itg-fold-tag is-missing">{icon_html("error_outline")}{esc(missing_text)}</span>'
        self._head.set_content(f'{icon_html(self.icon)}<span class="itg-fold-title">{esc(self.title)}</span>{tag}')

    def open(self) -> None:
        self.expansion.value = True


def page_dialog(title: str, subtitle: str, *, icon: str, width: int, help_topic: str = "", help_tooltip: str = "",
                beside: bool = False) -> Tuple[Any, IntegrationPage]:
    """A window that looks like one of these pages. Returns (dialog, page); call ``dialog.open()`` when it is filled.

    ``beside``: docked at the right without blocking the app behind it.
    """
    with context.client.layout:
        dialog = ui.dialog()
        if beside:
            dialog.props("seamless position=right")
        with dialog:
            # Inline, because this box is outside ``.itg`` and has to beat Quasar's and the app's dialog styles.
            holder = ui.element("div").classes("itg-window").style(
                f"width: {width}px; max-width: calc(100vw - 48px); border: none !important; border-radius: 12px !important; "
                "background: transparent !important; box-shadow: 0 12px 40px rgba(0, 0, 0, .45) !important"
                + ("; margin-right: 16px" if beside else "")
            )
    page = IntegrationPage(holder, "", title, subtitle, icon=icon, help_topic=help_topic, help_tooltip=help_tooltip)
    page.root.classes("is-window")
    with page.head:
        ui.button(icon="close", on_click=dialog.close).props("flat round dense size=sm").props(icon_label("Close")).classes("itg-ibtn")
    dialog.on("hide", dialog.delete)
    return dialog, page


def row_text_html(title: str, sub: str) -> str:
    return f'<div class="itg-row-title">{esc(title)}</div><div class="itg-row-sub">{esc(sub)}</div>'


def form_panel(title: str) -> Any:
    """A boxed form that opens inside a page (used instead of a dialog)."""
    box = ui.element("div").classes("itg-detail itg-form")
    with box:
        ui.html(esc(title), sanitize=False).classes("itg-sec-head")
    return box


def reveal(element: Any) -> None:
    """Scroll just far enough to show ``element``, once the browser has drawn it."""
    element.client.run_javascript(
        f"setTimeout(() => document.getElementById('{element.html_id}')?.scrollIntoView("
        "{block: 'nearest', behavior: 'smooth'}), 80)"
    )


def fields(one: bool = False) -> Any:
    return ui.element("div").classes("itg-fields" + (" is-one" if one else ""))


def field_label(label: str, tip: str = "") -> Any:
    el = ui.html(f'{esc(label)}{icon_html("help_outline") if tip else ""}', sanitize=False).classes("itg-field-label")
    if tip:
        el.tooltip(tip)
    return el


def field(
    label: str,
    *,
    value: Any = "",
    tip: str = "",
    password: bool = False,
    placeholder: str = "",
    readonly: bool = False,
    on_change: Optional[Callable[[Any], Any]] = None,
) -> Any:
    """Label above an outlined input. Only secrets should use ``password``."""
    with ui.element("div").style("min-width:0"):
        field_label(label, tip)
        inp = ui.input(
            value="" if value is None else str(value),
            placeholder=placeholder,
            password=password,
            password_toggle_button=password,
        ).props("outlined dense" + (" readonly" if readonly else "")).classes("w-full")
        if on_change is not None:
            inp.on_value_change(on_change)
    return inp


def row(title: str, sub: str = "") -> Tuple[Any, Any]:
    """One settings line. Returns (row, control container): ``with ctrl: ui.switch(...)``."""
    r = ui.element("div").classes("itg-row")
    with r:
        text = f'<div class="itg-row-title">{esc(title)}</div>'
        if sub:
            text += f'<div class="itg-row-sub">{esc(sub)}</div>'
        ui.html(text, sanitize=False).classes("itg-row-text")
        ctrl = ui.element("div").classes("itg-row-ctrl")
    return r, ctrl


def switch_row(title: str, sub: str, value: bool, on_change: Callable[[bool], Any], *, tooltip: str = "") -> Any:
    """A row with a switch on the right. Returns the switch."""
    _r, ctrl = row(title, sub)
    with ctrl:
        sw = ui.switch(value=bool(value)).props("dense")
        sw.on_value_change(lambda e: on_change(bool(e.value)))
        if tooltip:
            sw.tooltip(tooltip)
    return sw


def steps_html(items: Iterable[Tuple[str, bool]]) -> str:
    """Numbered steps; text may contain <b>. A True flag shows a tick (only when Mycelian can tell)."""
    return '<div class="itg-steps">' + "".join(
        f'<div class="itg-step{" is-done" if done else ""}"><span>{text}</span></div>' for text, done in items
    ) + "</div>"


def steps(items: Iterable[Tuple[str, bool]]) -> Any:
    return ui.html(steps_html(items), sanitize=False).classes("w-full")


def clear_credentials_button(service: str, page: Any, on_cleared: Optional[Callable[[], Any]] = None) -> Any:
    """A key-off icon button that asks, then clears one integration's saved credentials
    (``modules.credentials_reset``) and disconnects it. ``on_cleared`` runs afterwards on the UI
    (reload the tab's fields from state)."""
    from ...credentials_reset import SERVICES

    info = SERVICES[service]

    def open_dialog() -> None:
        parent = getattr(page, "root", None)
        with (parent if parent is not None else ui.element("div")):
            with ui.dialog() as dialog, ui.card().classes("itg-dialog is-danger"):
                ui.html(f'{icon_html("key_off")}Clear the saved {esc(info.label)} credentials?',
                        sanitize=False).classes("itg-dialog-title")
                ui.label(
                    f"This removes {info.what} from Mycelian and disconnects {info.label}. "
                    f"{info.kept[0].upper() + info.kept[1:]} stay. To reconnect, sign in or paste them again."
                ).classes("itg-dialog-sub")

                async def confirm() -> None:
                    from nicegui import run

                    from ...credentials_reset import clear_and_notify

                    dialog.close()
                    await run.io_bound(clear_and_notify, service)
                    if on_cleared is not None:
                        try:
                            on_cleared()
                        except Exception:
                            logger.debug("Refresh after clearing %s credentials failed", service, exc_info=True)

                with ui.element("div").classes("itg-actions-end"):
                    outline_button("Cancel", dialog.close)
                    ui.button("Clear credentials", icon="key_off", on_click=confirm).props(
                        "unelevated no-caps color=negative"
                    )
        dialog.open()

    return (
        ui.button(icon="key_off", on_click=open_dialog)
        .props(f'flat round dense aria-label="Clear saved {esc(info.label)} credentials"')
        .classes("itg-ibtn")
        .tooltip("Clear saved credentials")
    )


USAGE_WARN_PERCENT = 80.0


def usage_html(platforms: Sequence[str]) -> str:
    """'API use: 41% of the estimated limit (…)' per platform (see modules.api_usage), styled like
    ``hint``; turns into a warning from ``USAGE_WARN_PERCENT``. Hovering says where each limit
    comes from (or that the platform doesn't publish one)."""
    from ...api_usage import limit_note, summary_text, usage

    lines, warn, notes = [], False, []
    for platform in platforms:
        text = esc(summary_text(platform))
        lines.append(f"<b>{esc(platform)}</b> {text}" if len(platforms) > 1 else text)
        warn = warn or usage(platform)["percent"] >= USAGE_WARN_PERCENT
        note = limit_note(platform)
        if note:
            notes.append(note)
    body = "<br>".join(lines) if len(lines) > 1 else (lines[0] if lines else "")
    title = esc(" ".join(notes))
    cls = "itg-hint is-warn" if warn else "itg-hint"
    icon = icon_html("warning" if warn else "speed")
    return f'<div class="{cls}" title="{title}">{icon}<span>API use: {"<br>" if len(lines) > 1 else ""}{body}</span></div>'


USAGE_RANGES = {"1h": "1 hour", "24h": "24 hours", "7d": "7 days"}


class UsageRow:
    """API use for one or more platforms: a muted line (share of the limit, or plain counts) and a
    graph with a 1 hour / 24 hours / 7 days switch. History comes from ``data/api_usage.db``, so
    it survives restarts. Refreshes itself every ``refresh_sec``; pass the tab's ``page`` so the
    refresh pauses while the tab is hidden."""

    def __init__(self, platforms: Sequence[str], *, chart: bool = True, page: Any = None,
                 refresh_sec: float = 5.0) -> None:
        self.platforms = tuple(platforms)
        self.span = "1h"
        self._html = usage_html(self.platforms)
        self.element = ui.html(self._html, sanitize=False).classes("w-full")
        self.chart: Any = None
        self.range: Any = None
        self._chart_sig: Any = None
        self._last_refresh = 0.0
        if chart:
            names = " and ".join(self.platforms)
            with ui.element("div").classes("itg-usage-head"):
                self.range = (
                    ui.toggle(USAGE_RANGES, value=self.span, on_change=lambda e: self.set_span(e.value))
                    .props("dense no-caps unelevated size=sm toggle-color=primary")
                    .classes("itg-usage-range")
                )
            self.chart = (
                ui.echart(self._chart_options())
                .classes("itg-usage-chart w-full")
                .style("height: 150px")
                .props(f'role=img aria-label="{esc(names)} API use"')
            )
        self._timer = ui.timer(refresh_sec, self.refresh)
        if page is not None and hasattr(page, "add_timer"):
            page.add_timer(self._timer)

    def set_span(self, span: Any) -> None:
        span = str(span or "1h")
        if span not in USAGE_RANGES or span == self.span:
            return
        self.span = span
        self._chart_sig = None
        self.refresh(force=True)

    def _chart_options(self) -> Dict[str, Any]:
        from ...api_usage import series
        from .api_usage_chart import usage_chart
        from .statistics_charts import chart_colors

        data = series(self.platforms, span=self.span)
        self._chart_sig = (self.span, data["labels"][-1],
                           tuple(tuple(data["count"][p] or ()) for p in self.platforms),
                           tuple(tuple(data["limited"][p]) for p in self.platforms))
        return usage_chart(data, self.platforms, chart_colors())

    # The tab's status tick and this row's own timer both refresh; the second call within
    # this gap would rebuild the same series (up to 7 days of minute buckets) for nothing.
    _MIN_REFRESH_GAP_SEC = 2.0

    def refresh(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_refresh < self._MIN_REFRESH_GAP_SEC:
            return
        self._last_refresh = now
        html = usage_html(self.platforms)
        if html != self._html:
            self._html = html
            self.element.set_content(html)
        if self.chart is not None:
            sig = self._chart_sig
            options = self._chart_options()
            if self._chart_sig != sig:  # new requests, a new minute or another range: redraw (one push)
                self.chart._props["options"] = options


def hint(text: str, icon: str = "info", *, link_label: str = "", url: str = "", warn: bool = False) -> Any:
    """Muted note with an icon; optional trailing link to an external page."""
    box = ui.element("div").classes("itg-hint" + (" is-warn" if warn else ""))
    with box:
        ui.html(icon_html(icon), sanitize=False)
        with ui.element("span"):
            ui.html(text, sanitize=False).classes("inline")
            if link_label and url:
                ui.html("&nbsp;", sanitize=False).classes("inline")
                link(link_label, url).classes("inline")
    return box


class CopyRow:
    """Label + monospace value + copy button (redirect URIs, invite links)."""

    def __init__(self, label: str, value: str = "", *, copied: str = "Copied", empty: str = "", extra: Callable[[], Any] = None) -> None:
        self._value = value or ""
        self._empty = empty
        self._copied = copied
        with ui.element("div").classes("itg-copy"):
            ui.label(label).classes("itg-copy-k")
            self._label = ui.label("").classes("itg-copy-v")
            self.button = (
                ui.button(icon="content_copy", on_click=self._copy)
                .props("flat round dense size=sm")
                .classes("itg-ibtn")
                .tooltip("Copy")
            )
            if extra is not None:
                extra()
        self.set(self._value)

    def set(self, value: str) -> None:
        self._value = value or ""
        self._label.set_text(self._value or self._empty)
        if self._value:
            self._label.classes(remove="is-empty")
            self.button.props(remove="disable")
        else:
            self._label.classes(add="is-empty")
            self.button.props("disable")

    def _copy(self) -> None:
        if self._value:
            copy_to_clipboard(self._value, self._copied)


def list_box(*, scroll: bool = False) -> Any:
    return ui.element("div").classes("itg-list" + (" is-scroll" if scroll else ""))


def list_item(
    icon: str,
    main: str,
    muted: str = "",
    *,
    on_remove: Optional[Callable[[], Any]] = None,
    remove_tip: str = "Remove",
    on_click: Optional[Callable[[], Any]] = None,
    active: bool = False,
) -> Any:
    cls = "itg-li" + (" is-click" if on_click else "") + (" is-active" if active else "")
    li = ui.element("div").classes(cls)
    with li:
        ui.html(icon_html(icon), sanitize=False).classes("itg-li-icon")
        ui.label(main).classes("itg-li-main").tooltip(main) if len(main) > 48 else ui.label(main).classes("itg-li-main")
        if muted:
            ui.label(muted).classes("itg-li-muted")
        if on_remove is not None:
            btn = ui.button(icon="close").props("flat round dense size=sm").classes("itg-ibtn").tooltip(remove_tip)
            btn.on("click.stop", lambda _e: on_remove())
    if on_click is not None:
        clickable(li).on("click", lambda _e: on_click())
    return li


def list_empty(text: str) -> Any:
    return ui.label(text).classes("itg-empty")


def list_foot(text: str) -> Any:
    return ui.label(text).classes("itg-list-foot")


def tokens(names: Sequence[str], on_click: Callable[[str], Any]) -> Any:
    """Clickable placeholder chips ({platform}, {url}...)."""
    box = ui.element("div").classes("itg-tokens")
    with box:
        for name in names:
            t = ui.label(name).classes("itg-token").tooltip("Insert")
            clickable(t).on("click", lambda _e, n=name: on_click(n))
    return box


def banner() -> Any:
    """Warning strip across the top of the body; fill with ``set_content`` and toggle visibility."""
    el = ui.html("", sanitize=False).classes("itg-banner")
    el.set_visibility(False)
    return el


def banner_html(title: str, text: str) -> str:
    return f'{icon_html("warning_amber")}<div><b>{esc(title)}</b> {esc(text)}</div>'


def media_html(icon: str, title: str, sub: str = "", *, muted: bool = False) -> str:
    """Artwork tile + title + sub-line (e.g. the current track in ``AccountCard.extra()``)."""
    text = f'<div class="itg-media-title">{esc(title)}</div>'
    if sub:
        text += f'<div class="itg-media-sub">{esc(sub)}</div>'
    return (
        f'<div class="itg-media{" is-muted" if muted else ""}"><div class="itg-media-art">{icon_html(icon)}</div>'
        f'<div class="itg-media-text">{text}</div></div>'
    )


def set_connect_style(btn: Any, connected: bool, *, connect: str = "Connect", reconnect: str = "Reconnect") -> None:
    """Primary "Connect" while not connected, outline "Reconnect" once connected.

    For a button made with ``primary_button``; only the label and the outline prop change.
    """
    label = reconnect if connected else connect
    if getattr(btn, "_itg_connected", None) == connected and btn.text == label:
        return
    btn._itg_connected = connected
    btn.set_text(label)
    if connected:
        btn.props("outline")
    else:
        btn.props(remove="outline")


def initial_of(name: str) -> Optional[str]:
    for ch in str(name or ""):
        if ch.isalnum():
            return ch.upper()
    return None


__all__: List[str] = [
    "AccountCard",
    "BRAND_COLORS",
    "CopyRow",
    "CredentialsFold",
    "IntegrationPage",
    "banner",
    "banner_html",
    "brand_svg",
    "copy_to_clipboard",
    "esc",
    "field",
    "field_label",
    "fields",
    "hint",
    "icon_html",
    "initial_of",
    "inject_integration_styles",
    "link",
    "list_box",
    "list_empty",
    "list_foot",
    "list_item",
    "media_html",
    "open_url",
    "pill_html",
    "row",
    "section",
    "set_connect_style",
    "steps",
    "steps_html",
    "switch_row",
    "tokens",
    "tool_row",
]
