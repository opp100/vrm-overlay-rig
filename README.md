# VRM Overlay Rig

[English](README.md) | [中文](README.zh-CN.md)

A Blender 5.3 add-on that generates a **Rigify-based overlay posing rig** on a VRM skeleton. Game animation keeps playing on the original armature while the rig acts as a live **pose-adjustment layer** that can be baked back into keyframes at any time.

![VRM Overlay Rig panel](docs/preview.en.png)

## Features

- **Generate Overlay Rig** — fits a Rigify control rig to the active VRM humanoid skeleton (VRM add-on bone mapping, with VRoid `J_Bip_*` name fallback)
- **Snap to Current Pose** — aligns the widgets to the current game pose; if the rig drive is engaged it auto-releases first and re-engages after, so the model is never stretched or deformed
- **Engage / Release (Rig Drive)** — engaged: the rig drives the skeleton as an adjustment layer; released: the game animation drives again
- **Bake to Keyframes** — writes the rig-adjusted pose back into the game action
- **IK / FK switching** — pose limbs with `hand_ik` / `foot_ik` (IK) or `upper_arm_fk`-style controls (FK), with a live mode readout
- **Scale-safe bridge** — bone scale is pinned to 1 across the bridge, so deep poses (sitting etc.) never stretch the mesh
- **Bilingual UI** — Chinese / English, follows Blender's interface language

## Requirements

- Blender 5.3+
- **Rigify** enabled (Preferences → Add-ons)
- **VRM Add-on** recommended for humanoid bone mapping (optional — falls back to `J_Bip_*` naming)

## Installation

1. Download or clone this repository
2. Copy the `vrm_overlay_rig/` folder into Blender's `scripts/addons/` directory
   (or zip the `vrm_overlay_rig/` folder and use *Edit → Preferences → Add-ons → Install from Disk*)
3. Enable **VRM Overlay Rig** in Preferences → Add-ons

## Usage

The panel lives in *3D Viewport → Sidebar (N) → VRM Overlay Rig*.

1. Set **Original Skeleton** to the armature that plays the game animation
2. **Generate Overlay Rig** — builds the control rig next to it (skipped if one already exists — tick *Overwrite Existing Rig* to rebuild)
3. **Snap to Current Pose** — aligns the widgets to the current frame (optional)
4. **Engage / Release (Rig Drive)** — engage to pose with the widgets as an adjustment layer
5. **Bake to Keyframes** — write the adjusted pose back into the game action
6. **Switch IK / FK** — switch limbs between IK and FK posing

Tip: the **Switches** box always shows the current IK/FK mode and whether the rig drive is engaged.

## Acknowledgments

Special thanks to [VRM Rigify](https://github.com/nanoskript/vrm-rigify) by Nanoskript — this project started from the idea behind it and builds on it (MIT License).

## License

MIT — see [LICENSE](LICENSE). Copyright (c) 2026 opp100.
