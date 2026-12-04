# M-VAVE Chocolate & Chocolate Plus SysEx Protocol & Mode Reference

Reverse-engineered specification for **M-VAVE Chocolate** (`FootCtrl`) and **M-VAVE Chocolate Plus** (`FootCtrlPlus`).
Implemented in [`chocolate_cli/protocol.py`](chocolate_cli/protocol.py), [`chocolate_cli/memory.py`](chocolate_cli/memory.py), and [`chocolate_cli/monitor.py`](chocolate_cli/monitor.py).

## SysEx Frame Structure

```
F0 00 32 | type | c | n 00 00 02 | addr (4) | len<<4 (4) | payload | F7
```

| Field | Description |
|---|---|
| `type` | `0x0D` read request & response; `0x09` write request; `0x01` write ACK |
| `c`, `n` | Encode `V = 8 + len(data)`: `c = 0x01 \| ((V & 0xF) << 3)`, `n = V >> 4`. Read requests have `V = 8` (`41 00`). Note: `len(data) = 80` also yields `c = 0x41` with `n = 5`, so always decode full `V`. |
| `addr`, `len<<4` | 28-bit unsigned little-endian integers encoded as 4 seven-bit MIDI bytes |
| `payload` | `data + [checksum]` bit-packed as a continuous LSB-first 7-bit stream |

```python
checksum = (0xFB - sum(addr.to_bytes(4, "little")) - sum(length.to_bytes(4, "little")) - sum(data)) & 0xFF
```

- **Write ACK**: `F0 00 32 01 08 00 00 00 00 7F 01 F7`
- **Identity Request**: `F0 00 32 45 00 00 00 40 7F F7`
- **Identity Response**: 7-bit packed ASCII string `FootCtrl_031` / `FootCtrl_051` / `FootCtrlPlus_013` (`<model>_<firmware>`). Both models share USB VID:PID `4353:4b4d` (Jieli Technology "SINCO") with other M-VAVE adapters (such as MIDI B), so identity probing is required to distinguish them.

## Flash Persistence Workaround (256-Byte Page Bug)

On Chocolate Plus (and guarded defensively on Chocolate), a write (`0x09`) updates RAM immediately (ACK and readback succeed), but flash memory erases a 256-byte page (`addr % 256 == 0`) before programming **only if the write covers that page partially**. An aligned full-page write programs without erasing, leaving `old & new` after power-cycling.

**Workaround** (`split_pages`):
1. No single write chunk crosses a 256-byte page boundary.
2. If a chunk starts at `addr % 256 == 0` with length > 1, byte 0 is split out into a separate 1-byte write performed last.

---

## Global Modes Reference (Byte `0` on M-VAVE Chocolate)

| Byte `0` | Slug | CubeSuite Name | Output Type | What Each Footswitch Sends |
|---|---|---|---|---|
| `0` | `program-change-a` | Program Change A | MIDI PC | `A–D` send MIDI `PC` (0–127 in groups of 4); `A+B` bank down, `C+D` bank up. Display shows PC number. |
| `1` | `program-change-b` | Program Change B | MIDI PC | 32 banks × 4 `PC` presets; `A+B` bank down, `C+D` bank up. |
| `2` | `touch-screen` | Touch Screen | HID (Bluetooth) | Mobile swipe gestures: `A` Swipe Up, `B` Swipe Down, `C` Swipe Left, `D` Swipe Right. |
| `3` | `keyboard-a` | Keyboard A | HID Keyboard | Arrow keys: `A` Up, `B` Down, `C` Left, `D` Right (page turner / sheet music). |
| `4` | `keyboard-b` | Keyboard B | HID Keyboard | Navigation keys: `A` Page Up, `B` Page Down, `C` Space, `D` Enter. |
| `5` | `multimedia` | MultiMedia Keyboard | HID Media | Standard media transport keys (Play/Pause, Vol, Prev/Next). |
| `6` | `manufacturer-control` | Manufacturer Control | Proprietary MIDI | Hardcoded commands for companion M-VAVE hardware (Tank-G, Looper Pro, Cube Baby). |
| `7` | `custom-control` | Custom Control | MIDI CC (Simple) | 1 CC per switch stored in header bytes `2..9` (`[cc, toggle]`). Momentary (`toggle=0`): sends `CC=127` on press, `CC=0` on release. Latching (`toggle=1`): alternates `CC=127` / `CC=0` per press. |
| `8` | `video-model` | Video Model | HID Video | Video playback control (`A` Rewind, `B` Forward, `C` Play/Pause, `D` Loop). |
| `9` | `advanced-custom` | Advanced Custom Mode | Full MIDI | Per-switch working mode (`0–4`) and up to 16 MIDI messages in Bank A + 16 in Bank B (`PC`, `CC`, `Note On`, `Note Off`). |
| `10` | `custom-keyboard` | Custom Keyboard | HID Keyboard | User-assigned computer keys per switch (`A–Z`, arrows, Space, Enter, etc.). |
| `11` (`0x0B`) | `program-change-c` | Program Change C | MIDI PC | Third Program Change bank/display layout for compatible multi-effects. |

