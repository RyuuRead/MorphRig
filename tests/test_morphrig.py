# SPDX-License-Identifier: GPL-3.0-or-later
# Simple Test is made by AI Agent. targeting headless blender test (4.4.3 Goo Engine, Latest 4.5 LTS, and Latest 5.2 LTS)

import ast
import json
import os
import sys
import time

import bpy

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

REALISTIC_SHAPE_KEYS = [
    "Basis",
    "---眉---",
    "にこり",
    "怒り右",
    "怒り左",
    "困る2右",
    "まばたき",
    "ｳｨﾝｸ２右",
    "ウィンク2",
    "ｷﾘｯ",
    "にやり３",
    "口横缩げ",
    "あ２",
    "い１",
    "う",
    "え",
    "お",
    "星目 ",
    "はぁと",
    "脸红",
    "！",
    "custom_extra_morph",
]


def _ensure_object_mode():
    active = bpy.context.view_layer.objects.active
    if active is not None and active.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


def _unregister_auto_merge_timer():
    morphrig_mod = sys.modules.get("morphrig")
    if morphrig_mod is None:
        return
    if (
        hasattr(bpy.app, "timers")
        and hasattr(morphrig_mod, "_deferred_auto_merge_into_mmr")
        and bpy.app.timers.is_registered(morphrig_mod._deferred_auto_merge_into_mmr)
    ):
        bpy.app.timers.unregister(morphrig_mod._deferred_auto_merge_into_mmr)


def _reset_scene():
    _ensure_object_mode()
    _unregister_auto_merge_timer()
    morphrig_mod = sys.modules.get("morphrig")
    if morphrig_mod is not None:
        morphrig_mod._last_scene_sig = None
        morphrig_mod._pending_auto_merge = False

    scene = bpy.context.scene
    if hasattr(scene, "morphrig"):
        settings = scene.morphrig
        settings.target_mesh = None
        settings.merge_into_mmr_rig = True
        settings.follow_head_bone = True
        settings.include_emotes_row = True
        settings.include_unmapped_keys = False
        settings.separate_mouth_board = True
        settings.board_scale = 1.0
        settings.track_height = 0.12
        settings.kuchisync_passthrough = False
        settings.show_preview_list = False
        settings.scanned_items.clear()
        settings.active_scanned_index = 0
        settings.last_scanned_mesh = ""

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for arm in list(bpy.data.armatures):
        bpy.data.armatures.remove(arm)
    for mesh in list(bpy.data.meshes):
        bpy.data.meshes.remove(mesh)
    for curve in list(bpy.data.curves):
        bpy.data.curves.remove(curve)
    for action in list(bpy.data.actions):
        bpy.data.actions.remove(action)
    for coll in list(bpy.data.collections):
        bpy.data.collections.remove(coll)
    for mat_name in ("MorphRig_Label_Mat", "MorphRig_Mouth_Label_Mat"):
        mat = bpy.data.materials.get(mat_name)
        if mat is not None and mat.users == 0:
            bpy.data.materials.remove(mat)


def _create_test_character_mesh(name="Keqing_Face", shape_keys=None):
    if shape_keys is None:
        shape_keys = REALISTIC_SHAPE_KEYS
    mesh_data = bpy.data.meshes.new(name)
    verts = [(0.0, 0.0, 1.4), (0.15, 0.0, 1.4), (0.0, 0.0, 1.65)]
    mesh_data.from_pydata(verts, [], [(0, 1, 2)])
    mesh_data.update()

    mesh_obj = bpy.data.objects.new(name, mesh_data)
    bpy.context.scene.collection.objects.link(mesh_obj)

    for key_name in shape_keys:
        sk = mesh_obj.shape_key_add(name=key_name, from_mix=False)
        if key_name != "Basis":
            sk.data[2].co.z += 0.01

    return mesh_obj


def _create_armature(name, bones):
    arm_data = bpy.data.armatures.new(name)
    arm_obj = bpy.data.objects.new(name, arm_data)
    bpy.context.scene.collection.objects.link(arm_obj)

    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")
    for bone_name, head, tail in bones:
        eb = arm_data.edit_bones.new(bone_name)
        eb.head = head
        eb.tail = tail
    bpy.ops.object.mode_set(mode="OBJECT")
    return arm_obj


def test_startup_and_mmr_bridge_fallback():
    t0 = time.perf_counter()
    import morphrig
    morphrig.register()
    elapsed = time.perf_counter() - t0
    print(f"[Stage 1] Startup import + register: {elapsed * 1000.0:.2f} ms")

    assert elapsed < 0.1, f"Startup registration too slow: {elapsed:.4f}s"
    for heavy_mod in ("morphrig.rig_builder", "morphrig.widget_factory", "morphrig.semantic_mapper"):
        assert heavy_mod not in sys.modules, f"Heavy module imported at startup: {heavy_mod}"
    if hasattr(bpy.app, "timers"):
        assert bpy.app.timers.is_registered(morphrig._deferred_refresh_panel_category)
        assert morphrig._deferred_refresh_panel_category() is None

    from morphrig import mmr_bridge, ui_panel

    _reset_scene()

    standalone_cat = mmr_bridge.resolve_target_panel_category(bpy.context)
    assert standalone_cat == "MorphRig", f"Expected MorphRig, got {standalone_cat}"

    plain_mesh = _create_test_character_mesh("PlainMesh", ["Basis", "まばたき"])
    plain_info = mmr_bridge.detect_mmr_rig_info(plain_mesh)
    assert plain_info.armature is None
    assert plain_info.head_bone_name == ""
    assert plain_info.is_mmr_rig is False
    assert plain_info.has_legacy_emoji_rig is False

    class SCENE_PT_MMR_Rig_0(bpy.types.Panel):
        bl_label = "Mock MMR Panel"
        bl_idname = "SCENE_PT_MMR_Rig_0"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "MMR"

        def draw(self, context):
            self.layout.label(text="Mock MMR")

    bpy.utils.register_class(SCENE_PT_MMR_Rig_0)
    try:
        docked_cat = mmr_bridge.resolve_target_panel_category(bpy.context, dock_in_mmr_tab=True)
        assert docked_cat == "MMR", f"Expected MMR, got {docked_cat}"

        undocked_cat = mmr_bridge.resolve_target_panel_category(bpy.context, dock_in_mmr_tab=False)
        assert undocked_cat == "MorphRig", f"Expected MorphRig when undocked, got {undocked_cat}"

        ui_panel.refresh_panel_category(bpy.context)
        assert ui_panel.MORPHRIG_PT_main_panel.bl_category == "MMR"
    finally:
        bpy.utils.unregister_class(SCENE_PT_MMR_Rig_0)

    ui_panel.refresh_panel_category(bpy.context)
    assert ui_panel.MORPHRIG_PT_main_panel.bl_category == "MorphRig"

    mmr_arm = _create_armature(
        "Mock_MMR_Arm",
        [
            ("c_head.x", (0.0, 0.0, 1.4), (0.0, 0.0, 1.6)),
            ("qws_F1", (0.2, 0.0, 1.4), (0.2, 0.0, 1.5)),
        ],
    )
    mod = plain_mesh.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = mmr_arm

    mmr_info = mmr_bridge.detect_mmr_rig_info(plain_mesh)
    assert mmr_info.armature == mmr_arm
    assert mmr_info.head_bone_name == "c_head.x"
    assert mmr_info.is_mmr_rig is True
    assert mmr_info.has_legacy_emoji_rig is True

    hidden = mmr_bridge.toggle_mmr_emoji_rig(bpy.context, mmr_arm, hide=True)
    assert hidden is True
    assert mmr_bridge.is_legacy_emoji_rig_hidden(bpy.context, mmr_arm) is True

    shown = mmr_bridge.toggle_mmr_emoji_rig(bpy.context, mmr_arm, hide=False)
    assert shown is False
    assert mmr_bridge.is_legacy_emoji_rig_hidden(bpy.context, mmr_arm) is False

    bpy.context.scene.morphrig.target_mesh = plain_mesh
    assert bpy.ops.morphrig.toggle_legacy_mmr_emoji() == {"FINISHED"}
    assert mmr_bridge.is_legacy_emoji_rig_hidden(bpy.context, mmr_arm) is True
    assert bpy.ops.morphrig.toggle_legacy_mmr_emoji() == {"FINISHED"}
    assert mmr_bridge.is_legacy_emoji_rig_hidden(bpy.context, mmr_arm) is False

    meta_fake = _create_armature("Temp_MetaRig", [("c_head.x", (0.0, 0.0, 1.4), (0.0, 0.0, 1.6))])
    meta_fake["mmr"] = {"Generate_controllers": 1, "MMR_Arm": 1}
    assert mmr_bridge.is_final_mmr_controller_rig(meta_fake) is False

    class OBJECT_OT_mmr_rig(bpy.types.Operator):
        bl_idname = "object.mmr_rig"
        bl_label = "Build a controller"

        @classmethod
        def poll(cls, context):
            obj = getattr(getattr(context, "view_layer", None), "objects", None)
            active = getattr(obj, "active", None) if obj is not None else getattr(context, "active_object", None)
            return active is not None and active.type == "ARMATURE"

        def execute(self, context):
            return {"FINISHED"}

    bpy.utils.register_class(OBJECT_OT_mmr_rig)
    try:
        assert mmr_bridge.install_mmr_rig_poll_guard() == 1
        board_stub = _create_armature("MorphRig_Board_GuardTest", [("Board_Root", (0.0, 0.0, 0.0), (0.0, 0.0, 0.1))])
        bpy.context.view_layer.objects.active = board_stub
        assert bpy.ops.object.mmr_rig.poll() is False

        embedded_stub = _create_armature("RIG-GuardEmbedded", [("head", (0.0, 0.0, 1.4), (0.0, 0.0, 1.6))])
        embedded_stub["morphrig_target_mesh"] = "PlainMesh"
        bpy.context.view_layer.objects.active = embedded_stub
        assert bpy.ops.object.mmr_rig.poll() is False

        raw_mmd = _create_armature("Guard_MMD_Arm", [("頭", (0.0, 0.0, 1.4), (0.0, 0.0, 1.6))])
        bpy.context.view_layer.objects.active = raw_mmd
        assert bpy.ops.object.mmr_rig.poll() is True

        assert mmr_bridge.uninstall_mmr_rig_poll_guard() == 1
        bpy.context.view_layer.objects.active = board_stub
        assert bpy.ops.object.mmr_rig.poll() is True
    finally:
        mmr_bridge.uninstall_mmr_rig_poll_guard()
        bpy.utils.unregister_class(OBJECT_OT_mmr_rig)
        mmr_bridge.install_mmr_rig_poll_guard()

    print("[Stage 1] PASS: startup speed, MMR bridge fallback, mock MMR panel/rig, legacy toggle")


def test_multilingual_semantic_mapper():
    from morphrig import semantic_mapper

    _reset_scene()
    mesh_obj = _create_test_character_mesh("MapperTest", REALISTIC_SHAPE_KEYS)

    assert semantic_mapper.normalize_shape_key_name("ｳｨﾝｸ２右") == "ウィンク2右"
    assert semantic_mapper.normalize_shape_key_name("ｷﾘｯ") == "キリッ"
    assert semantic_mapper.normalize_shape_key_name("星目 ") == "星目"
    assert semantic_mapper.is_ignored_shape_key(0, "Basis") is True
    assert semantic_mapper.is_ignored_shape_key(1, "---眉---") is True

    slots_default = semantic_mapper.scan_mesh_shape_keys(
        mesh_obj,
        include_emotes=True,
        include_unmapped=False,
    )
    slot_by_key = {s.shape_key_name: s for s in slots_default}

    assert "Basis" not in slot_by_key
    assert "---眉---" not in slot_by_key
    assert "custom_extra_morph" not in slot_by_key

    assert slot_by_key["にこり"].row == "Eyebrows"
    assert slot_by_key["怒り右"].row == "Eyebrows" and slot_by_key["怒り右"].side == "R"
    assert slot_by_key["怒り左"].row == "Eyebrows" and slot_by_key["怒り左"].side == "L"
    assert slot_by_key["困る2右"].row == "Eyebrows" and slot_by_key["困る2右"].side == "R"

    assert slot_by_key["まばたき"].row == "Eyes"
    assert slot_by_key["ｳｨﾝｸ２右"].row == "Eyes" and slot_by_key["ｳｨﾝｸ２右"].side == "R"
    assert slot_by_key["ウィンク2"].row == "Eyes" and slot_by_key["ウィンク2"].side == "L"
    assert slot_by_key["ｷﾘｯ"].row == "Eyes"

    assert slot_by_key["にやり３"].row == "Lips"
    assert slot_by_key["口横缩げ"].row == "Lips"

    for vowel_key in ("あ２", "い１", "う", "え", "お"):
        assert slot_by_key[vowel_key].row == "Vowels", f"Expected Vowels for {vowel_key}"

    for emote_key in ("星目 ", "はぁと", "脸红", "！"):
        assert slot_by_key[emote_key].row == "Emotes", f"Expected Emotes for {emote_key}"

    grouped = semantic_mapper.group_control_slots(slots_default, include_emotes=True, include_unmapped=False)

    wink2_groups = [
        g for g in grouped["Eyes"]
        if g.right_slot and g.right_slot.shape_key_name == "ｳｨﾝｸ２右"
    ]
    assert len(wink2_groups) == 1
    assert wink2_groups[0].is_paired is True
    assert wink2_groups[0].left_slot.shape_key_name == "ウィンク2"

    angry_groups = [
        g for g in grouped["Eyebrows"]
        if g.right_slot and g.right_slot.shape_key_name == "怒り右"
    ]
    assert len(angry_groups) == 1
    assert angry_groups[0].is_paired is True
    assert angry_groups[0].left_slot.shape_key_name == "怒り左"

    komaru_groups = [
        g for g in grouped["Eyebrows"]
        if g.center_slot and g.center_slot.shape_key_name == "困る2右"
    ]
    assert len(komaru_groups) == 1
    assert komaru_groups[0].display_label == "Sad 2 (R)"

    slots_with_extra = semantic_mapper.scan_mesh_shape_keys(
        mesh_obj,
        include_emotes=True,
        include_unmapped=True,
    )
    extra_slots = [s for s in slots_with_extra if s.shape_key_name == "custom_extra_morph"]
    assert len(extra_slots) == 1 and extra_slots[0].row == "Extra"
    print("[Stage 2] PASS: multilingual mapping, NFKC normalization, R/L pairing, Extra fallback")


def _build_board_fixture(merge_into_mmr_rig=False):
    _reset_scene()
    mesh_obj = _create_test_character_mesh("Keqing_Face", REALISTIC_SHAPE_KEYS)
    mmr_arm = _create_armature(
        "Keqing_Armature",
        [("c_head.x", (0.0, 0.0, 1.4), (0.0, 0.0, 1.6))],
    )
    mod = mesh_obj.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = mmr_arm

    _ensure_object_mode()
    for obj in bpy.context.scene.objects:
        obj.select_set(False)
    mesh_obj.select_set(True)
    bpy.context.view_layer.objects.active = mesh_obj
    bpy.context.scene.morphrig.target_mesh = mesh_obj
    bpy.context.scene.morphrig.board_mode = "MODE_1"
    bpy.context.scene.morphrig.merge_into_mmr_rig = merge_into_mmr_rig

    res = bpy.ops.morphrig.generate_board()
    assert res == {"FINISHED"}, f"generate_board returned {res}"
    return mesh_obj, mmr_arm


