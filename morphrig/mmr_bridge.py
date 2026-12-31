# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from typing import Iterable, Optional

import bpy

HEAD_BONE_PRIORITY = ("c_head.x", "head", "Head", "頭", "头", "DEF-head")
LEGACY_EMOJI_BONES = ("qws_F1", "qws_F2", "qws_F3")
LEGACY_EMOJI_OBJECT_NAMES = ("rew_G1", "rew_G2", "rew_G3")
LEGACY_EMOJI_OBJECT_PREFIX = "mmr_Mouth_Rig"
LEGACY_EMOJI_COLLECTIONS = ("Emoji_Rigtion", "Emoji_Rigvitfy", "Mouth_Rigvitfy")
_MMR_CLASS_PREFIXES = (
    "MMR_",
    "SCENE_PT_MMR_",
    "MMD_Rig_",
    "MMD_Arm_",
    "MMR_key_Options",
)
_MMR_RIG_COLLECTION_NAMES = ("Torso (Redirect)", "_parent")
_MMR_RIG_OPERATOR_CLASSES = ("OBJECT_OT_mmr_rig", "MMR_LEGACY_OT_generate_rig")
_ORIGINAL_MMR_RIG_POLLS: dict[type, object] = {}


def is_morphrig_board_object(obj: Optional[bpy.types.Object]) -> bool:
    return (
        obj is not None
        and getattr(obj, "type", "") == "ARMATURE"
        and (obj.name.startswith("MorphRig_Board_") or obj.get("morphrig_target_mesh") is not None)
    )


def _make_mmr_poll_guard(orig_poll):
    # Blender 4.4 bpy_class_call requires Operator.poll to declare strictly (cls, context). Meh, still ok.
    @classmethod
    def _guarded_poll(cls, context):
        view_layer = getattr(context, "view_layer", None)
        view_objs = getattr(view_layer, "objects", None) if view_layer is not None else None
        active_obj = getattr(view_objs, "active", None) if view_objs is not None else getattr(context, "active_object", None)
        if is_morphrig_board_object(active_obj):
            if hasattr(cls, "poll_message_set"):
                cls.poll_message_set("Select the character MMD armature instead of a MorphRig facial board.")
            return False
        if isinstance(orig_poll, classmethod):
            return bool(orig_poll.__func__(cls, context))
        if callable(orig_poll):
            return bool(orig_poll(context))
        return True

    return _guarded_poll


def install_mmr_rig_poll_guard() -> int:
    guarded = 0
    for cls_name in _MMR_RIG_OPERATOR_CLASSES:
        op_cls = getattr(bpy.types, cls_name, None)
        if op_cls is None or op_cls in _ORIGINAL_MMR_RIG_POLLS:
            continue
        orig_poll = op_cls.__dict__.get("poll")
        if orig_poll is None:
            orig_poll = getattr(op_cls, "poll", None)
        _ORIGINAL_MMR_RIG_POLLS[op_cls] = orig_poll
        op_cls.poll = _make_mmr_poll_guard(orig_poll)
        guarded += 1
    return guarded


def uninstall_mmr_rig_poll_guard() -> int:
    restored = 0
    for op_cls, orig_poll in list(_ORIGINAL_MMR_RIG_POLLS.items()):
        if orig_poll is not None:
            op_cls.poll = orig_poll
        elif "poll" in op_cls.__dict__:
            delattr(op_cls, "poll")
        restored += 1
    _ORIGINAL_MMR_RIG_POLLS.clear()
    return restored


@dataclass
class MMRContextInfo:
    armature: Optional[bpy.types.Object] = None
    head_bone_name: str = ""
    is_mmr_rig: bool = False
    has_legacy_emoji_rig: bool = False


def _matches_mmr_panel(attr_name: str, cls: type) -> bool:
    module_name = getattr(cls, "__module__", "") or ""
    if "MikuMikuRig" in module_name:
        return True
    cls_name = getattr(cls, "__name__", "") or ""
    bl_idname = getattr(cls, "bl_idname", "") or ""
    for candidate in (attr_name, cls_name, bl_idname):
        if candidate.startswith(_MMR_CLASS_PREFIXES):
            return True
    return False


