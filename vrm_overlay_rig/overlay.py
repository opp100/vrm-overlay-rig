# SPDX-License-Identifier: MIT
# Overlay posing layer for vrm_overlay_rig.

"""Bridge via helper bones + snap + bake-back.

Workflow (overlay mode):
  1. Game animation keeps playing on the ORIGINAL armature (J_Bip bones).
  2. The generated rig sits next to it; "snap" (optional) aligns the rig
     controls to the current pose so the widgets overlay the character.
  3. "Engage" creates helper bones under the rig's deform bones and
     COPY_TRANSFORMS bridges from the source bones to those helpers.
     At engage time each helper is aligned to the source bone's current
     matrix, so the pose does not jump; from then on the source bone
     follows the rig's DELTA, which is exactly an adjustment layer.
  4. "Bake" evaluates the bridged result and writes keyframes back into
     the game action on the original armature.

Why helper bones: many rig chains (fingers, feet) are stretch/aim driven,
so their output roll cannot be reproduced by writing FK control matrices.
A helper bone absorbs the constant frame difference at engage time, so
correctness never depends on the snap being perfect.
"""

import math
import re

import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix, Quaternion, Vector

BRIDGE_TAG = "vrmrig53"
HELPER_PREFIX = "ADJ_"

# Control suffixes that must NOT be auto-snapped: parent/follow controls and
# IK pole targets hold positions that don't correspond 1:1 to a source bone.
_EXCLUDE_SUFFIXES = ('_parent', '_ik_pole', '_ik_target_elbow',
                     '_ik_target_knee', '_parent_widget')

# IK goal/pole controls are placed by place_ik_controls instead of the
# generic FK snap: goals need an IK-on correction pass and poles sit at
# joints (knee/elbow), not at any bone's origin.
_IK_GOAL_SOURCES = {'foot_ik': 'foot', 'toe_ik': 'toe', 'hand_ik': 'hand'}
_IK_POLE_SOURCES = {
    'thigh_ik_target': ('thigh', 'shin', 'foot'),
    'upper_arm_ik_target': ('upper_arm', 'forearm', 'hand'),
}


# ------------------------------------------------------------------ utils


def world_matrix(obj: bpy.types.Object, pose_bone: bpy.types.PoseBone) -> Matrix:
    return obj.matrix_world @ pose_bone.matrix


def set_rigid_matrix(pose_bone: bpy.types.PoseBone, matrix: Matrix):
    """Set a pose bone's matrix from a scale-free transform.

    Snap residuals can carry scale: the rig's DEF chain is STRETCH_TO driven
    and stretches when the tweak chain diverges in deep bends (sitting), and
    the matrix setter would write that scale into the controls.  Scaled
    controls then stretch the tweak chain further and compound into visible
    body stretching (chest / spine_fk.003 blown up 5-24x).  Controls and
    helpers are pose-adjustment bones and must stay rigid."""
    loc, rot, _scale = matrix.decompose()
    pose_bone.matrix = Matrix.LocRotScale(loc, rot, Vector((1.0, 1.0, 1.0)))


def angle_between(q1: Quaternion, q2: Quaternion) -> float:
    """Rotation difference in degrees."""
    q1n = q1.normalized()
    q2n = q2.normalized()
    dot = abs(q1n.dot(q2n))
    dot = max(-1.0, min(1.0, dot))
    return math.degrees(2.0 * math.acos(dot))


def ensure_object_mode():
    active = bpy.context.view_layer.objects.active
    if active is not None and active.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')


def is_excluded_control(name: str) -> bool:
    # Strip the .L/.R / .NNN trailing markers before matching suffixes.
    base = re.sub(r'(\.[A-Za-z]\d*|\.\d+)$', '', name)
    base = re.sub(r'(\.[A-Za-z]\d*|\.\d+)$', '', base)
    if re.search(r'(^|_)ik($|_)', base):
        return True  # goals/poles: handled by place_ik_controls
    return any(base.endswith(suffix) for suffix in _EXCLUDE_SUFFIXES)


