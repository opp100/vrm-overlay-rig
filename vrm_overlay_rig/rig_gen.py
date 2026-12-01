# SPDX-License-Identifier: MIT
# Based on "VRM Rigify" by Nanoskript (https://github.com/nanoskript/vrm-rigify, MIT).
# Rewritten for Blender 5.3 as an overlay posing rig for VRM skeletons.

"""Rig generation: metarig fitted to a VRM armature, Rigify control rig,
DEF bones renamed to the VRM bone names so bridge constraints can pair
bone-by-name against the original (game-animated) armature."""

import importlib
import re

import bpy


# ------------------------------------------------------------------ utils


class ModeContext:
    def __init__(self, mode):
        self.mode = mode

    def __enter__(self):
        self.old_mode = bpy.context.object.mode
        bpy.ops.object.mode_set(mode=self.mode)

    def __exit__(self, _type, _value, _trace):
        bpy.ops.object.mode_set(mode=self.old_mode)

    @staticmethod
    def editing(node: bpy.types.Object):
        node.select_set(True)
        return ModeContext("EDIT")


def make_sole_active(node: bpy.types.Object):
    active = bpy.context.view_layer.objects.active
    if active is not None and active.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for other in bpy.context.selected_objects:
        other.select_set(False)
    node.select_set(True)
    bpy.context.view_layer.objects.active = node


def hide_pose_bone(bone: bpy.types.PoseBone):
    # Blender 5.0 moved pose-mode visibility to PoseBone.hide.
    if bpy.app.version >= (5, 0, 0):
        bone.hide = True
    else:
        bone.bone.hide = True


def remove_id_property(container, key: str):
    if key in container:
        del container[key]


try:
    from rigify.utils.naming import make_derived_name as _rigify_derived
except Exception:  # rigify disabled / API moved
    _rigify_derived = None


def derived_name(name: str, suffix: str) -> str:
    """Control-bone name derived from a metarig/ORG bone name.

    Mirrors rigify.utils.naming.make_derived_name(name, 'ctrl', suffix):
    the suffix is inserted before the .L/.R side marker and the .NNN number.
    """
    if _rigify_derived is not None:
        try:
            return _rigify_derived(name, 'ctrl', suffix or None)
        except Exception:
            pass
    match = re.match(
        r'^(?:(ORG|MCH|DEF)-)?(.*?)([._-][tTbB])?([._-][lLrR])?(?:\.(\d+))?$', name)
    if match is None:
        return name + (suffix or '')
    _prefix, base, side_z, side, number = match.groups()
    out = base + (suffix or '') + (side_z or '') + (side or '')
    if number:
        out += '.' + number
    return out


# ------------------------------------------------------- VRM addon bridge


def ensure_vrm_ops() -> bool:
    try:
        bpy.ops.vrm.assign_vrm1_humanoid_human_bones_automatically
        return True
    except AttributeError:
        pass
    try:
        mod = importlib.import_module('bl_ext.user_default.vrm')
        mod.register()
    except Exception:
        return False
    try:
        bpy.ops.vrm.assign_vrm1_humanoid_human_bones_automatically
        return True
    except AttributeError:
        return False


def call_vrm_operator_with_armature(op, armature_object: bpy.types.Object):
    # VRM addon >= 4.0 renamed the argument; older ones use armature_name.
    if "armature_object_name" in op.get_rna_type().properties:
        op(armature_object_name=armature_object.name)
    else:
        op(armature_name=armature_object.name)


# ---------------------------------------------------------- bone mapping


# Fallback table for VRoid-style models (J_Bip_* / J_Adj_* naming) in case
# the VRM extension is unavailable or auto-assignment fails.
_NAME_FALLBACK = {
    'spine': 'J_Bip_C_Hips',
    'spine.001': 'J_Bip_C_Spine',
    'spine.002': 'J_Bip_C_Chest',
    'spine.003': 'J_Bip_C_UpperChest',
    'spine.004': 'J_Bip_C_Neck',
    'spine.006': 'J_Bip_C_Head',
    'eye.L': 'J_Adj_L_FaceEye',
    'eye.R': 'J_Adj_R_FaceEye',
}
for _side, _letter in (('L', 'L'), ('R', 'R')):
    _NAME_FALLBACK.update({
        f'shoulder.{_letter}': f'J_Bip_{_side}_Shoulder',
        f'upper_arm.{_letter}': f'J_Bip_{_side}_UpperArm',
        f'forearm.{_letter}': f'J_Bip_{_side}_LowerArm',
        f'hand.{_letter}': f'J_Bip_{_side}_Hand',
        f'thigh.{_letter}': f'J_Bip_{_side}_UpperLeg',
        f'shin.{_letter}': f'J_Bip_{_side}_LowerLeg',
        f'foot.{_letter}': f'J_Bip_{_side}_Foot',
        f'toe.{_letter}': f'J_Bip_{_side}_ToeBase',
    })
    for _finger, _vrm_finger in (('thumb', 'Thumb'), ('index', 'Index'),
                                 ('middle', 'Middle'), ('ring', 'Ring'),
                                 ('pinky', 'Little')):
        for _i in (1, 2, 3):
            _NAME_FALLBACK[f'f_{_finger}.0{_i}.{_letter}'] = f'J_Bip_{_side}_{_vrm_finger}{_i}'


