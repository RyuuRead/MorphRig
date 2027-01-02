# SPDX-License-Identifier: GPL-3.0-or-later
"""Facial board layout, armature construction, drivers and board maintenance."""
# More AI used on mode 2. Skip it if you dont wanna use it. Report bug? go open PR on the repo.

from contextlib import contextmanager
import json
from dataclasses import dataclass, field
from typing import Mapping, Optional, Sequence

import bpy
from mathutils import Matrix, Vector

from . import compat, mmr_bridge, semantic_mapper, widget_factory
from .semantic_mapper import ROW_ORDER, ControlSlot, PairedControlGroup
from .widget_factory import TextLabelSpec

# Started pack lol.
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
M2_OF_BROWS_COLLECTION = "MorphRig: OnFace Brows"
M2_OF_EYES_COLLECTION = "MorphRig: OnFace Eyes"
M2_OF_BROW_L_COLLECTION = "MorphRig: OnFace Brow.L"
M2_OF_BROW_R_COLLECTION = "MorphRig: OnFace Brow.R"
M2_OF_EYE_L_COLLECTION = "MorphRig: OnFace Eye.L"
M2_OF_EYE_R_COLLECTION = "MorphRig: OnFace Eye.R"
M2_OF_MOUTH_COLLECTION = "MorphRig: OnFace Mouth"
M2_OF_EXTRAS_COLLECTION = "MorphRig: OnFace Extras"
MODE2_LAYER_GROUPS: dict[str, tuple[str, ...]] = {
    "BOARD": (M2_BOARD_COLLECTION, M2_CONTROLS_COLLECTION),
    "ONFACE": (
        M2_OF_BROW_L_COLLECTION,
        M2_OF_BROW_R_COLLECTION,
        M2_OF_EYE_L_COLLECTION,
        M2_OF_EYE_R_COLLECTION,
        M2_OF_MOUTH_COLLECTION,
        M2_OF_EXTRAS_COLLECTION,
    ),
    "BROW_L": (M2_OF_BROW_L_COLLECTION,),
    "BROW_R": (M2_OF_BROW_R_COLLECTION,),
    "EYE_L": (M2_OF_EYE_L_COLLECTION,),
    "EYE_R": (M2_OF_EYE_R_COLLECTION,),
    "MOUTH": (M2_OF_MOUTH_COLLECTION,),
    "EXTRAS": (M2_OF_EXTRAS_COLLECTION,),
}
_MODE2_LEAF_LAYERS = ("BOARD", "BROW_L", "BROW_R", "EYE_L", "EYE_R", "MOUTH", "EXTRAS")
_MODE2_LEGACY_FALLBACKS = {
    M2_OF_BROW_L_COLLECTION: M2_OF_BROWS_COLLECTION,
    M2_OF_BROW_R_COLLECTION: M2_OF_BROWS_COLLECTION,
    M2_OF_EYE_L_COLLECTION: M2_OF_EYES_COLLECTION,
    M2_OF_EYE_R_COLLECTION: M2_OF_EYES_COLLECTION,
}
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

#   Alright, dataclasses. Maybe I'll need it later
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

#   LLM said this format would work better
#   So I tried to replicate it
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

#   Struggling a bit here
def calculate_board_layout(
    grouped: Mapping[str, Sequence[PairedControlGroup]],
    scale: float = 1.0,
    track_height: float = 0.12,
    base_font: Optional[float] = None,
) -> BoardLayout:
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

#   Started getting used to it. It actually good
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

#   Never tried this. Maybe I'll ask AI to fix it later if something went wrong (AI count on this block: 0)
@contextmanager
def _edit_armature_context(context, board):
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

    # CHILD_OF rotation-only MUST precede COPY_LOCATION so the pivot location
    # stays pinned exactly to the head origin even on non-1.0 scaled armatures.
    rot_con = constraints.new("CHILD_OF")
    rot_con.name = FOLLOW_HEAD_ROT_CONSTRAINT_NAME
    rot_con.target = target_arm
    rot_con.subtarget = head_bone_name
    rot_con.use_location_x = False
    rot_con.use_location_y = False
    rot_con.use_location_z = False
    rot_con.use_rotation_x = True
    rot_con.use_rotation_y = True
    rot_con.use_rotation_z = True
    rot_con.use_scale_x = True
    rot_con.use_scale_y = True
    rot_con.use_scale_z = True
    owner_arm = pose_bone.id_data
    head_bone_data = target_arm.data.bones.get(head_bone_name)
    if owner_arm is not None and head_bone_data is not None:
        target_in_owner = (
            owner_arm.matrix_world.inverted_safe()
            @ target_arm.matrix_world
            @ head_bone_data.matrix_local
        )
        rot_con.inverse_matrix = target_in_owner.inverted_safe()
    rot_con.influence = _clamp_influence(rotation_influence)

    # COPY_LOCATION at head_tail=0.0 snaps the pivot bone to the head origin in WORLD space so it wont go away like my online friend
    loc_con = constraints.new("COPY_LOCATION")
    loc_con.name = FOLLOW_HEAD_LOC_CONSTRAINT_NAME
    loc_con.target = target_arm
    loc_con.subtarget = head_bone_name
    loc_con.head_tail = 0.0
    loc_con.use_offset = False
    loc_con.target_space = "WORLD"
    loc_con.owner_space = "WORLD"
    loc_con.influence = 1.0


def _parent_to_bone_keep_world(
    context,
    child,
    parent_arm,
    bone_name: str,
    follow_head_rotation: float = 1.0,
) -> None:
    # Bone parenting attaches at the bone tail, so the inverse includes the length offset (i think)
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
    compat.set_custom_shape_wire_width(pose_bone, 2.0)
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

#   This one? i'll leave it to AI Agent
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
    compat.set_custom_shape_wire_width(root_pb, 2.0)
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
    compat.set_custom_shape_wire_width(root_pb, 2.0)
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

    board_pivot_name = ""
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
                board_pivot_eb = None
                if head_eb is not None and (has_face or has_mouth):
                    board_pivot_name = _unique_name("MorphRig_Board_Pivot", used_names)
                    board_pivot_eb = edit_bones.new(board_pivot_name)
                    board_pivot_eb.head = head_eb.head.copy()
                    board_pivot_eb.tail = head_eb.head.copy() + (0.04 * local_face_scale) * axis_z
                    board_pivot_eb.align_roll(axis_front)
                    board_pivot_eb.parent = None
                    board_pivot_eb.use_connect = False
                    board_pivot_eb.use_deform = False
                    board_pivot_eb.use_inherit_rotation = False
                    root_bones.append(board_pivot_name)
                    owned_bones.append(board_pivot_name)

                if has_face:
                    adj_face_origin = face_origin_local
                    face_root_name = _unique_name(EMBEDDED_FACE_ROOT_NAME, used_names)
                    face_root = edit_bones.new(face_root_name)
                    face_root.head = adj_face_origin
                    face_root.tail = adj_face_origin + (0.05 * local_face_scale) * axis_z
                    face_root.align_roll(axis_front)
                    face_root.use_deform = False
                    if board_pivot_eb is not None:
                        face_root.parent = board_pivot_eb
                        face_root.use_connect = False
                        face_root.use_inherit_rotation = True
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
                    adj_mouth_origin = mouth_origin_local
                    mouth_root_name = _unique_name(EMBEDDED_MOUTH_ROOT_NAME, used_names)
                    mouth_root = edit_bones.new(mouth_root_name)
                    mouth_root.head = adj_mouth_origin
                    mouth_root.tail = adj_mouth_origin + (0.05 * local_mouth_scale) * axis_z
                    mouth_root.align_roll(axis_front)
                    mouth_root.use_deform = False
                    if board_pivot_eb is not None:
                        mouth_root.parent = board_pivot_eb
                        mouth_root.use_connect = False
                        mouth_root.use_inherit_rotation = True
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

        if board_pivot_name and follow_head_bone and head_bone_name and arm_data.bones.get(head_bone_name) is not None:
            board_pivot_pb = embed_arm.pose.bones[board_pivot_name]
            board_pivot_pb.bone.hide_select = True
            board_pivot_pb.bone.hide = True
            _apply_follow_head_rotation_constraint(
                board_pivot_pb,
                embed_arm,
                head_bone_name,
                rotation_influence=follow_head_rotation,
            )
            _assign_visible_collection(
                arm_data,
                board_pivot_pb,
                board_coll_name,
                compat.ROW_COLOR_PALETTES["Board"],
                owned_collections,
            )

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
            compat.set_custom_shape_wire_width(face_root_pb, 2.0)
            face_root_pb.use_custom_shape_bone_size = False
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
            compat.set_custom_shape_wire_width(mouth_root_pb, 2.0)
            mouth_root_pb.use_custom_shape_bone_size = False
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

#   I HAVE TO IMPROVE IT | This is Mapping and Helper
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

#   Hope this format wont give me random crash anymore. Or I have to ASK AI AGAIN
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

#   I can't do anything here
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


def _mode2_label_specs(m: dict, active_joy_keys: Optional[set[str]] = None) -> list:
    sb_top = m["brow_pos"][1] + m["small_h"] + m["label_pad"]
    mb_top = m["mouth_pos"][1] + m["mouth_h"] + m["label_pad"]
    cb_top = m["corner_pos"][1] + m["corner_h"] * 0.5 + m["label_pad"]
    sz = m["label_size"]
    specs: list[TextLabelSpec] = []
    if active_joy_keys is None or "joy_eyebrows" in active_joy_keys:
        specs.append(TextLabelSpec("Eyebrows", m["brow_pos"][0] - m["small_h"], sb_top, sz, align_x="LEFT"))
    if active_joy_keys is None or "joy_eyes" in active_joy_keys:
        specs.append(TextLabelSpec("Eyes", m["eye_pos"][0] - m["small_h"], sb_top, sz, align_x="LEFT"))
    if active_joy_keys is None or "joy_mouth" in active_joy_keys:
        specs.append(TextLabelSpec("Mouth", m["mouth_pos"][0] - m["mouth_h"], mb_top, sz, align_x="LEFT"))
    if active_joy_keys is None or "corner_r" in active_joy_keys or "corner_l" in active_joy_keys:
        specs.append(TextLabelSpec("Mouth Corner", m["corner_pos"][0] - m["corner_w"] * 0.5, cb_top, sz, align_x="LEFT"))
    return specs


def _mode2_create_widgets(
    char_name: str,
    m: dict,
    widget_coll,
    has_cheeks: bool,
    of_scale: Optional[float] = None,
    overflow_travel: Optional[float] = None,
) -> dict:
    s = m["scale"]
    fs = s if of_scale is None else float(of_scale)
    prefix = f"WGT_MorphRig_M2_{char_name}_"
    widgets = {
        "diamond": widget_factory.create_m2_diamond_widget(f"{prefix}Diamond", m["diamond_r"], widget_coll),
        "diamond_ring": widget_factory.create_m2_diamond_ring_widget(f"{prefix}DiamondRing", m["diamond_r"], m["ring_r"], widget_coll),
        "dot": widget_factory.create_m2_dot_widget(f"{prefix}Dot", m["dot_r"], widget_coll),
        "of_brow_frame": widget_factory.create_m2_of_brow_frame_widget(f"{prefix}OFBrowFrame", 0.046 * fs, 0.015 * fs, widget_coll),
        "of_arrow_box": widget_factory.create_m2_of_arrow_box_widget(f"{prefix}OFArrowBox", 0.0095 * fs, widget_coll),
        "of_circle_cross": widget_factory.create_m2_of_circle_cross_widget(f"{prefix}OFCircleCross", 0.0052 * fs, widget_coll),
        "of_lid_upper": widget_factory.create_m2_of_lid_chevron_widget(f"{prefix}OFLidUpper", 0.011 * fs, 0.0065 * fs, True, widget_coll),
        "of_lid_lower": widget_factory.create_m2_of_lid_chevron_widget(f"{prefix}OFLidLower", 0.011 * fs, 0.0065 * fs, False, widget_coll),
        "of_center_furrow": widget_factory.create_m2_of_center_pill_widget(f"{prefix}OFCenterFurrow", 0.024 * fs, 0.0075 * fs, "furrow", widget_coll),
        "of_center_star": widget_factory.create_m2_of_center_pill_widget(f"{prefix}OFCenterStar", 0.024 * fs, 0.0075 * fs, "star", widget_coll),
        "of_center_blush": widget_factory.create_m2_of_center_pill_widget(f"{prefix}OFCenterBlush", 0.024 * fs, 0.0075 * fs, "blush", widget_coll),
        "of_preset_smile": widget_factory.create_m2_preset_icon_pill_widget(f"{prefix}OFPresetSmile", 0.021 * fs, 0.010 * fs, "smile", widget_coll),
        "of_preset_angry": widget_factory.create_m2_preset_icon_pill_widget(f"{prefix}OFPresetAngry", 0.021 * fs, 0.010 * fs, "angry", widget_coll),
        "of_preset_sad": widget_factory.create_m2_preset_icon_pill_widget(f"{prefix}OFPresetSad", 0.021 * fs, 0.010 * fs, "sad", widget_coll),
        "of_preset_surprised": widget_factory.create_m2_preset_icon_pill_widget(f"{prefix}OFPresetSurprised", 0.021 * fs, 0.010 * fs, "surprised", widget_coll),
        "of_preset_wink_cat": widget_factory.create_m2_preset_icon_pill_widget(f"{prefix}OFPresetWinkCat", 0.021 * fs, 0.010 * fs, "wink_cat", widget_coll),
        "of_preset_blush": widget_factory.create_m2_preset_icon_pill_widget(f"{prefix}OFPresetBlush", 0.021 * fs, 0.010 * fs, "blush", widget_coll),
        "of_preset_jito": widget_factory.create_m2_preset_icon_pill_widget(f"{prefix}OFPresetJito", 0.021 * fs, 0.010 * fs, "jito", widget_coll),
        "of_preset_starry": widget_factory.create_m2_preset_icon_pill_widget(f"{prefix}OFPresetStarry", 0.021 * fs, 0.010 * fs, "starry", widget_coll),
        "of_mouth_rect": widget_factory.create_m2_of_mouth_rect_widget(f"{prefix}OFMouthRect", 0.019 * fs, 0.010 * fs, widget_coll),
        "of_jaw_arc": widget_factory.create_m2_of_jaw_arc_widget(f"{prefix}OFJawArc", 0.052 * fs, 0.012 * fs, widget_coll),
    }
    if has_cheeks:
        widgets["of_cheek"] = widget_factory.create_m2_onface_cheek_widget(f"{prefix}OFCheek", 0.011 * fs, 0.010 * fs, widget_coll)
    return widgets


