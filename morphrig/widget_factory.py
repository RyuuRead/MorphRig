# SPDX-License-Identifier: GPL-3.0-or-later
# Created in Blender first then asked AI Agent to replicate it into python.
# Meaning im just debugging it and asked for revision if something went wrong.
"""Procedural bone widget meshes and merged 3D text labels for the facial board.

Widgets are authored in bone-local X-Y space; Board_Root and Mouth Rig bones use
world-aligned local axes while horizontal Face Board sliders align local +Y with +X.
"""

import math
from dataclasses import dataclass
from typing import Optional, Sequence

import bpy
import numpy as np
from mathutils import Matrix

WIDGET_COLLECTION_PREFIX = "MorphRig_Widgets_"
LABELS_OBJECT_PREFIX = "MorphRig_Labels_"
LABEL_MAT_FACE = "MorphRig_Label_Mat"
LABEL_MAT_MOUTH = "MorphRig_Mouth_Label_Mat"


@dataclass
class TextLabelSpec:
    text: str
    x: float
    y: float
    size: float
    align_x: str = "CENTER"


def ensure_widget_collection(context, char_name: str) -> bpy.types.Collection:
    coll_name = f"{WIDGET_COLLECTION_PREFIX}{char_name}"
    coll = bpy.data.collections.get(coll_name)
    if coll is None:
        coll = bpy.data.collections.new(coll_name)
    scene_root = context.scene.collection
    if scene_root.children.get(coll.name) is None:
        scene_root.children.link(coll)
    coll.hide_viewport = True
    coll.hide_render = True
    return coll


def _create_wire_object(name: str, verts, edges, faces, collection) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, edges, faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    obj.hide_render = True
    if collection is not None:
        collection.objects.link(obj)
    return obj


def _create_box_object(name: str, hx: float, hy: float, hz: float, collection) -> bpy.types.Object:
    verts = [
        (-hx, -hy, -hz),
        (hx, -hy, -hz),
        (hx, hy, -hz),
        (-hx, hy, -hz),
        (-hx, -hy, hz),
        (hx, -hy, hz),
        (hx, hy, hz),
        (-hx, hy, hz),
    ]
    faces = [
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    ]
    return _create_wire_object(name, verts, [], faces, collection)


