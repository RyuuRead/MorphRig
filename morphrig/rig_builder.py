# SPDX-License-Identifier: GPL-3.0-or-later
"""Facial board layout, armature construction, drivers and board maintenance."""

from contextlib import contextmanager
import json
from dataclasses import dataclass, field
from typing import Mapping, Optional, Sequence

import bpy
from mathutils import Matrix, Vector

from . import compat, mmr_bridge, semantic_mapper, widget_factory
from .semantic_mapper import ROW_ORDER, ControlSlot, PairedControlGroup
from .widget_factory import TextLabelSpec

BOARD_PREFIX = "MorphRig_Board_"
BOARD_ROOT_NAME = "Board_Root"
EMBEDDED_FACE_ROOT_NAME = "MorphRig_Face_Root"
EMBEDDED_MOUTH_ROOT_NAME = "MorphRig_Mouth_Root"
EMBEDDED_JOYSTICK_ROOT_NAME = "MorphRig_Joystick_Root"
EMBEDDED_ONFACE_ROOT_NAME = "MorphRig_FaceOverlay_Root"
EMBEDDED_COLLECTION_PREFIX = "MorphRig: "
M2_BOARD_COLLECTION = "MorphRig: Mode2 Board"
M2_CONTROLS_COLLECTION = "MorphRig: Mode2 Controls"
M2_ONFACE_COLLECTION = "MorphRig: OnFace"
ONFACE_BOARD_PREFIX = "MorphRig_OnFace_"
BOARD_COLLECTION = "Board"
TRACKS_COLLECTION = "Tracks"
FADER_PREFIX = "Fader_"
TRACK_PREFIX = "Track_"
LIMIT_CONSTRAINT_NAME = "MorphRig_Limit"
FOLLOW_HEAD_LOC_CONSTRAINT_NAME = "MorphRig_Follow_Head_Loc"
FOLLOW_HEAD_ROT_CONSTRAINT_NAME = "MorphRig_Follow_Head_Rot"

# Blender ID and bone names hold at most 63 UTF-8 bytes.
_MAX_NAME_BYTES = 63
_CHAR_NAME_BYTES = _MAX_NAME_BYTES - len(widget_factory.WIDGET_COLLECTION_PREFIX) - len("_Mouth")
FACE_RIG_SCALE = 1.2
MOUTH_RIG_SCALE = 1.15
SECTION_SUB_COLUMNS = 2
MOUTH_ROWS = ("Lips", "Vowels")
FACE_ROWS = ("Eyebrows", "Eyes", "Emotes", "Extra")
_PRIMARY_VOWELS = ("A", "I", "U", "E", "O")
_ROW_HEADERS = {
    "Eyebrows": "EYEBROWS",
    "Eyes": "EYES",
    "Lips": "LIPS",
    "Vowels": "VOWELS",
    "Emotes": "EMOTES",
    "Extra": "EXTRAS",
}
_MOUTH_JOYSTICK_AXES = {
    "I": ("LOC_X", 1.0),
    "U": ("LOC_X", -1.0),
    "O": ("LOC_Y", 1.0),
    "E": ("LOC_Y", -1.0),
}
_KUCHISYNC_MOUTH_KEYS = frozenset(
    semantic_mapper.normalize_shape_key_name(key) for key in ("ワ", "ワ1", "ワ2", "口")
)


@dataclass
class FaderPlacement:
    row: str
    label: str
    side: str
    shape_key_name: str
    x: float
    z: float
    is_horizontal: bool = True

    @property
    def track_bottom(self) -> float:
        return self.z


@dataclass
class BoardLayout:
    width: float
    height: float
    track_height: float
    scale: float
    faders: list = field(default_factory=list)
    labels: list = field(default_factory=list)


def _ordered_rows(grouped: Mapping[str, Sequence[PairedControlGroup]]) -> list:
    rows = [row for row in ROW_ORDER if grouped.get(row)]
    rows.extend(row for row in grouped if row not in ROW_ORDER and grouped.get(row))
    return rows


def _flatten_category_items(groups: Sequence[PairedControlGroup]) -> list:
    items = []
    for group in groups:
        if group.is_paired:
            items.append((f"{group.display_label}_R", "R", group.right_slot.shape_key_name))
            items.append((f"{group.display_label}_L", "L", group.left_slot.shape_key_name))
            continue
        slot = group.center_slot or group.right_slot or group.left_slot
        if slot is not None:
            items.append((group.display_label, slot.side, slot.shape_key_name))
    return items


def _split_section_lanes(items: list) -> tuple[list, list, int]:
    if SECTION_SUB_COLUMNS <= 1:
        return items, [], len(items)
    left_count = (len(items) + 1) // SECTION_SUB_COLUMNS
    if (
        0 < left_count < len(items)
        and items[left_count - 1][1] == "R"
        and items[left_count][1] == "L"
        and items[left_count - 1][0][:-2] == items[left_count][0][:-2]
    ):
        left_count += 1
    left_items = items[:left_count]
    right_items = items[left_count:]
    return left_items, right_items, max(len(left_items), len(right_items))


def calculate_board_layout(
    grouped: Mapping[str, Sequence[PairedControlGroup]],
    scale: float = 1.0,
    track_height: float = 0.12,
    base_font: Optional[float] = None,
) -> BoardLayout:
    """Lay out categories top to bottom with two side-by-side slider lanes per section."""
    slot_size = base_font if base_font is not None else 0.0105 * scale
    header_size = 1.28 * slot_size if base_font is not None else 0.0135 * scale
    row_pitch = 0.016 * scale
    category_gap = 0.012 * scale
    label_col_width = 0.090 * scale
    effective_track_height = track_height * 0.55 * scale
    margin = 0.018 * scale
    sub_col_width = label_col_width + effective_track_height
    sub_col_gap = 0.024 * scale

    sections = []
    has_multi_item_section = False
    for row in _ordered_rows(grouped):
        items = _flatten_category_items(grouped[row])
        if not items:
            continue
        if len(items) > 1:
            has_multi_item_section = True
        left_items, right_items, section_item_rows = _split_section_lanes(items)
        sections.append((row, _ROW_HEADERS.get(row, row.upper()), left_items, right_items, section_item_rows))

    used_lanes = 2 if (SECTION_SUB_COLUMNS > 1 and has_multi_item_section) else 1
    num_categories = len(sections)
    total_rows = sum(1 + section_item_rows for _, _, _, _, section_item_rows in sections)
    height = 2.0 * margin + total_rows * row_pitch + max(0, num_categories - 1) * category_gap
    width = 2.0 * margin + used_lanes * sub_col_width + max(0, used_lanes - 1) * sub_col_gap

    layout = BoardLayout(
        width=width,
        height=height,
        track_height=effective_track_height,
        scale=scale,
    )
    label_x0 = margin
    slider_x0 = margin + label_col_width
    label_x1 = margin + sub_col_width + sub_col_gap
    slider_x1 = label_x1 + label_col_width

    y_top = height - margin
    for cat_idx, (row_name, header_text, left_items, right_items, section_item_rows) in enumerate(sections):
        if cat_idx > 0:
            y_top -= category_gap
        header_center_z = y_top - 0.5 * row_pitch
        layout.labels.append(
            TextLabelSpec(header_text, label_x0, header_center_z - 0.35 * header_size, header_size, "LEFT")
        )
        y_top -= row_pitch

        for lane_items, label_x, slider_x in (
            (left_items, label_x0, slider_x0),
            (right_items, label_x1, slider_x1),
        ):
            for row_idx, (label_text, side, shape_key_name) in enumerate(lane_items):
                row_center_z = y_top - (row_idx + 0.5) * row_pitch
                layout.labels.append(
                    TextLabelSpec(label_text, label_x, row_center_z - 0.35 * slot_size, slot_size, "LEFT")
                )
                layout.faders.append(
                    FaderPlacement(
                        row=row_name,
                        label=label_text,
                        side=side,
                        shape_key_name=shape_key_name,
                        x=slider_x,
                        z=row_center_z,
                        is_horizontal=True,
                    )
                )

        y_top -= section_item_rows * row_pitch

    return layout


def _truncate_bytes(text: str, limit: int) -> str:
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    return data[:limit].decode("utf-8", errors="ignore")


def _sanitize_token(text: str) -> str:
    chars = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in text)
    token = "_".join(part for part in chars.split("_") if part)
    return token or "Slot"


def _unique_name(base: str, used: set) -> str:
    candidate = _truncate_bytes(base, _MAX_NAME_BYTES)
    counter = 2
    while candidate in used:
        suffix = f"_{counter}"
        candidate = _truncate_bytes(base, _MAX_NAME_BYTES - len(suffix)) + suffix
        counter += 1
    used.add(candidate)
    return candidate


def _palette_for(row: str, side: str) -> str:
    palettes = compat.ROW_COLOR_PALETTES
    if row == "Emotes":
        return palettes["Emotes"]
    if side in ("R", "L"):
        return palettes[side]
    return palettes.get(row, palettes["Vowels"])


def _load_json(board_armature, key: str, default):
    raw = board_armature.get(key)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _is_alive(id_block) -> bool:
    if id_block is None:
        return False
    try:
        id_block.name
    except ReferenceError:
        return False
    return True


def _resolve_target_mesh(board_armature, target_mesh=None):
    if target_mesh is not None:
        return target_mesh
    return bpy.data.objects.get(board_armature.get("morphrig_target_mesh", ""))


def _fader_names(board_armature) -> list:
    fader_map = _load_json(board_armature, "morphrig_fader_map", {})
    if fader_map:
        return [name for name in fader_map if name in board_armature.pose.bones]
    if board_armature.get("morphrig_embedded"):
        return []
    return [pb.name for pb in board_armature.pose.bones if pb.name.startswith(FADER_PREFIX)]


def _view3d_override(context, obj) -> dict:
    override = {
        "active_object": obj,
        "object": obj,
        "selected_objects": [obj] if obj is not None else [],
        "selected_editable_objects": [obj] if obj is not None else [],
    }
    wm = getattr(context, "window_manager", None)
    if wm is not None:
        win = getattr(context, "window", None)
        windows = [win] if win is not None else list(getattr(wm, "windows", ()))
        for candidate_win in windows:
            screen = getattr(candidate_win, "screen", None)
            if screen is None:
                continue
            for area in screen.areas:
                if area.type == "VIEW_3D":
                    override["window"] = candidate_win
                    override["screen"] = screen
                    override["area"] = area
                    for region in area.regions:
                        if region.type == "WINDOW":
                            override["region"] = region
                            break
                    return override
    return override


def _set_object_mode(context, obj, mode: str) -> None:
    if obj is None or obj.mode == mode:
        return
    view_layer = getattr(context, "view_layer", None)
    if view_layer is not None:
        view_layer.objects.active = obj
    with context.temp_override(**_view3d_override(context, obj)):
        bpy.ops.object.mode_set(mode=mode)


@contextmanager
def _edit_armature_context(context, board):
    # Temporarily unhide if needed so VIEW_3D mode_set.poll() always has a valid active object.
    was_hide_viewport = bool(getattr(board, "hide_viewport", False))
    was_hide_temp = bool(board.hide_get()) if hasattr(board, "hide_get") else False
    if was_hide_viewport:
        board.hide_viewport = False
    if was_hide_temp:
        board.hide_set(False)
    _select_board_only(context, board)
    _set_object_mode(context, board, "EDIT")
    try:
        yield board.data.edit_bones
    finally:
        _set_object_mode(context, board, "OBJECT")
        if was_hide_temp:
            board.hide_set(True)
        if was_hide_viewport:
            board.hide_viewport = True


def _ensure_object_mode(context) -> None:
    view_layer = getattr(context, "view_layer", None)
    active = view_layer.objects.active if view_layer is not None else None
    if active is not None and active.mode != "OBJECT":
        _set_object_mode(context, active, "OBJECT")


def find_all_boards() -> list:
    return [
        obj
        for obj in bpy.data.objects
        if obj.type == "ARMATURE" and obj.get("morphrig_target_mesh") is not None
    ]


def _board_sort_key(board) -> tuple:
    role = board.get("morphrig_board_role", "")
    if role in ("embedded", "face", "combined") or board.get("morphrig_embedded"):
        return (0, board.name)
    if role == "mouth" or board.name.endswith("_Mouth"):
        return (2, board.name)
    return (1, board.name)


def _companion_boards(board_armature) -> list:
    if not _is_alive(board_armature) or board_armature.type != "ARMATURE":
        return []
    boards = [board_armature]
    seen = {board_armature.name}
    target_name = board_armature.get("morphrig_target_mesh", "")

    companion_name = board_armature.get("morphrig_companion_board", "")
    if companion_name and companion_name not in seen:
        companion = bpy.data.objects.get(companion_name)
        if (
            _is_alive(companion)
            and companion.type == "ARMATURE"
            and (not target_name or companion.get("morphrig_target_mesh") == target_name)
        ):
            boards.append(companion)
            seen.add(companion.name)

    if target_name:
        for board in find_all_boards():
            if board.name not in seen and board.get("morphrig_target_mesh") == target_name:
                boards.append(board)
                seen.add(board.name)
    return boards


def find_boards_for_mesh(context, target_mesh=None) -> list:
    """Return all boards bound to target_mesh, ordered primary first and mouth second."""
    boards = find_all_boards()
    if not boards:
        return []

    if target_mesh is not None:
        matched = [b for b in boards if b.get("morphrig_target_mesh") == target_mesh.name]
        return sorted(matched, key=_board_sort_key)

    active = getattr(context, "active_object", None) if context is not None else None
    if active is not None and active in boards:
        mesh_name = active.get("morphrig_target_mesh", "")
        if mesh_name:
            matched = [b for b in boards if b.get("morphrig_target_mesh") == mesh_name]
            return sorted(matched, key=_board_sort_key)
        return [active]

    scene = getattr(context, "scene", None) if context is not None else None
    candidates = []
    settings = getattr(scene, "morphrig", None)
    if settings is not None and settings.target_mesh is not None:
        candidates.append(settings.target_mesh)
    if active is not None and active.type == "MESH":
        candidates.append(active)
    for mesh in candidates:
        matched = [b for b in boards if b.get("morphrig_target_mesh") == mesh.name]
        if matched:
            return sorted(matched, key=_board_sort_key)

    if scene is not None:
        scene_boards = [b for b in boards if scene.objects.get(b.name) is not None]
        if scene_boards:
            return sorted(scene_boards, key=_board_sort_key)
    return sorted(boards, key=_board_sort_key)


def find_board_for_mesh(context, target_mesh=None) -> Optional[bpy.types.Object]:
    """Return the primary board bound to target_mesh, or the active board if selected."""
    if target_mesh is None and context is not None:
        active = getattr(context, "active_object", None)
        if active is not None and active.type == "ARMATURE" and active.get("morphrig_target_mesh") is not None:
            return active
    boards = find_boards_for_mesh(context, target_mesh)
    return boards[0] if boards else None


def remove_boards_for_mesh(context, target_mesh=None) -> int:
    """Remove all facial boards bound to target_mesh and return the count removed."""
    removed = 0
    for board in find_boards_for_mesh(context, target_mesh):
        if remove_facial_board(context, board):
            removed += 1
    return removed


def _coerce_slots(slots_override, target_mesh) -> list:
    key_blocks = target_mesh.data.shape_keys.key_blocks
    slots = []
    seen = set()
    for item in slots_override:
        if not getattr(item, "enabled", True):
            continue
        shape_key_name = getattr(item, "shape_key_name", "")
        if not shape_key_name or shape_key_name in seen or key_blocks.get(shape_key_name) is None:
            continue
        if isinstance(item, ControlSlot):
            slot = item
        else:
            slot = ControlSlot(
                row=getattr(item, "row", "") or getattr(item, "row_category", "") or "Extra",
                display_label=getattr(item, "display_label", "") or shape_key_name,
                side=getattr(item, "side", "") or "",
                shape_key_name=shape_key_name,
                priority=int(getattr(item, "priority", 100)),
            )
        seen.add(shape_key_name)
        slots.append(slot)
    return slots