def resolve_target_panel_category(
    context: Optional[bpy.types.Context] = None,
    dock_in_mmr_tab: Optional[bool] = None,
) -> str:
    if dock_in_mmr_tab is None:
        try:
            from . import get_addon_preferences

            prefs = get_addon_preferences(context)
            dock_in_mmr_tab = bool(getattr(prefs, "dock_in_mmr_tab", True))
        except Exception:
            dock_in_mmr_tab = True

    if not dock_in_mmr_tab:
        return "MorphRig"

    panel_base = getattr(bpy.types, "Panel", None)
    if panel_base is None:
        return "MorphRig"

    fallback_category = ""
    seen_classes: set[type] = set()
    stack = list(panel_base.__subclasses__())
    while stack:
        cls = stack.pop()
        if cls in seen_classes:
            continue
        seen_classes.add(cls)
        stack.extend(cls.__subclasses__())
        if not getattr(cls, "is_registered", False):
            continue
        if getattr(cls, "bl_space_type", "") != "VIEW_3D":
            continue
        if getattr(cls, "bl_region_type", "") != "UI":
            continue
        cls_name = getattr(cls, "__name__", "") or ""
        bl_idname = getattr(cls, "bl_idname", "") or ""
        if not (_matches_mmr_panel(cls_name, cls) or _matches_mmr_panel(bl_idname, cls)):
            continue
        category = (getattr(cls, "bl_category", "") or "").strip()
        if not category or category == "Item":
            continue
        if category == "MMR":
            return category
        if not fallback_category:
            fallback_category = category

    if fallback_category:
        return fallback_category

    for attr_name in dir(bpy.types):
        if not attr_name.startswith(_MMR_CLASS_PREFIXES):
            continue
        try:
            cls = getattr(bpy.types, attr_name, None)
        except Exception:
            continue
        if not isinstance(cls, type) or cls is panel_base:
            continue
        try:
            if not issubclass(cls, panel_base):
                continue
        except TypeError:
            continue
        if getattr(cls, "bl_space_type", "") != "VIEW_3D":
            continue
        if getattr(cls, "bl_region_type", "") != "UI":
            continue
        category = (getattr(cls, "bl_category", "") or "").strip()
        if not category or category == "Item":
            continue
        if category == "MMR":
            return category
        if not fallback_category:
            fallback_category = category

    return fallback_category or "MorphRig"


def _iter_scene_collections(root_collection: Optional[bpy.types.Collection]) -> Iterable[bpy.types.Collection]:
    if root_collection is None:
        return
    stack = [root_collection]
    seen = set()
    while stack:
        coll = stack.pop()
        if coll in seen:
            continue
        seen.add(coll)
        yield coll
        for child in getattr(coll, "children", ()):
            stack.append(child)


def _iter_layer_collections(
    layer_collection: Optional[bpy.types.LayerCollection],
) -> Iterable[bpy.types.LayerCollection]:
    if layer_collection is None:
        return
    stack = [layer_collection]
    while stack:
        lc = stack.pop()
        yield lc
        for child in getattr(lc, "children", ()):
            stack.append(child)

#   Thanks to Chinese model for recommend me to use this format for entire script. Easier to debug. Especially "getattr".
def _find_armature_for_object(obj: Optional[bpy.types.Object]) -> Optional[bpy.types.Object]:
    if obj is None:
        return None
    for mod in getattr(obj, "modifiers", ()) or ():
        if getattr(mod, "type", "") == "ARMATURE":
            mod_obj = getattr(mod, "object", None)
            if mod_obj is not None and getattr(mod_obj, "type", "") == "ARMATURE":
                return mod_obj
    parent = getattr(obj, "parent", None)
    if parent is not None and getattr(parent, "type", "") == "ARMATURE":
        return parent
    if getattr(obj, "type", "") == "ARMATURE":
        return obj
    return None


