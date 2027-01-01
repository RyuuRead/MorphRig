<div align="center">

# MorphRig

**Dual-Mode Procedural Facial Rig & 3D Viewport Board for Blender**

[![Version](https://img.shields.io/badge/version-1.2.0-3b82f6?style=flat-square)](morphrig/blender_manifest.toml)
[![Blender](https://img.shields.io/badge/Blender-4.2%2B-f5792a?style=flat-square&logo=blender&logoColor=white)](https://www.blender.org/)
[![License](https://img.shields.io/badge/license-GPL--3.0-22c55e?style=flat-square)](LICENSE)

*One click from raw shape keys to a head-locked on-face rig and a synced control board — zero templates required.*

<br />

<img width="840" alt="MorphRig v1.2 Dual-Mode Preview" src="https://github.com/user-attachments/assets/7b0f8521-becd-4e36-b454-9ba45d811f2f" />

<sub><b>▶ <a href="https://github.com/user-attachments/assets/50bef64c-cdd1-46ac-886c-aab42d96c6d2">Watch v1.2 Demo (27s · 1.1 MB)</a></b> &nbsp;·&nbsp; <a href="#quick-start">Quick Start</a> &nbsp;·&nbsp; <a href="#whats-new-in-12">What's New</a> &nbsp;·&nbsp; <a href="#installation">Install</a></sub>

</div>

---

## Overview

MorphRig generates a 2-lane Face Board and a 2D `a / o-u-i-e` Mouth Joystick Rig directly from a character mesh's shape keys without external `.blend` templates. When MikuMikuRig is present, it embeds facial controls into the generated `RIG-*` armature for unified Pose Mode animation, and falls back to Standalone Mode otherwise.

> Built to dock into the MikuMikuRig N-Panel tab (`MMR`) while keeping standalone boards and non-MMR rigs working out of the box.

---

## New Rig Style!

Version **1.2.0** is a full workflow overhaul. Instead of choosing between animating directly on the face or dragging sliders off to the side, **MorphRig now gives you both at once** — synced, lightweight, and tailored strictly to the shape keys your character actually uses.

- **Head-locked On-Face Rig** — animate brows, eyelids, nose pills, cheeks, mouth, jaw, and compound expression presets right on the character.
- **Synced Side Board** — 2D joysticks + compact 100% overflow bank with procedural icons and a single draggable outer frame.
- **Automatic Cleanup** — zero-delta shape keys are skipped during scan; unbound bones, unused board slots, and orphaned widgets are purged automatically.
- **Active Object Workflow** — switching characters updates the panel target automatically without manual re-picking.

---

## Visual Tour

### Default (Dual-Mode) vs Legacy (Classic)

| Default — Dual-Mode (`v1.2`) | Legacy — Classic 2-Lane |
| :---: | :---: |
| <img width="420" alt="MorphRig Default Mode 2" src="https://github.com/user-attachments/assets/7b0f8521-becd-4e36-b454-9ba45d811f2f" /> | <img width="420" alt="MorphRig Legacy Mode 1" src="https://github.com/user-attachments/assets/bace7705-b7e8-4c57-922a-ebda7aaca609" /> |
| On-face rig + joystick & icon-capped overflow board | Classic horizontal faders + 4-way vowel pad |

### N-Panel Controls & Rig Layers

<table>
<tr>
<td width="300" align="center">
  <img width="260" alt="MorphRig N-Panel UI" src="https://github.com/user-attachments/assets/9a42e9a9-bbdc-4e02-b9d8-7d3f1b41447c" />
</td>
<td valign="top">

- **Auto Target** — follows your active mesh or armature instantly.

- **Live Pose Sync** & **Sync Keyframes** — independent toggles for lightweight editing vs full keyframe mirroring.

- **Bake Keyframes** — batch-sync `On-Face ↔ Board` in `Sparse` (keys only) or `Dense` mode over Action or Scene range.

- **Detach from MMR Rig** — convert an embedded board back to standalone without losing settings or poses.

- **Facial Rig Layers (`★` Solo)** — isolate `Board (All)`, `On-Face (All)`, `Brow.L`, `Brow.R`, `Eye.L`, `Eye.R`, `Mouth`, or `Extras` without touching MikuMikuRig body layers.

</td>
</tr>
</table>

---

## What's New in 1.2

| Area | Highlight |
| :--- | :--- |
| **Dual-Mode Sync** | C-native `max(...)` drivers (zero doubling, Auto-Run safe). Unified snapshot-diff sync handles manual `I` insertions, Auto-Keying, off-playhead Dope Sheet deletions (including locked/rot/scale cleanup), and Dope Sheet moves across **single- and multi-character scenes**. |
| **Bake Keyframes** | One-click `On-Face ↔ Board` batch baking (`Sparse` / `Dense`, `Action` / `Scene` range) with an optional toggle to turn off Live Sync afterward for faster playback. |
| **Rig Layers + Solo** | Per-region visibility and `★` solo isolation with **Left/Right** splits for Brows and Eyes. Hiding `Board (All)` hides its label mesh too. |
| **Follow Head Rotation** | Live `0.0–1.0` slider anchored to the head pivot (upright board at `0.0` with no tail drift; on-face controls stay locked to the head). |
| **Engine Optimizations** | Merged static frame bones (`203 → 119`), cached zero-alloc active shape-key scan (**246 ms → 0.27 ms** warm), local-space face landmark detection, and $O(M \log K)$ binary-search keyframe lookup. |
| **Multilingual Mapper** | Japanese (MMD/VRoid), Chinese (Hoyoverse/Bilibili), and English shape keys with NFKC normalization, specific `Lid Adj` / `Tongue` / `Mouth` labels, and duplicate-free auto-disambiguation. |

---

## Quick Start

1. Select a character mesh with shape keys (or its `RIG-*` armature).
2. Open the **`MMR`** (or **`MorphRig`**) tab in the 3D Viewport sidebar (`N`).
3. Choose **Board mode** (`Default` or `Legacy`) and click **Generate facial board**.
4. Animate on the face, on the side board, or both — toggle **Sync Keyframes** when you want matching curves on both sides, or run **Bake Keyframes** when you're done blocking.
5. Use **Facial Rig Layers** (`★` to solo) to keep the viewport clutter-free, and toggle **KuchiSync passthrough** when baking automated lip-sync.

---

## Installation

1. Grab the latest archived addon (**.zip**) version from **[RELEASES](https://github.com/RyuuRead/MorphRig/releases)** page.
2. Open Blender and go to **Edit > Preferences > Get Extensions > Open the [∨] menu on top right > install from disk > select the downloaded zip file**

---

## Compatibility & Testing (By AI Agent)

Designed for **Blender 4.2+**, and verified headless on **Goo Engine 4.4.3**, **Blender 4.5.18 LTS**, and **Blender 5.2.6 LTS** (including Blender 5.2 Slotted Actions):

```bash
blender --background --factory-startup --python tests/test_morphrig.py
```

### Ecosystem Integration
- **[MikuMikuRig](https://github.com/XiaoFFGel/MikuMikuRig)** — embeds seamlessly into `RIG-*` with isolated `MorphRig_` / `MorphRig: ` namespaces and guards against accidental re-rigging of boards. (Main support)
- **[KuchiSync](https://github.com/RyuuRead/KuchiSync)** — releases and re-binds vowel drivers (including dual-mode multi-source drivers) on demand. (idk if i want to continue this)
- **PoseSnap** — compatible with Mode 2 driver maps for expression import. (not fully ready yet)

---

## Changelog

<details open>
<summary><b>v1.2.0</b> — Dual-Mode Overhaul, Rig Layers, Bake & Engine Optimization</summary>

- Added **Default** dual-mode facial rig (head-locked on-face controls + joystick & 100% overflow board with procedural icons) alongside **Legacy** mode.
- Added independent **Live Pose Sync** & **Sync Keyframes** toggles with unified snapshot-diff insert/delete/move sync across single- and multi-board scenes.
- Added **Bake Keyframes (`On-Face <-> Board`)** (`Sparse`/`Dense`, `Action`/`Scene`, optional Live Sync disable).
- Added **Facial Rig Layers** with toggle & `★` solo (`Board`, `On-Face`, `Brow.L/R`, `Eye.L/R`, `Mouth`, `Extras`).
- Added auto-purge for zero-delta shape keys, unbound bones/labels, and orphaned widgets.
- Added active-object target following, live **Follow head rotation** slider (`0.0–1.0`), and **Detach from MMR rig**.
- Optimized Mode 2 frame bones, cached shape-key scanning, local-space landmark detection, and binary-search keyframe lookup.
- More **translation library**
- More QoL I guess

</details>

<details>
<summary><b>v1.1.0</b> — MMR Rigging Guard</summary>

- Prevented MikuMikuRig's **Build a controller** from accidentally rigging MorphRig Facial Boards (`RIG-MorphRig_Board_*`).

</details>

---

<div align="center">
<sub>Licensed under <a href="LICENSE">GPL-3.0-or-later</a> · Built by <b>RyuuRead (mahlimalilham) and Gemini</b></sub>
</div>