def human_bone_type_map(node: bpy.types.Object) -> dict:
    """{vrm_human_bone_type: bpy_bone_name} from the VRM extension data."""
    arm = node.data
    ext = getattr(arm, "vrm_addon_extension", None)
    if ext is None:
        return {}
    try:
        human_bones = ext.vrm1.humanoid.human_bones
    except Exception:
        return {}
    result = {}
    for prop in human_bones.bl_rna.properties:
        if prop.identifier == 'rna_type':
            continue
        entry = getattr(human_bones, prop.identifier, None)
        node_prop = getattr(entry, "node", None) if entry is not None else None
        if node_prop is None:
            continue
        bone_name = getattr(node_prop, "bone_name", "")
        if bone_name:
            result[prop.identifier] = bone_name
    return result


def compute_bone_pairs(metarig: bpy.types.Object, vrm_object: bpy.types.Object) -> list:
    """[(metarig_bone_name, vrm_bone_name)] — metarig bones paired with the
    VRM skeleton through VRM humanoid bone types (name fallback available)."""
    pairs = []
    if ensure_vrm_ops():
        try:
            call_vrm_operator_with_armature(
                bpy.ops.vrm.assign_vrm1_humanoid_human_bones_automatically, metarig)
            call_vrm_operator_with_armature(
                bpy.ops.vrm.assign_vrm1_humanoid_human_bones_automatically, vrm_object)
        except Exception:
            pass
        metarig_types = human_bone_type_map(metarig)
        vrm_types = human_bone_type_map(vrm_object)
        for bone_type, metarig_bone in metarig_types.items():
            vrm_bone = vrm_types.get(bone_type)
            if vrm_bone:
                pairs.append((metarig_bone, vrm_bone))

    if len(pairs) < 10:
        # Name-based fallback (VRoid naming).
        arm_m, arm_v = metarig.data, vrm_object.data
        for metarig_bone, vrm_bone in _NAME_FALLBACK.items():
            if metarig_bone in arm_m.bones and vrm_bone in arm_v.bones:
                if (metarig_bone, vrm_bone) not in pairs:
                    pairs.append((metarig_bone, vrm_bone))
    return pairs


# ------------------------------------------------------------- metarig


def generate_metarig(metarig_name: str) -> bpy.types.Object:
    """Spawn the Rigify human metarig without relying on operator context
    (armature_human_metarig_add can fail with an empty context on 5.x)."""
    module = None
    for path in ("rigify.metarigs.Basic.human", "rigify.metarigs.human"):
        try:
            module = importlib.import_module(path)
        except ImportError:
            continue
        if hasattr(module, "create"):
            break
        module = None
    if module is None:
        raise RuntimeError(
            "找不到 Rigify 的 human metarig 模块，请在偏好设置中启用 Rigify 插件")

    armature_data = bpy.data.armatures.new(metarig_name)
    metarig = bpy.data.objects.new(metarig_name, armature_data)
    bpy.context.collection.objects.link(metarig)

    make_sole_active(metarig)
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        module.create(metarig)
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
    return metarig


# Metarig face-rig bones: dropped before generation so the face rig (and its
# ~200 widgets) never gets built — facial expression is blend-shape driven.
_FACIAL_METARIG_PATTERNS = [
    r"^face$", r"^nose", r"^lip", r"^jaw", r"^chin", r"^ear\.(L|R)",
    r"^brow", r"^lid\.", r"^forehead", r"^temple", r"^cheek",
    r"^teeth\.", r"^tongue",
]


def is_facial_metarig_bone(name: str) -> bool:
    return any(re.match(p, name) for p in _FACIAL_METARIG_PATTERNS)