def test_procedural_board_and_text_mesh_generation():
    from morphrig import compat, rig_builder, semantic_mapper, widget_factory

    mesh_obj, mmr_arm = _build_board_fixture()
    boards = rig_builder.find_boards_for_mesh(bpy.context, mesh_obj)
    assert len(boards) == 2, f"Expected Face and Mouth boards, got {boards}"
    face_board, mouth_board = boards
    assert face_board == rig_builder.find_board_for_mesh(bpy.context, mesh_obj)
    assert face_board.name == "MorphRig_Board_Keqing_Face"
    assert mouth_board.name == "MorphRig_Board_Keqing_Face_Mouth"
    assert face_board.get("morphrig_board_role") == "face"
    assert mouth_board.get("morphrig_board_role") == "mouth"
    assert face_board.get("morphrig_companion_board") == mouth_board.name
    assert mouth_board.get("morphrig_companion_board") == face_board.name

    bounds_min_x = min(v.co.x for v in mesh_obj.data.vertices)
    bounds_max_x = max(v.co.x for v in mesh_obj.data.vertices)
    assert face_board.location.x < bounds_min_x, f"Face board should be left (-X): {face_board.location.x}"
    assert mouth_board.location.x > bounds_max_x, f"Mouth rig should be right (+X): {mouth_board.location.x}"

    for board in (face_board, mouth_board):
        assert board.type == "ARMATURE"
        assert board.parent == mmr_arm
        assert board.parent_type == "BONE"
        assert board.parent_bone == "c_head.x"

    face_colls = {c.name for c in face_board.data.collections}
    mouth_colls = {c.name for c in mouth_board.data.collections}
    for expected in ("Board", "Eyebrows", "Eyes", "Lips", "Emotes"):
        assert expected in face_colls, f"Missing face bone collection: {expected}"
    for expected in ("Board", "Vowels"):
        assert expected in mouth_colls, f"Missing mouth bone collection: {expected}"
    assert "Tracks" not in face_colls, "Tracks bone collection should not exist without Track_ bones"
    assert "Tracks" not in mouth_colls
    assert "Vowels" not in face_colls
    assert "Eyebrows" not in mouth_colls and "Eyes" not in mouth_colls

    label_objs = {o.name: o for o in bpy.data.objects if o.name.startswith("MorphRig_Labels_")}
    assert set(label_objs.keys()) == {"MorphRig_Labels_Keqing_Face", "MorphRig_Labels_Keqing_Face_Mouth"}

    face_labels = label_objs["MorphRig_Labels_Keqing_Face"]
    assert face_labels.type == "MESH"
    assert face_labels.show_in_front is True
    assert face_labels.display_type == "SOLID"
    assert face_labels.hide_select is True
    assert face_labels.parent == face_board
    assert face_labels.parent_type == "BONE"
    assert face_labels.parent_bone == "Board_Root"
    assert len(face_labels.data.vertices) > 0
    face_mat = face_labels.data.materials[0]
    assert face_mat.name == widget_factory.LABEL_MAT_FACE
    assert tuple(round(c, 4) for c in face_mat.diffuse_color) == (1.0, 1.0, 1.0, 1.0)
    assert any(n.type == "EMISSION" for n in face_mat.node_tree.nodes)

    mouth_labels = label_objs["MorphRig_Labels_Keqing_Face_Mouth"]
    assert mouth_labels.type == "MESH"
    assert mouth_labels.show_in_front is True
    assert mouth_labels.display_type == "SOLID"
    assert mouth_labels.hide_select is True
    assert mouth_labels.parent == mouth_board
    assert mouth_labels.parent_type == "BONE"
    assert mouth_labels.parent_bone == "Board_Root"
    assert len(mouth_labels.data.vertices) > 0
    mouth_mat = mouth_labels.data.materials[0]
    assert mouth_mat.name == widget_factory.LABEL_MAT_MOUTH
    assert any(n.type == "EMISSION" for n in mouth_mat.node_tree.nodes)

    assert not any(b.name.startswith("Track_") for b in face_board.data.bones)
    assert not any(b.name.startswith("Track_") for b in mouth_board.data.bones)
    assert not any(o.name.startswith("WGT_Slider_Track_") for o in bpy.data.objects)
    assert not any(m.name.startswith("WGT_Slider_Track_") for m in bpy.data.meshes)

    face_faders = [pb for pb in face_board.pose.bones if pb.name.startswith("Fader_")]
    assert len(face_faders) > 0
    fader_data_bones = [face_board.data.bones[pb.name] for pb in face_faders]
    unique_x = sorted({round(b.head_local.x, 6) for b in fader_data_bones})
    assert len(unique_x) == 2, f"Expected 2 side-by-side lane X positions, got {unique_x}"
    for lane_x in unique_x:
        lane_zs = [b.head_local.z for b in fader_data_bones if abs(b.head_local.x - lane_x) < 1e-5]
        assert len(lane_zs) > 0
        assert all(lane_zs[i] > lane_zs[i + 1] for i in range(len(lane_zs) - 1)), (
            f"Lane {lane_x} faders should descend top-to-bottom: {lane_zs}"
        )

    face_slots = [
        s for s in semantic_mapper.scan_mesh_shape_keys(mesh_obj, include_emotes=True, include_unmapped=False)
        if s.shape_key_name not in {"あ２", "い１", "う", "え", "お"}
    ]
    face_grouped = semantic_mapper.group_control_slots(face_slots, include_emotes=True, include_unmapped=False)
    face_layout = rig_builder.calculate_board_layout(
        face_grouped, scale=1.0 * rig_builder.FACE_RIG_SCALE, track_height=0.12
    )
    assert face_layout.width < 0.50, f"Expected compact Face Board width < 0.50, got {face_layout.width}"
    frame_wgt = face_board.pose.bones["Board_Root"].custom_shape
    frame_xs = [v.co.x for v in frame_wgt.data.vertices]
    frame_w = max(frame_xs) - min(frame_xs)
    assert frame_w < 0.50, f"Unexpected frame width: {frame_w}"
    expected_edges = 4 + 4 * len(face_faders)
    assert len(frame_wgt.data.edges) == expected_edges, (
        f"Expected {expected_edges} edges in frame + track_rects wireframe, got {len(frame_wgt.data.edges)}"
    )

    extra_face_keys = [
        "真面目", "上", "下", "前", "笑い", "なごみ", "びっくり", "じと目", "痛み",
        "口角上げ", "口角下げ", "ω", "口横広げ", "てへぺろ", "涙", "汗",
    ]
    full_slots = list(face_slots) + [
        s for s in (semantic_mapper.map_shape_key(k) for k in extra_face_keys) if s is not None
    ]
    full_grouped = semantic_mapper.group_control_slots(full_slots, include_emotes=True, include_unmapped=False)
    full_layout = rig_builder.calculate_board_layout(
        full_grouped, scale=1.0 * rig_builder.FACE_RIG_SCALE, track_height=0.12
    )
    assert full_layout.width < 0.50 and full_layout.height > full_layout.width, (
        f"Expected tall compact 2-lane board for full character: {full_layout.width} x {full_layout.height}"
    )

    face_travel = float(face_board["morphrig_track_height"])
    assert abs(face_travel - (0.12 * 0.55 * 1.2)) < 1e-5, f"Unexpected face_travel: {face_travel}"
    for pb in face_faders:
        assert tuple(pb.lock_location) == (True, False, True)
        assert tuple(pb.lock_rotation) == (True, True, True)
        assert tuple(pb.lock_scale) == (True, True, True)
        limit_cons = [c for c in pb.constraints if c.type == "LIMIT_LOCATION"]
        assert len(limit_cons) == 1
        con = limit_cons[0]
        assert con.owner_space == "LOCAL"
        assert con.use_transform_limit is True
        assert con.use_min_y is True and abs(con.min_y) < 1e-6
        assert con.use_max_y is True and abs(con.max_y - face_travel) < 1e-6
        assert con.use_min_x is True and con.use_max_x is True
        assert con.use_min_z is True and con.use_max_z is True

    box_size = float(mouth_board["morphrig_track_height"])
    assert abs(box_size - (0.13 * 1.15)) < 1e-5, f"Unexpected Mouth Rig box_size: {box_size}"
    half = box_size * 0.5
    pb_a = mouth_board.pose.bones["Fader_Vowel_A"]
    assert pb_a.custom_shape is not None and pb_a.custom_shape.name.startswith("WGT_Mouth_Bar_")
    assert pb_a.color.palette == "THEME03"
    assert tuple(pb_a.lock_location) == (False, True, True)
    con_a = next(c for c in pb_a.constraints if c.type == "LIMIT_LOCATION")
    assert con_a.owner_space == "LOCAL" and con_a.use_transform_limit is True
    assert abs(con_a.min_x) < 1e-6 and abs(con_a.max_x - box_size) < 1e-6
    assert abs(con_a.min_y) < 1e-6 and abs(con_a.max_y) < 1e-6

    pb_joy = mouth_board.pose.bones["Fader_Vowel_UIEO"]
    assert pb_joy.custom_shape is not None and pb_joy.custom_shape.name.startswith("WGT_Mouth_Joy_")
    assert pb_joy.color.palette == "THEME03"
    assert tuple(pb_joy.lock_location) == (False, False, True)
    con_joy = next(c for c in pb_joy.constraints if c.type == "LIMIT_LOCATION")
    assert con_joy.owner_space == "LOCAL" and con_joy.use_transform_limit is True
    assert abs(con_joy.min_x + half) < 1e-6 and abs(con_joy.max_x - half) < 1e-6
    assert abs(con_joy.min_y + half) < 1e-6 and abs(con_joy.max_y - half) < 1e-6

    drivers = list(mesh_obj.data.shape_keys.animation_data.drivers)
    assert len(drivers) > 0
    board_set = {face_board, mouth_board}
    for fc in drivers:
        drv = fc.driver
        assert drv.type == "AVERAGE"
        assert len(drv.variables) == 1
        var = drv.variables[0]
        assert var.type == "TRANSFORMS"
        tgt = var.targets[0]
        assert tgt.id in board_set
        assert tgt.transform_type in ("LOC_X", "LOC_Y")
        assert tgt.transform_space == "LOCAL_SPACE"
        gen_mods = [m for m in fc.modifiers if m.type == "GENERATOR"]
        assert len(gen_mods) == 1
        assert gen_mods[0].mode == "POLYNOMIAL"
        assert gen_mods[0].poly_order == 1

    face_faders[0].location.y = face_travel * 0.5
    pb_a.location.x = box_size * 0.5
    pb_joy.location.x = half * 0.5
    pb_joy.location.y = -half * 0.5
    assert bpy.ops.morphrig.key_all_sliders() == {"FINISHED"}
    face_curves = list(compat.iter_action_fcurves(face_board.animation_data.action))
    mouth_curves = list(compat.iter_action_fcurves(mouth_board.animation_data.action))
    assert any(fc.data_path == f'pose.bones["{face_faders[0].name}"].location' and fc.array_index == 1 for fc in face_curves)
    assert any(fc.data_path == 'pose.bones["Fader_Vowel_A"].location' and fc.array_index == 0 for fc in mouth_curves)
    joy_indices = {fc.array_index for fc in mouth_curves if fc.data_path == 'pose.bones["Fader_Vowel_UIEO"].location'}
    assert joy_indices == {0, 1}, f"Expected X and Y keyframes on Fader_Vowel_UIEO, got {joy_indices}"

    assert bpy.ops.morphrig.reset_sliders() == {"FINISHED"}
    for pb in face_faders + [pb_a, pb_joy]:
        assert pb.location.length < 1e-6

    assert bpy.ops.morphrig.clear_keyframes() == {"FINISHED"}
    for board in (face_board, mouth_board):
        remaining_fcurves = [
            fc for fc in compat.iter_action_fcurves(board.animation_data.action)
            if fc.data_path.endswith(".location")
        ]
        assert len(remaining_fcurves) == 0

    assert bpy.ops.morphrig.scan_shape_keys() == {"FINISHED"}
    settings = bpy.context.scene.morphrig
    assert settings.last_scanned_mesh == mesh_obj.name
    assert len(settings.scanned_items) > 0
    assert settings.show_preview_list is True

    settings.separate_mouth_board = False
    assert bpy.ops.morphrig.rebuild_board() == {"FINISHED"}
    combined_boards = rig_builder.find_boards_for_mesh(bpy.context, mesh_obj)
    assert len(combined_boards) == 1
    combined_board = combined_boards[0]
    assert combined_board.get("morphrig_board_role") == "combined"
    assert combined_board.location.x > bounds_max_x
    assert "morphrig_companion_board" not in combined_board
    combined_colls = {c.name for c in combined_board.data.collections}
    for expected in ("Board", "Eyebrows", "Eyes", "Lips", "Vowels", "Emotes"):
        assert expected in combined_colls, f"Missing combined bone collection: {expected}"
    assert "Tracks" not in combined_colls
    assert not any(b.name.startswith("Track_") for b in combined_board.data.bones)
    combined_faders = [pb for pb in combined_board.pose.bones if pb.name.startswith("Fader_")]
    combined_frame = combined_board.pose.bones["Board_Root"].custom_shape
    assert len(combined_frame.data.edges) == 4 + 4 * len(combined_faders)

    _verify_embedded_mmr_rig_workflow()
    print("[Stage 3] PASS: Standalone tracks-free boards and Embedded MMR Armature merging")