# ------------------------------------------------------------- snap


def find_primary_control(rig: bpy.types.Object, vrm_bone_name: str,
                         control_map: dict):
    """Pick ONE control bone to drive: prefer FK controls, fall back to any
    unconstrained candidate.  A single control per source bone keeps the
    chain math deterministic."""
    candidates = control_map.get(vrm_bone_name, [vrm_bone_name])
    ordered = sorted(
        candidates,
        key=lambda n: (0 if n.endswith('_fk') or n.startswith('spine_fk')
                       or n in ('hips', 'chest', 'neck', 'head') else 1))
    for name in ordered:
        if is_excluded_control(name):
            continue
        pose_bone = rig.pose.bones.get(name)
        if pose_bone is None or len(pose_bone.constraints) > 0:
            continue
        return pose_bone
    return None


def _limb_copy_constraints(rig: bpy.types.Object):
    """[(owner_bone, fk_con, ik_con)] COPY_TRANSFORMS pairs that switch each
    ORG limb bone between its FK control and its IK output.  Matched by
    subtarget naming so localized constraint names don't matter."""
    result = []
    for bone in rig.pose.bones:
        copies = [c for c in bone.constraints if c.type == 'COPY_TRANSFORMS'
                  and getattr(c, 'subtarget', '')]
        fk = next((c for c in copies if '_fk' in c.subtarget), None)
        ik = next((c for c in copies if '_ik' in c.subtarget), None)
        if fk is not None and ik is not None:
            result.append((bone.name, fk, ik))
    return result


_LIMB_ROOTS = {
    'thigh': 'thigh_parent', 'shin': 'thigh_parent',
    'foot': 'thigh_parent', 'toe': 'thigh_parent',
    'upper_arm': 'upper_arm_parent', 'forearm': 'upper_arm_parent',
    'hand': 'upper_arm_parent',
}


def _limb_prop_bone(org_name: str):
    base = org_name[4:] if org_name.startswith('ORG-') else org_name
    base, _sep, side = base.rpartition('.')
    root = base.split('.')[0]
    parent = _LIMB_ROOTS.get(root)
    return f'{parent}.{side}' if parent and side else None


def sync_limb_influences(rig: bpy.types.Object) -> int:
    """Write each limb's copy-constraint influences from its IK_FK prop."""
    count = 0
    for owner, _fk, ik in _limb_copy_constraints(rig):
        prop_bone = rig.pose.bones.get(_limb_prop_bone(owner) or '')
        if prop_bone is None or 'IK_FK' not in prop_bone:
            continue
        want = 1.0 - float(prop_bone['IK_FK'])
        if abs(ik.influence - want) > 1e-4:
            ik.influence = want
            count += 1
    return count


@persistent
def sync_ikfk_on_update(_scene, depsgraph):
    """Keep the IK_FK custom properties live for the Rigify N-panel sliders.

    Rigify's IK_FK drivers are removed at generate time (self-referential
    variables read 0 in Blender 5.3), so writing the IK_FK property alone
    would never flip the limb between FK and IK -- upper_arm_fk etc. stayed
    inert and only the ADJ_ helpers could move the model.  This handler
    mirrors the property into the copy-constraint influences whenever the
    armature is touched.  (view_layer.update() from scripts does not run
    handlers; the toggle operator covers that path.)"""
    rigs = set()
    datas = set()
    for update in depsgraph.updates:
        uid = update.id
        if isinstance(uid, bpy.types.Object) and uid.type == 'ARMATURE':
            rigs.add(uid)
        elif isinstance(uid, bpy.types.Armature):
            datas.add(uid)
    if datas:
        for ob in bpy.data.objects:
            if ob.type == 'ARMATURE' and ob.data in datas:
                rigs.add(ob)
    for ob in rigs:
        pose = ob.pose
        if pose is not None and any('IK_FK' in b for b in pose.bones):
            sync_limb_influences(ob)


