"""Infographic SVG and Excalidraw diagram renderers: pure functions, no DB."""

import json
import re
from typing import Any, Dict, List

import pytest
from defusedxml.ElementTree import fromstring

from open_notebook.artifacts.render.diagram import (
    MAX_NODES,
    layout_graph,
    scene_to_svg,
    to_excalidraw,
)
from open_notebook.artifacts.render.infographic import (
    FALLBACK_ICON,
    ICON_NAMES,
    ICONS,
    PALETTES,
    render_infographic_svg,
    wrap_text,
)

SVG_NS = "{http://www.w3.org/2000/svg}"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def _plan(sections: int = 3) -> Dict[str, Any]:
    return {
        "title": "How cities save water",
        "subtitle": "Lessons from twelve cities",
        "palette": "sage",
        "key_numbers": [
            {"value": "42%", "label": "of water lost to leaks", "source_id": "s1"},
            {"value": "1.2bn", "label": "people under stress", "source_id": "s2"},
        ],
        "sections": [
            {
                "heading": f"Section {i}",
                "text": "Repairing old pipes is cheaper than new supply. " * 3,
                "icon": "leaf",
                "source_id": "s1",
            }
            for i in range(sections)
        ],
        "takeaway": "Fix leaks first.",
    }


def _all_text(root: Any) -> str:
    return " ".join("".join(el.itertext()) for el in root.iter(f"{SVG_NS}text"))


def _height(svg: str) -> float:
    return float(fromstring(svg).get("height"))


# --- infographic ---------------------------------------------------------------


def test_infographic_is_a_standalone_svg() -> None:
    svg = render_infographic_svg(_plan())
    root = fromstring(svg)
    assert root.tag == f"{SVG_NS}svg"
    assert root.get("width") == "1080"
    assert root.get("viewBox", "").startswith("0 0 1080 ")
    assert root.find(f"{SVG_NS}title").text == "How cities save water"
    text = _all_text(root)
    assert "42%" in text and "Section 2" in text and "Fix leaks first." in text
    assert "based on 2 sources" in text
    # Safe as an image: no script, no foreignObject, no external references.
    assert "<script" not in svg and "foreignObject" not in svg
    urls = set(re.findall(r"https?://[^\s\"']+", svg))
    assert urls <= {"http://www.w3.org/2000/svg", "http://www.w3.org/1999/xlink"}


def test_infographic_escapes_text() -> None:
    plan = _plan()
    plan["sections"][0]["heading"] = "<script>alert(1)</script> & co"
    plan["title"] = 'Quotes " and <b>tags</b>'
    svg = render_infographic_svg(plan)
    root = fromstring(svg)
    assert not [el for el in root.iter() if el.tag.endswith("script")]
    assert not [el for el in root.iter() if el.tag.endswith("}b")]
    assert "<script>" in _all_text(root)
    assert "&lt;script&gt;" in svg