def remove_unmapped_metarig_bones(metarig: bpy.types.Object, pairs: list):
    mapped = set(metarig_bone for metarig_bone, _ in pairs)
    arm = metarig.data
    with ModeContext.editing(metarig):
        doomed = []
        for bone in arm.edit_bones:
            if bone.name in mapped:
                continue
            if is_facial_metarig_bone(bone.name):
                doomed.append(bone)
                continue
            if bone.name in ("spine.003", "spine.005", "breast.L", "breast.R",
                             "pelvis.L", "pelvis.R"):
                doomed.append(bone)
                continue
            # Palm bones have no VRM counterpart; the chain breaks otherwise.
            if re.match(r"^palm.*$", bone.name):
                doomed.append(bone)
                continue
            print(f"[vrm_overlay_rig] metarig bone not mapped, kept: {bone.name}")
        for bone in doomed:
            print(f"[vrm_overlay_rig] removing metarig bone: {bone.name}")
            arm.edit_bones.remove(bone)


def position_metarig_to_vrm(metarig: bpy.types.Object, vrm_object: bpy.types.Object,
                            pairs: list):
    arm_m, arm_v = metarig.data, vrm_object.data
    with ModeContext.editing(metarig):
        metarig.matrix_world = vrm_object.matrix_world

        # Pass 1: break welds first.  A connected child's head is glued to
        # its parent's tail, so setting one bone drags the other along —
        # that corrupted the foot (tail dragged 65mm to the toe head).
        was_connected: list[str] = []
        for metarig_bone_name, _vrm_bone_name in pairs:
            edit_bone = arm_m.edit_bones.get(metarig_bone_name)
            if edit_bone is not None and edit_bone.use_connect:
                was_connected.append(edit_bone.name)
                edit_bone.use_connect = False

        # Pass 2: exact fit (head, tail and roll all from the VRM bone).
        for metarig_bone_name, vrm_bone_name in pairs:
            edit_bone = arm_m.edit_bones.get(metarig_bone_name)
            vrm_bone = arm_v.bones.get(vrm_bone_name)
            if edit_bone is None or vrm_bone is None:
                continue
            edit_bone.head = vrm_bone.head_local
            edit_bone.tail = vrm_bone.tail_local
            # Align the roll too: head/tail alone leaves the bone free to
            # spin around its axis, which shows up as a ~180 deg rest-pose
            # mismatch on thighs/fingers and breaks matrix snapping.
            try:
                _axis, roll = bpy.types.Bone.AxisRollFromMatrix(
                    vrm_bone.matrix_local.to_3x3())
                edit_bone.roll = roll
            except Exception as exc:
                print(f"[vrm_overlay_rig] roll align failed for "
                      f"{metarig_bone_name}: {exc}")

        # Pass 3: restore chain CONNECTIVITY for Rigify (the leg rig demands
        # a connected thigh-shin-foot-toe chain).  Enabling use_connect snaps
        # the child head onto the parent tail; VRM joints are not contiguous
        # (VRoid foot->toe is a ~65mm gap), so the child head lands off its
        # VRM position, but the PARENT keeps its exact fit -- and the parent
        # is what the foot IK axes are derived from.  (Restoring the child
        # head afterwards would drag the PARENT tail along, since head and
        # tail are one shared point once connected -- that tilted the foot
        # ~30 deg and broke foot IK.)  Rigify walks chains by the
        # use_connect flag only, so the gap geometry is fine.
        for name in was_connected:
            edit_bone = arm_m.edit_bones.get(name)
            if edit_bone is None or edit_bone.parent is None:
                continue
            edit_bone.use_connect = True