---

## Working Modes Reference (Offset `0` of Pedal Record in Advanced Custom Mode)

| Code | Slug | Name | Exact Trigger Behavior |
|---|---|---|---|
| `0` | `single-step` | Single Step (Bank A only) | Sends all messages in **Bank A** on every tap (triggered on release). Bank B is unused. |
| `1` | `step-switch` | Step Switch (Toggle A / B) | Alternates between **Bank A** and **Bank B** on each press (latching stompbox toggle). |
| `2` | `press-release` | Press Down / Release | Sends **Bank A** immediately on press down, and **Bank B** on release (momentary). |
| `3` | `long-step` | Long Step (Hold) | Sends **Bank A** when the footswitch is held down (long press). |
| `4` | `short-long` | Short Press / Long Press | Sends **Bank A** on a short tap, and **Bank B** on a long press. |

---

## MIDI Message Slot Format (5 Bytes per Slot, up to 16 Slots per Bank)

Each slot is `[active (1/0), channel - 1 (0..15), msg_type, data1 (0..127), data2 (0..127)]`:

| `msg_type` | Name | Wire MIDI Bytes Emitted | Typical Use |
|---|---|---|---|
| `0` | Program Change (`PC`) | `0xC0 \| (ch - 1)`, `data1` | Switch rigs / presets (0–127) |
| `1` | Control Change (`CC`) | `0xB0 \| (ch - 1)`, `data1`, `data2` | Toggle stomps, tuner, tap tempo, scenes |
| `2` | Note On | `0x90 \| (ch - 1)`, `data1`, `data2` | Trigger DAW clips, samplers, synths |
| `3` | Note Off | `0x80 \| (ch - 1)`, `data1`, `data2` | Release MIDI note |

> **Hardware note:** All active messages in a bank are sent back-to-back immediately when triggered. The Chocolate firmware does not store per-message delay/timing values.

---

## M-VAVE Chocolate Memory Map (`1858` bytes; blocks `1009 + 849`)

| Address | Contents |
|---|---|
| `0` | Global mode (`0..11`, see table above) |
| `1` | Reserved (preserved) |
| `2–3` | Custom Control (Mode 7) Pedal A: `[cc, toggle]` |
| `4–5` | Custom Control (Mode 7) Pedal B: `[cc, toggle]` |
| `6–7` | Custom Control (Mode 7) Pedal C: `[cc, toggle]` |
| `8–9` | Custom Control (Mode 7) Pedal D: `[cc, toggle]` |
| `10–11` | Reserved (preserved) |
| `12` | External jack interface: `0` = Expression Pedal, `1` = TRS-MIDI |
| `13 + 161 * n` | Pedal record `n` (`A=0`, `B=1`, `C=2`, `D=3`), 161 bytes each (`0`: working mode, `1–80`: Bank A, `81–160`: Bank B) |
| `657` | Expression / TRS-MIDI region (`657` reserved byte + 16 × 5-byte rows starting at `658`: `[active, ch-1, cc, loose, step_on]`) |
| `818–1857` | Reserved / unmapped (preserved) |

## M-VAVE Chocolate Plus Memory Map (`23646` bytes; blocks `23 × 1009 + 439`)

| Address | Contents |
|---|---|
| `0` | Global mode: `2` = Custom Mode, `3` = Advanced Custom Mode |
| `1` | External jack interface: `0` = Expression Pedal, `1` = TRS-MIDI |
| `2–12` | Reserved (preserved) |
| `13–92` | Expression / TRS-MIDI codes (16 × 5 bytes) |
| `93 + 417 * (4 * (g - 1) + p)` | Group `g` (`1..8`), Pedal `p` (`A=0..D=3`), 417 bytes each (`0`: working mode, `1–80`: Bank A, `81–160`: Bank B, `161–416`: reserved) |
| `13437–23636` | Reserved / other modes (preserved) |
| `23639` | Max Group Count − 1 |
| `23640` | Current Group − 1 |
| `23642` | Polarity Reversal (`0` = off, `1` = on) |
