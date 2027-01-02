"""Containers that arrange their blocks: side by side or top to bottom (flexbox).

Works out the CSS the overlay gets. ``stack_layout.js`` is the same code for the editor canvas; a
test compares the two on ``tests/js/fixtures/stack_cases.json``, so change them together.

Settings, all in ``props``:

* container: ``stack`` (``row`` / ``column``; anything else is Free, as containers always were),
  ``stack_gap``, ``stack_padding``, ``stack_align`` (across), ``stack_justify`` (along),
  ``stack_fit`` (the box fits its content), ``stack_max_width``, ``stack_overflow``
  (``wrap`` / ``shrink``), ``stack_anchor_h`` / ``stack_anchor_v`` (the side a fitting box on the
  canvas keeps in place; in a free container the block's own anchor decides);
* block inside: ``stack_place`` (``own``: not arranged; ``fill``: a background as big as the
  container), ``stack_text_fit`` (as wide as its text).

The first block in Layers comes first. Layers lists the front block first and the page has it last,
so every block gets an ``order``, and a ``z-index`` because ``order`` changes what is in front too.
"""

from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

Declarations = List[Tuple[str, str]]

STACK_PROPS = frozenset(
    {
        "stack",
        "stack_gap",
        "stack_padding",
        "stack_align",
        "stack_justify",
        "stack_fit",
        "stack_max_width",
        "stack_overflow",
        "stack_anchor_h",
        "stack_anchor_v",
        "stack_place",
        "stack_text_fit",
    }
)
# The container settings that can be changed in Source Settings.
STACK_EXPORTED = ("stack_gap", "stack_padding")

# Sounds draw nothing and bursts cover an area: they never take a place in the row.
NEVER_ARRANGED = frozenset({"audio", "confetti", "emote_rain"})
# Blocks that can be the background of their container.
BACKDROPS = frozenset({"shape", "gradient", "image", "video"})
# Blocks that can be as wide as their text. A clock or timer changes every second, so it only
# does that when asked: the blocks after it would jump along.
TEXT_FIT = {"text": True, "counter": True, "data_display": True, "clock": False, "timer": False}

DEFAULT_GAP = 8
# Half the width of the strip a box is centered in. Wider than any content.
_REACH = 10000

_FLEX = {"start": "flex-start", "center": "center", "end": "flex-end", "between": "space-between"}
_FACTOR = {"left": 0.0, "top": 0.0, "center": 0.5, "right": 1.0, "bottom": 1.0}

STACK_CSS = """
/* A text with nothing in it takes no room in its row, not even the space around it. */
.spore-element[data-spore-stack-text]:empty { display: none; }
""".strip()

STACK_SCRIPT = '<script src="/assets/default_assets/spore_studio/stack_layout.js"></script>'


def _num(value: Any, default: float, low: float = float("-inf"), high: float = float("inf")) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return max(low, min(high, number))


def _px(number: float) -> str:
    text = f"{number:.2f}".rstrip("0").rstrip(".")
    return ("0" if text in ("-0", "") else text) + "px"