def fix_metarig(metarig: bpy.types.Object, pairs: list):
    mapped = set(metarig_bone for metarig_bone, _ in pairs)
    arm = metarig.data

    with ModeContext.editing(metarig):
        # Keep spine.004 connected or Rigify drops the neck chain.
        spine_004 = arm.edit_bones.get("spine.004")
        if spine_004 is not None:
            spine_004.use_connect = True
            spine_004.use_connect = False
        if "spine.004" in mapped:
            spine_006 = arm.edit_bones.get("spine.006")
            if spine_006 is not None:
                spine_006.use_connect = True

        # Rigify's eye rig aims along the bone axis; VRoid eyes tilt outward.
        for bone_name in ("eye.L", "eye.R"):
            bone = arm.edit_bones.get(bone_name)
            if bone is not None:
                from mathutils import Vector
                bone.tail = bone.head + Vector((0.0, -bone.length, 0.0))
                bone.roll = 0.0

    # Single deform bone per limb segment keeps DEF -> VRM renaming 1:1.
    for bone in metarig.pose.bones:
        if re.match(r"^(upper_arm|forearm|thigh|shin)\.(L|R)$", bone.name):
            try:
                bone.rigify_parameters.segments = 1
            except Exception:
                pass
        if re.match(r"^(upper_arm|thigh)\.(L|R)$", bone.name):
            try:
                bone.rigify_parameters.rotation_axis = 'x'
            except Exception:
                pass
        # 5.3 的 human metarig 只有 thumb 不带 f_ 前缀（thumb.01.L），
        # 漏匹配会让拇指停在 automatic：super_finger 会按链平面重算 roll，
        # 拇指链近似直线时该平面退化，master 的旗帜部件就绕骨轴转飞了。
        if re.match(r"^(?:f_)?(pinky|ring|middle|index|thumb)\.01\.(L|R)$",
                    bone.name):
            try:
                bone.rigify_parameters.primary_rotation_axis = (
                    'Z' if bone.name.endswith('L') else '-Z')
            except Exception:
                pass


# ------------------------------------------------------------- limb bend


def ensure_limb_bend(metarig: bpy.types.Object) -> list:
    """Give each elbow/knee a minimum rest bend (toward the character's back).

    A perfectly straight limb chain is an IK singularity: with no fold
    direction in the rest pose the 5.3 solver only re-aims the chain (the
    end slides along the reach sphere) and can never shorten it, so hand_ik
    cannot pull the hand inward at all ("IK 手无法控制手").  Legs with a
    natural slight bend work; T-pose arms are exactly straight and break.
    Offsetting the mid joint a few mm off the root-end line gives the solver
    a fold direction.  The ADJ_ helper bones absorb the rest deviation at
    engage time, so snap accuracy is unaffected.
    """
    from mathutils import Vector
    arm = metarig.data
    placed = []

    # Facing: ankle -> toe on the horizontal plane; the bend goes backward.
    back = Vector((0.0, -1.0, 0.0))
    fb = arm.bones.get("foot.L")
    tb = arm.bones.get("toe.L")
    if fb is not None and tb is not None:
        d = Vector(tb.head_local) - Vector(fb.head_local)
        d.z = 0.0
        if d.length > 1e-4:
            back = Vector((-d.x, -d.y, 0.0)).normalized()

    min_bend = 0.006
    chains = [("upper_arm.L", "forearm.L", "hand.L"),
              ("upper_arm.R", "forearm.R", "hand.R"),
              ("thigh.L", "shin.L", "foot.L"),
              ("thigh.R", "shin.R", "foot.R")]

    with ModeContext.editing(metarig):
        for root_name, mid_name, end_name in chains:
            root = arm.edit_bones.get(root_name)
            mid = arm.edit_bones.get(mid_name)
            end = arm.edit_bones.get(end_name)
            if root is None or mid is None or end is None:
                continue
            joint = mid.head.copy()  # == root.tail when connected
            line = end.tail - root.head
            if line.length < 1e-6:
                continue
            t = max(0.0, min(1.0, (joint - root.head).dot(line)
                             / line.length ** 2))
            offset = joint - (root.head + line * t)
            if offset.length >= 0.5 * min_bend:
                continue  # already has a usable bend
            mid.head = root.head + line * t + back * min_bend
            placed.append((mid_name, list(mid.head)))
    bpy.context.view_layer.update()
    return placed


# ------------------------------------------------------------- heel fit


# Reference proportions of the stock Rigify human metarig (foot.L):
# foot length ~0.129, heel.02 head sits 0.0297 behind the ankle at ground
# level, and the bone runs 0.08 outward along the lateral axis.
_DEFAULT_FOOT_LEN = 0.129
_DEFAULT_HEEL_BEHIND = 0.0297
_DEFAULT_HEEL_LEN = 0.08


