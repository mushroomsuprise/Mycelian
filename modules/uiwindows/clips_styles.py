# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stylesheet for the Clips window (theme variables only, apart from what lies on top of a video)."""

CLIPS_CSS = """
.clp { padding: 0 14px 14px; }
.clp * { box-sizing: border-box; }
.clp button { font: inherit; }
.clp :is(button, input):focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; }

/* ---- filters ---- */
.clp-tools { position: sticky; top: 0; z-index: 3; padding: 12px 0 10px; background: var(--color-bg-surface); }
.clp-bar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.clp-search { display: flex; align-items: center; gap: 7px; height: 34px; padding: 0 10px; width: 190px; border-radius: 8px;
    border: 1px solid var(--color-border-default); background: var(--color-bg-base); }
.clp-search:focus-within { border-color: var(--color-primary); }
.clp-search .itg-icon { font-size: 17px; color: var(--color-text-muted); }
.clp-search input { min-width: 0; width: 100%; border: 0; outline: none !important; background: transparent; font-size: .8rem; color: var(--color-text-primary); }
.clp-search input::placeholder { color: var(--color-text-muted); }
.clp-pill { display: inline-flex; align-items: center; height: 34px; border-radius: 8px; border: 1px solid var(--color-border-default);
    background: var(--color-bg-elevated); max-width: 100%; }
.clp-pill:hover { border-color: var(--color-primary); }
.clp-pill.is-on { border-color: var(--color-primary); background: color-mix(in srgb, var(--color-primary) 16%, var(--color-bg-elevated)); }
.clp-pill button { display: inline-flex; align-items: center; gap: 6px; height: 100%; padding: 0 10px; border: 0; background: transparent; cursor: pointer;
    font-size: .78rem; white-space: nowrap; border-radius: 8px; color: var(--color-text-secondary); }
.clp-pill button .itg-icon { font-size: 16px; color: var(--color-text-muted); }
.clp-pill .clp-pill-text { display: inline-flex; gap: 6px; align-items: center; }
.clp-pill b { font-weight: 600; max-width: 170px; overflow: hidden; text-overflow: ellipsis; color: var(--color-text-primary); }
.clp-pill .clp-pill-x { padding: 0 8px 0 0; }
.clp-gap { flex: 1 1 auto; }
.clp-count { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 10px; font-size: .78rem; color: var(--color-text-muted); }
.clp-count b { color: var(--color-text-primary); }
.clp-link { display: inline-flex; align-items: center; gap: 4px; padding: 0; border: 0; background: transparent; cursor: pointer; font-size: .78rem; font-weight: 600;
    color: color-mix(in srgb, var(--color-primary) 60%, var(--color-text-primary)); }
.clp-link .itg-icon { font-size: 15px; }

/* ---- clips ---- */
.clp-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(232px, 1fr)); gap: 16px 14px; }
.clp-card { position: relative; min-width: 0; }
.clp-open { display: block; width: 100%; padding: 0; border: 0; background: transparent; text-align: left; cursor: pointer; border-radius: 9px; }
.clp-pic { position: relative; display: block; aspect-ratio: 16 / 9; border-radius: 9px; overflow: hidden; background: #000; }
.clp-pic img { display: block; width: 100%; height: 100%; object-fit: cover; }
.clp-open:hover .clp-pic { box-shadow: 0 0 0 2px var(--color-primary); }
.clp-tag { position: absolute; bottom: 6px; display: inline-flex; align-items: center; gap: 4px; padding: 2px 6px; border-radius: 5px;
    background: rgba(0, 0, 0, .76); font-size: .68rem; font-weight: 600; line-height: 1.4; color: #fff; }
.clp-tag .itg-icon { font-size: 12px; color: #fff; }
.clp-tag.is-left { left: 6px; }
.clp-tag.is-right { right: 6px; }
.clp-new { position: absolute; top: 6px; left: 6px; padding: 2px 7px; border-radius: 5px; background: var(--color-primary); font-size: .66rem; font-weight: 700; color: #fff; }
.clp-hover { position: absolute; inset: 0; margin: auto; width: 46px; height: 46px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
    background: rgba(0, 0, 0, .68); opacity: 0; transition: opacity .12s; }
.clp-hover .itg-icon { font-size: 28px; color: #fff; }
.clp-open:hover .clp-hover, .clp-open:focus-visible .clp-hover { opacity: 1; }
.clp-star { position: absolute; top: 6px; right: 6px; width: 28px; height: 28px; padding: 0; border: 0; border-radius: 50%; display: flex; align-items: center;
    justify-content: center; cursor: pointer; background: rgba(0, 0, 0, .64); opacity: 0; transition: opacity .12s; }
.clp-star .itg-icon { font-size: 17px; color: #fff; }
.clp-star.is-on .itg-icon { color: #ffc94d; }
.clp-card:hover .clp-star, .clp-star.is-on, .clp-star:focus-visible { opacity: 1; }
.clp-title { display: block; margin-top: 7px; font-size: .84rem; font-weight: 650; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--color-text-primary); }
.clp-sub { display: block; font-size: .72rem; line-height: 1.45; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--color-text-muted); }
.clp-more { display: flex; justify-content: center; padding-top: 16px; }
.clp-empty { padding: 44px 20px; text-align: center; font-size: .84rem; color: var(--color-text-secondary); }

/* ---- watching ---- */
.clp-watchhead { display: flex; align-items: center; gap: 12px; padding: 12px 0 10px; font-size: .78rem; color: var(--color-text-muted); }
.clp-watch { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 14px; }
.clp-h { margin-top: 12px; font-size: 1.1rem; font-weight: 700; line-height: 1.3; overflow-wrap: anywhere; color: var(--color-text-primary); }
.clp-meta { display: flex; flex-wrap: wrap; gap: 6px 16px; margin-top: 5px; font-size: .78rem; color: var(--color-text-secondary); }
.clp-meta span { display: inline-flex; align-items: center; gap: 5px; color: var(--color-text-secondary); }
.clp-meta .itg-icon { font-size: 15px; color: var(--color-text-muted); }
.clp-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.clp-side { position: relative; min-height: 220px; }
.clp-sidebox { position: absolute; inset: 0; display: flex; flex-direction: column; overflow: hidden; border: 1px solid var(--color-border-subtle); border-radius: 10px;
    background: var(--color-bg-base); }
.clp-sidehead { display: flex; align-items: center; gap: 6px; flex: 0 0 auto; padding: 9px 12px; border-bottom: 1px solid var(--color-border-subtle); font-size: .84rem; font-weight: 650; }
.clp-sidehead small { font-weight: 400; color: var(--color-text-muted); }
.clp-list { flex: 1 1 auto; min-height: 0; overflow-y: auto; }
.clp-line { display: flex; gap: 10px; width: 100%; padding: 7px 10px 7px 7px; border: 0; border-left: 3px solid transparent; background: transparent; text-align: left; cursor: pointer; }
.clp-line:hover { background: color-mix(in srgb, var(--color-primary) 8%, transparent); }
.clp-line.is-now { background: color-mix(in srgb, var(--color-primary) 15%, transparent); border-left-color: var(--color-primary); }
.clp-line:focus-visible { outline-offset: -2px !important; }
.clp-line .clp-pic { width: 112px; flex: none; align-self: flex-start; border-radius: 7px; }
.clp-line .clp-tag { right: 4px; bottom: 4px; }
.clp-linetext { min-width: 0; }
.clp-line .clp-title { margin-top: 0; font-size: .78rem; line-height: 1.25; white-space: normal; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
@media (max-width: 1000px) {
    .clp-watch { grid-template-columns: minmax(0, 1fr); }
    .clp-side { height: 300px; }
}

/* ---- player ---- */
.clp-player { position: relative; width: 100%; aspect-ratio: 16 / 9; max-height: calc(100vh - 290px); min-height: 180px; border-radius: 10px; overflow: hidden; background: #000; }
.clp-player.is-full { position: fixed; inset: 0; z-index: 9; width: auto; max-height: none; aspect-ratio: auto; border-radius: 0; }
.clp-player.is-quiet { cursor: none; }
.clp-video, .clp-frame, .clp-frame iframe { position: absolute; inset: 0; width: 100%; height: 100%; border: 0; }
.clp-video { object-fit: contain; }
.clp-frame, .clp-player.is-frame .clp-video { display: none; }
.clp-player.is-frame .clp-frame { display: block; height: calc(100% - 46px); }
.clp-controls { position: absolute; left: 0; right: 0; bottom: 0; padding: 40px 14px 6px; background: linear-gradient(transparent, rgba(0, 0, 0, .86)); transition: opacity .2s; }
.clp-buttons { display: flex; align-items: center; gap: 2px; margin-top: 4px; }
.clp-pb { width: 34px; height: 34px; padding: 0; border: 0; border-radius: 6px; display: flex; align-items: center; justify-content: center; background: transparent; cursor: pointer; }
.clp-pb:hover:not(:disabled), .clp-speed:hover { background: rgba(255, 255, 255, .16); }
.clp-pb:disabled { opacity: .35; cursor: default; }
.clp-pb .itg-icon { font-size: 22px; color: #fff; }
.clp-pb-play .itg-icon { font-size: 29px; }
.clp-pb.is-on { background: rgba(255, 255, 255, .26); }
.clp-time { margin-left: 12px; font-size: .78rem; font-variant-numeric: tabular-nums; white-space: nowrap; color: #fff; }
.clp-space { flex: 1 1 auto; }
.clp-speed { height: 24px; min-width: 40px; margin-right: 4px; padding: 0 7px; border: 1px solid rgba(255, 255, 255, .5); border-radius: 5px; background: transparent; cursor: pointer;
    font-size: .72rem !important; font-weight: 600; color: #fff; }
.clp-controls input[type=range] { -webkit-appearance: none; appearance: none; display: block; margin: 0; height: 16px; background: transparent; cursor: pointer; }
.clp-seek { width: 100%; }
.clp-volume { width: 72px; }
.clp-controls input[type=range]::-webkit-slider-runnable-track { height: 5px; border-radius: 3px;
    background: linear-gradient(to right, var(--clp-fill, var(--color-primary)) var(--at, 0%), rgba(255, 255, 255, .32) var(--at, 0%)); }
.clp-controls input[type=range]::-webkit-slider-thumb { -webkit-appearance: none; width: 13px; height: 13px; margin-top: -4px; border-radius: 50%; border: 0; background: #fff; }
.clp-volume { --clp-fill: #fff; }
.clp-player.is-quiet .clp-controls, .clp-player.is-quiet .clp-ptop { opacity: 0; }
.clp-player.is-frame .clp-controls { padding-top: 0; background: #000; opacity: 1; }
.clp-player.is-frame :is(.clp-seek, .clp-pb-play, .clp-pb-mute, .clp-volume, .clp-time, .clp-speed, .clp-pb-repeat, .clp-pb-pip, .clp-ptop) { display: none !important; }
.clp-ptop { display: none; position: absolute; left: 0; right: 0; top: 0; padding: 22px 28px 64px; pointer-events: none; background: linear-gradient(rgba(0, 0, 0, .74), transparent); transition: opacity .2s; }
.clp-player.is-full .clp-ptop { display: block; }
.clp-ptitle { font-size: 1.35rem; font-weight: 700; color: #fff; }
.clp-psub { font-size: .9rem; color: rgba(255, 255, 255, .86); }
.clp-bigplay, .clp-wait { position: absolute; inset: 0; margin: auto; width: 68px; height: 68px; border-radius: 50%; display: none; align-items: center; justify-content: center; }
.clp-bigplay { padding: 0; border: 0; background: rgba(0, 0, 0, .66); cursor: pointer; }
.clp-bigplay .itg-icon { font-size: 42px; color: #fff; }
.clp-player.is-paused:not(.is-busy) .clp-bigplay, .clp-player.is-busy .clp-wait { display: flex; }
.clp-wait { pointer-events: none; }
.clp-wait span { width: 46px; height: 46px; border-radius: 50%; border: 4px solid rgba(255, 255, 255, .28); border-top-color: #fff; animation: clp-turn .9s linear infinite; }
@keyframes clp-turn { to { transform: rotate(360deg); } }
.clp-nextcard { display: none; position: absolute; right: 14px; bottom: 84px; width: 300px; max-width: calc(100% - 28px); gap: 10px; align-items: center; padding: 8px; border-radius: 10px;
    background: rgba(15, 15, 20, .88); }
.clp-player.has-next .clp-nextcard { display: flex; }
.clp-nextcard img { width: 112px; aspect-ratio: 16 / 9; flex: none; border-radius: 6px; object-fit: cover; background: #000; }
.clp-nexttext { min-width: 0; }
.clp-nextcount { font-size: .7rem; color: rgba(255, 255, 255, .78); }
.clp-nexttitle { margin: 1px 0 5px; font-size: .82rem; font-weight: 650; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #fff; }
.clp-nextcancel { padding: 2px 10px; border: 1px solid rgba(255, 255, 255, .5); border-radius: 6px; background: transparent; cursor: pointer; font-size: .72rem !important; color: #fff; }
.clp-nextcancel:hover { background: rgba(255, 255, 255, .16); }
.clp-player.is-full .clp-controls { padding: 70px 28px 16px; }
.clp-player.is-full .clp-pb { width: 44px; height: 44px; }
.clp-player.is-full .clp-pb .itg-icon { font-size: 28px; }
.clp-player.is-full .clp-pb-play .itg-icon { font-size: 38px; }
.clp-player.is-full .clp-time { font-size: .95rem; }
.clp-player.is-full .clp-nextcard { right: 28px; bottom: 124px; width: 380px; }
.clp-player.is-full .clp-nextcard img { width: 150px; }
.clp-player.is-full.is-frame .clp-frame { height: calc(100% - 64px); }
.clp-player.is-full.is-frame .clp-controls { padding: 4px 28px 10px; }

/* ---- on the Twitch page ---- */
.clp-strip { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
.clp-foot { display: flex; align-items: center; gap: 10px; }
.clp-foot > :first-child { flex: 1 1 auto; min-width: 0; }
@media (prefers-reduced-motion: reduce) { .clp-wait span { animation-duration: 3s; } .clp-controls, .clp-ptop { transition: none; } }
"""