def _verify_embedded_mmr_rig_workflow():
    from mathutils import Vector
    from morphrig import compat, rig_builder

    face_mesh, mmd_arm, rig_arm = _build_two_armature_mmr_rig()
    for coll_name in ("Torso (Redirect)", "_parent"):
        coll = rig_arm.data.collections.new(coll_name)
        coll.assign(rig_arm.data.bones["head"])

    # Simulate Pengujian 2: hidden raw MMD armature holds real MMR PointerProperty IDPropertyGroup.
    mmd_arm["mmr"] = {"Weight_bone_parent_fix": 1, "presets": "Genshin"}
    mmd_arm.hide_set(True)

    for obj in bpy.context.scene.objects:
        obj.select_set(False)
    rig_arm.select_set(True)
    bpy.context.view_layer.objects.active = rig_arm
    settings = bpy.context.scene.morphrig
    settings.target_mesh = None
    settings.board_mode = "MODE_1"
    settings.merge_into_mmr_rig = True
    assert bpy.ops.morphrig.scan_shape_keys() == {"FINISHED"}
    assert settings.target_mesh == face_mesh
    assert bpy.ops.morphrig.generate_board() == {"FINISHED"}
    assert rig_builder.find_board_for_mesh(bpy.context, face_mesh) == rig_arm
    assert mmd_arm.get("morphrig_embedded") is None
    assert bpy.ops.morphrig.remove_board() == {"FINISHED"}

    rig_arm.location = (0.2, -0.3, 0.1)
    rig_arm.rotation_euler = (0.15, -0.25, 0.4)
    rig_arm.scale = (0.08, 0.08, 0.08)
    bpy.context.view_layer.update()

    rig_arm.pose.bones["head"].keyframe_insert(data_path="location", index=0, frame=1.0)
    body_mesh = bpy.data.objects["刻晴_body"]
    body_fc = body_mesh.data.shape_keys.key_blocks["body_dummy"].driver_add("value")
    body_fc.driver.type = "AVERAGE"
    body_var = body_fc.driver.variables.new()
    body_var.name = "head_x"
    body_var.type = "TRANSFORMS"
    body_var.targets[0].id = rig_arm
    body_var.targets[0].bone_target = "head"
    body_var.targets[0].transform_type = "LOC_X"

    for obj in bpy.context.scene.objects:
        obj.select_set(False)
    rig_arm.select_set(True)
    bpy.context.view_layer.objects.active = rig_arm
    bpy.ops.object.mode_set(mode="POSE")

    settings = bpy.context.scene.morphrig
    settings.target_mesh = face_mesh
    settings.merge_into_mmr_rig = True
    settings.separate_mouth_board = True

    assert bpy.ops.morphrig.generate_board() == {"FINISHED"}
    assert rig_arm.mode == "POSE", f"Expected POSE mode to be restored, got {rig_arm.mode}"
    _ensure_object_mode()

    assert not any(o.name.startswith("MorphRig_Board_") for o in bpy.data.objects)
    assert rig_builder.find_board_for_mesh(bpy.context, face_mesh) == rig_arm
    assert bool(rig_arm.get("morphrig_embedded")) is True

    pivot_pb = rig_arm.pose.bones.get("MorphRig_Board_Pivot")
    assert pivot_pb is not None, "Missing embedded pivot bone MorphRig_Board_Pivot"
    loc_con = pivot_pb.constraints.get(rig_builder.FOLLOW_HEAD_LOC_CONSTRAINT_NAME)
    rot_con = pivot_pb.constraints.get(rig_builder.FOLLOW_HEAD_ROT_CONSTRAINT_NAME)
    assert loc_con is not None and loc_con.type == "COPY_LOCATION" and loc_con.subtarget == "head"
    assert loc_con.head_tail == 0.0
    assert rot_con is not None and rot_con.type == "CHILD_OF" and rot_con.subtarget == "head"

    for root_name in (rig_builder.EMBEDDED_FACE_ROOT_NAME, rig_builder.EMBEDDED_MOUTH_ROOT_NAME):
        root_bone = rig_arm.data.bones.get(root_name)
        assert root_bone is not None, f"Missing embedded root bone {root_name}"
        assert root_bone.parent == pivot_pb.bone, f"{root_name} should be parented to MorphRig_Board_Pivot"

    assert not any(b.name.startswith("Track_") for b in rig_arm.data.bones)
    assert not any(o.name.startswith("WGT_Slider_Track_") for o in bpy.data.objects)

    rig_colls = {c.name: c for c in rig_arm.data.collections}
    for expected_coll in (
        "MorphRig: Board",
        "MorphRig: Eyebrows",
        "MorphRig: Eyes",
        "MorphRig: Lips",
        "MorphRig: Emotes",
        "MorphRig: Vowels",
    ):
        assert expected_coll in rig_colls, f"Missing embedded collection: {expected_coll}"
        assert rig_colls[expected_coll].is_visible is True
    assert "MorphRig: Tracks" not in rig_colls
    assert "Torso (Redirect)" in rig_colls and "_parent" in rig_colls

    face_faders = [pb for pb in rig_arm.pose.bones if pb.name.startswith("Fader_") and not pb.name.startswith("Fader_Vowel_")]
    embed_frame_wgt = rig_arm.pose.bones[rig_builder.EMBEDDED_FACE_ROOT_NAME].custom_shape
    assert len(embed_frame_wgt.data.edges) == 4 + 4 * len(face_faders)

    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    eval_rig = rig_arm.evaluated_get(depsgraph)
    for root_name in (rig_builder.EMBEDDED_FACE_ROOT_NAME, rig_builder.EMBEDDED_MOUTH_ROOT_NAME):
        labels = [
            o for o in bpy.data.objects
            if o.parent == rig_arm
            and o.parent_type == "BONE"
            and o.parent_bone == root_name
            and o.name.startswith("MorphRig_Labels_")
        ]
        assert len(labels) == 1, f"Expected label object on {root_name}, got {labels}"
        eval_lbl = labels[0].evaluated_get(depsgraph)
        verts_world = [eval_lbl.matrix_world @ v.co for v in eval_lbl.data.vertices]
        centroid = sum(verts_world, Vector((0.0, 0.0, 0.0))) / len(verts_world)
        root_head_world = eval_rig.matrix_world @ eval_rig.pose.bones[root_name].head
        dist = (centroid - root_head_world).length
        assert dist < 1.0, f"World-space label centroid drifted from {root_name}: {dist}"

    face_travel = float(rig_arm["morphrig_track_height"])
    for target_sk in ("怒り右", "まばたき"):
        _, fader_name = _find_fader_bone(rig_arm, target_sk)
        rig_arm.pose.bones[fader_name].location.y = face_travel
        assert abs(_eval_shape_key(face_mesh, target_sk) - 1.0) < 1e-4

    box_size = float(rig_arm["morphrig_mouth_box_size"])
    half = box_size * 0.5
    rig_arm.pose.bones["Fader_Vowel_A"].location.x = box_size
    assert abs(_eval_shape_key(face_mesh, "あ２") - 1.0) < 1e-4

    pb_joy = _assert_uieso_directions(rig_arm, face_mesh, box_size)

    bpy.context.scene.frame_set(3)
    assert bpy.ops.morphrig.key_all_sliders() == {"FINISHED"}
    assert bpy.ops.morphrig.clear_keyframes() == {"FINISHED"}
    head_fcurves = [
        fc for fc in compat.iter_action_fcurves(rig_arm.animation_data.action)
        if fc.data_path == 'pose.bones["head"].location'
    ]
    assert len(head_fcurves) == 1, "clear_keyframes must preserve preexisting MMR bone keyframes"
    fader_fcurves = [
        fc for fc in compat.iter_action_fcurves(rig_arm.animation_data.action)
        if 'pose.bones["Fader_' in fc.data_path
    ]
    assert len(fader_fcurves) == 0

    rig_arm.pose.bones["Fader_Vowel_A"].location.x = box_size
    pb_joy.location = (half, 0.0, 0.0)
    assert bpy.ops.morphrig.toggle_kuchisync() == {"FINISHED"}
    active_drivers = {fc.data_path for fc in face_mesh.data.shape_keys.animation_data.drivers}
    assert 'key_blocks["あ２"].value' not in active_drivers
    assert 'key_blocks["い１"].value' not in active_drivers
    assert 'key_blocks["まばたき"].value' in active_drivers
    assert bpy.ops.morphrig.toggle_kuchisync() == {"FINISHED"}
    assert abs(_eval_shape_key(face_mesh, "あ２") - 1.0) < 1e-4
    assert abs(_eval_shape_key(face_mesh, "い１") - 1.0) < 1e-4

    _assert_embedded_cleanup(rig_arm, face_mesh)
    preserved_head_fcs = [
        fc for fc in compat.iter_action_fcurves(rig_arm.animation_data.action)
        if fc.data_path == 'pose.bones["head"].location'
    ]
    assert len(preserved_head_fcs) == 1
    body_drivers = [fc.data_path for fc in body_mesh.data.shape_keys.animation_data.drivers]
    assert 'key_blocks["body_dummy"].value' in body_drivers


def _find_fader_bone(boards, target_shape_key):
    if not isinstance(boards, (list, tuple)):
        boards = [boards]
    for board in boards:
        bindings = json.loads(board.get("morphrig_driver_bindings", "[]"))
        for entry in bindings:
            if entry.get("shape_key") == target_shape_key:
                return board, entry["bone"]
        fader_map = json.loads(board["morphrig_fader_map"])
        for bone_name, info in fader_map.items():
            if info.get("shape_key") == target_shape_key:
                return board, bone_name
    raise AssertionError(f"Missing fader bone for shape key {target_shape_key}")


def _eval_shape_key(mesh_obj, key_name):
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    eval_mesh = mesh_obj.evaluated_get(depsgraph)
    return eval_mesh.data.shape_keys.key_blocks[key_name].value


def _assert_uieso_directions(arm_obj, mesh_obj, box_size):
    half = box_size * 0.5
    pb_joy = arm_obj.pose.bones["Fader_Vowel_UIEO"]
    for loc, active_sk, inactive_sk in (
        ((half, 0.0, 0.0), "い１", "う"),
        ((-half, 0.0, 0.0), "う", "い１"),
        ((0.0, half, 0.0), "お", "え"),
        ((0.0, -half, 0.0), "え", "お"),
    ):
        pb_joy.location = loc
        assert abs(_eval_shape_key(mesh_obj, active_sk) - 1.0) < 1e-4, f"Expected {active_sk} == 1.0 at {loc}"
        assert abs(_eval_shape_key(mesh_obj, inactive_sk)) < 1e-4, f"Expected {inactive_sk} == 0.0 at {loc}"
    return pb_joy


def _assert_embedded_cleanup(rig_arm, face_mesh):
    from morphrig import rig_builder

    assert bpy.ops.morphrig.remove_board() == {"FINISHED"}
    assert bpy.data.objects.get("RIG-刻晴_arm") is rig_arm
    assert "head" in rig_arm.data.bones
    assert "Torso (Redirect)" in rig_arm.data.collections and "_parent" in rig_arm.data.collections
    assert not any(c.name.startswith(rig_builder.EMBEDDED_COLLECTION_PREFIX) for c in rig_arm.data.collections)
    assert rig_builder.EMBEDDED_FACE_ROOT_NAME not in rig_arm.data.bones
    assert rig_builder.EMBEDDED_MOUTH_ROOT_NAME not in rig_arm.data.bones
    assert not any(k.startswith("morphrig_") for k in rig_arm.keys())
    assert not any(o.name.startswith("MorphRig_Labels_") for o in bpy.data.objects)
    assert not any(c.name.startswith("MorphRig_Widgets_") for c in bpy.data.collections)
    face_anim = face_mesh.data.shape_keys.animation_data
    assert face_anim is None or not list(face_anim.drivers)


def test_fader_to_shapekey_evaluation():
    from morphrig import rig_builder

    mesh_obj, _ = _build_board_fixture()
    boards = rig_builder.find_boards_for_mesh(bpy.context, mesh_obj)
    assert len(boards) == 2
    face_board, mouth_board = boards

    face_travel = float(face_board["morphrig_track_height"])
    for target_sk in ("怒り右", "まばたき"):
        board, fader_name = _find_fader_bone(face_board, target_sk)
        board.pose.bones[fader_name].location.y = face_travel

    box_size = float(mouth_board["morphrig_track_height"])
    mouth_board.pose.bones["Fader_Vowel_A"].location.x = box_size
    assert abs(_eval_shape_key(mesh_obj, "怒り右") - 1.0) < 1e-4
    assert abs(_eval_shape_key(mesh_obj, "まばたき") - 1.0) < 1e-4
    assert abs(_eval_shape_key(mesh_obj, "あ２") - 1.0) < 1e-4

    _assert_uieso_directions(mouth_board, mesh_obj, box_size)

    depsgraph = bpy.context.evaluated_depsgraph_get()
    eval_labels = next(o for o in bpy.data.objects if o.name.startswith("MorphRig_Labels_")).evaluated_get(depsgraph)
    eval_board = face_board.evaluated_get(depsgraph)
    first_v_world = eval_labels.matrix_world @ eval_labels.data.vertices[0].co
    board_origin = eval_board.matrix_world.translation
    assert (first_v_world - board_origin).length < 2.0, (
        f"Labels drifted from board origin: {first_v_world} vs {board_origin}"
    )
    print("[Stage 4] PASS: horizontal sliders, Fader_Vowel_A, and 4-way Fader_Vowel_UIEO evaluation")


def test_kuchisync_passthrough():
    from morphrig import rig_builder

    _reset_scene()
    shape_keys = list(REALISTIC_SHAPE_KEYS) + ["ワ"]
    mesh_obj = _create_test_character_mesh("Keqing_Kuchi", shape_keys)
    bpy.context.view_layer.objects.active = mesh_obj
    bpy.context.scene.morphrig.target_mesh = mesh_obj
    assert bpy.ops.morphrig.generate_board() == {"FINISHED"}

    boards = rig_builder.find_boards_for_mesh(bpy.context, mesh_obj)
    assert len(boards) == 2
    face_board, mouth_board = boards

    for target_sk in ("怒り右", "まばたき"):
        board, fader_name = _find_fader_bone(face_board, target_sk)
        board.pose.bones[fader_name].location.y = float(board["morphrig_track_height"])

    box_size = float(mouth_board["morphrig_track_height"])
    half = box_size * 0.5
    mouth_board.pose.bones["Fader_Vowel_A"].location.x = box_size
    mouth_board.pose.bones["Fader_Vowel_UIEO"].location = (half, 0.0, 0.0)

    assert bpy.ops.morphrig.toggle_kuchisync() == {"FINISHED"}
    assert bpy.context.scene.morphrig.kuchisync_passthrough is True
    assert bool(face_board["morphrig_kuchisync_passthrough"]) is True
    assert bool(mouth_board["morphrig_kuchisync_passthrough"]) is True

    drivers_by_path = {
        fc.data_path: fc for fc in mesh_obj.data.shape_keys.animation_data.drivers
    }
    for vowel_sk in ("あ２", "い１", "う", "え", "お", "ワ"):
        dp = f'key_blocks["{vowel_sk}"].value'
        assert dp not in drivers_by_path, f"Vowel driver should be removed during passthrough: {vowel_sk}"

    for active_sk in ("まばたき", "怒り右"):
        dp = f'key_blocks["{active_sk}"].value'
        assert dp in drivers_by_path and drivers_by_path[dp].mute is False

    assert mouth_board.pose.bones["Fader_Vowel_A"].color.palette == "DEFAULT"
    assert mouth_board.pose.bones["Fader_Vowel_UIEO"].color.palette == "DEFAULT"

    kb = mesh_obj.data.shape_keys.key_blocks["あ２"]
    kb.value = 0.85
    assert kb.keyframe_insert(data_path="value", frame=5) is True
    bpy.context.scene.frame_set(5)
    assert abs(_eval_shape_key(mesh_obj, "あ２") - 0.85) < 1e-4
    assert abs(_eval_shape_key(mesh_obj, "まばたき") - 1.0) < 1e-4
    assert abs(_eval_shape_key(mesh_obj, "怒り右") - 1.0) < 1e-4

    assert bpy.ops.morphrig.toggle_kuchisync() == {"FINISHED"}
    assert bpy.context.scene.morphrig.kuchisync_passthrough is False
    drivers_by_path = {
        fc.data_path: fc for fc in mesh_obj.data.shape_keys.animation_data.drivers
    }
    for vowel_sk in ("あ２", "い１", "う", "え", "お", "ワ"):
        dp = f'key_blocks["{vowel_sk}"].value'
        assert dp in drivers_by_path, f"Vowel driver should be rebound: {vowel_sk}"
        fc = drivers_by_path[dp]
        assert fc.driver.type == "AVERAGE"
        assert any(m.type == "GENERATOR" for m in fc.modifiers)

    assert mouth_board.pose.bones["Fader_Vowel_A"].color.palette == "THEME03"
    assert mouth_board.pose.bones["Fader_Vowel_UIEO"].color.palette == "THEME03"

    assert abs(_eval_shape_key(mesh_obj, "あ２") - 1.0) < 1e-4
    assert abs(_eval_shape_key(mesh_obj, "い１") - 1.0) < 1e-4
    mouth_board.pose.bones["Fader_Vowel_UIEO"].location = (0.0, -half, 0.0)
    assert abs(_eval_shape_key(mesh_obj, "え") - 1.0) < 1e-4
    print("[Stage 5] PASS: KuchiSync passthrough releases and re-binds all vowel drivers across both boards")


def test_clean_removal():
    from morphrig import rig_builder, widget_factory

    mesh_obj, _ = _build_board_fixture()
    assert len(rig_builder.find_all_boards()) == 2
    assert bpy.ops.morphrig.remove_board() == {"FINISHED"}

    leftover_boards = [o for o in bpy.data.objects if o.name.startswith("MorphRig_Board_")]
    leftover_arms = [a for a in bpy.data.armatures if a.name.startswith("MorphRig_Board_")]
    leftover_labels = [o for o in bpy.data.objects if o.name.startswith("MorphRig_Labels_")]
    leftover_colls = [c for c in bpy.data.collections if c.name.startswith("MorphRig_Widgets_")]
    leftover_widgets = [o for o in bpy.data.objects if o.name.startswith("WGT_")]
    leftover_wgt_meshes = [m for m in bpy.data.meshes if m.name.startswith("WGT_") or m.name.startswith("MorphRig_Labels_")]

    assert not leftover_boards, f"Leftover boards: {leftover_boards}"
    assert not leftover_arms, f"Leftover armatures: {leftover_arms}"
    assert not leftover_labels, f"Leftover labels: {leftover_labels}"
    assert not leftover_colls, f"Leftover widget collections: {leftover_colls}"
    assert not leftover_widgets, f"Leftover widget objects: {leftover_widgets}"
    assert not leftover_wgt_meshes, f"Leftover widget/label meshes: {leftover_wgt_meshes}"
    assert widget_factory.LABEL_MAT_FACE not in bpy.data.materials
    assert widget_factory.LABEL_MAT_MOUTH not in bpy.data.materials

    anim_data = mesh_obj.data.shape_keys.animation_data
    remaining_drivers = list(anim_data.drivers) if anim_data else []
    assert not remaining_drivers, f"Leftover shape key drivers: {remaining_drivers}"
    print("[Stage 6] PASS: clean removal of Face/Mouth boards, materials, and drivers with zero orphans")


def _build_two_armature_mmr_rig():
    _reset_scene()
    mmd_arm = _create_armature(
        "刻晴_arm",
        [("頭", (0.0, 0.0, 1.4), (0.0, 0.0, 1.6))],
    )
    mmd_arm["mmr"] = {"Weight_bone_parent_fix": 1, "presets": "Genshin"}
    rig_arm = _create_armature(
        "RIG-刻晴_arm",
        [("head", (0.0, 0.0, 1.4), (0.0, 0.0, 1.6))],
    )
    rig_arm["mmr"] = True
    mmd_arm.hide_set(True)

    con = mmd_arm.pose.bones["頭"].constraints.new("COPY_TRANSFORMS")
    con.target = rig_arm
    con.subtarget = "head"

    body_mesh = _create_test_character_mesh("刻晴_body", ["Basis", "body_dummy"])
    body_mod = body_mesh.modifiers.new(name="Armature", type="ARMATURE")
    body_mod.object = mmd_arm

    face_mesh = _create_test_character_mesh("刻晴_mesh", REALISTIC_SHAPE_KEYS)
    face_mod = face_mesh.modifiers.new(name="Armature", type="ARMATURE")
    face_mod.object = mmd_arm
    return face_mesh, mmd_arm, rig_arm


