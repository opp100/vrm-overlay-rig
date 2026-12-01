# SPDX-License-Identifier: MIT
# Based on "VRM Rigify" by Nanoskript (https://github.com/nanoskript/vrm-rigify, MIT).
# Rewritten for Blender 5.3 as an overlay posing rig for VRM skeletons.

bl_info = {
    "name": "VRM Overlay Rig",
    "author": "based on Nanoskript vrm_rigify (MIT)",
    "version": (1, 0, 0),
    "blender": (5, 3, 0),
    "location": "View3D > Sidebar > VRM Rig",
    "description": "Generate a Rigify overlay rig on a VRM skeleton: game "
                   "animation stays on the original armature, the rig is a "
                   "pose-adjustment layer baked back to keyframes",
    "category": "Rigging",
}

import bpy
import bpy.app.translations as i18n
from bpy.props import BoolProperty, IntProperty, StringProperty

from . import rig_gen, overlay

# 中英双语：界面源字符串为中文，en_US 词条供英文界面；跟随 Blender
# 界面语言自动切换（Edit > Preferences > Interface > Language）。
# 同一条目注册到全部上下文：按钮文本走 "Operator" 系上下文，而
# label/prop 走 iface 系——Blender 的具名上下文查询不回退到 "*" 通配。
_I18N_BASE = {
    "生成 Overlay Rig": "Generate Overlay Rig",
    "贴合当前姿态 (Snap)": "Snap to Current Pose",
    "接管 / 释放 (Rig 驱动)": "Engage / Release (Rig Drive)",
    "接管 / 释放": "Engage / Release",
    "烘焙回关键帧": "Bake to Keyframes",
    "移除桥接约束": "Remove Bridge Constraints",
    "切换 IK / FK": "Switch IK / FK",
    "接管 / 释放后自动进入姿态模式": "Auto Pose Mode after Engage / Release",
    "接管后选中控制 Rig、释放后选中原始骨架，均自动进入姿态模式":
        "After engaging, select the control rig and enter Pose Mode; after "
        "releasing, do the same on the original skeleton",
    "覆盖已有 Rig": "Overwrite Existing Rig",
    "删除已存在的 overlay rig 与 metarig 后重新生成":
        "Delete the existing overlay rig and metarig, then regenerate",
    "检测到已有 {name}；勾选下方选项可删除并重新生成":
        "Found existing {name}; tick the option below to delete and "
        "regenerate",
    "已有 {name}，跳过生成": "{name} already exists; generation skipped",
    "原始骨架": "Original Skeleton",
    "控制 Rig": "Control Rig",
    "状态切换": "Switches",
    "数值报告": "Report",
    "当前: IK": "Current: IK",
    "当前: FK": "Current: FK",
    "当前: 接管中": "Current: Engaged",
    "当前: 已释放": "Current: Released",
    "当前: -": "Current: -",
    "起始帧": "Start Frame",
    "结束帧": "End Frame",
    "动作名": "Action Name",
    "rig 上没有骨骼映射数据，请先生成":
        "Rig has no bone-mapping data; generate first",
    "rig 上没有 IK_FK 属性": "Rig has no IK_FK property",
    "帧范围为空": "Frame range is empty",
    "released | influence=0 x{count} (游戏动画驱动)":
        "released | influence=0 x{count} (game animation drives)",
    "找不到 Rigify 的 human metarig 模块，请在偏好设置中启用 Rigify 插件":
        "Rigify human metarig module not found; enable Rigify in Preferences",
    "未能在 VRM 骨架与 metarig 之间建立骨骼对应关系":
        "Could not establish bone mapping between the VRM skeleton and the metarig",
    "在活动 VRM 骨架上生成贴合的 Rigify Overlay Rig":
        "Generate a Rigify overlay rig fitted to the active VRM armature",
    "把控制器对齐到当前游戏姿态；若接管中会先自动释放、贴合后重新接管，避免拉扯变形":
        "Align controls to the current game pose; if engaged, the bridge "
        "auto-releases first and re-engages after, avoiding deformation",
    "接管后由 Rig 驱动骨架（调整层生效）；再点一次释放，恢复游戏动画驱动":
        "Engage: the rig drives the skeleton (adjustment layer live). "
        "Click again to release; game animation drives",
    "把 Rig 调整后的姿态写回游戏动作的关键帧":
        "Write the rig-adjusted pose back into the game action's keyframes",
    "移除原始骨架上的全部桥接约束":
        "Remove all bridge constraints from the original skeleton",
    "四肢 IK / FK 切换：FK 模式用 upper_arm_fk 等 FK 控制器，IK 模式用 hand_ik / foot_ik":
        "Switch limbs between IK / FK: FK mode uses controls like "
        "upper_arm_fk; IK mode uses hand_ik / foot_ik",
    "播放游戏动作的原始骨架 (J_Bip)":
        "The original skeleton that plays the game animation (J_Bip)",
    "生成的 Rigify overlay rig":
        "The generated Rigify overlay rig",
}

