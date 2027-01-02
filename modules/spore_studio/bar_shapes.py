"""Shapes of the Progress bar block: which way a straight bar fills, and the ring.

A bar without ``bar_shape`` (made before this existed) keeps exactly the page it had. The others get
``data-spore-bar-shape`` and this CSS. The overlay's script writes how full the bar is as the fill's
width and as ``--spore-pct``; the canvas draws the same with ``bar_shapes.js``.
"""

from typing import Any, Dict, Iterable

# right = left to right, left = right to left, up = bottom to top, down = top to bottom.
BAR_SHAPES = ("right", "left", "up", "down", "ring")
DEFAULT_RING_THICKNESS = 16

BAR_SHAPE_CSS = """
@property --spore-ring-pct {
  syntax: "<number>";
  inherits: false;
  initial-value: 0;
}
.spore-progress-bar[data-spore-bar-shape] .spore-progress-fill {
  transition-property: width, height, --spore-ring-pct !important;
}
.spore-progress-bar[data-spore-bar-shape="left"] .spore-progress-fill {
  left: auto;
  right: 0;
}
.spore-progress-bar[data-spore-bar-shape="up"] .spore-progress-fill,
.spore-progress-bar[data-spore-bar-shape="down"] .spore-progress-fill {
  width: 100% !important;
  height: calc(var(--spore-pct, 0) * 1%);
}
.spore-progress-bar[data-spore-bar-shape="up"] .spore-progress-fill {
  top: auto;
  bottom: 0;
}
/* The ring is a circle cut out of the track; the fill is the part of it up to the value. */
.spore-progress-bar[data-spore-bar-shape="ring"] .spore-progress-track {
  border: 0 !important;
  --spore-ring-edge: calc(100% - var(--spore-bar-thickness, 16px));
  -webkit-mask-image: radial-gradient(circle closest-side, transparent calc(var(--spore-ring-edge) - 0.5px), #000 calc(var(--spore-ring-edge) + 0.5px), #000 calc(100% - 1px), transparent 100%);
  mask-image: radial-gradient(circle closest-side, transparent calc(var(--spore-ring-edge) - 0.5px), #000 calc(var(--spore-ring-edge) + 0.5px), #000 calc(100% - 1px), transparent 100%);
}
.spore-progress-bar[data-spore-bar-shape="ring"] .spore-progress-track::after {
  content: "";
  position: absolute;
  inset: 0;
  background: radial-gradient(circle closest-side, transparent var(--spore-ring-edge), var(--spore-bar-line, transparent) var(--spore-ring-edge), var(--spore-bar-line, transparent) calc(var(--spore-ring-edge) + var(--spore-bar-border, 0px)), transparent calc(var(--spore-ring-edge) + var(--spore-bar-border, 0px)), transparent calc(100% - var(--spore-bar-border, 0px)), var(--spore-bar-line, transparent) calc(100% - var(--spore-bar-border, 0px)));
  pointer-events: none;
}
.spore-progress-bar[data-spore-bar-shape="ring"] .spore-progress-fill {
  width: 100% !important;
  border-radius: 0 !important;
  --spore-ring-pct: var(--spore-pct, 0);
  -webkit-mask-image: conic-gradient(#000 calc(var(--spore-ring-pct) * 1%), transparent calc(var(--spore-ring-pct) * 1%));
  mask-image: conic-gradient(#000 calc(var(--spore-ring-pct) * 1%), transparent calc(var(--spore-ring-pct) * 1%));
}
/* The near-goal effects run the way the bar fills. */
.spore-progress-bar[data-spore-bar-shape="left"] .spore-progress-fill::after {
  animation-direction: reverse !important;
}
@keyframes sporeProgressShimmerDown {
  0% { transform: translateY(-100%); }
  100% { transform: translateY(100%); }
}
.spore-progress-bar[data-spore-bar-shape="up"] .spore-progress-near-shimmer::after,
.spore-progress-bar[data-spore-bar-shape="down"] .spore-progress-near-shimmer::after {
  background: linear-gradient(180deg, transparent 0%, rgba(255, 255, 255, 0.45) 50%, transparent 100%);
  animation-name: sporeProgressShimmerDown;
}
@keyframes sporeProgressScrollDown {
  from { background-position: 0 0; }
  to { background-position: 0 14px; }
}
.spore-progress-bar[data-spore-bar-shape="up"] .spore-progress-near-scroll::after,
.spore-progress-bar[data-spore-bar-shape="down"] .spore-progress-near-scroll::after {
  animation-name: sporeProgressScrollDown;
}
.spore-progress-bar[data-spore-bar-shape="up"] .spore-progress-fill::after {
  animation-direction: reverse !important;
}
@keyframes sporeProgressTurn {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}
.spore-progress-bar[data-spore-bar-shape="ring"] .spore-progress-near-shimmer::after {
  background: conic-gradient(transparent 0deg, rgba(255, 255, 255, 0.45) 40deg, transparent 80deg);
  animation-name: sporeProgressTurn;
  animation-duration: 2.2s;
  animation-timing-function: linear;
}
@keyframes sporeProgressTurnStep {
  from { transform: rotate(0deg); }
  to { transform: rotate(20deg); }
}
.spore-progress-bar[data-spore-bar-shape="ring"] .spore-progress-near-scroll::after {
  background: repeating-conic-gradient(transparent 0deg 10deg, rgba(255, 255, 255, 0.22) 10deg 20deg);
  background-size: auto;
  animation-name: sporeProgressTurnStep;
}
""".strip()


def bar_shape(props: Dict[str, Any]) -> str:
    """The bar's shape, or ``""`` for a bar that was never given one (left to right)."""
    value = str((props or {}).get("bar_shape") or "").strip().lower()
    if not value:
        return ""
    return value if value in BAR_SHAPES else "right"


def ring_thickness(props: Dict[str, Any]) -> float:
    """How thick the ring is, in pixels."""
    try:
        number = float((props or {}).get("thickness"))
    except (TypeError, ValueError):
        return DEFAULT_RING_THICKNESS
    if not 1 <= number < float("inf"):
        return DEFAULT_RING_THICKNESS
    number = min(number, 4096)
    return int(number) if number == int(number) else number


def uses_bar_shapes(elements: Iterable[Any]) -> bool:
    """True when any progress bar has a shape of its own."""
    return any(
        isinstance(el, dict)
        and str(el.get("type") or "").lower() == "progress_bar"
        and bar_shape(el.get("props") if isinstance(el.get("props"), dict) else {})
        for el in elements or []
    )