def test_two_armature_mmr_bridge():
    from morphrig import mmr_bridge

    face_mesh, mmd_arm, rig_arm = _build_two_armature_mmr_rig()

    assert mmr_bridge.is_final_mmr_controller_rig(mmd_arm) is False
    info = mmr_bridge.detect_mmr_rig_info(face_mesh)
    assert info.armature == rig_arm, f"Expected RIG-刻晴_arm, got {info.armature}"
    assert info.is_mmr_rig is True
    assert info.head_bone_name == "head", f"Expected head, got {info.head_bone_name}"

    resolved_from_rig = mmr_bridge.find_face_mesh_for_armature(rig_arm, bpy.context.scene)
    assert resolved_from_rig == face_mesh, f"Expected 刻晴_mesh, got {resolved_from_rig}"

    resolved_from_mmd = mmr_bridge.find_face_mesh_for_armature(mmd_arm, bpy.context.scene)
    assert resolved_from_mmd == face_mesh, f"Expected 刻晴_mesh from mmd arm, got {resolved_from_mmd}"
    print("[Stage 7] PASS: two-armature MMR bridge detection and find_face_mesh_for_armature")


class _RecordingLayout:
    def __init__(self, records=None):
        self.records = records if records is not None else []
        self.enabled = True
        self.scale_y = 1.0

    def box(self):
        return _RecordingLayout(self.records)

    def row(self, align=False):
        return _RecordingLayout(self.records)

    def column(self, align=False):
        return _RecordingLayout(self.records)

    def grid_flow(self, **kwargs):
        return _RecordingLayout(self.records)

    def label(self, text="", icon="NONE"):
        self.records.append(("label", text, icon))

    def prop(self, data, prop_name, text="", icon="NONE", emboss=True, slider=False):
        self.records.append(("prop", prop_name, text, icon))

    def operator(self, op_idname, text="", icon="NONE", depress=False):
        self.records.append(("operator", op_idname, text, icon))
        return None


def _collect_ui_panel_icon_literals():
    ui_path = os.path.join(PROJECT_ROOT, "morphrig", "ui_panel.py")
    with open(ui_path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=ui_path)
    icons = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "safe_icon":
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    icons.add(arg.value)
                elif isinstance(arg, ast.IfExp):
                    for branch in (arg.body, arg.orelse):
                        if isinstance(branch, ast.Constant) and isinstance(branch.value, str):
                            icons.add(branch.value)
    return sorted(icons)


def test_safe_icon_and_panel_draw():
    from morphrig import compat, rig_builder, ui_panel

    panel_icons = _collect_ui_panel_icon_literals()
    assert "ARMATURE_DATA" in panel_icons
    for icon_name in panel_icons:
        resolved = compat.safe_icon(icon_name)
        assert resolved == icon_name, f"Expected valid icon '{icon_name}', got '{resolved}'"

    fallback = compat.safe_icon("__MORPHRIG_INVALID_ICON__")
    assert fallback in ("BLANK1", "NONE"), f"Unexpected invalid-icon fallback: {fallback}"

    class _PanelProxy:
        def __init__(self, layout):
            self.layout = layout

        _draw_panel_body = ui_panel.MORPHRIG_PT_main_panel._draw_panel_body
        draw = ui_panel.MORPHRIG_PT_main_panel.draw

    def _draw_records():
        rec = _RecordingLayout()
        _PanelProxy(rec).draw(bpy.context)
        errors = [r for r in rec.records if r[0] == "label" and "MorphRig UI error:" in r[1]]
        assert not errors, f"Panel draw hit error boundary: {errors}"
        return rec.records

    _reset_scene()
    bpy.context.view_layer.objects.active = None
    empty_records = _draw_records()
    empty_labels = [r[1] for r in empty_records if r[0] == "label"]
    empty_props = {(r[1], r[2]) for r in empty_records if r[0] == "prop"}
    empty_ops = {r[1] for r in empty_records if r[0] == "operator"}
    assert any("Standalone mode" in t for t in empty_labels)
    assert any("Select a face mesh with shape keys" in t for t in empty_labels)
    assert ("merge_into_mmr_rig", "Merge into MMR rig") in empty_props
    assert ("separate_mouth_board", "Separate mouth board") in empty_props
    assert {"morphrig.scan_shape_keys", "morphrig.generate_board"}.issubset(empty_ops)
    assert "morphrig.toggle_kuchisync" not in empty_ops

    face_mesh, _mmd_arm, rig_arm = _build_two_armature_mmr_rig()
    bpy.context.scene.morphrig.target_mesh = face_mesh
    assert bpy.ops.morphrig.scan_shape_keys() == {"FINISHED"}
    assert bpy.context.scene.morphrig.show_preview_list is True

    preview_records = _draw_records()
    preview_labels = [r[1] for r in preview_records if r[0] == "label"]
    assert any(t.startswith("MMR linked: RIG-刻晴_arm (Head: head)") for t in preview_labels)
    assert any(t.startswith("Eyebrows:") for t in preview_labels)
    assert any("[Eyebrows]" in t for t in preview_labels)

    bpy.context.scene.morphrig.target_mesh = None
    bpy.context.view_layer.objects.active = rig_arm
    arm_active_records = _draw_records()
    arm_active_labels = [r[1] for r in arm_active_records if r[0] == "label"]
    assert any(t.startswith("MMR linked: RIG-刻晴_arm (Head: head)") for t in arm_active_labels)
    assert bpy.context.scene.morphrig.target_mesh is None

    bpy.context.scene.morphrig.target_mesh = face_mesh
    assert bpy.ops.morphrig.generate_board() == {"FINISHED"}
    board_records = _draw_records()
    board_labels = [r[1] for r in board_records if r[0] == "label"]
    board_ops = {r[1] for r in board_records if r[0] == "operator"}
    board_op_labels = {(r[1], r[2]) for r in board_records if r[0] == "operator"}
    expected_box3_ops = {
        "morphrig.toggle_kuchisync",
        "morphrig.reset_sliders",
        "morphrig.key_all_sliders",
        "morphrig.clear_keyframes",
        "morphrig.rebuild_board",
        "morphrig.remove_board",
    }
    assert expected_box3_ops.issubset(board_ops), f"Missing Box 3 ops: {expected_box3_ops - board_ops}"
    assert any(t == f"Embedded in: {rig_arm.name}" for t in board_labels)
    assert "morphrig.merge_into_mmr" not in board_ops
    assert ("morphrig.toggle_kuchisync", "KuchiSync passthrough (release vowel drivers)") in board_op_labels

    assert rig_builder.remove_boards_for_mesh(bpy.context, face_mesh) == 1
    assert rig_builder.find_board_for_mesh(bpy.context, face_mesh) is None

    bpy.context.scene.morphrig.board_mode = "MODE_1"
    bpy.context.scene.morphrig.merge_into_mmr_rig = False
    assert bpy.ops.morphrig.generate_board() == {"FINISHED"}
    standalone_records = _draw_records()
    standalone_ops = {r[1] for r in standalone_records if r[0] == "operator"}
    assert "morphrig.merge_into_mmr" in standalone_ops

    assert bpy.ops.morphrig.merge_into_mmr() == {"FINISHED"}
    merged_records = _draw_records()
    merged_labels = [r[1] for r in merged_records if r[0] == "label"]
    merged_ops = {r[1] for r in merged_records if r[0] == "operator"}
    assert any(t == f"Embedded in: {rig_arm.name}" for t in merged_labels)
    assert "morphrig.merge_into_mmr" not in merged_ops
    assert rig_builder.find_board_for_mesh(bpy.context, face_mesh) == rig_arm

    assert rig_builder.remove_boards_for_mesh(bpy.context, face_mesh) == 1
    assert rig_builder.find_board_for_mesh(bpy.context, face_mesh) is None
    print("[Stage 8] PASS: safe_icon lookup + MORPHRIG_PT_main_panel.draw across embedded and standalone states")


def test_auto_merge_when_mmr_generated_after_morphrig():
    import morphrig
    from morphrig import mmr_bridge, rig_builder

    _reset_scene()
    mmd_arm = _create_armature(
        "刻晴_arm",
        [("頭", (0.0, 0.0, 1.4), (0.0, 0.0, 1.6))],
    )
    mmd_arm["mmr"] = {"Weight_bone_parent_fix": 1, "presets": "Genshin"}
    assert mmr_bridge.is_final_mmr_controller_rig(mmd_arm) is False
    face_mesh = _create_test_character_mesh("刻晴_mesh", REALISTIC_SHAPE_KEYS)
    face_mod = face_mesh.modifiers.new(name="Armature", type="ARMATURE")
    face_mod.object = mmd_arm

    for obj in bpy.context.scene.objects:
        obj.select_set(False)
    face_mesh.select_set(True)
    bpy.context.view_layer.objects.active = face_mesh
    settings = bpy.context.scene.morphrig
    settings.target_mesh = face_mesh
    settings.board_mode = "MODE_1"
    settings.merge_into_mmr_rig = True
    assert bpy.ops.morphrig.generate_board() == {"FINISHED"}

    boards = rig_builder.find_boards_for_mesh(bpy.context, face_mesh)
    assert len(boards) == 2
    assert bpy.ops.morphrig.toggle_kuchisync() == {"FINISHED"}
    assert settings.kuchisync_passthrough is True
    assert 'key_blocks["あ２"].value' not in {
        fc.data_path for fc in face_mesh.data.shape_keys.animation_data.drivers
    }

    temp_metarig = _create_armature(
        "MMR-刻晴_arm",
        [("head", (0.0, 0.0, 1.4), (0.0, 0.0, 1.6))],
    )
    temp_metarig["mmr"] = True
    assert mmr_bridge.is_final_mmr_controller_rig(temp_metarig) is False
    temp_con = mmd_arm.pose.bones["頭"].constraints.new("COPY_TRANSFORMS")
    temp_con.target = temp_metarig
    temp_con.subtarget = "head"
    assert mmr_bridge.detect_mmr_rig_info(face_mesh).is_mmr_rig is False
    assert rig_builder.merge_standalone_boards_into_mmr(bpy.context) == []

    _unregister_auto_merge_timer()
    morphrig._last_scene_sig = None
    morphrig._pending_auto_merge = False
    morphrig._on_depsgraph_update_post(bpy.context.scene)
    _unregister_auto_merge_timer()
    morphrig._deferred_auto_merge_into_mmr()

    assert len(rig_builder.find_boards_for_mesh(bpy.context, face_mesh)) == 2
    assert temp_metarig.get("morphrig_embedded") is None
    mmd_arm.pose.bones["頭"].constraints.remove(temp_con)
    temp_data = temp_metarig.data
    bpy.data.objects.remove(temp_metarig, do_unlink=True)
    if temp_data.users == 0:
        bpy.data.armatures.remove(temp_data)

    rig_arm = _create_armature(
        "RIG-刻晴_arm",
        [("head", (0.0, 0.0, 1.4), (0.0, 0.0, 1.6))],
    )
    for coll_name in ("Torso (Redirect)", "_parent"):
        coll = rig_arm.data.collections.new(coll_name)
        coll.assign(rig_arm.data.bones["head"])
    con = mmd_arm.pose.bones["頭"].constraints.new("COPY_TRANSFORMS")
    con.target = rig_arm
    con.subtarget = "head"
    mmd_arm.hide_set(True)
    bpy.context.view_layer.objects.active = None

    morphrig._last_scene_sig = None
    morphrig._pending_auto_merge = False
    morphrig._on_depsgraph_update_post(bpy.context.scene)
    assert morphrig._pending_auto_merge is True
    _unregister_auto_merge_timer()
    morphrig._deferred_auto_merge_into_mmr()

    assert morphrig._pending_auto_merge is False
    assert not any(o.name.startswith("MorphRig_Board_") for o in bpy.data.objects)
    assert rig_builder.find_board_for_mesh(bpy.context, face_mesh) == rig_arm
    assert mmd_arm.get("morphrig_embedded") is None
    assert rig_builder.EMBEDDED_FACE_ROOT_NAME not in mmd_arm.data.bones
    assert bool(rig_arm.get("morphrig_embedded")) is True
    assert bool(rig_arm.get("morphrig_kuchisync_passthrough")) is True
    assert settings.kuchisync_passthrough is True
    assert "Fader_Vowel_A" in rig_arm.pose.bones and "Fader_Vowel_UIEO" in rig_arm.pose.bones
    assert 'key_blocks["あ２"].value' not in {
        fc.data_path for fc in face_mesh.data.shape_keys.animation_data.drivers
    }
    assert 'key_blocks["まばたき"].value' in {
        fc.data_path for fc in face_mesh.data.shape_keys.animation_data.drivers
    }

    assert bpy.ops.morphrig.toggle_kuchisync() == {"FINISHED"}
    assert settings.kuchisync_passthrough is False
    assert bool(rig_arm.get("morphrig_kuchisync_passthrough")) is False
    rig_arm.pose.bones["Fader_Vowel_A"].location.x = float(rig_arm["morphrig_mouth_box_size"])
    assert abs(_eval_shape_key(face_mesh, "あ２") - 1.0) < 1e-4

    _assert_embedded_cleanup(rig_arm, face_mesh)
    print("[Stage 9] PASS: deferred auto-merge rejects MMR-* metarigs and preserves KuchiSync across RIG-* merge")