def set_limb_mode(rig: bpy.types.Object, mode: str) -> int:
    """Force every limb to FK or IK.  Rigify's IK_FK drivers are removed at
    generate time (they mis-evaluate in Blender 5.3), so the copy-constraint
    influences are written directly here.  The IK_FK custom property is kept
    in sync for the N-panel widgets."""
    count = 0
    value = 1.0 if mode == 'FK' else 0.0
    for bone in rig.pose.bones:
        if 'IK_FK' in bone and abs(bone['IK_FK'] - value) > 1e-4:
            bone['IK_FK'] = value
            count += 1
    count += sync_limb_influences(rig)
    bpy.context.view_layer.update()
    return count


def set_limb_fk_mode(rig: bpy.types.Object) -> int:
    return set_limb_mode(rig, 'FK')


# ------------------------------------------------- tweak / master alignment


def tweak_control_map(rig: bpy.types.Object, pairs: list) -> dict:
    """{tweak_name: (vrm_name, mode)} — tweak controls that drive DEF bones.

    mode 'matrix': the tweak is a DEF bone's COPY_TRANSFORMS target and takes
    the source bone's full matrix.  mode 'head': a trailing STRETCH_TO anchor
    whose head only is consumed, aligned to the source bone's tail.
    """
    result = {}
    for _metarig_name, vrm_name in pairs:
        owner = rig.pose.bones.get(vrm_name)
        if owner is None:
            continue
        for con in owner.constraints:
            sub = getattr(con, 'subtarget', '') or ''
            if 'tweak' not in sub.lower():
                continue
            if con.type == 'COPY_TRANSFORMS':
                result[sub] = (vrm_name, 'matrix')
            elif con.type == 'STRETCH_TO' and sub not in result:
                result[sub] = (vrm_name, 'head')
    return result


def align_tweak_controls(rig: bpy.types.Object, source: bpy.types.Object,
                         pairs: list) -> int:
    """Snap every tweak control onto its source bone.

    The limb and torso DEF bones are plain COPY_TRANSFORMS of these tweaks,
    so anything the tweak chain misses shows up as deform and widget drift:
    a leftover tweak offset keeps forearm_tweak.L off the arm after a normal
    snap, and the IK solve redistributes the ORG chain under a snapped FK
    control.  Writing the tweaks is the final word on the DEF chain's pose,
    so run this in the FINAL limb mode (after restore_limb_ikfk): the tweak
    parents move with the IK/FK switch."""
    ensure_object_mode()
    to_rig = rig.matrix_world.inverted() @ source.matrix_world
    placed = 0
    for tweak_name, (vrm_name, mode) in tweak_control_map(rig, pairs).items():
        tweak = rig.pose.bones.get(tweak_name)
        src = source.pose.bones.get(vrm_name)
        if tweak is None or src is None:
            continue
        if mode == 'matrix':
            set_rigid_matrix(tweak, to_rig @ src.matrix)
        else:
            current = rig.matrix_world @ tweak.matrix
            current.translation = to_rig @ Vector(src.tail)
            set_rigid_matrix(tweak, rig.matrix_world.inverted() @ current)
        bpy.context.view_layer.update()
        placed += 1
    return placed


def align_master_controls(rig: bpy.types.Object, source: bpy.types.Object,
                          pairs: list) -> int:
    """Snap the finger master controls onto their source bones.

    The master's transform feeds the finger chain root through drivers, so
    the per-phalanx control pins must be re-written after this call.  Without
    this the master keeps a leftover rotation from earlier posing and its
    flag widget drifts off the finger."""
    ensure_object_mode()
    to_rig = rig.matrix_world.inverted() @ source.matrix_world
    placed = 0
    for _metarig_name, vrm_name in pairs:
        master_name = re.sub(r'(\.[LR])$', r'_master\1', _metarig_name)
        master = rig.pose.bones.get(master_name)
        src = source.pose.bones.get(vrm_name)
        if master is None or src is None:
            continue
        set_rigid_matrix(master, to_rig @ src.matrix)
        bpy.context.view_layer.update()
        placed += 1
    return placed