@pytest.mark.parametrize(
    "illustration, embedded",
    [
        ((PNG, "image/png"), "data:image/png;base64,"),
        ((JPEG, "image/jpeg"), "data:image/jpeg;base64,"),
        ((b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"), "data:image/webp;base64,"),
        ((b"<svg onload='x'/>", "image/svg+xml"), None),
        ((b"<html></html>", "text/html"), None),
        ((b"not a png", "image/png"), None),
        ((b"", "image/png"), None),
        (("text", "image/png"), None),
        (None, None),
    ],
)
def test_illustration_only_for_allowed_raster_types(
    illustration: Any, embedded: Any
) -> None:
    svg = render_infographic_svg(_plan(), illustration)
    fromstring(svg)
    if embedded:
        assert embedded in svg and "<image" in svg
    else:
        assert "<image" not in svg and "data:" not in svg


def test_illustration_adds_height() -> None:
    assert _height(render_infographic_svg(_plan(), (PNG, "image/png"))) > _height(
        render_infographic_svg(_plan())
    )


def test_height_grows_with_sections() -> None:
    assert _height(render_infographic_svg(_plan(8))) > _height(
        render_infographic_svg(_plan(2))
    )


def test_icons_and_fallback() -> None:
    assert ICON_NAMES == sorted(ICONS) and len(ICON_NAMES) >= 16
    plan = _plan(2)
    plan["sections"][0]["icon"] = "chart"
    plan["sections"][1]["icon"] = "unicorn"
    svg = render_infographic_svg(plan)
    assert f'd="{ICONS["chart"]}"' in svg
    assert f'd="{FALLBACK_ICON}"' in svg


def test_palettes_have_required_colors() -> None:
    for colors in PALETTES.values():
        assert set(colors) >= {"background", "accent", "accent_soft", "text", "muted"}
        assert all(re.fullmatch(r"#[0-9A-Fa-f]{6}", c) for c in colors.values())
    svg = render_infographic_svg({**_plan(), "palette": "plum"})
    assert PALETTES["plum"]["accent"] in svg


def test_long_text_is_truncated() -> None:
    plan = _plan(1)
    plan["sections"][0]["text"] = "word " * 5000
    plan["title"] = "T" * 5000
    svg = render_infographic_svg(plan)
    fromstring(svg)
    assert len(svg) < 30_000
    assert "…" in svg


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"title": None, "sections": None, "key_numbers": None},
        {"title": 5, "sections": "x", "key_numbers": [None, {"value": 3}]},
        {"palette": ["x"], "sections": [{"heading": None, "text": {"a": 1}}]},
        {"sections": [1, "two", [], {"icon": 7, "heading": "only heading"}]},
        {"title": "control \x00\x07 chars \ud800", "takeaway": True},
        {"key_numbers": [{"value": "x" * 300, "label": "l"}] * 9},
        {"sections": [{"heading": "h", "text": "t"}] * 50},
        {"title": "中文标题" * 40, "subtitle": "a" * 400},
    ],
)
def test_malformed_infographic_input_does_not_crash(data: Dict[str, Any]) -> None:
    svg = render_infographic_svg(data)
    root = fromstring(svg)
    assert root.find(f"{SVG_NS}title") is not None


def test_non_dict_input_and_odd_width() -> None:
    svg = render_infographic_svg(["not", "a", "dict"], width=10)  # type: ignore[arg-type]
    assert fromstring(svg).get("width") == "480"


def test_wrap_text_respects_limits() -> None:
    lines = wrap_text("alpha beta gamma delta epsilon " * 10, 20, 3)
    assert len(lines) == 3 and lines[-1].endswith("…")
    assert wrap_text("", 20, 3) == []
    assert all(len(line) <= 20 for line in wrap_text("x" * 100, 20, 10))


# --- diagram -------------------------------------------------------------------


def _graph(edges: List[List[str]], direction: str = "right") -> Dict[str, Any]:
    ids = sorted({n for edge in edges for n in edge[:2]})
    return {
        "title": "Flow",
        "direction": direction,
        "nodes": [{"id": i, "label": f"Label {i}"} for i in ids],
        "edges": [
            {"from": e[0], "to": e[1], **({"label": e[2]} if len(e) > 2 else {})}
            for e in edges
        ],
    }


def test_layering_follows_edges_right_and_down() -> None:
    right = layout_graph(_graph([["a", "b"], ["b", "c"]]))
    assert right["a"][0] < right["b"][0] < right["c"][0]
    down = layout_graph(_graph([["a", "b"], ["b", "c"]], "down"))
    assert down["a"][1] < down["b"][1] < down["c"][1]


def test_longest_path_layering() -> None:
    boxes = layout_graph(_graph([["a", "b"], ["b", "c"], ["a", "c"]]))
    assert boxes["c"][0] > boxes["b"][0] > boxes["a"][0]


def test_side_input_sits_next_to_its_target() -> None:
    boxes = layout_graph(_graph([["a", "b"], ["b", "c"], ["c", "d"], ["e", "d"]]))
    assert boxes["e"][0] == pytest.approx(boxes["c"][0], abs=60)
    assert boxes["e"][0] < boxes["d"][0]