def test_follow_head_rotation_slider():
    import math
    from mathutils import Euler, Vector
    import morphrig
    from morphrig import rig_builder

    _reset_scene()
    face_mesh, _mmd_arm, rig_arm = _build_two_armature_mmr_rig()
    for coll_name in ("Torso (Redirect)", "_parent"):
        coll = rig_arm.data.collections.new(coll_name)
        coll.assign(rig_arm.data.bones["head"])
    _mmd_arm.hide_set(True)

    bpy.context.scene.morphrig.target_mesh = face_mesh
    bpy.context.scene.morphrig.follow_head_bone = True
    bpy.context.scene.morphrig.follow_head_rotation = 0.0

    # --- Embedded MMR mode ---
    board = rig_builder.build_facial_board(
        bpy.context,
        face_mesh,
        follow_head_bone=True,
        follow_head_rotation=0.0,
        separate_mouth_board=True,
        merge_into_mmr_rig=True,
    )
    assert board == rig_arm
    face_root_name = rig_builder.EMBEDDED_FACE_ROOT_NAME
    face_pb = rig_arm.pose.bones[face_root_name]
    pivot_pb = rig_arm.pose.bones["MorphRig_Board_Pivot"]
    assert rig_arm.data.bones["MorphRig_Board_Pivot"].use_inherit_rotation is False
    assert rig_arm.data.bones[face_root_name].parent == pivot_pb.bone
    assert rig_arm.data.bones[face_root_name].use_inherit_rotation is True
    rot_con = pivot_pb.constraints.get(rig_builder.FOLLOW_HEAD_ROT_CONSTRAINT_NAME)
    loc_con = pivot_pb.constraints.get(rig_builder.FOLLOW_HEAD_LOC_CONSTRAINT_NAME)
    assert loc_con is not None and loc_con.type == "COPY_LOCATION" and loc_con.head_tail == 0.0
    assert rot_con is not None and rot_con.type == "CHILD_OF" and abs(rot_con.influence - 0.0) < 1e-6

    bpy.context.view_layer.update()
    rest_rot = face_pb.matrix.to_quaternion().copy()
    rest_pos = face_pb.matrix.translation.copy()

    head_pb = rig_arm.pose.bones["head"]
    head_pb.rotation_mode = "XYZ"
    head_pb.rotation_euler = Euler((math.radians(45.0), 0.0, 0.0), "XYZ")
    bpy.context.view_layer.update()
    angle_0 = math.degrees(rest_rot.rotation_difference(face_pb.matrix.to_quaternion()).angle)
    pos_drift_0 = (face_pb.matrix.translation - rest_pos).length
    assert angle_0 < 1.0, f"Expected ~0 deg at 0.0, got {angle_0:.2f}"
    assert pos_drift_0 < 1e-4, f"Expected zero head-rotation tail swing at 0.0, got {pos_drift_0:.5f}"

    # Live slider update to 0.5 and 1.0 without rebuild
    bpy.context.scene.morphrig.follow_head_rotation = 0.5
    assert abs(rot_con.influence - 0.5) < 1e-6
    bpy.context.view_layer.update()
    angle_half = math.degrees(rest_rot.rotation_difference(face_pb.matrix.to_quaternion()).angle)
    assert 15.0 < angle_half < 30.0, f"Expected ~22.5 deg at 0.5, got {angle_half:.2f}"

    bpy.context.scene.morphrig.follow_head_rotation = 1.0
    assert abs(rot_con.influence - 1.0) < 1e-6
    bpy.context.view_layer.update()
    angle_full = math.degrees(rest_rot.rotation_difference(face_pb.matrix.to_quaternion()).angle)
    assert abs(angle_full - 45.0) < 1.0, f"Expected ~45 deg at 1.0, got {angle_full:.2f}"

    # Confirm translation follow at 0.0 rotation
    bpy.context.scene.morphrig.follow_head_rotation = 0.0
    head_pb.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
    head_pb.location = Vector((0.25, 0.0, 0.0))
    bpy.context.view_layer.update()
    pos_delta = face_pb.matrix.translation - rest_pos
    assert (pos_delta - Vector((0.25, 0.0, 0.0))).length < 1e-3, f"Expected head translation follow, got {pos_delta}"
    head_pb.location = Vector((0.0, 0.0, 0.0))
    rig_builder.remove_facial_board(bpy.context, rig_arm)

    # --- Standalone board mode ---
    standalone = rig_builder.build_facial_board(
        bpy.context,
        face_mesh,
        follow_head_bone=True,
        follow_head_rotation=0.0,
        separate_mouth_board=False,
        merge_into_mmr_rig=False,
    )
    assert standalone != rig_arm
    s_rot_con = standalone.constraints.get(rig_builder.FOLLOW_HEAD_ROT_CONSTRAINT_NAME)
    assert s_rot_con is not None and s_rot_con.type == "LIMIT_ROTATION"
    assert abs(s_rot_con.influence - 1.0) < 1e-6

    bpy.context.view_layer.update()
    s_rest_rot = standalone.matrix_world.to_quaternion().copy()
    s_rest_pos = standalone.matrix_world.translation.copy()

    head_pb.rotation_euler = Euler((math.radians(45.0), 0.0, 0.0), "XYZ")
    bpy.context.view_layer.update()
    s_angle_0 = math.degrees(s_rest_rot.rotation_difference(standalone.matrix_world.to_quaternion()).angle)
    assert s_angle_0 < 1.0, f"Standalone: expected ~0 deg at 0.0, got {s_angle_0:.2f}"

    rig_builder.set_follow_head_rotation(standalone, 0.5)
    bpy.context.view_layer.update()
    s_angle_half = math.degrees(s_rest_rot.rotation_difference(standalone.matrix_world.to_quaternion()).angle)
    assert 15.0 < s_angle_half < 30.0, f"Standalone: expected ~22.5 deg at 0.5, got {s_angle_half:.2f}"

    rig_builder.set_follow_head_rotation(standalone, 1.0)
    bpy.context.view_layer.update()
    s_angle_full = math.degrees(s_rest_rot.rotation_difference(standalone.matrix_world.to_quaternion()).angle)
    assert abs(s_angle_full - 45.0) < 1.0, f"Standalone: expected ~45 deg at 1.0, got {s_angle_full:.2f}"

    rig_builder.set_follow_head_rotation(standalone, 0.0)
    head_pb.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
    head_pb.location = Vector((0.3, 0.0, 0.0))
    bpy.context.view_layer.update()
    s_pos_delta = standalone.matrix_world.translation - s_rest_pos
    assert (s_pos_delta - Vector((0.3, 0.0, 0.0))).length < 1e-3, f"Standalone: expected translation follow, got {s_pos_delta}"
    print("[Stage 10] PASS: follow head rotation slider (0.0/0.5/1.0) works live for embedded & standalone")