def capture_limb_ikfk(rig: bpy.types.Object) -> dict:
    return {b.name: b["IK_FK"] for b in rig.pose.bones if "IK_FK" in b}


def restore_limb_ikfk(rig: bpy.types.Object, saved: dict):
    for name, value in saved.items():
        bone = rig.pose.bones.get(name)
        if bone is not None and "IK_FK" in bone:
            bone["IK_FK"] = value
    sync_limb_influences(rig)
    bpy.context.view_layer.update()


def snap_rig_to_pose(rig: bpy.types.Object, source: bpy.types.Object,
                     pairs: list, control_map: dict) -> dict:
    """Copy each source bone's world matrix onto its rig control bone.

    Positions converge exactly; rotations may leave a roll residual on
    stretch/aim driven chains (fingers, feet) — the engage step absorbs
    that residual via helper bones, so this is only widget alignment.
    """
    ensure_object_mode()
    saved_ikfk = capture_limb_ikfk(rig)
    set_limb_fk_mode(rig)
    try:
        def rig_depth(name: str) -> int:
            bone = rig.data.bones.get(name)
            return len(bone.parent_recursive) if bone is not None else 0

        mapping = []
        for _metarig_name, vrm_name in pairs:
            if vrm_name.endswith("FaceEye"):
                continue  # aim-driven eyes, no direct matrix match
            src = source.pose.bones.get(vrm_name)
            ctrl = find_primary_control(rig, vrm_name, control_map)
            if src is None or ctrl is None:
                continue
            mapping.append((rig_depth(ctrl.name), ctrl.name, vrm_name))

        mapping.sort(key=lambda item: item[0])

        for _depth, ctrl_name, vrm_name in mapping:
            ctrl = rig.pose.bones[ctrl_name]
            src = source.pose.bones[vrm_name]
            src_world = world_matrix(source, src)
            set_rigid_matrix(ctrl, rig.matrix_world.inverted() @ src_world)
            bpy.context.view_layer.update()

        # Correction passes: fold the deform-vs-source residual back into the
        # control.  Only for ORG-driven DEF chains (fingers, toes, neck/head):
        # tweak-driven DEFs are re-aligned onto the source at the end of the
        # snap, and folding them here would displace the FK control to
        # compensate a tweak offset that is about to be reset.
        driven_org = {v for _m, v in pairs
                      if (rig.pose.bones.get(v) is not None
                          and any(c.type == 'COPY_TRANSFORMS'
                                  and (getattr(c, 'subtarget', '') or '')
                                  .startswith('ORG-')
                                  for c in rig.pose.bones[v].constraints))}
        for _pass in range(2):
            for _depth, ctrl_name, vrm_name in mapping:
                if vrm_name not in driven_org:
                    continue
                rig_bone = rig.pose.bones.get(vrm_name)
                src_bone = source.pose.bones.get(vrm_name)
                ctrl = rig.pose.bones[ctrl_name]
                if rig_bone is None or src_bone is None:
                    continue
                rig_world = world_matrix(rig, rig_bone)
                src_world = world_matrix(source, src_bone)
                residual = src_world @ rig_world.inverted()
                current = rig.matrix_world @ ctrl.matrix
                set_rigid_matrix(
                    ctrl, rig.matrix_world.inverted() @ (residual @ current))
                bpy.context.view_layer.update()

        ik = place_ik_controls(rig, source, pairs)
    finally:
        # Must always come back from the FK window, or the limbs stay in FK
        # mode and hand_ik / foot_ik go dead.
        restore_limb_ikfk(rig, saved_ikfk)

    # Final widget alignment, in the restored limb mode: the tweak parents
    # move with the IK/FK switch, so aligning before the restore is futile.
    # The master feeds the finger chain root through drivers, so re-pin the
    # primaries after it and give the tweaks the last word on the deform.
    align_master_controls(rig, source, pairs)
    for _depth, ctrl_name, vrm_name in mapping:
        ctrl = rig.pose.bones[ctrl_name]
        src = source.pose.bones[vrm_name]
        set_rigid_matrix(ctrl, rig.matrix_world.inverted()
                         @ world_matrix(source, src))
        bpy.context.view_layer.update()
    align_tweak_controls(rig, source, pairs)

    ctrl_for = {vrm_name: ctrl_name for _depth, ctrl_name, vrm_name in mapping}
    for ctrl_name, vrm_name in ik["placed"]:
        ctrl_for.setdefault(vrm_name, ctrl_name)

    deviations = []
    for _metarig_name, vrm_name in pairs:
        if vrm_name.endswith("FaceEye"):
            continue
        rig_bone = rig.pose.bones.get(vrm_name)
        src_bone = source.pose.bones.get(vrm_name)
        if rig_bone is None or src_bone is None:
            continue
        rig_world = world_matrix(rig, rig_bone)
        src_world = world_matrix(source, src_bone)
        pos_err = (rig_world.to_translation() - src_world.to_translation()).length
        rot_err = angle_between(rig_world.to_quaternion(), src_world.to_quaternion())
        deviations.append((vrm_name, ctrl_for.get(vrm_name, ''), pos_err, rot_err))

    return {"count": len(mapping), "ik_placed": len(ik["placed"]),
            "deviations": deviations}