def test_barycenter_reduces_crossings() -> None:
    data = {
        "nodes": [{"id": i, "label": i} for i in ("a", "b", "c", "d")],
        "edges": [{"from": "a", "to": "d"}, {"from": "b", "to": "c"}],
    }
    boxes = layout_graph(data)
    assert boxes["a"][1] < boxes["b"][1]
    assert boxes["d"][1] < boxes["c"][1]


def test_cycles_terminate_and_place_every_node() -> None:
    data = _graph([["a", "b"], ["b", "c"], ["c", "a"], ["c", "b"]])
    boxes = layout_graph(data)
    assert set(boxes) == {"a", "b", "c"}
    scene = to_excalidraw(data)
    arrows = [e for e in scene["elements"] if e["type"] == "arrow"]
    assert len(arrows) == 4


def test_nodes_do_not_overlap() -> None:
    edges = [["root", f"n{i}"] for i in range(6)] + [["n1", "leaf"], ["n4", "leaf"]]
    boxes = list(layout_graph(_graph(edges)).values())
    for i, (x1, y1, w1, h1) in enumerate(boxes):
        for x2, y2, w2, h2 in boxes[i + 1 :]:
            assert x1 + w1 <= x2 or x2 + w2 <= x1 or y1 + h1 <= y2 or y2 + h2 <= y1


REQUIRED = {
    "id", "type", "x", "y", "width", "height", "angle", "strokeColor",
    "backgroundColor", "fillStyle", "strokeWidth", "strokeStyle", "roughness",
    "opacity", "groupIds", "frameId", "roundness", "seed", "version",
    "versionNonce", "isDeleted", "boundElements", "updated", "link", "locked",
}  # fmt: skip
TEXT_REQUIRED = {
    "text", "fontSize", "fontFamily", "textAlign", "verticalAlign",
    "containerId", "originalText", "lineHeight", "autoResize",
}  # fmt: skip
ARROW_REQUIRED = {
    "points", "lastCommittedPoint", "startArrowhead", "endArrowhead", "elbowed",
    "startBinding", "endBinding",
}  # fmt: skip


def _scene() -> Dict[str, Any]:
    return to_excalidraw(
        {
            "title": "Water <cycle>",
            "direction": "right",
            "nodes": [
                {"id": "rain", "label": "Rain falls", "kind": "process"},
                {"id": "river", "label": "River", "kind": "entity", "source_id": "s1"},
                {"id": "dry", "label": "Dry season?", "kind": "decision"},
                {"id": "memo", "label": "A note <b>", "kind": "note"},
                {"id": "rain", "label": "duplicate id"},
                {"id": "odd", "label": "Odd kind", "kind": "banana"},
            ],
            "edges": [
                {"from": "rain", "to": "river", "label": "feeds"},
                {"from": "river", "to": "dry"},
                {"from": "dry", "to": "rain", "label": "no"},
                {"from": "dry", "to": "ghost"},
                {"from": "memo", "to": "memo"},
                {"from": "rain", "to": "river"},
            ],
        }
    )


def test_scene_shape_and_required_fields() -> None:
    scene = _scene()
    assert scene["type"] == "excalidraw" and scene["version"] == 2
    assert scene["source"] == "open-notebook" and scene["files"] == {}
    assert scene["appState"] == {"viewBackgroundColor": "#ffffff", "gridSize": None}
    json.dumps(scene)
    elements = scene["elements"]
    for el in elements:
        assert REQUIRED <= set(el), el["id"]
        assert el["angle"] == 0 and el["roughness"] == 1 and el["opacity"] == 100
        assert el["roundness"] in (None, {"type": 3})
        if el["type"] == "text":
            assert TEXT_REQUIRED <= set(el)
            assert el["fontFamily"] == 1 and el["lineHeight"] == 1.25
        if el["type"] == "arrow":
            assert ARROW_REQUIRED <= set(el)
            assert el["points"][0] == [0, 0] and el["endArrowhead"] == "arrow"
    types = [el["type"] for el in elements]
    assert types.count("diamond") == 1
    assert types.count("rectangle") == 4  # duplicate id dropped
    assert types.count("arrow") == 3  # missing endpoint, self-loop, duplicate dropped
    entity = next(
        e for e in elements if e.get("customData", {}).get("nodeId") == "river"
    )
    assert entity["roundness"] == {"type": 3}
    assert entity["customData"]["source_id"] == "s1"
    note = next(e for e in elements if e.get("customData", {}).get("nodeId") == "memo")
    assert note["backgroundColor"] == "#fff3bf"