def test_board_mode_2_onface_and_joystick():
    import json
    import math
    from mathutils import Euler, Vector
    import morphrig
    from morphrig import rig_builder, widget_factory

    _reset_scene()
    face_mesh, _mmd_arm, rig_arm = _build_two_armature_mmr_rig()
    for coll_name in ("Torso (Redirect)", "_parent"):
        coll = rig_arm.data.collections.new(coll_name)
        coll.assign(rig_arm.data.bones["head"])
    _mmd_arm.hide_set(True)

    # Snapshot host MMR bones & collections before Mode 2 build for non-collision audit.
    orig_mmr_bones = set(rig_arm.data.bones.keys())
    orig_mmr_colls = set(rig_arm.data.collections.keys())

    # EnumProperty exists and defaults to MODE_1
    assert hasattr(bpy.context.scene.morphrig, "board_mode")
    assert bpy.context.scene.morphrig.board_mode == "MODE_1"

    # --- 1. Embedded Mode 2 (without cheek keys first) ---
    # Remove blush/cheek keys if any exist in fixture
    for kb_name in list(face_mesh.data.shape_keys.key_blocks.keys()):
        if kb_name != "Basis" and morphrig.semantic_mapper.is_cheek_name(kb_name):
            face_mesh.shape_key_remove(face_mesh.data.shape_keys.key_blocks[kb_name])

    board_no_cheek = rig_builder.build_facial_board(
        bpy.context,
        face_mesh,
        follow_head_bone=True,
        follow_head_rotation=0.0,
        merge_into_mmr_rig=True,
        board_mode="MODE_2",
    )
    assert board_no_cheek == rig_arm
    assert rig_arm.get("morphrig_board_mode") == "MODE_2"
    assert "MorphRig_OF_Cheek_R" not in rig_arm.data.bones
    assert "MorphRig_OF_Cheek_L" not in rig_arm.data.bones
    assert "MorphRig_OF_Brow_Master_R" in rig_arm.data.bones
    assert "MorphRig_OF_Brow_In_R" in rig_arm.data.bones
    assert "MorphRig_OF_Brow_Mid_R" in rig_arm.data.bones
    assert "MorphRig_OF_Brow_Out_R" in rig_arm.data.bones
    assert "MorphRig_OF_Lid_Upper_L" in rig_arm.data.bones
    assert "MorphRig_OF_Lid_Lower_L" in rig_arm.data.bones
    assert "MorphRig_OF_Center_1" not in rig_arm.data.bones
    assert "MorphRig_OF_Mouth_Center" in rig_arm.data.bones
    assert "MorphRig_OF_Mouth_Corner_L" in rig_arm.data.bones
    assert "MorphRig_OF_Jaw" in rig_arm.data.bones
    assert not any("Eye_Goggle" in b or "Eye_Ring" in b for b in rig_arm.data.bones.keys())
    rig_builder.remove_facial_board(bpy.context, rig_arm)

    # --- 2. Embedded Mode 2 (WITH cheek keys) ---
    for _sk_name in ("cheek_R", "cheek_L"):
        _sk = face_mesh.shape_key_add(name=_sk_name)
        _sk.data[2].co.z += 0.01
    for name in ("眉上", "眉下", "怒り", "困る", "びっくり", "真面目", "星目", "照れ", "まばたき", "笑い", "じと目", "あ", "い", "う", "え", "お", "口角上げ右", "口角上げ左", "口角下げ右", "口角下げ左"):
        if face_mesh.data.shape_keys.key_blocks.get(name) is None:
            _sk = face_mesh.shape_key_add(name=name)
            _sk.data[2].co.z += 0.01

    board = rig_builder.build_facial_board(
        bpy.context,
        face_mesh,
        follow_head_bone=True,
        follow_head_rotation=0.0,
        merge_into_mmr_rig=True,
        board_mode="MODE_2",
    )
    assert board == rig_arm
    assert "MorphRig_OF_Cheek_R" in rig_arm.data.bones
    assert "MorphRig_OF_Cheek_L" in rig_arm.data.bones
    assert "MorphRig_OF_Brow_Master_R" in rig_arm.data.bones
    assert rig_arm.data.bones["MorphRig_OF_Brow_In_R"].parent == rig_arm.data.bones["MorphRig_OF_Brow_Master_R"]
    assert rig_arm.data.bones["MorphRig_OF_Brow_Mid_R"].parent == rig_arm.data.bones["MorphRig_OF_Brow_Master_R"]
    assert rig_arm.data.bones["MorphRig_OF_Brow_Out_R"].parent == rig_arm.data.bones["MorphRig_OF_Brow_Master_R"]
    assert "MorphRig_OF_Preset_1" in rig_arm.data.bones
    assert not any("Eye_Goggle" in b or "Eye_Ring" in b for b in rig_arm.data.bones.keys())
    assert "MorphRig_Joy_Eyebrows" in rig_arm.data.bones
    assert "MorphRig_Joy_Eyes" in rig_arm.data.bones
    assert "MorphRig_Joy_Mouth" in rig_arm.data.bones
    assert "MorphRig_Sld_Mouth_1" in rig_arm.data.bones
    assert "MorphRig_Sld_Mouth_2" in rig_arm.data.bones
    assert "MorphRig_Sld_Mouth_3" in rig_arm.data.bones
    assert "MorphRig_Joy_Corner_R" in rig_arm.data.bones
    assert "MorphRig_Joy_Corner_L" in rig_arm.data.bones

    # Non-collision audit: all added bones/collections strictly prefixed MorphRig_ / MorphRig:
    new_bones = set(rig_arm.data.bones.keys()) - orig_mmr_bones
    new_colls = set(rig_arm.data.collections.keys()) - orig_mmr_colls
    assert new_bones and all(b.startswith("MorphRig_") for b in new_bones), f"Non-prefixed bones: {[b for b in new_bones if not b.startswith('MorphRig_')]}"
    assert new_colls and all(c.startswith("MorphRig: ") for c in new_colls), f"Non-prefixed colls: {new_colls}"
    assert orig_mmr_bones.issubset(rig_arm.data.bones.keys())
    assert orig_mmr_colls.issubset(rig_arm.data.collections.keys())

    # On-face root is directly parented to head bone for exact pivot orbit even when side board follow_head_rotation=0.0
    head_pb = rig_arm.pose.bones["head"]
    joy_pivot_pb = rig_arm.pose.bones["MorphRig_Joystick_Pivot"]
    joy_root_pb = rig_arm.pose.bones[rig_builder.EMBEDDED_JOYSTICK_ROOT_NAME]
    of_root_pb = rig_arm.pose.bones[rig_builder.EMBEDDED_ONFACE_ROOT_NAME]
    joy_rot_con = joy_pivot_pb.constraints.get(rig_builder.FOLLOW_HEAD_ROT_CONSTRAINT_NAME)
    assert joy_rot_con is not None and joy_rot_con.type == "CHILD_OF" and abs(joy_rot_con.influence - 0.0) < 1e-6
    assert joy_root_pb.parent == joy_pivot_pb
    assert of_root_pb.parent == head_pb, "Embedded on-face root MUST be directly parented to head bone"
    assert of_root_pb.bone.hide is True, "Embedded on-face root stick bone should be hidden"
    assert rig_arm.data.bones["MorphRig_OF_Mouth_Center"].hide is False, "Child on-face bones must stay visible"
    assert rig_arm.data.bones[rig_builder.EMBEDDED_ONFACE_ROOT_NAME].use_inherit_rotation is True

    bpy.context.view_layer.update()
    joy_rest_rot = joy_root_pb.matrix.to_quaternion().copy()
    joy_rest_pos = joy_root_pb.matrix.translation.copy()
    of_rest_rot = of_root_pb.matrix.to_quaternion().copy()
    of_rest_pos = of_root_pb.matrix.translation.copy()
    head_rest_rot = head_pb.matrix.to_quaternion().copy()
    head_pivot = head_pb.head.copy()

    head_pb.rotation_mode = "XYZ"
    head_pb.rotation_euler = Euler((math.radians(40.0), 0.0, 0.0), "XYZ")
    bpy.context.view_layer.update()
    joy_angle = math.degrees(joy_rest_rot.rotation_difference(joy_root_pb.matrix.to_quaternion()).angle)
    joy_drift = (joy_root_pb.matrix.translation - joy_rest_pos).length
    of_angle = math.degrees(of_rest_rot.rotation_difference(of_root_pb.matrix.to_quaternion()).angle)
    head_rot_delta = head_pb.matrix.to_quaternion() @ head_rest_rot.inverted()
    expected_of_pos = head_pivot + (head_rot_delta @ (of_rest_pos - head_pivot))
    of_orbit_err = (of_root_pb.matrix.translation - expected_of_pos).length
    assert joy_angle < 1.0, f"Mode2 side board should stay upright at 0.0, got {joy_angle:.2f}"
    assert joy_drift < 1e-4, f"Mode2 side board should have zero tail swing, got {joy_drift:.5f}"
    assert abs(of_angle - 40.0) < 1.0, f"Mode2 on-face rig MUST follow head rotation (40 deg), got {of_angle:.2f}"
    assert of_orbit_err < 1e-4, f"Mode2 on-face root MUST orbit rigidly around head pivot, err={of_orbit_err:.6f}"

    # Live slider change still never touches on-face parenting or rotation
    rig_builder.set_follow_head_rotation(rig_arm, 0.5)
    assert abs(joy_rot_con.influence - 0.5) < 1e-6
    assert of_root_pb.parent == head_pb

    # Driver evaluation sanity (Mouth joystick + Mouth slider A + dual-mode additive Blink)
    bindings = json.loads(rig_arm["morphrig_driver_bindings"])
    joy_mouth_pb = rig_arm.pose.bones["MorphRig_Joy_Mouth"]
    sld1_pb = rig_arm.pose.bones["MorphRig_Sld_Mouth_1"]
    a_binding = next((b for b in bindings if b["bone"] == "MorphRig_Sld_Mouth_1"), None)
    assert a_binding is not None, "Expected vowel A slider binding on MorphRig_Sld_Mouth_1"
    sld1_pb.location.x = a_binding["travel"]
    i_binding = next((b for b in bindings if b["bone"] == "MorphRig_Joy_Mouth" and b["axis"] == "LOC_X" and b["direction"] > 0), None)
    assert i_binding is not None, "Expected vowel I joystick binding on MorphRig_Joy_Mouth"
    joy_mouth_pb.location.x = i_binding["travel"]
    bpy.context.view_layer.update()
    assert abs(face_mesh.data.shape_keys.key_blocks[a_binding["shape_key"]].value - 1.0) < 0.05
    assert abs(face_mesh.data.shape_keys.key_blocks[i_binding["shape_key"]].value - 1.0) < 0.05

    # Live Pose Sync defaults to True; Sync Keyframes defaults to False.
    assert bpy.context.scene.morphrig.sync_mode2_live is True
    assert bpy.context.scene.morphrig.sync_mode2_controls is False

    # Bi-directional live sync test (max(...) driver = zero doubling + depsgraph sync + keyframe propagation)
    blink_entries = [
        b for b in bindings
        if b["shape_key"] == "まばたき" and b["bone"] in ("MorphRig_Joy_Eyes", "MorphRig_OF_Lid_Upper_L", "MorphRig_OF_Lid_Upper_R")
    ]
    joy_blink = next((b for b in blink_entries if b["bone"] == "MorphRig_Joy_Eyes"), None)
    of_blink = next((b for b in blink_entries if b["bone"].startswith("MorphRig_OF_Lid_Upper_")), None)
    if joy_blink is not None and of_blink is not None:
        blink_fc = next(
            fc for fc in face_mesh.data.shape_keys.animation_data.drivers
            if 'key_blocks["まばたき"]' in fc.data_path
        )
        assert blink_fc.driver.is_simple_expression is True, "Multi-source driver must remain C-native simple expression"

        joy_eyes_pb = rig_arm.pose.bones["MorphRig_Joy_Eyes"]
        of_lid_pb = rig_arm.pose.bones[of_blink["bone"]]
        joy_eyes_pb.location.y = 0.0
        of_lid_pb.location.y = 0.0

        # State 1: both Live Pose Sync and Sync Keyframes OFF -> no mirroring at all.
        bpy.context.scene.morphrig.sync_mode2_live = False
        bpy.context.scene.morphrig.sync_mode2_controls = False
        rig_builder.clear_mode2_sync_cache()
        morphrig._on_depsgraph_update_post(bpy.context.scene)
        of_lid_pb.location.y = 0.4 * of_blink["travel"] * of_blink["direction"]
        morphrig._on_depsgraph_update_post(bpy.context.scene)
        assert abs(joy_eyes_pb.location.y) < 1e-5, (
            "Live mirroring must stay inactive when both sync_mode2_live and sync_mode2_controls are False"
        )
        of_lid_pb.location.y = 0.0

        # State 2: Live Pose Sync ON, Sync Keyframes OFF -> mirrors pose, no keyframe propagation.
        bpy.context.scene.morphrig.sync_mode2_live = True
        bpy.context.scene.morphrig.sync_mode2_controls = False
        bpy.context.scene.frame_set(3)
        rig_builder.clear_mode2_sync_cache()
        morphrig._on_depsgraph_update_post(bpy.context.scene)
        of_lid_pb.location.y = 0.4 * of_blink["travel"] * of_blink["direction"]
        of_lid_pb.keyframe_insert(data_path="location", index=1, frame=3.0)
        morphrig._on_depsgraph_update_post(bpy.context.scene)
        bpy.context.view_layer.update()
        expected_joy_off = 0.4 * joy_blink["travel"] * joy_blink["direction"]
        assert abs(joy_eyes_pb.location.y - expected_joy_off) < 1e-4, (
            f"Expected live sync to {expected_joy_off} when sync_mode2_live is True, got {joy_eyes_pb.location.y}"
        )
        assert not rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Eyes", 1, 3.0), (
            "Keyframe propagation must stay inactive when sync_mode2_controls is False"
        )

        # Reset and enable State 3 (both ON) -> baseline clears cleanly with zero jump.
        rig_builder.clear_board_keyframes(rig_arm)
        of_lid_pb.location.y = 0.0
        joy_eyes_pb.location.y = 0.0
        bpy.context.scene.morphrig.sync_mode2_controls = True
        morphrig._on_depsgraph_update_post(bpy.context.scene)

        # On-Face -> External Board (0.6)
        of_lid_pb.location.y = 0.6 * of_blink["travel"] * of_blink["direction"]
        morphrig._on_depsgraph_update_post(bpy.context.scene)
        bpy.context.view_layer.update()
        expected_joy_y = 0.6 * joy_blink["travel"] * joy_blink["direction"]
        assert abs(joy_eyes_pb.location.y - expected_joy_y) < 1e-4, f"Expected joy sync to {expected_joy_y}, got {joy_eyes_pb.location.y}"
        assert abs(face_mesh.data.shape_keys.key_blocks["まばたき"].value - 0.6) < 0.05, (
            f"Expected exact 0.6 (zero doubling), got {face_mesh.data.shape_keys.key_blocks['まばたき'].value}"
        )

        # External Board -> On-Face (0.25) with keyframe propagation when source is keyed
        bpy.context.scene.frame_set(5)
        joy_eyes_pb.location.y = 0.25 * joy_blink["travel"] * joy_blink["direction"]
        joy_eyes_pb.keyframe_insert(data_path="location", index=1, frame=5.0)
        morphrig._on_depsgraph_update_post(bpy.context.scene)
        bpy.context.view_layer.update()
        expected_of_y = 0.25 * of_blink["travel"] * of_blink["direction"]
        assert abs(of_lid_pb.location.y - expected_of_y) < 1e-4, f"Expected on-face sync to {expected_of_y}, got {of_lid_pb.location.y}"
        assert abs(face_mesh.data.shape_keys.key_blocks["まばたき"].value - 0.25) < 0.05, (
            f"Expected exact 0.25 (zero doubling), got {face_mesh.data.shape_keys.key_blocks['まばたき'].value}"
        )
        assert rig_builder._bone_has_location_keyframe(rig_arm, of_blink["bone"], 1, 5.0), (
            "Expected synced peer bone to receive propagated keyframe at frame 5"
        )

        # Quick Preset exclusion from sync: moving Preset_1 must NOT pull Joy_Eyes
        joy_eyes_before = float(joy_eyes_pb.location.y)
        preset1_pb = rig_arm.pose.bones.get("MorphRig_OF_Preset_1")
        if preset1_pb is not None and not preset1_pb.bone.hide:
            preset1_pb.location.y = 0.01
            morphrig._on_depsgraph_update_post(bpy.context.scene)
            assert abs(float(joy_eyes_pb.location.y) - joy_eyes_before) < 1e-5, (
                "Quick Preset must be excluded from sync_mode2_controls"
            )
            preset1_pb.location.y = 0.0

        # Reset to 0.0 and verify operator coupling before restoring defaults.
        joy_eyes_pb.location.y = 0.0
        morphrig._on_depsgraph_update_post(bpy.context.scene)
        bpy.context.view_layer.update()
        assert abs(of_lid_pb.location.y) < 1e-4
        assert abs(face_mesh.data.shape_keys.key_blocks["まばたき"].value) < 0.05
        rig_builder.clear_board_keyframes(rig_arm)

        bpy.context.scene.morphrig.sync_mode2_live = True
        bpy.context.scene.morphrig.sync_mode2_controls = True
        bpy.ops.morphrig.toggle_mode2_live_sync()
        assert bpy.context.scene.morphrig.sync_mode2_live is False
        assert bpy.context.scene.morphrig.sync_mode2_controls is False

        bpy.ops.morphrig.toggle_mode2_sync()
        assert bpy.context.scene.morphrig.sync_mode2_controls is True
        assert bpy.context.scene.morphrig.sync_mode2_live is True

        bpy.context.scene.morphrig.sync_mode2_live = True
        bpy.context.scene.morphrig.sync_mode2_controls = False

    # Regression: manual 'I' keyframe AFTER live drag debounce must still propagate to peer.
    of_mouth_pb = rig_arm.pose.bones.get("MorphRig_OF_Mouth_Center")
    joy_mouth_pb = rig_arm.pose.bones.get("MorphRig_Joy_Mouth")
    if of_mouth_pb is not None and joy_mouth_pb is not None:
        saved_frame = int(bpy.context.scene.frame_current)
        saved_of_loc = of_mouth_pb.location.copy()
        saved_joy_loc = joy_mouth_pb.location.copy()
        a_pb = rig_arm.pose.bones.get(a_binding["bone"]) if a_binding is not None else None
        saved_a_loc = a_pb.location.copy() if a_pb is not None else None
        rig_builder.clear_board_keyframes(rig_arm)
        rig_builder.clear_mode2_sync_cache(rig_arm.name)
        bpy.context.scene.morphrig.sync_mode2_live = True
        bpy.context.scene.morphrig.sync_mode2_controls = True
        bpy.context.scene.tool_settings.use_keyframe_insert_auto = False
        bpy.context.scene.frame_current = 12
        of_mouth_pb.location.y = 0.0
        joy_mouth_pb.location.y = 0.0
        rig_builder.sync_mode2_controls(bpy.context.scene)

        # Simulate drag followed by 50 ms live sync BEFORE pressing 'I'
        of_mouth_b = next(
            (b for b in bindings if b["bone"] == "MorphRig_OF_Mouth_Center" and b["axis"] == "LOC_Y" and b["direction"] > 0),
            None,
        )
        if of_mouth_b is not None:
            of_mouth_pb.location.y = 0.5 * of_mouth_b["travel"] * of_mouth_b["direction"]
            rig_builder.sync_mode2_controls(bpy.context.scene)
            assert abs(float(joy_mouth_pb.location.y)) > 1e-4, "Live pose sync must move Joy_Mouth"
            assert not rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Mouth", 1, 12.0)

            # Press 'I' without changing location -> real depsgraph Action-dirty detection must fire
            dg_seen_dirty = set()
            dg_seen_action = set()

            def _dg_probe(scene, dg=None):
                if dg is not None:
                    db, ab = morphrig._collect_dirty_m2_boards(scene, dg, {rig_arm.name}, True)
                    dg_seen_dirty.update(db)
                    dg_seen_action.update(ab)

            bpy.app.handlers.depsgraph_update_post.append(_dg_probe)
            try:
                of_mouth_pb.keyframe_insert(data_path="location", frame=12.0)
                bpy.context.view_layer.update()
            finally:
                if _dg_probe in bpy.app.handlers.depsgraph_update_post:
                    bpy.app.handlers.depsgraph_update_post.remove(_dg_probe)
            assert rig_arm.name in dg_seen_dirty, (
                f"Real depsgraph must mark {rig_arm.name} dirty on keyframe_insert"
            )
            assert rig_arm.name in dg_seen_action, (
                f"Real depsgraph must mark {rig_arm.name} action-dirty on keyframe_insert"
            )
            rig_builder.sync_mode2_controls(bpy.context.scene, action_dirty_boards=dg_seen_action)
            assert rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Mouth", 1, 12.0), (
                "Manual 'I' keyframe after drag debounce must propagate to MorphRig_Joy_Mouth at frame 12"
            )

            # Press 'I' on a rest-pose (0.0) frame at frame 1
            bpy.context.scene.frame_current = 1
            of_mouth_pb.location.y = 0.0
            rig_builder.sync_mode2_controls(bpy.context.scene)
            of_mouth_pb.keyframe_insert(data_path="location", frame=1.0)
            rig_builder.sync_mode2_controls(bpy.context.scene, action_dirty_boards={rig_arm.name})
            assert rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Mouth", 1, 1.0), (
                "Manual rest-pose 'I' keyframe must propagate to MorphRig_Joy_Mouth at frame 1"
            )

            # Rapid frame switch: insert at frame 8, jump playhead to frame 15 BEFORE sync runs
            bpy.context.scene.frame_current = 8
            of_mouth_pb.location.y = 0.6 * of_mouth_b["travel"] * of_mouth_b["direction"]
            of_mouth_pb.keyframe_insert(data_path="location", frame=8.0)
            bpy.context.scene.frame_current = 15
            rig_builder.sync_mode2_controls(
                bpy.context.scene,
                action_dirty_boards={rig_arm.name},
                action_dirty_frames={rig_arm.name: {8.0}},
            )
            assert rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Mouth", 1, 8.0), (
                "Captured frame 8 keyframe must propagate even after playhead jumped to frame 15"
            )

            # Delete keyframe at frame 8 -> peer keyframe at frame 8 must also be deleted
            bpy.context.scene.frame_current = 8
            of_mouth_pb.keyframe_delete(data_path="location", index=1, frame=8.0)
            rig_builder.sync_mode2_controls(
                bpy.context.scene,
                action_dirty_boards={rig_arm.name},
                action_dirty_frames={rig_arm.name: {8.0}},
            )
            assert not rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Mouth", 1, 8.0), (
                "Deleting keyframe on source bone at frame 8 must delete peer keyframe at frame 8"
            )

            # Off-playhead delete on fresh frame 20 (playhead at frame 1) including leftover locked/rot/scale keys
            bpy.context.scene.frame_current = 20
            of_mouth_pb.location.y = 0.7 * of_mouth_b["travel"] * of_mouth_b["direction"]
            of_mouth_pb.keyframe_insert(data_path="location", index=1, frame=20.0)
            rig_builder.sync_mode2_controls(bpy.context.scene, action_dirty_boards={rig_arm.name})
            assert rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Mouth", 1, 20.0)
            # Simulate user having pressed 'I' on Joy_Mouth Y (creating locked loc Z + rot + scale keys)
            joy_mouth_pb.keyframe_insert(data_path="location", index=1, frame=20.0)
            joy_mouth_pb.keyframe_insert(data_path="location", index=2, frame=20.0)
            joy_mouth_pb.keyframe_insert(data_path="rotation_euler", frame=20.0)
            joy_mouth_pb.keyframe_insert(data_path="scale", frame=20.0)
            bpy.context.scene.frame_current = 1
            of_mouth_pb.keyframe_delete(data_path="location", index=1, frame=20.0)
            rig_builder.sync_mode2_controls(bpy.context.scene, action_dirty_boards={rig_arm.name})
            assert not rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Mouth", 1, 20.0), (
                "Off-playhead Dope Sheet delete at frame 20 must delete peer keyframe at frame 20"
            )
            joy_leftover = [
                fc.data_path
                for fc in morphrig.compat.iter_action_fcurves(rig_arm.animation_data.action)
                if '"MorphRig_Joy_Mouth"' in fc.data_path
                and rig_builder._find_keyframe_index_bisect(fc.keyframe_points, 20.0) >= 0
            ]
            assert not joy_leftover, f"Leftover peer keys at frame 20: {joy_leftover}"
            assert rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Mouth", 1, 1.0), (
                "Unrelated keyframe at frame 1 must stay intact"
            )

            # Seeded snapshot must catch VERY FIRST on-face -> board AND board -> on-face delete after cache clear
            rig_builder.clear_mode2_sync_cache(rig_arm.name)
            assert rig_builder.seed_mode2_action_snapshots(bpy.context.scene) >= 1
            of_mouth_pb.keyframe_delete(data_path="location", index=1, frame=1.0)
            rig_builder.sync_mode2_controls(bpy.context.scene, action_dirty_boards={rig_arm.name})
            assert not rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Mouth", 1, 1.0), (
                "First on-face delete after snapshot seed must delete peer board keyframe"
            )

        rig_builder.clear_board_keyframes(rig_arm)
        of_mouth_pb.location = saved_of_loc
        joy_mouth_pb.location = saved_joy_loc
        if a_pb is not None and saved_a_loc is not None:
            a_pb.location = saved_a_loc
        bpy.context.scene.frame_current = saved_frame
        rig_builder.clear_mode2_sync_cache(rig_arm.name)
        bpy.context.scene.morphrig.sync_mode2_live = True
        bpy.context.scene.morphrig.sync_mode2_controls = False

    # Compound multi-shape-key Quick Presets (8 presets) + procedural icon widgets
    preset_bones = [f"MorphRig_OF_Preset_{i}" for i in range(1, 9)]
    for pb_name in preset_bones:
        assert pb_name in rig_arm.data.bones, f"Missing preset bone {pb_name}"
        wgt = rig_arm.pose.bones[pb_name].custom_shape
        assert wgt is not None and "OFPreset" in wgt.name
        assert len(wgt.data.edges) > 12, f"Preset widget {wgt.name} should include pictogram icon edges"
    p1_keys = {b["shape_key"] for b in bindings if b["bone"] == "MorphRig_OF_Preset_1"}
    assert len(p1_keys) >= 2, f"Expected compound preset_1 to drive >=2 shape keys, got {p1_keys}"

    # Split-L/R-only model: compound presets must bind BOTH L & R (except unilateral Wink)
    lr_only_slots = [
        morphrig.semantic_mapper.map_shape_key(n)
        for n in ("笑い2左", "笑い2右", "にこり左", "にこり右", "口角上げ左", "口角上げ右", "ウィンク", "ウィンク右")
    ]
    lr_presets = {p["id"]: [s.shape_key_name for s in p["slots"]] for p in rig_builder._mode2_build_compound_presets(lr_only_slots)}
    assert {"笑い2左", "笑い2右", "にこり左", "にこり右", "口角上げ左", "口角上げ右"}.issubset(set(lr_presets["happy"])), (
        f"Happy preset must drive both L & R on split-only models, got {lr_presets['happy']}"
    )
    assert ("ウィンク" in lr_presets["smug"]) != ("ウィンク右" in lr_presets["smug"]), (
        f"Smug wink preset should stay unilateral (1 eye), got {lr_presets['smug']}"
    )

    # Nose-bridge center pill icons + mouth rect lip-split line
    assert "OFCenterFurrow" in rig_arm.pose.bones["MorphRig_OF_Center_1"].custom_shape.name
    assert "OFCenterStar" in rig_arm.pose.bones["MorphRig_OF_Center_2"].custom_shape.name
    assert "OFCenterBlush" in rig_arm.pose.bones["MorphRig_OF_Center_3"].custom_shape.name
    assert len(rig_arm.pose.bones["MorphRig_OF_Mouth_Center"].custom_shape.data.edges) == 5

    # Strict dynamic axis locking & directional bounds on on-face controllers
    p1_pb = rig_arm.pose.bones["MorphRig_OF_Preset_1"]
    assert tuple(p1_pb.lock_location) == (True, False, True), f"Preset_1 should lock X/Z, got {tuple(p1_pb.lock_location)}"
    p1_lim = p1_pb.constraints.get(rig_builder.LIMIT_CONSTRAINT_NAME)
    assert p1_lim is not None and p1_lim.min_y == 0.0 and p1_lim.max_y > 0.0

    jaw_pb = rig_arm.pose.bones["MorphRig_OF_Jaw"]
    assert tuple(jaw_pb.lock_location) == (True, False, True), f"Jaw should lock X/Z, got {tuple(jaw_pb.lock_location)}"
    jaw_lim = jaw_pb.constraints.get(rig_builder.LIMIT_CONSTRAINT_NAME)
    assert jaw_lim is not None and jaw_lim.max_y == 0.0 and jaw_lim.min_y < 0.0

    mc_pb = rig_arm.pose.bones["MorphRig_OF_Mouth_Center"]
    assert tuple(mc_pb.lock_location) == (False, False, True), "Mouth_Center must keep 2D X+Y unlocked"
    mcor_pb = rig_arm.pose.bones["MorphRig_OF_Mouth_Corner_R"]
    assert tuple(mcor_pb.lock_location) == (False, False, True), "Mouth_Corner_R must keep 2D X+Y unlocked"
    bm_pb = rig_arm.pose.bones["MorphRig_OF_Brow_Master_R"]
    assert tuple(bm_pb.lock_location) == (False, False, True), "Brow_Master_R must keep 2D X+Y unlocked"

    # Adaptive max-4-column overflow bank layout tests (36 keys <= 3 cols, 80 keys capped at 4 cols)
    sm_cls = morphrig.semantic_mapper.ControlSlot
    many_slots_36 = [
        sm_cls(row="Extra", display_label=f"Morph {i:02d}", side="", shape_key_name=f"morph_{i:02d}", priority=100 + i)
        for i in range(36)
    ]
    ov_36 = rig_builder._plan_mode2_overflow_bank(many_slots_36, set(), rig_builder._plan_mode2_metrics(1.0))
    assert 2 <= ov_36["num_cols"] <= 3, f"Expected 2-3 cols for 36 keys, got {ov_36['num_cols']}"
    assert "(cont.)" in " ".join(lbl.text for lbl in ov_36["labels"])

    many_slots_80 = [
        sm_cls(row="Eyes" if i % 2 == 0 else "Lips", display_label=f"Smile {i:02d}", side="", shape_key_name=f"m_{i:02d}", priority=100 + i)
        for i in range(80)
    ]
    ov_80 = rig_builder._plan_mode2_overflow_bank(many_slots_80, set(), rig_builder._plan_mode2_metrics(1.0))
    assert ov_80["num_cols"] == 4, f"Expected strictly 4 cols for 80 keys, got {ov_80['num_cols']}"
    assert ov_80["min_z"] < 0.0, f"Expected 80-key 4-col bank to extend slightly below 0.0, got {ov_80['min_z']}"

    # P3: All static Mode 2 joystick & overflow track frames must be merged into
    # WGT_MorphRig_M2_Board_Frame_* (zero static MorphRig_Frame_* bones), while
    # overflow slider handles keep shared icon cap widgets with wire_width == 2.0.
    static_frame_bones = [pb.name for pb in rig_arm.pose.bones if pb.name.startswith("MorphRig_Frame_")]
    assert not static_frame_bones, f"Static Mode 2 frame bones should be merged into board frame: {static_frame_bones}"
    ov_sld_bones = [pb for pb in rig_arm.pose.bones if pb.name.startswith("MorphRig_Sld_Extra_")]
    assert ov_sld_bones, "Expected overflow slider bones"
    ov_sld_pb = ov_sld_bones[0]
    assert ov_sld_pb.custom_shape is not None and "_Cap_" in ov_sld_pb.custom_shape.name
    assert ov_sld_pb.custom_shape.data.vertices and len(ov_sld_pb.custom_shape.data.vertices) >= 9
    if hasattr(ov_sld_pb, "custom_shape_wire_width"):
        assert abs(ov_sld_pb.custom_shape_wire_width - 2.0) < 1e-4

    merged_frame_wgt = joy_root_pb.custom_shape
    assert merged_frame_wgt is not None and merged_frame_wgt.name.startswith("WGT_MorphRig_M2_Board_Frame_")
    # Outer border (4) + 3 quad boxes (24) + 3 mouth tracks (6) + corner box (10) + 4 verts per overflow track
    expected_min_verts = 4 + 24 + 6 + 10 + 4 * len(ov_sld_bones)
    assert len(merged_frame_wgt.data.vertices) == expected_min_verts, (
        f"Expected {expected_min_verts} merged frame verts, got {len(merged_frame_wgt.data.vertices)}"
    )

    # P1/P2: Pre-compiled sync table, target_boards filter, and MMR/UI cache invalidation
    compiled_tbl = rig_builder._get_compiled_m2_sync_table(rig_arm)
    assert compiled_tbl is not None and len(compiled_tbl[2]) >= 1
    assert rig_builder.sync_mode2_controls(bpy.context.scene, target_boards={rig_arm.name}) == 0
    info_a = morphrig.mmr_bridge.detect_mmr_rig_info(face_mesh)
    info_b = morphrig.mmr_bridge.detect_mmr_rig_info(face_mesh)
    assert info_a is info_b, "detect_mmr_rig_info should return cached result on repeat calls"
    morphrig.mmr_bridge.invalidate_mmr_cache()
    info_c = morphrig.mmr_bridge.detect_mmr_rig_info(face_mesh)
    assert info_c is not info_a, "invalidate_mmr_cache should force fresh detection"
    assert morphrig.ui_panel._find_board_in_scene(bpy.context, face_mesh) == rig_arm

    # KuchiSync passthrough releases & rebinds Mode 2 vowel keys
    vowel_keys = json.loads(rig_arm["morphrig_vowel_keys"])
    assert vowel_keys, "Expected vowel keys registered in Mode 2"
    rig_builder.set_kuchisync_passthrough(rig_arm, face_mesh, enabled=True)
    bpy.context.view_layer.update()
    assert rig_arm.get("morphrig_kuchisync_passthrough") is True
    for fc in face_mesh.data.shape_keys.animation_data.drivers if face_mesh.data.shape_keys.animation_data else []:
        for vk in vowel_keys:
            assert f'key_blocks["{vk}"]' not in fc.data_path, f"Vowel key {vk} still driven during passthrough"
    rig_builder.set_kuchisync_passthrough(rig_arm, face_mesh, enabled=False)
    bpy.context.view_layer.update()
    assert rig_arm.get("morphrig_kuchisync_passthrough") is False
    assert abs(face_mesh.data.shape_keys.key_blocks[a_binding["shape_key"]].value - 1.0) < 0.05

    # 100% shape key coverage audit (every scanned/enabled slot must have a live driver)
    expected_slots = morphrig.semantic_mapper.scan_mesh_shape_keys(face_mesh, include_emotes=True, include_unmapped=False)
    expected_keys = {s.shape_key_name for s in expected_slots}
    bound_keys = {b["shape_key"] for b in bindings}
    assert bound_keys == expected_keys, f"Missing drivers for Mode 2 keys: {expected_keys - bound_keys}"

    # Cache test for active shape key scan
    sm_mod = morphrig.semantic_mapper
    sm_mod.invalidate_active_shape_key_cache()
    assert sm_mod._find_active_shape_key_names(face_mesh) is not None
    assert len(sm_mod._ACTIVE_SHAPE_KEY_CACHE) >= 1
    sm_mod.invalidate_active_shape_key_cache()
    assert len(sm_mod._ACTIVE_SHAPE_KEY_CACHE) == 0

    # Binary-search + Mode 2 filtered lookup, Bake Keyframes (Sparse/Dense), and Facial Rig Layers (L/R + Solo)
    of_mouth_pb = rig_arm.pose.bones.get("MorphRig_OF_Mouth_Center")
    joy_mouth_pb = rig_arm.pose.bones.get("MorphRig_Joy_Mouth")
    if of_mouth_pb is not None and joy_mouth_pb is not None:
        rig_builder.clear_board_keyframes(rig_arm)
        of_o_b = next(
            (b for b in bindings if b["bone"] == "MorphRig_OF_Mouth_Center" and b["axis"] == "LOC_Y" and b["direction"] > 0),
            None,
        )
        if of_o_b is not None:
            for fr, ratio in ((1, 0.0), (5, 0.5), (10, 1.0)):
                of_mouth_pb.location.y = ratio * of_o_b["travel"] * of_o_b["direction"]
                of_mouth_pb.keyframe_insert(data_path="location", index=1, frame=float(fr))
            compiled_t = rig_builder._get_compiled_m2_sync_table(rig_arm)
            keyed_f5 = rig_builder._collect_keyed_channels_at_frame(rig_arm, 5.0, target_channels=compiled_t[1])
            assert ("MorphRig_OF_Mouth_Center", 1) in keyed_f5
            assert rig_builder._get_fcurve_value_at_frame(rig_arm, "MorphRig_OF_Mouth_Center", 1, 10.0) is not None

            # Sparse bake OF -> Board
            res_sparse = rig_builder.bake_mode2_keyframes(
                bpy.context.scene,
                rig_arm,
                direction="OF_TO_BOARD",
                mode="SPARSE",
                frame_range="ACTION",
                disable_live_sync=False,
            )
            assert res_sparse["keyframes"] >= 3
            assert rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Mouth", 1, 5.0)
            assert not rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_Joy_Mouth", 1, 3.0)

            # Dense bake Board -> OF + disable_live_sync
            bpy.context.scene.morphrig.sync_mode2_live = True
            bpy.context.scene.morphrig.sync_mode2_controls = True
            res_dense = rig_builder.bake_mode2_keyframes(
                bpy.context.scene,
                rig_arm,
                direction="BOARD_TO_OF",
                mode="DENSE",
                frame_range="ACTION",
                disable_live_sync=True,
            )
            assert res_dense["frames"] == 10
            assert rig_builder._bone_has_location_keyframe(rig_arm, "MorphRig_OF_Mouth_Center", 1, 3.0)
            assert bpy.context.scene.morphrig.sync_mode2_live is False
            assert bpy.context.scene.morphrig.sync_mode2_controls is False
            bpy.context.scene.morphrig.sync_mode2_live = True
            rig_builder.clear_board_keyframes(rig_arm)

    # Rig Layers: BOARD (with label visibility), ONFACE, Brow.L/R, Eye.L/R, Mouth, Extras + Solo
    for lid in ("BOARD", "ONFACE", "BROW_L", "BROW_R", "EYE_L", "EYE_R", "MOUTH", "EXTRAS"):
        assert rig_builder.get_mode2_layer_state(rig_arm, lid) is True, f"Layer {lid} should start visible"
    rig_builder.toggle_mode2_rig_layer(bpy.context.scene, rig_arm, "BOARD")
    assert rig_builder.get_mode2_layer_state(rig_arm, "BOARD") is False
    for lname in json.loads(rig_arm.get("morphrig_labels_objects", "[]")):
        lobj = bpy.context.scene.objects.get(lname)
        if lobj is not None:
            assert lobj.hide_viewport is True, "Board label must hide with BOARD layer"
    rig_builder.toggle_mode2_rig_layer(bpy.context.scene, rig_arm, "BOARD")
    assert rig_builder.get_mode2_layer_state(rig_arm, "BOARD") is True

    rig_builder.solo_mode2_rig_layer(bpy.context.scene, rig_arm, "BROW_L")
    assert rig_builder.is_mode2_layer_solo(rig_arm, "BROW_L") is True
    assert rig_builder.get_mode2_layer_state(rig_arm, "BROW_L") is True
    assert rig_builder.get_mode2_layer_state(rig_arm, "BROW_R") is False
    assert rig_builder.get_mode2_layer_state(rig_arm, "EYE_L") is False
    assert rig_builder.get_mode2_layer_state(rig_arm, "BOARD") is False
    # Clicking solo again restores all MorphRig layers
    rig_builder.solo_mode2_rig_layer(bpy.context.scene, rig_arm, "BROW_L")
    assert rig_builder.get_mode2_layer_state(rig_arm, "BROW_R") is True
    assert rig_builder.get_mode2_layer_state(rig_arm, "BOARD") is True

    # Specific labels & zero-duplicate auto-disambiguator check
    sm = morphrig.semantic_mapper
    assert sm.map_shape_key("眼角上").display_label == "Eye Corner Up"
    assert sm.map_shape_key("眼角下").display_label == "Eye Corner Dn"
    assert sm.map_shape_key("下眼上").display_label == "Lower Lid Up"
    assert sm.map_shape_key("ぺろっ").display_label == "Tongue Out"
    assert sm.map_shape_key("てへぺろ").display_label == "Tongue Side"
    assert sm.map_shape_key("舌広げ").display_label == "Tongue Wide"
    assert sm.map_shape_key("口上").display_label == "Mouth Up"
    assert sm.map_shape_key("口下").display_label == "Mouth Down"
    shift_l = sm.map_shape_key("口左")
    assert shift_l.display_label == "Mouth Shift" and shift_l.side == "L"
    shift_r = sm.map_shape_key("口右")
    assert shift_r.display_label == "Mouth Shift" and shift_r.side == "R"
    assert sm.map_shape_key("口").display_label == "Mouth Open"

    # Auto-disambiguator must strip trailing numbers ("Smile 2" collision -> "Smile 3", not "Smile 2 2")
    dup_mesh_data = bpy.data.meshes.new("DupLabelTest")
    dup_mesh_data.from_pydata([(0.0, 0.0, 0.0)], [], [])
    dup_obj = bpy.data.objects.new("DupLabelTest", dup_mesh_data)
    bpy.context.scene.collection.objects.link(dup_obj)
    for sk_name in ("Basis", "ワ2", "にやり2", "怒り目2"):
        _sk = dup_obj.shape_key_add(name=sk_name, from_mix=False)
        if sk_name != "Basis":
            _sk.data[0].co.z += 0.01
    dup_slots = sm.scan_mesh_shape_keys(dup_obj, include_emotes=True, include_unmapped=True)
    dup_labels = [s.display_label for s in dup_slots]
    assert "Smile 2 2" not in dup_labels, f"Got ugly label in {dup_labels}"
    assert "Smile 2" in dup_labels and "Smile 3" in dup_labels, f"Expected Smile 2 & Smile 3 in {dup_labels}"
    assert "Sharp 2" in dup_labels, f"Expected 怒り目2 -> Sharp 2 in {dup_labels}"
    bpy.data.objects.remove(dup_obj, do_unlink=True)
    bpy.data.meshes.remove(dup_mesh_data)

    # Outer board frame widget must be assigned and selectable on MorphRig_Joystick_Root
    assert joy_root_pb.custom_shape is not None
    assert joy_root_pb.custom_shape.name.startswith("WGT_MorphRig_M2_Board_Frame_")
    assert joy_root_pb.bone.hide_select is False

    # Overflow 2-column spacing must avoid label-to-diamond collision
    m_metrics = rig_builder._plan_mode2_metrics(1.0)
    ov_plan = rig_builder._plan_mode2_overflow_bank(expected_slots, set(), m_metrics)
    if ov_plan["items"]:
        min_needed = ov_plan["travel"] + ov_plan["label_pad"] + ov_plan["est_label_w"] + ov_plan["diamond_r"]
        assert ov_plan["col_step"] > min_needed, f"Overflow col_step {ov_plan['col_step']} <= needed {min_needed}"

    # Round-trip Detach from MMR rig -> standalone (preserving pose) -> re-Merge into MMR rig
    test_fader_name = "MorphRig_Joy_Mouth" if "MorphRig_Joy_Mouth" in rig_arm.pose.bones else None
    saved_val = 0.015
    if test_fader_name is not None:
        rig_arm.pose.bones[test_fader_name].location.y = saved_val
        bpy.context.view_layer.update()
    bpy.context.scene.morphrig.target_mesh = face_mesh
    bpy.context.scene.morphrig.merge_into_mmr_rig = True
    assert bpy.ops.morphrig.detach_from_mmr() == {"FINISHED"}
    assert bpy.context.scene.morphrig.merge_into_mmr_rig is False
    detached_board = rig_builder.find_board_for_mesh(bpy.context, face_mesh)
    assert detached_board is not None and detached_board != rig_arm
    assert not bool(detached_board.get("morphrig_embedded", False))
    assert detached_board.get("morphrig_board_mode") == "MODE_2"
    assert not any(b.name.startswith("MorphRig_") for b in rig_arm.data.bones)
    if test_fader_name is not None and test_fader_name in detached_board.pose.bones:
        assert abs(float(detached_board.pose.bones[test_fader_name].location.y) - saved_val) < 1e-4
    assert bpy.ops.morphrig.merge_into_mmr() == {"FINISHED"}
    remerged_board = rig_builder.find_board_for_mesh(bpy.context, face_mesh)
    assert remerged_board == rig_arm and bool(remerged_board.get("morphrig_embedded", False))

    # Clean removal audit (zero orphans, zero morphrig_* props, MMR intact)
    assert rig_builder.remove_facial_board(bpy.context, rig_arm) is True
    assert set(rig_arm.data.bones.keys()) == orig_mmr_bones
    assert set(rig_arm.data.collections.keys()) == orig_mmr_colls
    assert not [k for k in rig_arm.keys() if k.startswith("morphrig_")]
    assert not [o for o in bpy.data.objects if o.name.startswith("WGT_MorphRig_M2_")]
    assert not [o for o in bpy.data.objects if o.name.startswith(widget_factory.LABELS_OBJECT_PREFIX)]
    assert face_mesh.data.shape_keys.animation_data is None

    # --- 3. Landmark accuracy on tall/wide full-body mesh with localized face deltas ---
    tall_mesh_data = bpy.data.meshes.new("TallBodyFaceTest")
    tall_verts = [
        # Wide dress/body bounding corners (1.4m wide x 1.8m tall)
        (-0.7, -0.5, 0.0), (0.7, -0.5, 0.0), (0.7, 0.5, 1.8), (-0.7, 0.5, 1.8),
        # Eye R vertices (around -0.042, -0.09, 1.50)
        (-0.048, -0.09, 1.50), (-0.036, -0.09, 1.50),
        # Eye L vertices (around +0.042, -0.09, 1.50)
        (0.036, -0.09, 1.50), (0.048, -0.09, 1.50),
        # Mouth vertices (around 0.0, -0.085, 1.44)
        (-0.02, -0.085, 1.44), (0.02, -0.085, 1.44),
    ]
    tall_mesh_data.from_pydata(tall_verts, [], [])
    tall_obj = bpy.data.objects.new("TallBodyFaceTest", tall_mesh_data)
    bpy.context.scene.collection.objects.link(tall_obj)
    tall_obj.shape_key_add(name="Basis", from_mix=False)
    sk_blink = tall_obj.shape_key_add(name="まばたき", from_mix=False)
    for vi in (4, 5, 6, 7):
        sk_blink.data[vi].co.z -= 0.01
    sk_blink.value = 0.0
    sk_a = tall_obj.shape_key_add(name="あ", from_mix=False)
    for vi in (8, 9):
        sk_a.data[vi].co.z -= 0.015
    sk_a.value = 0.0
    # Zero-delta shape key must be filtered out automatically
    tall_obj.shape_key_add(name="笑い", from_mix=False)

    scanned_tall = [s.shape_key_name for s in sm.scan_mesh_shape_keys(tall_obj, include_emotes=True, include_unmapped=True)]
    assert "笑い" not in scanned_tall, f"Zero-delta shape key should be filtered out: {scanned_tall}"
    assert "まばたき" in scanned_tall and "あ" in scanned_tall

    tall_board = rig_builder.build_facial_board(
        bpy.context,
        tall_obj,
        follow_head_bone=False,
        merge_into_mmr_rig=False,
        board_mode="MODE_2",
    )
    assert not tall_board.get("morphrig_companion_board", ""), "Standalone Mode 2 must be ONE unified armature"
    bpy.context.view_layer.update()
    # 0 eyebrow shape keys -> all MorphRig_OF_Brow_* & MorphRig_Joy_Eyebrows bones must be purged
    for bname in (
        "MorphRig_OF_Brow_Master_R",
        "MorphRig_OF_Brow_Master_L",
        "MorphRig_OF_Brow_In_R",
        "MorphRig_OF_Brow_Mid_L",
        "MorphRig_OF_Brow_Out_R",
        "MorphRig_Joy_Eyebrows",
    ):
        assert bname not in tall_board.data.bones, f"Unbound bone {bname} should be purged"
    assert tall_board.data.bones["MorphRig_OF_Lid_Upper_R"].hide is False
    assert tall_board.data.bones["MorphRig_OF_Mouth_Center"].hide is False
    # Zero-delta shape key must have no driver on mesh
    sk_anim = tall_obj.data.shape_keys.animation_data
    driven_paths = {fc.data_path for fc in sk_anim.drivers} if sk_anim else set()
    assert 'key_blocks["笑い"].value' not in driven_paths, "Zero-delta key must not be driven"
    # Unused custom-shape widgets must be purged
    assert not any(
        obj.name.startswith("WGT_MorphRig_M2_TallBodyFaceTest_OFBrowFrame")
        for obj in bpy.data.objects
    ), "Unreferenced OFBrowFrame widget should be purged"
    used_preset_widgets = {
        pb.custom_shape.name
        for pb in tall_board.pose.bones
        if pb.custom_shape is not None and "OFPreset" in pb.custom_shape.name
    }
    all_preset_widgets = {
        obj.name
        for obj in bpy.data.objects
        if obj.name.startswith("WGT_MorphRig_M2_TallBodyFaceTest_OFPreset")
    }
    assert all_preset_widgets == used_preset_widgets, (
        f"Unreferenced OFPreset widgets remained: {all_preset_widgets - used_preset_widgets}"
    )
    eye_r_world = tall_board.matrix_world @ tall_board.pose.bones["MorphRig_OF_Lid_Upper_R"].head
    eye_l_world = tall_board.matrix_world @ tall_board.pose.bones["MorphRig_OF_Lid_Upper_L"].head
    mouth_world = tall_board.matrix_world @ tall_board.pose.bones["MorphRig_OF_Mouth_Center"].head
    assert abs(eye_r_world.x - (-0.042)) < 0.01, f"Lid_Upper_R X misplaced: {eye_r_world}"
    assert abs(eye_r_world.z - 1.50) < 0.02, f"Lid_Upper_R Z misplaced (expected ~1.50, not chest/waist): {eye_r_world}"
    assert abs(eye_l_world.x - 0.042) < 0.01, f"Lid_Upper_L X misplaced: {eye_l_world}"
    assert abs(eye_l_world.z - 1.50) < 0.02, f"Lid_Upper_L Z misplaced: {eye_l_world}"
    assert abs(mouth_world.z - 1.44) < 0.01, f"Mouth_Center Z misplaced (expected ~1.44, not knees): {mouth_world}"
    assert abs(mouth_world.y - (-0.085)) < 0.03, f"Mouth_Center Y pushed too far forward by dress bounds: {mouth_world}"
    rig_builder.remove_boards_for_mesh(bpy.context, tall_obj)
    bpy.data.objects.remove(tall_obj, do_unlink=True)
    bpy.data.meshes.remove(tall_mesh_data)

    # --- 4. Unified Single-Armature Standalone Mode 2 ---
    head_pb.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
    bpy.context.view_layer.update()
    s_board = rig_builder.build_facial_board(
        bpy.context,
        face_mesh,
        follow_head_bone=True,
        follow_head_rotation=0.0,
        merge_into_mmr_rig=False,
        board_mode="MODE_2",
    )
    assert s_board.get("morphrig_board_mode") == "MODE_2"
    assert not s_board.name.startswith("MorphRig_Board_MorphRig_Board_"), f"Doubled prefix: {s_board.name}"
    assert not s_board.get("morphrig_companion_board", ""), "Standalone Mode 2 must NOT create a separate _OnFace armature"
    assert s_board.data.bones["MorphRig_FaceOverlay_Root"].hide is True
    assert s_board.data.bones["MorphRig_OF_Mouth_Center"].hide is False
    sj_root_pb = s_board.pose.bones["MorphRig_Joystick_Root"]
    so_root_pb = s_board.pose.bones["MorphRig_FaceOverlay_Root"]
    assert sj_root_pb.custom_shape is not None
    assert sj_root_pb.custom_shape.name.startswith("WGT_MorphRig_M2_Board_Frame_")
    assert sj_root_pb.bone.hide_select is False

    bpy.context.view_layer.update()
    sj_rest = sj_root_pb.matrix.to_quaternion().copy()
    so_rest = so_root_pb.matrix.to_quaternion().copy()
    so_rest_pos = so_root_pb.matrix.translation.copy()
    head_rest_q = head_pb.matrix.to_quaternion().copy()
    head_piv = head_pb.head.copy()
    head_pb.rotation_euler = Euler((math.radians(35.0), 0.0, 0.0), "XYZ")
    bpy.context.view_layer.update()
    sj_angle = math.degrees(sj_rest.rotation_difference(sj_root_pb.matrix.to_quaternion()).angle)
    so_angle = math.degrees(so_rest.rotation_difference(so_root_pb.matrix.to_quaternion()).angle)
    head_q_delta = head_pb.matrix.to_quaternion() @ head_rest_q.inverted()
    expected_so_pos = head_piv + (head_q_delta @ (so_rest_pos - head_piv))
    so_orbit_err = (so_root_pb.matrix.translation - expected_so_pos).length
    assert sj_angle < 1.0, f"Standalone Mode2 joystick should stay upright at 0.0, got {sj_angle:.2f}"
    assert abs(so_angle - 35.0) < 1.0, f"Standalone Mode2 on-face rig MUST follow head rotation (35 deg), got {so_angle:.2f}"
    assert so_orbit_err < 1e-4, f"Standalone Mode2 on-face root MUST orbit rigidly around head pivot, err={so_orbit_err:.6f}"

    # set_follow_head_rotation updates joystick pivot inside the unified armature
    sj_pivot_pb = s_board.pose.bones["MorphRig_Joystick_Pivot"]
    assert rig_builder.set_follow_head_rotation(s_board, 0.5) == 1
    assert abs(sj_pivot_pb.constraints[rig_builder.FOLLOW_HEAD_ROT_CONSTRAINT_NAME].influence - 0.5) < 1e-6

    rig_builder.remove_boards_for_mesh(bpy.context, face_mesh)
    assert not rig_builder.find_all_boards()
    assert not [o for o in bpy.data.objects if o.name.startswith("WGT_MorphRig_M2_")]
    assert not [c for c in bpy.data.collections if c.name.startswith(widget_factory.WIDGET_COLLECTION_PREFIX)]
    print("[Stage 11] PASS: Board Mode 2 (embedded & unified standalone), on-face locked to head, cheeks, drivers, KuchiSync, non-collision & clean removal")