def _world_bounds(context, obj):
    context.view_layer.update()
    depsgraph = context.evaluated_depsgraph_get()
    eval_obj = obj.evaluated_get(depsgraph)
    corners = [eval_obj.matrix_world @ Vector(corner) for corner in eval_obj.bound_box]
    mins = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
    maxs = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
    return mins, maxs


def _clamp_influence(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _apply_follow_head_rotation_constraint(
    pose_bone,
    target_arm,
    head_bone_name: str,
    rotation_influence: float,
) -> None:
    constraints = pose_bone.constraints
    for con_name in (FOLLOW_HEAD_LOC_CONSTRAINT_NAME, FOLLOW_HEAD_ROT_CONSTRAINT_NAME):
        existing = constraints.get(con_name)
        if existing is not None:
            constraints.remove(existing)

    # COPY_LOCATION at head_tail=0.0 follows the head pivot translation without
    # tail swing when the head rotates; COPY_ROTATION (LOCAL -> LOCAL_WITH_PARENT)
    # blends only the head pose rotation delta without rest-axis or scale drift.
    loc_con = constraints.new("COPY_LOCATION")
    loc_con.name = FOLLOW_HEAD_LOC_CONSTRAINT_NAME
    loc_con.target = target_arm
    loc_con.subtarget = head_bone_name
    loc_con.head_tail = 0.0
    loc_con.use_offset = True
    loc_con.target_space = "POSE"
    loc_con.owner_space = "POSE"
    loc_con.influence = 1.0

    rot_con = constraints.new("COPY_ROTATION")
    rot_con.name = FOLLOW_HEAD_ROT_CONSTRAINT_NAME
    rot_con.target = target_arm
    rot_con.subtarget = head_bone_name
    rot_con.mix_mode = "AFTER"
    rot_con.target_space = "LOCAL"
    rot_con.owner_space = "LOCAL_WITH_PARENT"
    rot_con.influence = _clamp_influence(rotation_influence)


def _parent_to_bone_keep_world(
    context,
    child,
    parent_arm,
    bone_name: str,
    follow_head_rotation: float = 1.0,
) -> None:
    # Bone parenting attaches at the bone tail, so the inverse includes the length offset.
    context.view_layer.update()
    depsgraph = context.evaluated_depsgraph_get()
    arm_eval = parent_arm.evaluated_get(depsgraph)
    pose_bone = arm_eval.pose.bones[bone_name]
    parent_matrix = (
        arm_eval.matrix_world
        @ pose_bone.matrix
        @ Matrix.Translation((0.0, pose_bone.bone.length, 0.0))
    )
    world = child.matrix_basis.copy()
    rest_euler = world.to_euler("XYZ")
    child.parent = parent_arm
    child.parent_type = "BONE"
    child.parent_bone = bone_name
    child.matrix_parent_inverse = parent_matrix.inverted_safe()
    child.matrix_basis = world

    # Use a world-space LIMIT_ROTATION constraint (inverted influence) to keep
    # the standalone board upright while preserving BONE parenting.
    existing = child.constraints.get(FOLLOW_HEAD_ROT_CONSTRAINT_NAME)
    if existing is not None:
        child.constraints.remove(existing)
    existing_loc = child.constraints.get(FOLLOW_HEAD_LOC_CONSTRAINT_NAME)
    if existing_loc is not None:
        child.constraints.remove(existing_loc)

    val = _clamp_influence(follow_head_rotation)
    lim_con = child.constraints.new("LIMIT_ROTATION")
    lim_con.name = FOLLOW_HEAD_ROT_CONSTRAINT_NAME
    lim_con.owner_space = "WORLD"
    lim_con.use_limit_x = True
    lim_con.use_limit_y = True
    lim_con.use_limit_z = True
    lim_con.min_x = lim_con.max_x = rest_euler.x
    lim_con.min_y = lim_con.max_y = rest_euler.y
    lim_con.min_z = lim_con.max_z = rest_euler.z
    lim_con.influence = 1.0 - val
    child["morphrig_follow_head_rotation"] = val


def _configure_constrained_pose_bone(
    pose_bone,
    custom_shape,
    lock_location: tuple[bool, bool, bool],
    min_xyz: tuple[float, float, float],
    max_xyz: tuple[float, float, float],
) -> None:
    pose_bone.rotation_mode = "XYZ"
    pose_bone.lock_location = lock_location
    pose_bone.lock_rotation = (True, True, True)
    pose_bone.lock_scale = (True, True, True)
    pose_bone.custom_shape = custom_shape
    pose_bone.use_custom_shape_bone_size = False

    limit = pose_bone.constraints.new("LIMIT_LOCATION")
    limit.name = LIMIT_CONSTRAINT_NAME
    limit.owner_space = "LOCAL"
    limit.use_transform_limit = True
    limit.use_min_x = True
    limit.use_max_x = True
    limit.use_min_y = True
    limit.use_max_y = True
    limit.use_min_z = True
    limit.use_max_z = True
    limit.min_x, limit.min_y, limit.min_z = min_xyz
    limit.max_x, limit.max_y, limit.max_z = max_xyz


def _configure_fader_pose_bone(pose_bone, cap_widget, travel: float) -> None:
    _configure_constrained_pose_bone(
        pose_bone,
        cap_widget,
        (True, False, True),
        (0.0, 0.0, 0.0),
        (0.0, travel, 0.0),
    )


def _select_board_only(context, board) -> None:
    view_layer = context.view_layer
    for obj in list(view_layer.objects.selected):
        obj.select_set(False)
    board.select_set(True)
    view_layer.objects.active = board


def _create_board_object(context, board_token: str, target_mesh, char_name: str, role: str, location: Vector, widget_coll):
    board_name = f"{BOARD_PREFIX}{board_token}"
    arm_data = bpy.data.armatures.new(board_name)
    arm_data.display_type = "STICK"
    board = bpy.data.objects.new(board_name, arm_data)
    board.location = location
    board.show_in_front = True
    context.scene.collection.objects.link(board)

    board["morphrig_target_mesh"] = target_mesh.name
    board["morphrig_char_name"] = char_name
    board["morphrig_board_role"] = role
    board["morphrig_widget_collection"] = widget_coll.name
    return board


def _collect_vowel_keys(entries) -> list:
    vowel_keys = []
    seen = set()
    for row, sk_name in entries:
        norm_name = semantic_mapper.normalize_shape_key_name(sk_name)
        if row == "Vowels" or norm_name in _KUCHISYNC_MOUTH_KEYS:
            if sk_name not in seen:
                seen.add(sk_name)
                vowel_keys.append(sk_name)
    return vowel_keys


def _assign_visible_collection(
    arm_data,
    pose_bone,
    collection_name: str,
    palette: str,
    owned_collections: Optional[list] = None,
):
    coll = compat.assign_bone_to_collection(arm_data, pose_bone, collection_name, palette)
    if coll is not None:
        coll.is_visible = True
        if owned_collections is not None and collection_name not in owned_collections:
            owned_collections.append(collection_name)
    return coll


def _bind_face_sliders_pose(
    board,
    target_mesh,
    entries: Sequence[tuple],
    cap_wgt,
    travel: float,
    collection_prefix: str = "",
    owned_collections: Optional[list] = None,
) -> tuple[dict, list]:
    arm_data = board.data
    pose_bones = board.pose.bones
    fader_map = {}
    driver_bindings = []

    for placement, fader_name in entries:
        fader_pb = pose_bones[fader_name]
        palette = _palette_for(placement.row, placement.side)
        _configure_fader_pose_bone(fader_pb, cap_wgt, travel)
        _assign_visible_collection(
            arm_data, fader_pb, f"{collection_prefix}{placement.row}", palette, owned_collections
        )
        fader_map[fader_name] = {
            "shape_key": placement.shape_key_name,
            "row": placement.row,
            "side": placement.side,
            "palette": palette,
        }
        compat.bind_fader_driver(
            target_mesh,
            placement.shape_key_name,
            board,
            fader_name,
            travel,
            transform_type="LOC_Y",
            direction=1.0,
        )
        driver_bindings.append({
            "bone": fader_name,
            "shape_key": placement.shape_key_name,
            "row": placement.row,
            "side": placement.side,
            "axis": "LOC_Y",
            "travel": float(travel),
            "direction": 1.0,
        })

    return fader_map, driver_bindings


def _bind_mouth_joystick_pose(
    board,
    target_mesh,
    primary_vowels: dict,
    box_size: float,
    bar_wgt,
    joy_wgt,
    collection_name: str,
    bone_a_name: str = "Fader_Vowel_A",
    bone_joy_name: str = "Fader_Vowel_UIEO",
    owned_collections: Optional[list] = None,
) -> tuple[dict, list]:
    arm_data = board.data
    pose_bones = board.pose.bones
    half = box_size * 0.5
    fader_map = {}
    driver_bindings = []

    if "A" in primary_vowels and bone_a_name:
        slot_a = primary_vowels["A"]
        pb_a = pose_bones[bone_a_name]
        _configure_constrained_pose_bone(
            pb_a, bar_wgt, (False, True, True), (0.0, 0.0, 0.0), (box_size, 0.0, 0.0)
        )
        _assign_visible_collection(arm_data, pb_a, collection_name, "THEME03", owned_collections)
        compat.bind_fader_driver(
            target_mesh,
            slot_a.shape_key_name,
            board,
            bone_a_name,
            box_size,
            transform_type="LOC_X",
            direction=1.0,
        )
        fader_map[bone_a_name] = {
            "shape_key": slot_a.shape_key_name,
            "row": "Vowels",
            "side": slot_a.side,
            "palette": "THEME03",
        }
        driver_bindings.append({
            "bone": bone_a_name,
            "shape_key": slot_a.shape_key_name,
            "row": "Vowels",
            "side": slot_a.side,
            "axis": "LOC_X",
            "travel": float(box_size),
            "direction": 1.0,
        })

    if bone_joy_name and any(key in primary_vowels for key in ("I", "U", "E", "O")):
        pb_joy = pose_bones[bone_joy_name]
        _configure_constrained_pose_bone(
            pb_joy, joy_wgt, (False, False, True), (-half, -half, 0.0), (half, half, 0.0)
        )
        _assign_visible_collection(arm_data, pb_joy, collection_name, "THEME03", owned_collections)
        first_uieo_slot = None
        for vowel in ("I", "U", "O", "E"):
            slot = primary_vowels.get(vowel)
            if slot is None:
                continue
            if first_uieo_slot is None:
                first_uieo_slot = slot
            axis, direction = _MOUTH_JOYSTICK_AXES[vowel]
            compat.bind_fader_driver(
                target_mesh,
                slot.shape_key_name,
                board,
                bone_joy_name,
                half,
                transform_type=axis,
                direction=direction,
            )
            driver_bindings.append({
                "bone": bone_joy_name,
                "shape_key": slot.shape_key_name,
                "row": "Vowels",
                "side": slot.side,
                "axis": axis,
                "travel": float(half),
                "direction": float(direction),
            })
        if first_uieo_slot is not None:
            fader_map[bone_joy_name] = {
                "shape_key": first_uieo_slot.shape_key_name,
                "row": "Vowels",
                "side": first_uieo_slot.side,
                "palette": "THEME03",
            }

    return fader_map, driver_bindings


def _mouth_label_specs(primary_vowels: dict, box_size: float, bar_y: float, scale: float) -> list:
    half = box_size * 0.5
    font_size = 0.018 * scale
    specs = []
    if "A" in primary_vowels:
        specs.append(TextLabelSpec("a", -0.014 * scale, bar_y - 0.005 * scale, font_size, "RIGHT"))
    if "O" in primary_vowels:
        specs.append(TextLabelSpec("o", half, box_size - 0.019 * scale, font_size, "CENTER"))
    if "E" in primary_vowels:
        specs.append(TextLabelSpec("e", half, 0.007 * scale, font_size, "CENTER"))
    if "U" in primary_vowels:
        specs.append(TextLabelSpec("u", 0.014 * scale, half - 0.006 * scale, font_size, "CENTER"))
    if "I" in primary_vowels:
        specs.append(TextLabelSpec("i", box_size - 0.014 * scale, half - 0.006 * scale, font_size, "CENTER"))
    return specs


def _populate_board(
    context,
    board,
    target_mesh,
    layout,
    board_token: str,
    scale: float,
    widget_coll,
    widgets,
    char_name: Optional[str] = None,
    build_options: Optional[dict] = None,
) -> None:
    arm_data = board.data
    frame_wgt, cap_wgt = widgets
    travel = layout.track_height
    root_length = 0.05 * scale
    fader_length = 0.012 * scale

    used_names = {BOARD_ROOT_NAME}
    entries = []
    with _edit_armature_context(context, board) as edit_bones:
        root = edit_bones.new(BOARD_ROOT_NAME)
        root.head = (0.0, 0.0, 0.0)
        root.tail = (0.0, 0.0, root_length)
        root.roll = 0.0
        root.use_deform = False

        for placement in layout.faders:
            core = f"{placement.row}_{_sanitize_token(placement.label)}"
            if placement.side and not core.endswith(f"_{placement.side}"):
                core = f"{core}_{placement.side}"
            fader_name = _unique_name(f"{FADER_PREFIX}{core}", used_names)

            fader = edit_bones.new(fader_name)
            fader.head = (placement.x, 0.0, placement.z)
            fader.tail = (placement.x + fader_length, 0.0, placement.z)
            fader.align_roll(Vector((0.0, -1.0, 0.0)))
            fader.parent = root
            fader.use_connect = False
            fader.use_deform = False

            entries.append((placement, fader_name))

    root_pb = board.pose.bones[BOARD_ROOT_NAME]
    root_pb.custom_shape = frame_wgt
    root_pb.use_custom_shape_bone_size = False
    _assign_visible_collection(
        arm_data, root_pb, BOARD_COLLECTION, compat.ROW_COLOR_PALETTES["Board"]
    )

    fader_map, driver_bindings = _bind_face_sliders_pose(
        board, target_mesh, entries, cap_wgt, travel
    )

    labels_obj = widget_factory.build_merged_board_labels_object(
        context,
        board_token,
        layout.labels,
        board,
        board_root_bone_name=BOARD_ROOT_NAME,
        board_root_length=root_length,
        target_collection=context.scene.collection,
        label_color=(1.0, 1.0, 1.0, 1.0),
        material_name=widget_factory.LABEL_MAT_FACE,
        resolution_u=3,
    )

    vowel_keys = _collect_vowel_keys(
        [(placement.row, placement.shape_key_name) for placement in layout.faders]
    )
    owned_bones = [BOARD_ROOT_NAME] + [name for _, name in entries]
    board["morphrig_embedded"] = False
    board["morphrig_target_mesh"] = target_mesh.name
    board["morphrig_vowel_keys"] = json.dumps(vowel_keys, ensure_ascii=False)
    board["morphrig_fader_map"] = json.dumps(fader_map, ensure_ascii=False)
    board["morphrig_driver_bindings"] = json.dumps(driver_bindings, ensure_ascii=False)
    board["morphrig_owned_bones"] = json.dumps(owned_bones, ensure_ascii=False)
    board["morphrig_track_height"] = float(travel)
    board["morphrig_char_name"] = char_name if char_name is not None else board_token
    board["morphrig_widget_collection"] = widget_coll.name
    board["morphrig_labels_objects"] = json.dumps([labels_obj.name], ensure_ascii=False)
    board["morphrig_labels_object"] = labels_obj.name
    board["morphrig_board_scale"] = scale
    board["morphrig_kuchisync_passthrough"] = False
    board["morphrig_build_options"] = json.dumps(build_options or {}, ensure_ascii=False)


def _discard_partial_board(context, board, widgets) -> None:
    remove_facial_board(context, board)
    for obj in widgets:
        if _is_alive(obj):
            _remove_object_with_mesh(obj)


def _create_single_board(
    context,
    target_mesh,
    layout: BoardLayout,
    board_token: str,
    char_name: str,
    role: str,
    location: Vector,
    scale: float,
    widget_coll,
    build_options: Optional[dict] = None,
) -> bpy.types.Object:
    track_rects = [(p.x, p.z, layout.track_height, 0.0048 * scale) for p in layout.faders]
    frame_wgt = widget_factory.create_board_frame_widget(
        f"WGT_Board_Frame_{board_token}",
        0.0,
        0.0,
        layout.width,
        layout.height,
        widget_coll,
        track_rects=track_rects,
    )
    cap_wgt = widget_factory.create_slider_cap_widget(f"WGT_Slider_Cap_{board_token}", scale, widget_coll)
    board = _create_board_object(context, board_token, target_mesh, char_name, role, location, widget_coll)
    widgets = (frame_wgt, cap_wgt)
    try:
        _populate_board(
            context,
            board,
            target_mesh,
            layout,
            board_token,
            scale,
            widget_coll,
            widgets,
            char_name=char_name,
            build_options=build_options,
        )
    except Exception:
        _discard_partial_board(context, board, widgets)
        raise
    return board


def _extract_primary_vowels(slots: Sequence[ControlSlot]) -> tuple[dict, list]:
    chosen = {}
    for slot in slots:
        if slot.row != "Vowels":
            continue
        parts = slot.display_label.strip().split()
        vowel = parts[0].upper() if parts else ""
        if vowel not in _PRIMARY_VOWELS:
            continue
        prev = chosen.get(vowel)
        if prev is None or slot.priority < prev.priority:
            chosen[vowel] = slot

    chosen_ids = {id(slot) for slot in chosen.values()}
    remaining = [slot for slot in slots if id(slot) not in chosen_ids]
    return chosen, remaining


def _populate_mouth_joystick_board(
    context,
    board,
    target_mesh,
    primary_vowels: dict,
    mouth_token: str,
    char_name: str,
    scale: float,
    widget_coll,
    widgets,
    box_size: float,
    bar_gap: float,
    build_options: Optional[dict] = None,
) -> None:
    arm_data = board.data
    frame_wgt, bar_wgt, joy_wgt = widgets
    half = box_size * 0.5
    bar_y = box_size + bar_gap
    root_length = 0.05 * scale
    bone_length = 0.018 * scale
    has_a = "A" in primary_vowels
    has_uieo = any(key in primary_vowels for key in ("I", "U", "E", "O"))

    with _edit_armature_context(context, board) as edit_bones:
        root = edit_bones.new(BOARD_ROOT_NAME)
        root.head = (0.0, 0.0, 0.0)
        root.tail = (0.0, 0.0, root_length)
        root.roll = 0.0
        root.use_deform = False

        if has_a:
            bone_a = edit_bones.new("Fader_Vowel_A")
            bone_a.head = (0.0, 0.0, bar_y)
            bone_a.tail = (0.0, 0.0, bar_y + bone_length)
            bone_a.roll = 0.0
            bone_a.parent = root
            bone_a.use_connect = False
            bone_a.use_deform = False

        if has_uieo:
            bone_joy = edit_bones.new("Fader_Vowel_UIEO")
            bone_joy.head = (half, 0.0, half)
            bone_joy.tail = (half, 0.0, half + bone_length)
            bone_joy.roll = 0.0
            bone_joy.parent = root
            bone_joy.use_connect = False
            bone_joy.use_deform = False

    root_pb = board.pose.bones[BOARD_ROOT_NAME]
    root_pb.custom_shape = frame_wgt
    root_pb.use_custom_shape_bone_size = False
    _assign_visible_collection(
        arm_data, root_pb, BOARD_COLLECTION, compat.ROW_COLOR_PALETTES["Board"]
    )

    fader_map, driver_bindings = _bind_mouth_joystick_pose(
        board, target_mesh, primary_vowels, box_size, bar_wgt, joy_wgt, "Vowels"
    )
    label_specs = _mouth_label_specs(primary_vowels, box_size, bar_y, scale)
    labels_obj = widget_factory.build_merged_board_labels_object(
        context,
        mouth_token,
        label_specs,
        board,
        board_root_bone_name=BOARD_ROOT_NAME,
        board_root_length=root_length,
        target_collection=context.scene.collection,
        label_color=(1.0, 0.62, 0.18, 1.0),
        material_name=widget_factory.LABEL_MAT_MOUTH,
        resolution_u=4,
    )

    vowel_keys = _collect_vowel_keys(
        [("Vowels", binding["shape_key"]) for binding in driver_bindings]
    )
    owned_bones = [BOARD_ROOT_NAME] + list(fader_map.keys())
    board["morphrig_embedded"] = False
    board["morphrig_target_mesh"] = target_mesh.name
    board["morphrig_vowel_keys"] = json.dumps(vowel_keys, ensure_ascii=False)
    board["morphrig_fader_map"] = json.dumps(fader_map, ensure_ascii=False)
    board["morphrig_driver_bindings"] = json.dumps(driver_bindings, ensure_ascii=False)
    board["morphrig_owned_bones"] = json.dumps(owned_bones, ensure_ascii=False)
    board["morphrig_track_height"] = float(box_size)
    board["morphrig_mouth_box_size"] = float(box_size)
    board["morphrig_char_name"] = char_name
    board["morphrig_widget_collection"] = widget_coll.name
    board["morphrig_labels_objects"] = json.dumps([labels_obj.name], ensure_ascii=False)
    board["morphrig_labels_object"] = labels_obj.name
    board["morphrig_board_scale"] = scale
    board["morphrig_kuchisync_passthrough"] = False
    board["morphrig_build_options"] = json.dumps(build_options or {}, ensure_ascii=False)


def _create_mouth_joystick_board(
    context,
    target_mesh,
    primary_vowels: dict,
    char_name: str,
    bounds_max: Vector,
    mid_y: float,
    scale: float,
    widget_coll,
    build_options: Optional[dict] = None,
) -> bpy.types.Object:
    mouth_token = f"{char_name}_Mouth"
    box_size = 0.13 * scale
    bar_gap = 0.020 * scale
    bar_y = box_size + bar_gap
    total_height = bar_y + 0.014 * scale
    location = Vector((bounds_max.x + 0.09, mid_y, bounds_max.z - total_height))

    frame_wgt = widget_factory.create_mouth_frame_widget(
        f"WGT_Mouth_Frame_{mouth_token}", box_size, bar_gap, widget_coll
    )
    bar_wgt = (
        widget_factory.create_mouth_bar_cap_widget(f"WGT_Mouth_Bar_{mouth_token}", scale, widget_coll)
        if "A" in primary_vowels
        else None
    )
    joy_wgt = (
        widget_factory.create_mouth_joystick_widget(f"WGT_Mouth_Joy_{mouth_token}", scale, widget_coll)
        if any(key in primary_vowels for key in ("I", "U", "E", "O"))
        else None
    )
    board = _create_board_object(context, mouth_token, target_mesh, char_name, "mouth", location, widget_coll)
    widgets = tuple(obj for obj in (frame_wgt, bar_wgt, joy_wgt) if obj is not None)
    try:
        _populate_mouth_joystick_board(
            context,
            board,
            target_mesh,
            primary_vowels,
            mouth_token,
            char_name,
            scale,
            widget_coll,
            (frame_wgt, bar_wgt, joy_wgt),
            box_size,
            bar_gap,
            build_options=build_options,
        )
    except Exception:
        _discard_partial_board(context, board, widgets)
        raise
    return board


def _build_embedded_mmr_rig(
    context,
    target_mesh,
    embed_arm,
    head_bone_name: str,
    grouped: dict,
    face_grouped: dict,
    primary_vowels: dict,
    char_name: str,
    widget_coll,
    face_scale: float,
    mouth_scale: float,
    height_val: float,
    follow_head_bone: bool,
    separate_mouth_board: bool,
    bounds_min: Vector,
    bounds_max: Vector,
    mid_y: float,
    build_options: dict,
    follow_head_rotation: float = 1.0,
) -> bpy.types.Object:
    arm_world = embed_arm.matrix_world.copy()
    inv_arm = arm_world.inverted_safe()
    s = arm_world.to_scale()
    arm_scale = max(sum(abs(v) for v in s) / 3.0, 1e-6)
    rot_inv = arm_world.to_quaternion().to_matrix().inverted()
    axis_x = (rot_inv @ Vector((1.0, 0.0, 0.0))).normalized()
    axis_z = (rot_inv @ Vector((0.0, 0.0, 1.0))).normalized()
    axis_front = (rot_inv @ Vector((0.0, -1.0, 0.0))).normalized()

    local_face_scale = face_scale / arm_scale
    local_mouth_scale = mouth_scale / arm_scale
    has_mouth = bool(separate_mouth_board and primary_vowels)
    active_face_grouped = face_grouped if has_mouth else grouped
    has_face = bool(active_face_grouped)

    face_layout = None
    face_origin_local = None
    if has_face:
        face_layout = calculate_board_layout(
            active_face_grouped, scale=local_face_scale, track_height=height_val
        )
        if has_mouth:
            face_world_origin = Vector((
                bounds_min.x - 0.10 - face_layout.width * arm_scale,
                mid_y,
                bounds_max.z - face_layout.height * arm_scale,
            ))
        else:
            face_world_origin = Vector((
                bounds_max.x + 0.10,
                mid_y,
                bounds_max.z - face_layout.height * arm_scale,
            ))
        face_origin_local = inv_arm @ face_world_origin

    local_box_size = 0.0
    local_half = 0.0
    local_bar_gap = 0.0
    local_bar_y = 0.0
    mouth_origin_local = None
    if has_mouth:
        local_box_size = 0.13 * local_mouth_scale
        local_half = local_box_size * 0.5
        local_bar_gap = 0.020 * local_mouth_scale
        local_bar_y = local_box_size + local_bar_gap
        mouth_total_height_world = (local_bar_y + 0.014 * local_mouth_scale) * arm_scale
        mouth_world_origin = Vector((
            bounds_max.x + 0.09,
            mid_y,
            bounds_max.z - mouth_total_height_world,
        ))
        mouth_origin_local = inv_arm @ mouth_world_origin

    owned_bones = []
    root_bones = []
    owned_collections = []
    label_obj_names = []
    created_widgets = []

    # Mark embedded ownership before mutating so rollback never deletes the host armature.
    embed_arm["morphrig_embedded"] = True
    embed_arm["morphrig_board_role"] = "embedded"
    embed_arm["morphrig_target_mesh"] = target_mesh.name
    embed_arm["morphrig_char_name"] = char_name
    embed_arm["morphrig_widget_collection"] = widget_coll.name
    embed_arm["morphrig_owned_bones"] = json.dumps(owned_bones, ensure_ascii=False)
    embed_arm["morphrig_root_bones"] = json.dumps(root_bones, ensure_ascii=False)
    embed_arm["morphrig_owned_collections"] = json.dumps(owned_collections, ensure_ascii=False)
    embed_arm["morphrig_labels_objects"] = json.dumps(label_obj_names, ensure_ascii=False)

    face_root_name = ""
    mouth_root_name = ""
    bone_a_name = ""
    bone_joy_name = ""
    face_entries = []

    try:
        arm_data = embed_arm.data
        try:
            with _edit_armature_context(context, embed_arm) as edit_bones:
                used_names = set(edit_bones.keys())
                head_eb = edit_bones.get(head_bone_name) if (follow_head_bone and head_bone_name) else None
                head_pivot_offset = head_eb.head.copy() if head_eb is not None else Vector((0.0, 0.0, 0.0))

                if has_face:
                    adj_face_origin = face_origin_local - head_pivot_offset
                    face_root_name = _unique_name(EMBEDDED_FACE_ROOT_NAME, used_names)
                    face_root = edit_bones.new(face_root_name)
                    face_root.head = adj_face_origin
                    face_root.tail = adj_face_origin + (0.05 * local_face_scale) * axis_z
                    face_root.align_roll(axis_front)
                    face_root.use_deform = False
                    if head_eb is not None:
                        face_root.parent = None
                        face_root.use_connect = False
                        face_root.use_inherit_rotation = False
                    root_bones.append(face_root_name)
                    owned_bones.append(face_root_name)

                    fader_len = 0.012 * local_face_scale
                    for placement in face_layout.faders:
                        core = f"{placement.row}_{_sanitize_token(placement.label)}"
                        if placement.side and not core.endswith(f"_{placement.side}"):
                            core = f"{core}_{placement.side}"
                        fader_name = _unique_name(f"{FADER_PREFIX}{core}", used_names)
                        fader = edit_bones.new(fader_name)
                        fader.head = adj_face_origin + placement.x * axis_x + placement.z * axis_z
                        fader.tail = fader.head + fader_len * axis_x
                        fader.align_roll(axis_front)
                        fader.parent = face_root
                        fader.use_connect = False
                        fader.use_deform = False
                        face_entries.append((placement, fader_name))
                        owned_bones.append(fader_name)

                if has_mouth:
                    adj_mouth_origin = mouth_origin_local - head_pivot_offset
                    mouth_root_name = _unique_name(EMBEDDED_MOUTH_ROOT_NAME, used_names)
                    mouth_root = edit_bones.new(mouth_root_name)
                    mouth_root.head = adj_mouth_origin
                    mouth_root.tail = adj_mouth_origin + (0.05 * local_mouth_scale) * axis_z
                    mouth_root.align_roll(axis_front)
                    mouth_root.use_deform = False
                    if head_eb is not None:
                        mouth_root.parent = None
                        mouth_root.use_connect = False
                        mouth_root.use_inherit_rotation = False
                    root_bones.append(mouth_root_name)
                    owned_bones.append(mouth_root_name)

                    joy_len = 0.018 * local_mouth_scale
                    if "A" in primary_vowels:
                        bone_a_name = _unique_name("Fader_Vowel_A", used_names)
                        bone_a = edit_bones.new(bone_a_name)
                        bone_a.head = adj_mouth_origin + local_bar_y * axis_z
                        bone_a.tail = bone_a.head + joy_len * axis_z
                        bone_a.align_roll(axis_front)
                        bone_a.parent = mouth_root
                        bone_a.use_connect = False
                        bone_a.use_deform = False
                        owned_bones.append(bone_a_name)

                    if any(key in primary_vowels for key in ("I", "U", "E", "O")):
                        bone_joy_name = _unique_name("Fader_Vowel_UIEO", used_names)
                        bone_joy = edit_bones.new(bone_joy_name)
                        bone_joy.head = adj_mouth_origin + local_half * axis_x + local_half * axis_z
                        bone_joy.tail = bone_joy.head + joy_len * axis_z
                        bone_joy.align_roll(axis_front)
                        bone_joy.parent = mouth_root
                        bone_joy.use_connect = False
                        bone_joy.use_deform = False
                        owned_bones.append(bone_joy_name)
        finally:
            embed_arm["morphrig_owned_bones"] = json.dumps(owned_bones, ensure_ascii=False)
            embed_arm["morphrig_root_bones"] = json.dumps(root_bones, ensure_ascii=False)

        board_coll_name = f"{EMBEDDED_COLLECTION_PREFIX}{BOARD_COLLECTION}"
        fader_map = {}
        driver_bindings = []
        vowel_entries = []

        if has_face:
            track_rects = [
                (p.x, p.z, face_layout.track_height, 0.0048 * local_face_scale)
                for p in face_layout.faders
            ]
            face_frame_wgt = widget_factory.create_board_frame_widget(
                f"WGT_Board_Frame_{char_name}",
                0.0,
                0.0,
                face_layout.width,
                face_layout.height,
                widget_coll,
                track_rects=track_rects,
            )
            face_cap_wgt = widget_factory.create_slider_cap_widget(
                f"WGT_Slider_Cap_{char_name}", local_face_scale, widget_coll
            )
            created_widgets.extend([face_frame_wgt, face_cap_wgt])

            face_root_pb = embed_arm.pose.bones[face_root_name]
            face_root_pb.custom_shape = face_frame_wgt
            face_root_pb.use_custom_shape_bone_size = False
            if follow_head_bone and head_bone_name and arm_data.bones.get(head_bone_name) is not None:
                _apply_follow_head_rotation_constraint(
                    face_root_pb,
                    embed_arm,
                    head_bone_name,
                    rotation_influence=follow_head_rotation,
                )
            _assign_visible_collection(
                arm_data,
                face_root_pb,
                board_coll_name,
                compat.ROW_COLOR_PALETTES["Board"],
                owned_collections,
            )

            face_fmap, face_bindings = _bind_face_sliders_pose(
                embed_arm,
                target_mesh,
                face_entries,
                face_cap_wgt,
                face_layout.track_height,
                collection_prefix=EMBEDDED_COLLECTION_PREFIX,
                owned_collections=owned_collections,
            )
            fader_map.update(face_fmap)
            driver_bindings.extend(face_bindings)
            vowel_entries.extend((p.row, p.shape_key_name) for p in face_layout.faders)

            face_labels = widget_factory.build_merged_board_labels_object(
                context,
                char_name,
                face_layout.labels,
                embed_arm,
                board_root_bone_name=face_root_name,
                board_root_length=0.05 * local_face_scale,
                target_collection=context.scene.collection,
                label_color=(1.0, 1.0, 1.0, 1.0),
                material_name=widget_factory.LABEL_MAT_FACE,
                resolution_u=3,
            )
            label_obj_names.append(face_labels.name)

        if has_mouth:
            mouth_token = f"{char_name}_Mouth"
            mouth_frame_wgt = widget_factory.create_mouth_frame_widget(
                f"WGT_Mouth_Frame_{mouth_token}", local_box_size, local_bar_gap, widget_coll
            )
            created_widgets.append(mouth_frame_wgt)
            mouth_bar_wgt = None
            mouth_joy_wgt = None
            if bone_a_name:
                mouth_bar_wgt = widget_factory.create_mouth_bar_cap_widget(
                    f"WGT_Mouth_Bar_{mouth_token}", local_mouth_scale, widget_coll
                )
                created_widgets.append(mouth_bar_wgt)
            if bone_joy_name:
                mouth_joy_wgt = widget_factory.create_mouth_joystick_widget(
                    f"WGT_Mouth_Joy_{mouth_token}", local_mouth_scale, widget_coll
                )
                created_widgets.append(mouth_joy_wgt)

            mouth_root_pb = embed_arm.pose.bones[mouth_root_name]
            mouth_root_pb.custom_shape = mouth_frame_wgt
            mouth_root_pb.use_custom_shape_bone_size = False
            if follow_head_bone and head_bone_name and arm_data.bones.get(head_bone_name) is not None:
                _apply_follow_head_rotation_constraint(
                    mouth_root_pb,
                    embed_arm,
                    head_bone_name,
                    rotation_influence=follow_head_rotation,
                )
            _assign_visible_collection(
                arm_data,
                mouth_root_pb,
                board_coll_name,
                compat.ROW_COLOR_PALETTES["Board"],
                owned_collections,
            )

            mouth_fmap, mouth_bindings = _bind_mouth_joystick_pose(
                embed_arm,
                target_mesh,
                primary_vowels,
                local_box_size,
                mouth_bar_wgt,
                mouth_joy_wgt,
                f"{EMBEDDED_COLLECTION_PREFIX}Vowels",
                bone_a_name=bone_a_name,
                bone_joy_name=bone_joy_name,
                owned_collections=owned_collections,
            )
            fader_map.update(mouth_fmap)
            driver_bindings.extend(mouth_bindings)
            vowel_entries.extend(("Vowels", b["shape_key"]) for b in mouth_bindings)

            mouth_specs = _mouth_label_specs(
                primary_vowels, local_box_size, local_bar_y, local_mouth_scale
            )
            mouth_labels = widget_factory.build_merged_board_labels_object(
                context,
                mouth_token,
                mouth_specs,
                embed_arm,
                board_root_bone_name=mouth_root_name,
                board_root_length=0.05 * local_mouth_scale,
                target_collection=context.scene.collection,
                label_color=(1.0, 0.62, 0.18, 1.0),
                material_name=widget_factory.LABEL_MAT_MOUTH,
                resolution_u=4,
            )
            label_obj_names.append(mouth_labels.name)

        vowel_keys = _collect_vowel_keys(vowel_entries)
        embed_arm["morphrig_owned_collections"] = json.dumps(owned_collections, ensure_ascii=False)
        embed_arm["morphrig_labels_objects"] = json.dumps(label_obj_names, ensure_ascii=False)
        embed_arm["morphrig_labels_object"] = label_obj_names[0] if label_obj_names else ""
        embed_arm["morphrig_fader_map"] = json.dumps(fader_map, ensure_ascii=False)
        embed_arm["morphrig_driver_bindings"] = json.dumps(driver_bindings, ensure_ascii=False)
        embed_arm["morphrig_vowel_keys"] = json.dumps(vowel_keys, ensure_ascii=False)
        embed_arm["morphrig_track_height"] = float(
            face_layout.track_height if face_layout is not None else local_box_size
        )
        embed_arm["morphrig_mouth_box_size"] = float(local_box_size)
        embed_arm["morphrig_board_scale"] = float(face_scale if has_face else mouth_scale)
        embed_arm["morphrig_kuchisync_passthrough"] = False
        embed_arm["morphrig_follow_head_rotation"] = _clamp_influence(follow_head_rotation)
        embed_arm["morphrig_build_options"] = json.dumps(build_options, ensure_ascii=False)
    except Exception:
        embed_arm["morphrig_owned_collections"] = json.dumps(owned_collections, ensure_ascii=False)
        embed_arm["morphrig_labels_objects"] = json.dumps(label_obj_names, ensure_ascii=False)
        remove_facial_board(context, embed_arm)
        for obj in created_widgets:
            if _is_alive(obj):
                _remove_object_with_mesh(obj)
        raise

    return embed_arm


def _m2_pick_slot(
    slots: Sequence[ControlSlot],
    row: str,
    labels: Sequence[str],
    used_keys: set,
    side: Optional[str] = None,
    allow_bilateral_fallback: bool = True,
) -> Optional[ControlSlot]:
    for label in labels:
        for slot in slots:
            if slot.row != row or slot.display_label != label:
                continue
            if slot.shape_key_name in used_keys:
                continue
            if side is None:
                if slot.side == "":
                    return slot
            elif slot.side == side:
                return slot
        if side is not None and allow_bilateral_fallback:
            for slot in slots:
                if slot.row == row and slot.display_label == label and slot.side == "":
                    if slot.shape_key_name not in used_keys:
                        return slot
    if side is None:
        for label in labels:
            for slot in slots:
                if slot.row == row and slot.display_label == label and slot.shape_key_name not in used_keys:
                    return slot
    return None


def _m2_pick_any_unused(
    slots: Sequence[ControlSlot],
    rows: Sequence[str],
    used_keys: set,
    side: Optional[str] = None,
) -> Optional[ControlSlot]:
    for row in rows:
        for slot in slots:
            if slot.row != row or slot.shape_key_name in used_keys:
                continue
            if side is None or slot.side == side:
                return slot
    if side is not None:
        for row in rows:
            for slot in slots:
                if slot.row == row and slot.shape_key_name not in used_keys:
                    return slot
    return None


def _m2_detect_cheek_slots(target_mesh, slots: Sequence[ControlSlot]) -> list:
    cheek_slots = [s for s in slots if semantic_mapper.is_cheek_slot(s)]
    if cheek_slots:
        return cheek_slots
    shape_keys = getattr(getattr(target_mesh, "data", None), "shape_keys", None)
    key_blocks = getattr(shape_keys, "key_blocks", None) if shape_keys is not None else None
    if not key_blocks:
        return []
    found = []
    for idx, kb in enumerate(key_blocks):
        if semantic_mapper.is_ignored_shape_key(idx, kb.name):
            continue
        if semantic_mapper.is_cheek_name(kb.name):
            _, side = semantic_mapper.extract_laterality(kb.name)
            found.append(ControlSlot(row="Emotes", display_label="Cheek", side=side, shape_key_name=kb.name, priority=42))
    return found


def _m2_bind_control(
    target_mesh,
    board_armature,
    bone_name: str,
    slot: Optional[ControlSlot],
    axis: str,
    travel: float,
    direction: float,
    used_keys: set,
    driver_bindings: list,
    fader_map: dict,
    palette: str,
) -> bool:
    if slot is None or slot.shape_key_name in used_keys:
        return False
    shape_keys = getattr(getattr(target_mesh, "data", None), "shape_keys", None)
    if shape_keys is None or shape_keys.key_blocks.get(slot.shape_key_name) is None:
        return False
    compat.bind_fader_driver(
        target_mesh,
        slot.shape_key_name,
        board_armature,
        bone_name,
        travel,
        transform_type=axis,
        direction=direction,
    )
    used_keys.add(slot.shape_key_name)
    driver_bindings.append(
        {
            "bone": bone_name,
            "shape_key": slot.shape_key_name,
            "row": slot.row,
            "side": slot.side,
            "axis": axis,
            "travel": float(travel),
            "direction": float(direction),
        }
    )
    fader_map.setdefault(
        bone_name,
        {
            "shape_key": slot.shape_key_name,
            "row": slot.row,
            "side": slot.side,
            "palette": palette,
        },
    )
    return True


def _plan_mode2_metrics(scale: float) -> dict:
    s = float(scale)
    small_box = 0.068 * s
    gap = 0.016 * s
    mouth_box = 0.136 * s
    slider_travel = 0.054 * s
    slider_gap_x = 0.018 * s
    slider_step_z = 0.036 * s
    corner_w = small_box * 2.0 + gap + slider_gap_x + slider_travel * 0.7
    corner_h = 0.088 * s
    label_h = 0.018 * s
    row_gap = 0.028 * s

    corner_cy = corner_h * 0.5
    mouth_cy = corner_h + row_gap + mouth_box * 0.5
    top_cy = mouth_cy + mouth_box * 0.5 + row_gap + small_box * 0.5
    total_h = top_cy + small_box * 0.5 + label_h
    total_w = max(corner_w, mouth_box + slider_gap_x + slider_travel)

    brow_cx = small_box * 0.5
    eye_cx = small_box + gap + small_box * 0.5
    upper_dot_x = small_box + gap * 0.5
    upper_dot_y = top_cy - small_box * 0.44
    mouth_cx = mouth_box * 0.5
    mouth_dot_y = mouth_cy - mouth_box * 0.36
    slider_x = mouth_box + slider_gap_x
    slider_ys = [mouth_cy + slider_step_z, mouth_cy, mouth_cy - slider_step_z]
    corner_cx = corner_w * 0.5
    corner_r_x = corner_cx - corner_w * 0.25
    corner_l_x = corner_cx + corner_w * 0.25

    return {
        "scale": s,
        "small_box": small_box,
        "small_h": small_box * 0.5,
        "mouth_box": mouth_box,
        "mouth_h": mouth_box * 0.5,
        "slider_travel": slider_travel,
        "corner_w": corner_w,
        "corner_h": corner_h,
        "corner_ch": corner_h * 0.25,
        "total_w": total_w,
        "total_h": total_h,
        "brow_pos": (brow_cx, top_cy),
        "eye_pos": (eye_cx, top_cy),
        "upper_dot_pos": (upper_dot_x, upper_dot_y),
        "mouth_pos": (mouth_cx, mouth_cy),
        "mouth_dot_pos": (mouth_cx, mouth_dot_y),
        "slider_x": slider_x,
        "slider_ys": slider_ys,
        "corner_pos": (corner_cx, corner_cy),
        "corner_r_pos": (corner_r_x, corner_cy),
        "corner_l_pos": (corner_l_x, corner_cy),
        "diamond_r": 0.011 * s,
        "ring_r": 0.022 * s,
        "dot_r": 0.0055 * s,
        "label_size": 0.0135 * s,
        "label_pad": 0.005 * s,
    }


def _mode2_label_specs(m: dict) -> list:
    sb_top = m["brow_pos"][1] + m["small_h"] + m["label_pad"]
    mb_top = m["mouth_pos"][1] + m["mouth_h"] + m["label_pad"]
    cb_top = m["corner_pos"][1] + m["corner_h"] * 0.5 + m["label_pad"]
    sz = m["label_size"]
    return [
        TextLabelSpec("Eyebrows", m["brow_pos"][0] - m["small_h"], sb_top, sz, align_x="LEFT"),
        TextLabelSpec("Eyes", m["eye_pos"][0] - m["small_h"], sb_top, sz, align_x="LEFT"),
        TextLabelSpec("Mouth", m["mouth_pos"][0] - m["mouth_h"], mb_top, sz, align_x="LEFT"),
        TextLabelSpec("Mouth Corner", m["corner_pos"][0] - m["corner_w"] * 0.5, cb_top, sz, align_x="LEFT"),
    ]


def _mode2_create_widgets(char_name: str, m: dict, widget_coll, has_cheeks: bool) -> dict:
    s = m["scale"]
    prefix = f"WGT_MorphRig_M2_{char_name}_"
    widgets = {
        "quad_small": widget_factory.create_m2_quad_box_widget(f"{prefix}QuadSmall", m["small_box"], widget_coll),
        "quad_mouth": widget_factory.create_m2_quad_box_widget(f"{prefix}QuadMouth", m["mouth_box"], widget_coll),
        "slider_track": widget_factory.create_m2_mouth_slider_track_widget(f"{prefix}SliderTrack", m["slider_travel"], widget_coll),
        "corner_box": widget_factory.create_m2_corner_box_widget(f"{prefix}CornerBox", m["corner_w"], m["corner_h"], widget_coll),
        "diamond": widget_factory.create_m2_diamond_widget(f"{prefix}Diamond", m["diamond_r"], widget_coll),
        "diamond_ring": widget_factory.create_m2_diamond_ring_widget(f"{prefix}DiamondRing", m["diamond_r"], m["ring_r"], widget_coll),
        "dot": widget_factory.create_m2_dot_widget(f"{prefix}Dot", m["dot_r"], widget_coll),
        "of_brow_r": widget_factory.create_m2_onface_brow_widget(f"{prefix}OFBrow_R", 0.048 * s, 0.011 * s, "R", widget_coll),
        "of_brow_l": widget_factory.create_m2_onface_brow_widget(f"{prefix}OFBrow_L", 0.048 * s, 0.011 * s, "L", widget_coll),
        "of_circle": widget_factory.create_m2_onface_circle_widget(f"{prefix}OFCircle", 0.0055 * s, widget_coll),
        "of_eye_r": widget_factory.create_m2_onface_eye_widget(f"{prefix}OFEye_R", 0.032 * s, 0.016 * s, "R", widget_coll),
        "of_eye_l": widget_factory.create_m2_onface_eye_widget(f"{prefix}OFEye_L", 0.032 * s, 0.016 * s, "L", widget_coll),
        "of_nose": widget_factory.create_m2_onface_nose_widget(f"{prefix}OFNose", 0.019 * s, 0.008 * s, widget_coll),
        "of_mouth": widget_factory.create_m2_onface_mouth_widget(f"{prefix}OFMouth", 0.068 * s, 0.016 * s, widget_coll),
    }
    if has_cheeks:
        widgets["of_cheek"] = widget_factory.create_m2_onface_cheek_widget(f"{prefix}OFCheek", 0.012 * s, 0.011 * s, widget_coll)
    return widgets


def _mode2_onface_positions(bounds_min: Vector, bounds_max: Vector) -> dict:
    w = max(bounds_max.x - bounds_min.x, 0.14)
    h = max(bounds_max.z - bounds_min.z, 0.18)
    mid_x = (bounds_min.x + bounds_max.x) * 0.5
    front_y = bounds_min.y - max(0.015, w * 0.06)
    base_z = bounds_min.z

    brow_z = base_z + h * 0.67
    brow_tip_z = base_z + h * 0.61
    eye_z = base_z + h * 0.53
    cheek_z = base_z + h * 0.40
    nose_z = base_z + h * 0.39
    mouth_z = base_z + h * 0.29

    # Character R is viewer-left (-X); character L is viewer-right (+X).
    return {
        "origin": Vector((mid_x, front_y, base_z)),
        "brow_r": Vector((-w * 0.20, 0.0, brow_z - base_z)),
        "brow_l": Vector((w * 0.20, 0.0, brow_z - base_z)),
        "brow_tip_r": Vector((-w * 0.30, 0.0, brow_tip_z - base_z)),
        "brow_tip_l": Vector((w * 0.30, 0.0, brow_tip_z - base_z)),
        "eye_r": Vector((-w * 0.22, 0.0, eye_z - base_z)),
        "eye_l": Vector((w * 0.22, 0.0, eye_z - base_z)),
        "cheek_r": Vector((-w * 0.28, 0.0, cheek_z - base_z)),
        "cheek_l": Vector((w * 0.28, 0.0, cheek_z - base_z)),
        "nose": Vector((0.0, 0.0, nose_z - base_z)),
        "mouth": Vector((0.0, 0.0, mouth_z - base_z)),
        "travel": max(0.02, min(w, h) * 0.14),
    }


def _mode2_bind_all_controls(
    target_mesh,
    joy_arm,
    onface_arm,
    slots: Sequence[ControlSlot],
    cheek_slots: Sequence[ControlSlot],
    m: dict,
    joy_names: dict,
    onface_names: dict,
    of_travel: float,
) -> tuple[list, dict, list, dict]:
    """Bind Mode 2 joystick and on-face bones with strict 1:1 shape-key ownership."""
    used_keys: set = set()
    joy_bindings: list = []
    joy_fader_map: dict = {}
    of_bindings: list = []
    of_fader_map: dict = {}

    small_h = m["small_h"]
    mouth_h = m["mouth_h"]
    sld_travel = m["slider_travel"]
    corner_ch = m["corner_ch"]

    # 1. Eyebrows 2D box
    b_brow = joy_names["joy_eyebrows"]
    _m2_bind_control(target_mesh, joy_arm, b_brow, _m2_pick_slot(slots, "Eyebrows", ("Up", "Happy"), used_keys), "LOC_Y", small_h, 1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")
    _m2_bind_control(target_mesh, joy_arm, b_brow, _m2_pick_slot(slots, "Eyebrows", ("Down", "Serious"), used_keys), "LOC_Y", small_h, -1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")
    _m2_bind_control(target_mesh, joy_arm, b_brow, _m2_pick_slot(slots, "Eyebrows", ("Angry", "Angry 2", "Furrow"), used_keys), "LOC_X", small_h, 1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")
    _m2_bind_control(target_mesh, joy_arm, b_brow, _m2_pick_slot(slots, "Eyebrows", ("Sad", "Sad 2"), used_keys), "LOC_X", small_h, -1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")

    # 2. Eyes 2D box
    b_eyes = joy_names["joy_eyes"]
    _m2_bind_control(target_mesh, joy_arm, b_eyes, _m2_pick_slot(slots, "Eyes", ("Wide",), used_keys), "LOC_Y", small_h, 1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")
    _m2_bind_control(target_mesh, joy_arm, b_eyes, _m2_pick_slot(slots, "Eyes", ("Blink",), used_keys), "LOC_Y", small_h, -1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")
    _m2_bind_control(target_mesh, joy_arm, b_eyes, _m2_pick_slot(slots, "Eyes", ("Smile", "Smile 2"), used_keys), "LOC_X", small_h, 1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")
    _m2_bind_control(target_mesh, joy_arm, b_eyes, _m2_pick_slot(slots, "Eyes", ("Jito", "Sharp", "Calm"), used_keys), "LOC_X", small_h, -1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")

    # 3. Upper center yellow dot
    b_udot = joy_names["joy_upper_dot"]
    udot_slot = _m2_pick_slot(slots, "Eyes", ("Calm", "Calm 2"), used_keys) or _m2_pick_any_unused(slots, ("Emotes", "Eyes"), used_keys)
    _m2_bind_control(target_mesh, joy_arm, b_udot, udot_slot, "LOC_Y", m["dot_r"] * 2.0, 1.0, used_keys, joy_bindings, joy_fader_map, "THEME09")

    # 4. Mouth 2D joystick (I/U/O/E vowels)
    b_mouth = joy_names["joy_mouth"]
    for vowel_label, (axis, direction) in _MOUTH_JOYSTICK_AXES.items():
        slot = _m2_pick_slot(slots, "Vowels", (vowel_label,), used_keys)
        _m2_bind_control(target_mesh, joy_arm, b_mouth, slot, axis, mouth_h, direction, used_keys, joy_bindings, joy_fader_map, "THEME04")

    # 5. Mouth bottom yellow dot
    b_mdot = joy_names["joy_mouth_dot"]
    mdot_slot = _m2_pick_slot(slots, "Vowels", ("N",), used_keys) or _m2_pick_slot(slots, "Lips", ("Tongue", "Cat"), used_keys)
    _m2_bind_control(target_mesh, joy_arm, b_mdot, mdot_slot, "LOC_Y", m["dot_r"] * 2.0, 1.0, used_keys, joy_bindings, joy_fader_map, "THEME09")

    # 6. 3 horizontal side sliders next to Mouth box
    sld_candidates = (
        _m2_pick_slot(slots, "Vowels", ("A", "A 2"), used_keys),
        _m2_pick_slot(slots, "Vowels", ("N",), used_keys) or _m2_pick_slot(slots, "Lips", ("Tongue", "Cat"), used_keys),
        _m2_pick_slot(slots, "Lips", ("Wide", "Narrow", "Mouth H/V"), used_keys) or _m2_pick_any_unused(slots, ("Lips", "Vowels"), used_keys),
    )
    for idx, slot in enumerate(sld_candidates, start=1):
        b_sld = joy_names[f"sld_mouth_{idx}"]
        if slot is None:
            slot = _m2_pick_any_unused(slots, ("Lips", "Vowels"), used_keys)
        _m2_bind_control(target_mesh, joy_arm, b_sld, slot, "LOC_X", sld_travel, 1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")

    # 7. Mouth Corner dual joysticks (R = left diamond, L = right diamond)
    for side_key, side_code in (("corner_r", "R"), ("corner_l", "L")):
        b_corner = joy_names[side_key]
        _m2_bind_control(target_mesh, joy_arm, b_corner, _m2_pick_slot(slots, "Lips", ("Smile", "Smile 1", "Smile 2"), used_keys, side=side_code), "LOC_Y", corner_ch, 1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")
        _m2_bind_control(target_mesh, joy_arm, b_corner, _m2_pick_slot(slots, "Lips", ("Frown", "Frown 2"), used_keys, side=side_code), "LOC_Y", corner_ch, -1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")
        _m2_bind_control(target_mesh, joy_arm, b_corner, _m2_pick_slot(slots, "Lips", ("Wide",), used_keys, side=side_code), "LOC_X", corner_ch, 1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")
        _m2_bind_control(target_mesh, joy_arm, b_corner, _m2_pick_slot(slots, "Lips", ("Narrow", "Narrow 2"), used_keys, side=side_code), "LOC_X", corner_ch, -1.0, used_keys, joy_bindings, joy_fader_map, "THEME04")

    # 8. On-face overlay controls (bind remaining unused slots so zero silent driver clobbering)
    for side_code, key_name in (("R", "brow_r"), ("L", "brow_l")):
        slot = _m2_pick_slot(slots, "Eyebrows", ("Happy", "Sad", "Angry", "Up", "Down"), used_keys, side=side_code, allow_bilateral_fallback=False)
        _m2_bind_control(target_mesh, onface_arm, onface_names[key_name], slot, "LOC_Y", of_travel, 1.0, used_keys, of_bindings, of_fader_map, "THEME09")

    for side_code, key_name in (("R", "brow_tip_r"), ("L", "brow_tip_l")):
        slot = _m2_pick_slot(slots, "Eyebrows", ("Down", "Furrow", "Angry", "Sad"), used_keys, side=side_code, allow_bilateral_fallback=False)
        _m2_bind_control(target_mesh, onface_arm, onface_names[key_name], slot, "LOC_Y", of_travel, 1.0, used_keys, of_bindings, of_fader_map, "THEME01")

    for side_code, key_name in (("R", "eye_r"), ("L", "eye_l")):
        slot = _m2_pick_slot(slots, "Eyes", ("Wink", "Wink 2", "Blink", "Smile"), used_keys, side=side_code, allow_bilateral_fallback=False)
        _m2_bind_control(target_mesh, onface_arm, onface_names[key_name], slot, "LOC_Y", of_travel, -1.0, used_keys, of_bindings, of_fader_map, "THEME04")

    if cheek_slots:
        for side_code, key_name in (("R", "cheek_r"), ("L", "cheek_l")):
            slot = next((s for s in cheek_slots if s.side == side_code and s.shape_key_name not in used_keys), None)
            if slot is None:
                slot = next((s for s in cheek_slots if s.shape_key_name not in used_keys), None)
            _m2_bind_control(target_mesh, onface_arm, onface_names[key_name], slot, "LOC_Y", of_travel, 1.0, used_keys, of_bindings, of_fader_map, "THEME04")

    jaw_slot = _m2_pick_slot(slots, "Lips", ("Mouth H/V", "Cat", "Smile"), used_keys) or _m2_pick_any_unused(slots, ("Lips", "Vowels"), used_keys)
    _m2_bind_control(target_mesh, onface_arm, onface_names["mouth"], jaw_slot, "LOC_Y", of_travel, 1.0, used_keys, of_bindings, of_fader_map, "THEME04")

    return joy_bindings, joy_fader_map, of_bindings, of_fader_map


def _build_mode2_embedded(
    context,
    target_mesh,
    embed_arm,
    head_bone_name: str,
    slots: Sequence[ControlSlot],
    cheek_slots: Sequence[ControlSlot],
    char_name: str,
    widget_coll,
    scale: float,
    follow_head_bone: bool,
    bounds_min: Vector,
    bounds_max: Vector,
    mid_y: float,
    build_options: dict,
    follow_head_rotation: float,
) -> bpy.types.Object:
    m = _plan_mode2_metrics(scale)
    has_cheeks = bool(cheek_slots)
    widgets = _mode2_create_widgets(char_name, m, widget_coll, has_cheeks)
    of_pos = _mode2_onface_positions(bounds_min, bounds_max)

    inv_world = embed_arm.matrix_world.inverted_safe()
    inv_rot = inv_world.to_3x3()
    axis_x = (inv_rot @ Vector((1.0, 0.0, 0.0))).normalized()
    axis_front = (inv_rot @ Vector((0.0, -1.0, 0.0))).normalized()
    axis_z = (inv_rot @ Vector((0.0, 0.0, 1.0))).normalized()
    local_scale = (inv_rot @ Vector((1.0, 0.0, 0.0))).length
    if local_scale <= 1e-6:
        local_scale = 1.0

    joy_origin_world = Vector((bounds_max.x + 0.10, mid_y, bounds_max.z - m["total_h"]))
    joy_origin_local = inv_world @ joy_origin_world
    of_origin_local = inv_world @ of_pos["origin"]

    owned_bones = []
    root_bones = []
    frame_names = {}
    joy_names = {}
    onface_names = {}
    owned_collections = []
    label_objs = []
    joy_len = 0.03 * local_scale

    try:
        with _edit_armature_context(context, embed_arm) as edit_bones:
            used_names = set(edit_bones.keys())
            head_eb = edit_bones.get(head_bone_name) if (follow_head_bone and head_bone_name) else None
            head_pivot_offset = head_eb.head.copy() if head_eb is not None else Vector((0.0, 0.0, 0.0))

            def _add_bone(raw_name, pos_vec, parent_eb, tail_vec=None):
                bname = _unique_name(raw_name, used_names)
                eb = edit_bones.new(bname)
                eb.head = pos_vec
                eb.tail = (pos_vec + joy_len * axis_z) if tail_vec is None else tail_vec
                eb.align_roll(axis_front)
                eb.parent = parent_eb
                eb.use_connect = False
                eb.use_deform = False
                owned_bones.append(bname)
                return bname, eb

            def _local_pt(origin, x, z):
                return origin + (x * local_scale) * axis_x + (z * local_scale) * axis_z

            # Side Joystick Board Root (follows head_bone with blendable rotation)
            adj_joy_origin = joy_origin_local - head_pivot_offset
            joy_root_name, joy_root = _add_bone(
                EMBEDDED_JOYSTICK_ROOT_NAME,
                adj_joy_origin,
                None,
                adj_joy_origin + (0.05 * local_scale) * axis_z,
            )
            joy_root.use_inherit_rotation = False
            root_bones.append(joy_root_name)

            # Frame guides
            frame_names["eyebrows"], _ = _add_bone("MorphRig_Frame_Eyebrows", _local_pt(adj_joy_origin, *m["brow_pos"]), joy_root)
            frame_names["eyes"], _ = _add_bone("MorphRig_Frame_Eyes", _local_pt(adj_joy_origin, *m["eye_pos"]), joy_root)
            frame_names["mouth"], _ = _add_bone("MorphRig_Frame_Mouth", _local_pt(adj_joy_origin, *m["mouth_pos"]), joy_root)
            for idx, sy in enumerate(m["slider_ys"], start=1):
                frame_names[f"sld_{idx}"], _ = _add_bone(f"MorphRig_Frame_Sld_{idx}", _local_pt(adj_joy_origin, m["slider_x"], sy), joy_root)
            frame_names["corner"], _ = _add_bone("MorphRig_Frame_Corner", _local_pt(adj_joy_origin, *m["corner_pos"]), joy_root)

            # Joystick controls
            joy_names["joy_eyebrows"], _ = _add_bone("MorphRig_Joy_Eyebrows", _local_pt(adj_joy_origin, *m["brow_pos"]), joy_root)
            joy_names["joy_eyes"], _ = _add_bone("MorphRig_Joy_Eyes", _local_pt(adj_joy_origin, *m["eye_pos"]), joy_root)
            joy_names["joy_upper_dot"], _ = _add_bone("MorphRig_Joy_UpperDot", _local_pt(adj_joy_origin, *m["upper_dot_pos"]), joy_root)
            joy_names["joy_mouth"], _ = _add_bone("MorphRig_Joy_Mouth", _local_pt(adj_joy_origin, *m["mouth_pos"]), joy_root)
            joy_names["joy_mouth_dot"], _ = _add_bone("MorphRig_Joy_MouthDot", _local_pt(adj_joy_origin, *m["mouth_dot_pos"]), joy_root)
            for idx, sy in enumerate(m["slider_ys"], start=1):
                joy_names[f"sld_mouth_{idx}"], _ = _add_bone(f"MorphRig_Sld_Mouth_{idx}", _local_pt(adj_joy_origin, m["slider_x"], sy), joy_root)
            joy_names["corner_r"], _ = _add_bone("MorphRig_Joy_Corner_R", _local_pt(adj_joy_origin, *m["corner_r_pos"]), joy_root)
            joy_names["corner_l"], _ = _add_bone("MorphRig_Joy_Corner_L", _local_pt(adj_joy_origin, *m["corner_l_pos"]), joy_root)

            # On-Face Overlay Root (ALWAYS directly parented to head bone for exact pivot orbit)
            of_head_eb = edit_bones.get(head_bone_name) if head_bone_name else None
            of_root_name, of_root = _add_bone(
                EMBEDDED_ONFACE_ROOT_NAME,
                of_origin_local,
                of_head_eb,
                of_origin_local + (0.04 * local_scale) * axis_z,
            )
            of_root.use_inherit_rotation = True
            if hasattr(of_root, "inherit_scale"):
                of_root.inherit_scale = "FULL"
            elif hasattr(of_root, "use_inherit_scale"):
                of_root.use_inherit_scale = True
            root_bones.append(of_root_name)

            def _of_pt(vec):
                return of_origin_local + (vec.x * local_scale) * axis_x + (vec.z * local_scale) * axis_z

            onface_names["brow_r"], _ = _add_bone("MorphRig_OF_Brow_R", _of_pt(of_pos["brow_r"]), of_root)
            onface_names["brow_l"], _ = _add_bone("MorphRig_OF_Brow_L", _of_pt(of_pos["brow_l"]), of_root)
            onface_names["brow_tip_r"], _ = _add_bone("MorphRig_OF_BrowTip_R", _of_pt(of_pos["brow_tip_r"]), of_root)
            onface_names["brow_tip_l"], _ = _add_bone("MorphRig_OF_BrowTip_L", _of_pt(of_pos["brow_tip_l"]), of_root)
            onface_names["eye_r"], _ = _add_bone("MorphRig_OF_Eye_R", _of_pt(of_pos["eye_r"]), of_root)
            onface_names["eye_l"], _ = _add_bone("MorphRig_OF_Eye_L", _of_pt(of_pos["eye_l"]), of_root)
            if has_cheeks:
                onface_names["cheek_r"], _ = _add_bone("MorphRig_OF_Cheek_R", _of_pt(of_pos["cheek_r"]), of_root)
                onface_names["cheek_l"], _ = _add_bone("MorphRig_OF_Cheek_L", _of_pt(of_pos["cheek_l"]), of_root)
            onface_names["nose"], _ = _add_bone("MorphRig_OF_Nose", _of_pt(of_pos["nose"]), of_root)
            onface_names["mouth"], _ = _add_bone("MorphRig_OF_Mouth", _of_pt(of_pos["mouth"]), of_root)

        _set_object_mode(context, embed_arm, "POSE")
        pose_bones = embed_arm.pose.bones

        # Configure roots
        joy_root_pb = pose_bones[joy_root_name]
        joy_root_pb.bone.hide_select = False
        _assign_visible_collection(embed_arm.data, joy_root_pb, M2_BOARD_COLLECTION, "THEME09", owned_collections)
        if follow_head_bone and head_bone_name and pose_bones.get(head_bone_name) is not None:
            _apply_follow_head_rotation_constraint(joy_root_pb, embed_arm, head_bone_name, follow_head_rotation)

        of_root_pb = pose_bones[of_root_name]
        of_root_pb.bone.hide_select = True
        _assign_visible_collection(embed_arm.data, of_root_pb, M2_ONFACE_COLLECTION, "DEFAULT", owned_collections)

        # Configure frames
        frame_widget_map = {
            "eyebrows": widgets["quad_small"],
            "eyes": widgets["quad_small"],
            "mouth": widgets["quad_mouth"],
            "sld_1": widgets["slider_track"],
            "sld_2": widgets["slider_track"],
            "sld_3": widgets["slider_track"],
            "corner": widgets["corner_box"],
        }
        for key, bname in frame_names.items():
            pb = pose_bones[bname]
            pb.custom_shape = frame_widget_map[key]
            pb.use_custom_shape_bone_size = False
            pb.lock_location = (True, True, True)
            pb.lock_rotation = (True, True, True)
            pb.lock_scale = (True, True, True)
            pb.bone.hide_select = True
            _assign_visible_collection(embed_arm.data, pb, M2_BOARD_COLLECTION, "DEFAULT", owned_collections)

        # Configure joystick controls
        sh = m["small_h"]
        mh = m["mouth_h"]
        ch = m["corner_ch"]
        dr = m["dot_r"] * 2.0
        for key, wgt, pal, lim_min, lim_max, lock_loc in (
            ("joy_eyebrows", widgets["diamond"], "THEME04", (-sh, -sh, 0.0), (sh, sh, 0.0), (False, False, True)),
            ("joy_eyes", widgets["diamond"], "THEME04", (-sh, -sh, 0.0), (sh, sh, 0.0), (False, False, True)),
            ("joy_upper_dot", widgets["dot"], "THEME09", (0.0, 0.0, 0.0), (0.0, dr, 0.0), (True, False, True)),
            ("joy_mouth", widgets["diamond_ring"], "THEME04", (-mh, -mh, 0.0), (mh, mh, 0.0), (False, False, True)),
            ("joy_mouth_dot", widgets["dot"], "THEME09", (0.0, 0.0, 0.0), (0.0, dr, 0.0), (True, False, True)),
            ("sld_mouth_1", widgets["diamond"], "THEME04", (0.0, 0.0, 0.0), (m["slider_travel"], 0.0, 0.0), (False, True, True)),
            ("sld_mouth_2", widgets["diamond"], "THEME04", (0.0, 0.0, 0.0), (m["slider_travel"], 0.0, 0.0), (False, True, True)),
            ("sld_mouth_3", widgets["diamond"], "THEME04", (0.0, 0.0, 0.0), (m["slider_travel"], 0.0, 0.0), (False, True, True)),
            ("corner_r", widgets["diamond"], "THEME04", (-ch, -ch, 0.0), (ch, ch, 0.0), (False, False, True)),
            ("corner_l", widgets["diamond"], "THEME04", (-ch, -ch, 0.0), (ch, ch, 0.0), (False, False, True)),
        ):
            pb = pose_bones[joy_names[key]]
            _configure_constrained_pose_bone(pb, wgt, lock_loc, lim_min, lim_max)
            _assign_visible_collection(embed_arm.data, pb, M2_CONTROLS_COLLECTION, pal, owned_collections)

        # Configure on-face overlay controls
        ot = of_pos["travel"]
        of_specs = [
            ("brow_r", widgets["of_brow_r"], "THEME09"),
            ("brow_l", widgets["of_brow_l"], "THEME09"),
            ("brow_tip_r", widgets["of_circle"], "THEME01"),
            ("brow_tip_l", widgets["of_circle"], "THEME01"),
            ("eye_r", widgets["of_eye_r"], "THEME04"),
            ("eye_l", widgets["of_eye_l"], "THEME04"),
            ("nose", widgets["of_nose"], "THEME03"),
            ("mouth", widgets["of_mouth"], "THEME04"),
        ]
        if has_cheeks:
            of_specs.extend([
                ("cheek_r", widgets["of_cheek"], "THEME04"),
                ("cheek_l", widgets["of_cheek"], "THEME04"),
            ])
        for key, wgt, pal in of_specs:
            pb = pose_bones[onface_names[key]]
            _configure_constrained_pose_bone(pb, wgt, (False, False, True), (-ot, -ot, 0.0), (ot, ot, 0.0))
            _assign_visible_collection(embed_arm.data, pb, M2_ONFACE_COLLECTION, pal, owned_collections)

        _set_object_mode(context, embed_arm, "OBJECT")

        # Bind drivers
        joy_bindings, joy_fader_map, of_bindings, of_fader_map = _mode2_bind_all_controls(
            target_mesh,
            embed_arm,
            embed_arm,
            slots,
            cheek_slots,
            m,
            joy_names,
            onface_names,
            ot,
        )
        all_bindings = joy_bindings + of_bindings
        all_fader_map = {}
        all_fader_map.update(joy_fader_map)
        all_fader_map.update(of_fader_map)

        # Labels on joystick board root
        label_specs = _mode2_label_specs(m)
        label_obj = widget_factory.build_merged_board_labels_object(
            context,
            f"{char_name}_M2",
            label_specs,
            embed_arm,
            board_root_bone_name=joy_root_name,
            board_root_length=0.05 * local_scale,
            target_collection=embed_arm.users_collection[0] if embed_arm.users_collection else context.scene.collection,
            label_color=(1.0, 1.0, 1.0, 1.0),
            material_name=widget_factory.LABEL_MAT_FACE,
        )
        label_objs.append(label_obj)

        embed_arm["morphrig_target_mesh"] = target_mesh.name
        embed_arm["morphrig_board_role"] = "embedded"
        embed_arm["morphrig_board_mode"] = "MODE_2"
        embed_arm["morphrig_embedded"] = True
        embed_arm["morphrig_follow_head_rotation"] = _clamp_influence(follow_head_rotation)
        embed_arm["morphrig_widget_collection"] = widget_coll.name
        embed_arm["morphrig_owned_bones"] = json.dumps(owned_bones, ensure_ascii=False)
        embed_arm["morphrig_root_bones"] = json.dumps(root_bones, ensure_ascii=False)
        embed_arm["morphrig_owned_collections"] = json.dumps(owned_collections, ensure_ascii=False)
        embed_arm["morphrig_labels_objects"] = json.dumps([obj.name for obj in label_objs], ensure_ascii=False)
        embed_arm["morphrig_fader_map"] = json.dumps(all_fader_map, ensure_ascii=False)
        embed_arm["morphrig_driver_bindings"] = json.dumps(all_bindings, ensure_ascii=False)
        embed_arm["morphrig_vowel_keys"] = json.dumps(
            _collect_vowel_keys([(e["row"], e["shape_key"]) for e in all_bindings]),
            ensure_ascii=False,
        )
        embed_arm["morphrig_build_options"] = json.dumps(build_options, ensure_ascii=False)
        embed_arm["morphrig_kuchisync_passthrough"] = False
        return embed_arm
    except Exception:
        for obj in label_objs:
            if _is_alive(obj):
                _remove_object_with_mesh(obj)
        if owned_bones:
            try:
                with _edit_armature_context(context, embed_arm) as edit_bones:
                    for bname in owned_bones:
                        eb = edit_bones.get(bname)
                        if eb is not None:
                            edit_bones.remove(eb)
            except Exception:
                pass
        for obj in widgets.values():
            if _is_alive(obj):
                _remove_object_with_mesh(obj)
        raise


def _build_mode2_standalone(
    context,
    target_mesh,
    mmr_info,
    slots: Sequence[ControlSlot],
    cheek_slots: Sequence[ControlSlot],
    char_name: str,
    widget_coll,
    scale: float,
    follow_head_bone: bool,
    bounds_min: Vector,
    bounds_max: Vector,
    mid_y: float,
    build_options: dict,
    follow_head_rotation: float,
) -> bpy.types.Object:
    m = _plan_mode2_metrics(scale)
    has_cheeks = bool(cheek_slots)
    widgets = _mode2_create_widgets(char_name, m, widget_coll, has_cheeks)
    of_pos = _mode2_onface_positions(bounds_min, bounds_max)

    joy_location = Vector((bounds_max.x + 0.10, mid_y, bounds_max.z - m["total_h"]))
    joy_board = _create_board_object(
        context, f"{BOARD_PREFIX}{char_name}", target_mesh, char_name, "mode2_joystick", joy_location, widget_coll
    )
    onface_board = _create_board_object(
        context, f"{ONFACE_BOARD_PREFIX}{char_name}", target_mesh, char_name, "mode2_onface", of_pos["origin"], widget_coll
    )
    joy_board["morphrig_board_mode"] = "MODE_2"
    onface_board["morphrig_board_mode"] = "MODE_2"
    onface_board["morphrig_is_onface_rig"] = True

    joy_names = {}
    frame_names = {}
    onface_names = {}
    label_objs = []
    joy_len = 0.03 * m["scale"]

    try:
        # 1. Populate joystick board armature
        with _edit_armature_context(context, joy_board) as edit_bones:
            used = set()

            def _add_jbone(name, x, z, parent=None, tail_z=None):
                bname = _unique_name(name, used)
                eb = edit_bones.new(bname)
                eb.head = Vector((x, 0.0, z))
                eb.tail = Vector((x, 0.0, z + (joy_len if tail_z is None else tail_z)))
                eb.align_roll(Vector((0.0, -1.0, 0.0)))
                eb.parent = parent
                eb.use_connect = False
                eb.use_deform = False
                return bname, eb

            root_name, root_eb = _add_jbone("MorphRig_Joystick_Root", 0.0, 0.0, None, 0.05 * m["scale"])
            frame_names["eyebrows"], _ = _add_jbone("MorphRig_Frame_Eyebrows", *m["brow_pos"], root_eb)
            frame_names["eyes"], _ = _add_jbone("MorphRig_Frame_Eyes", *m["eye_pos"], root_eb)
            frame_names["mouth"], _ = _add_jbone("MorphRig_Frame_Mouth", *m["mouth_pos"], root_eb)
            for idx, sy in enumerate(m["slider_ys"], start=1):
                frame_names[f"sld_{idx}"], _ = _add_jbone(f"MorphRig_Frame_Sld_{idx}", m["slider_x"], sy, root_eb)
            frame_names["corner"], _ = _add_jbone("MorphRig_Frame_Corner", *m["corner_pos"], root_eb)

            joy_names["joy_eyebrows"], _ = _add_jbone("MorphRig_Joy_Eyebrows", *m["brow_pos"], root_eb)
            joy_names["joy_eyes"], _ = _add_jbone("MorphRig_Joy_Eyes", *m["eye_pos"], root_eb)
            joy_names["joy_upper_dot"], _ = _add_jbone("MorphRig_Joy_UpperDot", *m["upper_dot_pos"], root_eb)
            joy_names["joy_mouth"], _ = _add_jbone("MorphRig_Joy_Mouth", *m["mouth_pos"], root_eb)
            joy_names["joy_mouth_dot"], _ = _add_jbone("MorphRig_Joy_MouthDot", *m["mouth_dot_pos"], root_eb)
            for idx, sy in enumerate(m["slider_ys"], start=1):
                joy_names[f"sld_mouth_{idx}"], _ = _add_jbone(f"MorphRig_Sld_Mouth_{idx}", m["slider_x"], sy, root_eb)
            joy_names["corner_r"], _ = _add_jbone("MorphRig_Joy_Corner_R", *m["corner_r_pos"], root_eb)
            joy_names["corner_l"], _ = _add_jbone("MorphRig_Joy_Corner_L", *m["corner_l_pos"], root_eb)

        _set_object_mode(context, joy_board, "POSE")
        pb_root = joy_board.pose.bones[root_name]
        compat.assign_bone_to_collection(joy_board.data, pb_root, M2_BOARD_COLLECTION, "THEME09")
        frame_widget_map = {
            "eyebrows": widgets["quad_small"],
            "eyes": widgets["quad_small"],
            "mouth": widgets["quad_mouth"],
            "sld_1": widgets["slider_track"],
            "sld_2": widgets["slider_track"],
            "sld_3": widgets["slider_track"],
            "corner": widgets["corner_box"],
        }
        for key, bname in frame_names.items():
            pb = joy_board.pose.bones[bname]
            pb.custom_shape = frame_widget_map[key]
            pb.use_custom_shape_bone_size = False
            pb.lock_location = (True, True, True)
            pb.lock_rotation = (True, True, True)
            pb.lock_scale = (True, True, True)
            pb.bone.hide_select = True
            compat.assign_bone_to_collection(joy_board.data, pb, M2_BOARD_COLLECTION, "DEFAULT")

        sh = m["small_h"]
        mh = m["mouth_h"]
        ch = m["corner_ch"]
        dr = m["dot_r"] * 2.0
        for key, wgt, pal, lim_min, lim_max, lock_loc in (
            ("joy_eyebrows", widgets["diamond"], "THEME04", (-sh, -sh, 0.0), (sh, sh, 0.0), (False, False, True)),
            ("joy_eyes", widgets["diamond"], "THEME04", (-sh, -sh, 0.0), (sh, sh, 0.0), (False, False, True)),
            ("joy_upper_dot", widgets["dot"], "THEME09", (0.0, 0.0, 0.0), (0.0, dr, 0.0), (True, False, True)),
            ("joy_mouth", widgets["diamond_ring"], "THEME04", (-mh, -mh, 0.0), (mh, mh, 0.0), (False, False, True)),
            ("joy_mouth_dot", widgets["dot"], "THEME09", (0.0, 0.0, 0.0), (0.0, dr, 0.0), (True, False, True)),
            ("sld_mouth_1", widgets["diamond"], "THEME04", (0.0, 0.0, 0.0), (m["slider_travel"], 0.0, 0.0), (False, True, True)),
            ("sld_mouth_2", widgets["diamond"], "THEME04", (0.0, 0.0, 0.0), (m["slider_travel"], 0.0, 0.0), (False, True, True)),
            ("sld_mouth_3", widgets["diamond"], "THEME04", (0.0, 0.0, 0.0), (m["slider_travel"], 0.0, 0.0), (False, True, True)),
            ("corner_r", widgets["diamond"], "THEME04", (-ch, -ch, 0.0), (ch, ch, 0.0), (False, False, True)),
            ("corner_l", widgets["diamond"], "THEME04", (-ch, -ch, 0.0), (ch, ch, 0.0), (False, False, True)),
        ):
            pb = joy_board.pose.bones[joy_names[key]]
            _configure_constrained_pose_bone(pb, wgt, lock_loc, lim_min, lim_max)
            compat.assign_bone_to_collection(joy_board.data, pb, M2_CONTROLS_COLLECTION, pal)
        _set_object_mode(context, joy_board, "OBJECT")

        # 2. Populate on-face armature
        with _edit_armature_context(context, onface_board) as edit_bones:
            used_of = set()

            def _add_ofbone(name, vec, parent=None, tail_z=None):
                bname = _unique_name(name, used_of)
                eb = edit_bones.new(bname)
                eb.head = vec.copy()
                eb.tail = vec + Vector((0.0, 0.0, joy_len if tail_z is None else tail_z))
                eb.align_roll(Vector((0.0, -1.0, 0.0)))
                eb.parent = parent
                eb.use_connect = False
                eb.use_deform = False
                return bname, eb

            of_root_name, of_root_eb = _add_ofbone("MorphRig_FaceOverlay_Root", Vector((0.0, 0.0, 0.0)), None, 0.04 * m["scale"])
            onface_names["brow_r"], _ = _add_ofbone("MorphRig_OF_Brow_R", of_pos["brow_r"], of_root_eb)
            onface_names["brow_l"], _ = _add_ofbone("MorphRig_OF_Brow_L", of_pos["brow_l"], of_root_eb)
            onface_names["brow_tip_r"], _ = _add_ofbone("MorphRig_OF_BrowTip_R", of_pos["brow_tip_r"], of_root_eb)
            onface_names["brow_tip_l"], _ = _add_ofbone("MorphRig_OF_BrowTip_L", of_pos["brow_tip_l"], of_root_eb)
            onface_names["eye_r"], _ = _add_ofbone("MorphRig_OF_Eye_R", of_pos["eye_r"], of_root_eb)
            onface_names["eye_l"], _ = _add_ofbone("MorphRig_OF_Eye_L", of_pos["eye_l"], of_root_eb)
            if has_cheeks:
                onface_names["cheek_r"], _ = _add_ofbone("MorphRig_OF_Cheek_R", of_pos["cheek_r"], of_root_eb)
                onface_names["cheek_l"], _ = _add_ofbone("MorphRig_OF_Cheek_L", of_pos["cheek_l"], of_root_eb)
            onface_names["nose"], _ = _add_ofbone("MorphRig_OF_Nose", of_pos["nose"], of_root_eb)
            onface_names["mouth"], _ = _add_ofbone("MorphRig_OF_Mouth", of_pos["mouth"], of_root_eb)

        _set_object_mode(context, onface_board, "POSE")
        of_root_pb = onface_board.pose.bones[of_root_name]
        of_root_pb.bone.hide_select = True
        compat.assign_bone_to_collection(onface_board.data, of_root_pb, M2_ONFACE_COLLECTION, "DEFAULT")
        ot = of_pos["travel"]
        of_specs = [
            ("brow_r", widgets["of_brow_r"], "THEME09"),
            ("brow_l", widgets["of_brow_l"], "THEME09"),
            ("brow_tip_r", widgets["of_circle"], "THEME01"),
            ("brow_tip_l", widgets["of_circle"], "THEME01"),
            ("eye_r", widgets["of_eye_r"], "THEME04"),
            ("eye_l", widgets["of_eye_l"], "THEME04"),
            ("nose", widgets["of_nose"], "THEME03"),
            ("mouth", widgets["of_mouth"], "THEME04"),
        ]
        if has_cheeks:
            of_specs.extend([
                ("cheek_r", widgets["of_cheek"], "THEME04"),
                ("cheek_l", widgets["of_cheek"], "THEME04"),
            ])
        for key, wgt, pal in of_specs:
            pb = onface_board.pose.bones[onface_names[key]]
            _configure_constrained_pose_bone(pb, wgt, (False, False, True), (-ot, -ot, 0.0), (ot, ot, 0.0))
            compat.assign_bone_to_collection(onface_board.data, pb, M2_ONFACE_COLLECTION, pal)
        _set_object_mode(context, onface_board, "OBJECT")

        # 3. Bind drivers
        joy_bindings, joy_fader_map, of_bindings, of_fader_map = _mode2_bind_all_controls(
            target_mesh,
            joy_board,
            onface_board,
            slots,
            cheek_slots,
            m,
            joy_names,
            onface_names,
            ot,
        )

        # 4. Build merged labels for joystick board
        label_obj = widget_factory.build_merged_board_labels_object(
            context,
            f"{char_name}_M2",
            _mode2_label_specs(m),
            joy_board,
            board_root_bone_name=root_name,
            board_root_length=0.05 * m["scale"],
            target_collection=joy_board.users_collection[0] if joy_board.users_collection else context.scene.collection,
            label_color=(1.0, 1.0, 1.0, 1.0),
            material_name=widget_factory.LABEL_MAT_FACE,
        )
        label_objs.append(label_obj)

        # 5. Store metadata
        joy_board["morphrig_companion_board"] = onface_board.name
        onface_board["morphrig_companion_board"] = joy_board.name
        joy_board["morphrig_labels_objects"] = json.dumps([obj.name for obj in label_objs], ensure_ascii=False)
        joy_board["morphrig_fader_map"] = json.dumps(joy_fader_map, ensure_ascii=False)
        joy_board["morphrig_driver_bindings"] = json.dumps(joy_bindings, ensure_ascii=False)
        joy_board["morphrig_vowel_keys"] = json.dumps(
            _collect_vowel_keys([(e["row"], e["shape_key"]) for e in joy_bindings]),
            ensure_ascii=False,
        )
        joy_board["morphrig_build_options"] = json.dumps(build_options, ensure_ascii=False)
        joy_board["morphrig_follow_head_rotation"] = _clamp_influence(follow_head_rotation)
        joy_board["morphrig_kuchisync_passthrough"] = False

        onface_board["morphrig_fader_map"] = json.dumps(of_fader_map, ensure_ascii=False)
        onface_board["morphrig_driver_bindings"] = json.dumps(of_bindings, ensure_ascii=False)
        onface_board["morphrig_vowel_keys"] = json.dumps(
            _collect_vowel_keys([(e["row"], e["shape_key"]) for e in of_bindings]),
            ensure_ascii=False,
        )
        onface_board["morphrig_build_options"] = json.dumps(build_options, ensure_ascii=False)
        onface_board["morphrig_follow_head_rotation"] = 1.0
        onface_board["morphrig_kuchisync_passthrough"] = False

        # 6. Head parenting: on-face ALWAYS follows head bone full transform (no LIMIT_ROTATION);
        # side joystick board respects follow_head_bone and follow_head_rotation.
        if mmr_info.armature is not None and mmr_info.head_bone_name:
            mmr_arm = mmr_info.armature
            head_name = mmr_info.head_bone_name
            if mmr_arm.pose.bones.get(head_name) is not None:
                if follow_head_bone:
                    _parent_to_bone_keep_world(context, joy_board, mmr_arm, head_name, follow_head_rotation=follow_head_rotation)
                _parent_to_bone_keep_world(context, onface_board, mmr_arm, head_name, follow_head_rotation=1.0)
                lim = onface_board.constraints.get(FOLLOW_HEAD_ROT_CONSTRAINT_NAME)
                if lim is not None:
                    onface_board.constraints.remove(lim)
                onface_board["morphrig_follow_head_rotation"] = 1.0

        return joy_board
    except Exception:
        for obj in label_objs:
            if _is_alive(obj):
                _remove_object_with_mesh(obj)
        _discard_partial_board(context, joy_board, [])
        _discard_partial_board(context, onface_board, list(widgets.values()))
        raise


def build_facial_board(
    context,
    target_mesh,
    slots_override=None,
    follow_head_bone: bool = True,
    include_emotes: bool = True,
    include_unmapped: bool = False,
    board_scale: float = 1.0,
    track_height: float = 0.12,
    separate_mouth_board: bool = True,
    merge_into_mmr_rig: bool = True,
    follow_head_rotation: float = 1.0,
    board_mode: str = "MODE_1",
) -> bpy.types.Object:
    if target_mesh is None or target_mesh.type != "MESH":
        raise ValueError("Target must be a mesh object.")
    if target_mesh.data.shape_keys is None:
        raise ValueError(f"'{target_mesh.name}' has no shape keys.")

    mmr_bridge.install_mmr_rig_poll_guard()
    view_layer = getattr(context, "view_layer", None)
    prev_active = view_layer.objects.active if view_layer is not None else None
    prev_mode = prev_active.mode if prev_active is not None else "OBJECT"

    _ensure_object_mode(context)
    for board in find_all_boards():
        if board.get("morphrig_target_mesh") == target_mesh.name:
            remove_facial_board(context, board)

    if slots_override is not None:
        slots = _coerce_slots(slots_override, target_mesh)
    else:
        slots = semantic_mapper.scan_mesh_shape_keys(
            target_mesh, include_emotes=include_emotes, include_unmapped=include_unmapped
        )
    grouped = semantic_mapper.group_control_slots(
        slots, include_emotes=include_emotes, include_unmapped=include_unmapped
    )
    if not grouped:
        raise ValueError(f"No mappable shape keys found on '{target_mesh.name}'.")

    scale = float(board_scale)
    face_scale = scale * FACE_RIG_SCALE
    mouth_scale = scale * MOUTH_RIG_SCALE
    height_val = float(track_height)
    char_name = _truncate_bytes(_sanitize_token(target_mesh.name), _CHAR_NAME_BYTES)
    bounds_min, bounds_max = _world_bounds(context, target_mesh)
    mid_y = (bounds_min.y + bounds_max.y) / 2.0
    widget_coll = widget_factory.ensure_widget_collection(context, char_name)

    primary_vowels = {}
    face_grouped = grouped
    if separate_mouth_board:
        primary_vowels, remaining_slots = _extract_primary_vowels(slots)
        if primary_vowels:
            face_grouped = semantic_mapper.group_control_slots(
                remaining_slots, include_emotes=include_emotes, include_unmapped=include_unmapped
            )

    build_options = {
        "follow_head_bone": bool(follow_head_bone),
        "follow_head_rotation": _clamp_influence(follow_head_rotation),
        "include_emotes": bool(include_emotes),
        "include_unmapped": bool(include_unmapped),
        "board_scale": scale,
        "track_height": height_val,
        "separate_mouth_board": bool(separate_mouth_board),
        "board_mode": str(board_mode or "MODE_1"),
    }

    mmr_info = mmr_bridge.detect_mmr_rig_info(target_mesh)
    embed_arm = None
    if (
        merge_into_mmr_rig
        and mmr_info.is_mmr_rig
        and mmr_bridge.is_final_mmr_controller_rig(mmr_info.armature)
    ):
        candidate = mmr_info.armature
        bound_mesh = candidate.get("morphrig_target_mesh")
        if bound_mesh is None or bound_mesh == target_mesh.name:
            embed_arm = candidate

    if str(board_mode or "MODE_1") == "MODE_2":
        cheek_slots = _m2_detect_cheek_slots(target_mesh, slots)
        if embed_arm is not None:
            result = _build_mode2_embedded(
                context,
                target_mesh,
                embed_arm,
                mmr_info.head_bone_name,
                slots,
                cheek_slots,
                char_name,
                widget_coll,
                scale,
                follow_head_bone,
                bounds_min,
                bounds_max,
                mid_y,
                build_options,
                follow_head_rotation=follow_head_rotation,
            )
            if prev_active is embed_arm and prev_mode == "POSE":
                _select_board_only(context, embed_arm)
                _set_object_mode(context, embed_arm, "POSE")
            context.view_layer.update()
            return result
        result = _build_mode2_standalone(
            context,
            target_mesh,
            mmr_info,
            slots,
            cheek_slots,
            char_name,
            widget_coll,
            scale,
            follow_head_bone,
            bounds_min,
            bounds_max,
            mid_y,
            build_options,
            follow_head_rotation=follow_head_rotation,
        )
        context.view_layer.update()
        return result

    if embed_arm is not None:
        result = _build_embedded_mmr_rig(
            context,
            target_mesh,
            embed_arm,
            mmr_info.head_bone_name,
            grouped,
            face_grouped,
            primary_vowels,
            char_name,
            widget_coll,
            face_scale,
            mouth_scale,
            height_val,
            follow_head_bone,
            separate_mouth_board,
            bounds_min,
            bounds_max,
            mid_y,
            build_options,
            follow_head_rotation=follow_head_rotation,
        )
        if prev_active is embed_arm and prev_mode == "POSE":
            _select_board_only(context, embed_arm)
            _set_object_mode(context, embed_arm, "POSE")
        context.view_layer.update()
        return result

    created_boards = []
    if separate_mouth_board and primary_vowels:
        if face_grouped:
            face_layout = calculate_board_layout(face_grouped, scale=face_scale, track_height=height_val)
            face_location = Vector((bounds_min.x - 0.10 - face_layout.width, mid_y, bounds_max.z - face_layout.height))
            face_board = _create_single_board(
                context,
                target_mesh,
                face_layout,
                char_name,
                char_name,
                "face",
                face_location,
                face_scale,
                widget_coll,
                build_options=build_options,
            )
            try:
                mouth_board = _create_mouth_joystick_board(
                    context,
                    target_mesh,
                    primary_vowels,
                    char_name,
                    bounds_max,
                    mid_y,
                    mouth_scale,
                    widget_coll,
                    build_options=build_options,
                )
            except Exception:
                remove_facial_board(context, face_board)
                raise
            face_board["morphrig_companion_board"] = mouth_board.name
            mouth_board["morphrig_companion_board"] = face_board.name
            created_boards = [face_board, mouth_board]
        else:
            mouth_board = _create_mouth_joystick_board(
                context,
                target_mesh,
                primary_vowels,
                char_name,
                bounds_max,
                mid_y,
                mouth_scale,
                widget_coll,
                build_options=build_options,
            )
            created_boards = [mouth_board]
    else:
        layout = calculate_board_layout(grouped, scale=face_scale, track_height=height_val)
        has_face = any(row not in MOUTH_ROWS and groups for row, groups in grouped.items())
        has_mouth = any(row in MOUTH_ROWS and groups for row, groups in grouped.items())
        role = "combined" if (has_face and has_mouth) else ("face" if has_face else "mouth")
        board_location = Vector((bounds_max.x + 0.10, mid_y, bounds_max.z - layout.height))
        board = _create_single_board(
            context,
            target_mesh,
            layout,
            char_name,
            char_name,
            role,
            board_location,
            face_scale,
            widget_coll,
            build_options=build_options,
        )
        created_boards = [board]

    if follow_head_bone:
        mmr_arm = mmr_info.armature
        head_bone_name = mmr_info.head_bone_name
        if mmr_arm is not None and head_bone_name and mmr_arm.pose.bones.get(head_bone_name) is not None:
            for board in created_boards:
                if mmr_arm is not board:
                    _parent_to_bone_keep_world(
                        context,
                        board,
                        mmr_arm,
                        head_bone_name,
                        follow_head_rotation=follow_head_rotation,
                    )

    context.view_layer.update()
    return created_boards[0]


def merge_standalone_boards_into_mmr(context, target_mesh=None) -> list:
    """Embed existing standalone facial boards into their detected final MMR rigs."""
    standalone = [
        board
        for board in find_all_boards()
        if not bool(board.get("morphrig_embedded", False))
        and (target_mesh is None or board.get("morphrig_target_mesh") == target_mesh.name)
    ]
    if not standalone:
        return []

    grouped_by_mesh = {}
    for board in sorted(standalone, key=_board_sort_key):
        mesh_name = board.get("morphrig_target_mesh", "")
        if mesh_name:
            grouped_by_mesh.setdefault(mesh_name, []).append(board)

    merged = []
    for mesh_name, boards in grouped_by_mesh.items():
        mesh = bpy.data.objects.get(mesh_name)
        if mesh is None or mesh.type != "MESH" or mesh.data is None or mesh.data.shape_keys is None:
            continue
        mmr_info = mmr_bridge.detect_mmr_rig_info(mesh)
        if not (mmr_info.is_mmr_rig and mmr_bridge.is_final_mmr_controller_rig(mmr_info.armature)):
            continue
        primary = boards[0]
        build_opts = _load_json(primary, "morphrig_build_options", {})
        was_passthrough = any(bool(b.get("morphrig_kuchisync_passthrough", False)) for b in boards)
        embedded_arm = build_facial_board(
            context,
            mesh,
            follow_head_bone=bool(build_opts.get("follow_head_bone", True)),
            follow_head_rotation=float(build_opts.get("follow_head_rotation", 1.0)),
            include_emotes=bool(build_opts.get("include_emotes", True)),
            include_unmapped=bool(build_opts.get("include_unmapped", False)),
            board_scale=float(build_opts.get("board_scale", 1.0)),
            track_height=float(build_opts.get("track_height", 0.12)),
            separate_mouth_board=bool(build_opts.get("separate_mouth_board", True)),
            merge_into_mmr_rig=True,
            board_mode=str(build_opts.get("board_mode", "MODE_1")),
        )
        if was_passthrough:
            set_kuchisync_passthrough(embedded_arm, mesh, enabled=True)
        if embedded_arm not in merged:
            merged.append(embedded_arm)
    return merged


def set_follow_head_rotation(board, influence: float) -> int:
    """Update live head-rotation follow influence on an embedded or standalone board."""
    if not _is_alive(board):
        return 0
    if bool(board.get("morphrig_is_onface_rig", False)):
        return 0
    val = _clamp_influence(influence)
    board["morphrig_follow_head_rotation"] = val

    build_opts = _load_json(board, "morphrig_build_options", {})
    if isinstance(build_opts, dict):
        build_opts["follow_head_rotation"] = val
        board["morphrig_build_options"] = json.dumps(build_opts, ensure_ascii=False)

    updated = 0
    if bool(board.get("morphrig_embedded", False)):
        root_bones = _load_json(board, "morphrig_root_bones", [])
        pose_bones = getattr(getattr(board, "pose", None), "bones", None)
        if pose_bones is not None:
            for bone_name in root_bones:
                pb = pose_bones.get(bone_name)
                if pb is None:
                    continue
                con = pb.constraints.get(FOLLOW_HEAD_ROT_CONSTRAINT_NAME)
                if con is not None:
                    con.influence = val
                    updated += 1
    else:
        constraints = getattr(board, "constraints", None)
        if constraints is not None:
            con = constraints.get(FOLLOW_HEAD_ROT_CONSTRAINT_NAME)
            if con is not None:
                # Standalone board uses LIMIT_ROTATION with inverted influence.
                con.influence = 1.0 - val if con.type == "LIMIT_ROTATION" else val
                updated += 1
    return updated


def _iter_passthrough_bindings(board, vowel_keys: set, fader_map: dict, driver_bindings: list) -> list:
    if driver_bindings:
        return [
            entry
            for entry in driver_bindings
            if entry.get("row") == "Vowels" or entry.get("shape_key") in vowel_keys
        ]
    default_travel = float(board.get("morphrig_track_height", 0.12))
    return [
        {
            "bone": fader_name,
            "shape_key": info.get("shape_key", ""),
            "row": info.get("row", "Vowels"),
            "side": info.get("side", ""),
            "axis": "LOC_Y",
            "travel": default_travel,
            "direction": 1.0,
        }
        for fader_name, info in fader_map.items()
        if info.get("row") == "Vowels" or info.get("shape_key") in vowel_keys
    ]


def _release_board_vowel_drivers(
    board,
    target_mesh,
    vowel_keys: set,
    fader_map: dict,
    driver_bindings: list,
) -> int:
    shape_keys = getattr(getattr(target_mesh, "data", None), "shape_keys", None)
    key_blocks = shape_keys.key_blocks if shape_keys is not None else None
    release_keys = set(vowel_keys)
    updated = 0

    for entry in _iter_passthrough_bindings(board, vowel_keys, fader_map, driver_bindings):
        sk_name = entry.get("shape_key", "")
        bone_name = entry.get("bone", "")
        removed = False
        if sk_name:
            release_keys.add(sk_name)
            removed = compat.remove_shape_key_driver(target_mesh, sk_name)
        pose_bone = board.pose.bones.get(bone_name)
        if pose_bone is not None:
            compat.set_pose_bone_color(pose_bone, compat.ROW_COLOR_PALETTES["MUTED"])
        if pose_bone is not None or removed:
            updated += 1

    for sk_name in release_keys:
        if sk_name:
            compat.remove_shape_key_driver(target_mesh, sk_name)

    if shape_keys is not None and shape_keys.animation_data is not None and release_keys:
        anim = shape_keys.animation_data
        paths = set()
        for sk_name in release_keys:
            if not sk_name:
                continue
            if key_blocks is not None and key_blocks.get(sk_name) is not None:
                paths.add(key_blocks[sk_name].path_from_id("value"))
            paths.add(f'key_blocks["{sk_name}"].value')
            paths.add(f"key_blocks['{sk_name}'].value")
        residual = [fc for fc in anim.drivers if fc.data_path in paths]
        for fcurve in residual:
            anim.drivers.remove(fcurve)
        if not anim.drivers and anim.action is None and not anim.nla_tracks:
            shape_keys.animation_data_clear()

    return updated


def _rebind_board_vowel_drivers(
    board,
    target_mesh,
    vowel_keys: set,
    fader_map: dict,
    driver_bindings: list,
) -> int:
    shape_keys = getattr(getattr(target_mesh, "data", None), "shape_keys", None)
    key_blocks = shape_keys.key_blocks if shape_keys is not None else None
    default_travel = float(board.get("morphrig_track_height", 0.12))
    is_mouth_role = board.get("morphrig_board_role") == "mouth"
    updated = 0

    for entry in _iter_passthrough_bindings(board, vowel_keys, fader_map, driver_bindings):
        bone_name = entry.get("bone", "")
        sk_name = entry.get("shape_key", "")
        axis = entry.get("axis", "LOC_Y")
        travel = float(entry.get("travel", default_travel))
        direction = float(entry.get("direction", 1.0))
        pose_bone = board.pose.bones.get(bone_name)
        if pose_bone is None:
            continue
        if sk_name and key_blocks is not None and key_blocks.get(sk_name) is not None:
            compat.bind_fader_driver(
                target_mesh,
                sk_name,
                board,
                bone_name,
                travel,
                transform_type=axis,
                direction=direction,
            )
        palette = fader_map.get(bone_name, {}).get("palette")
        if not palette:
            is_mouth_bone = is_mouth_role or bone_name in ("Fader_Vowel_A", "Fader_Vowel_UIEO")
            palette = "THEME03" if is_mouth_bone else _palette_for(entry.get("row", "Vowels"), entry.get("side", ""))
        compat.set_pose_bone_color(pose_bone, palette)
        updated += 1

    return updated


def set_kuchisync_passthrough(board_armature, target_mesh=None, enabled: bool = True) -> int:
    """Detach or re-bind vowel shape key drivers across companion boards."""
    boards = _companion_boards(board_armature)
    if not boards:
        return 0

    release = bool(enabled)
    updated = 0
    for board in boards:
        board_mesh = _resolve_target_mesh(board, target_mesh)
        vowel_keys = set(_load_json(board, "morphrig_vowel_keys", []))
        fader_map = _load_json(board, "morphrig_fader_map", {})
        driver_bindings = _load_json(board, "morphrig_driver_bindings", [])
        if release:
            updated += _release_board_vowel_drivers(
                board, board_mesh, vowel_keys, fader_map, driver_bindings
            )
        else:
            updated += _rebind_board_vowel_drivers(
                board, board_mesh, vowel_keys, fader_map, driver_bindings
            )
        board["morphrig_kuchisync_passthrough"] = release

    ctx = getattr(bpy, "context", None)
    view_layer = getattr(ctx, "view_layer", None) if ctx is not None else None
    if view_layer is not None:
        view_layer.update()
    return updated


def reset_all_sliders(board_armature) -> int:
    boards = _companion_boards(board_armature)
    if not boards:
        return 0
    count = 0
    for board in boards:
        for name in _fader_names(board):
            board.pose.bones[name].location = (0.0, 0.0, 0.0)
            count += 1
    return count


def key_all_sliders(context, board_armature, frame=None) -> int:
    boards = _companion_boards(board_armature)
    if not boards:
        return 0
    if frame is None:
        frame = context.scene.frame_current
    count = 0
    for board in boards:
        for name in _fader_names(board):
            pose_bone = board.pose.bones[name]
            keyed = False
            for axis_idx in (0, 1):
                if not pose_bone.lock_location[axis_idx]:
                    if pose_bone.keyframe_insert(
                        data_path="location", index=axis_idx, frame=float(frame), group=name
                    ):
                        keyed = True
            if keyed:
                count += 1
    return count


def clear_board_keyframes(board_armature) -> int:
    boards = _companion_boards(board_armature)
    if not boards:
        return 0
    removed = 0
    for board in boards:
        removed += compat.clear_fader_keyframes(board, _fader_names(board))
    return removed


def _driver_targets_board(fcurve, board_armature, owned_bones=None) -> bool:
    for variable in fcurve.driver.variables:
        for target in variable.targets:
            if target.id == board_armature:
                if owned_bones is None or target.bone_target in owned_bones:
                    return True
    return False


def _remove_board_drivers(board_armature, owned_bones=None) -> int:
    removed = 0
    for key in bpy.data.shape_keys:
        anim = key.animation_data
        if anim is None:
            continue
        stale = [
            fc for fc in anim.drivers if _driver_targets_board(fc, board_armature, owned_bones=owned_bones)
        ]
        for fcurve in stale:
            anim.drivers.remove(fcurve)
            removed += 1
        if stale and not anim.drivers and anim.action is None and not anim.nla_tracks:
            key.animation_data_clear()
    return removed


def _remove_object_with_mesh(obj) -> None:
    data = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if isinstance(data, bpy.types.Mesh) and data.users == 0:
        bpy.data.meshes.remove(data)


def remove_facial_board(context, board_armature) -> bool:
    """Delete standalone board or strip embedded MorphRig controls without touching host rig data."""
    if not _is_alive(board_armature) or board_armature.type != "ARMATURE":
        return False
    _ensure_object_mode(context)

    board_name = board_armature.name
    is_embedded = bool(board_armature.get("morphrig_embedded", False))
    target_mesh = _resolve_target_mesh(board_armature)

    owned_bones = set(_load_json(board_armature, "morphrig_owned_bones", []))
    root_bones = set(_load_json(board_armature, "morphrig_root_bones", []))
    fader_map = _load_json(board_armature, "morphrig_fader_map", {})
    driver_bindings = _load_json(board_armature, "morphrig_driver_bindings", [])
    owned_bones.update(root_bones)
    owned_bones.update(fader_map.keys())
    owned_bones.update(entry.get("bone", "") for entry in driver_bindings)
    owned_bones.discard("")

    removed_any = False
    if target_mesh is not None and getattr(target_mesh.data, "shape_keys", None) is not None:
        sk_names = {info.get("shape_key", "") for info in fader_map.values()}
        sk_names.update(entry.get("shape_key", "") for entry in driver_bindings)
        for sk_name in sk_names:
            if sk_name and compat.remove_shape_key_driver(target_mesh, sk_name):
                removed_any = True
    driver_bone_filter = owned_bones if is_embedded else None
    if _remove_board_drivers(board_armature, owned_bones=driver_bone_filter) > 0:
        removed_any = True
    if removed_any and target_mesh is not None and getattr(target_mesh.data, "shape_keys", None) is not None:
        anim = target_mesh.data.shape_keys.animation_data
        if anim is not None and not anim.drivers and anim.action is None and not anim.nla_tracks:
            target_mesh.data.shape_keys.animation_data_clear()

    label_names = set(_load_json(board_armature, "morphrig_labels_objects", []))
    labels_name = board_armature.get("morphrig_labels_object", "")
    if labels_name:
        label_names.add(labels_name)

    widget_coll = bpy.data.collections.get(board_armature.get("morphrig_widget_collection", ""))

    if is_embedded:
        compat.clear_fader_keyframes(board_armature, list(owned_bones))
        labels = [
            obj
            for obj in bpy.data.objects
            if obj.parent == board_armature
            and (
                obj.name in label_names
                or (
                    obj.name.startswith(widget_factory.LABELS_OBJECT_PREFIX)
                    and obj.parent_bone in root_bones
                )
            )
        ]
        for obj in labels:
            _remove_object_with_mesh(obj)

        widgets = {
            board_armature.pose.bones[name].custom_shape
            for name in owned_bones
            if name in board_armature.pose.bones and board_armature.pose.bones[name].custom_shape is not None
        }
        if owned_bones:
            with _edit_armature_context(context, board_armature) as edit_bones:
                for bone_name in owned_bones:
                    eb = edit_bones.get(bone_name)
                    if eb is not None:
                        edit_bones.remove(eb)

        owned_collections = _load_json(board_armature, "morphrig_owned_collections", [])
        bone_colls = getattr(board_armature.data, "collections", None)
        if bone_colls is not None:
            for coll_name in owned_collections:
                coll = bone_colls.get(coll_name)
                if coll is not None:
                    bone_colls.remove(coll)

        for key in [k for k in list(board_armature.keys()) if k.startswith("morphrig_")]:
            del board_armature[key]
    else:
        labels = [
            obj
            for obj in bpy.data.objects
            if obj.parent == board_armature
            and (obj.name in label_names or obj.name.startswith(widget_factory.LABELS_OBJECT_PREFIX))
        ]
        for obj in labels:
            _remove_object_with_mesh(obj)

        widgets = {pb.custom_shape for pb in board_armature.pose.bones if pb.custom_shape is not None}
        action = board_armature.animation_data.action if board_armature.animation_data else None
        arm_data = board_armature.data
        bpy.data.objects.remove(board_armature, do_unlink=True)
        if arm_data is not None and arm_data.users == 0:
            bpy.data.armatures.remove(arm_data)
        if action is not None and action.users == 0:
            bpy.data.actions.remove(action)

    remaining_boards = find_all_boards()
    for other in remaining_boards:
        if other.get("morphrig_companion_board") == board_name:
            del other["morphrig_companion_board"]

    other_widgets = {
        pb.custom_shape
        for other in remaining_boards
        for pb in other.pose.bones
        if pb.custom_shape is not None
    }
    for obj in widgets:
        if _is_alive(obj) and obj not in other_widgets:
            _remove_object_with_mesh(obj)

    if widget_coll is not None:
        shared = any(
            board.get("morphrig_widget_collection") == widget_coll.name for board in remaining_boards
        )
        if not shared:
            for obj in list(widget_coll.objects):
                _remove_object_with_mesh(obj)
        if not widget_coll.objects and not widget_coll.children:
            bpy.data.collections.remove(widget_coll)

    widget_factory.cleanup_unused_label_materials()
    return True