def _resolve_head_bone_name(arm_obj: bpy.types.Object) -> str:
    arm_data = getattr(arm_obj, "data", None)
    bones = getattr(arm_data, "bones", None)
    if bones is not None:
        for candidate in HEAD_BONE_PRIORITY:
            if candidate in bones:
                return candidate
    pose = getattr(arm_obj, "pose", None)
    pose_bones = getattr(pose, "bones", None)
    if pose_bones is not None:
        for candidate in HEAD_BONE_PRIORITY:
            if candidate in pose_bones:
                return candidate
    return ""


def _get_mmr_prop(arm_obj: bpy.types.Object):
    mmr_prop = getattr(arm_obj, "mmr", None)
    if mmr_prop is not None:
        return mmr_prop
    if hasattr(arm_obj, "get"):
        return arm_obj.get("mmr")
    return None


def _read_prop(prop_obj, attr: str, default=None):
    if prop_obj is None:
        return default
    val = getattr(prop_obj, attr, None)
    if val is not None:
        return val
    if hasattr(prop_obj, "get"):
        return prop_obj.get(attr, default)
    return default


def _has_rig_collection_or_id(arm_obj: bpy.types.Object) -> bool:
    arm_data = getattr(arm_obj, "data", None)
    if arm_data is None:
        return False
    if hasattr(arm_data, "get") and arm_data.get("rig_id") is not None:
        return True
    bone_colls = getattr(arm_data, "collections", None)
    if bone_colls is not None:
        for coll_name in _MMR_RIG_COLLECTION_NAMES:
            if bone_colls.get(coll_name) is not None:
                return True
    return False


def _has_generated_rigify_markers(arm_obj: bpy.types.Object) -> bool:
    if _has_rig_collection_or_id(arm_obj):
        return True
    arm_data = getattr(arm_obj, "data", None)
    bones = getattr(arm_data, "bones", None)
    if bones is not None and "c_head.x" in bones:
        return True
    return False


def _has_bool_mmr_marker(arm_obj: bpy.types.Object) -> bool:
    if not hasattr(arm_obj, "get"):
        return False
    # Real MikuMikuRig stores an IDPropertyGroup under "mmr" on raw MMD armatures; only boolean/int flags count as markers.
    raw = arm_obj.get("mmr")
    return isinstance(raw, (bool, int)) and bool(raw)


def _is_temporary_mmr_metarig(arm_obj: bpy.types.Object) -> bool:
    if arm_obj.name.startswith("MMR-"):
        return True
    mmr_prop = _get_mmr_prop(arm_obj)
    if (
        bool(_read_prop(mmr_prop, "Generate_controllers", False))
        and not arm_obj.name.startswith("RIG-")
        and not _has_rig_collection_or_id(arm_obj)
    ):
        return True
    return False


def _check_is_mmr_rig(arm_obj: Optional[bpy.types.Object]) -> bool:
    if arm_obj is None or getattr(arm_obj, "type", "") != "ARMATURE":
        return False
    if _is_temporary_mmr_metarig(arm_obj):
        return False
    if _has_generated_rigify_markers(arm_obj):
        return True
    if arm_obj.name.startswith("RIG-") and _resolve_head_bone_name(arm_obj) != "":
        return True
    mmr_prop = _get_mmr_prop(arm_obj)
    if bool(_read_prop(mmr_prop, "MMR_Arm", False)):
        return True
    if _has_bool_mmr_marker(arm_obj):
        return True
    return False

#UGH I HATE MY LIFE
def is_final_mmr_controller_rig(arm_obj: Optional[bpy.types.Object]) -> bool:
    return _check_is_mmr_rig(arm_obj)