# The menus open outside the window's element.
CLIPS_MENU_CSS = """
.clp-menu { width: 280px; max-height: min(420px, 60vh); padding: 8px !important; border-radius: 10px !important; border: 1px solid var(--color-border-default);
    background: var(--color-bg-elevated) !important; }
.clp-menu input { width: 100%; height: 32px; margin-bottom: 6px; padding: 0 10px; border-radius: 7px; border: 1px solid var(--color-border-default);
    background: var(--color-bg-base); font-size: .8rem; color: var(--color-text-primary) !important; }
.clp-menu .clp-opt { display: flex; align-items: center; gap: 9px; width: 100%; padding: 7px 8px; border: 0; border-radius: 7px; background: transparent; text-align: left; cursor: pointer;
    font: inherit; font-size: .8rem; color: var(--color-text-primary) !important; }
.clp-menu .clp-opt:hover, .clp-menu .clp-opt:focus-visible { background: color-mix(in srgb, var(--color-primary) 10%, transparent); outline: none; }
.clp-menu .clp-opt.is-on { background: color-mix(in srgb, var(--color-primary) 16%, transparent); }
.clp-menu .clp-opt > div { display: flex; align-items: center; gap: 9px; width: 100%; min-width: 0; color: inherit !important; }
.clp-menu .clp-opt .material-icons { font-size: 18px; color: var(--color-text-muted) !important; }
.clp-menu .clp-opt.is-on .material-icons { color: var(--color-primary) !important; }
.clp-menu .clp-opt .n { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: inherit !important; }
.clp-menu .clp-opt em { flex: none; font-style: normal; font-size: .74rem; color: var(--color-text-muted) !important; }
.clp-menu .clp-note { padding: 6px 8px; font-size: .76rem; color: var(--color-text-muted) !important; }
"""