def place_ik_controls(rig: bpy.types.Object, source: bpy.types.Object,
                      pairs: list) -> dict:
    """Place IK goals and pole targets from the current source pose.

    Goals (foot_ik/hand_ik/toe_ik) get the source bone's world matrix and a
    short IK-on correction loop, so the deform output matches even when the
    control's rest axes differ from the deform bone's.  Poles
    (thigh_ik_target/upper_arm_ik_target) sit at the knee/elbow offset along
    the limb's bend direction (straight limbs fall back to the end bone's
    facing).  Limb IK_FK is forced on for the placement and restored after.
    """
    ensure_object_mode()
    lookup = dict(pairs)
    saved = capture_limb_ikfk(rig)
    set_limb_mode(rig, 'IK')
    try:
        def posed(vrm_name):
            pb = source.pose.bones.get(vrm_name) if vrm_name else None
            return world_matrix(source, pb) if pb is not None else None

        placed = []
        goals = []
        for side in ('.L', '.R'):
            # Poles first: they bias the IK solve the goal corrections rely on.
            for ctrl_base, (root_b, mid_b, end_b) in _IK_POLE_SOURCES.items():
                ctrl = rig.pose.bones.get(ctrl_base + side)
                if ctrl is None:
                    continue
                hip_m = posed(lookup.get(root_b + side))
                knee_m = posed(lookup.get(mid_b + side))
                end_m = posed(lookup.get(end_b + side))
                if hip_m is None or knee_m is None or end_m is None:
                    continue
                hip = hip_m.to_translation()
                knee = knee_m.to_translation()
                end = end_m.to_translation()
                bend = knee - (hip + end) * 0.5
                if bend.length < 1e-4:
                    # Straight limb: follow the end bone's facing instead.
                    bend = (end_m @ Vector((0.0, 0.0, 1.0))) - end
                    if bend.length < 1e-4:
                        bend = Vector((0.0, -1.0, 0.0))
                bend.normalize()
                pole_world = knee + bend * (0.35 * (knee - hip).length)
                world = rig.matrix_world @ ctrl.matrix
                world.translation = pole_world
                set_rigid_matrix(ctrl, rig.matrix_world.inverted() @ world)
                placed.append((ctrl.name, lookup.get(mid_b + side)))

            for ctrl_base, src_base in _IK_GOAL_SOURCES.items():
                ctrl = rig.pose.bones.get(ctrl_base + side)
                src_name = lookup.get(src_base + side)
                src_m = posed(src_name)
                if ctrl is None or src_m is None:
                    continue
                set_rigid_matrix(ctrl, rig.matrix_world.inverted() @ src_m)
                goals.append((ctrl.name, src_name))
                placed.append((ctrl.name, src_name))
        bpy.context.view_layer.update()

        # Fold the deform-vs-source residual back into the goal matrices.
        # Each step is kept only if it actually reduces the error: when the IK
        # chain cannot fully follow (e.g. a clamped goal) a blind fold
        # diverges -- measured 647mm drift on one arm in testing.
        for _pass in range(2):
            for ctrl_name, src_name in goals:
                rig_bone = rig.pose.bones.get(src_name)
                src_bone = source.pose.bones.get(src_name)
                ctrl = rig.pose.bones.get(ctrl_name)
                if rig_bone is None or src_bone is None or ctrl is None:
                    continue
                rig_world = world_matrix(rig, rig_bone)
                src_world = world_matrix(source, src_bone)
                before = (rig_world.to_translation()
                          - src_world.to_translation()).length
                residual = src_world @ rig_world.inverted()
                current = rig.matrix_world @ ctrl.matrix
                set_rigid_matrix(
                    ctrl, rig.matrix_world.inverted() @ (residual @ current))
                bpy.context.view_layer.update()
                new_world = world_matrix(rig, rig_bone)
                after = (new_world.to_translation()
                         - src_world.to_translation()).length
                if after > before:
                    set_rigid_matrix(ctrl, rig.matrix_world.inverted() @ current)
                    bpy.context.view_layer.update()
    finally:
        restore_limb_ikfk(rig, saved)
    return {"placed": placed}