def _find_legacy_emoji_objects(scene: Optional[bpy.types.Scene]) -> list[bpy.types.Object]:
    objs = getattr(scene, "objects", None) if scene is not None else getattr(bpy.data, "objects", ())
    if not objs:
        return []
    matches = []
    seen = set()
    if hasattr(objs, "get"):
        for name in LEGACY_EMOJI_OBJECT_NAMES:
            obj = objs.get(name)
            if obj is not None and obj not in seen:
                seen.add(obj)
                matches.append(obj)
        for obj in objs:
            if obj not in seen and getattr(obj, "name", "").startswith(LEGACY_EMOJI_OBJECT_PREFIX):
                seen.add(obj)
                matches.append(obj)
        return matches

    for obj in objs:
        name = getattr(obj, "name", "")
        if name in LEGACY_EMOJI_OBJECT_NAMES or name.startswith(LEGACY_EMOJI_OBJECT_PREFIX):
            matches.append(obj)
    return matches


def _has_legacy_emoji_object(scene: Optional[bpy.types.Scene]) -> bool:
    objs = getattr(scene, "objects", None) if scene is not None else getattr(bpy.data, "objects", ())
    if not objs:
        return False
    if hasattr(objs, "get"):
        for name in LEGACY_EMOJI_OBJECT_NAMES:
            if objs.get(name) is not None:
                return True
        if objs.get("mmr_Mouth_Rig") is not None or objs.get("mmr_Mouth_Rig.01") is not None:
            return True
    return any(getattr(obj, "name", "").startswith(LEGACY_EMOJI_OBJECT_PREFIX) for obj in objs)


def _find_legacy_emoji_collections(scene: Optional[bpy.types.Scene]) -> list[bpy.types.Collection]:
    matched = []
    for coll_name in LEGACY_EMOJI_COLLECTIONS:
        coll = bpy.data.collections.get(coll_name)
        if coll is not None:
            matched.append(coll)
    if not matched or scene is None or getattr(scene, "collection", None) is None:
        return matched
    scene_colls = set(_iter_scene_collections(scene.collection))
    in_scene = [coll for coll in matched if coll in scene_colls]
    return in_scene if in_scene else matched


def _has_legacy_emoji_bones(arm_obj: Optional[bpy.types.Object]) -> bool:
    if arm_obj is None:
        return False
    arm_data = getattr(arm_obj, "data", None)
    bones = getattr(arm_data, "bones", None)
    if bones is not None:
        for bone_name in LEGACY_EMOJI_BONES:
            if bone_name in bones:
                return True
    pose = getattr(arm_obj, "pose", None)
    pose_bones = getattr(pose, "bones", None)
    if pose_bones is not None:
        for bone_name in LEGACY_EMOJI_BONES:
            if bone_name in pose_bones:
                return True
    return False


def _find_companion_mmr_rig(
    arm_obj: bpy.types.Object,
    scene: Optional[bpy.types.Scene],
) -> Optional[bpy.types.Object]:
    objs = getattr(scene, "objects", None) if scene is not None else getattr(bpy.data, "objects", ())
    expected_rig_name = f"RIG-{arm_obj.name}"

    if objs is not None and hasattr(objs, "get"):
        cand = objs.get(expected_rig_name)
        if (
            cand is not None
            and cand != arm_obj
            and getattr(cand, "type", "") == "ARMATURE"
            and (is_final_mmr_controller_rig(cand) or _resolve_head_bone_name(cand) != "")
        ):
            return cand

    arm_candidates = [
        obj
        for obj in (objs or ())
        if getattr(obj, "type", "") == "ARMATURE" and obj != arm_obj and not obj.name.startswith("MMR-")
    ]

    for cand in arm_candidates:
        mmr_prop = getattr(cand, "mmr", None)
        if (
            mmr_prop is not None
            and getattr(mmr_prop, "mmd_Armature", None) == arm_obj
            and is_final_mmr_controller_rig(cand)
        ):
            return cand

    for cand in arm_candidates:
        if cand.name == expected_rig_name and (
            is_final_mmr_controller_rig(cand) or _resolve_head_bone_name(cand) != ""
        ):
            return cand

    pose = getattr(arm_obj, "pose", None)
    pose_bones = getattr(pose, "bones", None)
    if pose_bones is not None:
        checked_names = set()
        for head_name in HEAD_BONE_PRIORITY:
            pb = pose_bones.get(head_name)
            if pb is None:
                continue
            checked_names.add(pb.name)
            if not pb.constraints:
                continue
            for con in pb.constraints:
                target = getattr(con, "target", None)
                if target is not None and target != arm_obj and is_final_mmr_controller_rig(target):
                    return target

        for pb in pose_bones:
            if pb.name in checked_names or not pb.constraints:
                continue
            for con in pb.constraints:
                target = getattr(con, "target", None)
                if target is not None and target != arm_obj and is_final_mmr_controller_rig(target):
                    return target

    return None

