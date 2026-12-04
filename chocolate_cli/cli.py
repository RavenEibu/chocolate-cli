# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The chocolate-cli authors
"""Command-line interface for M-VAVE Chocolate & Chocolate Plus."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .device import open_pedal
from .memory import (
    apply_device_config,
    config_to_toml,
    decode_memory,
    describe_address,
    diff_configs,
    load_toml_file,
    plan_writes,
    regions,
    single_bytes,
)
from .models import (
    CHOCOLATE,
    INTERFACES,
    INTERFACE_NAMES,
    MODELS_BY_KEY,
    MSG_TYPE_CC,
    MSG_TYPE_NOTE_OFF,
    MSG_TYPE_NOTE_ON,
    MSG_TYPE_PC,
    PEDALS,
    WORKING_MODES,
    WRITE_PAUSE,
    BankMessage,
    ChocolateError,
    DeviceConfig,
    PedalConfig,
    parse_working_mode,
    working_mode_description,
    working_mode_label,
)
from .monitor import MidiEvent, monitor_pedal
from .profiles import ProfileStore


def _confirm(prompt: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        raise ChocolateError("Confirmation required; re-run with --yes in non-interactive mode")
    ans = input(f"{prompt} [y/N]: ").strip().lower()
    return ans in ("y", "yes")


def _parse_msg_spec(spec: str) -> BankMessage:
    """Parse CLI message spec:
    - pc:<num>[@ch]
    - cc:<num>=<val>[@ch]
    - note_on:<num>=<vel>[@ch]
    - note_off:<num>=<vel>[@ch]
    """
    raw = spec.strip()
    ch = 1
    if "@" in raw:
        raw, ch_str = raw.rsplit("@", 1)
        if not ch_str.isdigit() or not (1 <= int(ch_str) <= 16):
            raise ChocolateError(f"Invalid channel in '{spec}' (expected 1..16)")
        ch = int(ch_str)

    if ":" not in raw:
        raise ChocolateError(
            f"Invalid message '{spec}'. Use pc:N, cc:N=V, note_on:N=V, or note_off:N=V (optional @ch)"
        )
    kind, rest = raw.split(":", 1)
    kind = kind.strip().lower()
    if kind == "pc":
        if not rest.isdigit() or not (0 <= int(rest) <= 127):
            raise ChocolateError(f"Invalid PC number in '{spec}' (expected 0..127)")
        return BankMessage(channel=ch, msg_type=MSG_TYPE_PC, data1=int(rest))
    if kind in ("cc", "note_on", "note_off"):
        if "=" not in rest:
            raise ChocolateError(f"Message '{spec}' requires '=VALUE' (0..127)")
        d1_s, d2_s = rest.split("=", 1)
        if not (d1_s.isdigit() and d2_s.isdigit()):
            raise ChocolateError(f"Invalid numeric values in '{spec}'")
        d1, d2 = int(d1_s), int(d2_s)
        if not (0 <= d1 <= 127 and 0 <= d2 <= 127):
            raise ChocolateError(f"Values in '{spec}' must be 0..127")
        mtype = {
            "cc": MSG_TYPE_CC,
            "note_on": MSG_TYPE_NOTE_ON,
            "note_off": MSG_TYPE_NOTE_OFF,
        }[kind]
        return BankMessage(channel=ch, msg_type=mtype, data1=d1, data2=d2)
    raise ChocolateError(f"Unknown message type '{kind}' in '{spec}'")


def _apply_with_preview(
    dev,
    store: ProfileStore,
    old_mem: bytearray,
    new_cfg: DeviceConfig,
    *,
    dry_run: bool,
    assume_yes: bool,
    pause: float,
) -> None:
    model = dev.model
    old_cfg = decode_memory(model, old_mem)
    new_mem = apply_device_config(model, old_mem, new_cfg)
    writes = plan_writes(model, old_mem, new_mem)
    changes = diff_configs(old_cfg, new_cfg)

    if not writes:
        print("No changes to write: pedal already matches this configuration.")
        return

    print("Planned changes:")
    for line in changes:
        print(f"  - {line}")
    print(f"Flash operations: {len(writes)} chunk(s)")

    if dry_run:
        seen = set()
        for addr, _ in writes:
            label = describe_address(model, addr)
            if label not in seen:
                print(f"  [dry-run] would write: {label}")
                seen.add(label)
        return

    if not _confirm("Proceed with backup and write to pedal?", assume_yes):
        print("Cancelled. Nothing was written.")
        return

    def _progress(step: int, total: int, msg: str) -> None:
        print(f"[{step}/{total}] {msg}", flush=True)

    backup_path, count = dev.safe_write(
        old_mem,
        new_mem,
        backup_fn=store.save_backup,
        pause=pause,
        progress_cb=_progress,
    )
    print(f"Backup saved to: {backup_path}")
    print(f"Wrote {count} chunk(s) and verified readback byte-for-byte.")


def cmd_status(args: argparse.Namespace, store: ProfileStore) -> None:
    with open_pedal(args.device) as dev:
        mem = dev.read_all()
        cfg = decode_memory(dev.model, mem)
        print(f"Device:      {dev.model.title} ({dev.model.id_name})")
        print(f"Firmware:    {dev.firmware}")
        print(f"Port:        {dev.path} ({dev.transport.transport_name})")
        print(f"Global Mode: {dev.model.global_mode_label(cfg.global_mode)}")
        it_name = INTERFACE_NAMES.get(cfg.interface.interface_type, str(cfg.interface.interface_type))
        print(f"Interface:   {it_name} ({len(cfg.interface.codes)} code(s))")
        if dev.model.groups > 1:
            print(f"Groups:      {cfg.groups} (current: {cfg.current_group})")
        print("Pedals:")
        groups_to_show = [cfg.current_group or 1] if dev.model.groups > 1 else [1]
        for g in groups_to_show:
            for p, name in enumerate(PEDALS):
                prefix = f"  G{g}.{name}" if dev.model.groups > 1 else f"  {name}"
                print(f"{prefix}: {cfg.pedals[(g, p)].summary()}")


def cmd_show(args: argparse.Namespace, store: ProfileStore) -> None:
    with open_pedal(args.device) as dev:
        print(f"# {dev.model.title}, firmware {dev.firmware} ({dev.path})", file=sys.stderr)
        cfg = decode_memory(dev.model, dev.read_all())
        print(config_to_toml(cfg), end="")


def cmd_backup(args: argparse.Namespace, store: ProfileStore) -> None:
    with open_pedal(args.device) as dev:
        mem = dev.read_all(verify=True)
        path = store.save_backup(dev.model, mem, args.file)
        print(f"Verified backup saved ({len(mem)} bytes): {path}")


def cmd_write(args: argparse.Namespace, store: ProfileStore) -> None:
    with open_pedal(args.device, allow_seq_fallback=False) as dev:
        old_mem = dev.read_all()
        old_cfg = decode_memory(dev.model, old_mem)
        new_cfg = load_toml_file(args.file, expected_model=dev.model, base_config=old_cfg)
        _apply_with_preview(
            dev,
            store,
            old_mem,
            new_cfg,
            dry_run=args.dry_run,
            assume_yes=args.yes,
            pause=args.pause,
        )


def cmd_restore(args: argparse.Namespace, store: ProfileStore) -> None:
    backup_path = Path(args.file)
    try:
        backup_data = backup_path.read_bytes()
    except OSError as exc:
        raise ChocolateError(f"Cannot read backup file {backup_path}: {exc}") from exc

    with open_pedal(args.device, allow_seq_fallback=False) as dev:
        model = dev.model
        if len(backup_data) != model.mem_size:
            raise ChocolateError(
                f"{backup_path} is {len(backup_data)} bytes; expected {model.mem_size} for {model.title}"
            )
        old_mem = dev.read_all()
        if args.full:
            new_mem = bytearray(backup_data)
        else:
            new_mem = bytearray(old_mem)
            for a in single_bytes(model):
                new_mem[a] = backup_data[a]
            for a, length in regions(model):
                new_mem[a : a + length] = backup_data[a : a + length]

        writes = plan_writes(model, old_mem, new_mem)
        if not writes:
            print("No differences: pedal already matches this backup.")
            return

        changes = diff_configs(decode_memory(model, old_mem), decode_memory(model, new_mem))
        print("Restore changes:")
        for line in changes:
            print(f"  - {line}")
        print(f"Flash operations: {len(writes)} chunk(s)")
        if args.dry_run:
            return
        if not _confirm("Restore this backup to the pedal?", args.yes):
            print("Cancelled.")
            return

        bk, count = dev.safe_write(
            old_mem,
            new_mem,
            backup_fn=store.save_backup,
            pause=args.pause,
            progress_cb=lambda s, t, m: print(f"[{s}/{t}] {m}", flush=True),
        )
        print(f"Pre-restore backup saved to: {bk}")
        print(f"Restored {count} chunk(s) and verified readback.")


def cmd_mode(args: argparse.Namespace, store: ProfileStore) -> None:
    if args.action == "list":
        model = MODELS_BY_KEY.get(args.model) if getattr(args, "model", None) else None
        if model is None:
            try:
                with open_pedal(args.device) as dev:
                    model = dev.model
            except ChocolateError:
                model = CHOCOLATE
        print(f"Global modes for {model.title}:")
        for code, (slug, label) in sorted(model.global_modes.items()):
            print(f"  {code:2d}  {slug:22s}  {label}")
            print(f"      -> {model.global_mode_description(code)}")
        print("\nPedal working modes (Advanced Custom Mode):")
        for code, (slug, label, _, _) in sorted(WORKING_MODES.items()):
            print(f"  {code:2d}  {slug:22s}  {label}")
            print(f"      -> {working_mode_description(code)}")
        return

    if args.action == "get":
        with open_pedal(args.device) as dev:
            mem = dev.read_all()
            val = mem[0]
            print(f"{dev.model.global_mode_slug(val)} ({dev.model.global_mode_label(val)})")
        return

    if args.action == "set":
        if not args.value:
            raise ChocolateError("Specify a global mode name or number, e.g. 'advanced-custom'")
        with open_pedal(args.device, allow_seq_fallback=False) as dev:
            old_mem = dev.read_all()
            cfg = decode_memory(dev.model, old_mem)
            cfg.global_mode = dev.model.parse_global_mode(args.value)
            _apply_with_preview(
                dev,
                store,
                old_mem,
                cfg,
                dry_run=args.dry_run,
                assume_yes=args.yes,
                pause=args.pause,
            )


def cmd_pedal(args: argparse.Namespace, store: ProfileStore) -> None:
    pedal_name = args.pedal.upper()
    if pedal_name not in PEDALS:
        raise ChocolateError(f"Pedal must be one of {', '.join(PEDALS)}")
    p_idx = PEDALS.index(pedal_name)
    group = args.group

    if args.action == "get":
        with open_pedal(args.device) as dev:
            if group > dev.model.groups:
                raise ChocolateError(f"{dev.model.title} supports groups 1..{dev.model.groups}")
            cfg = decode_memory(dev.model, dev.read_all())
            pcfg = cfg.pedals[(group, p_idx)]
            print(f"Pedal {pedal_name} (group {group}):")
            print(f"  Working mode: {working_mode_label(pcfg.working_mode)} ({pcfg.working_mode})")
            print(f"  Bank A: {', '.join(m.summary() for m in pcfg.bank_a) or '(empty)'}")
            print(f"  Bank B: {', '.join(m.summary() for m in pcfg.bank_b) or '(empty)'}")
        return

    if args.action == "set":
        with open_pedal(args.device, allow_seq_fallback=False) as dev:
            if group > dev.model.groups:
                raise ChocolateError(f"{dev.model.title} supports groups 1..{dev.model.groups}")
            old_mem = dev.read_all()
            cfg = decode_memory(dev.model, old_mem)
            cur = cfg.pedals[(group, p_idx)]
            new_wm = parse_working_mode(args.mode) if args.mode is not None else cur.working_mode
            new_a = (
                [_parse_msg_spec(s) for s in args.bank_a]
                if args.bank_a is not None
                else ([] if args.clear_a else list(cur.bank_a))
            )
            new_b = (
                [_parse_msg_spec(s) for s in args.bank_b]
                if args.bank_b is not None
                else ([] if args.clear_b else list(cur.bank_b))
            )
            cfg.pedals[(group, p_idx)] = PedalConfig(
                working_mode=new_wm, bank_a=new_a, bank_b=new_b
            )
            _apply_with_preview(
                dev,
                store,
                old_mem,
                cfg,
                dry_run=args.dry_run,
                assume_yes=args.yes,
                pause=args.pause,
            )


def cmd_profile(args: argparse.Namespace, store: ProfileStore) -> None:
    sub = args.profile_cmd
    if sub == "list":
        profiles = store.list_profiles()
        if not profiles:
            print(f"No saved profiles in {store.profiles_dir}")
            return
        for info in profiles:
            desc = f" - {info.description}" if info.description else ""
            print(f"  {info.name:24s} [{info.model_key}]{desc}")
        return

    if sub == "show":
        path = store.profile_path(args.name)
        if not path.exists():
            raise ChocolateError(f"Profile '{args.name}' not found")
        print(path.read_text(encoding="utf-8"), end="")
        return

    if sub == "save":
        with open_pedal(args.device) as dev:
            mem = dev.read_all(verify=True)
            cfg = decode_memory(dev.model, mem)
            if args.description:
                cfg.description = args.description
            path = store.save_profile(args.name, cfg, overwrite=True)
            print(f"Saved profile '{args.name}' to {path}")
        return

    if sub == "diff":
        with open_pedal(args.device) as dev:
            old_cfg = decode_memory(dev.model, dev.read_all())
            new_cfg = store.load_profile(args.name, expected_model=dev.model, base_config=old_cfg)
            changes = diff_configs(old_cfg, new_cfg)
            if not changes:
                print(f"Pedal already matches profile '{args.name}'.")
            else:
                print(f"Differences vs profile '{args.name}':")
                for line in changes:
                    print(f"  - {line}")
        return

    if sub == "apply":
        with open_pedal(args.device, allow_seq_fallback=False) as dev:
            old_mem = dev.read_all()
            old_cfg = decode_memory(dev.model, old_mem)
            new_cfg = store.load_profile(args.name, expected_model=dev.model, base_config=old_cfg)
            _apply_with_preview(
                dev,
                store,
                old_mem,
                new_cfg,
                dry_run=args.dry_run,
                assume_yes=args.yes,
                pause=args.pause,
            )
        return

    if sub == "delete":
        path = store.delete_profile(args.name)
        print(f"Deleted profile '{args.name}' ({path})")
        return

    if sub == "rename":
        path = store.rename_profile(args.old_name, args.new_name)
        print(f"Renamed profile '{args.old_name}' -> '{args.new_name}' ({path})")
        return


def cmd_monitor(args: argparse.Namespace, store: ProfileStore) -> None:
    import time as _time

    print("Listening for MIDI messages from M-VAVE Chocolate (Ctrl+C to stop)...", flush=True)

    def _on_event(ev: MidiEvent) -> None:
        ts = _time.strftime("%H:%M:%S", _time.localtime(ev.timestamp))
        ms = int((ev.timestamp % 1.0) * 1000)
        raw_s = f"  [{ev.raw.hex(' ').upper()}]" if args.raw else ""
        print(f"{ts}.{ms:03d}  {ev.summary()}{raw_s}", flush=True)

    monitor_pedal(_on_event, device_path=args.device, duration=args.duration)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="chocolate-cli",
        description="Configure M-VAVE Chocolate & Chocolate Plus MIDI foot controllers on Linux.",
    )
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument(
        "-d", "--device", help="MIDI device path (e.g. /dev/snd/midiC9D0) or ALSA seq port (e.g. 52:0)"
    )
    ap.add_argument(
        "--config-dir", type=Path, help="Override config/profiles/backups directory"
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Show connected pedal status and summary").set_defaults(fn=cmd_status)
    sub.add_parser("show", help="Print current pedal configuration as TOML").set_defaults(fn=cmd_show)

    p_bk = sub.add_parser("backup", help="Save a verified full memory backup (.bin)")
    p_bk.add_argument("file", nargs="?", help="Optional output path")
    p_bk.set_defaults(fn=cmd_backup)

    p_wr = sub.add_parser("write", help="Write a TOML configuration to the pedal")
    p_wr.add_argument("file", help="Path to TOML configuration file")
    p_wr.add_argument("-n", "--dry-run", action="store_true", help="Preview changes without writing")
    p_wr.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompt")
    p_wr.add_argument("--pause", type=float, default=WRITE_PAUSE, help="Seconds between write chunks")
    p_wr.set_defaults(fn=cmd_write)

    p_rs = sub.add_parser("restore", help="Restore a .bin backup to the pedal")
    p_rs.add_argument("file", help="Path to .bin backup file")
    p_rs.add_argument("--full", action="store_true", help="Restore all bytes (not just known regions)")
    p_rs.add_argument("-n", "--dry-run", action="store_true", help="Preview restore without writing")
    p_rs.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompt")
    p_rs.add_argument("--pause", type=float, default=WRITE_PAUSE, help="Seconds between write chunks")
    p_rs.set_defaults(fn=cmd_restore)

    p_mode = sub.add_parser("mode", help="Inspect or change the global mode")
    p_mode.add_argument("action", choices=("get", "set", "list"))
    p_mode.add_argument("value", nargs="?", help="Global mode name or number for 'set'")
    p_mode.add_argument("--model", choices=("chocolate", "plus"), help="Model for 'mode list' when offline")
    p_mode.add_argument("-n", "--dry-run", action="store_true")
    p_mode.add_argument("-y", "--yes", action="store_true")
    p_mode.add_argument("--pause", type=float, default=WRITE_PAUSE)
    p_mode.set_defaults(fn=cmd_mode)

    p_mon = sub.add_parser("monitor", help="Stream live decoded MIDI messages from the pedal")
    p_mon.add_argument("--raw", action="store_true", help="Also print raw hex MIDI bytes")
    p_mon.add_argument("--duration", type=float, help="Stop automatically after N seconds")
    p_mon.set_defaults(fn=cmd_monitor)

    p_ped = sub.add_parser("pedal", help="Inspect or edit a single footswitch (A-D)")
    p_ped.add_argument("action", choices=("get", "set"))
    p_ped.add_argument("pedal", help="Pedal letter: A, B, C, or D")
    p_ped.add_argument("-g", "--group", type=int, default=1, help="Group number (Plus: 1..8)")
    p_ped.add_argument("--mode", help="Working mode (single-step, step-switch, press-release, short-long, or 0..255)")
    p_ped.add_argument("--bank-a", nargs="+", help="Bank A messages, e.g. cc:50=127 pc:3@2")
    p_ped.add_argument("--bank-b", nargs="+", help="Bank B messages, e.g. cc:50=0")
    p_ped.add_argument("--clear-a", action="store_true", help="Clear Bank A messages")
    p_ped.add_argument("--clear-b", action="store_true", help="Clear Bank B messages")
    p_ped.add_argument("-n", "--dry-run", action="store_true")
    p_ped.add_argument("-y", "--yes", action="store_true")
    p_ped.add_argument("--pause", type=float, default=WRITE_PAUSE)
    p_ped.set_defaults(fn=cmd_pedal)

    p_prof = sub.add_parser("profile", help="Manage saved pedal profiles")
    psub = p_prof.add_subparsers(dest="profile_cmd", required=True)
    psub.add_parser("list", help="List saved profiles")

    ps_show = psub.add_parser("show", help="Print a saved profile")
    ps_show.add_argument("name")

    ps_save = psub.add_parser("save", help="Save current pedal configuration as a profile")
    ps_save.add_argument("name")
    ps_save.add_argument("--description", default="", help="Optional profile description")

    ps_diff = psub.add_parser("diff", help="Compare a profile against the connected pedal")
    ps_diff.add_argument("name")

    ps_apply = psub.add_parser("apply", help="Apply a saved profile to the pedal")
    ps_apply.add_argument("name")
    ps_apply.add_argument("-n", "--dry-run", action="store_true")
    ps_apply.add_argument("-y", "--yes", action="store_true")
    ps_apply.add_argument("--pause", type=float, default=WRITE_PAUSE)

    ps_del = psub.add_parser("delete", help="Delete a saved profile")
    ps_del.add_argument("name")

    ps_ren = psub.add_parser("rename", help="Rename a saved profile")
    ps_ren.add_argument("old_name")
    ps_ren.add_argument("new_name")
    p_prof.set_defaults(fn=cmd_profile)

    p_tui = sub.add_parser("tui", help="Launch the interactive terminal UI (TUI)")
    p_tui.add_argument("--offline", action="store_true", help="Start without probing hardware")
    p_tui.set_defaults(fn=_cmd_tui)

    p_gui = sub.add_parser("gui", help="Launch the PyQt6 desktop GUI")
    p_gui.add_argument("--offline", action="store_true", help="Start without probing hardware")
    p_gui.set_defaults(fn=_cmd_gui)

    return ap


def _cmd_tui(args: argparse.Namespace, store: ProfileStore) -> None:
    from .tui import run_tui

    run_tui(store=store, device_path=args.device, offline=args.offline)


def _cmd_gui(args: argparse.Namespace, store: ProfileStore) -> None:
    from .gui import run_gui

    run_gui(store=store, device_path=args.device, offline=args.offline)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    store = ProfileStore(args.config_dir)
    try:
        args.fn(args, store)
        return 0
    except ChocolateError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
