# SPDX-License-Identifier: GPL-3.0-or-later

import time
from types import SimpleNamespace
import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

bl_info = {
    "name": "MorphRig",
    "author": "RyuuRead",
    "version": (1, 2, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > MikuMikuRig / MorphRig",
    "description": "3D Viewport Facial Board UI generator and MikuMikuRig companion",
    "category": "Rigging",
}

_syncing_kuchisync = False
_syncing_follow_head_rot = False
_last_scene_sig = None
_pending_auto_merge = False
_pending_m2_sync = False
_pending_m2_sync_boards: set[str] = set()
_pending_m2_action_boards: set[str] = set()
_pending_m2_action_frames: dict[str, set[float]] = {}
_m2_sync_deadline = 0.0
_cached_m2_names: set[str] = set()
_cached_m2_counts = None


def get_addon_preferences(context=None):
    ctx = context if context is not None else getattr(bpy, "context", None)
    prefs = getattr(ctx, "preferences", None) if ctx is not None else None
    addons = getattr(prefs, "addons", None) if prefs is not None else None
    if addons is not None:
        addon_id = __package__ or "morphrig"
        entry = addons.get(addon_id)
        if entry is not None and getattr(entry, "preferences", None) is not None:
            return entry.preferences
    return SimpleNamespace(
        dock_in_mmr_tab=True,
        default_board_scale=1.0,
        default_track_height=0.12,
    )


def _on_dock_in_mmr_tab_updated(self, context):
    from . import ui_panel

    ui_panel.refresh_panel_category(context)


def _poll_target_mesh(self, obj):
    return (
        obj is not None
        and obj.type == "MESH"
        and obj.data is not None
        and obj.data.shape_keys is not None
    )


def _on_kuchisync_passthrough_updated(self, context):
    global _syncing_kuchisync
    if _syncing_kuchisync:
        return
    _syncing_kuchisync = True
    try:
        from . import rig_builder

        board = rig_builder.find_board_for_mesh(context, self.target_mesh)
        if board is not None:
            rig_builder.set_kuchisync_passthrough(
                board,
                self.target_mesh,
                self.kuchisync_passthrough,
            )
    finally:
        _syncing_kuchisync = False


def _on_follow_head_rotation_updated(self, context):
    global _syncing_follow_head_rot
    if _syncing_follow_head_rot:
        return
    _syncing_follow_head_rot = True
    try:
        from . import rig_builder

        boards = rig_builder.find_boards_for_mesh(context, self.target_mesh)
        if not boards:
            board = rig_builder.find_board_for_mesh(context, self.target_mesh)
            boards = [board] if board is not None else []
        for board in boards:
            rig_builder.set_follow_head_rotation(board, self.follow_head_rotation)
    finally:
        _syncing_follow_head_rot = False


def _on_sync_mode2_updated(self, context):
    from . import rig_builder

    # Reset sync baseline so enabling starts from current pose with zero jump.
    rig_builder.clear_mode2_sync_cache()


class MorphRigPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__ or "morphrig"

    dock_in_mmr_tab: BoolProperty(
        name="Dock in MikuMikuRig Tab",
        description="Place MorphRig panel inside the MikuMikuRig N-Panel tab when detected",
        default=True,
        update=_on_dock_in_mmr_tab_updated,
    )
    default_board_scale: FloatProperty(
        name="Default Board Scale",
        description="Default scale multiplier for newly generated facial boards",
        default=1.0,
        min=0.2,
        max=5.0,
    )
    default_track_height: FloatProperty(
        name="Default Track Height",
        description="Default vertical travel length of fader sliders",
        default=0.12,
        min=0.04,
        max=0.5,
        unit="LENGTH",
    )

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "dock_in_mmr_tab")
        layout.prop(self, "default_board_scale")
        layout.prop(self, "default_track_height")


class MorphRigMappingItem(bpy.types.PropertyGroup):
    shape_key_name: StringProperty(name="Shape Key")
    display_label: StringProperty(name="Display Label")
    row_category: StringProperty(name="Row Category")
    side: StringProperty(name="Side")
    enabled: BoolProperty(name="Enabled", default=True)
    priority: IntProperty(name="Priority", default=100)