#   ugh boring
def find_face_mesh_for_armature(
    arm_obj: Optional[bpy.types.Object],
    scene: Optional[bpy.types.Scene] = None,
) -> Optional[bpy.types.Object]:
    if arm_obj is None or getattr(arm_obj, "type", "") != "ARMATURE":
        return None
    if scene is None:
        scene = getattr(bpy.context, "scene", None)
    objs = getattr(scene, "objects", None) if scene is not None else getattr(bpy.data, "objects", ())

    candidate_arms: set[bpy.types.Object] = {arm_obj}
    mmd_arm = getattr(getattr(arm_obj, "mmr", None), "mmd_Armature", None)
    if mmd_arm is not None and getattr(mmd_arm, "type", "") == "ARMATURE":
        candidate_arms.add(mmd_arm)

    if arm_obj.name.startswith("RIG-") and objs is not None and hasattr(objs, "get"):
        base_name = arm_obj.name.removeprefix("RIG-")
        base_obj = objs.get(base_name)
        if base_obj is not None and getattr(base_obj, "type", "") == "ARMATURE":
            candidate_arms.add(base_obj)

    if not is_final_mmr_controller_rig(arm_obj):
        companion = _find_companion_mmr_rig(arm_obj, scene)
        if companion is not None:
            candidate_arms.add(companion)
    elif len(candidate_arms) == 1:
        for obj in objs or ():
            if getattr(obj, "type", "") != "ARMATURE" or obj == arm_obj or obj.name.startswith("MMR-"):
                continue
            pose = getattr(obj, "pose", None)
            for pb in getattr(pose, "bones", ()) or ():
                if not pb.constraints:
                    continue
                if any(getattr(con, "target", None) == arm_obj for con in pb.constraints):
                    candidate_arms.add(obj)
                    break

    best_mesh = None
    best_count = 0
    for obj in objs or ():
        if getattr(obj, "type", "") != "MESH":
            continue
        mesh_data = getattr(obj, "data", None)
        shape_keys = getattr(mesh_data, "shape_keys", None) if mesh_data is not None else None
        key_blocks = getattr(shape_keys, "key_blocks", None) if shape_keys is not None else None
        key_count = len(key_blocks) if key_blocks is not None else 0
        if key_count <= 1:
            continue

        linked = getattr(obj, "parent", None) in candidate_arms
        if not linked:
            for mod in getattr(obj, "modifiers", ()) or ():
                if getattr(mod, "type", "") == "ARMATURE" and getattr(mod, "object", None) in candidate_arms:
                    linked = True
                    break

        if linked and key_count > best_count:
            best_mesh = obj
            best_count = key_count

    return best_mesh


_mmr_info_cache: dict = {}
_legacy_hidden_cache: dict = {}


def invalidate_mmr_cache() -> None:
    _mmr_info_cache.clear()
    _legacy_hidden_cache.clear()


def _is_obj_alive(obj) -> bool:
    if obj is None:
        return False
    try:
        obj.name
    except ReferenceError:
        return False
    return True