def _detect_mode2_face_landmarks(
    target_mesh,
    slots: Sequence[ControlSlot],
    cheek_slots: Sequence[ControlSlot],
    head_arm,
    head_bone_name: str,
    bounds_min: Vector,
    bounds_max: Vector,
    board_scale: float,
) -> dict:
    """Compute tight on-face controller positions from shape-key vertex deltas.

    Uses semantic_mapper slots (no loose substring matching), splits L/R around
    face center X, places each controller slightly in front of its own frontmost
    face surface (-Y), and scales widgets from inter-eye distance rather than
    full-body bounding box height. Falls back cleanly to head bone local space
    when a mesh has zero/tiny deltas (e.g., synthetic test cubes).
    """
    import numpy as np

    mesh_data = getattr(target_mesh, "data", None)
    shape_keys = getattr(mesh_data, "shape_keys", None) if mesh_data is not None else None
    key_blocks = getattr(shape_keys, "key_blocks", None) if shape_keys is not None else None
    n_verts = len(mesh_data.vertices) if mesh_data is not None else 0

    head_world = None
    if head_arm is not None and head_bone_name and getattr(head_arm, "pose", None) is not None:
        head_pb = head_arm.pose.bones.get(head_bone_name)
        if head_pb is not None:
            head_world = head_arm.matrix_world @ head_pb.head

    fallback_cx = float(head_world.x) if head_world is not None else float((bounds_min.x + bounds_max.x) * 0.5)
    fallback_y = float(head_world.y - 0.08) if head_world is not None else float(bounds_min.y)
    fallback_z = float(head_world.z + 0.08) if head_world is not None else float(bounds_max.z - 0.12)

    basis_local = None
    kb_buf = None
    diff_buf = None
    mw = np.array(target_mesh.matrix_world, dtype=np.float32)
    rot_m = mw[:3, :3]
    trans_v = mw[:3, 3]
    scale_est = max(float(np.linalg.norm(rot_m, axis=0).mean()), 1e-6)
    if key_blocks and len(key_blocks) > 0 and n_verts > 0:
        basis_flat = np.empty(n_verts * 3, dtype=np.float32)
        key_blocks[0].data.foreach_get("co", basis_flat)
        basis_local = basis_flat.reshape(n_verts, 3)
        kb_buf = np.empty(n_verts * 3, dtype=np.float32)
        diff_buf = np.empty((n_verts, 3), dtype=np.float32)

    def _active_pts(slot_list: Sequence[ControlSlot], thresh: float = 1e-4):
        if basis_local is None or kb_buf is None or diff_buf is None or not key_blocks or not slot_list:
            return None
        local_thresh = thresh / scale_est
        mask = np.zeros(n_verts, dtype=bool)
        for slot in slot_list:
            kb = key_blocks.get(slot.shape_key_name)
            if kb is None or kb == key_blocks[0]:
                continue
            kb.data.foreach_get("co", kb_buf)
            np.subtract(kb_buf.reshape(n_verts, 3), basis_local, out=diff_buf)
            np.abs(diff_buf, out=diff_buf)
            mask |= (diff_buf > local_thresh).any(axis=1)
        active_local = basis_local[mask]
        if len(active_local) < 2:
            return None
        return active_local @ rot_m.T + trans_v

    def _pick_landmark_slots(row: str, preferred_labels: Sequence[str], fallback_any: bool = True) -> list:
        for lbl in preferred_labels:
            found = [s for s in slots if s.row == row and s.display_label == lbl]
            if found:
                return found
        if fallback_any:
            return [s for s in slots if s.row == row]
        return []

    eye_slots = _pick_landmark_slots("Eyes", ("Blink", "Wink", "Smile"))
    brow_slots = _pick_landmark_slots("Eyebrows", ("Happy", "Angry", "Sad", "Up", "Down"))
    mouth_slots = _pick_landmark_slots("Vowels", ("A", "I", "O", "E", "U"), fallback_any=False)
    if not mouth_slots:
        mouth_slots = _pick_landmark_slots("Lips", ("Smile", "Wide", "Frown"))

    eye_pts = _active_pts(eye_slots)
    brow_pts = _active_pts(brow_slots)
    mouth_pts = _active_pts(mouth_slots)
    cheek_pts = _active_pts(cheek_slots) if cheek_slots else None

    # Determine face center X (prefer head bone world X when available)
    if head_world is not None:
        face_cx = float(head_world.x)
    elif eye_pts is not None:
        face_cx = float(eye_pts[:, 0].mean())
    elif mouth_pts is not None:
        face_cx = float(mouth_pts[:, 0].mean())
    else:
        face_cx = fallback_cx

    def _split_lr(pts, min_sep: float = 0.005):
        if pts is None or len(pts) < 2:
            return None, None
        left_mask = pts[:, 0] > (face_cx + min_sep * 0.25)
        right_mask = pts[:, 0] < (face_cx - min_sep * 0.25)
        l_pts = pts[left_mask] if left_mask.any() else None
        r_pts = pts[right_mask] if right_mask.any() else None
        return r_pts, l_pts

    def _center_front(pts):
        return Vector((float(pts[:, 0].mean()), float(pts[:, 1].min()), float(pts[:, 2].mean())))

    # Eyes
    eye_r_pts, eye_l_pts = _split_lr(eye_pts)
    if eye_r_pts is not None and eye_l_pts is not None:
        eye_r_w = _center_front(eye_r_pts)
        eye_l_w = _center_front(eye_l_pts)
        raw_d = abs(eye_l_w.x - eye_r_w.x)
        if raw_d < 0.025 or raw_d > 0.35:
            eye_r_w = None
            eye_l_w = None
    else:
        eye_r_w = None
        eye_l_w = None

    if eye_r_w is None or eye_l_w is None:
        base_eye_z = float(eye_pts[:, 2].mean()) if eye_pts is not None else fallback_z
        base_eye_y = float(eye_pts[:, 1].min()) if eye_pts is not None else fallback_y
        inter_eye_dist = 0.085
        eye_r_w = Vector((face_cx - inter_eye_dist * 0.5, base_eye_y, base_eye_z))
        eye_l_w = Vector((face_cx + inter_eye_dist * 0.5, base_eye_y, base_eye_z))
    else:
        inter_eye_dist = abs(eye_l_w.x - eye_r_w.x)

    eye_mid_z = 0.5 * (eye_r_w.z + eye_l_w.z)
    skin_offset = max(0.006, inter_eye_dist * 0.12)
    face_scale = max(0.25, min(3.0, inter_eye_dist / 0.085)) * float(board_scale)

    # Eyebrows
    brow_r_pts, brow_l_pts = _split_lr(brow_pts)
    if brow_r_pts is not None and brow_l_pts is not None:
        brow_r_w = _center_front(brow_r_pts)
        brow_l_w = _center_front(brow_l_pts)
        if abs(brow_l_w.x - brow_r_w.x) > inter_eye_dist * 2.5:
            brow_r_w = Vector((eye_r_w.x, eye_r_w.y, eye_r_w.z + inter_eye_dist * 0.38))
            brow_l_w = Vector((eye_l_w.x, eye_l_w.y, eye_l_w.z + inter_eye_dist * 0.38))
    else:
        brow_r_w = Vector((eye_r_w.x, eye_r_w.y, eye_r_w.z + inter_eye_dist * 0.38))
        brow_l_w = Vector((eye_l_w.x, eye_l_w.y, eye_l_w.z + inter_eye_dist * 0.38))

    # Mouth
    if mouth_pts is not None:
        mouth_w = _center_front(mouth_pts)
        if abs(mouth_w.z - eye_mid_z) > inter_eye_dist * 2.2 or abs(mouth_w.x - face_cx) > inter_eye_dist:
            mouth_w = Vector((face_cx, eye_r_w.y, eye_mid_z - inter_eye_dist * 0.68))
    else:
        mouth_w = Vector((face_cx, eye_r_w.y, eye_mid_z - inter_eye_dist * 0.68))

    # Cheeks (only used when cheek_slots non-empty)
    cheek_r_pts, cheek_l_pts = _split_lr(cheek_pts)
    cheek_default_z = mouth_w.z + (eye_mid_z - mouth_w.z) * 0.38
    if cheek_r_pts is not None and cheek_l_pts is not None:
        cr = _center_front(cheek_r_pts)
        cl = _center_front(cheek_l_pts)
        if abs(cl.x - cr.x) <= inter_eye_dist * 2.4 and abs(cr.z - cheek_default_z) <= inter_eye_dist:
            cheek_r_w, cheek_l_w = cr, cl
        else:
            cheek_r_w = Vector((face_cx - inter_eye_dist * 0.62, mouth_w.y, cheek_default_z))
            cheek_l_w = Vector((face_cx + inter_eye_dist * 0.62, mouth_w.y, cheek_default_z))
    else:
        cheek_r_w = Vector((face_cx - inter_eye_dist * 0.62, mouth_w.y, cheek_default_z))
        cheek_l_w = Vector((face_cx + inter_eye_dist * 0.62, mouth_w.y, cheek_default_z))

    # Brow tips (red circles slightly outward & below brows)
    brow_tip_r_w = Vector((brow_r_w.x - inter_eye_dist * 0.18, brow_r_w.y, brow_r_w.z - inter_eye_dist * 0.14))
    brow_tip_l_w = Vector((brow_l_w.x + inter_eye_dist * 0.18, brow_l_w.y, brow_l_w.z - inter_eye_dist * 0.14))

    # Nose
    nose_z = mouth_w.z + (eye_mid_z - mouth_w.z) * 0.42
    nose_w = Vector((face_cx, min(eye_r_w.y, eye_l_w.y, mouth_w.y), nose_z))

    # Nose bridge 3 stacked red pills between brows & nose
    brow_mid_z = 0.5 * (brow_r_w.z + brow_l_w.z)
    center_y = min(eye_r_w.y, eye_l_w.y, brow_r_w.y, brow_l_w.y)
    center_1_w = Vector((face_cx, center_y, brow_mid_z - inter_eye_dist * 0.06))
    center_2_w = Vector((face_cx, center_y, 0.5 * (brow_mid_z + eye_mid_z) - inter_eye_dist * 0.02))
    center_3_w = Vector((face_cx, center_y, nose_z))

    # Brow sub-controls (relative to Brow Master on each side)
    brow_span = inter_eye_dist * 0.21
    brow_in_r_w = Vector((brow_r_w.x + brow_span, brow_r_w.y, brow_r_w.z))
    brow_mid_r_w = brow_r_w.copy()
    brow_out_r_w = Vector((brow_r_w.x - brow_span, brow_r_w.y, brow_r_w.z))
    brow_in_l_w = Vector((brow_l_w.x - brow_span, brow_l_w.y, brow_l_w.z))
    brow_mid_l_w = brow_l_w.copy()
    brow_out_l_w = Vector((brow_l_w.x + brow_span, brow_l_w.y, brow_l_w.z))

    # Eyelid upper/lower chevrons (NO eye goggle/rings — MMR handles eye look-at)
    # Push slightly further forward in -Y so red lid arcs stay crisp over lashes.
    lid_off_z = inter_eye_dist * 0.19
    lid_front_pad = max(0.012, inter_eye_dist * 0.16)
    lid_upper_r_w = Vector((eye_r_w.x, eye_r_w.y - lid_front_pad, eye_r_w.z + lid_off_z))
    lid_lower_r_w = Vector((eye_r_w.x, eye_r_w.y - lid_front_pad, eye_r_w.z - lid_off_z))
    lid_upper_l_w = Vector((eye_l_w.x, eye_l_w.y - lid_front_pad, eye_l_w.z + lid_off_z))
    lid_lower_l_w = Vector((eye_l_w.x, eye_l_w.y - lid_front_pad, eye_l_w.z - lid_off_z))

    # Mouth corners & jaw arc (easiest among them hell yeah)
    corner_dx = inter_eye_dist * 0.34
    mouth_corner_r_w = Vector((mouth_w.x - corner_dx, mouth_w.y, mouth_w.z))
    mouth_corner_l_w = Vector((mouth_w.x + corner_dx, mouth_w.y, mouth_w.z))
    jaw_w = Vector((mouth_w.x, mouth_w.y, mouth_w.z - inter_eye_dist * 0.24))
    chin_preset_z = jaw_w.z - inter_eye_dist * 0.30

    origin = Vector((face_cx, min(eye_r_w.y, eye_l_w.y, mouth_w.y, brow_r_w.y, brow_l_w.y) - skin_offset, mouth_w.z))

    def _rel(pt: Vector) -> Vector:
        return Vector((pt.x - origin.x, pt.y - skin_offset - origin.y, pt.z - origin.z))

    return {
        "origin": origin,
        "face_cx": face_cx,
        "eye_mid_z": eye_mid_z,
        "front_y": origin.y,
        "inter_eye_dist": inter_eye_dist,
        "face_scale": face_scale,
        "skin_offset": skin_offset,
        "brow_r": _rel(brow_r_w),
        "brow_l": _rel(brow_l_w),
        "brow_in_r": _rel(brow_in_r_w),
        "brow_mid_r": _rel(brow_mid_r_w),
        "brow_out_r": _rel(brow_out_r_w),
        "brow_in_l": _rel(brow_in_l_w),
        "brow_mid_l": _rel(brow_mid_l_w),
        "brow_out_l": _rel(brow_out_l_w),
        "brow_tip_r": _rel(brow_tip_r_w),
        "brow_tip_l": _rel(brow_tip_l_w),
        "eye_r": _rel(eye_r_w),
        "eye_l": _rel(eye_l_w),
        "lid_upper_r": _rel(lid_upper_r_w),
        "lid_lower_r": _rel(lid_lower_r_w),
        "lid_upper_l": _rel(lid_upper_l_w),
        "lid_lower_l": _rel(lid_lower_l_w),
        "center_1": _rel(center_1_w),
        "center_2": _rel(center_2_w),
        "center_3": _rel(center_3_w),
        "cheek_r": _rel(cheek_r_w),
        "cheek_l": _rel(cheek_l_w),
        "nose": _rel(nose_w),
        "mouth": _rel(mouth_w),
        "mouth_corner_r": _rel(mouth_corner_r_w),
        "mouth_corner_l": _rel(mouth_corner_l_w),
        "jaw": _rel(jaw_w),
        "preset_y": mouth_w.y - skin_offset - origin.y,
        "preset_z": chin_preset_z - origin.z,
        "travel": max(0.012, inter_eye_dist * 0.18),
        "used_deltas": bool(eye_pts is not None or mouth_pts is not None or brow_pts is not None),
    }


def _m2_classify_overflow_icon(slot: ControlSlot) -> str:
    """Pick a lightweight wireframe icon pictogram key for an overflow slider cap."""
    row = slot.row
    lbl = slot.display_label.lower()
    if row == "Eyebrows":
        if any(t in lbl for t in ("happy", "smile", "cheer")):
            return "brow_happy"
        if any(t in lbl for t in ("angry", "serious")):
            return "brow_angry"
        if any(t in lbl for t in ("sad", "grieve", "embarrass")):
            return "brow_sad"
        if "up" in lbl:
            return "brow_up"
        if "down" in lbl:
            return "brow_down"
        if "furrow" in lbl:
            return "brow_furrow"
        return "brow_default"
    if row == "Eyes":
        if "wink" in lbl or "wince" in lbl:
            return "eye_wink"
        if any(t in lbl for t in ("smile", "calm", "happy")):
            return "eye_smile"
        if any(t in lbl for t in ("jito", "sharp", "half")):
            return "eye_jito"
        if any(t in lbl for t in ("pupil", "iris", "highlight")):
            return "eye_pupil"
        if any(t in lbl for t in ("wide", "shock", "big")):
            return "eye_wide"
        if any(t in lbl for t in ("close", "blink", "hide", "lid")):
            return "eye_close"
        return "eye_default"
    if row == "Lips":
        if "cat" in lbl or "ω" in lbl:
            return "lip_cat"
        if "tongue" in lbl:
            return "lip_tongue"
        if "triangle" in lbl:
            return "lip_triangle"
        if "box" in lbl:
            return "lip_box"
        if any(t in lbl for t in ("frown", "sad", "pout", "down")):
            return "lip_frown"
        if any(t in lbl for t in ("smile", "grin", "happy", "up")):
            return "lip_smile"
        return "lip_default"
    if row == "Vowels":
        if lbl.startswith("a") or "open" in lbl:
            return "vowel_a"
        if lbl.startswith("i"):
            return "vowel_i"
        if lbl.startswith("u"):
            return "vowel_u"
        if lbl.startswith("e"):
            return "vowel_e"
        if lbl.startswith("o"):
            return "vowel_o"
        return "vowel_o"
    if row == "Emotes":
        if "star" in lbl:
            return "emote_star"
        if "heart" in lbl:
            return "emote_heart"
        if any(t in lbl for t in ("blush", "cheek", "shy")):
            return "emote_blush"
        if "sweat" in lbl:
            return "emote_sweat"
        if any(t in lbl for t in ("dizzy", "spiral", "ring")):
            return "emote_dizzy"
        if any(t in lbl for t in ("dark", "gloom", "dread", "shadow")):
            return "emote_dark"
        return "emote_star"
    return "default"


def _plan_mode2_overflow_bank(slots: Sequence[ControlSlot], used_keys: set, m: dict) -> dict:
    """Layout an adaptive compact slider bank (capped at max 4 columns) for remaining enabled keys."""
    import math

    s = m["scale"]
    overflow_slots = [slot for slot in slots if slot.shape_key_name not in used_keys]
    if not overflow_slots:
        return {"items": [], "labels": [], "travel": m["slider_travel"], "rows": 0}

    grouped: dict[str, list[ControlSlot]] = {}
    for slot in overflow_slots:
        row_name = slot.row if slot.row in ROW_ORDER else "Extra"
        grouped.setdefault(row_name, []).append(slot)

    travel = 0.034 * s
    cap_size = 0.014 * s
    track_h = 0.0155 * s
    label_size = 0.0102 * s
    header_size = 0.0120 * s
    label_pad = 0.009 * s
    diamond_r = cap_size * 0.52
    col_gap = 0.016 * s
    row_step = 0.020 * s
    header_gap = 0.018 * s
    x_start = m["total_w"] + 0.034 * s
    y_top = m["total_h"] - 0.012 * s

    total_items = sum(len(v) for v in grouped.values())
    n_cats = len(grouped)
    target_cols = 2 if total_items <= 24 else (3 if total_items <= 56 else 4)
    est_total_h = total_items * row_step + n_cats * (header_gap * 1.45)
    col_h_budget = max(y_top, math.ceil((est_total_h / target_cols) / row_step) * row_step + header_gap)
    y_min = y_top - col_h_budget

    # First pass: flow headers and items column-major within [y_min, y_top], strictly capped at target_cols.
    raw_entries = []  # ("header", col, y, text) | ("item", col, y, item_dict, disp)
    col_idx = 0
    y_cursor = y_top
    col_used = False
    col_max_chars: dict[int, int] = {}
    lowest_y = y_top
    idx = 0

    def _next_col():
        nonlocal col_idx, y_cursor, col_used
        col_idx += 1
        y_cursor = y_top
        col_used = False

    for row_name in ROW_ORDER:
        row_slots = grouped.get(row_name)
        if not row_slots:
            continue
        header_text = _ROW_HEADERS.get(row_name, row_name.upper())
        # Advance to next column if header + first row would overflow height budget.
        if col_used and col_idx + 1 < target_cols and (y_cursor - header_gap - row_step * 0.5) < y_min:
            _next_col()
        raw_entries.append(("header", col_idx, y_cursor, header_text))
        col_max_chars[col_idx] = max(col_max_chars.get(col_idx, 5), len(header_text))
        y_cursor -= header_gap
        col_used = True
        for slot in row_slots:
            if col_used and col_idx + 1 < target_cols and (y_cursor - row_step * 0.5) < y_min:
                _next_col()
                cont_text = f"{header_text} (cont.)"
                raw_entries.append(("header", col_idx, y_cursor, cont_text))
                col_max_chars[col_idx] = max(col_max_chars.get(col_idx, 5), len(cont_text))
                y_cursor -= header_gap
                col_used = True
            idx += 1
            side_suffix = f"_{slot.side}" if slot.side else ""
            raw_name = f"MorphRig_Sld_Extra_{idx:02d}_{_sanitize_token(slot.display_label)}{side_suffix}"
            disp = f"{slot.display_label} ({slot.side})" if slot.side else slot.display_label
            item = {
                "raw_name": raw_name,
                "frame_name": f"MorphRig_Frame_Extra_{idx:02d}",
                "col": col_idx,
                "x": 0.0,
                "y": y_cursor,
                "slot": slot,
                "palette": _palette_for(slot.row, slot.side),
                "icon_type": _m2_classify_overflow_icon(slot),
            }
            raw_entries.append(("item", col_idx, y_cursor, item, disp))
            col_max_chars[col_idx] = max(col_max_chars.get(col_idx, 5), len(disp))
            lowest_y = min(lowest_y, y_cursor)
            y_cursor -= row_step
        y_cursor -= header_gap * 0.40

    num_cols = col_idx + 1
    col_widths = []
    col_est_label_ws = []
    for c in range(num_cols):
        est_w = 0.60 * label_size * max(5, min(14, col_max_chars.get(c, 5)))
        col_est_label_ws.append(est_w)
        col_widths.append(travel + cap_size + label_pad + est_w + col_gap)

    x_offsets = []
    acc_x = x_start
    for cw in col_widths:
        x_offsets.append(acc_x)
        acc_x += cw

    items = []
    labels = []
    for entry in raw_entries:
        if entry[0] == "header":
            _, c, y, text = entry
            labels.append(TextLabelSpec(text, x_offsets[c] - cap_size * 0.5, y, header_size, align_x="LEFT"))
        else:
            _, c, y, item, disp = entry
            item["x"] = x_offsets[c]
            items.append(item)
            labels.append(
                TextLabelSpec(
                    disp,
                    x_offsets[c] + travel + cap_size * 0.5 + label_pad,
                    y - label_size * 0.35,
                    label_size,
                    align_x="LEFT",
                )
            )

    max_x = x_offsets[-1] + col_widths[-1] - col_gap
    min_z = min(0.0, lowest_y - row_step * 0.65)
    max_z = m["total_h"]
    return {
        "items": items,
        "labels": labels,
        "travel": travel,
        "cap_size": cap_size,
        "track_h": track_h,
        "rows": idx,
        "num_cols": num_cols,
        "col_widths": col_widths,
        "col_step": max(col_widths),
        "est_label_w": max(col_est_label_ws),
        "label_pad": label_pad,
        "diamond_r": diamond_r,
        "max_x": max_x,
        "min_z": min_z,
        "max_z": max_z,
    }