class MorphRigSettings(bpy.types.PropertyGroup):
    target_mesh: PointerProperty(
        name="Target Face Mesh",
        description="Mesh object containing facial shape keys",
        type=bpy.types.Object,
        poll=_poll_target_mesh,
    )
    board_mode: EnumProperty(
        name="Board Mode",
        description="Choose between the Default dual-mode facial rig and the Legacy classic slider board",
        items=(
            ("MODE_2", "Default", "Generate a compact 2D joystick board beside the head plus on-face controllers attached to the head bone"),
            ("MODE_1", "Legacy", "Generate the classic horizontal fader facial board (with optional separate mouth joystick)"),
        ),
        default="MODE_2",
    )
    merge_into_mmr_rig: BoolProperty(
        name="Merge into MMR rig",
        description="Embed facial board controls directly inside the detected MikuMikuRig armature for unified Pose Mode editing",
        default=True,
    )
    follow_head_bone: BoolProperty(
        name="Follow Head Bone",
        description="Parent the facial board to the detected MikuMikuRig head control bone",
        default=True,
    )
    follow_head_rotation: FloatProperty(
        name="Follow Head Rotation",
        description="Intensity of following head bone rotation (0.0 = upright, 1.0 = full follow)",
        default=1.0,
        min=0.0,
        max=1.0,
        subtype="FACTOR",
        update=_on_follow_head_rotation_updated,
    )
    include_emotes_row: BoolProperty(
        name="Include Emotes Row",
        description="Include eye symbol and expression effect sliders on the board",
        default=True,
    )
    include_unmapped_keys: BoolProperty(
        name="Include Unmapped Keys",
        description="Include unrecognized shape keys in an Extra row",
        default=False,
    )
    separate_mouth_board: BoolProperty(
        name="Separate mouth board",
        description="Generate Lips and Vowels on a separate Mouth facial board armature",
        default=True,
    )
    board_scale: FloatProperty(
        name="Board Scale",
        description="Scale multiplier for the generated facial board",
        default=1.0,
        min=0.2,
        max=3.0,
    )
    track_height: FloatProperty(
        name="Track Height",
        description="Vertical travel length of each fader slider",
        default=0.12,
        min=0.04,
        max=0.5,
        unit="LENGTH",
    )
    kuchisync_passthrough: BoolProperty(
        name="KuchiSync Passthrough",
        description="Release vowel shape key drivers so KuchiSync can write lip-sync keyframes directly",
        default=False,
        update=_on_kuchisync_passthrough_updated,
    )
    sync_mode2_live: BoolProperty(
        name="Live Pose Sync (On-Face <-> Board)",
        description="Mirror pose-bone edits live between on-face controllers and the external board in Mode 2 while playback is paused",
        default=True,
        update=_on_sync_mode2_updated,
    )
    sync_mode2_controls: BoolProperty(
        name="Sync Keyframes (On-Face <-> Board)",
        description="Propagate keyframes between on-face controllers and the external board in Mode 2",
        default=False,
        update=_on_sync_mode2_updated,
    )
    show_preview_list: BoolProperty(
        name="Show Preview List",
        description="Expand the scanned shape key mapping list",
        default=False,
    )
    scanned_items: CollectionProperty(
        name="Scanned Shape Keys",
        type=MorphRigMappingItem,
    )
    active_scanned_index: IntProperty(
        name="Active Scanned Index",
        default=0,
    )
    last_scanned_mesh: StringProperty(
        name="Last Scanned Mesh",
        default="",
    )


_CLASSES = (
    MorphRigPreferences,
    MorphRigMappingItem,
    MorphRigSettings,
)


def _deferred_refresh_panel_category():
    from . import mmr_bridge, ui_panel

    mmr_bridge.install_mmr_rig_poll_guard()
    ui_panel.refresh_panel_category()
    return None


def _compute_scene_sig(scene):
    return (len(scene.objects), tuple(a.name for a in bpy.data.armatures))


def _refresh_m2_board_cache(scene) -> set[str]:
    global _cached_m2_names, _cached_m2_counts
    counts = _compute_scene_sig(scene)
    if _cached_m2_counts != counts:
        _cached_m2_names = {
            obj.name
            for obj in scene.objects
            if obj.type == "ARMATURE" and obj.get("morphrig_board_mode") == "MODE_2"
        }
        _cached_m2_counts = counts
    return _cached_m2_names


def _invalidate_init_caches() -> None:
    global _last_scene_sig, _pending_auto_merge, _pending_m2_sync, _m2_sync_deadline
    global _cached_m2_names, _cached_m2_counts
    _last_scene_sig = None
    _pending_auto_merge = False
    _pending_m2_sync = False
    _pending_m2_sync_boards.clear()
    _pending_m2_action_boards.clear()
    _pending_m2_action_frames.clear()
    _m2_sync_deadline = 0.0
    _cached_m2_names = set()
    _cached_m2_counts = None