def test_ids_unique_and_deterministic() -> None:
    first, second = _scene(), _scene()
    ids = [el["id"] for el in first["elements"]]
    assert len(ids) == len(set(ids))
    assert first == second


def test_bindings_are_consistent() -> None:
    elements = _scene()["elements"]
    by_id = {el["id"]: el for el in elements}
    for el in elements:
        if el["type"] == "arrow":
            for end in ("startBinding", "endBinding"):
                target = by_id[el[end]["elementId"]]
                assert el[end]["focus"] == 0 and el[end]["gap"] == 4
                assert {"id": el["id"], "type": "arrow"} in target["boundElements"]
        if el["type"] == "text" and el["containerId"]:
            container = by_id[el["containerId"]]
            assert {"id": el["id"], "type": "text"} in container["boundElements"]
        for bound in el["boundElements"] or []:
            assert bound["id"] in by_id
            if bound["type"] == "text":
                assert by_id[bound["id"]]["containerId"] == el["id"]


def test_caps_on_nodes_and_edges() -> None:
    data = {
        "nodes": [{"id": f"n{i}", "label": f"N{i}"} for i in range(80)],
        "edges": [
            {"from": f"n{i}", "to": f"n{j}"}
            for i in range(60)
            for j in range(i + 1, 60)
        ],
    }
    elements = to_excalidraw(data)["elements"]
    assert sum(el["type"] == "rectangle" for el in elements) == MAX_NODES
    assert sum(el["type"] == "arrow" for el in elements) == 120


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"nodes": "x", "edges": None},
        {"nodes": [None, 1, {"id": None}, {"label": "no id"}], "edges": [{}]},
        {"nodes": [{"id": 5, "label": 6}], "edges": [{"from": 5, "to": 5}]},
        {"nodes": [{"id": "a", "label": "x" * 2000}], "direction": 3},
    ],
)
def test_malformed_diagram_input_does_not_crash(data: Dict[str, Any]) -> None:
    scene = to_excalidraw(data)
    fromstring(scene_to_svg(scene))
    layout_graph(data)


def test_scene_to_svg_draws_labels_safely() -> None:
    scene = _scene()
    scene["elements"].append({"type": "magic", "id": "m", "x": 0, "y": 0})
    scene["elements"].append("not an element")
    svg = scene_to_svg(scene)
    root = fromstring(svg)
    text = _all_text(root)
    for label in ("Rain falls", "River", "Dry season?", "A note <b>", "feeds", "no"):
        assert label in text
    assert root.find(f"{SVG_NS}title").text == "Water <cycle>"
    assert not [el for el in root.iter() if el.tag.endswith("}b")]
    assert "<script" not in svg and "foreignObject" not in svg
    assert root.iter(f"{SVG_NS}rect") and list(root.iter(f"{SVG_NS}path"))


def test_scene_to_svg_tolerates_hostile_scenes() -> None:
    scene = {
        "elements": [
            {
                "type": "rectangle",
                "x": float("nan"),
                "y": "1",
                "width": 1e12,
                "height": -5,
                "strokeColor": 'red" onload="x',
                "backgroundColor": "url(http://evil)",
                "roundness": {"type": 3},
                "angle": 0.5,
            },
            {"type": "arrow", "x": 0, "y": 0, "points": [[0, 0]]},
            {"type": "arrow", "x": 0, "y": 0, "points": "nope"},
            {"type": "text", "text": "<script>x</script>", "x": 1, "y": 2},
            {"type": "text", "text": 5},
        ]
    }
    svg = scene_to_svg(scene)
    root = fromstring(svg)
    assert "onload" not in svg and "evil" not in svg
    assert not [el for el in root.iter() if el.tag.endswith("script")]
    fromstring(scene_to_svg({}))
    fromstring(scene_to_svg("nope"))  # type: ignore[arg-type]