# 覆盖 bpy.app.translations.contexts 的全部官方上下文（按钮文本走
# "Operator" 等具名上下文，查询不回退到 "*" 通配）+ 常用补充。
_I18N_CONTEXTS = tuple(dict.fromkeys(
    tuple(c for c in i18n.contexts if c)
    + ("*", "", "Operator*", "UI_Name", "Default", "Tool",
       "iface", "Tooltip", "Reports")))

_TRANSLATIONS = {
    "en_US": {
        (ctx, msgid): msgstr
        for msgid, msgstr in _I18N_BASE.items()
        for ctx in _I18N_CONTEXTS
    },
}

def T(text: str) -> str:
    """Translate for f-string templates (format AFTER translating)."""
    return i18n.pgettext_iface(text)


class VRMRIG53_OT_generate(bpy.types.Operator):
    """Generate a Rigify overlay rig fitted to the active VRM armature"""
    bl_idname = "vrmrig53.generate"
    bl_label = "生成 Overlay Rig"
    bl_description = "在活动 VRM 骨架上生成贴合的 Rigify Overlay Rig"
    bl_options = {'REGISTER', 'UNDO'}

    overwrite: BoolProperty(
        name="覆盖已有 Rig",
        description="删除已存在的 overlay rig 与 metarig 后重新生成",
        default=False)

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (obj is not None and obj.type == 'ARMATURE'
                and 'vrmrig53_pairs' not in obj)

    def invoke(self, context, event):
        existing = rig_gen.find_overlay_rig(context.active_object)
        if existing is not None and not self.overwrite:
            return context.window_manager.invoke_props_dialog(self, width=360)
        return self.execute(context)

    def draw(self, context):
        existing = rig_gen.find_overlay_rig(context.active_object)
        if existing is not None:
            self.layout.label(
                text=T("检测到已有 {name}；勾选下方选项可删除并重新生成").format(
                    name=existing.name), icon='ERROR')
        self.layout.prop(self, "overwrite")

    def execute(self, context):
        source = context.active_object
        existing = rig_gen.find_overlay_rig(source)
        if existing is not None and not self.overwrite:
            context.scene.vrmrig53_rig = existing.name
            context.scene.vrmrig53_source = source.name
            context.scene.vrmrig53_report = T(
                "已有 {name}，跳过生成").format(name=existing.name)
            self.report({'INFO'}, context.scene.vrmrig53_report)
            return {'FINISHED'}

        replaced = 0
        if existing is not None:
            overlay.remove_bridges(source)
            replaced = rig_gen.remove_overlay_rig(source)

        try:
            report = rig_gen.generate_overlay_rig(source)
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}

        rig = bpy.data.objects[report["rig"]]
        rig_gen.store_mapping(rig, report["pairs"], report["controls"])
        helpers = overlay.ensure_helper_bones(rig, report["pairs"])

        snap = overlay.snap_rig_to_pose(
            rig, source, report["pairs"], report["controls"])
        # Pose with hand_ik / foot_ik out of the box: limbs start in IK mode.
        overlay.set_limb_mode(rig, 'IK')
        worst_pos, worst_rot = 0.0, 0.0
        for _vrm, _ctrl, pos_err, rot_err in snap["deviations"]:
            worst_pos = max(worst_pos, pos_err)
            worst_rot = max(worst_rot, rot_err)

        context.scene.vrmrig53_rig = rig.name
        context.scene.vrmrig53_source = source.name
        replaced_note = f" | replaced x{replaced}" if replaced else ""
        context.scene.vrmrig53_report = (
            f"rig={rig.name} | pairs={len(report['pairs'])} "
            f"helpers={helpers} | snap={snap['count']} "
            f"ik={snap.get('ik_placed', 0)} "
            f"max {worst_pos*1000:.2f}mm/{worst_rot:.2f}deg{replaced_note}")
        self.report({'INFO'}, context.scene.vrmrig53_report)
        # Generation walks through metarig/rig activation; hand the context
        # back to the source armature so the panel keeps working on it.
        overlay.ensure_object_mode()
        for other in list(context.selected_objects):
            other.select_set(False)
        source.select_set(True)
        context.view_layer.objects.active = source
        return {'FINISHED'}