# ------------------------------------------------------------- helpers


def helper_name(vrm_bone_name: str) -> str:
    return HELPER_PREFIX + vrm_bone_name


def ensure_helper_bones(rig: bpy.types.Object, pairs: list) -> int:
    """Create one non-deform helper bone under each deform bone.  The
    helper's pose basis is set at engage time and never animated."""
    ensure_object_mode()
    arm = rig.data
    created = 0
    wanted = []
    for _metarig_name, vrm_name in pairs:
        if vrm_name in arm.bones:
            wanted.append((helper_name(vrm_name), vrm_name))
    missing = [(h, v) for h, v in wanted if h not in arm.bones]
    if not missing:
        return 0

    active = bpy.context.view_layer.objects.active
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        for h_name, vrm_name in missing:
            parent = arm.edit_bones.get(vrm_name)
            if parent is None:
                continue
            eb = arm.edit_bones.new(h_name)
            eb.head = parent.head
            eb.tail = parent.tail
            eb.roll = parent.roll
            eb.parent = parent
            eb.use_connect = False
            eb.use_deform = False
            created += 1
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.context.view_layer.objects.active = active
    for h_name, _vrm in missing:
        bone = arm.bones.get(h_name)
        if bone is not None:
            bone.hide = True
    bpy.context.view_layer.update()
    return created