def _purge_unbound_mode2_bones(
    context,
    armature,
    joy_names: dict,
    onface_names: dict,
    bindings_by_key: dict,
    owned_bones: Optional[list[str]] = None,
) -> set[str]:
    bound_bones = {
        bname
        for sources in bindings_by_key.values()
        for (_arm, bname, *_rest) in sources
    }

    brow_masters: dict[str, bool] = {}
    for s_low in ("r", "l"):
        master_name = onface_names.get(f"brow_master_{s_low}")
        if not master_name:
            continue
        family = {master_name}
        for part in ("brow_in", "brow_mid", "brow_out"):
            cname = onface_names.get(f"{part}_{s_low}")
            if cname:
                family.add(cname)
        brow_masters[master_name] = bool(family & bound_bones)

    to_purge: set[str] = set()
    for key, bname in list(onface_names.items()):
        keep = brow_masters[bname] if bname in brow_masters else (bname in bound_bones)
        if not keep:
            to_purge.add(bname)
            del onface_names[key]

    for key, bname in list(joy_names.items()):
        if bname not in bound_bones:
            to_purge.add(bname)
            del joy_names[key]

    if to_purge:
        with _edit_armature_context(context, armature) as edit_bones:
            for bname in to_purge:
                eb = edit_bones.get(bname)
                if eb is not None:
                    edit_bones.remove(eb)
        if owned_bones is not None:
            owned_bones[:] = [b for b in owned_bones if b not in to_purge]

    return set(joy_names.keys())


def _purge_unused_widgets(armature, widgets: dict) -> None:
    used_shapes = {pb.custom_shape for pb in armature.pose.bones if pb.custom_shape is not None}
    for key, wobj in list(widgets.items()):
        if _is_alive(wobj) and wobj not in used_shapes:
            _remove_object_with_mesh(wobj)
            widgets.pop(key, None)

#   Dynamic Limits | So the board doesn't go all the way from China to America
def _apply_mode2_dynamic_onface_limits(armature, onface_names: dict, bindings_by_key: dict) -> None:
    """Lock unused axes and clamp dead travel directions on every MorphRig_OF_* bone."""
    bone_axes: dict[str, dict] = {}
    for sources in bindings_by_key.values():
        for (_arm, bname, travel, axis, direction) in sources:
            if not bname.startswith("MorphRig_OF_"):
                continue
            info = bone_axes.setdefault(
                bname,
                {"px": 0.0, "nx": 0.0, "py": 0.0, "ny": 0.0},
            )
            tr = max(float(travel), 0.0)
            if axis == "LOC_X":
                if direction >= 0.0:
                    info["px"] = max(info["px"], tr)
                else:
                    info["nx"] = max(info["nx"], tr)
            elif axis == "LOC_Y":
                if direction >= 0.0:
                    info["py"] = max(info["py"], tr)
                else:
                    info["ny"] = max(info["ny"], tr)

    pose_bones = getattr(getattr(armature, "pose", None), "bones", None)
    if pose_bones is None:
        return

    for bname in onface_names.values():
        pb = pose_bones.get(bname)
        if pb is None:
            continue
        info = bone_axes.get(bname, {"px": 0.0, "nx": 0.0, "py": 0.0, "ny": 0.0})
        has_x = (info["px"] > 0.0) or (info["nx"] > 0.0)
        has_y = (info["py"] > 0.0) or (info["ny"] > 0.0)
        pb.lock_location = (not has_x, not has_y, True)

        limit = pb.constraints.get(LIMIT_CONSTRAINT_NAME)
        if limit is None:
            limit = pb.constraints.new("LIMIT_LOCATION")
            limit.name = LIMIT_CONSTRAINT_NAME
            limit.owner_space = "LOCAL"
            limit.use_transform_limit = True
            limit.use_min_x = limit.use_max_x = True
            limit.use_min_y = limit.use_max_y = True
            limit.use_min_z = limit.use_max_z = True
        limit.min_x = -info["nx"] if info["nx"] > 0.0 else 0.0
        limit.max_x = info["px"] if info["px"] > 0.0 else 0.0
        limit.min_y = -info["ny"] if info["ny"] > 0.0 else 0.0
        limit.max_y = info["py"] if info["py"] > 0.0 else 0.0
        limit.min_z = 0.0
        limit.max_z = 0.0


def _create_m2_outer_board_frame(
    char_name: str,
    m: dict,
    overflow: dict,
    widget_coll,
    active_joy_keys: Optional[set[str]] = None,
):
    pad = 0.022 * m["scale"]
    min_x = -pad
    max_x = max(m["total_w"], float(overflow.get("max_x", m["total_w"]))) + pad
    min_z = min(0.0, float(overflow.get("min_z", 0.0))) - pad
    max_z = max(m["total_h"], float(overflow.get("max_z", m["total_h"]))) + pad
    return widget_factory.create_m2_merged_board_frame_widget(
        f"WGT_MorphRig_M2_Board_Frame_{char_name}",
        min_x,
        min_z,
        max_x,
        max_z,
        m,
        overflow,
        widget_coll,
        active_joy_keys=active_joy_keys,
    )


_MODE2_COMPOUND_PRESET_RECIPES: tuple[tuple[str, str, tuple[tuple[str, tuple[str, ...]], ...]], ...] = (
    (
        "happy",
        "smile",
        (
            ("Eyes", ("Smile", "Smile 2", "Calm")),
            ("Eyebrows", ("Happy", "Up")),
            ("Lips", ("Smile", "Smile 1", "Smile 2")),
        ),
    ),
    (
        "angry",
        "angry",
        (
            ("Eyebrows", ("Angry", "Angry 2", "Furrow", "Serious")),
            ("Eyes", ("Sharp", "Sharp 2", "Jito")),
            ("Lips", ("Frown", "Frown 2", "Narrow")),
            ("Emotes", ("Vein",)),
        ),
    ),
    (
        "sad",
        "sad",
        (
            ("Eyebrows", ("Sad", "Sad 2", "Down")),
            ("Eyes", ("Calm", "Pain", "Jito")),
            ("Lips", ("Frown", "Frown 2", "Narrow")),
            ("Emotes", ("Tears",)),
        ),
    ),
    (
        "surprised",
        "surprised",
        (
            ("Eyebrows", ("Up", "Happy")),
            ("Eyes", ("Wide",)),
            ("Vowels", ("O", "A")),
            ("Lips", ("Mouth Open",)),
            ("Emotes", ("Bang", "Sweat")),
        ),
    ),
    (
        "smug",
        "wink_cat",
        (
            ("Eyes", ("Wink", "Wink 2", "Jito")),
            ("Lips", ("Cat", "Tongue Out", "Tongue", "Smile 2", "Smile")),
            ("Eyebrows", ("Serious", "Happy")),
        ),
    ),
    (
        "blush",
        "blush",
        (
            ("Emotes", ("Blush", "Cheek", "Heart", "Star")),
            ("Eyes", ("Smile", "Smile 2", "Calm", "Wink")),
            ("Eyebrows", ("Sad", "Happy")),
            ("Lips", ("Smile", "Cat", "Narrow")),
        ),
    ),
    (
        "sleepy",
        "jito",
        (
            ("Eyes", ("Jito", "Jito 2", "Half-Closed", "Calm")),
            ("Eyebrows", ("Down", "Serious")),
            ("Lips", ("Narrow", "Frown")),
            ("Emotes", ("Dark", "Shadow")),
        ),
    ),
    (
        "excited",
        "starry",
        (
            ("Emotes", ("Star", "Heart", "Highlight")),
            ("Eyes", ("Wide", "Smile")),
            ("Eyebrows", ("Up", "Happy")),
            ("Vowels", ("A",)),
            ("Lips", ("Smile 2", "Cat")),
        ),
    ),
)


_PRESET_UNILATERAL_LABELS = frozenset({"Wink", "Wink 2"})


def _mode2_pick_preset_slots(
    slots: Sequence[ControlSlot],
    row: str,
    labels: Sequence[str],
) -> list[ControlSlot]:
    for lbl in labels:
        bilateral = next(
            (s for s in slots if s.row == row and s.display_label == lbl and not s.side),
            None,
        )
        if bilateral is not None:
            return [bilateral]
        first = next(
            (s for s in slots if s.row == row and s.display_label == lbl),
            None,
        )
        if first is None:
            continue
        if first.side in ("L", "R") and first.display_label not in _PRESET_UNILATERAL_LABELS:
            other_side = "R" if first.side == "L" else "L"
            partner = next(
                (
                    s for s in slots
                    if s.row == row and s.display_label == first.display_label and s.side == other_side
                ),
                None,
            )
            if partner is not None:
                return [first, partner]
        return [first]
    return []


def _mode2_build_compound_presets(slots: Sequence[ControlSlot]) -> list[dict]:
    """Build 8 compound multi-shape-key quick expression presets (JP/CN/EN safe)."""
    presets = []
    for preset_id, icon_type, groups in _MODE2_COMPOUND_PRESET_RECIPES:
        matched = []
        seen = set()
        has_vowel_open = False
        for row, labels in groups:
            if preset_id == "surprised" and row == "Lips" and has_vowel_open:
                continue
            picked = _mode2_pick_preset_slots(slots, row, labels)
            added_any = False
            for slot in picked:
                if slot.shape_key_name not in seen:
                    matched.append(slot)
                    seen.add(slot.shape_key_name)
                    added_any = True
            if added_any and row == "Vowels":
                has_vowel_open = True
        presets.append({"id": preset_id, "icon": icon_type, "slots": matched})
    return presets


def _mode2_pick_any_slot(
    slots: Sequence[ControlSlot],
    row: str,
    labels: Sequence[str],
    side: Optional[str] = None,
    allow_bilateral_fallback: bool = True,
) -> Optional[ControlSlot]:
    return _m2_pick_slot(slots, row, labels, set(), side=side, allow_bilateral_fallback=allow_bilateral_fallback)


def _mode2_register_source(
    target_mesh,
    board_armature,
    bone_name: str,
    slot: Optional[ControlSlot],
    axis: str,
    travel: float,
    direction: float,
    bindings_by_key: dict,
    bindings_out: list,
    fader_map: dict,
    palette: str,
) -> bool:
    if slot is None:
        return False
    shape_keys = getattr(getattr(target_mesh, "data", None), "shape_keys", None)
    if shape_keys is None or shape_keys.key_blocks.get(slot.shape_key_name) is None:
        return False
    sk_name = slot.shape_key_name
    bindings_by_key.setdefault(sk_name, []).append(
        (board_armature, bone_name, float(travel), axis, float(direction))
    )
    bindings_out.append(
        {
            "bone": bone_name,
            "shape_key": sk_name,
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
            "shape_key": sk_name,
            "row": slot.row,
            "side": slot.side,
            "palette": palette,
        },
    )
    return True