class VRMRIG53_OT_snap(bpy.types.Operator):
    """Align rig controls to the current game pose (widget overlay only).
    If the bridge is engaged it is auto-released first and re-engaged after,
    so snapping never drags the driven skeleton into a deformation."""
    bl_idname = "vrmrig53.snap"
    bl_label = "贴合当前姿态 (Snap)"
    bl_description = ("把控制器对齐到当前游戏姿态；若接管中会先自动释放、"
                      "贴合后重新接管，避免拉扯变形")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.scene.vrmrig53_rig and context.scene.vrmrig53_source
                and context.scene.vrmrig53_rig in bpy.data.objects
                and context.scene.vrmrig53_source in bpy.data.objects)

    def execute(self, context):
        rig = bpy.data.objects[context.scene.vrmrig53_rig]
        source = bpy.data.objects[context.scene.vrmrig53_source]
        pairs, control_map = rig_gen.load_mapping(rig)
        if not pairs:
            self.report({'ERROR'}, "rig 上没有骨骼映射数据，请先生成")
            return {'CANCELLED'}

        # Snap while the bridge is live feeds back: rig controls read the
        # bridge-driven source pose and write it straight back through the
        # helpers, which stretches the model.  Release first (game animation
        # drives again), snap against that pose, then re-engage.
        was_engaged = overlay.bridge_is_engaged(source)
        if was_engaged:
            overlay.set_bridge_influence(source, 0.0)
            bpy.context.view_layer.update()

        try:
            snap = overlay.snap_rig_to_pose(rig, source, pairs, control_map)
        finally:
            if was_engaged:
                overlay.ensure_helper_bones(rig, pairs)
                overlay.align_helpers_to_source(rig, source, pairs)
                overlay.set_bridge_influence(source, 1.0)

        worst_pos, worst_rot, worst_bone = 0.0, 0.0, "-"
        for vrm, ctrl, pos_err, rot_err in snap["deviations"]:
            if pos_err > worst_pos:
                worst_pos, worst_bone = pos_err, vrm
            worst_rot = max(worst_rot, rot_err)

        engaged_note = " | auto-release+re-engage" if was_engaged else ""
        context.scene.vrmrig53_report = (
            f"snap {snap['count']} bones | ik={snap.get('ik_placed', 0)} | "
            f"max {worst_pos*1000:.2f}mm / "
            f"{worst_rot:.2f}deg @ {worst_bone}{engaged_note}")
        self.report({'INFO'}, context.scene.vrmrig53_report)
        return {'FINISHED'}


class VRMRIG53_OT_bridge(bpy.types.Operator):
    """Engage: rig drives the skeleton (adjustment layer live).
    Release: game animation drives again."""
    bl_idname = "vrmrig53.bridge"
    bl_label = "接管 / 释放 (Rig 驱动)"
    bl_description = ("接管后由 Rig 驱动骨架（调整层生效）；"
                      "再点一次释放，恢复游戏动画驱动")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.scene.vrmrig53_rig and context.scene.vrmrig53_source
                and context.scene.vrmrig53_rig in bpy.data.objects
                and context.scene.vrmrig53_source in bpy.data.objects)

    def execute(self, context):
        rig = bpy.data.objects[context.scene.vrmrig53_rig]
        source = bpy.data.objects[context.scene.vrmrig53_source]
        pairs, _control_map = rig_gen.load_mapping(rig)
        if not pairs:
            self.report({'ERROR'}, "rig 上没有骨骼映射数据，请先生成")
            return {'CANCELLED'}

        if overlay.bridge_is_engaged(source):
            count = overlay.set_bridge_influence(source, 0.0)
            context.scene.vrmrig53_report = T(
                "released | influence=0 x{count} (游戏动画驱动)"
            ).format(count=count)
            if context.scene.vrmrig53_auto_pose:
                overlay.ensure_object_mode()
                for other in list(context.selected_objects):
                    other.select_set(False)
                source.select_set(True)
                context.view_layer.objects.active = source
                bpy.ops.object.mode_set(mode='POSE')
            self.report({'INFO'}, context.scene.vrmrig53_report)
            return {'FINISHED'}

        # Engage: align helpers to the CURRENT game pose first so nothing
        # jumps, then attach the bridges at full influence.
        overlay.ensure_helper_bones(rig, pairs)
        align = overlay.align_helpers_to_source(rig, source, pairs)
        count = overlay.add_bridges(rig, source, pairs, influence=1.0)

        if context.scene.vrmrig53_auto_pose:
            overlay.ensure_object_mode()
            for other in list(context.selected_objects):
                other.select_set(False)
            rig.select_set(True)
            context.view_layer.objects.active = rig
            bpy.ops.object.mode_set(mode='POSE')

        worst_pos, worst_rot = 0.0, 0.0
        for _vrm, pos_err, rot_err in align["checks"]:
            worst_pos = max(worst_pos, pos_err)
            worst_rot = max(worst_rot, rot_err)
        context.scene.vrmrig53_report = (
            f"engaged | bridges={count} aligned={align['aligned']} | "
            f"jump {worst_pos*1000:.2f}mm/{worst_rot:.2f}deg")
        self.report({'INFO'}, context.scene.vrmrig53_report)
        return {'FINISHED'}