def _sole_height_near(vrm_object, ankle, ball):
    """Lowest mesh vertex around the foot region (world space).  Returns
    None when no mesh is bound to the armature."""
    from mathutils import Vector
    x_lo = min(ankle.x, ball.x) - 0.07
    x_hi = max(ankle.x, ball.x) + 0.07
    y_lo = min(ankle.y, ball.y) - 0.07
    y_hi = max(ankle.y, ball.y) + 0.07
    best = None
    for ob in bpy.data.objects:
        if ob.type != 'MESH':
            continue
        owned = ob.parent == vrm_object or any(
            m.type == 'ARMATURE' and m.object == vrm_object
            for m in ob.modifiers)
        if not owned:
            continue
        mw = ob.matrix_world
        for v in ob.data.vertices:
            co = mw @ v.co
            if (x_lo <= co.x <= x_hi and y_lo <= co.y <= y_hi
                    and co.z < ankle.z - 0.01):
                if best is None or co.z < best:
                    best = co.z
    return best


def fit_heel_bones(metarig: bpy.types.Object, vrm_object: bpy.types.Object,
                   pairs: list):
    """Place heel.02.L/R (foot roll pivots) on the VRM's actual heels.

    The stock metarig leaves heel.02 at its template spot; without this the
    generated foot-heel roll pivots ~147mm away from the model's heel and
    foot IK rolls around a bogus axis.
    """
    from mathutils import Matrix, Vector
    lookup = dict(pairs)
    arm = metarig.data
    placed = []
    with ModeContext.editing(metarig):
        for side in ('L', 'R'):
            fb = vrm_object.data.bones.get(lookup.get(f'foot.{side}', ''))
            tb = vrm_object.data.bones.get(lookup.get(f'toe.{side}', ''))
            heel = arm.edit_bones.get(f'heel.02.{side}')
            if fb is None or tb is None or heel is None:
                continue
            ankle = Vector(fb.head_local)
            ball = Vector(tb.head_local)
            foot_len = (Vector(fb.tail_local) - ankle).length
            scale = (foot_len / _DEFAULT_FOOT_LEN) if foot_len > 1e-6 else 1.0
            forward = Vector((ball.x - ankle.x, ball.y - ankle.y, 0.0))
            if forward.length < 1e-6:
                forward = Vector((0.0, -1.0, 0.0))
            forward.normalize()
            sole_z = _sole_height_near(vrm_object, ankle, ball)
            if sole_z is None:
                sole_z = min(ball.z, ankle.z - 0.085 * scale)
            sign = 1.0 if side == 'L' else -1.0
            center = Vector((ankle.x, ankle.y, sole_z)) - \
                forward * (_DEFAULT_HEEL_BEHIND * scale)
            half = _DEFAULT_HEEL_LEN * scale * 0.5
            heel.head = center - Vector((sign * half, 0.0, 0.0))
            heel.tail = center + Vector((sign * half, 0.0, 0.0))
            # Same axis convention as the template: local X = -forward,
            # local Y = outward, local Z = world up (lateral roll axis).
            orient = Matrix(((0.0, sign, 0.0),
                             (-sign, 0.0, 0.0),
                             (0.0, 0.0, 1.0)))
            _axis, roll = bpy.types.Bone.AxisRollFromMatrix(orient)
            heel.roll = roll
            placed.append((heel.name, list(heel.head), list(heel.tail)))
    bpy.context.view_layer.update()
    return placed


# ------------------------------------------------------------ rigify


def disable_ik_stretching(rig: bpy.types.Object):
    """Rigify limbs default to IK_Stretch=1.0 which rubber-bands the leg
    when the IK goal is out of reach; the original plugin turns it off.
    pole_vector=True keeps the knee/elbow pole widgets visible.

    The IK goal bones also carry a LIMIT_DISTANCE constraint that Rigify
    leaves ON_SURFACE: the goal is pinned onto the limb's reach sphere, so
    a fully extended limb (T-pose arms) can only slide along that sphere --
    hand_ik cannot pull the hand inward at all ("IK 手无法控制手").
    Switching the clamp to INSIDE keeps the goal reachable (the hand stays
    glued to it) while allowing inward bends."""
    count = 0
    ad = rig.animation_data
    for bone in rig.pose.bones:
        if "IK_Stretch" in bone and bone["IK_Stretch"] != 0.0:
            bone["IK_Stretch"] = 0.0
            count += 1
        if "pole_vector" in bone:
            bone["pole_vector"] = True
        for con in bone.constraints:
            if con.type != 'LIMIT_DISTANCE':
                continue
            if con.limit_mode != 'LIMITDIST_INSIDE':
                con.limit_mode = 'LIMITDIST_INSIDE'
                count += 1
            # Pin the clamp on.  Its Rigify driver follows IK_Stretch and
            # releases the goal at IK_Stretch=1, which lets the hand detach
            # from the chain tip when the goal is out of reach.
            if ad is not None:
                path = (f'pose.bones["{bone.name}"]'
                        f'.constraints["{con.name}"].influence')
                for fcu in list(ad.drivers):
                    if fcu.data_path == path:
                        ad.drivers.remove(fcu)
            if abs(con.influence - 1.0) > 1e-4:
                con.influence = 1.0
                count += 1
    bpy.context.view_layer.update()
    return count