def _mode2_bind_all_controls(
    target_mesh,
    joy_arm,
    onface_arm,
    slots: Sequence[ControlSlot],
    cheek_slots: Sequence[ControlSlot],
    preset_slots: Sequence[ControlSlot],
    m: dict,
    joy_names: dict,
    onface_names: dict,
    of_travel: float,
) -> tuple[list, dict, list, dict, set, dict]:
    """Register Mode 2 joystick AND complex on-face controls additively (dual-mode)."""
    used_keys: set = set()
    bindings_by_key: dict = {}
    joy_bindings: list = []
    joy_fader_map: dict = {}
    of_bindings: list = []
    of_fader_map: dict = {}

    small_h = m["small_h"]
    mouth_h = m["mouth_h"]
    sld_travel = m["slider_travel"]
    corner_ch = m["corner_ch"]

    def _reg_joy(bone_name, slot, axis, travel, direction, pal):
        if _mode2_register_source(
            target_mesh, joy_arm, bone_name, slot, axis, travel, direction,
            bindings_by_key, joy_bindings, joy_fader_map, pal,
        ):
            used_keys.add(slot.shape_key_name)
            return True
        return False

    def _reg_of(bone_name, slot, axis, travel, direction, pal):
        return _mode2_register_source(
            target_mesh, onface_arm, bone_name, slot, axis, travel, direction,
            bindings_by_key, of_bindings, of_fader_map, pal,
        )

    # The Beginning of another HELL. aight stop wasting time and start typing.
    # External Joystick Board (1:1 primary assignments; overflow bank handles the rest)
    b_brow = joy_names["joy_eyebrows"]
    _reg_joy(b_brow, _m2_pick_slot(slots, "Eyebrows", ("Up", "Happy"), used_keys), "LOC_Y", small_h, 1.0, "THEME04")
    _reg_joy(b_brow, _m2_pick_slot(slots, "Eyebrows", ("Down", "Serious"), used_keys), "LOC_Y", small_h, -1.0, "THEME04")
    _reg_joy(b_brow, _m2_pick_slot(slots, "Eyebrows", ("Angry", "Angry 2", "Furrow"), used_keys), "LOC_X", small_h, 1.0, "THEME04")
    _reg_joy(b_brow, _m2_pick_slot(slots, "Eyebrows", ("Sad", "Sad 2"), used_keys), "LOC_X", small_h, -1.0, "THEME04")

    b_eyes = joy_names["joy_eyes"]
    _reg_joy(b_eyes, _m2_pick_slot(slots, "Eyes", ("Wide",), used_keys), "LOC_Y", small_h, 1.0, "THEME04")
    _reg_joy(b_eyes, _m2_pick_slot(slots, "Eyes", ("Blink",), used_keys), "LOC_Y", small_h, -1.0, "THEME04")
    _reg_joy(b_eyes, _m2_pick_slot(slots, "Eyes", ("Smile", "Smile 2"), used_keys), "LOC_X", small_h, 1.0, "THEME04")
    _reg_joy(b_eyes, _m2_pick_slot(slots, "Eyes", ("Jito", "Sharp", "Calm"), used_keys), "LOC_X", small_h, -1.0, "THEME04")

    b_udot = joy_names["joy_upper_dot"]
    udot_slot = _m2_pick_slot(slots, "Eyes", ("Calm", "Calm 2"), used_keys) or _m2_pick_any_unused(slots, ("Emotes", "Eyes"), used_keys)
    _reg_joy(b_udot, udot_slot, "LOC_Y", m["dot_r"] * 2.0, 1.0, "THEME09")

    b_mouth = joy_names["joy_mouth"]
    for vowel_label, (axis, direction) in _MOUTH_JOYSTICK_AXES.items():
        slot = _m2_pick_slot(slots, "Vowels", (vowel_label,), used_keys)
        _reg_joy(b_mouth, slot, axis, mouth_h, direction, "THEME04")

    b_mdot = joy_names["joy_mouth_dot"]
    mdot_slot = _m2_pick_slot(slots, "Vowels", ("N",), used_keys) or _m2_pick_slot(slots, "Lips", ("Tongue Out", "Tongue Side", "Tongue Wide", "Tongue", "Cat"), used_keys)
    _reg_joy(b_mdot, mdot_slot, "LOC_Y", m["dot_r"] * 2.0, 1.0, "THEME09")

    sld_candidates = (
        _m2_pick_slot(slots, "Vowels", ("A", "A 2"), used_keys),
        _m2_pick_slot(slots, "Vowels", ("N",), used_keys) or _m2_pick_slot(slots, "Lips", ("Tongue Out", "Tongue Side", "Tongue Wide", "Tongue", "Cat"), used_keys),
        _m2_pick_slot(slots, "Lips", ("Wide", "Narrow", "Mouth Open", "Mouth Up", "Mouth Down", "Mouth Shift"), used_keys) or _m2_pick_any_unused(slots, ("Lips", "Vowels"), used_keys),
    )
    for idx, slot in enumerate(sld_candidates, start=1):
        b_sld = joy_names[f"sld_mouth_{idx}"]
        if slot is None:
            slot = _m2_pick_any_unused(slots, ("Lips", "Vowels"), used_keys)
        _reg_joy(b_sld, slot, "LOC_X", sld_travel, 1.0, "THEME04")

    for side_key, side_code in (("corner_r", "R"), ("corner_l", "L")):
        b_corner = joy_names[side_key]
        _reg_joy(b_corner, _m2_pick_slot(slots, "Lips", ("Smile", "Smile 1", "Smile 2"), used_keys, side=side_code), "LOC_Y", corner_ch, 1.0, "THEME04")
        _reg_joy(b_corner, _m2_pick_slot(slots, "Lips", ("Frown", "Frown 2"), used_keys, side=side_code), "LOC_Y", corner_ch, -1.0, "THEME04")
        _reg_joy(b_corner, _m2_pick_slot(slots, "Lips", ("Wide",), used_keys, side=side_code), "LOC_X", corner_ch, 1.0, "THEME04")
        _reg_joy(b_corner, _m2_pick_slot(slots, "Lips", ("Narrow", "Narrow 2"), used_keys, side=side_code), "LOC_X", corner_ch, -1.0, "THEME04")

    # Complex On-Face Rig (dual-mode additive sources sharing keys with external board)
    for side_code, s_low in (("R", "r"), ("L", "l")):
        # Brow Master (I'll just make it purple)
        bm = onface_names[f"brow_master_{s_low}"]
        _reg_of(bm, _mode2_pick_any_slot(slots, "Eyebrows", ("Up", "Happy"), side=side_code), "LOC_Y", of_travel, 1.0, "THEME06")
        _reg_of(bm, _mode2_pick_any_slot(slots, "Eyebrows", ("Down", "Serious"), side=side_code), "LOC_Y", of_travel, -1.0, "THEME06")
        _reg_of(bm, _mode2_pick_any_slot(slots, "Eyebrows", ("Angry", "Angry 2"), side=side_code), "LOC_X", of_travel, 1.0, "THEME06")
        _reg_of(bm, _mode2_pick_any_slot(slots, "Eyebrows", ("Sad", "Sad 2"), side=side_code), "LOC_X", of_travel, -1.0, "THEME06")

        # Brow In / Mid / Out
        bi = onface_names[f"brow_in_{s_low}"]
        _reg_of(bi, _mode2_pick_any_slot(slots, "Eyebrows", ("Angry", "Serious", "Furrow"), side=side_code), "LOC_Y", of_travel, -1.0, "THEME04")
        _reg_of(bi, _mode2_pick_any_slot(slots, "Eyebrows", ("Sad", "Sad 2"), side=side_code), "LOC_X", of_travel, -1.0, "THEME04")

        bmid = onface_names[f"brow_mid_{s_low}"]
        _reg_of(bmid, _mode2_pick_any_slot(slots, "Eyebrows", ("Happy", "Up"), side=side_code), "LOC_Y", of_travel, 1.0, "THEME04")
        _reg_of(bmid, _mode2_pick_any_slot(slots, "Eyebrows", ("Down",), side=side_code), "LOC_Y", of_travel, -1.0, "THEME04")

        bout = onface_names[f"brow_out_{s_low}"]
        _reg_of(bout, _mode2_pick_any_slot(slots, "Eyebrows", ("Sad", "Sad 2"), side=side_code), "LOC_Y", of_travel, -1.0, "THEME04")
        _reg_of(bout, _mode2_pick_any_slot(slots, "Eyebrows", ("Happy", "Up"), side=side_code), "LOC_Y", of_travel, 1.0, "THEME04")

        # Eyelids (upper & lower chevrons)
        lu = onface_names[f"lid_upper_{s_low}"]
        blink_slot = _mode2_pick_any_slot(slots, "Eyes", ("Wink", "Wink 2"), side=side_code, allow_bilateral_fallback=False)
        if blink_slot is None:
            blink_slot = _mode2_pick_any_slot(slots, "Eyes", ("Blink",), side=side_code)
        _reg_of(lu, blink_slot, "LOC_Y", of_travel, -1.0, "THEME01")
        _reg_of(lu, _mode2_pick_any_slot(slots, "Eyes", ("Wide",), side=side_code), "LOC_Y", of_travel, 1.0, "THEME01")

        ll = onface_names[f"lid_lower_{s_low}"]
        _reg_of(ll, _mode2_pick_any_slot(slots, "Eyes", ("Smile", "Jito", "Sharp", "Lower Lid Up", "Eye Corner Up", "Eye Corner Dn"), side=side_code), "LOC_Y", of_travel, 1.0, "THEME01")

    # Center nose-bridge 3 red pills
    c1_slot = _mode2_pick_any_slot(slots, "Eyebrows", ("Serious", "Furrow")) or _mode2_pick_any_slot(slots, "Emotes", ("Sweat", "Vein"))
    c2_slot = _mode2_pick_any_slot(slots, "Emotes", ("Star", "Heart", "Tears", "Dizzy"))
    c3_slot = _mode2_pick_any_slot(slots, "Emotes", ("Blush", "Cheek")) or _mode2_pick_any_slot(slots, "Emotes", ("Sweat", "Bang"))
    for key_name, slot in (("center_1", c1_slot), ("center_2", c2_slot), ("center_3", c3_slot)):
        _reg_of(onface_names[key_name], slot, "LOC_Y", of_travel, 1.0, "THEME01")

    # Optional cheeks (only when cheek/blush keys exist)
    if cheek_slots:
        for side_code, s_low in (("R", "r"), ("L", "l")):
            slot = next((s for s in cheek_slots if s.side == side_code), cheek_slots[0])
            _reg_of(onface_names[f"cheek_{s_low}"], slot, "LOC_Y", of_travel, 1.0, "THEME04")

    # Mouth Center red rect (O/A/I/U)
    mc = onface_names["mouth_center"]
    _reg_of(mc, _mode2_pick_any_slot(slots, "Vowels", ("O",)), "LOC_Y", of_travel, 1.0, "THEME01")
    _reg_of(mc, _mode2_pick_any_slot(slots, "Vowels", ("A",)), "LOC_Y", of_travel, -1.0, "THEME01")
    _reg_of(mc, _mode2_pick_any_slot(slots, "Vowels", ("I",)), "LOC_X", of_travel, 1.0, "THEME01")
    _reg_of(mc, _mode2_pick_any_slot(slots, "Vowels", ("U",)), "LOC_X", of_travel, -1.0, "THEME01")

    # Mouth Corners (red 4-way arrow boxes)
    for side_code, s_low in (("R", "r"), ("L", "l")):
        mcor = onface_names[f"mouth_corner_{s_low}"]
        _reg_of(mcor, _mode2_pick_any_slot(slots, "Lips", ("Smile", "Smile 1", "Smile 2"), side=side_code), "LOC_Y", of_travel, 1.0, "THEME01")
        _reg_of(mcor, _mode2_pick_any_slot(slots, "Lips", ("Frown", "Frown 2"), side=side_code), "LOC_Y", of_travel, -1.0, "THEME01")
        _reg_of(mcor, _mode2_pick_any_slot(slots, "Lips", ("Wide",), side=side_code), "LOC_X", of_travel, 1.0, "THEME01")
        _reg_of(mcor, _mode2_pick_any_slot(slots, "Lips", ("Narrow", "Narrow 2"), side=side_code), "LOC_X", of_travel, -1.0, "THEME01")

    # Jaw arc (yellow U-arc below lower lip)
    jaw_slot = _mode2_pick_any_slot(slots, "Vowels", ("A", "E")) or _mode2_pick_any_slot(slots, "Lips", ("Tongue Out", "Tongue Side", "Tongue", "Mouth Open", "Mouth Down", "Mouth Up", "Mouth Shift"))
    _reg_of(onface_names["jaw"], jaw_slot, "LOC_Y", of_travel, -1.0, "THEME09")

    # Under-chin compound quick expression preset pills (yellow)
    # UGH FINALLY
    for idx, preset in enumerate(preset_slots, start=1):
        pkey = f"preset_{idx}"
        if pkey in onface_names:
            for slot in preset["slots"]:
                _reg_of(onface_names[pkey], slot, "LOC_Y", of_travel, 1.0, "THEME09")

    return joy_bindings, joy_fader_map, of_bindings, of_fader_map, used_keys, bindings_by_key

#   Main builder (embed). I mean, this format is ok tho. getting used to it!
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
    of_pos = _detect_mode2_face_landmarks(
        target_mesh,
        slots,
        cheek_slots,
        embed_arm,
        head_bone_name,
        bounds_min,
        bounds_max,
        scale,
    )
    widgets = _mode2_create_widgets(char_name, m, widget_coll, has_cheeks, of_scale=of_pos["face_scale"])

    inv_world = embed_arm.matrix_world.inverted_safe()
    inv_rot = inv_world.to_3x3()
    axis_x = (inv_rot @ Vector((1.0, 0.0, 0.0))).normalized()
    axis_y = (inv_rot @ Vector((0.0, 1.0, 0.0))).normalized()
    axis_front = (inv_rot @ Vector((0.0, -1.0, 0.0))).normalized()
    axis_z = (inv_rot @ Vector((0.0, 0.0, 1.0))).normalized()
    local_scale = (inv_rot @ Vector((1.0, 0.0, 0.0))).length
    if local_scale <= 1e-6:
        local_scale = 1.0

    joy_origin_world = Vector((
        of_pos["face_cx"] + max(of_pos["inter_eye_dist"] * 1.4, 0.12),
        of_pos["front_y"],
        of_pos["eye_mid_z"] - m["total_h"] * 0.55,
    ))
    joy_origin_local = inv_world @ joy_origin_world
    of_origin_local = inv_world @ of_pos["origin"]

    owned_bones = []
    root_bones = []
    joy_names = {}
    onface_names = {}
    owned_collections = []
    label_objs = []
    joy_len = 0.03 * local_scale

    joy_pivot_name = ""
    try:
        with _edit_armature_context(context, embed_arm) as edit_bones:
            used_names = set(edit_bones.keys())
            head_eb = edit_bones.get(head_bone_name) if (follow_head_bone and head_bone_name) else None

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

            # 2-Bone Pivot: hidden MorphRig_Joystick_Pivot sits at head origin and orbits
            # the unshifted MorphRig_Joystick_Root (and overflow bank) cleanly around the head.
            # And how TF the AI failed to do this task
            joy_pivot_eb = None
            if head_eb is not None:
                joy_pivot_name, joy_pivot_eb = _add_bone(
                    "MorphRig_Joystick_Pivot",
                    head_eb.head.copy(),
                    None,
                    head_eb.head.copy() + (0.04 * local_scale) * axis_z,
                )
                joy_pivot_eb.use_inherit_rotation = False
                root_bones.append(joy_pivot_name)

            adj_joy_origin = joy_origin_local
            joy_root_name, joy_root = _add_bone(
                EMBEDDED_JOYSTICK_ROOT_NAME,
                adj_joy_origin,
                joy_pivot_eb,
                adj_joy_origin + (0.05 * local_scale) * axis_z,
            )
            joy_root.use_inherit_rotation = joy_pivot_eb is not None
            root_bones.append(joy_root_name)

            # Joystick controls (static frame boxes merged into WGT_MorphRig_M2_Board_Frame_*)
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
                return (
                    of_origin_local
                    + (vec.x * local_scale) * axis_x
                    + (vec.y * local_scale) * axis_y
                    + (vec.z * local_scale) * axis_z
                )

            preset_slots = _mode2_build_compound_presets(slots)
            for s_code, s_low in (("R", "r"), ("L", "l")):
                bm_name, bm_eb = _add_bone(f"MorphRig_OF_Brow_Master_{s_code}", _of_pt(of_pos[f"brow_mid_{s_low}"]), of_root)
                onface_names[f"brow_master_{s_low}"] = bm_name
                onface_names[f"brow_in_{s_low}"], _ = _add_bone(f"MorphRig_OF_Brow_In_{s_code}", _of_pt(of_pos[f"brow_in_{s_low}"]), bm_eb)
                onface_names[f"brow_mid_{s_low}"], _ = _add_bone(f"MorphRig_OF_Brow_Mid_{s_code}", _of_pt(of_pos[f"brow_mid_{s_low}"]), bm_eb)
                onface_names[f"brow_out_{s_low}"], _ = _add_bone(f"MorphRig_OF_Brow_Out_{s_code}", _of_pt(of_pos[f"brow_out_{s_low}"]), bm_eb)
                onface_names[f"lid_upper_{s_low}"], _ = _add_bone(f"MorphRig_OF_Lid_Upper_{s_code}", _of_pt(of_pos[f"lid_upper_{s_low}"]), of_root)
                onface_names[f"lid_lower_{s_low}"], _ = _add_bone(f"MorphRig_OF_Lid_Lower_{s_code}", _of_pt(of_pos[f"lid_lower_{s_low}"]), of_root)
            onface_names["center_1"], _ = _add_bone("MorphRig_OF_Center_1", _of_pt(of_pos["center_1"]), of_root)
            onface_names["center_2"], _ = _add_bone("MorphRig_OF_Center_2", _of_pt(of_pos["center_2"]), of_root)
            onface_names["center_3"], _ = _add_bone("MorphRig_OF_Center_3", _of_pt(of_pos["center_3"]), of_root)
            if has_cheeks:
                onface_names["cheek_r"], _ = _add_bone("MorphRig_OF_Cheek_R", _of_pt(of_pos["cheek_r"]), of_root)
                onface_names["cheek_l"], _ = _add_bone("MorphRig_OF_Cheek_L", _of_pt(of_pos["cheek_l"]), of_root)
            onface_names["mouth_center"], _ = _add_bone("MorphRig_OF_Mouth_Center", _of_pt(of_pos["mouth"]), of_root)
            onface_names["mouth_corner_r"], _ = _add_bone("MorphRig_OF_Mouth_Corner_R", _of_pt(of_pos["mouth_corner_r"]), of_root)
            onface_names["mouth_corner_l"], _ = _add_bone("MorphRig_OF_Mouth_Corner_L", _of_pt(of_pos["mouth_corner_l"]), of_root)
            onface_names["jaw"], _ = _add_bone("MorphRig_OF_Jaw", _of_pt(of_pos["jaw"]), of_root)
            n_presets = len(preset_slots)
            if n_presets:
                pill_step_x = of_pos["inter_eye_dist"] * 0.28
                pill_step_z = of_pos["inter_eye_dist"] * 0.14
                for idx in range(1, n_presets + 1):
                    row_idx = (idx - 1) // 4
                    col_idx = (idx - 1) % 4
                    row_count = min(4, n_presets - row_idx * 4)
                    x0 = -0.5 * (row_count - 1) * pill_step_x
                    pvec = Vector((x0 + col_idx * pill_step_x, of_pos["preset_y"], of_pos["preset_z"] - row_idx * pill_step_z))
                    onface_names[f"preset_{idx}"], _ = _add_bone(f"MorphRig_OF_Preset_{idx}", _of_pt(pvec), of_root)

        _set_object_mode(context, embed_arm, "POSE")
        pose_bones = embed_arm.pose.bones

        # Configure roots
        if joy_pivot_name and follow_head_bone and head_bone_name and pose_bones.get(head_bone_name) is not None:
            joy_pivot_pb = pose_bones[joy_pivot_name]
            joy_pivot_pb.bone.hide_select = True
            joy_pivot_pb.bone.hide = True
            _assign_visible_collection(embed_arm.data, joy_pivot_pb, M2_BOARD_COLLECTION, "DEFAULT", owned_collections)
            _apply_follow_head_rotation_constraint(joy_pivot_pb, embed_arm, head_bone_name, follow_head_rotation)

        joy_root_pb = pose_bones[joy_root_name]
        joy_root_pb.bone.hide_select = False
        _assign_visible_collection(embed_arm.data, joy_root_pb, M2_BOARD_COLLECTION, "THEME09", owned_collections)

        of_root_pb = pose_bones[of_root_name]
        of_root_pb.bone.hide_select = True
        of_root_pb.bone.hide = True
        _assign_visible_collection(embed_arm.data, of_root_pb, M2_ONFACE_COLLECTION, "DEFAULT", owned_collections)

        # Configure joystick controls (static box guides live on joy_root merged frame)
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

        # Configure complex on-face overlay controls (organized into 4 collections)
        ot = of_pos["travel"]
        of_specs = [
            ("brow_master_r", widgets["of_brow_frame"], "THEME06", M2_OF_BROW_R_COLLECTION),
            ("brow_master_l", widgets["of_brow_frame"], "THEME06", M2_OF_BROW_L_COLLECTION),
            ("brow_in_r", widgets["of_arrow_box"], "THEME04", M2_OF_BROW_R_COLLECTION),
            ("brow_in_l", widgets["of_arrow_box"], "THEME04", M2_OF_BROW_L_COLLECTION),
            ("brow_mid_r", widgets["of_circle_cross"], "THEME04", M2_OF_BROW_R_COLLECTION),
            ("brow_mid_l", widgets["of_circle_cross"], "THEME04", M2_OF_BROW_L_COLLECTION),
            ("brow_out_r", widgets["of_arrow_box"], "THEME04", M2_OF_BROW_R_COLLECTION),
            ("brow_out_l", widgets["of_arrow_box"], "THEME04", M2_OF_BROW_L_COLLECTION),
            ("lid_upper_r", widgets["of_lid_upper"], "THEME01", M2_OF_EYE_R_COLLECTION),
            ("lid_upper_l", widgets["of_lid_upper"], "THEME01", M2_OF_EYE_L_COLLECTION),
            ("lid_lower_r", widgets["of_lid_lower"], "THEME01", M2_OF_EYE_R_COLLECTION),
            ("lid_lower_l", widgets["of_lid_lower"], "THEME01", M2_OF_EYE_L_COLLECTION),
            ("center_1", widgets["of_center_furrow"], "THEME01", M2_OF_EXTRAS_COLLECTION),
            ("center_2", widgets["of_center_star"], "THEME01", M2_OF_EXTRAS_COLLECTION),
            ("center_3", widgets["of_center_blush"], "THEME01", M2_OF_EXTRAS_COLLECTION),
            ("mouth_center", widgets["of_mouth_rect"], "THEME01", M2_OF_MOUTH_COLLECTION),
            ("mouth_corner_r", widgets["of_arrow_box"], "THEME01", M2_OF_MOUTH_COLLECTION),
            ("mouth_corner_l", widgets["of_arrow_box"], "THEME01", M2_OF_MOUTH_COLLECTION),
            ("jaw", widgets["of_jaw_arc"], "THEME09", M2_OF_MOUTH_COLLECTION),
        ]
        if has_cheeks:
            of_specs.extend([
                ("cheek_r", widgets["of_cheek"], "THEME04", M2_OF_EXTRAS_COLLECTION),
                ("cheek_l", widgets["of_cheek"], "THEME04", M2_OF_EXTRAS_COLLECTION),
            ])
        for idx, preset in enumerate(preset_slots, start=1):
            wgt_key = f"of_preset_{preset['icon']}"
            of_specs.append((f"preset_{idx}", widgets[wgt_key], "THEME09", M2_OF_EXTRAS_COLLECTION))
        for key, wgt, pal, coll_name in of_specs:
            pb = pose_bones[onface_names[key]]
            _configure_constrained_pose_bone(pb, wgt, (False, False, True), (-ot, -ot, 0.0), (ot, ot, 0.0))
            _assign_visible_collection(embed_arm.data, pb, coll_name, pal, owned_collections)

        _set_object_mode(context, embed_arm, "OBJECT")

        # Register joystick + complex on-face drivers additively (dual-mode)
        joy_bindings, joy_fader_map, of_bindings, of_fader_map, used_keys, bindings_by_key = _mode2_bind_all_controls(
            target_mesh,
            embed_arm,
            embed_arm,
            slots,
            cheek_slots,
            preset_slots,
            m,
            joy_names,
            onface_names,
            ot,
        )

        # Build Overflow Slider Bank for 100% shape key coverage
        overflow = _plan_mode2_overflow_bank(slots, used_keys, m)
        overflow_items = overflow["items"]
        overflow_travel = overflow["travel"]
        if overflow_items:
            with _edit_armature_context(context, embed_arm) as edit_bones:
                used_names = set(edit_bones.keys())
                joy_root_eb = edit_bones.get(joy_root_name)
                adj_joy_origin = joy_origin_local
                for item in overflow_items:
                    pt = adj_joy_origin + (item["x"] * local_scale) * axis_x + (item["y"] * local_scale) * axis_z
                    sname = _unique_name(item["raw_name"], used_names)
                    seb = edit_bones.new(sname)
                    seb.head = pt
                    seb.tail = pt + joy_len * axis_z
                    seb.align_roll(axis_front)
                    seb.parent = joy_root_eb
                    seb.use_connect = False
                    seb.use_deform = False
                    owned_bones.append(sname)
                    item["actual_bone"] = sname

            cap_cache = {}
            _set_object_mode(context, embed_arm, "POSE")
            pose_bones = embed_arm.pose.bones
            for item in overflow_items:
                itype = item.get("icon_type", "default")
                cap_wgt = cap_cache.get(itype)
                if cap_wgt is None:
                    cap_wgt = widget_factory.create_m2_overflow_icon_cap_widget(
                        f"WGT_MorphRig_M2_{char_name}_Cap_{itype}",
                        overflow["cap_size"],
                        itype,
                        widget_coll,
                    )
                    cap_cache[itype] = cap_wgt
                    widgets[f"overflow_cap_{itype}"] = cap_wgt

                spb = pose_bones[item["actual_bone"]]
                _configure_constrained_pose_bone(
                    spb,
                    cap_wgt,
                    (False, True, True),
                    (0.0, 0.0, 0.0),
                    (overflow_travel, 0.0, 0.0),
                )
                _assign_visible_collection(embed_arm.data, spb, M2_CONTROLS_COLLECTION, item["palette"], owned_collections)
            _set_object_mode(context, embed_arm, "OBJECT")

            for item in overflow_items:
                if _mode2_register_source(
                    target_mesh,
                    embed_arm,
                    item["actual_bone"],
                    item["slot"],
                    "LOC_X",
                    overflow_travel,
                    1.0,
                    bindings_by_key,
                    joy_bindings,
                    joy_fader_map,
                    item["palette"],
                ):
                    used_keys.add(item["slot"].shape_key_name)

        # Binding (again)
        for sk_name, sources in bindings_by_key.items():
            compat.bind_multi_fader_driver(target_mesh, sk_name, sources)

        active_joy_keys = _purge_unbound_mode2_bones(
            context,
            embed_arm,
            joy_names,
            onface_names,
            bindings_by_key,
            owned_bones=owned_bones,
        )
        _apply_mode2_dynamic_onface_limits(embed_arm, onface_names, bindings_by_key)

        all_bindings = joy_bindings + of_bindings
        all_fader_map = {}
        all_fader_map.update(joy_fader_map)
        all_fader_map.update(of_fader_map)

        # Labels on joystick board root (joystick headers + overflow bank labels)
        frame_widget = _create_m2_outer_board_frame(
            char_name,
            m,
            overflow,
            widget_coll,
            active_joy_keys=active_joy_keys,
        )
        widgets["outer_board_frame"] = frame_widget
        joy_root_pb = embed_arm.pose.bones[joy_root_name]
        joy_root_pb.custom_shape = frame_widget
        compat.set_custom_shape_wire_width(joy_root_pb, 2.0)
        joy_root_pb.use_custom_shape_bone_size = False
        joy_root_pb.bone.hide_select = False
        compat.set_pose_bone_color(joy_root_pb, compat.ROW_COLOR_PALETTES["Board"])
        _purge_unused_widgets(embed_arm, widgets)

        label_specs = _mode2_label_specs(m, active_joy_keys=active_joy_keys) + overflow["labels"]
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
            resolution_u=1,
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

