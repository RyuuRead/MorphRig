<div align="center">

# MorphRig

**Procedural 3D Viewport Facial Board UI for Blender and MikuMikuRig**

<img width="780" alt="MorphRig Viewport Preview" src="Viewport%20Preview.png" />

</div>

## Overview

MorphRig generates a **Default** dual-mode facial rig (on-face controllers + synced compact joystick & 100% shape-key board) or a **Legacy** 2-lane Face Board directly from a character mesh's shape keys without external `.blend` templates. When MikuMikuRig is present, it embeds facial controls into the generated `RIG-*` armature for unified Pose Mode animation, and falls back to a single unified Standalone armature otherwise.

> Built to dock into the MikuMikuRig N-Panel tab (`MMR`) while keeping standalone boards and non-MMR rigs working out of the box.

---

## Features

| Feature | Description |
| --- | --- |
| **Default (Dual-Mode) & Legacy** | `Default` pairs head-locked on-face controllers (brows, eyelids, nose pills, cheeks if present, mouth, jaw, chin presets) with an external joystick + 100% overflow slider board framed for easy dragging. `Legacy` keeps the classic horizontal fader layout. |
| **Bi-Directional Live Sync** | On-face widgets and external board sliders stay synced live via C-native `max(...)` drivers (Auto-Run safe, zero doubling). Unbound on-face bones are auto-hidden, and eye look-at remains owned by MikuMikuRig. |
| **Follow Head Rotation Slider** | Live `0.0–1.0` slider controls how strongly the side board follows head rotation while staying anchored to the head pivot (no tail swing at `0.0`). On-face controllers remain locked to the head bone. |
| **MMR Armature Merge** | Embeds controls into `RIG-*` without touching MikuMikuRig bones, collections, or drivers (`MorphRig_` / `MorphRig: ` isolated). Standalone `Default` mode also uses a single armature so both rigs enter Pose Mode together. |
| **Multilingual Mapper** | Maps Japanese (MMD/VRoid), Chinese (Hoyoverse/Bilibili), and English shape keys with NFKC normalization, numeric variant fallback, specific `Lid Adj` / `Tongue` / `Mouth` labels, and auto-disambiguation (zero duplicate labels). |
| **[KuchiSync](https://github.com/RyuuRead/KuchiSync) Passthrough** | Releases and re-binds vowel shape key drivers (including multi-source dual-mode drivers) on demand for automated lip-sync baking. |

---

## Compatibility & Installation

Supported targets: **Blender 4.5 LTS**, **Blender 5.2 LTS**, and **Goo Engine 4.4.3**.

- **Blender 4.5 LTS and 5.2 LTS:** Package the `morphrig/` folder as a `.zip` containing `blender_manifest.toml` at the root, then install via **Edit > Preferences > Get Extensions > Install from Disk**.
- **Goo Engine 4.4.3:** Install the `morphrig/` `.zip` or copy the folder into `scripts/addons/`, then enable **Rigging: MorphRig** under **Edit > Preferences > Add-ons**.

---

## Usage

1. Select a character mesh with shape keys (or its `RIG-*` armature) in the 3D Viewport.
2. Open the `MMR` (or `MorphRig`) sidebar tab, pick **Board mode** (`Default` or `Legacy`), and click **Generate facial board**.
3. Adjust **Follow head rotation** (`0.0–1.0`) live to control how much the side board tilts with the head.
4. Switch to Pose Mode to animate either directly on the face or on the external board (both stay synced in `Default` mode).
5. Toggle **KuchiSync passthrough (release vowel drivers)** during lip-sync baking, or use **Rebuild board** and **Remove facial board** to clean up without affecting MikuMikuRig bones.

---

## Changelog

### Experimental
- Added **Default** dual-mode facial rig (head-locked on-face controllers + synced external joystick & 100% overflow slider board with outer frame) alongside **Legacy** classic mode.
- Added live **Follow head rotation** slider (`0.0–1.0`) anchored to the head pivot without tail-swing drift.
- Added bi-directional live sync using C-native `max(...)` drivers (Auto-Run safe), auto-hiding for unbound on-face bones, and unified single-armature standalone Mode 2.
- Split generic `Lid Adj`, `Tongue`, and `Mouth H/V` labels into specific names, added JP/CN translations & numeric variant fallback, and prevented duplicate slider labels.

### Release 1.1
- **Guard Against Accidental MMR Rigging on Facial Boards:** Fixed a bug where having a MorphRig Facial Board UI selected as the active object allowed MikuMikuRig's **Build a controller** to execute on the board itself (`RIG-MorphRig_Board_*`). Facial boards are now protected from being rigged as MMR character armatures while still pairing cleanly with `RIG-*` rigs.

---

## Credits & License

- Built as a companion add-on for [MikuMikuRig](https://github.com/XiaoFFGel/MikuMikuRig) with [KuchiSync](https://github.com/RyuuRead/KuchiSync) passthrough support.
- Verify headless tests with: `blender --background --factory-startup --python tests/test_morphrig.py`
- Licensed under `GPL-3.0-or-later` ([LICENSE](LICENSE)).
