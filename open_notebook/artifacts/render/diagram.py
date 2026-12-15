"""Turn a model-planned node/edge graph into an Excalidraw scene and an SVG.

The model only names nodes and edges; positions are computed here with a
small layered layout so the result is readable and deterministic (the same
plan always gives the same scene, ids, seeds and nonces). The scene opens in
Excalidraw for editing, and ``scene_to_svg`` draws a static preview of any
scene, including one the user edited, so it reads every field defensively and
never emits scripts or external references.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import deque
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

from open_notebook.artifacts.render.infographic import (
    FONT_STACK,
    clean_text,
    escape_xml,
    text_units,
    wrap_text,
)

MAX_NODES = 60
MAX_EDGES = 120
KINDS = ("process", "entity", "decision", "note")

NODE_FONT = 20
LABEL_FONT = 16
TITLE_FONT = 28
LINE_HEIGHT = 1.25
# Excalidraw's hand-drawn font is wider than a system sans; 0.55 em per char
# keeps labels inside their shapes.
CHAR_W = 0.55
WRAP_CHARS = 24
NODE_GAP = 50.0
LAYER_GAP = 110.0
LABELLED_LAYER_GAP = 160.0
ARROW_GAP = 4

UPDATED = 1_700_000_000_000
STROKE = "#1e1e1e"
FILLS = {
    "process": "#a5d8ff",
    "entity": "#b2f2bb",
    "decision": "#ffd8a8",
    "note": "#fff3bf",
}

Box = Tuple[float, float, float, float]


@dataclass
class _Node:
    id: str
    label: str
    kind: str
    lines: List[str]
    width: float
    height: float
    source_id: str
    quote: str


@dataclass
class _Edge:
    src: str
    dst: str
    label: str


# --- input reading -----------------------------------------------------------


def _node_size(lines: List[str], kind: str) -> Tuple[float, float]:
    text_w = max((text_units(line) for line in lines), default=1) * NODE_FONT * CHAR_W
    text_h = max(len(lines), 1) * NODE_FONT * LINE_HEIGHT
    if kind == "decision":
        # Text must fit inside the inscribed rectangle of the diamond.
        return round(max(170.0, text_w * 1.7 + 40)), round(max(110.0, text_h * 2 + 30))
    return round(max(140.0, text_w + 48)), round(max(64.0, text_h + 36))


def _parse(data: Any) -> Tuple[str, str, List[_Node], List[_Edge]]:
    plan: Dict[str, Any] = data if isinstance(data, dict) else {}
    title = clean_text(plan.get("title"), 160)
    direction = (
        "down" if clean_text(plan.get("direction"), 10).lower() == "down" else "right"
    )

    nodes: List[_Node] = []
    seen: Set[str] = set()
    raw_nodes = plan.get("nodes")
    for index, raw in enumerate(raw_nodes if isinstance(raw_nodes, list) else []):
        if len(nodes) >= MAX_NODES:
            break
        if not isinstance(raw, dict):
            continue
        node_id = clean_text(raw.get("id"), 80)
        label = clean_text(raw.get("label"), 140) or node_id
        if not label:
            continue
        if not node_id:
            node_id = f"node-{index + 1}"
            while node_id in seen:
                node_id += "_"
        if node_id in seen:
            continue
        seen.add(node_id)
        kind = clean_text(raw.get("kind"), 20).lower()
        kind = kind if kind in KINDS else "process"
        lines = wrap_text(label, WRAP_CHARS, 6)
        width, height = _node_size(lines, kind)
        nodes.append(
            _Node(
                id=node_id,
                label=label,
                kind=kind,
                lines=lines,
                width=width,
                height=height,
                source_id=clean_text(raw.get("source_id"), 200),
                quote=clean_text(raw.get("quote"), 500),
            )
        )

    edges: List[_Edge] = []
    pairs: Set[Tuple[str, str]] = set()
    raw_edges = plan.get("edges")
    for raw in raw_edges if isinstance(raw_edges, list) else []:
        if len(edges) >= MAX_EDGES:
            break
        if not isinstance(raw, dict):
            continue
        src = clean_text(raw.get("from"), 80)
        dst = clean_text(raw.get("to"), 80)
        # Self-loops and duplicates add clutter, not information.
        if src not in seen or dst not in seen or src == dst or (src, dst) in pairs:
            continue
        pairs.add((src, dst))
        edges.append(_Edge(src=src, dst=dst, label=clean_text(raw.get("label"), 60)))
    return title, direction, nodes, edges


# --- layout ------------------------------------------------------------------


def _back_edges(nodes: List[_Node], edges: List[_Edge]) -> Set[int]:
    """Indices of edges that close a cycle, found by an iterative DFS.

    Starting from nodes without incoming edges makes the edges that point
    "backwards" in the reader's sense the ones that get ignored.
    """
    out: Dict[str, List[int]] = {node.id: [] for node in nodes}
    indegree: Dict[str, int] = {node.id: 0 for node in nodes}
    for i, edge in enumerate(edges):
        out[edge.src].append(i)
        indegree[edge.dst] += 1
    roots = [n.id for n in nodes if indegree[n.id] == 0] + [n.id for n in nodes]
    state: Dict[str, int] = {}
    back: Set[int] = set()
    for root in roots:
        if root in state:
            continue
        state[root] = 1
        stack = [(root, iter(out[root]))]
        while stack:
            node_id, pending = stack[-1]
            edge_index = next(pending, None)
            if edge_index is None:
                state[node_id] = 2
                stack.pop()
                continue
            target = edges[edge_index].dst
            if state.get(target) == 1:
                back.add(edge_index)
            elif target not in state:
                state[target] = 1
                stack.append((target, iter(out[target])))
    return back


def _layout(
    nodes: List[_Node], edges: List[_Edge], direction: str
) -> Tuple[Dict[str, Box], Set[int]]:
    if not nodes:
        return {}, set()
    back = _back_edges(nodes, edges)
    preds: Dict[str, List[str]] = {node.id: [] for node in nodes}
    succs: Dict[str, List[str]] = {node.id: [] for node in nodes}
    for i, edge in enumerate(edges):
        if i not in back:
            preds[edge.dst].append(edge.src)
            succs[edge.src].append(edge.dst)

    # Longest-path layering over the acyclic edges (Kahn order).
    layer: Dict[str, int] = {node.id: 0 for node in nodes}
    remaining = {node_id: len(p) for node_id, p in preds.items()}
    queue = deque(node.id for node in nodes if remaining[node.id] == 0)
    while queue:
        node_id = queue.popleft()
        for target in succs[node_id]:
            layer[target] = max(layer[target], layer[node_id] + 1)
            remaining[target] -= 1
            if remaining[target] == 0:
                queue.append(target)
    # Pull side inputs (sources feeding a deep node) next to their target, so
    # their edges do not cut across the layers in between.
    for node in nodes:
        if not preds[node.id] and succs[node.id]:
            layer[node.id] = max(0, min(layer[t] for t in succs[node.id]) - 1)

    depth = max(layer.values()) + 1
    layers: List[List[str]] = [[] for _ in range(depth)]
    for node in nodes:
        layers[layer[node.id]].append(node.id)

    # Barycenter sweeps: order each layer by the mean centred position of its
    # neighbours in the layers already placed, which removes most crossings.
    def centred() -> Dict[str, float]:
        return {
            node_id: i - (len(group) - 1) / 2
            for group in layers
            for i, node_id in enumerate(group)
        }

    def sweep(indices: range, neighbours: Dict[str, List[str]]) -> None:
        for li in indices:
            pos = centred()
            group = layers[li]
            group.sort(
                key=lambda node_id: (
                    sum(pos[n] for n in neighbours[node_id]) / len(neighbours[node_id])
                    if neighbours[node_id]
                    else pos[node_id]
                )
            )

    for _ in range(4):
        sweep(range(1, depth), preds)
        sweep(range(depth - 2, -1, -1), succs)

    by_id = {node.id: node for node in nodes}
    gap = LABELLED_LAYER_GAP if any(edge.label for edge in edges) else LAYER_GAP
    horizontal = direction != "down"

    def along(node: _Node) -> float:
        return node.width if horizontal else node.height

    def across(node: _Node) -> float:
        return node.height if horizontal else node.width

    thickness = [max(along(by_id[n]) for n in group) for group in layers]
    spans = [
        sum(across(by_id[n]) for n in group) + NODE_GAP * (len(group) - 1)
        for group in layers
    ]
    widest = max(spans)
    boxes: Dict[str, Box] = {}
    offset = 0.0
    for li, group in enumerate(layers):
        cursor = (widest - spans[li]) / 2
        for node_id in group:
            node = by_id[node_id]
            main = offset + (thickness[li] - along(node)) / 2
            if horizontal:
                boxes[node_id] = (main, cursor, node.width, node.height)
            else:
                boxes[node_id] = (cursor, main, node.width, node.height)
            cursor += across(node) + NODE_GAP
        offset += thickness[li] + gap
    return boxes, back


def layout_graph(data: Dict[str, Any]) -> Dict[str, Box]:
    """Place every kept node: node id -> (x, y, width, height).

    Layers run left to right (``direction`` "right", the default) or top to
    bottom ("down"); cycles are laid out by ignoring their back edges.
    """
    _, direction, nodes, edges = _parse(data)
    return _layout(nodes, edges, direction)[0]


# --- Excalidraw scene --------------------------------------------------------


def _digest(*parts: str) -> str:
    return hashlib.sha1("\x00".join(parts).encode("utf-8")).hexdigest()


def _seed(element_id: str, salt: str) -> int:
    return int(_digest(element_id, salt)[:8], 16) % 2_147_483_647 + 1


def _unique(base: str, taken: Set[str]) -> str:
    element_id = base
    counter = 2
    while element_id in taken:
        element_id = f"{base}-{counter}"
        counter += 1
    taken.add(element_id)
    return element_id


def _element(
    element_id: str,
    kind: str,
    box: Box,
    *,
    background: str = "transparent",
    roundness: Optional[Dict[str, int]] = None,
    bound: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    x, y, width, height = box
    return {
        "id": element_id,
        "type": kind,
        "x": round(x, 2),
        "y": round(y, 2),
        "width": round(width, 2),
        "height": round(height, 2),
        "angle": 0,
        "strokeColor": STROKE,
        "backgroundColor": background,
        "fillStyle": "solid",
        "strokeWidth": 2,
        "strokeStyle": "solid",
        "roughness": 1,
        "opacity": 100,
        "groupIds": [],
        "frameId": None,
        "roundness": roundness,
        "seed": _seed(element_id, "seed"),
        "version": 1,
        "versionNonce": _seed(element_id, "nonce"),
        "isDeleted": False,
        "boundElements": bound,
        "updated": UPDATED,
        "link": None,
        "locked": False,
    }


def _text_element(
    element_id: str,
    lines: List[str],
    original: str,
    center: Tuple[float, float],
    size: int,
    container_id: Optional[str],
) -> Dict[str, Any]:
    width = max((text_units(line) for line in lines), default=1) * size * CHAR_W
    height = max(len(lines), 1) * size * LINE_HEIGHT
    box = (center[0] - width / 2, center[1] - height / 2, width, height)
    element = _element(element_id, "text", box)
    element.update(
        {
            "text": "\n".join(lines),
            "fontSize": size,
            "fontFamily": 1,
            "textAlign": "center",
            "verticalAlign": "middle",
            "containerId": container_id,
            "originalText": original,
            "lineHeight": LINE_HEIGHT,
            "autoResize": True,
        }
    )
    return element


def _boundary(box: Box, kind: str, toward: Tuple[float, float]) -> Tuple[float, float]:
    """Point where the ray from the shape's centre toward ``toward`` leaves it,
    pushed out by the binding gap so arrows stop just short of the outline."""
    x, y, width, height = box
    cx, cy = x + width / 2, y + height / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return cx, cy
    if kind == "decision":
        t = 1 / (abs(dx) / (width / 2) + abs(dy) / (height / 2))
    else:
        t = min(
            (width / 2) / abs(dx) if dx else math.inf,
            (height / 2) / abs(dy) if dy else math.inf,
        )
    return cx + dx * t + dx / length * ARROW_GAP, cy + dy * t + dy / length * ARROW_GAP


def to_excalidraw(data: Dict[str, Any]) -> Dict[str, Any]:
    """Build a complete Excalidraw scene (type "excalidraw", version 2).

    Shapes carry bound text and list their arrows in ``boundElements``;
    arrows bind to both ends, so the diagram stays connected when edited.
    """
    title, direction, nodes, edges = _parse(data)
    boxes, back = _layout(nodes, edges, direction)
    taken: Set[str] = set()
    shape_ids: Dict[str, str] = {}
    shapes: Dict[str, Dict[str, Any]] = {}
    kinds: Dict[str, str] = {}
    elements: List[Dict[str, Any]] = []

    for node in nodes:
        shape_id = _unique(f"node-{_digest('node', node.id)[:12]}", taken)
        text_id = _unique(f"{shape_id}-text", taken)
        shape_ids[node.id] = shape_id
        kinds[node.id] = node.kind
        box = boxes[node.id]
        shape = _element(
            shape_id,
            "diamond" if node.kind == "decision" else "rectangle",
            box,
            background=FILLS[node.kind],
            roundness={"type": 3} if node.kind == "entity" else None,
            bound=[{"id": text_id, "type": "text"}],
        )
        custom = {
            key: value
            for key, value in (
                ("nodeId", node.id),
                ("source_id", node.source_id),
                ("quote", node.quote),
            )
            if value
        }
        shape["customData"] = custom
        shapes[node.id] = shape
        center = (box[0] + box[2] / 2, box[1] + box[3] / 2)
        elements.append(shape)
        elements.append(
            _text_element(text_id, node.lines, node.label, center, NODE_FONT, shape_id)
        )

    for index, edge in enumerate(edges):
        arrow_id = _unique(
            f"edge-{_digest('edge', edge.src, edge.dst, str(index))[:12]}", taken
        )
        src_box, dst_box = boxes[edge.src], boxes[edge.dst]
        src_c = (src_box[0] + src_box[2] / 2, src_box[1] + src_box[3] / 2)
        dst_c = (dst_box[0] + dst_box[2] / 2, dst_box[1] + dst_box[3] / 2)
        bend: Optional[Tuple[float, float]] = None
        if index in back:
            # Route edges that close a cycle around the shapes, not through them.
            if direction == "down":
                left = min(src_box[0], dst_box[0])
                bend = (left - 70, (src_c[1] + dst_c[1]) / 2)
            else:
                top = min(src_box[1], dst_box[1])
                bend = ((src_c[0] + dst_c[0]) / 2, top - 70)
        start = _boundary(src_box, kinds[edge.src], bend or dst_c)
        end = _boundary(dst_box, kinds[edge.dst], bend or src_c)
        absolute = [start] + ([bend] if bend else []) + [end]
        points = [
            [round(px - start[0], 2), round(py - start[1], 2)] for px, py in absolute
        ]
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        bound: List[Dict[str, str]] = []
        label_element = None
        if edge.label:
            label_id = _unique(f"{arrow_id}-label", taken)
            bound.append({"id": label_id, "type": "text"})
            mid = bend or ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
            label_element = _text_element(
                label_id,
                wrap_text(edge.label, 20, 3),
                edge.label,
                mid,
                LABEL_FONT,
                arrow_id,
            )
        arrow = _element(
            arrow_id,
            "arrow",
            (start[0], start[1], max(xs) - min(xs), max(ys) - min(ys)),
            bound=bound,
        )
        arrow.update(
            {
                "points": points,
                "lastCommittedPoint": None,
                "startBinding": {
                    "elementId": shape_ids[edge.src],
                    "focus": 0,
                    "gap": ARROW_GAP,
                },
                "endBinding": {
                    "elementId": shape_ids[edge.dst],
                    "focus": 0,
                    "gap": ARROW_GAP,
                },
                "startArrowhead": None,
                "endArrowhead": "arrow",
                "elbowed": False,
            }
        )
        for node_id in (edge.src, edge.dst):
            shapes[node_id]["boundElements"].append({"id": arrow_id, "type": "arrow"})
        elements.append(arrow)
        if label_element:
            elements.append(label_element)

    if title:
        top = min((box[1] for box in boxes.values()), default=0.0)
        left = min((box[0] for box in boxes.values()), default=0.0)
        lines = wrap_text(title, 60, 2)
        width = max(text_units(line) for line in lines) * TITLE_FONT * CHAR_W
        height = len(lines) * TITLE_FONT * LINE_HEIGHT
        heading = _text_element(
            _unique("title", taken),
            lines,
            title,
            (left + width / 2, top - 40 - height / 2),
            TITLE_FONT,
            None,
        )
        heading["textAlign"] = "left"
        heading["verticalAlign"] = "top"
        elements.insert(0, heading)

    return {
        "type": "excalidraw",
        "version": 2,
        "source": "open-notebook",
        "elements": elements,
        "appState": {"viewBackgroundColor": "#ffffff", "gridSize": None},
        "files": {},
    }


# --- SVG preview ---------------------------------------------------------------

_COLOR = re.compile(r"^(#[0-9a-fA-F]{3,8}|[a-zA-Z]{1,30})$")
_MAX_ELEMENTS = 5000
_MAX_COORD = 1_000_000.0
_MARGIN = 40.0


def _num(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if not math.isfinite(value):
        return default
    return max(-_MAX_COORD, min(_MAX_COORD, float(value)))


def _color(value: Any, default: str) -> str:
    """A safe paint value: hex or a bare colour keyword; "none" if transparent."""
    if not isinstance(value, str) or not _COLOR.match(value):
        return default
    return "none" if value.lower() == "transparent" else value


def _f(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _points(element: Dict[str, Any]) -> List[Tuple[float, float]]:
    raw = element.get("points")
    if not isinstance(raw, list):
        return []
    x, y = _num(element.get("x")), _num(element.get("y"))
    result = []
    for point in raw[:500]:
        if isinstance(point, (list, tuple)) and len(point) >= 2:
            result.append((x + _num(point[0]), y + _num(point[1])))
    return result


def _bbox(element: Dict[str, Any]) -> Optional[Box]:
    kind = element.get("type")
    if kind in ("arrow", "line"):
        points = _points(element)
        if not points:
            return None
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    x, y = _num(element.get("x")), _num(element.get("y"))
    width = abs(_num(element.get("width")))
    height = abs(_num(element.get("height")))
    return x, y, width, height


def _arrowhead(tip: Tuple[float, float], prev: Tuple[float, float], size: float) -> str:
    dx, dy = tip[0] - prev[0], tip[1] - prev[1]
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return ""
    ux, uy = dx / length, dy / length
    left = (
        tip[0] - ux * size - uy * size * 0.55,
        tip[1] - uy * size + ux * size * 0.55,
    )
    right = (
        tip[0] - ux * size + uy * size * 0.55,
        tip[1] - uy * size - ux * size * 0.55,
    )
    return (
        f"M{_f(left[0])} {_f(left[1])}L{_f(tip[0])} {_f(tip[1])}"
        f"L{_f(right[0])} {_f(right[1])}"
    )


def _style(element: Dict[str, Any], fill: bool) -> str:
    stroke = _color(element.get("strokeColor"), STROKE)
    width = min(max(_num(element.get("strokeWidth"), 2), 0.5), 20)
    attrs = f' stroke="{stroke}" stroke-width="{_f(width)}"'
    if fill:
        attrs += f' fill="{_color(element.get("backgroundColor"), "none")}"'
    else:
        attrs += ' fill="none"'
    dash = element.get("strokeStyle")
    if dash == "dashed":
        attrs += f' stroke-dasharray="{_f(width * 4)} {_f(width * 3)}"'
    elif dash == "dotted":
        attrs += f' stroke-dasharray="{_f(width)} {_f(width * 2.5)}"'
    opacity = min(max(_num(element.get("opacity"), 100), 0), 100)
    if opacity < 100:
        attrs += f' opacity="{_f(opacity / 100)}"'
    return attrs + ' stroke-linecap="round" stroke-linejoin="round"'


def _rotation(element: Dict[str, Any], box: Box) -> str:
    angle = _num(element.get("angle"))
    if not angle:
        return ""
    cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
    return f' transform="rotate({_f(math.degrees(angle))} {_f(cx)} {_f(cy)})"'


def _draw_text(element: Dict[str, Any], containers: Dict[str, Dict[str, Any]]) -> str:
    raw = element.get("text")
    if not isinstance(raw, str) or not raw.strip():
        return ""
    lines = [clean_text(line, 300) for line in raw[:4000].split("\n")][:40]
    size = min(max(_num(element.get("fontSize"), 20), 4), 200)
    line_height = size * min(max(_num(element.get("lineHeight"), LINE_HEIGHT), 0.8), 3)
    color = _color(element.get("strokeColor"), STROKE)
    if color == "none":
        color = STROKE
    family = "monospace" if element.get("fontFamily") == 3 else FONT_STACK
    box = _bbox(element) or (0.0, 0.0, 0.0, 0.0)
    container_id = element.get("containerId")
    container = containers.get(str(container_id)) if container_id else None
    background = ""
    total = len(lines) * line_height
    if container is not None and container.get("type") not in ("arrow", "line"):
        cbox = _bbox(container) or box
        cx, cy = cbox[0] + cbox[2] / 2, cbox[1] + cbox[3] / 2
        anchor, x, top = "middle", cx, cy - total / 2
    else:
        align = element.get("textAlign")
        if container is not None or align == "center":
            anchor, x = "middle", box[0] + box[2] / 2
        elif align == "right":
            anchor, x = "end", box[0] + box[2]
        else:
            anchor, x = "start", box[0]
        top = box[1] + (box[3] - total) / 2 if container is not None else box[1]
        if container is not None:
            # Arrow labels sit on the line, so give them a paper-coloured plate.
            width = max(text_units(line) for line in lines) * size * CHAR_W + 12
            background = (
                f'<rect x="{_f(x - width / 2)}" y="{_f(top - 2)}" width="{_f(width)}" '
                f'height="{_f(total + 4)}" rx="4" fill="#ffffff"/>'
            )
    first = top + size * 0.95 + (line_height - size) / 2
    spans = "".join(
        f'<tspan x="{_f(x)}" y="{_f(first + i * line_height)}">{escape_xml(line)}</tspan>'
        for i, line in enumerate(lines)
    )
    family_attr = escape_xml(family)
    return (
        f'{background}<text font-family="{family_attr}" font-size="{_f(size)}" '
        f'fill="{color}" text-anchor="{anchor}"{_rotation(element, box)}>{spans}</text>'
    )


def scene_to_svg(scene: Dict[str, Any], title: Optional[str] = None) -> str:
    """Draw an Excalidraw scene as a standalone SVG preview.

    Supports rectangles (rounded or not), diamonds, ellipses, arrows, lines
    and text; unknown element types and deleted elements are skipped. The
    ``<title>`` is ``title`` or else the scene's title text, if any.
    """
    raw = scene.get("elements") if isinstance(scene, dict) else None
    elements = [
        e
        for e in (raw if isinstance(raw, list) else [])[:_MAX_ELEMENTS]
        if isinstance(e, dict) and not e.get("isDeleted")
    ]
    containers = {str(e.get("id")): e for e in elements if e.get("id") is not None}
    if title is None:
        title_element = containers.get("title")
        title = title_element.get("originalText") if title_element else None
    title_text = clean_text(title, 160) or "Diagram"

    boxes = [box for box in (_bbox(e) for e in elements) if box is not None]
    min_x = min((b[0] for b in boxes), default=0.0)
    min_y = min((b[1] for b in boxes), default=0.0)
    max_x = max((b[0] + b[2] for b in boxes), default=0.0)
    max_y = max((b[1] + b[3] for b in boxes), default=0.0)
    width = max(max_x - min_x, 1) + 2 * _MARGIN
    height = max(max_y - min_y, 1) + 2 * _MARGIN

    parts: List[str] = []
    texts: List[str] = []
    for element in elements:
        kind = element.get("type")
        box = _bbox(element)
        if box is None:
            continue
        x, y, w, h = box
        if kind == "rectangle":
            radius = 0.0
            if isinstance(element.get("roundness"), dict):
                radius = min(min(w, h) * 0.25, 32)
            parts.append(
                f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}" '
                f'rx="{_f(radius)}"{_style(element, True)}{_rotation(element, box)}/>'
            )
        elif kind == "diamond":
            d = (
                f"M{_f(x + w / 2)} {_f(y)}L{_f(x + w)} {_f(y + h / 2)}"
                f"L{_f(x + w / 2)} {_f(y + h)}L{_f(x)} {_f(y + h / 2)}Z"
            )
            parts.append(
                f'<path d="{d}"{_style(element, True)}{_rotation(element, box)}/>'
            )
        elif kind == "ellipse":
            parts.append(
                f'<ellipse cx="{_f(x + w / 2)}" cy="{_f(y + h / 2)}" rx="{_f(w / 2)}" '
                f'ry="{_f(h / 2)}"{_style(element, True)}{_rotation(element, box)}/>'
            )
        elif kind in ("arrow", "line"):
            points = _points(element)
            if len(points) < 2:
                continue
            d = "M" + "L".join(f"{_f(px)} {_f(py)}" for px, py in points)
            size = 10 + min(max(_num(element.get("strokeWidth"), 2), 0.5), 20) * 2
            if element.get("endArrowhead"):
                d += _arrowhead(points[-1], points[-2], size)
            if element.get("startArrowhead"):
                d += _arrowhead(points[0], points[1], size)
            parts.append(f'<path d="{d}"{_style(element, False)}/>')
        elif kind == "text":
            texts.append(_draw_text(element, containers))
    # Text goes last so labels are never hidden under shapes or arrows.
    body = "".join(parts) + "".join(t for t in texts if t)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_f(width)}" '
        f'height="{_f(height)}" viewBox="0 0 {_f(width)} {_f(height)}" role="img" '
        f'aria-labelledby="dg-title"><title id="dg-title">{escape_xml(title_text)}</title>'
        f'<rect x="0" y="0" width="{_f(width)}" height="{_f(height)}" fill="#ffffff"/>'
        f'<g transform="translate({_f(_MARGIN - min_x)} {_f(_MARGIN - min_y)})">'
        f"{body}</g></svg>"
    )