# Main builder (Standalone)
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
    of_pos = _detect_mode2_face_landmarks(
        target_mesh,
        slots,
        cheek_slots,
        mmr_info.armature,
        mmr_info.head_bone_name,
        bounds_min,
        bounds_max,
        scale,
    )
    widgets = _mode2_create_widgets(char_name, m, widget_coll, has_cheeks, of_scale=of_pos["face_scale"])

    joy_location = Vector((
        of_pos["face_cx"] + max(of_pos["inter_eye_dist"] * 1.4, 0.12),
        of_pos["front_y"],
        of_pos["eye_mid_z"] - m["total_h"] * 0.55,
    ))
    # Single unified standalone armature at world origin so entering Pose Mode
    # selects BOTH the external board and on-face controllers together.
    board = _create_board_object(
        context, char_name, target_mesh, char_name, "mode2", Vector((0.0, 0.0, 0.0)), widget_coll
    )
    board["morphrig_board_mode"] = "MODE_2"
    board["morphrig_embedded"] = False

    mmr_arm = mmr_info.armature
    head_name = mmr_info.head_bone_name
    has_head = bool(mmr_arm is not None and head_name and mmr_arm.pose.bones.get(head_name) is not None)
    head_rest_world = None
    head_pivot_world = Vector((0.0, 0.0, 0.0))
    if has_head:
        context.view_layer.update()
        head_bone_data = mmr_arm.data.bones.get(head_name)
        head_rest_world = mmr_arm.matrix_world @ head_bone_data.matrix_local
        head_pivot_world = head_rest_world.translation.copy()

    joy_names = {}
    onface_names = {}
    label_objs = []
    joy_len = 0.03 * m["scale"]

    joy_pivot_name = ""
    try:
        joy_origin = joy_location.copy()
        of_origin = of_pos["origin"].copy()

        # 1. Populate unified armature (joystick board + on-face overlay)
        with _edit_armature_context(context, board) as edit_bones:
            used = set()

            def _add_jbone(name, x, z, parent=None, tail_z=None):
                bname = _unique_name(name, used)
                eb = edit_bones.new(bname)
                eb.head = joy_origin + Vector((x, 0.0, z))
                eb.tail = joy_origin + Vector((x, 0.0, z + (joy_len if tail_z is None else tail_z)))
                eb.align_roll(Vector((0.0, -1.0, 0.0)))
                eb.parent = parent
                eb.use_connect = False
                eb.use_deform = False
                return bname, eb

            def _add_ofbone(name, vec, parent=None, tail_z=None):
                bname = _unique_name(name, used)
                eb = edit_bones.new(bname)
                eb.head = of_origin + vec
                eb.tail = of_origin + vec + Vector((0.0, 0.0, joy_len if tail_z is None else tail_z))
                eb.align_roll(Vector((0.0, -1.0, 0.0)))
                eb.parent = parent
                eb.use_connect = False
                eb.use_deform = False
                return bname, eb

            joy_pivot_eb = None
            if follow_head_bone and has_head:
                joy_pivot_name = _unique_name("MorphRig_Joystick_Pivot", used)
                joy_pivot_eb = edit_bones.new(joy_pivot_name)
                joy_pivot_eb.head = head_pivot_world.copy()
                joy_pivot_eb.tail = head_pivot_world.copy() + Vector((0.0, 0.0, 0.04 * m["scale"]))
                joy_pivot_eb.align_roll(Vector((0.0, -1.0, 0.0)))
                joy_pivot_eb.parent = None
                joy_pivot_eb.use_connect = False
                joy_pivot_eb.use_deform = False
                joy_pivot_eb.use_inherit_rotation = False

            root_name, root_eb = _add_jbone("MorphRig_Joystick_Root", 0.0, 0.0, joy_pivot_eb, 0.05 * m["scale"])
            root_eb.use_inherit_rotation = joy_pivot_eb is not None

            joy_names["joy_eyebrows"], _ = _add_jbone("MorphRig_Joy_Eyebrows", *m["brow_pos"], root_eb)
            joy_names["joy_eyes"], _ = _add_jbone("MorphRig_Joy_Eyes", *m["eye_pos"], root_eb)
            joy_names["joy_upper_dot"], _ = _add_jbone("MorphRig_Joy_UpperDot", *m["upper_dot_pos"], root_eb)
            joy_names["joy_mouth"], _ = _add_jbone("MorphRig_Joy_Mouth", *m["mouth_pos"], root_eb)
            joy_names["joy_mouth_dot"], _ = _add_jbone("MorphRig_Joy_MouthDot", *m["mouth_dot_pos"], root_eb)
            for idx, sy in enumerate(m["slider_ys"], start=1):
                joy_names[f"sld_mouth_{idx}"], _ = _add_jbone(f"MorphRig_Sld_Mouth_{idx}", m["slider_x"], sy, root_eb)
            joy_names["corner_r"], _ = _add_jbone("MorphRig_Joy_Corner_R", *m["corner_r_pos"], root_eb)
            joy_names["corner_l"], _ = _add_jbone("MorphRig_Joy_Corner_L", *m["corner_l_pos"], root_eb)

            of_root_name, of_root_eb = _add_ofbone("MorphRig_FaceOverlay_Root", Vector((0.0, 0.0, 0.0)), None, 0.04 * m["scale"])
            preset_slots = _mode2_build_compound_presets(slots)
            for s_code, s_low in (("R", "r"), ("L", "l")):
                bm_name, bm_eb = _add_ofbone(f"MorphRig_OF_Brow_Master_{s_code}", of_pos[f"brow_mid_{s_low}"], of_root_eb)
                onface_names[f"brow_master_{s_low}"] = bm_name
                onface_names[f"brow_in_{s_low}"], _ = _add_ofbone(f"MorphRig_OF_Brow_In_{s_code}", of_pos[f"brow_in_{s_low}"], bm_eb)
                onface_names[f"brow_mid_{s_low}"], _ = _add_ofbone(f"MorphRig_OF_Brow_Mid_{s_code}", of_pos[f"brow_mid_{s_low}"], bm_eb)
                onface_names[f"brow_out_{s_low}"], _ = _add_ofbone(f"MorphRig_OF_Brow_Out_{s_code}", of_pos[f"brow_out_{s_low}"], bm_eb)
                onface_names[f"lid_upper_{s_low}"], _ = _add_ofbone(f"MorphRig_OF_Lid_Upper_{s_code}", of_pos[f"lid_upper_{s_low}"], of_root_eb)
                onface_names[f"lid_lower_{s_low}"], _ = _add_ofbone(f"MorphRig_OF_Lid_Lower_{s_code}", of_pos[f"lid_lower_{s_low}"], of_root_eb)
            onface_names["center_1"], _ = _add_ofbone("MorphRig_OF_Center_1", of_pos["center_1"], of_root_eb)
            onface_names["center_2"], _ = _add_ofbone("MorphRig_OF_Center_2", of_pos["center_2"], of_root_eb)
            onface_names["center_3"], _ = _add_ofbone("MorphRig_OF_Center_3", of_pos["center_3"], of_root_eb)
            if has_cheeks:
                onface_names["cheek_r"], _ = _add_ofbone("MorphRig_OF_Cheek_R", of_pos["cheek_r"], of_root_eb)
                onface_names["cheek_l"], _ = _add_ofbone("MorphRig_OF_Cheek_L", of_pos["cheek_l"], of_root_eb)
            onface_names["mouth_center"], _ = _add_ofbone("MorphRig_OF_Mouth_Center", of_pos["mouth"], of_root_eb)
            onface_names["mouth_corner_r"], _ = _add_ofbone("MorphRig_OF_Mouth_Corner_R", of_pos["mouth_corner_r"], of_root_eb)
            onface_names["mouth_corner_l"], _ = _add_ofbone("MorphRig_OF_Mouth_Corner_L", of_pos["mouth_corner_l"], of_root_eb)
            onface_names["jaw"], _ = _add_ofbone("MorphRig_OF_Jaw", of_pos["jaw"], of_root_eb)
            n_presets = len(preset_slots)
            if n_presets:
                pill_step_x = of_pos["inter_eye_dist"] * 0.28
                pill_step_z = of_pos["inter_eye_dist"] * 0.14
                for idx in range(1, n_presets + 1):
                    row_idx = (idx - 1) // 4
                    col_idx = (idx - 1) % 4
                    row_count = min(4, n_presets - row_idx * 4)
                    x0 = -0.5 * (row_count - 1) * pill_step_x
                    pvec = Vector((x0 + col_idx * pill_step_x, of_pos["preset_y"], of_pos["preset_z"] - row_idx * pill_step_z))
                    onface_names[f"preset_{idx}"], _ = _add_ofbone(f"MorphRig_OF_Preset_{idx}", pvec, of_root_eb)

        _set_object_mode(context, board, "POSE")
        pb_root = board.pose.bones[root_name]
        compat.assign_bone_to_collection(board.data, pb_root, M2_BOARD_COLLECTION, "THEME09")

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
            pb = board.pose.bones[joy_names[key]]
            _configure_constrained_pose_bone(pb, wgt, lock_loc, lim_min, lim_max)
            compat.assign_bone_to_collection(board.data, pb, M2_CONTROLS_COLLECTION, pal)

        of_root_pb = board.pose.bones[of_root_name]
        of_root_pb.bone.hide_select = True
        of_root_pb.bone.hide = True
        compat.assign_bone_to_collection(board.data, of_root_pb, M2_ONFACE_COLLECTION, "DEFAULT")
        ot = of_pos["travel"]
        of_specs = [
            ("brow_master_r", widgets["of_brow_frame"], "THEME06", M2_OF_BROW_R_COLLECTION),
            ("brow_master_l", widgets["of_brow_frame"], "THEME06", M2_OF_BROW_L_COLLECTION),
            ("brow_in_r", widgets["of_arrow_box"], "THEME04", M2_OF_BROW_R_COLLECTION),
            ("brow_in_l", widgets["of_arrow_box"], "THEME04", M2_OF_BROW_L_COLLECTION),
            ("brow_mid_r", widgets["of_circle_cross"], "THEME04", M2_OF_BROW_R_COLLECTION),
            ("brow_mid_l", widgets["of_circle_cross"], "THEME04", M2_OF_BROW_L_COLLECTION),
            ("brow_out_r", widgets["of_arrow_box"], "THEME04", M2_OF_BROW_R_COLLECTION),
            ("brow_out_l", widgets["of_arrow_box"], "THEME04", M2_OF_BROW_L_COLLECTION),
            ("lid_upper_r", widgets["of_lid_upper"], "THEME01", M2_OF_EYE_R_COLLECTION),
            ("lid_upper_l", widgets["of_lid_upper"], "THEME01", M2_OF_EYE_L_COLLECTION),
            ("lid_lower_r", widgets["of_lid_lower"], "THEME01", M2_OF_EYE_R_COLLECTION),
            ("lid_lower_l", widgets["of_lid_lower"], "THEME01", M2_OF_EYE_L_COLLECTION),
            ("center_1", widgets["of_center_furrow"], "THEME01", M2_OF_EXTRAS_COLLECTION),
            ("center_2", widgets["of_center_star"], "THEME01", M2_OF_EXTRAS_COLLECTION),
            ("center_3", widgets["of_center_blush"], "THEME01", M2_OF_EXTRAS_COLLECTION),
            ("mouth_center", widgets["of_mouth_rect"], "THEME01", M2_OF_MOUTH_COLLECTION),
            ("mouth_corner_r", widgets["of_arrow_box"], "THEME01", M2_OF_MOUTH_COLLECTION),
            ("mouth_corner_l", widgets["of_arrow_box"], "THEME01", M2_OF_MOUTH_COLLECTION),
            ("jaw", widgets["of_jaw_arc"], "THEME09", M2_OF_MOUTH_COLLECTION),
        ]
        if has_cheeks:
            of_specs.extend([
                ("cheek_r", widgets["of_cheek"], "THEME04", M2_OF_EXTRAS_COLLECTION),
                ("cheek_l", widgets["of_cheek"], "THEME04", M2_OF_EXTRAS_COLLECTION),
            ])
        for idx, preset in enumerate(preset_slots, start=1):
            wgt_key = f"of_preset_{preset['icon']}"
            of_specs.append((f"preset_{idx}", widgets[wgt_key], "THEME09", M2_OF_EXTRAS_COLLECTION))
        for key, wgt, pal, coll_name in of_specs:
            pb = board.pose.bones[onface_names[key]]
            _configure_constrained_pose_bone(pb, wgt, (False, False, True), (-ot, -ot, 0.0), (ot, ot, 0.0))
            compat.assign_bone_to_collection(board.data, pb, coll_name, pal)

        # Head constraints inside the unified standalone armature:
        # - MorphRig_FaceOverlay_Root ALWAYS follows head full transform via CHILD_OF.
        # - MorphRig_Joystick_Root respects follow_head_bone and live follow_head_rotation.
        if has_head:
            con_of = of_root_pb.constraints.new("CHILD_OF")
            con_of.name = "MorphRig_OnFace_Follow_Head"
            con_of.target = mmr_arm
            con_of.subtarget = head_name
            con_of.use_location_x = con_of.use_location_y = con_of.use_location_z = True
            con_of.use_rotation_x = con_of.use_rotation_y = con_of.use_rotation_z = True
            con_of.use_scale_x = con_of.use_scale_y = con_of.use_scale_z = True
            con_of.inverse_matrix = head_rest_world.inverted_safe()
            con_of.influence = 1.0

            if follow_head_bone and joy_pivot_name:
                joy_pivot_pb = board.pose.bones[joy_pivot_name]
                joy_pivot_pb.bone.hide_select = True
                joy_pivot_pb.bone.hide = True
                compat.assign_bone_to_collection(board.data, joy_pivot_pb, M2_BOARD_COLLECTION, "DEFAULT")
                _apply_follow_head_rotation_constraint(joy_pivot_pb, mmr_arm, head_name, follow_head_rotation)

        _set_object_mode(context, board, "OBJECT")

        # 2. Register joystick + complex on-face drivers additively (dual-mode)
        joy_bindings, joy_fader_map, of_bindings, of_fader_map, used_keys, bindings_by_key = _mode2_bind_all_controls(
            target_mesh,
            board,
            board,
            slots,
            cheek_slots,
            preset_slots,
            m,
            joy_names,
            onface_names,
            ot,
        )

        # 2b. Overflow Slider Bank on MorphRig_Joystick_Root for 100% shape key coverage
        overflow = _plan_mode2_overflow_bank(slots, used_keys, m)
        overflow_items = overflow["items"]
        overflow_travel = overflow["travel"]
        if overflow_items:
            with _edit_armature_context(context, board) as edit_bones:
                used = set(edit_bones.keys())
                root_eb = edit_bones.get(root_name)
                for item in overflow_items:
                    pt = joy_origin + Vector((item["x"], 0.0, item["y"]))
                    sname = _unique_name(item["raw_name"], used)
                    seb = edit_bones.new(sname)
                    seb.head = pt
                    seb.tail = pt + Vector((0.0, 0.0, joy_len))
                    seb.align_roll(Vector((0.0, -1.0, 0.0)))
                    seb.parent = root_eb
                    seb.use_connect = False
                    seb.use_deform = False
                    item["actual_bone"] = sname

            cap_cache = {}
            _set_object_mode(context, board, "POSE")
            for item in overflow_items:
                itype = item.get("icon_type", "default")
                cap_wgt = cap_cache.get(itype)
                if cap_wgt is None:
                    cap_wgt = widget_factory.create_m2_overflow_icon_cap_widget(
                        f"WGT_MorphRig_M2_{char_name}_Cap_{itype}",
                        overflow["cap_size"],
                        itype,
                        widget_coll,
                    )
                    cap_cache[itype] = cap_wgt
                    widgets[f"overflow_cap_{itype}"] = cap_wgt

                spb = board.pose.bones[item["actual_bone"]]
                _configure_constrained_pose_bone(
                    spb,
                    cap_wgt,
                    (False, True, True),
                    (0.0, 0.0, 0.0),
                    (overflow_travel, 0.0, 0.0),
                )
                compat.assign_bone_to_collection(board.data, spb, M2_CONTROLS_COLLECTION, item["palette"])
            _set_object_mode(context, board, "OBJECT")

            for item in overflow_items:
                if _mode2_register_source(
                    target_mesh,
                    board,
                    item["actual_bone"],
                    item["slot"],
                    "LOC_X",
                    overflow_travel,
                    1.0,
                    bindings_by_key,
                    joy_bindings,
                    joy_fader_map,
                    item["palette"],
                ):
                    used_keys.add(item["slot"].shape_key_name)

        # Bind every shape key once with nested max(...) sources (dual-mode)
        for sk_name, sources in bindings_by_key.items():
            compat.bind_multi_fader_driver(target_mesh, sk_name, sources)

        active_joy_keys = _purge_unbound_mode2_bones(
            context,
            board,
            joy_names,
            onface_names,
            bindings_by_key,
            owned_bones=None,
        )
        _apply_mode2_dynamic_onface_limits(board, onface_names, bindings_by_key)

        # 3. Build outer board frame widget & merged labels for joystick board
        frame_widget = _create_m2_outer_board_frame(
            char_name,
            m,
            overflow,
            widget_coll,
            active_joy_keys=active_joy_keys,
        )
        widgets["outer_board_frame"] = frame_widget
        pb_root = board.pose.bones[root_name]
        pb_root.custom_shape = frame_widget
        compat.set_custom_shape_wire_width(pb_root, 2.0)
        pb_root.use_custom_shape_bone_size = False
        pb_root.bone.hide_select = False
        compat.set_pose_bone_color(pb_root, compat.ROW_COLOR_PALETTES["Board"])
        _purge_unused_widgets(board, widgets)

        label_obj = widget_factory.build_merged_board_labels_object(
            context,
            f"{char_name}_M2",
            _mode2_label_specs(m, active_joy_keys=active_joy_keys) + overflow["labels"],
            board,
            board_root_bone_name=root_name,
            board_root_length=0.05 * m["scale"],
            target_collection=board.users_collection[0] if board.users_collection else context.scene.collection,
            label_color=(1.0, 1.0, 1.0, 1.0),
            material_name=widget_factory.LABEL_MAT_FACE,
            resolution_u=1,
        )
        label_objs.append(label_obj)

        all_bindings = joy_bindings + of_bindings
        all_fader_map = {}
        all_fader_map.update(joy_fader_map)
        all_fader_map.update(of_fader_map)

        board["morphrig_labels_objects"] = json.dumps([obj.name for obj in label_objs], ensure_ascii=False)
        board["morphrig_fader_map"] = json.dumps(all_fader_map, ensure_ascii=False)
        board["morphrig_driver_bindings"] = json.dumps(all_bindings, ensure_ascii=False)
        board["morphrig_vowel_keys"] = json.dumps(
            _collect_vowel_keys([(e["row"], e["shape_key"]) for e in all_bindings]),
            ensure_ascii=False,
        )
        board["morphrig_build_options"] = json.dumps(build_options, ensure_ascii=False)
        board["morphrig_follow_head_rotation"] = _clamp_influence(follow_head_rotation)
        root_list = [root_name, of_root_name]
        if joy_pivot_name:
            root_list.insert(0, joy_pivot_name)
        board["morphrig_root_bones"] = json.dumps(root_list, ensure_ascii=False)
        board["morphrig_kuchisync_passthrough"] = False

        return board
    except Exception:
        for obj in label_objs:
            if _is_alive(obj):
                _remove_object_with_mesh(obj)
        _discard_partial_board(context, board, list(widgets.values()))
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
            invalidate_board_cache()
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
        invalidate_board_cache()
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
        invalidate_board_cache()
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

    invalidate_board_cache()
    context.view_layer.update()
    return created_boards[0]

