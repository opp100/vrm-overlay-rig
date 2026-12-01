# VRM Overlay Rig

[English](README.md) | [中文](README.zh-CN.md)

在 VRM 骨架上生成 **Rigify 叠加姿态层**的 Blender 5.3 插件。游戏动画保留在原始骨架上播放，叠加层作为可随时烘焙回关键帧的实时姿态调整层。

![VRM Overlay Rig 面板](docs/preview.png)

## 功能

- **生成 Overlay Rig** — 在当前 VRM 人形骨架上拟合一套 Rigify 控制器（通过 VRM 插件映射人形骨骼，缺失时回退 VRoid `J_Bip_*` 命名）
- **贴合当前姿态** — 把控件对齐到当前游戏姿态；若接管中会先自动释放、贴合后重新接管，模型不会被拉扯变形
- **接管 / 释放（Rig 驱动）** — 接管后由 Rig 驱动骨架（调整层生效）；释放后恢复游戏动画驱动
- **烘焙回关键帧** — 把 Rig 调整后的姿态写回游戏动作的关键帧
- **IK / FK 切换** — 用 `hand_ik` / `foot_ik`（IK）或 `upper_arm_fk` 系控制器（FK）摆四肢，面板实时显示当前模式
- **防拉伸桥接** — 桥接时把骨骼缩放钉死为 1，坐姿等深弯姿态也不会拉扯网格
- **中英双语界面** — 跟随 Blender 界面语言自动切换（中文 / English）

## 环境要求

- Blender 5.3+
- 启用 **Rigify**（偏好设置 → 插件）
- 推荐安装 **VRM 插件**用于人形骨骼映射（可选——缺失时回退 `J_Bip_*` 命名）

## 安装

1. 下载或克隆本仓库
2. 把 `vrm_overlay_rig/` 文件夹拷贝到 Blender 的 `scripts/addons/` 目录
   （或将 `vrm_overlay_rig/` 文件夹压缩后，用 *编辑 → 偏好设置 → 插件 → 从磁盘安装*）
3. 在偏好设置 → 插件中启用 **VRM Overlay Rig**

## 使用

面板位于 *3D 视口 → 侧边栏（N）→ VRM Overlay Rig*。

1. **原始骨架** 选择播放游戏动画的骨架
2. **生成 Overlay Rig** — 在旁边生成控制 Rig（已存在时跳过，勾选「覆盖已有 Rig」可重建）
3. **贴合当前姿态** — 把控件对齐到当前帧（可选）
4. **接管 / 释放** — 接管后用控件摆姿势（作为调整层）
5. **烘焙回关键帧** — 把调整后的姿态写回游戏动作
6. **切换 IK / FK** — 四肢在 IK / FK 摆姿方式之间切换

提示：**状态切换** 盒子里始终显示当前 IK/FK 模式以及 Rig 驱动是否处于接管中。

## 致谢

特别感谢 [VRM Rigify](https://github.com/nanoskript/vrm-rigify)（Nanoskript）提供的思路，本项目在其基础上展开（MIT License）。

## 许可证

MIT，详见 [LICENSE](LICENSE)。Copyright (c) 2026 opp100。