def fix_mode_drivers(rig: bpy.types.Object):
    """Drop Rigify's IK_FK/pole_vector drivers and take over their effects.

    In Blender 5.3 the self-referential custom-property variables these
    drivers rely on resolve to 0 in the depsgraph, leaving the limb copy
    constraints pinned at influence 1.0 (IK/FK switch dead) and the pole
    constraint choice wrong.  Removing the drivers and driving the
    constraint stack directly from the plugin (set_limb_fk_mode /
    place_ik_controls) is deterministic.  The pole-target IK constraint is
    enabled permanently: this rig always places pole targets.
    """
    ad = rig.animation_data
    removed = 0
    if ad is not None:
        for fcu in list(ad.drivers):
            path = fcu.data_path
            if ('.influence' in path and 'ORG-' in path
                    and 'constraints' in path):
                ad.drivers.remove(fcu)
                removed += 1
            elif '.mute' in path and 'constraints' in path:
                ad.drivers.remove(fcu)
                removed += 1

    switched = 0
    for bone in rig.pose.bones:
        iks = [c for c in bone.constraints
               if c.type == 'IK' and getattr(c, 'pole_subtarget', '')]
        plain = [c for c in bone.constraints
                 if c.type == 'IK' and not getattr(c, 'pole_subtarget', '')]
        for c in plain:
            if not c.mute:
                c.mute = True
                switched += 1
        for c in iks:
            if c.mute:
                c.mute = False
                switched += 1
        for c in bone.constraints:
            if c.type == 'IK' and c.use_stretch:
                # Blender 5.3's reworked solver rubber-bands the limb to
                # reach (measured 0.75x arm-chain scale, which would leak
                # into the source bones as scale deltas through the bridge).
                c.use_stretch = False
                switched += 1
    bpy.context.view_layer.update()
    return removed, switched


def generate_rigify_rig(metarig: bpy.types.Object) -> bpy.types.Object:
    make_sole_active(metarig)
    bpy.ops.pose.rigify_generate()
    rig = bpy.context.view_layer.objects.active
    rig.matrix_world = metarig.matrix_world
    return rig


_FACIAL_PATTERNS = [
    r"^(ORG|DEF)-forehead.*$",
    r"^(ORG|DEF)-temple.*$",
    r"^((ORG|DEF)-)?brow.*$",
    r"^((MCH|ORG|DEF)-)?lid\.(B|T).*$",
    r"^((ORG|DEF)-)?ear\.(L|R).*$",
    r"^((MCH|ORG|DEF)-)?tongue.*$",
    r"^((ORG|DEF)-)?chin.*$",
    r"^((ORG|DEF)-)?cheek\.(B|T).*$",
    r"^(ORG-)?teeth\.(B|T)$",
    r"^((ORG|DEF)-)?nose.*$",
    r"^((ORG|DEF)-)?lip.*$",
    r"^((MCH|ORG|DEF)-)?jaw.*$",
    r"^MCH-mouth_lock$",
]


def remove_rig_facial_bones(rig: bpy.types.Object):
    arm = rig.data
    with ModeContext.editing(rig):
        doomed = []
        for bone in arm.edit_bones:
            if any(re.match(p, bone.name) for p in _FACIAL_PATTERNS):
                doomed.extend(bone.children_recursive)
                doomed.append(bone)
        seen = set()
        for bone in doomed:
            if bone.name in seen or bone.name not in arm.edit_bones:
                continue
            seen.add(bone.name)
            arm.edit_bones.remove(bone)


def rename_deform_bones(rig: bpy.types.Object, pairs: list) -> list:
    """Rename DEF-<metarig> (and ORG-eye) to the VRM bone name so the bridge
    can pair bones by name. Returns [(vrm_name, rig_name)] pairs."""
    arm = rig.data
    renamed = []
    with ModeContext.editing(rig):
        for metarig_bone_name, vrm_bone_name in pairs:
            if metarig_bone_name in ("eye.L", "eye.R"):
                rig_bone_name = f"ORG-{metarig_bone_name}"
            else:
                rig_bone_name = f"DEF-{metarig_bone_name}"
            bone = arm.edit_bones.get(rig_bone_name)
            if bone is None:
                print(f"[vrm_overlay_rig] rig bone missing, skip rename: {rig_bone_name}")
                continue
            bone.use_deform = True
            bone.name = vrm_bone_name
            renamed.append((vrm_bone_name, vrm_bone_name))
    return renamed