#   If uhh.. MMR present, merge it
def merge_standalone_boards_into_mmr(context, target_mesh=None) -> list:
    mmr_bridge.invalidate_mmr_cache()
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


def detach_embedded_boards_from_mmr(context, target_mesh=None) -> list:
    invalidate_board_cache()
    embedded = [
        board
        for board in find_all_boards()
        if bool(board.get("morphrig_embedded", False))
        and (target_mesh is None or board.get("morphrig_target_mesh") == target_mesh.name)
    ]
    if not embedded:
        return []

    detached = []
    for board in sorted(embedded, key=_board_sort_key):
        mesh_name = board.get("morphrig_target_mesh", "")
        if not mesh_name:
            continue
        mesh = bpy.data.objects.get(mesh_name)
        if mesh is None or mesh.type != "MESH" or mesh.data is None or mesh.data.shape_keys is None:
            continue
        build_opts = _load_json(board, "morphrig_build_options", {})
        was_passthrough = bool(board.get("morphrig_kuchisync_passthrough", False))
        saved_locs = {}
        if getattr(board, "pose", None) is not None:
            for name in _fader_names(board):
                pb = board.pose.bones.get(name)
                if pb is not None:
                    saved_locs[name] = tuple(pb.location)

        standalone_arm = build_facial_board(
            context,
            mesh,
            follow_head_bone=bool(build_opts.get("follow_head_bone", True)),
            follow_head_rotation=float(build_opts.get("follow_head_rotation", 1.0)),
            include_emotes=bool(build_opts.get("include_emotes", True)),
            include_unmapped=bool(build_opts.get("include_unmapped", False)),
            board_scale=float(build_opts.get("board_scale", 1.0)),
            track_height=float(build_opts.get("track_height", 0.12)),
            separate_mouth_board=bool(build_opts.get("separate_mouth_board", True)),
            merge_into_mmr_rig=False,
            board_mode=str(build_opts.get("board_mode", "MODE_1")),
        )
        if was_passthrough:
            set_kuchisync_passthrough(standalone_arm, mesh, enabled=True)
        if saved_locs:
            for comp_board in _companion_boards(standalone_arm):
                if getattr(comp_board, "pose", None) is None:
                    continue
                for name, loc in saved_locs.items():
                    pb = comp_board.pose.bones.get(name)
                    if pb is not None:
                        pb.location = loc
        clear_mode2_sync_cache()
        if getattr(context, "view_layer", None) is not None:
            context.view_layer.update()
        if standalone_arm not in detached:
            detached.append(standalone_arm)
    return detached


_m2_sync_cache: dict = {}
_m2_bindings_cache: dict[tuple[str, str], list] = {}
_m2_key_frame_cache: dict[tuple[str, float], set[tuple[str, int]]] = {}
_m2_action_key_snapshot: dict[str, dict[tuple[str, int], set[float]]] = {}
_syncing_mode2 = False
_AXIS_TO_INDEX = {"LOC_X": 0, "LOC_Y": 1, "LOC_Z": 2}


_board_cache_sig = None
_cached_m2_board_names: set[str] = set()


def invalidate_board_cache() -> None:
    global _board_cache_sig
    _board_cache_sig = None
    _cached_m2_board_names.clear()
    mmr_bridge.invalidate_mmr_cache()
    import sys

    pkg = __package__ or "morphrig"
    ui_mod = sys.modules.get(f"{pkg}.ui_panel")
    if ui_mod is not None and hasattr(ui_mod, "invalidate_ui_board_cache"):
        ui_mod.invalidate_ui_board_cache()
    init_mod = sys.modules.get(pkg)
    if init_mod is not None and hasattr(init_mod, "_invalidate_init_caches"):
        init_mod._invalidate_init_caches()


def _get_cached_mode2_boards(scene, target_boards=None) -> list:
    global _board_cache_sig
    if target_boards is not None:
        result = []
        for b in target_boards:
            obj = bpy.data.objects.get(b) if isinstance(b, str) else b
            if (
                _is_alive(obj)
                and obj.type == "ARMATURE"
                and obj.get("morphrig_board_mode") == "MODE_2"
                and getattr(obj, "pose", None) is not None
            ):
                result.append(obj)
        return result

    sig = (scene.name, len(scene.objects), len(bpy.data.armatures))
    if _board_cache_sig != sig:
        _cached_m2_board_names.clear()
        for obj in scene.objects:
            if (
                obj.type == "ARMATURE"
                and obj.get("morphrig_board_mode") == "MODE_2"
                and getattr(obj, "pose", None) is not None
            ):
                _cached_m2_board_names.add(obj.name)
        _board_cache_sig = sig

    boards = []
    for name in list(_cached_m2_board_names):
        obj = bpy.data.objects.get(name)
        if (
            _is_alive(obj)
            and obj.type == "ARMATURE"
            and obj.get("morphrig_board_mode") == "MODE_2"
            and getattr(obj, "pose", None) is not None
        ):
            boards.append(obj)
        else:
            _cached_m2_board_names.discard(name)
    return boards


def _get_compiled_m2_sync_table(board):
    mesh_name = board.get("morphrig_target_mesh", "")
    raw_bindings = board.get("morphrig_driver_bindings", "")
    if not mesh_name or not raw_bindings:
        return None
    cache_key = (board.name, raw_bindings)
    compiled = _m2_bindings_cache.get(cache_key)
    if compiled is not None:
        return compiled

    try:
        parsed = json.loads(raw_bindings)
        bindings = parsed if isinstance(parsed, list) else []
    except (TypeError, ValueError):
        bindings = []

    stale_b = [k for k in _m2_bindings_cache if k[0] == board.name and k != cache_key]
    for k in stale_b:
        del _m2_bindings_cache[k]

    raw_groups: dict[str, list] = {}
    all_entries = []
    for entry in bindings:
        bname = entry.get("bone", "")
        if not bname or bname.startswith("MorphRig_OF_Preset_"):
            continue
        sk_name = entry.get("shape_key", "")
        axis = entry.get("axis", "LOC_Y")
        axis_idx = _AXIS_TO_INDEX.get(axis)
        if not sk_name or axis_idx is None:
            continue
        rec = (
            bname,
            axis,
            axis_idx,
            float(entry.get("travel", 0.05)),
            float(entry.get("direction", 1.0)),
        )
        raw_groups.setdefault(sk_name, []).append(rec)
        all_entries.append((mesh_name, sk_name, rec))

    # Pre-compiled single-board multi-source groups (len >= 2) and unique channels
    multi_groups = []
    seen_ch = set()
    multi_channels = []
    for sk_name, recs in raw_groups.items():
        if len(recs) < 2:
            continue
        multi_groups.append((sk_name, tuple(recs)))
        for bname, axis, axis_idx, _tr, _dr in recs:
            ch = (bname, axis)
            if ch not in seen_ch:
                seen_ch.add(ch)
                multi_channels.append((bname, axis, axis_idx))

    compiled = (mesh_name, tuple(multi_channels), tuple(multi_groups), tuple(all_entries))
    _m2_bindings_cache[cache_key] = compiled
    return compiled


def clear_mode2_sync_cache(board_name: Optional[str] = None) -> None:
    if board_name is None:
        _m2_sync_cache.clear()
        _m2_bindings_cache.clear()
        _m2_key_frame_cache.clear()
        _m2_action_key_snapshot.clear()
        return
    stale = [key for key in _m2_sync_cache if key[0] == board_name]
    for key in stale:
        del _m2_sync_cache[key]
    stale_b = [key for key in _m2_bindings_cache if key[0] == board_name]
    for key in stale_b:
        del _m2_bindings_cache[key]
    stale_k = [key for key in _m2_key_frame_cache if key[0] == board_name]
    for key in stale_k:
        del _m2_key_frame_cache[key]
    _m2_action_key_snapshot.pop(board_name, None)


def _snapshot_mode2_keyed_frames(
    board_armature,
    target_channels,
) -> dict[tuple[str, int], set[float]]:
    anim_data = getattr(board_armature, "animation_data", None)
    action = getattr(anim_data, "action", None) if anim_data is not None else None
    if action is None or not target_channels:
        return {}
    snap: dict[tuple[str, int], set[float]] = {}
    seen: set[tuple[str, int]] = set()
    for bname, _axis, axis_idx in target_channels:
        ch = (bname, int(axis_idx))
        if ch in seen:
            continue
        seen.add(ch)
        fc = _find_location_fcurve(action, bname, ch[1])
        if fc is not None and len(fc.keyframe_points) > 0:
            snap[ch] = {round(float(kp.co[0]), 3) for kp in fc.keyframe_points}
    return snap


def _delete_peer_keyframe_clean(
    board,
    peer_pb,
    peer_bname: str,
    peer_idx: int,
    frame: float,
) -> bool:
    deleted = False
    try:
        peer_pb.keyframe_delete(data_path="location", index=peer_idx, frame=frame)
        deleted = True
    except RuntimeError:
        pass

    for ax in (0, 1, 2):
        if ax != peer_idx and peer_pb.lock_location[ax]:
            try:
                peer_pb.keyframe_delete(data_path="location", index=ax, frame=frame)
            except RuntimeError:
                pass

    has_unlocked_loc_key = any(
        (not peer_pb.lock_location[ax])
        and _bone_has_location_keyframe(board, peer_bname, ax, frame)
        for ax in (0, 1, 2)
    )
    if not has_unlocked_loc_key:
        for dp in ("rotation_euler", "rotation_quaternion", "scale"):
            try:
                peer_pb.keyframe_delete(data_path=dp, frame=frame)
            except RuntimeError:
                pass
    return deleted