class VRMRIG53_OT_bake(bpy.types.Operator):
    """Write the rig-adjusted pose into the game action at the chosen frames"""
    bl_idname = "vrmrig53.bake"
    bl_label = "烘焙回关键帧"
    bl_description = "把 Rig 调整后的姿态写回游戏动作的关键帧"
    bl_options = {'REGISTER', 'UNDO'}

    frame_start: IntProperty(name="起始帧", default=1)
    frame_end: IntProperty(name="结束帧", default=1)
    action_name: StringProperty(name="动作名", default="")

    @classmethod
    def poll(cls, context):
        return context.scene.vrmrig53_source in bpy.data.objects

    def invoke(self, context, event):
        self.frame_start = context.scene.frame_current
        self.frame_end = context.scene.frame_current
        src = bpy.data.objects[context.scene.vrmrig53_source]
        if src.animation_data and src.animation_data.action:
            self.action_name = src.animation_data.action.name
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        source = bpy.data.objects[context.scene.vrmrig53_source]
        frames = list(range(self.frame_start, self.frame_end + 1))
        if not frames:
            self.report({'ERROR'}, "帧范围为空")
            return {'CANCELLED'}

        result = overlay.bake_bridged_pose(
            source, frames, action_name=self.action_name or None)

        context.scene.vrmrig53_report = (
            f"baked {len(result['frames'])} frames x {result['bridged']} bones | "
            f"max_err {result['max_pos_err']*1000:.2f}mm / "
            f"{result['max_rot_err']:.2f}deg")
        self.report({'INFO'}, context.scene.vrmrig53_report)
        return {'FINISHED'}


class VRMRIG53_OT_cleanup(bpy.types.Operator):
    """Remove all bridge constraints from the original skeleton"""
    bl_idname = "vrmrig53.cleanup"
    bl_label = "移除桥接约束"
    bl_description = "移除原始骨架上的全部桥接约束"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.scene.vrmrig53_source in bpy.data.objects

    def execute(self, context):
        source = bpy.data.objects[context.scene.vrmrig53_source]
        count = overlay.remove_bridges(source)
        context.scene.vrmrig53_report = f"removed {count} bridge constraints"
        self.report({'INFO'}, context.scene.vrmrig53_report)
        return {'FINISHED'}


class VRMRIG53_OT_toggle_ikfk(bpy.types.Operator):
    """Switch every limb between IK and FK posing.

    Rigify's own IK_FK drivers are removed at generate time (they read 0 in
    Blender 5.3), so without this switch the FK controls (upper_arm_fk etc.)
    look dead: the IK side always wins.  In FK mode the FK controls drive;
    in IK mode use hand_ik / foot_ik."""
    bl_idname = "vrmrig53.toggle_ikfk"
    bl_label = "切换 IK / FK"
    bl_description = ("四肢 IK / FK 切换：FK 模式用 upper_arm_fk 等 FK 控制器，"
                      "IK 模式用 hand_ik / foot_ik")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.scene.vrmrig53_rig
                and context.scene.vrmrig53_rig in bpy.data.objects)

    def execute(self, context):
        rig = bpy.data.objects[context.scene.vrmrig53_rig]
        prop_bone = next(
            (b for b in rig.pose.bones if 'IK_FK' in b), None)
        if prop_bone is None:
            self.report({'ERROR'}, "rig 上没有 IK_FK 属性")
            return {'CANCELLED'}
        want = 'FK' if float(prop_bone['IK_FK']) < 0.5 else 'IK'
        overlay.set_limb_mode(rig, want)
        context.scene.vrmrig53_report = f"limbs -> {want} mode"
        self.report({'INFO'}, context.scene.vrmrig53_report)
        return {'FINISHED'}