def _collect_dirty_m2_boards(
    scene,
    depsgraph,
    m2_names: set[str],
    key_on: bool,
) -> tuple[set[str], set[str]]:
    dirty_boards: set[str] = set()
    dirty_action_names: set[str] = set()
    action_dirty_boards: set[str] = set()
    for upd in depsgraph.updates:
        uid = getattr(upd, "id", None)
        uname = getattr(uid, "name", "")
        if uname in m2_names:
            dirty_boards.add(uname)
        elif key_on and isinstance(uid, bpy.types.Action) and uname:
            dirty_action_names.add(uname)
    if dirty_action_names:
        for bname in m2_names:
            bobj = scene.objects.get(bname)
            b_anim = getattr(bobj, "animation_data", None) if bobj is not None else None
            b_action = getattr(b_anim, "action", None) if b_anim is not None else None
            if b_action is not None and b_action.name in dirty_action_names:
                dirty_boards.add(bname)
                action_dirty_boards.add(bname)
    return dirty_boards, action_dirty_boards


def _deferred_sync_mode2():
    global _pending_m2_sync
    remaining = _m2_sync_deadline - time.monotonic()
    if remaining > 0.005:
        return remaining
    boards_to_sync = set(_pending_m2_sync_boards)
    action_boards = set(_pending_m2_action_boards)
    action_frames = {k: set(v) for k, v in _pending_m2_action_frames.items()}
    _pending_m2_sync_boards.clear()
    _pending_m2_action_boards.clear()
    _pending_m2_action_frames.clear()
    _pending_m2_sync = False
    ctx = getattr(bpy, "context", None)
    scene = getattr(ctx, "scene", None) if ctx is not None else None
    if scene is not None and boards_to_sync:
        from . import rig_builder

        rig_builder.sync_mode2_controls(
            scene,
            target_boards=boards_to_sync,
            action_dirty_boards=action_boards,
            action_dirty_frames=action_frames,
        )
    return None


def _deferred_auto_merge_into_mmr():
    global _last_scene_sig, _pending_auto_merge, _cached_m2_counts
    try:
        ctx = getattr(bpy, "context", None)
        scene = getattr(ctx, "scene", None) if ctx is not None else None
        settings = getattr(scene, "morphrig", None) if scene is not None else None
        if settings is not None and settings.merge_into_mmr_rig:
            from . import rig_builder

            rig_builder.merge_standalone_boards_into_mmr(ctx)
            _last_scene_sig = _compute_scene_sig(scene)
            _cached_m2_counts = None
    finally:
        _pending_auto_merge = False
    return None


def _deferred_seed_m2_snapshots():
    ctx = getattr(bpy, "context", None)
    scene = getattr(ctx, "scene", None) if ctx is not None else None
    if scene is not None:
        from . import rig_builder

        rig_builder.seed_mode2_action_snapshots(scene)
    return None


@bpy.app.handlers.persistent
def _on_load_post(_dummy=None):
    if hasattr(bpy.app, "timers") and bpy.app.timers.is_registered(_deferred_sync_mode2):
        bpy.app.timers.unregister(_deferred_sync_mode2)
    _invalidate_init_caches()
    from . import mmr_bridge, semantic_mapper, ui_panel

    mmr_bridge.invalidate_mmr_cache()
    semantic_mapper.invalidate_active_shape_key_cache()
    ui_panel.invalidate_ui_board_cache()
    import sys

    rb = sys.modules.get(f"{__package__}.rig_builder")
    if rb is not None:
        rb.invalidate_board_cache()
        rb.clear_mode2_sync_cache()
    if not bpy.app.background and hasattr(bpy.app, "timers"):
        if not bpy.app.timers.is_registered(_deferred_seed_m2_snapshots):
            bpy.app.timers.register(_deferred_seed_m2_snapshots, first_interval=0.05)