def _sync_board_action_snapshot_diff(
    board,
    multi_channels,
    multi_groups,
    is_action_dirty: bool,
    frame_cur: float,
) -> int:
    b_name = board.name
    snap_now = _snapshot_mode2_keyed_frames(board, multi_channels)
    snap_prev = _m2_action_key_snapshot.get(b_name)
    if snap_prev is None:
        if not is_action_dirty:
            _m2_action_key_snapshot[b_name] = snap_now
            return 0
        snap_prev = {}

    added_by_frame: dict[float, set[tuple[str, int]]] = {}
    removed_by_frame: dict[float, set[tuple[str, int]]] = {}
    for ch in set(snap_now.keys()) | set(snap_prev.keys()):
        cur_f = snap_now.get(ch, set())
        prev_f = snap_prev.get(ch, set())
        for f in cur_f - prev_f:
            added_by_frame.setdefault(f, set()).add(ch)
        for f in prev_f - cur_f:
            removed_by_frame.setdefault(f, set()).add(ch)

    if not added_by_frame and not removed_by_frame:
        _m2_action_key_snapshot[b_name] = snap_now
        return 0

    pose_bones = board.pose.bones
    updated = 0

    # Deletions first so Dope Sheet moves (delete old + insert new) stay clean.
    for f in sorted(removed_by_frame.keys()):
        r_k = removed_by_frame[f]
        n_k = added_by_frame.get(f, ())
        for _sk_name, recs in multi_groups:
            if not any((rec[0], rec[2]) in r_k for rec in recs):
                continue
            if any((rec[0], rec[2]) in n_k for rec in recs):
                continue
            for peer_bname, _peer_axis, peer_idx, _peer_travel, _peer_dir in recs:
                if (peer_bname, peer_idx) in r_k:
                    continue
                peer_pb = pose_bones.get(peer_bname)
                if peer_pb is None:
                    continue
                if _delete_peer_keyframe_clean(board, peer_pb, peer_bname, peer_idx, f):
                    ch_set = snap_now.get((peer_bname, peer_idx))
                    if ch_set is not None:
                        ch_set.discard(f)
                        if not ch_set:
                            snap_now.pop((peer_bname, peer_idx), None)
                    updated += 1

    for f in sorted(added_by_frame.keys()):
        n_k = added_by_frame[f]
        for _sk_name, recs in multi_groups:
            n_candidates = [rec for rec in recs if (rec[0], rec[2]) in n_k]
            if not n_candidates:
                continue
            best_rec = None
            best_abs = -1.0
            best_val = 0.0
            for rec in n_candidates:
                val = _get_fcurve_value_at_frame(board, rec[0], rec[2], f)
                if val is None:
                    continue
                if abs(val) > best_abs:
                    best_abs = abs(val)
                    best_rec = rec
                    best_val = val
            if best_rec is None:
                continue
            src_bname, _src_axis, src_idx, src_travel, src_dir = best_rec
            if (best_val * src_dir) < -1e-5:
                continue
            norm = max(0.0, min(1.0, (best_val * src_dir) / max(src_travel, 1e-6)))
            for peer_bname, _peer_axis, peer_idx, peer_travel, peer_dir in recs:
                if (peer_bname, peer_idx) == (src_bname, src_idx) or (peer_bname, peer_idx) in n_k:
                    continue
                peer_pb = pose_bones.get(peer_bname)
                if peer_pb is None or peer_pb.lock_location[peer_idx]:
                    continue
                target_val = norm * peer_travel * peer_dir
                old_val = float(peer_pb.location[peer_idx])
                peer_pb.location[peer_idx] = target_val
                try:
                    peer_pb.keyframe_insert(
                        data_path="location",
                        index=peer_idx,
                        frame=f,
                        group=peer_bname,
                    )
                    snap_now.setdefault((peer_bname, peer_idx), set()).add(f)
                    updated += 1
                finally:
                    if abs(f - frame_cur) > 1e-3:
                        peer_pb.location[peer_idx] = old_val

    _m2_action_key_snapshot[b_name] = snap_now
    return updated


def seed_mode2_action_snapshots(scene) -> int:
    if scene is None:
        return 0
    seeded = 0
    for board in _get_cached_mode2_boards(scene):
        compiled = _get_compiled_m2_sync_table(board)
        if compiled is None:
            continue
        _m2_action_key_snapshot[board.name] = _snapshot_mode2_keyed_frames(board, compiled[1])
        seeded += 1
    return seeded


def _find_keyframe_index_bisect(keyframe_points, frame_f: float, tol: float = 1e-3) -> int:
    lo = 0
    hi = len(keyframe_points) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        x = float(keyframe_points[mid].co[0])
        if abs(x - frame_f) < tol:
            return mid
        if x < frame_f:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1


def _find_location_fcurve(action, bone_name: str, axis_idx: int):
    path_dbl = f'pose.bones["{bone_name}"].location'
    path_sgl = f"pose.bones['{bone_name}'].location"
    idx = int(axis_idx)
    legacy_fcurves = getattr(action, "fcurves", None)
    if legacy_fcurves is not None and hasattr(legacy_fcurves, "find"):
        fc = legacy_fcurves.find(path_dbl, index=idx)
        if fc is None:
            fc = legacy_fcurves.find(path_sgl, index=idx)
        return fc
    paths = (path_dbl, path_sgl)
    for fc in compat.iter_action_fcurves(action):
        if fc.data_path in paths and int(getattr(fc, "array_index", -1)) == idx:
            return fc
    return None


def _collect_keyed_channels_at_frame(
    board_armature,
    frame: float,
    target_channels=None,
) -> set[tuple[str, int]]:
    anim_data = getattr(board_armature, "animation_data", None)
    if anim_data is None or anim_data.action is None:
        return set()
    action = anim_data.action
    frame_f = float(frame)
    keyed: set[tuple[str, int]] = set()

    if target_channels is not None:
        legacy_fcurves = getattr(action, "fcurves", None)
        if legacy_fcurves is not None and hasattr(legacy_fcurves, "find"):
            seen_ch: set[tuple[str, int]] = set()
            for bname, _axis, axis_idx in target_channels:
                ch = (bname, int(axis_idx))
                if ch in seen_ch:
                    continue
                seen_ch.add(ch)
                fc = legacy_fcurves.find(f'pose.bones["{bname}"].location', index=ch[1])
                if fc is None:
                    fc = legacy_fcurves.find(f"pose.bones['{bname}'].location", index=ch[1])
                if fc is not None and _find_keyframe_index_bisect(fc.keyframe_points, frame_f) >= 0:
                    keyed.add(ch)
            return keyed

        target_bones = {bname for bname, _axis, _axis_idx in target_channels}
        for fc in compat.iter_action_fcurves(action):
            data_path = getattr(fc, "data_path", "")
            if not (data_path.startswith("pose.bones[") and data_path.endswith("].location")):
                continue
            bone_name = data_path[12:-11].strip("\"'")
            if bone_name not in target_bones:
                continue
            if _find_keyframe_index_bisect(fc.keyframe_points, frame_f) >= 0:
                keyed.add((bone_name, int(getattr(fc, "array_index", -1))))
        return keyed

    for fc in compat.iter_action_fcurves(action):
        data_path = getattr(fc, "data_path", "")
        if not (data_path.startswith("pose.bones[") and data_path.endswith("].location")):
            continue
        if _find_keyframe_index_bisect(fc.keyframe_points, frame_f) >= 0:
            bone_name = data_path[12:-11].strip("\"'")
            keyed.add((bone_name, int(getattr(fc, "array_index", -1))))
    return keyed


def _bone_has_location_keyframe(board_armature, bone_name: str, axis_idx: int, frame: float) -> bool:
    anim_data = getattr(board_armature, "animation_data", None)
    if anim_data is None or anim_data.action is None:
        return False
    fc = _find_location_fcurve(anim_data.action, bone_name, axis_idx)
    if fc is None:
        return False
    return _find_keyframe_index_bisect(fc.keyframe_points, float(frame)) >= 0


def _get_fcurve_value_at_frame(
    board_armature,
    bone_name: str,
    axis_idx: int,
    frame: float,
) -> Optional[float]:
    anim_data = getattr(board_armature, "animation_data", None)
    if anim_data is None or anim_data.action is None:
        return None
    fc = _find_location_fcurve(anim_data.action, bone_name, axis_idx)
    if fc is None:
        return None
    idx = _find_keyframe_index_bisect(fc.keyframe_points, float(frame))
    if idx < 0:
        return None
    return float(fc.keyframe_points[idx].co[1])


def _sync_captured_past_frame(
    board,
    multi_groups,
    frame: float,
    target_channels=None,
) -> int:
    b_name = board.name
    pose_bones = board.pose.bones
    kf_key = (b_name, frame)
    k_now = _collect_keyed_channels_at_frame(board, frame, target_channels=target_channels)
    prev_k = _m2_key_frame_cache.get(kf_key)
    if prev_k is not None:
        n_k = k_now - prev_k
        r_k = prev_k - k_now
    else:
        n_k = set(k_now)
        r_k = set()
    if not n_k and not r_k:
        _m2_key_frame_cache[kf_key] = set(k_now)
        return 0

    updated = 0
    for _sk_name, recs in multi_groups:
        n_candidates = [rec for rec in recs if (rec[0], rec[2]) in n_k]
        if n_candidates:
            best_rec = None
            best_abs = -1.0
            best_val = 0.0
            for rec in n_candidates:
                val = _get_fcurve_value_at_frame(board, rec[0], rec[2], frame)
                if val is None:
                    continue
                if abs(val) > best_abs:
                    best_abs = abs(val)
                    best_rec = rec
                    best_val = val
            if best_rec is None:
                continue
            src_bname, _src_axis, src_idx, src_travel, src_dir = best_rec
            if (best_val * src_dir) < -1e-5:
                continue
            norm = max(0.0, min(1.0, (best_val * src_dir) / max(src_travel, 1e-6)))
            for peer_bname, _peer_axis, peer_idx, peer_travel, peer_dir in recs:
                if (peer_bname, peer_idx) == (src_bname, src_idx) or (peer_bname, peer_idx) in n_k:
                    continue
                peer_pb = pose_bones.get(peer_bname)
                if peer_pb is None or peer_pb.lock_location[peer_idx]:
                    continue
                target_val = norm * peer_travel * peer_dir
                old_val = float(peer_pb.location[peer_idx])
                peer_pb.location[peer_idx] = target_val
                try:
                    peer_pb.keyframe_insert(
                        data_path="location",
                        index=peer_idx,
                        frame=frame,
                        group=peer_bname,
                    )
                    k_now.add((peer_bname, peer_idx))
                    updated += 1
                finally:
                    peer_pb.location[peer_idx] = old_val
        elif r_k:
            r_candidates = [rec for rec in recs if (rec[0], rec[2]) in r_k]
            if not r_candidates:
                continue
            for peer_bname, _peer_axis, peer_idx, _peer_travel, _peer_dir in recs:
                if (peer_bname, peer_idx) in r_k:
                    continue
                peer_pb = pose_bones.get(peer_bname)
                if peer_pb is None:
                    continue
                if _delete_peer_keyframe_clean(board, peer_pb, peer_bname, peer_idx, frame):
                    k_now.discard((peer_bname, peer_idx))
                    updated += 1

    _m2_key_frame_cache[kf_key] = set(k_now)
    return updated


def sync_mode2_controls(
    scene,
    target_boards=None,
    action_dirty_boards=None,
    action_dirty_frames=None,
) -> int:
    """Bi-directionally sync Mode 2 on-face and external board pose-bone values.

    Uses cached board lookup + pre-compiled per-board binding tables so idle
    checks do minimal work and never scan all scene.objects.
    """
    global _syncing_mode2
    if _syncing_mode2 or scene is None:
        return 0

    settings = getattr(scene, "morphrig", None)
    live_pose = bool(getattr(settings, "sync_mode2_live", True)) if settings is not None else True
    sync_keyframes = bool(getattr(settings, "sync_mode2_controls", False)) if settings is not None else False
    if not live_pose and not sync_keyframes:
        return 0

    screen = getattr(getattr(bpy, "context", None), "screen", None)
    if screen is not None and bool(getattr(screen, "is_animation_playing", False)):
        return 0

    mode2_boards = _get_cached_mode2_boards(scene, target_boards=target_boards)
    if not mode2_boards:
        return 0

    _syncing_mode2 = True
    try:
        frame_cur = float(getattr(scene, "frame_current", 1))
        tool_settings = getattr(scene, "tool_settings", None)
        auto_key = bool(getattr(tool_settings, "use_keyframe_insert_auto", False)) if tool_settings is not None else False
        dirty_action_set = set(action_dirty_boards) if action_dirty_boards else set()
        action_frames_map: dict[str, set[float]] = {
            k: set(v) for k, v in (action_dirty_frames or {}).items()
        }
        for bname in dirty_action_set:
            action_frames_map.setdefault(bname, set()).add(frame_cur)
        updated = 0

        if len(mode2_boards) == 1:
            board = mode2_boards[0]
            compiled = _get_compiled_m2_sync_table(board)
            if compiled is None:
                return 0
            _mesh_name, multi_channels, multi_groups, _all_entries = compiled
            if not multi_groups:
                return 0

            b_name = board.name
            if sync_keyframes and (b_name in dirty_action_set or b_name not in _m2_action_key_snapshot):
                updated += _sync_board_action_snapshot_diff(
                    board,
                    multi_channels,
                    multi_groups,
                    is_action_dirty=(b_name in dirty_action_set),
                    frame_cur=frame_cur,
                )

            pose_bones = board.pose.bones
            channel_vals = {}
            channel_pbs = {}
            changed = {}

            for bname, axis, axis_idx in multi_channels:
                pb = pose_bones.get(bname)
                if pb is None:
                    continue
                ch_key = (b_name, bname, axis)
                cur_val = float(pb.location[axis_idx])
                channel_vals[ch_key] = cur_val
                channel_pbs[ch_key] = pb
                if ch_key in _m2_sync_cache:
                    delta = abs(cur_val - _m2_sync_cache[ch_key])
                    if delta > 1e-5:
                        changed[ch_key] = delta
                else:
                    _m2_sync_cache[ch_key] = cur_val

            if not changed:
                return updated

            for _sk_name, recs in multi_groups:
                best_rec = None
                best_delta = 0.0
                for rec in recs:
                    ck = (b_name, rec[0], rec[1])
                    d = changed.get(ck)
                    if d is not None and d > best_delta:
                        best_delta = d
                        best_rec = rec
                if best_rec is None:
                    continue

                src_bname, src_axis, src_idx, src_travel, src_dir = best_rec
                src_key = (b_name, src_bname, src_axis)
                src_val = channel_vals[src_key]
                norm = max(0.0, min(1.0, (src_val * src_dir) / max(src_travel, 1e-6)))
                prev_src = _m2_sync_cache.get(src_key, 0.0)
                if (src_val * src_dir) < -1e-5 and (prev_src * src_dir) < -1e-5:
                    continue

                should_key_peers = sync_keyframes and (
                    auto_key or _bone_has_location_keyframe(board, src_bname, src_idx, frame_cur)
                )
                if not live_pose and not should_key_peers:
                    continue

                for peer_bname, peer_axis, peer_idx, peer_travel, peer_dir in recs:
                    peer_key = (b_name, peer_bname, peer_axis)
                    if peer_key == src_key or peer_key in changed:
                        continue
                    peer_pb = channel_pbs.get(peer_key)
                    if peer_pb is None:
                        continue
                    peer_cur = float(peer_pb.location[peer_idx])
                    if norm <= 1e-5 and (peer_cur * peer_dir) < -1e-5:
                        continue
                    target_val = norm * peer_travel * peer_dir
                    if abs(peer_cur - target_val) > 1e-5:
                        peer_pb.location[peer_idx] = target_val
                        channel_vals[peer_key] = target_val
                        updated += 1
                        if should_key_peers and not peer_pb.lock_location[peer_idx]:
                            peer_pb.keyframe_insert(
                                data_path="location",
                                index=peer_idx,
                                frame=frame_cur,
                                group=peer_bname,
                            )
                            snap_cur = _m2_action_key_snapshot.get(b_name)
                            if snap_cur is not None:
                                snap_cur.setdefault((peer_bname, peer_idx), set()).add(round(frame_cur, 3))
                    elif should_key_peers and not peer_pb.lock_location[peer_idx]:
                        peer_pb.keyframe_insert(
                            data_path="location",
                            index=peer_idx,
                            frame=frame_cur,
                            group=peer_bname,
                        )
                        snap_cur = _m2_action_key_snapshot.get(b_name)
                        if snap_cur is not None:
                            snap_cur.setdefault((peer_bname, peer_idx), set()).add(round(frame_cur, 3))

            for ch_key, cur_val in channel_vals.items():
                _m2_sync_cache[ch_key] = cur_val
            return updated

        # Multi-board fallback (multiple characters in scene)
        grouped_by_key: dict[tuple[str, str], list] = {}
        channel_vals = {}
        channel_pbs = {}
        channel_boards = {}

        for board in mode2_boards:
            compiled = _get_compiled_m2_sync_table(board)
            if compiled is None:
                continue
            b_name = board.name
            if sync_keyframes and (b_name in dirty_action_set or b_name not in _m2_action_key_snapshot):
                updated += _sync_board_action_snapshot_diff(
                    board,
                    compiled[1],
                    compiled[2],
                    is_action_dirty=(b_name in dirty_action_set),
                    frame_cur=frame_cur,
                )
            pose_bones = board.pose.bones
            for mesh_name, sk_name, (bname, axis, axis_idx, travel, direction) in compiled[3]:
                pb = pose_bones.get(bname)
                if pb is None:
                    continue
                ch_key = (b_name, bname, axis)
                if ch_key not in channel_vals:
                    channel_vals[ch_key] = float(pb.location[axis_idx])
                    channel_pbs[ch_key] = pb
                    channel_boards[ch_key] = board
                grouped_by_key.setdefault((mesh_name, sk_name), []).append(
                    (ch_key, axis_idx, travel, direction)
                )

        if not channel_vals:
            return 0

        changed = {}
        for ch_key, cur_val in channel_vals.items():
            if ch_key in _m2_sync_cache:
                delta = abs(cur_val - _m2_sync_cache[ch_key])
                if delta > 1e-5:
                    changed[ch_key] = delta
            else:
                _m2_sync_cache[ch_key] = cur_val

        keyed_by_board: dict[str, set[tuple[str, int]]] = {}
        newly_by_board: dict[str, set[tuple[str, int]]] = {}
        if sync_keyframes:
            for board in mode2_boards:
                b_name = board.name
                b_compiled = _get_compiled_m2_sync_table(board)
                b_channels = b_compiled[1] if b_compiled is not None else None
                k_now = _collect_keyed_channels_at_frame(
                    board,
                    frame_cur,
                    target_channels=b_channels,
                )
                kf_key = (b_name, frame_cur)
                prev_k = _m2_key_frame_cache.get(kf_key)
                if prev_k is not None:
                    n_k = k_now - prev_k
                elif b_name in dirty_action_set:
                    n_k = set(k_now)
                else:
                    n_k = set()
                keyed_by_board[b_name] = k_now
                newly_by_board[b_name] = n_k

        if not changed and not any(newly_by_board.values()):
            if sync_keyframes:
                for b_name, k_now in keyed_by_board.items():
                    _m2_key_frame_cache[(b_name, frame_cur)] = set(k_now)
            return 0

        for _key_pair, entries in grouped_by_key.items():
            if len(entries) < 2:
                continue
            changed_entries = [e for e in entries if e[0] in changed]
            if changed_entries:
                src_key, src_idx, src_travel, src_dir = max(changed_entries, key=lambda e: changed[e[0]])
            elif sync_keyframes:
                key_candidates = [
                    e for e in entries if (e[0][1], e[1]) in newly_by_board.get(e[0][0], set())
                ]
                if not key_candidates:
                    continue
                src_key, src_idx, src_travel, src_dir = max(
                    key_candidates,
                    key=lambda e: abs(channel_vals[e[0]]),
                )
            else:
                continue

            src_val = channel_vals[src_key]
            norm = max(0.0, min(1.0, (src_val * src_dir) / max(src_travel, 1e-6)))
            prev_src = _m2_sync_cache.get(src_key, 0.0)
            if (src_val * src_dir) < -1e-5 and (prev_src * src_dir) < -1e-5:
                continue

            should_key_peers = sync_keyframes and (
                auto_key
                or ((src_key[1], src_idx) in newly_by_board.get(src_key[0], set()))
                or _bone_has_location_keyframe(
                    channel_boards[src_key], src_key[1], src_idx, frame_cur
                )
            )
            if not live_pose and not should_key_peers:
                continue

            for peer_key, peer_idx, peer_travel, peer_dir in entries:
                if (
                    peer_key == src_key
                    or peer_key in changed
                    or (peer_key[1], peer_idx) in newly_by_board.get(peer_key[0], set())
                ):
                    continue
                peer_pb = channel_pbs[peer_key]
                peer_cur = float(peer_pb.location[peer_idx])
                if norm <= 1e-5 and (peer_cur * peer_dir) < -1e-5:
                    continue
                target_val = norm * peer_travel * peer_dir
                if abs(peer_cur - target_val) > 1e-5:
                    peer_pb.location[peer_idx] = target_val
                    channel_vals[peer_key] = target_val
                    updated += 1
                    if should_key_peers and not peer_pb.lock_location[peer_idx]:
                        peer_pb.keyframe_insert(
                            data_path="location",
                            index=peer_idx,
                            frame=frame_cur,
                            group=peer_key[1],
                        )
                        keyed_by_board.setdefault(peer_key[0], set()).add((peer_key[1], peer_idx))
                elif should_key_peers and not peer_pb.lock_location[peer_idx]:
                    peer_pb.keyframe_insert(
                        data_path="location",
                        index=peer_idx,
                        frame=frame_cur,
                        group=peer_key[1],
                    )
                    keyed_by_board.setdefault(peer_key[0], set()).add((peer_key[1], peer_idx))

        for ch_key, cur_val in channel_vals.items():
            _m2_sync_cache[ch_key] = cur_val
        if sync_keyframes:
            f_r = round(frame_cur, 3)
            for b_name, k_now in keyed_by_board.items():
                _m2_key_frame_cache[(b_name, frame_cur)] = set(k_now)
                snap_cur = _m2_action_key_snapshot.get(b_name)
                if snap_cur is not None:
                    for ch_k in k_now:
                        snap_cur.setdefault(ch_k, set()).add(f_r)
        return updated
    finally:
        _syncing_mode2 = False

