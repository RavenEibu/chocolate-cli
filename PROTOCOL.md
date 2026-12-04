# M-VAVE Chocolate & Chocolate Plus SysEx Protocol

Reverse-engineered specification for **M-VAVE Chocolate** (`FootCtrl`) and **M-VAVE Chocolate Plus** (`FootCtrlPlus`).
Implemented in [`chocolate_cli/protocol.py`](chocolate_cli/protocol.py) and [`chocolate_cli/memory.py`](chocolate_cli/memory.py).

## Frame Structure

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

**Workaround** (implemented in `split_pages`):
1. No single write chunk crosses a 256-byte page boundary.
2. If a chunk starts at `addr % 256 == 0` with length > 1, byte 0 is split out into a separate 1-byte write performed last.

## M-VAVE Chocolate Memory Map (`1858` bytes; blocks `1009 + 849`)

| Address | Contents |
|---|---|
| `0` | Global mode: `0` PC A, `1` PC B, `2` Touch Screen, `3` Keyboard A, `4` Keyboard B, `5` MultiMedia, `6` Manufacturer Control, `7` Custom Control, `9` Advanced Custom Mode, `11` (`0x0B`) PC C |
| `1–11` | Reserved / unmapped (preserved) |
| `12` | External jack interface: `0` = Expression Pedal, `1` = TRS-MIDI |
| `13 + 161 * n` | Pedal record `n` (`A=0`, `B=1`, `C=2`, `D=3`), 161 bytes each |
| `657` | Expression / TRS-MIDI region (`657` reserved byte + 16 × 5-byte rows starting at `658`) |
| `818–1857` | Reserved / unmapped (preserved) |

### Pedal Record (`161` bytes on Chocolate; `417` bytes on Plus)

| Offset | Contents |
|---|---|
| `0` | Working mode: `0` = Single Step, `1` = Step Switch (Toggle A/B), `2` = Press Down / Release, `4` = Short Press / Long Press |
| `1–80` | Bank A: 16 slots × 5 bytes |
| `81–160` | Bank B: 16 slots × 5 bytes |
| `161–416` | (Plus only) Reserved / unmapped (preserved) |

Each 5-byte bank slot is `[active (1/0), channel - 1, msg_type, data1, data2]`:
- `msg_type = 0`: Program Change (`data1 = program`, `data2 = 0`)
- `msg_type = 1`: Control Change (`data1 = CC#`, `data2 = value`)
- `msg_type = 2`: Note On (`data1 = note`, `data2 = velocity`)
- `msg_type = 3`: Note Off (`data1 = note`, `data2 = velocity`)

Each 5-byte Expression / TRS-MIDI row is `[active (1/0), channel - 1, cc, loose, step_on]`.

## M-VAVE Chocolate Plus Memory Map (`23646` bytes; blocks `23 × 1009 + 439`)

| Address | Contents |
|---|---|
| `0` | Global mode: `2` = Custom Mode, `3` = Advanced Custom Mode |
| `1` | External jack interface: `0` = Expression Pedal, `1` = TRS-MIDI |
| `2–12` | Reserved (preserved) |
| `13–92` | Expression / TRS-MIDI codes (16 × 5 bytes) |
| `93 + 417 * (4 * (g - 1) + p)` | Group `g` (`1..8`), Pedal `p` (`A=0..D=3`), 417 bytes each |
| `13437–23636` | Reserved / other modes (preserved) |
| `23639` | Max Group Count − 1 |
| `23640` | Current Group − 1 |
| `23642` | Polarity Reversal (`0` = off, `1` = on) |