def align_helpers_to_source(rig: bpy.types.Object, source: bpy.types.Object,
                            pairs: list) -> dict:
    """Set each helper's matrix to its source bone's CURRENT matrix.

    Called before the bridge constraints are attached, while the source is
    still driven by the game action.  After this, helper_pose =
    deform_pose @ inv(deform_engaged) @ source_engaged — i.e. the rig's
    delta from the engage moment is layered onto the game pose.
    """
    ensure_object_mode()
    report = []
    for _metarig_name, vrm_name in pairs:
        s = source.pose.bones.get(vrm_name)
        h = rig.pose.bones.get(helper_name(vrm_name))
        if s is None or h is None:
            continue
        desired = rig.matrix_world.inverted() @ source.matrix_world @ s.matrix
        set_rigid_matrix(h, desired)
        bpy.context.view_layer.update()
        got = rig.matrix_world @ h.matrix
        want = source.matrix_world @ s.matrix
        pos_err = (got.to_translation() - want.to_translation()).length
        rot_err = angle_between(got.to_quaternion(), want.to_quaternion())
        report.append((vrm_name, pos_err, rot_err))
    return {"aligned": len(report), "checks": report}


# ------------------------------------------------------------- bridge


def bridge_constraint_name(vrm_bone_name: str) -> str:
    return f"{BRIDGE_TAG}_{vrm_bone_name}"


def add_bridges(rig: bpy.types.Object, source: bpy.types.Object,
                pairs: list, influence: float = 1.0) -> int:
    """COPY_TRANSFORMS on each source bone targeting the HELPER bone of the
    same pair.  Influence 0 = game animation drives; 1 = rig drives.

    A COPY_SCALE from the rig's root is stacked on top: the helper's world
    matrix picks up scale from the rig's stretch chains (DEF STRETCH_TO /
    half-weight torso copy blends in deep bends) and copying it would
    stretch the skinned mesh.  Game skeletons are scale-free, so pinning
    the scale to 1 keeps the bridge rigid."""
    ensure_object_mode()
    count = 0
    has_root = 'root' in rig.pose.bones
    for _metarig_name, vrm_name in pairs:
        src = source.pose.bones.get(vrm_name)
        h_name = helper_name(vrm_name)
        if src is None or rig.pose.bones.get(h_name) is None:
            continue
        cname = bridge_constraint_name(vrm_name)
        for existing in list(src.constraints):
            if existing.name == cname:
                src.constraints.remove(existing)
        con = src.constraints.new('COPY_TRANSFORMS')
        con.name = cname
        con.target = rig
        con.subtarget = h_name
        con.target_space = 'WORLD'
        con.owner_space = 'WORLD'
        con.influence = influence
        if has_root:
            sname = f"{BRIDGE_TAG}_scale_{vrm_name}"
            for existing in list(src.constraints):
                if existing.name == sname:
                    src.constraints.remove(existing)
            con_s = src.constraints.new('COPY_SCALE')
            con_s.name = sname
            con_s.target = rig
            con_s.subtarget = 'root'
            con_s.target_space = 'WORLD'
            con_s.owner_space = 'WORLD'
            con_s.influence = 1.0
        count += 1
    bpy.context.view_layer.update()
    return count


def set_bridge_influence(source: bpy.types.Object, influence: float) -> int:
    count = 0
    for bone in source.pose.bones:
        for con in bone.constraints:
            if (con.name.startswith(BRIDGE_TAG)
                    and con.type == 'COPY_TRANSFORMS'):
                con.influence = influence
                count += 1
    bpy.context.view_layer.update()
    return count


def bridge_is_engaged(source: bpy.types.Object) -> bool:
    for bone in source.pose.bones:
        for con in bone.constraints:
            if (con.name.startswith(BRIDGE_TAG)
                    and con.type == 'COPY_TRANSFORMS'
                    and con.influence > 0.5):
                return True
    return False


def remove_bridges(source: bpy.types.Object) -> int:
    count = 0
    for bone in source.pose.bones:
        for con in list(bone.constraints):
            if con.name.startswith(BRIDGE_TAG):
                bone.constraints.remove(con)
                count += 1
    bpy.context.view_layer.update()
    return count


# ------------------------------------------------------------- bake