def create_board_frame_widget(
    name: str,
    min_x: float,
    min_y: float,
    max_x: float,
    max_y: float,
    collection,
    track_rects=None,
) -> bpy.types.Object:
    verts = [
        (min_x, min_y, 0.0),
        (max_x, min_y, 0.0),
        (max_x, max_y, 0.0),
        (min_x, max_y, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
    if track_rects is not None:
        for x, z, travel, half_height in track_rects:
            base = len(verts)
            verts.extend([
                (x, z - half_height, 0.0),
                (x + travel, z - half_height, 0.0),
                (x + travel, z + half_height, 0.0),
                (x, z + half_height, 0.0),
            ])
            edges.extend([
                (base, base + 1),
                (base + 1, base + 2),
                (base + 2, base + 3),
                (base + 3, base),
            ])
    return _create_wire_object(name, verts, edges, [], collection)


def create_slider_track_widget(
    name: str,
    track_height: float,
    scale: float,
    collection,
) -> bpy.types.Object:
    hx = 0.0048 * scale
    verts = [
        (-hx, 0.0, 0.0),
        (hx, 0.0, 0.0),
        (hx, track_height, 0.0),
        (-hx, track_height, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_slider_cap_widget(name: str, scale: float, collection) -> bpy.types.Object:
    return _create_box_object(name, 0.0058 * scale, 0.0028 * scale, 0.0028 * scale, collection)


def create_mouth_frame_widget(
    name: str,
    box_size: float,
    bar_gap: float,
    collection,
) -> bpy.types.Object:
    bar_y = box_size + bar_gap
    verts = [
        (0.0, 0.0, 0.0),
        (box_size, 0.0, 0.0),
        (box_size, box_size, 0.0),
        (0.0, box_size, 0.0),
        (0.0, bar_y, 0.0),
        (box_size, bar_y, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_mouth_bar_cap_widget(name: str, scale: float, collection) -> bpy.types.Object:
    return _create_box_object(
        name,
        0.018 * scale * 0.5,
        0.0085 * scale * 0.5,
        0.005 * scale * 0.5,
        collection,
    )


def create_mouth_joystick_widget(name: str, scale: float, collection) -> bpy.types.Object:
    segments = 24
    verts = []
    edges = []
    for ring_idx, radius in enumerate((0.013 * scale, 0.007 * scale)):
        base = ring_idx * segments
        for index in range(segments):
            angle = (2.0 * math.pi * index) / segments
            verts.append((radius * math.cos(angle), radius * math.sin(angle), 0.0))
            edges.append((base + index, base + ((index + 1) % segments)))
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_quad_box_widget(name: str, size: float, collection) -> bpy.types.Object:
    """2x2 square grid centered at origin for Mode 2 Eyebrows, Eyes, and Mouth boxes."""
    h = float(size) * 0.5
    verts = [
        (-h, -h, 0.0),
        (h, -h, 0.0),
        (h, h, 0.0),
        (-h, h, 0.0),
        (0.0, -h, 0.0),
        (0.0, h, 0.0),
        (-h, 0.0, 0.0),
        (h, 0.0, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (6, 7)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_mouth_slider_track_widget(name: str, travel: float, collection) -> bpy.types.Object:
    """Horizontal slider track line starting at origin along +X."""
    verts = [(0.0, 0.0, 0.0), (float(travel), 0.0, 0.0)]
    edges = [(0, 1)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_corner_box_widget(
    name: str,
    total_w: float,
    height: float,
    collection,
) -> bpy.types.Object:
    """Wide 3-bay box (left sq | center | right sq) with horizontal midline."""
    hw = float(total_w) * 0.5
    hh = float(height) * 0.5
    div = float(total_w) * 0.25
    verts = [
        (-hw, -hh, 0.0),
        (hw, -hh, 0.0),
        (hw, hh, 0.0),
        (-hw, hh, 0.0),
        (-hw, 0.0, 0.0),
        (hw, 0.0, 0.0),
        (-div, -hh, 0.0),
        (-div, hh, 0.0),
        (div, -hh, 0.0),
        (div, hh, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (6, 7), (8, 9)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_diamond_widget(name: str, radius: float, collection) -> bpy.types.Object:
    """Diamond handle wire centered at origin."""
    r = float(radius)
    verts = [(0.0, r, 0.0), (r, 0.0, 0.0), (0.0, -r, 0.0), (-r, 0.0, 0.0)]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_diamond_ring_widget(
    name: str,
    diamond_r: float,
    ring_r: float,
    collection,
) -> bpy.types.Object:
    """Diamond inside a circular ring for the Mode 2 Mouth center joystick."""
    dr = float(diamond_r)
    rr = float(ring_r)
    segments = 24
    verts = [(0.0, dr, 0.0), (dr, 0.0, 0.0), (0.0, -dr, 0.0), (-dr, 0.0, 0.0)]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
    base = len(verts)
    for idx in range(segments):
        angle = (2.0 * math.pi * idx) / segments
        verts.append((rr * math.cos(angle), rr * math.sin(angle), 0.0))
        edges.append((base + idx, base + ((idx + 1) % segments)))
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_dot_widget(name: str, radius: float, collection) -> bpy.types.Object:
    """Small circle with crosshair (+) matching the yellow Mode 2 micro-controls."""
    r = float(radius)
    segments = 16
    verts = []
    edges = []
    for idx in range(segments):
        angle = (2.0 * math.pi * idx) / segments
        verts.append((r * math.cos(angle), r * math.sin(angle), 0.0))
        edges.append((idx, (idx + 1) % segments))
    base = len(verts)
    verts.extend([(-r, 0.0, 0.0), (r, 0.0, 0.0), (0.0, -r, 0.0), (0.0, r, 0.0)])
    edges.extend([(base, base + 1), (base + 2, base + 3)])
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_onface_brow_widget(
    name: str,
    width: float,
    height: float,
    side: str,
    collection,
) -> bpy.types.Object:
    """Tapered eyebrow bar matching the yellow on-face brow controller."""
    hw = float(width) * 0.5
    hh = float(height) * 0.5
    sign = -1.0 if side == "R" else 1.0
    # Outer tip slightly higher, inner edge tapers downward toward nose.
    verts = [
        (sign * hw, hh * 0.9, 0.0),
        (-sign * hw, -hh * 0.25, 0.0),
        (-sign * hw * 0.82, -hh * 0.9, 0.0),
        (sign * hw * 0.15, hh * 0.35, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_onface_circle_widget(name: str, radius: float, collection) -> bpy.types.Object:
    """Small circle for red on-face brow-tip / outer-brow dots."""
    r = float(radius)
    segments = 16
    verts = [
        (r * math.cos((2.0 * math.pi * idx) / segments), r * math.sin((2.0 * math.pi * idx) / segments), 0.0)
        for idx in range(segments)
    ]
    edges = [(idx, (idx + 1) % segments) for idx in range(segments)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_onface_eye_widget(
    name: str,
    width: float,
    height: float,
    side: str,
    collection,
) -> bpy.types.Object:
    """Slanted trapezoid matching the blue on-face eye controller."""
    hw = float(width) * 0.5
    hh = float(height) * 0.5
    sign = -1.0 if side == "R" else 1.0
    verts = [
        (sign * hw, hh, 0.0),
        (-sign * hw * 0.85, hh * 0.55, 0.0),
        (-sign * hw * 0.95, -hh * 0.75, 0.0),
        (sign * hw * 0.6, -hh, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_onface_cheek_widget(
    name: str,
    width: float,
    height: float,
    collection,
) -> bpy.types.Object:
    """Crossed square / hourglass wire matching the blue on-face cheek controller."""
    hw = float(width) * 0.5
    hh = float(height) * 0.5
    verts = [
        (-hw, -hh, 0.0),
        (hw, -hh, 0.0),
        (hw, hh, 0.0),
        (-hw, hh, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (0, 2), (1, 3)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_onface_nose_widget(
    name: str,
    rx: float,
    ry: float,
    collection,
) -> bpy.types.Object:
    """Horizontal oval matching the green on-face nose controller."""
    segments = 24
    verts = [
        (float(rx) * math.cos((2.0 * math.pi * idx) / segments), float(ry) * math.sin((2.0 * math.pi * idx) / segments), 0.0)
        for idx in range(segments)
    ]
    edges = [(idx, (idx + 1) % segments) for idx in range(segments)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_onface_mouth_widget(
    name: str,
    width: float,
    depth: float,
    collection,
) -> bpy.types.Object:
    """Curved upward smile arc matching the blue on-face mouth controller."""
    hw = float(width) * 0.5
    d = float(depth)
    segments = 12
    verts = []
    edges = []
    for idx in range(segments + 1):
        t = (idx / segments) * 2.0 - 1.0
        x = t * hw
        y = d * (t * t - 0.5)
        verts.append((x, y, 0.0))
    for idx in range(segments):
        edges.append((idx, idx + 1))
    # Subtle lower rim for thickness matching the reference smile curve.
    base = len(verts)
    for idx in range(segments + 1):
        t = (idx / segments) * 2.0 - 1.0
        x = t * hw
        y = d * (t * t - 0.5) - d * 0.14 * (1.0 - t * t)
        verts.append((x, y, 0.0))
    for idx in range(segments):
        edges.append((base + idx, base + idx + 1))
    edges.append((0, base))
    edges.append((segments, base + segments))
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_of_brow_frame_widget(
    name: str,
    width: float,
    height: float,
    collection,
) -> bpy.types.Object:
    """Thin rectangular eyebrow master frame (purple)."""
    hw = float(width) * 0.5
    hh = float(height) * 0.5
    verts = [(-hw, -hh, 0.0), (hw, -hh, 0.0), (hw, hh, 0.0), (-hw, hh, 0.0)]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_of_arrow_box_widget(
    name: str,
    size: float,
    collection,
) -> bpy.types.Object:
    """Small square with 4 directional arrow ticks on its sides."""
    h = float(size) * 0.5
    t = h * 0.65
    w = h * 0.42
    verts = [
        (-h, -h, 0.0), (h, -h, 0.0), (h, h, 0.0), (-h, h, 0.0),
        # Up arrow
        (-w, h + t * 0.3, 0.0), (0.0, h + t, 0.0), (w, h + t * 0.3, 0.0),
        # Down arrow
        (-w, -h - t * 0.3, 0.0), (0.0, -h - t, 0.0), (w, -h - t * 0.3, 0.0),
        # Right arrow
        (h + t * 0.3, w, 0.0), (h + t, 0.0, 0.0), (h + t * 0.3, -w, 0.0),
        # Left arrow
        (-h - t * 0.3, w, 0.0), (-h - t, 0.0, 0.0), (-h - t * 0.3, -w, 0.0),
    ]
    edges = [
        (0, 1), (1, 2), (2, 3), (3, 0),
        (4, 5), (5, 6),
        (7, 8), (8, 9),
        (10, 11), (11, 12),
        (13, 14), (14, 15),
    ]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_of_circle_cross_widget(
    name: str,
    radius: float,
    collection,
) -> bpy.types.Object:
    """Small circle with crosshair for mid-eyebrow control."""
    return create_m2_dot_widget(name, radius, collection)


def create_m2_of_lid_chevron_widget(
    name: str,
    width: float,
    arch: float,
    point_up: bool,
    collection,
) -> bpy.types.Object:
    """Compact triangle arrow for upper (up-pointing) or lower (down-pointing) eyelid."""
    hw = float(width) * 0.5
    h = float(arch)
    sign = 1.0 if point_up else -1.0
    base_y = -h * 0.35 * sign
    tip_y = h * 0.65 * sign
    verts = [
        (-hw, base_y, 0.0),
        (hw, base_y, 0.0),
        (0.0, tip_y, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 0)]
    return _create_wire_object(name, verts, edges, [], collection)


def _pill_outline(width: float, height: float, arc_segs: int = 6):
    r = float(height) * 0.5
    straight = max(0.0, float(width) * 0.5 - r)
    verts = []
    for idx in range(arc_segs + 1):
        ang = -0.5 * math.pi + (math.pi * idx) / arc_segs
        verts.append((straight + r * math.cos(ang), r * math.sin(ang), 0.0))
    for idx in range(arc_segs + 1):
        ang = 0.5 * math.pi + (math.pi * idx) / arc_segs
        verts.append((-straight + r * math.cos(ang), r * math.sin(ang), 0.0))
    total = len(verts)
    edges = [(idx, (idx + 1) % total) for idx in range(total)]
    return verts, edges


def create_m2_of_pill_widget(
    name: str,
    width: float,
    height: float,
    collection,
) -> bpy.types.Object:
    """Horizontal rounded capsule/pill for nose-bridge emotes and under-chin presets."""
    verts, edges = _pill_outline(width, height, arc_segs=6)
    return _create_wire_object(name, verts, edges, [], collection)


def _add_polyline(verts: list, edges: list, pts, closed: bool = False) -> None:
    base = len(verts)
    verts.extend((float(x), float(y), 0.0) for x, y in pts)
    count = len(pts)
    for idx in range(count - 1):
        edges.append((base + idx, base + idx + 1))
    if closed and count > 2:
        edges.append((base + count - 1, base))


def create_m2_preset_icon_pill_widget(
    name: str,
    width: float,
    height: float,
    icon_type: str,
    collection,
) -> bpy.types.Object:
    """Pill outline containing a crisp 2D wireframe pictogram for a quick preset."""
    verts, edges = _pill_outline(width, height, arc_segs=5)
    h = float(height) * 0.34
    w = min(float(width) * 0.30, h * 1.9)

#   Let AI Cook Here!
    if icon_type == "smile":
        # Happy ^ ^ eyes + 5-segment upward smile arc
        _add_polyline(verts, edges, [(-w * 0.65, h * 0.2), (-w * 0.38, h * 0.7), (-w * 0.12, h * 0.2)])
        _add_polyline(verts, edges, [(w * 0.12, h * 0.2), (w * 0.38, h * 0.7), (w * 0.65, h * 0.2)])
        arc = [(-w * 0.62 + w * 1.24 * (i / 4.0), -h * 0.25 - h * 0.55 * math.sin(math.pi * i / 4.0)) for i in range(5)]
        _add_polyline(verts, edges, arc)
    elif icon_type == "angry":
        # Inward V-brows (\ /) + short flat frown
        _add_polyline(verts, edges, [(-w * 0.72, h * 0.68), (-w * 0.14, h * 0.10)])
        _add_polyline(verts, edges, [(w * 0.72, h * 0.68), (w * 0.14, h * 0.10)])
        _add_polyline(verts, edges, [(-w * 0.45, -h * 0.65), (0.0, -h * 0.38), (w * 0.45, -h * 0.65)])
    elif icon_type == "sad":
        # Outward drooping brows (/ \) + downward frown + tiny tear diamond
        _add_polyline(verts, edges, [(-w * 0.70, h * 0.18), (-w * 0.16, h * 0.68)])
        _add_polyline(verts, edges, [(w * 0.70, h * 0.18), (w * 0.16, h * 0.68)])
        arc = [(-w * 0.52 + w * 1.04 * (i / 4.0), -h * 0.75 + h * 0.42 * math.sin(math.pi * i / 4.0)) for i in range(5)]
        _add_polyline(verts, edges, arc)
        tx, ty, tr = w * 0.62, -h * 0.22, h * 0.28
        _add_polyline(verts, edges, [(tx, ty + tr), (tx + tr * 0.7, ty), (tx, ty - tr), (tx - tr * 0.7, ty)], closed=True)
    elif icon_type == "surprised":
        # Raised brow arcs + 8-segment O mouth
        _add_polyline(verts, edges, [(-w * 0.66, h * 0.38), (-w * 0.38, h * 0.78), (-w * 0.12, h * 0.38)])
        _add_polyline(verts, edges, [(w * 0.12, h * 0.38), (w * 0.38, h * 0.78), (w * 0.66, h * 0.38)])
        r = h * 0.42
        ring = [(r * math.cos(2.0 * math.pi * i / 8.0), -h * 0.36 + r * math.sin(2.0 * math.pi * i / 8.0)) for i in range(8)]
        _add_polyline(verts, edges, ring, closed=True)
    elif icon_type == "wink_cat":
        # > wink chevron + small circle eye + w cat mouth
        _add_polyline(verts, edges, [(-w * 0.68, h * 0.62), (-w * 0.22, h * 0.34), (-w * 0.68, h * 0.06)])
        r = h * 0.25
        ring = [(w * 0.42 + r * math.cos(2.0 * math.pi * i / 6.0), h * 0.34 + r * math.sin(2.0 * math.pi * i / 6.0)) for i in range(6)]
        _add_polyline(verts, edges, ring, closed=True)
        _add_polyline(verts, edges, [(-w * 0.56, -h * 0.28), (-w * 0.28, -h * 0.72), (0.0, -h * 0.35), (w * 0.28, -h * 0.72), (w * 0.56, -h * 0.28)])
    elif icon_type == "blush":
        # 3 diagonal hatch lines left & right + gentle smile
        for side in (-1.0, 1.0):
            cx = side * w * 0.58
            for off in (-0.22, 0.0, 0.22):
                ox = cx + off * w * 0.85
                _add_polyline(verts, edges, [(ox - h * 0.16, -h * 0.02), (ox + h * 0.16, h * 0.52)])
        _add_polyline(verts, edges, [(-w * 0.32, -h * 0.38), (0.0, -h * 0.68), (w * 0.32, -h * 0.38)])
    elif icon_type == "jito":
        # Flat half-closed lid bars + neutral dash mouth
        _add_polyline(verts, edges, [(-w * 0.72, h * 0.36), (-w * 0.16, h * 0.36)])
        _add_polyline(verts, edges, [(w * 0.16, h * 0.36), (w * 0.72, h * 0.36)])
        _add_polyline(verts, edges, [(-w * 0.30, -h * 0.44), (w * 0.30, -h * 0.44)])
    elif icon_type == "starry":
        # Two 4-point star sparkles + open smile arc
        for sx in (-w * 0.42, w * 0.42):
            sy, sr, ir = h * 0.30, h * 0.42, h * 0.15
            star = []
            for i in range(8):
                ang = i * math.pi * 0.25
                rad = sr if (i % 2 == 0) else ir
                star.append((sx + rad * math.cos(ang), sy + rad * math.sin(ang)))
            _add_polyline(verts, edges, star, closed=True)
        _add_polyline(verts, edges, [(-w * 0.42, -h * 0.34), (0.0, -h * 0.74), (w * 0.42, -h * 0.34)])

    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_of_center_pill_widget(
    name: str,
    width: float,
    height: float,
    icon_type: str,
    collection,
) -> bpy.types.Object:
    """Nose-bridge emote pill with compact center pictogram (furrow / star / blush)."""
    verts, edges = _pill_outline(width, height, arc_segs=5)
    h = float(height) * 0.32
    w = min(float(width) * 0.30, h * 2.2)

    if icon_type == "furrow":
        for ox in (-w * 0.48, 0.0, w * 0.48):
            _add_polyline(verts, edges, [(ox, -h * 0.85), (ox, h * 0.85)])
    elif icon_type == "star":
        sr, ir = h * 1.0, h * 0.34
        star = []
        for i in range(8):
            ang = i * math.pi * 0.25
            rad = sr if (i % 2 == 0) else ir
            star.append((rad * math.cos(ang), rad * math.sin(ang)))
        _add_polyline(verts, edges, star, closed=True)
    elif icon_type == "blush":
        for ox in (-w * 0.48, 0.0, w * 0.48):
            _add_polyline(verts, edges, [(ox - h * 0.32, -h * 0.72), (ox + h * 0.32, h * 0.72)])

    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_of_mouth_rect_widget(
    name: str,
    width: float,
    height: float,
    collection,
) -> bpy.types.Object:
    """Center mouth red rectangle with a horizontal lip-split line."""
    hw = float(width) * 0.5
    hh = float(height) * 0.5
    verts = [
        (-hw, -hh, 0.0), (hw, -hh, 0.0), (hw, hh, 0.0), (-hw, hh, 0.0),
        (-hw * 0.85, 0.0, 0.0), (hw * 0.85, 0.0, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5)]
    return _create_wire_object(name, verts, edges, [], collection)

# aelah kontol ribed banget asuk
def create_m2_overflow_track_box_widget(
    name: str,
    travel: float,
    box_h: float,
    cap_size: float,
    collection,
) -> bpy.types.Object:
    """Sleek horizontal rectangular wireframe track box for Mode 2 overflow sliders."""
    half_cap = float(cap_size) * 0.52
    hh = float(box_h) * 0.5
    x0 = -half_cap
    x1 = float(travel) + half_cap
    verts = [
        (x0, -hh, 0.0),
        (x1, -hh, 0.0),
        (x1, hh, 0.0),
        (x0, hh, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_merged_board_frame_widget(
    name: str,
    min_x: float,
    min_y: float,
    max_x: float,
    max_y: float,
    m: dict,
    overflow: dict,
    collection,
    active_joy_keys: Optional[set[str]] = None,
) -> bpy.types.Object:
    verts = [
        (min_x, min_y, 0.0),
        (max_x, min_y, 0.0),
        (max_x, max_y, 0.0),
        (min_x, max_y, 0.0),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0)]

    def _add_quad_grid(cx: float, cy: float, size: float) -> None:
        h = float(size) * 0.5
        b = len(verts)
        verts.extend([
            (cx - h, cy - h, 0.0),
            (cx + h, cy - h, 0.0),
            (cx + h, cy + h, 0.0),
            (cx - h, cy + h, 0.0),
            (cx, cy - h, 0.0),
            (cx, cy + h, 0.0),
            (cx - h, cy, 0.0),
            (cx + h, cy, 0.0),
        ])
        edges.extend([
            (b, b + 1), (b + 1, b + 2), (b + 2, b + 3), (b + 3, b),
            (b + 4, b + 5), (b + 6, b + 7),
        ])

    if active_joy_keys is None or "joy_eyebrows" in active_joy_keys:
        _add_quad_grid(*m["brow_pos"], m["small_box"])
    if active_joy_keys is None or "joy_eyes" in active_joy_keys:
        _add_quad_grid(*m["eye_pos"], m["small_box"])
    if active_joy_keys is None or "joy_mouth" in active_joy_keys:
        _add_quad_grid(*m["mouth_pos"], m["mouth_box"])

    sx = float(m["slider_x"])
    st = float(m["slider_travel"])
    for idx, sy in enumerate(m["slider_ys"], start=1):
        if active_joy_keys is not None and f"sld_mouth_{idx}" not in active_joy_keys:
            continue
        b = len(verts)
        verts.extend([(sx, float(sy), 0.0), (sx + st, float(sy), 0.0)])
        edges.append((b, b + 1))

    if active_joy_keys is None or "corner_r" in active_joy_keys or "corner_l" in active_joy_keys:
        ccx, ccy = m["corner_pos"]
        hw = float(m["corner_w"]) * 0.5
        hh = float(m["corner_h"]) * 0.5
        div = float(m["corner_w"]) * 0.25
        b = len(verts)
        verts.extend([
            (ccx - hw, ccy - hh, 0.0),
            (ccx + hw, ccy - hh, 0.0),
            (ccx + hw, ccy + hh, 0.0),
            (ccx - hw, ccy + hh, 0.0),
            (ccx - hw, ccy, 0.0),
            (ccx + hw, ccy, 0.0),
            (ccx - div, ccy - hh, 0.0),
            (ccx - div, ccy + hh, 0.0),
            (ccx + div, ccy - hh, 0.0),
            (ccx + div, ccy + hh, 0.0),
        ])
        edges.extend([
            (b, b + 1), (b + 1, b + 2), (b + 2, b + 3), (b + 3, b),
            (b + 4, b + 5), (b + 6, b + 7), (b + 8, b + 9),
        ])

    ov_items = overflow.get("items") or ()
    if ov_items:
        ov_travel = float(overflow.get("travel", 0.034))
        half_cap = float(overflow.get("cap_size", 0.014)) * 0.52
        hh_ov = float(overflow.get("track_h", 0.0155)) * 0.5
        for item in ov_items:
            ix = float(item["x"])
            iy = float(item["y"])
            x0 = ix - half_cap
            x1 = ix + ov_travel + half_cap
            b = len(verts)
            verts.extend([
                (x0, iy - hh_ov, 0.0),
                (x1, iy - hh_ov, 0.0),
                (x1, iy + hh_ov, 0.0),
                (x0, iy + hh_ov, 0.0),
            ])
            edges.extend([(b, b + 1), (b + 1, b + 2), (b + 2, b + 3), (b + 3, b)])

    return _create_wire_object(name, verts, edges, [], collection)


def _rounded_square_outline(size: float, bevel: float = 0.22):
    hs = float(size) * 0.5
    b = hs * float(bevel)
    pts = [
        (-hs + b, -hs), (hs - b, -hs),
        (hs, -hs + b), (hs, hs - b),
        (hs - b, hs), (-hs + b, hs),
        (-hs, hs - b), (-hs, -hs + b),
    ]
    verts = [(x, y, 0.0) for x, y in pts]
    edges = [(i, (i + 1) % 8) for i in range(8)]
    return verts, edges


def create_m2_overflow_icon_cap_widget(
    name: str,
    size: float,
    icon_type: str,
    collection,
) -> bpy.types.Object:
    """Rounded-square slider cap with a miniature 2D wireframe pictogram inside."""
    verts, edges = _rounded_square_outline(size, bevel=0.28)
    r = float(size) * 0.30

    if icon_type == "brow_happy":
        _add_polyline(verts, edges, [(-r * 0.95, -r * 0.25), (0.0, r * 0.55), (r * 0.95, -r * 0.25)])
    elif icon_type == "brow_angry":
        _add_polyline(verts, edges, [(-r * 0.95, r * 0.52), (r * 0.95, -r * 0.36)])
    elif icon_type == "brow_sad":
        _add_polyline(verts, edges, [(-r * 0.95, -r * 0.36), (r * 0.95, r * 0.52)])
    elif icon_type == "brow_up":
        _add_polyline(verts, edges, [(-r * 0.90, 0.0), (0.0, r * 0.78), (r * 0.90, 0.0)])
    elif icon_type == "brow_down":
        _add_polyline(verts, edges, [(-r * 0.95, -r * 0.22), (r * 0.95, -r * 0.22)])
    elif icon_type == "brow_furrow":
        _add_polyline(verts, edges, [(-r * 0.36, -r * 0.68), (-r * 0.36, r * 0.68)])
        _add_polyline(verts, edges, [(r * 0.36, -r * 0.68), (r * 0.36, r * 0.68)])
    elif icon_type == "brow_default":
        _add_polyline(verts, edges, [(-r * 0.95, -r * 0.08), (0.0, r * 0.28), (r * 0.95, -r * 0.08)])
    elif icon_type == "eye_wink":
        _add_polyline(verts, edges, [(-r * 0.72, r * 0.65), (r * 0.68, 0.0), (-r * 0.72, -r * 0.65)])
    elif icon_type == "eye_smile":
        arc = [(-r * 0.92 + r * 1.84 * (i / 4.0), -r * 0.32 + r * 0.88 * math.sin(math.pi * i / 4.0)) for i in range(5)]
        _add_polyline(verts, edges, arc)
    elif icon_type == "eye_jito":
        _add_polyline(verts, edges, [(-r * 0.95, r * 0.32), (r * 0.95, r * 0.32)])
        arc = [(-r * 0.75 + r * 1.50 * (i / 4.0), r * 0.32 - r * 0.82 * math.sin(math.pi * i / 4.0)) for i in range(5)]
        _add_polyline(verts, edges, arc)
    elif icon_type == "eye_wide":
        ring = [(r * 0.78 * math.cos(2.0 * math.pi * i / 8.0), r * 0.78 * math.sin(2.0 * math.pi * i / 8.0)) for i in range(8)]
        _add_polyline(verts, edges, ring, closed=True)
    elif icon_type == "eye_pupil":
        ring = [(r * 0.82 * math.cos(2.0 * math.pi * i / 8.0), r * 0.82 * math.sin(2.0 * math.pi * i / 8.0)) for i in range(8)]
        _add_polyline(verts, edges, ring, closed=True)
        pr = r * 0.28
        _add_polyline(verts, edges, [(0.0, pr), (pr, 0.0), (0.0, -pr), (-pr, 0.0)], closed=True)
    elif icon_type == "eye_close":
        _add_polyline(verts, edges, [(-r * 0.92, 0.0), (r * 0.92, 0.0)])
    elif icon_type == "eye_default":
        _add_polyline(verts, edges, [(-r * 0.95, 0.0), (0.0, r * 0.56), (r * 0.95, 0.0), (0.0, -r * 0.56)], closed=True)
    elif icon_type == "lip_smile":
        arc = [(-r * 0.90 + r * 1.80 * (i / 4.0), r * 0.18 - r * 0.78 * math.sin(math.pi * i / 4.0)) for i in range(5)]
        _add_polyline(verts, edges, arc)
    elif icon_type == "lip_cat":
        _add_polyline(verts, edges, [(-r * 0.95, r * 0.22), (-r * 0.48, -r * 0.52), (0.0, r * 0.12), (r * 0.48, -r * 0.52), (r * 0.95, r * 0.22)])
    elif icon_type == "lip_frown":
        arc = [(-r * 0.90 + r * 1.80 * (i / 4.0), -r * 0.28 + r * 0.78 * math.sin(math.pi * i / 4.0)) for i in range(5)]
        _add_polyline(verts, edges, arc)
    elif icon_type == "lip_triangle":
        _add_polyline(verts, edges, [(-r * 0.75, -r * 0.55), (r * 0.75, -r * 0.55), (0.0, r * 0.68)], closed=True)
    elif icon_type == "lip_box":
        _add_polyline(verts, edges, [(-r * 0.72, -r * 0.42), (r * 0.72, -r * 0.42), (r * 0.72, r * 0.42), (-r * 0.72, r * 0.42)], closed=True)
    elif icon_type == "lip_tongue":
        _add_polyline(verts, edges, [(-r * 0.85, r * 0.28), (r * 0.85, r * 0.28)])
        arc = [(-r * 0.42 + r * 0.84 * (i / 4.0), r * 0.28 - r * 0.92 * math.sin(math.pi * i / 4.0)) for i in range(5)]
        _add_polyline(verts, edges, arc)
    elif icon_type == "lip_default":
        _add_polyline(verts, edges, [(-r * 0.88, 0.0), (r * 0.88, 0.0)])
    elif icon_type == "vowel_a":
        ring = [(r * 0.52 * math.cos(2.0 * math.pi * i / 8.0), r * 0.85 * math.sin(2.0 * math.pi * i / 8.0)) for i in range(8)]
        _add_polyline(verts, edges, ring, closed=True)
    elif icon_type == "vowel_i":
        ring = [(r * 0.90 * math.cos(2.0 * math.pi * i / 8.0), r * 0.34 * math.sin(2.0 * math.pi * i / 8.0)) for i in range(8)]
        _add_polyline(verts, edges, ring, closed=True)
    elif icon_type == "vowel_u":
        ring = [(r * 0.40 * math.cos(2.0 * math.pi * i / 6.0), r * 0.40 * math.sin(2.0 * math.pi * i / 6.0)) for i in range(6)]
        _add_polyline(verts, edges, ring, closed=True)
    elif icon_type == "vowel_e":
        ring = [(r * 0.80 * math.cos(2.0 * math.pi * i / 8.0), r * 0.50 * math.sin(2.0 * math.pi * i / 8.0)) for i in range(8)]
        _add_polyline(verts, edges, ring, closed=True)
    elif icon_type == "vowel_o":
        ring = [(r * 0.68 * math.cos(2.0 * math.pi * i / 8.0), r * 0.68 * math.sin(2.0 * math.pi * i / 8.0)) for i in range(8)]
        _add_polyline(verts, edges, ring, closed=True)
    elif icon_type == "emote_star":
        sr, ir = r * 0.88, r * 0.30
        star = [
            ((sr if i % 2 == 0 else ir) * math.cos(i * math.pi * 0.25), (sr if i % 2 == 0 else ir) * math.sin(i * math.pi * 0.25))
            for i in range(8)
        ]
        _add_polyline(verts, edges, star, closed=True)
    elif icon_type == "emote_heart":
        _add_polyline(verts, edges, [
            (0.0, -r * 0.72), (-r * 0.82, r * 0.12), (-r * 0.45, r * 0.68),
            (0.0, r * 0.25), (r * 0.45, r * 0.68), (r * 0.82, r * 0.12),
        ], closed=True)
    elif icon_type == "emote_blush":
        for ox in (-r * 0.52, 0.0, r * 0.52):
            _add_polyline(verts, edges, [(ox - r * 0.24, -r * 0.58), (ox + r * 0.24, r * 0.58)])
    elif icon_type == "emote_sweat":
        _add_polyline(verts, edges, [(0.0, r * 0.82), (r * 0.48, -r * 0.22), (0.0, -r * 0.72), (-r * 0.48, -r * 0.22)], closed=True)
    elif icon_type == "emote_dizzy":
        _add_polyline(verts, edges, [(-r * 0.65, -r * 0.65), (r * 0.65, r * 0.65)])
        _add_polyline(verts, edges, [(-r * 0.65, r * 0.65), (r * 0.65, -r * 0.65)])
    elif icon_type == "emote_dark":
        for ox in (-r * 0.48, 0.0, r * 0.48):
            _add_polyline(verts, edges, [(ox, -r * 0.68), (ox, r * 0.68)])
    else:
        dr = r * 0.68
        _add_polyline(verts, edges, [(0.0, dr), (dr, 0.0), (0.0, -dr), (-dr, 0.0)], closed=True)

    return _create_wire_object(name, verts, edges, [], collection)


def create_m2_of_jaw_arc_widget(
    name: str,
    width: float,
    depth: float,
    collection,
) -> bpy.types.Object:
    """Yellow curved U-arc below lower lip for jaw control."""
    return create_m2_onface_mouth_widget(name, width, depth, collection)


def _get_or_create_label_material(
    name: str,
    rgba: tuple[float, float, float, float],
) -> bpy.types.Material:
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name=name)
    mat.diffuse_color = rgba
    mat.roughness = 1.0
    mat.use_backface_culling = False
    if getattr(mat, "node_tree", None) is None:
        mat.use_nodes = True
    node_tree = mat.node_tree
    if node_tree is not None:
        nodes = node_tree.nodes
        links = node_tree.links
        nodes.clear()
        emission = nodes.new("ShaderNodeEmission")
        emission.inputs["Color"].default_value = rgba
        emission.inputs["Strength"].default_value = 1.0
        output = nodes.new("ShaderNodeOutputMaterial")
        links.new(emission.outputs["Emission"], output.inputs["Surface"])
    return mat


def cleanup_unused_label_materials() -> None:
    for mat_name in (LABEL_MAT_FACE, LABEL_MAT_MOUTH):
        mat = bpy.data.materials.get(mat_name)
        if mat is not None and mat.users == 0:
            bpy.data.materials.remove(mat)


def _create_text_meshes(context, requests, resolution_u: int = 3) -> list:
    """Convert (name, text, size, align_x) requests to meshes with one depsgraph update.

    Temporary FONT curves, objects and any font datablock loaded by them are removed
    before returning so no orphan data is left behind.
    """
    fonts_before = set(bpy.data.fonts)
    scene_root = context.scene.collection
    temps = []
    for name, text_str, size, align_x in requests:
        curve = bpy.data.curves.new(name=f"{name}_tmp", type="FONT")
        curve.resolution_u = int(resolution_u)
        curve.body = text_str
        curve.size = size
        curve.align_x = align_x
        obj = bpy.data.objects.new(f"{name}_tmp", curve)
        scene_root.objects.link(obj)
        temps.append((name, obj, curve))

    meshes = []
    try:
        context.view_layer.update()
        depsgraph = context.evaluated_depsgraph_get()
        for name, obj, _curve in temps:
            eval_obj = obj.evaluated_get(depsgraph)
            mesh = bpy.data.meshes.new_from_object(eval_obj)
            mesh.name = name
            meshes.append(mesh)
    finally:
        for _name, obj, curve in temps:
            bpy.data.objects.remove(obj, do_unlink=True)
            bpy.data.curves.remove(curve)
        for font in list(bpy.data.fonts):
            if font not in fonts_before and font.users == 0:
                bpy.data.fonts.remove(font)
    return meshes


def create_board_text_mesh(
    context,
    name: str,
    text_str: str,
    size: float,
    align_x: str = "CENTER",
    resolution_u: int = 3,
) -> bpy.types.Mesh:
    return _create_text_meshes(
        context, [(name, text_str, size, align_x)], resolution_u=resolution_u
    )[0]


def build_merged_board_labels_object(
    context,
    char_name: str,
    label_specs: Sequence[TextLabelSpec],
    board_armature: bpy.types.Object,
    board_root_bone_name: str = "Board_Root",
    board_root_length: float = 0.1,
    target_collection: Optional[bpy.types.Collection] = None,
    label_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0),
    material_name: str = LABEL_MAT_FACE,
    resolution_u: int = 3,
) -> bpy.types.Object:
    """Merge every board label into one non-selectable mesh parented to Board_Root.

    Label (x, y) are board coordinates relative to the Board_Root head, so with the
    parent inverse cancelling the bone length the vertices land at world
    head + (x, 0, y) on the X-Z plane, facing the front camera.
    """
    obj_name = f"{LABELS_OBJECT_PREFIX}{char_name}"
    requests = [
        (f"{obj_name}_{index}", spec.text, spec.size, spec.align_x)
        for index, spec in enumerate(label_specs)
    ]
    text_meshes = _create_text_meshes(context, requests, resolution_u=resolution_u) if requests else []

    co_chunks = []
    loop_v_chunks = []
    loop_start_chunks = []
    loop_total_chunks = []
    vert_offset = 0
    loop_offset = 0

    for spec, mesh in zip(label_specs, text_meshes):
        nv = len(mesh.vertices)
        nl = len(mesh.loops)
        npoly = len(mesh.polygons)
        if nv > 0 and nl > 0 and npoly > 0:
            co = np.empty(nv * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", co)
            co = co.reshape(nv, 3)
            co[:, 0] += spec.x
            co[:, 1] += spec.y
            co_chunks.append(co)

            v_idx = np.empty(nl, dtype=np.int32)
            mesh.loops.foreach_get("vertex_index", v_idx)
            v_idx += vert_offset
            loop_v_chunks.append(v_idx)

            l_start = np.empty(npoly, dtype=np.int32)
            mesh.polygons.foreach_get("loop_start", l_start)
            l_start += loop_offset
            loop_start_chunks.append(l_start)

            l_total = np.empty(npoly, dtype=np.int32)
            mesh.polygons.foreach_get("loop_total", l_total)
            loop_total_chunks.append(l_total)

            vert_offset += nv
            loop_offset += nl
        bpy.data.meshes.remove(mesh)

    merged = bpy.data.meshes.new(obj_name)
    if co_chunks:
        all_co = np.concatenate(co_chunks, axis=0)
        all_v_idx = np.concatenate(loop_v_chunks)
        all_l_start = np.concatenate(loop_start_chunks)
        all_l_total = np.concatenate(loop_total_chunks)

        merged.vertices.add(len(all_co))
        merged.loops.add(len(all_v_idx))
        merged.polygons.add(len(all_l_start))
        merged.vertices.foreach_set("co", all_co.ravel())
        merged.loops.foreach_set("vertex_index", all_v_idx)
        merged.polygons.foreach_set("loop_start", all_l_start)
        merged.polygons.foreach_set("loop_total", all_l_total)
        merged.update(calc_edges=True)
    else:
        merged.update()

    label_mat = _get_or_create_label_material(material_name, label_color)
    merged.materials.append(label_mat)

    labels_obj = bpy.data.objects.new(obj_name, merged)
    collection = target_collection
    if collection is None:
        collection = board_armature.users_collection[0] if board_armature.users_collection else context.scene.collection
    collection.objects.link(labels_obj)

    labels_obj.parent = board_armature
    labels_obj.parent_type = "BONE"
    labels_obj.parent_bone = board_root_bone_name
    labels_obj.matrix_parent_inverse = Matrix.Translation((0.0, -board_root_length, 0.0))
    labels_obj.matrix_basis = Matrix.Identity(4)
    labels_obj.color = label_color
    labels_obj.show_in_front = True
    labels_obj.display_type = "SOLID"
    labels_obj.visible_shadow = False
    labels_obj.hide_select = True
    labels_obj.hide_render = True
    return labels_obj