# Just follow the head dumbass
def set_follow_head_rotation(board, influence: float) -> int:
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
    if bool(board.get("morphrig_embedded", False)) or board.get("morphrig_board_mode") == "MODE_2":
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

    grouped_sources: dict[str, list] = {}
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
            grouped_sources.setdefault(sk_name, []).append((board, bone_name, travel, axis, direction))
        palette = fader_map.get(bone_name, {}).get("palette")
        if not palette:
            is_mouth_bone = is_mouth_role or bone_name in ("Fader_Vowel_A", "Fader_Vowel_UIEO")
            palette = "THEME03" if is_mouth_bone else _palette_for(entry.get("row", "Vowels"), entry.get("side", ""))
        compat.set_pose_bone_color(pose_bone, palette)
        updated += 1

    for sk_name, sources in grouped_sources.items():
        compat.bind_multi_fader_driver(target_mesh, sk_name, sources)

    return updated


def set_kuchisync_passthrough(board_armature, target_mesh=None, enabled: bool = True) -> int:
    boards = _companion_boards(board_armature)
    if not boards:
        return 0

    release = bool(enabled)
    updated = 0
    if release:
        for board in boards:
            board_mesh = _resolve_target_mesh(board, target_mesh)
            vowel_keys = set(_load_json(board, "morphrig_vowel_keys", []))
            fader_map = _load_json(board, "morphrig_fader_map", {})
            driver_bindings = _load_json(board, "morphrig_driver_bindings", [])
            updated += _release_board_vowel_drivers(
                board, board_mesh, vowel_keys, fader_map, driver_bindings
            )
            board["morphrig_kuchisync_passthrough"] = True
    else:
        sources_by_mesh_key: dict[tuple, list] = {}
        for board in boards:
            board_mesh = _resolve_target_mesh(board, target_mesh)
            vowel_keys = set(_load_json(board, "morphrig_vowel_keys", []))
            fader_map = _load_json(board, "morphrig_fader_map", {})
            driver_bindings = _load_json(board, "morphrig_driver_bindings", [])
            default_travel = float(board.get("morphrig_track_height", 0.12))
            is_mouth_role = board.get("morphrig_board_role") == "mouth"
            shape_keys = getattr(getattr(board_mesh, "data", None), "shape_keys", None)
            key_blocks = shape_keys.key_blocks if shape_keys is not None else None
            for entry in _iter_passthrough_bindings(board, vowel_keys, fader_map, driver_bindings):
                bone_name = entry.get("bone", "")
                sk_name = entry.get("shape_key", "")
                pose_bone = board.pose.bones.get(bone_name)
                if pose_bone is None:
                    continue
                if sk_name and key_blocks is not None and key_blocks.get(sk_name) is not None:
                    sources_by_mesh_key.setdefault((board_mesh.name, sk_name), []).append(
                        (
                            board_mesh,
                            board,
                            bone_name,
                            float(entry.get("travel", default_travel)),
                            entry.get("axis", "LOC_Y"),
                            float(entry.get("direction", 1.0)),
                        )
                    )
                palette = fader_map.get(bone_name, {}).get("palette")
                if not palette:
                    is_mouth_bone = is_mouth_role or bone_name in ("Fader_Vowel_A", "Fader_Vowel_UIEO")
                    palette = "THEME03" if is_mouth_bone else _palette_for(entry.get("row", "Vowels"), entry.get("side", ""))
                compat.set_pose_bone_color(pose_bone, palette)
                updated += 1
            board["morphrig_kuchisync_passthrough"] = False

        for (_mesh_name, sk_name), entries in sources_by_mesh_key.items():
            mesh_obj = entries[0][0]
            sources = [(b, bn, tr, ax, dr) for (_m, b, bn, tr, ax, dr) in entries]
            compat.bind_multi_fader_driver(mesh_obj, sk_name, sources)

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
    scene = getattr(context, "scene", None)
    if scene is not None:
        sync_mode2_controls(scene)
    if frame is None:
        frame = scene.frame_current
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
    """Detach from MMR logic. i hate my life"""
    if not _is_alive(board_armature) or board_armature.type != "ARMATURE":
        return False
    _ensure_object_mode(context)

    board_name = board_armature.name
    clear_mode2_sync_cache(board_name)
    invalidate_board_cache()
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


def bake_mode2_keyframes(
    scene,
    board,
    direction: str = "OF_TO_BOARD",
    mode: str = "SPARSE",
    frame_range: str = "ACTION",
    disable_live_sync: bool = False,
) -> dict:
    if scene is None or board is None or board.get("morphrig_board_mode") != "MODE_2":
        return {"frames": 0, "keyframes": 0, "direction": direction}
    anim_data = getattr(board, "animation_data", None)
    action = getattr(anim_data, "action", None) if anim_data is not None else None
    if action is None:
        return {"frames": 0, "keyframes": 0, "direction": direction}

    compiled = _get_compiled_m2_sync_table(board)
    if compiled is None:
        return {"frames": 0, "keyframes": 0, "direction": direction}
    _mesh_name, multi_channels, multi_groups, _all_entries = compiled
    if not multi_groups:
        return {"frames": 0, "keyframes": 0, "direction": direction}

    fcurve_map: dict[tuple[str, int], object] = {}
    for bname, _axis, axis_idx in multi_channels:
        key = (bname, int(axis_idx))
        if key not in fcurve_map:
            fc = _find_location_fcurve(action, bname, axis_idx)
            if fc is not None and len(fc.keyframe_points) > 0:
                fcurve_map[key] = fc

    resolved_dir = direction
    if resolved_dir == "AUTO":
        of_count = sum(
            len(fc.keyframe_points)
            for (bn, _idx), fc in fcurve_map.items()
            if bn.startswith("MorphRig_OF_")
        )
        bd_count = sum(
            len(fc.keyframe_points)
            for (bn, _idx), fc in fcurve_map.items()
            if not bn.startswith("MorphRig_OF_")
        )
        resolved_dir = "BOARD_TO_OF" if bd_count > of_count else "OF_TO_BOARD"

    want_of_src = resolved_dir == "OF_TO_BOARD"
    src_fcs = [
        fc for (bn, _idx), fc in fcurve_map.items()
        if bn.startswith("MorphRig_OF_") == want_of_src
    ]
    if not src_fcs:
        return {"frames": 0, "keyframes": 0, "direction": resolved_dir}

    if frame_range == "SCENE":
        f_start = int(scene.frame_start)
        f_end = int(scene.frame_end)
    else:
        all_min = min(int(round(float(fc.keyframe_points[0].co[0]))) for fc in src_fcs)
        all_max = max(int(round(float(fc.keyframe_points[-1].co[0]))) for fc in src_fcs)
        f_start, f_end = all_min, all_max
    if f_end < f_start:
        f_start, f_end = f_end, f_start

    dense_frames = list(range(f_start, f_end + 1)) if mode == "DENSE" else None

    # Accumulate winning target value per (peer_bname, peer_idx, frame) so opposite axes
    # sharing a channel (e.g. +Y/-Y) don't overwrite an active key with 0.0.
    writes: dict[tuple[str, int, float], float] = {}
    frames_touched: set[float] = set()

    for _sk_name, recs in multi_groups:
        src_recs = [r for r in recs if r[0].startswith("MorphRig_OF_") == want_of_src]
        dst_recs = [r for r in recs if r[0].startswith("MorphRig_OF_") != want_of_src]
        if not src_recs or not dst_recs:
            continue

        for src_bname, _src_axis, src_idx, src_travel, src_dir in src_recs:
            fc = fcurve_map.get((src_bname, int(src_idx)))
            if fc is None:
                continue
            if dense_frames is not None:
                eval_frames = [(float(f), float(fc.evaluate(f))) for f in dense_frames]
            else:
                eval_frames = [
                    (float(kp.co[0]), float(kp.co[1]))
                    for kp in fc.keyframe_points
                    if f_start - 1e-3 <= float(kp.co[0]) <= f_end + 1e-3
                ]

            inv_travel = 1.0 / max(src_travel, 1e-6)
            for f, src_val in eval_frames:
                signed = src_val * src_dir
                if signed < -1e-5:
                    continue
                norm = max(0.0, min(1.0, signed * inv_travel))
                for peer_bname, _peer_axis, peer_idx, peer_travel, peer_dir in dst_recs:
                    target_val = norm * peer_travel * peer_dir
                    wkey = (peer_bname, int(peer_idx), f)
                    prev = writes.get(wkey)
                    if prev is None or abs(target_val) > abs(prev):
                        writes[wkey] = target_val
                        frames_touched.add(f)

    pose_bones = board.pose.bones
    saved_locs: dict[tuple[str, int], float] = {}
    inserted = 0
    for (peer_bname, peer_idx, f), target_val in sorted(writes.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
        peer_pb = pose_bones.get(peer_bname)
        if peer_pb is None or peer_pb.lock_location[peer_idx]:
            continue
        loc_key = (peer_bname, peer_idx)
        if loc_key not in saved_locs:
            saved_locs[loc_key] = float(peer_pb.location[peer_idx])
        peer_pb.location[peer_idx] = target_val
        peer_pb.keyframe_insert(
            data_path="location",
            index=peer_idx,
            frame=f,
            group=peer_bname,
        )
        inserted += 1

    for (peer_bname, peer_idx), orig_val in saved_locs.items():
        peer_pb = pose_bones.get(peer_bname)
        if peer_pb is not None:
            peer_pb.location[peer_idx] = orig_val

    if disable_live_sync:
        settings = getattr(scene, "morphrig", None)
        if settings is not None:
            settings.sync_mode2_live = False
            settings.sync_mode2_controls = False

    clear_mode2_sync_cache(board.name)
    seed_mode2_action_snapshots(scene)
    return {
        "frames": len(frames_touched),
        "keyframes": inserted,
        "direction": resolved_dir,
    }


def _set_mode2_board_labels_hidden(scene, board, hidden: bool) -> None:
    raw_labels = board.get("morphrig_labels_objects", "")
    if not raw_labels or scene is None:
        return
    try:
        names = json.loads(raw_labels)
    except (TypeError, ValueError):
        return
    for name in names:
        obj = scene.objects.get(name) if hasattr(scene, "objects") else bpy.data.objects.get(name)
        if obj is None:
            continue
        obj.hide_viewport = bool(hidden)
        if hasattr(obj, "hide_set"):
            try:
                obj.hide_set(bool(hidden))
            except RuntimeError:
                pass


def _ensure_mode2_lr_collections(board) -> None:
    if board is None or board.type != "ARMATURE":
        return
    arm_data = board.data
    colls = getattr(arm_data, "collections", None)
    if colls is None:
        return

    splits = (
        (M2_OF_BROWS_COLLECTION, M2_OF_BROW_L_COLLECTION, M2_OF_BROW_R_COLLECTION),
        (M2_OF_EYES_COLLECTION, M2_OF_EYE_L_COLLECTION, M2_OF_EYE_R_COLLECTION),
    )
    owned_raw = board.get("morphrig_owned_collections", "")
    try:
        owned = json.loads(owned_raw) if owned_raw else []
        if not isinstance(owned, list):
            owned = []
    except (TypeError, ValueError):
        owned = []
    owned_changed = False

    for legacy_name, l_name, r_name in splits:
        legacy_coll = colls.get(legacy_name)
        if legacy_coll is None:
            continue
        for bone in list(legacy_coll.bones):
            upper = bone.name.upper()
            target_name = l_name if upper.endswith("_L") else r_name if upper.endswith("_R") else None
            if target_name is None:
                continue
            target_coll = colls.get(target_name)
            if target_coll is None:
                target_coll = colls.new(target_name)
                target_coll.is_visible = bool(legacy_coll.is_visible)
            target_coll.assign(bone)
            legacy_coll.unassign(bone)
            if target_name not in owned:
                owned.append(target_name)
                owned_changed = True
        if len(legacy_coll.bones) == 0:
            colls.remove(legacy_coll)
            if legacy_name in owned:
                owned.remove(legacy_name)
                owned_changed = True

    if owned_changed and "morphrig_owned_collections" in board:
        board["morphrig_owned_collections"] = json.dumps(owned, ensure_ascii=False)


def _get_layer_collection_objs(board, layer_id: str) -> list:
    arm_data = getattr(board, "data", None)
    colls = getattr(arm_data, "collections", None) if arm_data is not None else None
    if colls is None:
        return []
    found = []
    seen = set()
    for cname in MODE2_LAYER_GROUPS.get(layer_id, ()):
        coll = colls.get(cname)
        if coll is None:
            fb = _MODE2_LEGACY_FALLBACKS.get(cname)
            coll = colls.get(fb) if fb else None
        if coll is not None and coll.name not in seen:
            seen.add(coll.name)
            found.append(coll)
    return found


def get_mode2_layer_state(board, layer_id: str) -> bool:
    colls = _get_layer_collection_objs(board, layer_id)
    if not colls:
        return False
    return any(bool(getattr(c, "is_visible", True)) for c in colls)


def is_mode2_layer_solo(board, layer_id: str) -> bool:
    target_colls = {c.name for c in _get_layer_collection_objs(board, layer_id)}
    if not target_colls:
        return False
    if not get_mode2_layer_state(board, layer_id):
        return False
    for lid in _MODE2_LEAF_LAYERS:
        for coll in _get_layer_collection_objs(board, lid):
            if coll.name in target_colls:
                continue
            if bool(getattr(coll, "is_visible", True)):
                return False
    return True


def toggle_mode2_rig_layer(scene, board, layer_id: str) -> bool:
    _ensure_mode2_lr_collections(board)
    colls = _get_layer_collection_objs(board, layer_id)
    if not colls:
        return False
    new_visible = not any(bool(getattr(c, "is_visible", True)) for c in colls)
    for coll in colls:
        coll.is_visible = new_visible
    if layer_id == "BOARD":
        _set_mode2_board_labels_hidden(scene, board, not new_visible)
    return new_visible


def solo_mode2_rig_layer(scene, board, layer_id: str) -> bool:
    _ensure_mode2_lr_collections(board)
    target_colls = {c.name for c in _get_layer_collection_objs(board, layer_id)}
    if not target_colls:
        return False

    if is_mode2_layer_solo(board, layer_id):
        for lid in _MODE2_LEAF_LAYERS:
            for coll in _get_layer_collection_objs(board, lid):
                coll.is_visible = True
        _set_mode2_board_labels_hidden(scene, board, False)
        return False

    for lid in _MODE2_LEAF_LAYERS:
        for coll in _get_layer_collection_objs(board, lid):
            coll.is_visible = coll.name in target_colls
    _set_mode2_board_labels_hidden(scene, board, layer_id != "BOARD")
    return True