def test_rotated_armature_pivot_and_overflow_alignment():
    import math
    from mathutils import Euler
    from morphrig import rig_builder

    objs = _build_two_armature_mmr_rig()
    rig_arm = next(o for o in objs if o.type == "ARMATURE" and o.name.startswith("RIG-"))
    face_mesh = next(o for o in objs if o.type == "MESH")
    rig_arm.rotation_mode = "XYZ"
    rig_arm.rotation_euler = Euler((0.0, 0.0, math.radians(45.0)), "XYZ")
    bpy.context.view_layer.update()

    # Embedded Mode 2 on rotated armature
    board = rig_builder.build_facial_board(
        bpy.context,
        face_mesh,
        follow_head_bone=True,
        follow_head_rotation=1.0,
        merge_into_mmr_rig=True,
        board_mode="MODE_2",
    )
    assert board == rig_arm
    joy_root_pb = rig_arm.pose.bones[rig_builder.EMBEDDED_JOYSTICK_ROOT_NAME]
    joy_pivot_pb = rig_arm.pose.bones["MorphRig_Joystick_Pivot"]
    head_pb = rig_arm.pose.bones["head"]
    assert joy_root_pb.parent == joy_pivot_pb
    assert joy_pivot_pb.constraints[rig_builder.FOLLOW_HEAD_ROT_CONSTRAINT_NAME].type == "CHILD_OF"

    # Overflow sliders must sit aligned with the main board (not dropped by head_pivot Z)
    overflow_pbs = [pb for pb in rig_arm.pose.bones if pb.name.startswith("MorphRig_Sld_Extra_")]
    assert overflow_pbs, "Expected overflow slider bones for realistic shape key set"
    joy_z = joy_root_pb.matrix.translation.z
    for opb in overflow_pbs:
        assert abs(opb.matrix.translation.z - joy_z) < 0.8, (
            f"Overflow slider {opb.name} misaligned vertically: {opb.matrix.translation.z:.3f} vs root {joy_z:.3f}"
        )

    bpy.context.view_layer.update()
    rest_head_world = (rig_arm.matrix_world @ head_pb.matrix).copy()
    rest_joy_world = (rig_arm.matrix_world @ joy_root_pb.matrix).copy()
    head_pb.rotation_mode = "XYZ"
    head_pb.rotation_euler = Euler((0.0, 0.0, math.radians(60.0)), "XYZ")
    bpy.context.view_layer.update()
    cur_head_world = rig_arm.matrix_world @ head_pb.matrix
    cur_joy_world = rig_arm.matrix_world @ joy_root_pb.matrix
    head_delta_q = cur_head_world.to_quaternion() @ rest_head_world.to_quaternion().inverted()
    expected_joy_pos = cur_head_world.translation + (
        head_delta_q @ (rest_joy_world.translation - rest_head_world.translation)
    )
    orbit_err = (cur_joy_world.translation - expected_joy_pos).length
    assert orbit_err < 1e-3, f"Embedded board failed to orbit rotated head cleanly: err={orbit_err:.5f}"

    # Standalone Mode 2 on rotated armature
    head_pb.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
    rig_builder.remove_facial_board(bpy.context, rig_arm)
    bpy.context.view_layer.update()

    s_board = rig_builder.build_facial_board(
        bpy.context,
        face_mesh,
        follow_head_bone=True,
        follow_head_rotation=1.0,
        merge_into_mmr_rig=False,
        board_mode="MODE_2",
    )
    sj_root_pb = s_board.pose.bones["MorphRig_Joystick_Root"]
    s_overflow_pbs = [pb for pb in s_board.pose.bones if pb.name.startswith("MorphRig_Sld_Extra_")]
    assert s_overflow_pbs
    s_joy_z = sj_root_pb.matrix.translation.z
    for opb in s_overflow_pbs:
        assert abs(opb.matrix.translation.z - s_joy_z) < 0.8, (
            f"Standalone overflow slider {opb.name} misaligned vertically: {opb.matrix.translation.z:.3f} vs root {s_joy_z:.3f}"
        )
    bpy.context.view_layer.update()
    s_rest_head = (rig_arm.matrix_world @ head_pb.matrix).copy()
    s_rest_joy = (s_board.matrix_world @ sj_root_pb.matrix).copy()
    head_pb.rotation_euler = Euler((0.0, 0.0, math.radians(60.0)), "XYZ")
    bpy.context.view_layer.update()
    s_cur_head = rig_arm.matrix_world @ head_pb.matrix
    s_cur_joy = s_board.matrix_world @ sj_root_pb.matrix
    s_delta_q = s_cur_head.to_quaternion() @ s_rest_head.to_quaternion().inverted()
    s_expected_pos = s_cur_head.translation + (s_delta_q @ (s_rest_joy.translation - s_rest_head.translation))
    s_orbit_err = (s_cur_joy.translation - s_expected_pos).length
    assert s_orbit_err < 1e-3, f"Standalone board failed to orbit rotated head cleanly: err={s_orbit_err:.5f}"

    rig_builder.remove_boards_for_mesh(bpy.context, face_mesh)
    print("[Stage 12] PASS: rotated armature 2-bone pivot orbit & overflow bank alignment")


def run_all():
    test_startup_and_mmr_bridge_fallback()
    test_multilingual_semantic_mapper()
    test_procedural_board_and_text_mesh_generation()
    test_fader_to_shapekey_evaluation()
    test_kuchisync_passthrough()
    test_clean_removal()
    test_two_armature_mmr_bridge()
    test_safe_icon_and_panel_draw()
    test_auto_merge_when_mmr_generated_after_morphrig()
    test_follow_head_rotation_slider()
    test_board_mode_2_onface_and_joystick()
    test_rotated_armature_pivot_and_overflow_alignment()
    _reset_scene()
    print("ALL 12 MORPHRIG TEST STAGES PASSED")


if __name__ == "__main__":
    import traceback

    try:
        run_all()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