def place_tweaks_on_source(rig: bpy.types.Object, vrm_object: bpy.types.Object,
                           pairs: list) -> list:
    """Move limb tweak controls onto their VRM source joints.

    ensure_limb_bend offsets the elbow/knee a few mm to give the IK solver a
    fold direction, and the use_connect weld can slide a child joint onto its
    parent's tail -- but the tweak controls are copies of the ORG bones and
    therefore start at those displaced joints (forearm_tweak.L sits 6mm
    behind the elbow).  The tweaks drive the DEF chain directly
    (COPY_TRANSFORMS), so the visible spheres and the deform sit off the
    model.  Re-place each tweak over its source bone; the ORG chain keeps
    its bend, so the IK fold direction is unaffected."""
    from mathutils import Vector
    lookup = dict(pairs)
    arm = rig.data

    wanted = []
    for bone in arm.bones:
        match = re.match(r"^(.+)_tweak(\.[LR])$", bone.name)
        if match is None:
            continue
        vrm_name = lookup.get(match.group(1) + match.group(2))
        if vrm_name is not None:
            wanted.append((bone.name, vrm_name))

    to_rig = rig.matrix_world.inverted() @ vrm_object.matrix_world
    placed = []
    with ModeContext.editing(rig):
        for tweak_name, vrm_name in wanted:
            edit_bone = arm.edit_bones.get(tweak_name)
            vrm_bone = vrm_object.data.bones.get(vrm_name)
            if edit_bone is None or vrm_bone is None:
                continue
            head = to_rig @ Vector(vrm_bone.head_local)
            tail = to_rig @ Vector(vrm_bone.tail_local)
            direction = tail - head
            if direction.length < 1e-6:
                continue
            length = edit_bone.length
            edit_bone.head = head
            edit_bone.tail = head + direction.normalized() * length
            try:
                _axis, roll = bpy.types.Bone.AxisRollFromMatrix(
                    (to_rig @ vrm_bone.matrix_local.to_4x4()).to_3x3())
                edit_bone.roll = roll
            except Exception as exc:
                print(f"[vrm_overlay_rig] tweak roll align failed for "
                      f"{tweak_name}: {exc}")
            placed.append(tweak_name)
    bpy.context.view_layer.update()
    return placed


# ------------------------------------------------- control bone discovery


_CONTROL_SUFFIXES = ('', '_fk', '_ik', '_ik_target', '_master', '_parent',
                     '_ik_pole', '_ik_target_elbow', '_ik_target_knee')

# Rigify torso/head rigs name their controls independently of the metarig
# bone names (spine.004 -> 'neck', spine.006 -> 'head', ...).
# The FK chain names come first: they are the tweak bones' parents, so the
# snap keeps the tweak chain consistent.  Writing the chest/hips BBOX
# controls instead lets the tweak chain diverge in deep bends (sitting) and
# the DEF chain's STRETCH_TO stretches the body.
_CONTROL_ALIASES = {
    'J_Bip_C_Hips': ['spine_fk', 'hips'],
    'J_Bip_C_Spine': ['spine_fk.001'],
    'J_Bip_C_Chest': ['spine_fk.002', 'chest'],
    'J_Bip_C_UpperChest': ['spine_fk.003'],
    'J_Bip_C_Neck': ['neck'],
    'J_Bip_C_Head': ['head'],
}


def discover_controls(rig: bpy.types.Object, pairs: list) -> dict:
    """{vrm_bone_name: [control bone names]} — candidate controls that
    actually exist on the generated rig, resolved from metarig bone names
    plus explicit aliases for the torso/head rigs."""
    pose_bones = rig.pose.bones
    control_map = {}
    for metarig_bone_name, vrm_bone_name in pairs:
        candidates = []
        candidates.extend(_CONTROL_ALIASES.get(vrm_bone_name, []))
        candidates.append(metarig_bone_name)
        for suffix in _CONTROL_SUFFIXES:
            candidates.append(derived_name(metarig_bone_name, suffix))
        found = []
        for name in dict.fromkeys(candidates):
            if name in pose_bones and name not in found:
                found.append(name)
        control_map[vrm_bone_name] = found
    return control_map