@bpy.app.handlers.persistent
def _on_depsgraph_update_post(scene, depsgraph=None):
    global _last_scene_sig, _pending_auto_merge, _pending_m2_sync, _m2_sync_deadline
    if scene is None:
        return

    settings = getattr(scene, "morphrig", None)
    sig = _compute_scene_sig(scene)
    counts_changed = sig != _last_scene_sig
    m2_names = _refresh_m2_board_cache(scene) if (counts_changed or _cached_m2_counts is None) else _cached_m2_names

    # Debounce live GUI sync via timer to avoid a second depsgraph eval per drag tick.
    if m2_names:
        live_on = bool(getattr(settings, "sync_mode2_live", True)) if settings is not None else True
        key_on = bool(getattr(settings, "sync_mode2_controls", False)) if settings is not None else False
        if live_on or key_on:
            screen = getattr(getattr(bpy, "context", None), "screen", None)
            if screen is None or not bool(getattr(screen, "is_animation_playing", False)):
                if depsgraph is None or bpy.app.background:
                    from . import rig_builder

                    rig_builder.sync_mode2_controls(scene)
                else:
                    dirty_boards, action_dirty = _collect_dirty_m2_boards(
                        scene,
                        depsgraph,
                        m2_names,
                        key_on,
                    )
                    if action_dirty:
                        cur_f = float(getattr(scene, "frame_current", 1))
                        _pending_m2_action_boards.update(action_dirty)
                        for bname in action_dirty:
                            _pending_m2_action_frames.setdefault(bname, set()).add(cur_f)
                    if dirty_boards:
                        _pending_m2_sync_boards.update(dirty_boards)
                        if action_dirty:
                            _m2_sync_deadline = time.monotonic()
                        elif not _pending_m2_action_frames:
                            _m2_sync_deadline = time.monotonic() + 0.05
                        if not _pending_m2_sync and hasattr(bpy.app, "timers"):
                            _pending_m2_sync = True
                            interval = 0.0 if _pending_m2_action_frames else 0.05
                            if not bpy.app.timers.is_registered(_deferred_sync_mode2):
                                bpy.app.timers.register(_deferred_sync_mode2, first_interval=interval)

    if not counts_changed:
        return
    _last_scene_sig = sig

    if settings is None or not settings.merge_into_mmr_rig:
        return

    has_standalone = False
    has_candidate_rig = False
    for obj in scene.objects:
        if obj.type != "ARMATURE":
            continue
        if obj.get("morphrig_target_mesh"):
            if not obj.get("morphrig_embedded"):
                has_standalone = True
        elif not obj.name.startswith("MMR-"):
            has_candidate_rig = True
        if has_standalone and has_candidate_rig:
            break

    if has_standalone and has_candidate_rig and not _pending_auto_merge:
        if hasattr(bpy.app, "timers"):
            _pending_auto_merge = True
            if not bpy.app.timers.is_registered(_deferred_auto_merge_into_mmr):
                bpy.app.timers.register(_deferred_auto_merge_into_mmr, first_interval=0.15)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.morphrig = PointerProperty(type=MorphRigSettings)

    from . import mmr_bridge, ui_panel

    ui_panel.register_ui()
    mmr_bridge.install_mmr_rig_poll_guard()
    if hasattr(bpy.app, "timers") and not bpy.app.timers.is_registered(_deferred_refresh_panel_category):
        bpy.app.timers.register(_deferred_refresh_panel_category, first_interval=0.5)
    if not bpy.app.background and hasattr(bpy.app, "timers"):
        if not bpy.app.timers.is_registered(_deferred_seed_m2_snapshots):
            bpy.app.timers.register(_deferred_seed_m2_snapshots, first_interval=0.05)
    if _on_depsgraph_update_post not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update_post)
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)


def unregister():
    global _last_scene_sig, _pending_auto_merge
    if hasattr(bpy.app, "timers"):
        if bpy.app.timers.is_registered(_deferred_refresh_panel_category):
            bpy.app.timers.unregister(_deferred_refresh_panel_category)
        if bpy.app.timers.is_registered(_deferred_auto_merge_into_mmr):
            bpy.app.timers.unregister(_deferred_auto_merge_into_mmr)
        if bpy.app.timers.is_registered(_deferred_sync_mode2):
            bpy.app.timers.unregister(_deferred_sync_mode2)
        if bpy.app.timers.is_registered(_deferred_seed_m2_snapshots):
            bpy.app.timers.unregister(_deferred_seed_m2_snapshots)
    if _on_depsgraph_update_post in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update_post)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    _invalidate_init_caches()

    from . import mmr_bridge, ui_panel

    mmr_bridge.uninstall_mmr_rig_poll_guard()
    ui_panel.unregister_ui()
    if hasattr(bpy.types.Scene, "morphrig"):
        del bpy.types.Scene.morphrig
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