def detect_mmr_rig_info(mesh_obj: Optional[bpy.types.Object]) -> MMRContextInfo:
    scene = getattr(bpy.context, "scene", None)
    scene_name = scene.name if scene is not None else ""
    obj_count = len(scene.objects) if scene is not None else 0
    arm_names = tuple(a.name for a in bpy.data.armatures)
    mesh_name = mesh_obj.name if _is_obj_alive(mesh_obj) else ""
    cache_key = (mesh_name, scene_name, obj_count, arm_names)

    cached = _mmr_info_cache.get(cache_key)
    if cached is not None and (cached.armature is None or _is_obj_alive(cached.armature)):
        return cached

    info = _detect_mmr_rig_info_uncached(mesh_obj, scene)
    if len(_mmr_info_cache) > 64:
        _mmr_info_cache.clear()
    _mmr_info_cache[cache_key] = info
    return info


def _detect_mmr_rig_info_uncached(
    mesh_obj: Optional[bpy.types.Object],
    scene,
) -> MMRContextInfo:
    arm_obj = _find_armature_for_object(mesh_obj)
    if arm_obj is None:
        has_emoji = _has_legacy_emoji_object(scene) or bool(_find_legacy_emoji_collections(scene))
        return MMRContextInfo(
            armature=None,
            head_bone_name="",
            is_mmr_rig=False,
            has_legacy_emoji_rig=has_emoji,
        )

    prefer_companion = not (
        arm_obj.name.startswith("RIG-") or _has_generated_rigify_markers(arm_obj)
    )
    if prefer_companion:
        companion = _find_companion_mmr_rig(arm_obj, scene)
        if companion is not None:
            head_bone_name = _resolve_head_bone_name(companion) or _resolve_head_bone_name(arm_obj)
            has_emoji = (
                _has_legacy_emoji_bones(companion)
                or _has_legacy_emoji_bones(arm_obj)
                or _has_legacy_emoji_object(scene)
                or bool(_find_legacy_emoji_collections(scene))
            )
            return MMRContextInfo(
                armature=companion,
                head_bone_name=head_bone_name,
                is_mmr_rig=True,
                has_legacy_emoji_rig=has_emoji,
            )

    is_mmr_rig = is_final_mmr_controller_rig(arm_obj)

    head_bone_name = _resolve_head_bone_name(arm_obj)
    has_emoji = (
        _has_legacy_emoji_bones(arm_obj)
        or _has_legacy_emoji_object(scene)
        or bool(_find_legacy_emoji_collections(scene))
    )
    return MMRContextInfo(
        armature=arm_obj,
        head_bone_name=head_bone_name,
        is_mmr_rig=is_mmr_rig,
        has_legacy_emoji_rig=has_emoji,
    )


def _resolve_target_armature(
    context: Optional[bpy.types.Context],
    armature_obj: Optional[bpy.types.Object],
) -> Optional[bpy.types.Object]:
    if armature_obj is not None:
        return armature_obj
    if context is None:
        return None
    scene = getattr(context, "scene", None)
    morphrig_props = getattr(scene, "morphrig", None) if scene is not None else None
    target_mesh = getattr(morphrig_props, "target_mesh", None) if morphrig_props is not None else None
    if target_mesh is not None:
        info = detect_mmr_rig_info(target_mesh)
        if info.armature is not None:
            return info.armature
    active_obj = getattr(context, "active_object", None)
    if active_obj is not None:
        info = detect_mmr_rig_info(active_obj)
        if info.armature is not None:
            return info.armature
    if scene is not None:
        for obj in getattr(scene, "objects", ()):
            if getattr(obj, "type", "") == "ARMATURE" and _has_legacy_emoji_bones(obj):
                return obj
    return None