# ------------------------------------------------------------- pipeline


def generate_overlay_rig(vrm_object: bpy.types.Object) -> dict:
    """Full generation pipeline. Returns a report dict."""
    report = {"steps": [], "pairs": [], "controls": {}}

    metarig = generate_metarig(f"{vrm_object.name}.metarig")
    report["steps"].append(f"metarig: {metarig.name}")

    pairs = compute_bone_pairs(metarig, vrm_object)
    report["pairs"] = pairs
    report["steps"].append(f"bone pairs: {len(pairs)}")

    if not pairs:
        raise RuntimeError("未能在 VRM 骨架与 metarig 之间建立骨骼对应关系")

    remove_unmapped_metarig_bones(metarig, pairs)
    position_metarig_to_vrm(metarig, vrm_object, pairs)
    fix_metarig(metarig, pairs)
    bends = ensure_limb_bend(metarig)
    report["steps"].append(f"limb bend: {len(bends)} joints")
    heels = fit_heel_bones(metarig, vrm_object, pairs)
    report["steps"].append(f"heel fit: {len(heels)} bones")

    rig = generate_rigify_rig(metarig)
    rig.name = f"{vrm_object.name}.rig"
    rig.data.name = rig.name
    report["steps"].append(f"rig: {rig.name}")

    remove_rig_facial_bones(rig)
    renamed = rename_deform_bones(rig, pairs)
    report["steps"].append(f"renamed deform bones: {len(renamed)}")

    tweaks = place_tweaks_on_source(rig, vrm_object, pairs)
    report["steps"].append(f"tweak fit: {len(tweaks)} bones")

    stretched = disable_ik_stretching(rig)
    report["steps"].append(f"IK stretch disabled on {stretched} bones")

    dropped, switched = fix_mode_drivers(rig)
    report["steps"].append(f"mode drivers fixed: dropped {dropped}, "
                           f"constraints {switched}")

    control_map = discover_controls(rig, pairs)
    report["controls"] = control_map

    # Keep the rig aligned with the source armature at all times.
    rig.matrix_world = vrm_object.matrix_world

    metarig.hide_set(True)
    report["metarig"] = metarig.name
    report["rig"] = rig.name
    return report


def store_mapping(rig: bpy.types.Object, pairs: list, control_map: dict):
    import json
    rig["vrmrig53_pairs"] = json.dumps(pairs)
    rig["vrmrig53_controls"] = json.dumps(control_map)


def load_mapping(rig: bpy.types.Object):
    import json
    pairs = json.loads(rig.get("vrmrig53_pairs", "[]"))
    control_map = json.loads(rig.get("vrmrig53_controls", "{}"))
    return pairs, control_map


def find_overlay_rig(vrm_object: bpy.types.Object):
    """The overlay rig previously generated for this armature, or None."""
    rig = bpy.data.objects.get(f"{vrm_object.name}.rig")
    return rig if rig is not None and rig.type == 'ARMATURE' else None


def remove_overlay_rig(vrm_object: bpy.types.Object) -> int:
    """Delete the overlay rig + metarig generated for this armature.

    Also removes the Rigify widget objects and UI text that came with the
    rig: they are not scene-linked, so deleting only the armature leaves
    them orphaned and they pile up in the .blend.  Returns the number of
    removed objects."""
    removed = 0
    rig_name = f"{vrm_object.name}.rig"
    for name in (rig_name, f"{vrm_object.name}.metarig"):
        ob = bpy.data.objects.get(name)
        if ob is None:
            continue
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if data.users == 0:
            if isinstance(data, bpy.types.Armature):
                bpy.data.armatures.remove(data)
            else:
                bpy.data.meshes.remove(data)
        removed += 1

    # Widget names are WGT-<rig name>_<bone name>; keep the trailing "_" so
    # an old "Armature.rig.001" pileup is not swept up with "Armature.rig".
    prefix = f"WGT-{rig_name}_"
    for ob in list(bpy.data.objects):
        if not ob.name.startswith(prefix):
            continue
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if data.users == 0:
            bpy.data.meshes.remove(data)
        removed += 1

    prefix = f"{rig_name}_ui"
    for txt in list(bpy.data.texts):
        if txt.name.startswith(prefix) and txt.users == 0:
            bpy.data.texts.remove(txt)
            removed += 1
    return removed