def ensure_action_slot(source: bpy.types.Object, action: bpy.types.Action):
    """Blender 5.x slotted actions: the action must be bound to a slot of
    this object or keyframes land nowhere."""
    if source.animation_data is None:
        source.animation_data_create()
    anim = source.animation_data
    anim.action = action
    if getattr(anim, "action_slot", None) is None:
        slots = getattr(action, "slots", None)
        if slots:
            for slot in slots:
                if slot.target_id_type == 'OBJECT':
                    anim.action_slot = slot
                    break
            else:
                anim.action_slot = slots[0]


def bake_bridged_pose(source: bpy.types.Object, frames: list,
                      action_name: str = None) -> dict:
    """Write the current (bridged) pose of every bridged bone into the
    action on `source` at the given frames.

    The rig-adjusted pose only exists as a constraint evaluation result,
    so for each bone we: capture the evaluated world matrix -> mute the
    bridge -> write the matrix back into the bone's own channels ->
    keyframe.  Verification re-reads the channels and compares against the
    captured pose.
    """
    ensure_object_mode()
    scene = bpy.context.scene
    old_frame = scene.frame_current

    bridged = []
    for bone in source.pose.bones:
        cons = [c for c in bone.constraints
                if c.name.startswith(BRIDGE_TAG)]
        if cons:
            bridged.append((bone.name, cons))

    # Parent-first write order: a child's matrix setter resolves against the
    # parent's CURRENT evaluated matrix, so parents must land first.
    bridged.sort(key=lambda item: len(source.pose.bones[item[0]].parent_recursive))

    results = {"frames": [], "bridged": len(bridged), "max_pos_err": 0.0,
               "max_rot_err": 0.0}

    if action_name:
        action = bpy.data.actions.get(action_name)
        if action is None:
            action = bpy.data.actions.new(action_name)
        ensure_action_slot(source, action)

    for frame in frames:
        scene.frame_set(frame)
        bpy.context.view_layer.update()

        # 1) Capture the rig-adjusted pose while the bridge is live.
        captured = {}
        for bone_name, _cons in bridged:
            pbone = source.pose.bones[bone_name]
            captured[bone_name] = (
                world_matrix(source, pbone), pbone.rotation_mode)

        # 2) Mute the bridge so the channels we write survive.
        for _bone_name, cons in bridged:
            for con in cons:
                con.mute = True
        bpy.context.view_layer.update()

        frame_pos_err = 0.0
        frame_rot_err = 0.0

        for bone_name, _cons in bridged:
            pbone = source.pose.bones[bone_name]
            eval_matrix, rot_mode = captured[bone_name]

            pbone.rotation_mode = rot_mode
            pbone.matrix = source.matrix_world.inverted() @ eval_matrix
            bpy.context.view_layer.update()

            pbone.keyframe_insert(data_path="location", frame=frame)
            if rot_mode == 'QUATERNION':
                pbone.keyframe_insert(data_path="rotation_quaternion", frame=frame)
            elif rot_mode == 'AXIS_ANGLE':
                pbone.keyframe_insert(data_path="rotation_axis_angle", frame=frame)
            else:
                pbone.keyframe_insert(data_path="rotation_euler", frame=frame)
            pbone.keyframe_insert(data_path="scale", frame=frame)

            written = world_matrix(source, pbone)
            pos_err = (written.to_translation() - eval_matrix.to_translation()).length
            rot_err = angle_between(written.to_quaternion(), eval_matrix.to_quaternion())
            frame_pos_err = max(frame_pos_err, pos_err)
            frame_rot_err = max(frame_rot_err, rot_err)

        # 3) Restore the bridge for further posing.
        for _bone_name, cons in bridged:
            for con in cons:
                con.mute = False
        bpy.context.view_layer.update()

        results["frames"].append((frame, frame_pos_err, frame_rot_err))
        results["max_pos_err"] = max(results["max_pos_err"], frame_pos_err)
        results["max_rot_err"] = max(results["max_rot_err"], frame_rot_err)

    scene.frame_set(old_frame)
    return results