class VRMRIG53_PT_panel(bpy.types.Panel):
    bl_label = "VRM Overlay Rig"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "VRM Overlay Rig"

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        col = layout.column(align=True)
        col.prop(scene, "vrmrig53_source", text="原始骨架")
        col.prop(scene, "vrmrig53_rig", text="控制 Rig")

        # rig 生命周期：生成 / 清理
        box = layout.box()
        col = box.column(align=True)
        col.operator("vrmrig53.generate", icon='ARMATURE_DATA')
        col.operator("vrmrig53.cleanup", icon='X')

        # 姿态工作流：贴合 / 烘焙
        box = layout.box()
        col = box.column(align=True)
        col.operator("vrmrig53.snap", icon='CON_LOCLIKE')
        col.operator("vrmrig53.bake", icon='ACTION')

        # 状态切换：两行结构一致（按钮 + 当前状态）
        box = layout.box()
        box.label(text="状态切换", icon='TOOL_SETTINGS')

        rig = bpy.data.objects.get(scene.vrmrig53_rig)
        source = bpy.data.objects.get(scene.vrmrig53_source)

        row = box.row(align=True)
        row.operator("vrmrig53.toggle_ikfk", icon='MOD_ARMATURE')
        if rig is not None and rig.type == 'ARMATURE':
            prop_bone = next(
                (b for b in rig.pose.bones if 'IK_FK' in b), None)
            if prop_bone is not None:
                mode = 'FK' if float(prop_bone['IK_FK']) >= 0.5 else 'IK'
                row.label(text=f"当前: {mode}")
            else:
                row.label(text="当前: -")
        else:
            row.label(text="当前: -")

        row = box.row(align=True)
        row.operator("vrmrig53.bridge", icon='CONSTRAINT_BONE',
                     text="接管 / 释放")
        if source is not None and source.type == 'ARMATURE':
            engaged = overlay.bridge_is_engaged(source)
            row.label(text="当前: 接管中" if engaged else "当前: 已释放")
        else:
            row.label(text="当前: -")
        box.prop(scene, "vrmrig53_auto_pose")

        if scene.vrmrig53_report:
            box = layout.box()
            box.label(text="数值报告", icon='INFO')
            for line in scene.vrmrig53_report.split("|"):
                box.label(text=line.strip())


CLASSES = [
    VRMRIG53_OT_generate,
    VRMRIG53_OT_snap,
    VRMRIG53_OT_bridge,
    VRMRIG53_OT_bake,
    VRMRIG53_OT_cleanup,
    VRMRIG53_OT_toggle_ikfk,
    VRMRIG53_PT_panel,
]


def register():
    try:
        i18n.unregister(__name__)
    except Exception:
        pass
    i18n.register(__name__, _TRANSLATIONS)
    bpy.types.Scene.vrmrig53_source = StringProperty(
        name="原始骨架", description="播放游戏动作的原始骨架 (J_Bip)")
    bpy.types.Scene.vrmrig53_rig = StringProperty(
        name="控制 Rig", description="生成的 Rigify overlay rig")
    bpy.types.Scene.vrmrig53_report = StringProperty(
        name="数值报告", default="")
    bpy.types.Scene.vrmrig53_auto_pose = BoolProperty(
        name="接管 / 释放后自动进入姿态模式",
        description="接管后选中控制 Rig、释放后选中原始骨架，均自动进入姿态模式",
        default=True)
    for clazz in CLASSES:
        bpy.utils.register_class(clazz)
    if overlay.sync_ikfk_on_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(
            overlay.sync_ikfk_on_update)


def unregister():
    if overlay.sync_ikfk_on_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(
            overlay.sync_ikfk_on_update)
    for clazz in reversed(CLASSES):
        bpy.utils.unregister_class(clazz)
    try:
        i18n.unregister(__name__)
    except Exception:
        pass
    del bpy.types.Scene.vrmrig53_source
    del bpy.types.Scene.vrmrig53_rig
    del bpy.types.Scene.vrmrig53_report
    del bpy.types.Scene.vrmrig53_auto_pose


if __name__ == "__main__":
    register()