#   Gotta ask AI to write the next shit till end.
def is_legacy_emoji_rig_hidden(
    context: Optional[bpy.types.Context],
    armature_obj: Optional[bpy.types.Object] = None,
) -> bool:
    scene = getattr(context, "scene", None) if context is not None else getattr(bpy.context, "scene", None)
    arm_name = armature_obj.name if _is_obj_alive(armature_obj) else ""
    active_obj = getattr(context, "active_object", None) if context is not None else None
    active_name = active_obj.name if _is_obj_alive(active_obj) else ""
    settings = getattr(scene, "morphrig", None) if scene is not None else None
    tmesh = getattr(settings, "target_mesh", None) if settings is not None else None
    tmesh_name = tmesh.name if _is_obj_alive(tmesh) else ""
    cache_key = (
        arm_name,
        tmesh_name,
        active_name,
        scene.name if scene is not None else "",
        len(scene.objects) if scene is not None else 0,
        tuple(a.name for a in bpy.data.armatures),
    )
    cached = _legacy_hidden_cache.get(cache_key)
    if cached is not None:
        return cached

    arm_obj = _resolve_target_armature(context, armature_obj)

    states: list[bool] = []
    if arm_obj is not None and getattr(arm_obj, "data", None) is not None:
        bones = getattr(arm_obj.data, "bones", None)
        if bones is not None:
            for bone_name in LEGACY_EMOJI_BONES:
                bone = bones.get(bone_name)
                if bone is not None:
                    states.append(bool(getattr(bone, "hide", False)))

    for obj in _find_legacy_emoji_objects(scene):
        hidden = bool(getattr(obj, "hide_viewport", False))
        with suppress(Exception):
            hidden = hidden or bool(obj.hide_get())
        states.append(hidden)

    view_layer = getattr(context, "view_layer", None) if context is not None else None
    layer_lookup = {}
    if view_layer is not None:
        for lc in _iter_layer_collections(getattr(view_layer, "layer_collection", None)):
            if getattr(lc, "collection", None) is not None:
                layer_lookup[lc.collection.name] = lc

    for coll in _find_legacy_emoji_collections(scene):
        coll_hidden = bool(getattr(coll, "hide_viewport", False))
        lc = layer_lookup.get(coll.name)
        if lc is not None:
            coll_hidden = coll_hidden or bool(getattr(lc, "hide_viewport", False))
        states.append(coll_hidden)

    result = False if not states else all(states)
    if len(_legacy_hidden_cache) > 64:
        _legacy_hidden_cache.clear()
    _legacy_hidden_cache[cache_key] = result
    return result


def toggle_mmr_emoji_rig(
    context: Optional[bpy.types.Context],
    armature_obj: Optional[bpy.types.Object] = None,
    hide: Optional[bool] = None,
) -> bool:
    scene = getattr(context, "scene", None) if context is not None else getattr(bpy.context, "scene", None)
    arm_obj = _resolve_target_armature(context, armature_obj)

    if hide is None:
        hide = not is_legacy_emoji_rig_hidden(context, arm_obj)
    target_hide = bool(hide)

    if arm_obj is not None and getattr(arm_obj, "data", None) is not None:
        bones = getattr(arm_obj.data, "bones", None)
        if bones is not None:
            for bone_name in LEGACY_EMOJI_BONES:
                bone = bones.get(bone_name)
                if bone is not None:
                    bone.hide = target_hide
        edit_bones = getattr(arm_obj.data, "edit_bones", None)
        if edit_bones is not None and getattr(arm_obj, "mode", "") == "EDIT":
            for bone_name in LEGACY_EMOJI_BONES:
                ebone = edit_bones.get(bone_name)
                if ebone is not None:
                    ebone.hide = target_hide

    for obj in _find_legacy_emoji_objects(scene):
        obj.hide_viewport = target_hide
        with suppress(Exception):
            obj.hide_set(target_hide)

    view_layer = getattr(context, "view_layer", None) if context is not None else None
    layer_lookup = {}
    if view_layer is not None:
        for lc in _iter_layer_collections(getattr(view_layer, "layer_collection", None)):
            if getattr(lc, "collection", None) is not None:
                layer_lookup[lc.collection.name] = lc

    for coll in _find_legacy_emoji_collections(scene):
        coll.hide_viewport = target_hide
        lc = layer_lookup.get(coll.name)
        if lc is not None:
            lc.hide_viewport = target_hide

    invalidate_mmr_cache()
    return target_hide
