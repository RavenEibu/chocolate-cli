# chocolate-cli

A Linux **CLI, TUI, and PyQt6 GUI** configurator for **M-VAVE Chocolate** (`FootCtrl`) and **M-VAVE Chocolate Plus** (`FootCtrlPlus`) MIDI foot controllers — no mobile app or CubeSuite required.

> Forked and completely rewritten in English from [jones12ax7/chocolate-cli](https://github.com/jones12ax7/chocolate-cli), with protocol references from [cbix/mvave-chocolate-sysex](https://github.com/cbix/mvave-chocolate-sysex). Licensed under **GPL-3.0-or-later**.

---

## Key Features

- **Desktop GUI (`chocolate-gui`)**: Dark-themed PyQt6 studio interface with visual A–D footswitch strip, dynamic Bank A / Bank B labels per working mode, global mode & expression pedal editor, profile sidebar, live TOML/diff preview, and safe threaded flash writes with progress bar.
- **Interactive TUI (`chocolate-tui`)**: Full terminal UI built with Python's standard `curses` library (zero external dependencies) — edit pedals, modes, expression codes, profiles, and preview diffs right in the terminal.
- **Full CLI (`chocolate-cli`)**: Scriptable commands for status, TOML dump/write, verified backups/restores, global mode switching, single-pedal edits, and profile management.
- **Named Profiles**: Save, list, inspect, diff, rename, delete, import/export, and apply `.toml` profiles (stored in `~/.config/chocolate-cli/profiles/`).
- **Respects Every Working Mode**: Properly reads and preserves each footswitch's working mode (`single-step`, `step-switch`, `press-release`, `short-long`, or raw mode values) instead of overwriting them.
- **Multi-SINCO Auto-Detection**: Probes all connected ALSA `SINCO` / `SINCO_N` MIDI devices via SysEx identity (`FootCtrl_*`) so it never confuses your Chocolate with an M-VAVE MIDI B adapter.
- **Safety First**:
  - Automatic full-memory `.bin` backup before every write.
  - Human-readable diff preview and explicit confirmation before flashing.
  - 256-byte flash-page boundary splitting workaround (prevents the firmware flash corruption bug).
  - Post-write readback verification byte-for-byte.
  - Offline editing mode in both GUI and TUI.

---

## Requirements

- Linux with ALSA MIDI (`/dev/snd/midiC*D*`)
- Python **3.11+** (CLI and TUI use only the Python standard library)
- **PyQt6** for the GUI (`sudo pacman -S python-pyqt6` on Arch, `sudo apt install python3-pyqt6` on Debian/Ubuntu, or `pip install PyQt6`)
- Optional: `aseqdump` and `aseqsend` (`alsa-utils`) for ALSA sequencer read fallback when PipeWire/DAWs hold the raw MIDI device

---

## Quick Start

Run directly from the repository:

```bash
# Check connected pedal status
./chocolate.py status

# Launch the PyQt6 desktop GUI
./chocolate.py gui

# Launch the terminal UI (TUI)
./chocolate.py tui
```

Or install as editable package (`chocolate-cli`, `chocolate-tui`, `chocolate-gui` commands):

```bash
pip install --no-build-isolation -e .
```

---

## CLI Reference

```bash
# Inspect connected pedal
./chocolate.py status
./chocolate.py show

# Stream live MIDI messages as you press footswitches
./chocolate.py monitor --raw

# List all Global Modes and Pedal Working Modes with descriptions
./chocolate.py mode list

# Verified double-read backup & restore
./chocolate.py backup
./chocolate.py restore ~/.config/chocolate-cli/backups/chocolate-20261204-180000.bin --dry-run
./chocolate.py restore ~/.config/chocolate-cli/backups/chocolate-20261204-180000.bin

# Manage named profiles
./chocolate.py profile save headrush-mx5 --description "HeadRush MX5 live rig"
./chocolate.py profile list
./chocolate.py profile show headrush-mx5
./chocolate.py profile diff headrush-mx5
./chocolate.py profile apply headrush-mx5 --dry-run
./chocolate.py profile apply headrush-mx5

# Change global mode
./chocolate.py mode list
./chocolate.py mode get
./chocolate.py mode set advanced-custom --dry-run

# Edit a single pedal directly
./chocolate.py pedal get D
./chocolate.py pedal set D --mode short-long --bank-a cc:52=127 --bank-b cc:50=127 --dry-run

# Write any TOML file
./chocolate.py write examples/chocolate-press-release.toml --dry-run
./chocolate.py write examples/chocolate-press-release.toml
```

---

## Profile TOML Format

```toml
model = "chocolate"
global_mode = "advanced-custom"
description = "Example Press/Release + Short/Long profile"

[interface]
type = "trs-midi"  # "expression" or "trs-midi"
codes = []

[A]
mode = "press-release"  # single-step | step-switch | press-release | short-long
bank_a = [
  { cc = 50, value = 127 },
]
bank_b = [
  { cc = 50, value = 0 },
]

[D]
mode = "short-long"
bank_a = [
  { cc = 52, value = 127 },
]
bank_b = [
  { cc = 50, value = 127 },
]
```

Supported MIDI message entries (up to 16 per bank, `ch` defaults to `1`):
- `{ pc = 5 }` or `{ pc = 5, ch = 2 }`
- `{ cc = 50, value = 127 }`
- `{ note_on = 60, velocity = 127 }`
- `{ note_off = 60, velocity = 0 }`
- `{ raw_type = 4, data1 = 10, data2 = 0 }` (preserves arbitrary/custom message types)

Legacy bank aliases (`short`/`long` and `press`/`release`) are also accepted when reading TOML files.

---

## Troubleshooting

- **Pedal does not respond over USB**: Make sure the pedal is switched **ON**, connected via USB, and **disconnected from Bluetooth / CubeSuite** (if Bluetooth was recently connected, power-cycle the pedal).
- **Device busy (`EBUSY`)**: Close DAWs (e.g. Ardour) or apps holding the raw MIDI device `/dev/snd/midiC*D*`.
- **Multiple `SINCO` devices**: Handled automatically — `chocolate-cli` probes each `SINCO` device and picks the one that identifies as `FootCtrl` or `FootCtrlPlus`. You can also pass `-d /dev/snd/midiC9D0`.

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## License

GNU General Public License v3.0 or later ([LICENSE](LICENSE)). Provided AS IS, without warranty — always keep a `.bin` backup of your pedal memory.