def _props(element: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    props = element.get("props") if isinstance(element, dict) else None
    return props if isinstance(props, dict) else {}


def _type(element: Dict[str, Any]) -> str:
    return str(element.get("type") or "container").lower()


def stack_direction(element: Optional[Dict[str, Any]]) -> str:
    """``row``, ``column``, or ``""`` for everything that arranges nothing."""
    if not isinstance(element, dict) or _type(element) != "container":
        return ""
    value = _props(element).get("stack")
    return value if value in ("row", "column") else ""


def box_fits(element: Optional[Dict[str, Any]]) -> bool:
    """True for a container that is as big as what is in it."""
    return bool(stack_direction(element)) and _props(element).get("stack_fit") is True


def is_arranged(element: Dict[str, Any], parent: Optional[Dict[str, Any]]) -> bool:
    """True when the container decides where this block goes."""
    return (
        bool(stack_direction(parent))
        and _type(element) not in NEVER_ARRANGED
        and _props(element).get("stack_place") not in ("own", "fill")
    )


def fills_box(element: Dict[str, Any], parent: Optional[Dict[str, Any]]) -> bool:
    """True for a background: behind or over the arranged blocks, as big as their container."""
    return (
        bool(stack_direction(parent))
        and _type(element) in BACKDROPS
        and _props(element).get("stack_place") == "fill"
    )


def text_fits(element: Dict[str, Any], parent: Optional[Dict[str, Any]]) -> bool:
    """True when an arranged text is as wide as what it says."""
    default = TEXT_FIT.get(_type(element))
    if default is None or not is_arranged(element, parent):
        return False
    props = _props(element)
    if props.get("scroll") and _type(element) != "text":
        return False  # scrolling text needs a width to scroll in
    wanted = props.get("stack_text_fit")
    return wanted if isinstance(wanted, bool) else default


def shrinks(container: Optional[Dict[str, Any]]) -> bool:
    """True when ``stack_layout.js`` has to make the blocks smaller if they don't fit."""
    props = _props(container)
    if not stack_direction(container) or props.get("stack_overflow") != "shrink":
        return False
    return not box_fits(container) or _num(props.get("stack_max_width"), 0, 0) > 0


def _outside_border(element: Dict[str, Any]) -> float:
    """What a border adds to W and H: nothing for blocks that count it in (``border_inside``)."""
    props = _props(element)
    if element.get("border_inside") is True:
        return 0.0
    if str(props.get("border_style") or "").strip().lower() in ("none", "hidden"):
        return 0.0
    return _num(props.get("border_width"), 0, 0) * 2


def child_slots(container: Dict[str, Any], children: List[Dict[str, Any]]) -> List[Optional[Tuple[int, int]]]:
    """``(order, z-index)`` for each child of an arranging container, in model order."""
    if not stack_direction(container):
        return [None] * len(children)
    arranged = [is_arranged(child, container) for child in children]
    left = sum(arranged)
    out: List[Optional[Tuple[int, int]]] = []
    for z, flows in enumerate(arranged):
        left -= 1 if flows else 0
        out.append((left if flows else 0, z))
    return out


def _axis(
    start: str, end: str, anchor: str, offset: Optional[float], at: float
) -> Declarations:
    """Hold one side (or the middle) of a box in place while its size changes.

    ``offset``: pixels from that side of the container; ``None`` when ``at``, the place itself, counts.
    """
    factor = _FACTOR.get(anchor, 0.0)
    if factor == 0.0:
        return [(start, _px(at if offset is None else offset)), (end, "auto")]
    if factor == 1.0:
        far = f"calc(100% - {_px(at)})" if offset is None else _px(-offset)
        return [(start, "auto"), (end, far)]
    if offset is None:
        sides = [(start, _px(at - _REACH)), (end, f"calc(100% - {_px(at + _REACH)})")]
    else:
        sides = [(start, f"calc(50% + {_px(offset - _REACH)})"), (end, f"calc(50% - {_px(offset + _REACH)})")]
    return sides + [(f"margin-{start}", "auto"), (f"margin-{end}", "auto")]


def _held_in_place(element: Dict[str, Any], parent: Optional[Dict[str, Any]]) -> Declarations:
    """Left / top for a block whose own size, or whose container's size, isn't known beforehand."""
    props = _props(element)
    size = element.get("size") if isinstance(element.get("size"), dict) else {}
    pos = element.get("position") if isinstance(element.get("position"), dict) else {}
    placement = element.get("placement")
    border = _outside_border(element)
    out: Declarations = []
    for start, end, side, axis in (("left", "right", "w", "h"), ("top", "bottom", "h", "v")):
        if parent is not None and isinstance(placement, dict):
            anchor = str(placement.get(f"anchor_{axis}") or start).strip().lower()
            offset = _num(placement.get("offset_x" if axis == "h" else "offset_y"), 0)
            out += _axis(start, end, anchor, offset + border * _FACTOR.get(anchor, 0.0), 0)
        else:
            anchor = str(props.get(f"stack_anchor_{axis}") or start).strip().lower()
            length = _num(size.get(side), 0, 0) + border
            at = _num(pos.get("x" if axis == "h" else "y"), 0) + length * _FACTOR.get(anchor, 0.0)
            out += _axis(start, end, anchor, None, at)
    return out


def stack_space(element: Dict[str, Any], key: str) -> float:
    """``stack_gap`` or ``stack_padding`` in pixels, as used in the CSS and in Source Settings."""
    number = _num(_props(element).get(key), DEFAULT_GAP if key == "stack_gap" else 0, 0, 1000)
    return int(number) if number == int(number) else number


def _gap_var(key: str, eid: str) -> str:
    return f"--spore-{'gap' if key == 'stack_gap' else 'pad'}-{eid}"


def _setting(element: Dict[str, Any], key: str, eid: str, bound: bool) -> str:
    literal = _px(stack_space(element, key))
    return f"var({_gap_var(key, eid)}, {literal})" if bound else literal


def _minus_padding(length: float, pad: str) -> str:
    return _px(length) if pad == "0px" else f"calc({_px(length)} - 2 * {pad})"


def _container_css(
    element: Dict[str, Any], arranged: bool, eid: str, bound: Callable[[str], bool]
) -> Declarations:
    props = _props(element)
    row = stack_direction(element) == "row"
    widest = _num(props.get("stack_max_width"), 0, 0, 7680) if box_fits(element) else 0.0
    # A box with room for everything never has to start a second line.
    wraps = row and props.get("stack_overflow") != "shrink" and (not box_fits(element) or widest > 0 or arranged)
    pad = _setting(element, "stack_padding", eid, bound("stack_padding"))
    align = _FLEX.get(str(props.get("stack_align") or "center"), "center")
    if align == "space-between":
        align = "center"
    justify = _FLEX.get(str(props.get("stack_justify") or "start"), "flex-start")
    out: Declarations = [
        ("display", "flex"),
        ("flex-direction", "row" if row else "column"),
        ("flex-wrap", "wrap" if wraps else "nowrap"),
        ("gap", _setting(element, "stack_gap", eid, bound("stack_gap"))),
        ("align-items", align),
        ("align-content", align),
        ("justify-content", justify),
        ("padding", pad),
        ("isolation", "isolate"),
    ]
    # Padding counts inside W and H. A border_inside block already sizes by its border box.
    inner = (lambda n: _px(n)) if element.get("border_inside") is True else (lambda n: _minus_padding(n, pad))
    if box_fits(element):
        out += [("width", "max-content"), ("height", "max-content")]
        # Inside another row it never gets wider than that one.
        room = "none"
        if arranged:
            room = "100%" if pad == "0px" or element.get("border_inside") is True else f"calc(100% - 2 * {pad})"
        if widest > 0:
            room = f"min({inner(widest)}, {room})" if arranged else inner(widest)
        out.append(("max-width", room))
    else:
        size = element.get("size") if isinstance(element.get("size"), dict) else {}
        out += [("width", inner(_num(size.get("w"), 0, 0))), ("height", inner(_num(size.get("h"), 0, 0)))]
    return out


def stack_css(
    element: Dict[str, Any],
    parent: Optional[Dict[str, Any]],
    slot: Optional[Tuple[int, int]],
    eid: str = "",
    bound: Callable[[str], bool] = lambda key: False,
) -> Declarations:
    """The CSS that arranging adds to a block, written after (so over) its usual style.

    Empty for a block that arranges nothing and isn't arranged: old overlays compile as before.
    ``bound(key)``: the setting follows Source Settings (see :func:`bound_rule`).
    """
    out: Declarations = []
    arranged = is_arranged(element, parent)
    if stack_direction(element):
        out += _container_css(element, arranged, eid, bound)
    if arranged:
        out += [("position", "relative"), ("left", "0px"), ("top", "0px"), ("flex", "none")]
        if text_fits(element, parent):
            out += [("width", "max-content"), ("height", "auto"), ("box-sizing", "border-box")]
            out += [("max-width", "100%"), ("overflow-wrap", "break-word")]
    elif fills_box(element, parent):
        out += [("left", "0px"), ("top", "0px"), ("width", "100%"), ("height", "100%"), ("box-sizing", "border-box")]
    elif box_fits(element) or (box_fits(parent) and _type(element) not in NEVER_ARRANGED):
        out += _held_in_place(element, parent)
    if stack_direction(parent) and slot is not None:
        out += [("order", str(slot[0])), ("z-index", str(slot[1]))]
    return out


def stack_attrs(element: Dict[str, Any], parent: Optional[Dict[str, Any]]) -> str:
    """The attributes ``stack_layout.js`` and ``STACK_CSS`` look for (with a leading space)."""
    out = ""
    direction = stack_direction(element)
    if direction:
        out += f' data-spore-stack="{direction}"'
        if box_fits(element):
            out += ' data-spore-stack-fit="true"'
        if shrinks(element):
            out += ' data-spore-stack-shrink="true"'
    if text_fits(element, parent):
        out += ' data-spore-stack-text="true"'
    return out


def uses_stacks(elements: Iterable[Any]) -> bool:
    """True when any container arranges its blocks."""
    return any(stack_direction(el) for el in elements or [])


def uses_shrinking(elements: Iterable[Any]) -> bool:
    """True when the overlay needs ``stack_layout.js``."""
    return any(shrinks(el) for el in elements or [])


def bound_rule(
    element: Dict[str, Any], eid: str, bound: Callable[[str], bool], jinja: Callable[[str, Any], str]
) -> str:
    """``#eid { ... }`` with the settings that follow Source Settings, or ``""``."""
    if not stack_direction(element):
        return ""
    decls = [
        f"{_gap_var(key, eid)}: {{{{ {jinja(f'{eid}_{key}', stack_space(element, key))} }}}}px"
        for key in STACK_EXPORTED
        if bound(key)
    ]
    return f"#{eid} {{ " + "; ".join(decls) + "; }" if decls else ""
